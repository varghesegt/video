"""End-to-end Long-Form orchestrator: Research -> Director -> Kokoro+Whisper -> Assets -> 3D Render -> 1440p NVENC."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from src.agents.broll_scout import populate_scene_graph_assets
from src.agents.director import DirectorPlan, create_director_plan, director_plan_from_refined_script
from src.agents.researcher import ResearchDossier, research_topic
from src.agents.script_surgeon import RefinedScriptPackage, analyze_and_refine_script
from src.audio.aligner import align_audio_words
from src.audio.sound_mixer import mix_soundscape
from src.audio.tts_kokoro import synthesize_beats_narration
from src.core.config import AppSettings
from src.core.schema import FormatType, PrimitiveType, SceneGraph, WordTimestamp
from src.render.shot_planner import build_synced_scene_graph
from src.render.shot_runner import concat_shots_nvenc, export_final_deliverables, render_scene_graph_shots


def _probe_duration_ms(wav_path: Path) -> int:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(wav_path),
        ],
        text=True,
    ).strip()
    return max(1000, int(round(float(out) * 1000)))


def run_long_form_pipeline(
    prompt: str,
    job_id: str,
    settings: AppSettings,
    target_duration_sec: int = 90,
) -> tuple[Path, SceneGraph]:
    """Execute full unattended long-form pipeline and return (master_1440p_mp4, scene_graph)."""
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)

    # 1. Grounded Research + Director Plan
    plan_path = job_dir / "01_director_plan.json"
    dossier_path = job_dir / "00_dossier.json"
    if plan_path.exists() and dossier_path.exists():
        plan = DirectorPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
        dossier = ResearchDossier.model_validate_json(dossier_path.read_text(encoding="utf-8"))
    else:
        dossier = research_topic(prompt, settings)
        dossier_path.write_text(dossier.model_dump_json(indent=2), encoding="utf-8")
        plan = create_director_plan(prompt, dossier, settings, target_duration_sec=target_duration_sec)
        plan_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    # 2. Per-Beat Kokoro Narration + Whisper Alignment (zero cross-beat drift)
    narration_wav = job_dir / "02_narration.wav"
    spans_json = job_dir / "02_beat_spans.json"
    alignment_json = job_dir / "alignment.json"
    if narration_wav.exists() and spans_json.exists():
        beat_spans = [tuple(pair) for pair in json.loads(spans_json.read_text(encoding="utf-8"))]
    else:
        beat_inputs = [(b.narration_text, b.pause_after_ms, getattr(b, "speech_speed", 1.0)) for b in plan.beats]
        _, beat_spans = synthesize_beats_narration(beat_inputs, narration_wav, settings)
        spans_json.write_text(json.dumps(beat_spans, indent=2), encoding="utf-8")

    if alignment_json.exists():
        words = [WordTimestamp.model_validate(item) for item in json.loads(alignment_json.read_text(encoding="utf-8"))]
    else:
        kw_hint = ", ".join([*dossier.entities, *dossier.topic_keywords])
        words = align_audio_words(narration_wav, alignment_json, settings, initial_prompt=kw_hint)

    total_audio_ms = _probe_duration_ms(narration_wav) + 800

    # 3. Audio-Locked Scene Graph + Beat Snapping + Topic Keyword Captions
    sg = build_synced_scene_graph(
        job_id,
        plan,
        words,
        total_audio_ms,
        settings,
        fmt=FormatType.LONG_FORM,
        beat_spans=beat_spans,
        topic_keywords=dossier.topic_keywords,
    )

    # 4. Copyright-Free Topic-Relevant Asset Fetching + Depth Anything V2 + rembg
    sg = populate_scene_graph_assets(sg, job_dir, settings, dossier=dossier)
    (job_dir / "01_scene_graph.json").write_text(sg.model_dump_json(indent=2), encoding="utf-8")

    # 5. Soundscape Mix (-14 LUFS + sidechain ducking + SFX)
    mix_wav = job_dir / "05_mix.wav"
    all_sfx = [cue for shot in sg.shots for cue in shot.sfx]
    music_path = Path(sg.music_cues[0].track_path) if sg.music_cues and sg.music_cues[0].track_path else None
    mix_soundscape(narration_wav, mix_wav, all_sfx, settings, music_path=music_path, music_cues=sg.music_cues)

    # 6. 3D WebGL Shot Rendering + 1440p HEVC NVENC Master Composite
    shot_mp4s = render_scene_graph_shots(sg, job_dir, settings)
    long_cfg = settings.pipeline.render.long_form
    out_mp4 = job_dir / "output" / "master_1440p.mp4"
    concat_shots_nvenc(
        shot_mp4s,
        out_mp4,
        audio_wav=mix_wav,
        codec=long_cfg.codec,
        cq=long_cfg.cq,
        scale_width=long_cfg.output_width,
        scale_height=long_cfg.output_height,
        post_grade=settings.theme.post_grade,
    )
    return out_mp4, sg


def run_refined_script_pipeline(
    title: str,
    raw_script: str,
    job_id: str,
    settings: AppSettings,
    fmt: FormatType = FormatType.LONG_FORM,
) -> tuple[Path, SceneGraph, RefinedScriptPackage, ResearchDossier]:
    """Produce a retention-refined documentary (long_form or short_form) from explicit Title + Script."""
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    is_shorts = fmt == FormatType.SHORTS

    dossier_path = job_dir / "00_dossier.json"
    script_pkg_path = job_dir / "01_script_analysis.json"
    plan_path = job_dir / "01_director_plan.json"

    if dossier_path.exists():
        dossier = ResearchDossier.model_validate_json(dossier_path.read_text(encoding="utf-8"))
    else:
        from src.agents.researcher import extract_topic_keywords
        from src.agents.script_surgeon import _strip_fluff_and_cliches, load_voice_profile

        _, banned_phrases = load_voice_profile()
        cleaned_for_kw = _strip_fluff_and_cliches(raw_script, banned_phrases)
        script_kws = extract_topic_keywords(cleaned_for_kw)
        research_query = f"{title} {' '.join(script_kws[:4])}".strip()
        dossier = research_topic(research_query, settings)
        dossier_path.write_text(dossier.model_dump_json(indent=2), encoding="utf-8")

    if script_pkg_path.exists():
        script_pkg = RefinedScriptPackage.model_validate_json(script_pkg_path.read_text(encoding="utf-8"))
    else:
        script_pkg = analyze_and_refine_script(
            title,
            raw_script,
            settings,
            fmt="short_form" if is_shorts else "long_form",
            dossier=dossier,
        )
        script_pkg_path.write_text(script_pkg.model_dump_json(indent=2), encoding="utf-8")

    if plan_path.exists():
        plan = DirectorPlan.model_validate_json(plan_path.read_text(encoding="utf-8"))
    else:
        plan = director_plan_from_refined_script(script_pkg, settings, dossier=dossier)
        plan_path.write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    narration_wav = job_dir / "02_narration.wav"
    spans_json = job_dir / "02_beat_spans.json"
    alignment_json = job_dir / "alignment.json"
    if narration_wav.exists() and spans_json.exists():
        beat_spans = [tuple(pair) for pair in json.loads(spans_json.read_text(encoding="utf-8"))]
    else:
        beat_inputs = [(b.narration_text, b.pause_after_ms, getattr(b, "speech_speed", 1.0)) for b in plan.beats]
        _, beat_spans = synthesize_beats_narration(
            beat_inputs,
            narration_wav,
            settings,
            speed=1.00 if is_shorts else None,
        )
        spans_json.write_text(json.dumps(beat_spans, indent=2), encoding="utf-8")

    if alignment_json.exists():
        words = [WordTimestamp.model_validate(item) for item in json.loads(alignment_json.read_text(encoding="utf-8"))]
    else:
        kw_hint = ", ".join([*dossier.entities, *dossier.topic_keywords])
        words = align_audio_words(narration_wav, alignment_json, settings, initial_prompt=kw_hint)

    total_audio_ms = _probe_duration_ms(narration_wav) + (600 if is_shorts else 800)

    sg = build_synced_scene_graph(
        job_id,
        plan,
        words,
        total_audio_ms,
        settings,
        fmt=fmt,
        beat_spans=beat_spans,
        topic_keywords=dossier.topic_keywords,
    )
    sg = populate_scene_graph_assets(sg, job_dir, settings, dossier=dossier)
    (job_dir / "01_scene_graph.json").write_text(sg.model_dump_json(indent=2), encoding="utf-8")

    mix_wav = job_dir / "05_mix.wav"
    all_sfx = [cue for shot in sg.shots for cue in shot.sfx]
    music_path = Path(sg.music_cues[0].track_path) if sg.music_cues and sg.music_cues[0].track_path else None
    mix_soundscape(
        narration_wav,
        mix_wav,
        all_sfx,
        settings,
        music_path=music_path,
        tail_pad_ms=600 if is_shorts else 800,
        music_cues=sg.music_cues,
    )

    shot_mp4s = render_scene_graph_shots(sg, job_dir, settings)
    render_cfg = settings.pipeline.render.shorts if is_shorts else settings.pipeline.render.long_form
    out_mp4 = export_final_deliverables(
        shot_mp4s,
        job_dir / "output",
        audio_wav=mix_wav,
        render_cfg=render_cfg,
        is_shorts=is_shorts,
        post_grade=settings.theme.post_grade,
        skip_4k_variant=(job_dir.name == "m2_smoke"),
        transitions=[s.transition_in for s in sg.shots],
        fps=sg.fps,
    )
    return out_mp4, sg, script_pkg, dossier


def reprompt_shot_in_job(
    job_dir: Path,
    shot_id: str,
    instruction: str,
    settings: AppSettings,
) -> tuple[Path, SceneGraph]:
    """Update a single shot via instruction (primitive/variant/query) and re-render ONLY that shot cleanly."""
    sg_path = job_dir / "01_scene_graph.json"
    dossier_path = job_dir / "00_dossier.json"
    sg = SceneGraph.model_validate_json(sg_path.read_text(encoding="utf-8"))
    dossier = ResearchDossier.model_validate_json(dossier_path.read_text(encoding="utf-8")) if dossier_path.exists() else None

    low = instruction.lower()
    target_idx = next((i for i, s in enumerate(sg.shots) if s.shot_id == shot_id), None)
    if target_idx is None:
        raise ValueError(f"Shot '{shot_id}' not found in {sg_path}")

    shot = sg.shots[target_idx].model_copy(deep=True)
    for prim in PrimitiveType:
        if prim.value.lower() in low or prim.name.lower().replace("_", " ") in low:
            shot.primitive = prim
            break
    for var in ("evidence_corkboard", "process_pipeline", "redacted_dossier", "terminal_signal", "broadsheet_photo", "area_glow", "bars_and_curve", "fan_stack", "depth_carousel"):
        if var.replace("_", " ") in low or var in low:
            shot.params["variant"] = var
            break
    if "photo of " in low or "image of " in low or "about " in low:
        frag = instruction.split("of ", 1)[-1].split("about ", 1)[-1].strip()
        if frag:
            shot.asset_query = frag[:64]
            for k in ("bg_image", "image_path", "article_image", "photos", "board_photos", "subject_cutout", "depth_map"):
                shot.params.pop(k, None)

    sg.shots[target_idx] = shot
    sg = populate_scene_graph_assets(sg, job_dir, settings, dossier=dossier)
    sg_path.write_text(sg.model_dump_json(indent=2), encoding="utf-8")

    shot_mp4s = render_scene_graph_shots(sg, job_dir, settings)
    is_shorts = sg.format == FormatType.SHORTS
    render_cfg = settings.pipeline.render.shorts if is_shorts else settings.pipeline.render.long_form
    out_mp4 = job_dir / "output" / ("short_1080x1920.mp4" if is_shorts else "master_1440p.mp4")
    concat_shots_nvenc(
        shot_mp4s,
        out_mp4,
        audio_wav=job_dir / "05_mix.wav",
        codec=render_cfg.codec,
        cq=render_cfg.cq,
        scale_width=render_cfg.output_width,
        scale_height=render_cfg.output_height,
        post_grade=settings.theme.post_grade,
    )
    return out_mp4, sg
