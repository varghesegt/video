"""Shorts/Reels Auto-Miner: creates 9:16 high-retention vertical documentaries from prompt/plan."""

from __future__ import annotations

import json
import re
import subprocess
import textwrap
from pathlib import Path

from pydantic import BaseModel, Field

from src.agents.broll_scout import populate_scene_graph_assets
from src.agents.director import DirectorPlan, StoryBeat, _enforce_visual_diversity
from src.agents.llm_client import FreeLLMRouter
from src.agents.researcher import ResearchDossier
from src.audio.aligner import align_audio_words
from src.audio.sound_mixer import mix_soundscape
from src.audio.tts_kokoro import synthesize_beats_narration
from src.core.config import AppSettings
from src.core.schema import CameraPreset, FormatType, PrimitiveType, SceneGraph, WordTimestamp
from src.render.shot_planner import build_synced_scene_graph
from src.render.shot_runner import concat_shots_nvenc, render_scene_graph_shots


class ShortArc(BaseModel):
    short_id: str
    hook_title: str
    beats: list[StoryBeat] = Field(min_length=3)


class ShortsBatchPlan(BaseModel):
    shorts: list[ShortArc] = Field(min_length=1, max_length=3)


def _offline_shorts_from_plan(
    long_plan: DirectorPlan,
    num_shorts: int,
    settings: AppSettings,
    dossier: ResearchDossier | None = None,
) -> ShortsBatchPlan:
    """Create distinct vertical Shorts arcs with PhotoMontage3D, SpotlightStat3D, TimelineTrack3D & unique facts."""
    base_beats = [b for b in long_plan.beats if b.primitive != PrimitiveType.CHAPTER_CARD]
    if len(base_beats) < 3:
        base_beats = list(long_plan.beats)

    is_warm = settings.theme.mode == "light"
    pal = list(settings.theme.director_profile.get("accent_palette") or ["#F5A623", "#E53935", "#29B6F6"])
    c1, c2, c3 = pal[0], pal[1 % len(pal)], pal[2 % len(pal)]

    entities = list(dossier.entities) if dossier and dossier.entities else [long_plan.title]
    facts = list(dossier.key_facts) if dossier and dossier.key_facts else []
    series = dossier.numeric_series if dossier and len(dossier.numeric_series) >= 3 else [22, 48, 76, 94]
    hook_words = [w for w in long_plan.title.split() if len(w) > 3] or long_plan.title.split()

    def _pick_unused_fact(used_norms: set[str], fallback: str) -> str:
        for f in facts:
            norm = re.sub(r"\W+", "", f.lower())[:90]
            if norm and norm not in used_norms:
                used_norms.add(norm)
                return f
        return fallback

    used_hook_norms: set[str] = set()
    # Reserve first base beat narration so hook differs when extra dossier facts exist
    if base_beats:
        used_hook_norms.add(re.sub(r"\W+", "", base_beats[0].narration_text.lower())[:90])

    # Ensure PhotoMontage3D, SpotlightStat3D, and TimelineTrack3D exist in candidate beats
    present_prims = {b.primitive for b in base_beats}
    extra_beats: list[StoryBeat] = []
    if PrimitiveType.PHOTO_MONTAGE not in present_prims:
        m_fact = _pick_unused_fact(used_hook_norms, long_plan.hook_summary)
        extra_beats.append(
            StoryBeat(
                beat_id="sx_montage",
                primitive=PrimitiveType.PHOTO_MONTAGE,
                camera=CameraPreset.ORBIT_RIGHT,
                transition_in="whip_pan",
                accent_color=c2,
                narration_text=m_fact,
                pause_after_ms=280,
                asset_query=f"{entities[0]} visual highlight",
                params={
                    "title": f"{entities[0].upper()[:20]} IN FOCUS",
                    "subtitle": long_plan.title[:48],
                    "photo_queries": (entities[:4] if len(entities) >= 2 else [long_plan.title, f"{entities[0]} portrait"]),
                },
                mood="momentum",
            )
        )
    if PrimitiveType.SPOTLIGHT_STAT not in present_prims:
        s_fact = _pick_unused_fact(used_hook_norms, f"The scale of {entities[0]} shifted dramatically over time.")
        extra_beats.append(
            StoryBeat(
                beat_id="sx_spotlight",
                primitive=PrimitiveType.SPOTLIGHT_STAT,
                camera=CameraPreset.WHIP_ZOOM if not is_warm else CameraPreset.DOLLY_IN,
                transition_in="cross_dissolve",
                accent_color=c3,
                narration_text=s_fact,
                pause_after_ms=260,
                asset_query=f"{entities[0]} key milestone",
                params={
                    "stat_label": (dossier.series_title if dossier else "KEY TRAJECTORY"),
                    "counter_start": series[0],
                    "counter_end": series[-1],
                    "prefix": "",
                    "suffix": "%",
                    "gauge_pct": min(96, max(35, int(abs(series[-1]) % 100) or 78)),
                    "subtitle": textwrap.shorten(s_fact, 86, placeholder="..."),
                },
                mood="crisis" if not is_warm else "momentum",
            )
        )
    if PrimitiveType.TIMELINE_TRACK not in present_prims:
        t_fact = _pick_unused_fact(used_hook_norms, f"Tracing the timeline of {long_plan.title} clarifies each turning point.")
        phase_3_fact = _pick_unused_fact(used_hook_norms, long_plan.title)
        milestones = (
            dossier.timeline_events[:3]
            if dossier and len(dossier.timeline_events) >= 2
            else [
                {"tag": "PHASE 01", "title": entities[0].upper()[:22], "detail": textwrap.shorten(t_fact, 78, placeholder="...")},
                {"tag": "PHASE 02", "title": "BREAKOUT SHIFT", "detail": textwrap.shorten(long_plan.hook_summary, 78, placeholder="...")},
                {"tag": "PHASE 03", "title": "OUTCOME", "detail": textwrap.shorten(phase_3_fact, 78, placeholder="...")},
            ]
        )
        extra_beats.append(
            StoryBeat(
                beat_id="sx_timeline",
                primitive=PrimitiveType.TIMELINE_TRACK,
                camera=CameraPreset.DOLLY_OUT,
                transition_in="cut",
                accent_color=c1,
                narration_text=t_fact,
                pause_after_ms=280,
                asset_query=f"{entities[0]} timeline history",
                params={"milestones": milestones},
                mood="momentum",
            )
        )

    pool = [*base_beats, *extra_beats]
    arcs: list[ShortArc] = []
    for i in range(max(1, min(num_shorts, 3))):
        used_in_short: set[str] = set()
        # Rotate distinct hook styles across Short 1, 2, 3
        if i % 3 == 0:
            hook_narration = _pick_unused_fact(used_in_short, long_plan.hook_summary)
            hook = StoryBeat(
                beat_id="s_hook",
                primitive=PrimitiveType.KINETIC_QUOTE,
                camera=CameraPreset.DOLLY_IN if is_warm else CameraPreset.WHIP_ZOOM,
                transition_in="whip_pan",
                accent_color=c1,
                narration_text=hook_narration,
                pause_after_ms=300,
                asset_query=f"{entities[0]} portrait headline",
                params={"variant": "backdrop_giant", "phrase": long_plan.title[:60], "highlight_words": hook_words[:2]},
                mood="mystery" if is_warm else "crisis",
            )
        elif i % 3 == 1:
            hook_narration = _pick_unused_fact(used_in_short, f"{entities[0]} reveals a hidden shift most people miss.")
            hook = StoryBeat(
                beat_id="s_hook",
                primitive=PrimitiveType.SPOTLIGHT_STAT,
                camera=CameraPreset.WHIP_ZOOM if not is_warm else CameraPreset.DOLLY_IN,
                transition_in="whip_pan",
                accent_color=c2,
                narration_text=hook_narration,
                pause_after_ms=280,
                asset_query=f"{entities[0]} keynote focus",
                params={
                    "stat_label": (dossier.series_title if dossier else "KEY METRIC"),
                    "counter_start": series[0],
                    "counter_end": series[-1],
                    "prefix": "",
                    "suffix": "x",
                    "gauge_pct": 84,
                    "subtitle": textwrap.shorten(hook_narration, 84, placeholder="..."),
                },
                mood="momentum",
            )
        else:
            hook_narration = _pick_unused_fact(used_in_short, f"Three visual chapters explain {long_plan.title}.")
            hook = StoryBeat(
                beat_id="s_hook",
                primitive=PrimitiveType.PHOTO_MONTAGE,
                camera=CameraPreset.ORBIT_LEFT,
                transition_in="whip_pan",
                accent_color=c3,
                narration_text=hook_narration,
                pause_after_ms=280,
                asset_query=f"{long_plan.title} visual evidence",
                params={
                    "title": long_plan.title[:26].upper(),
                    "subtitle": "RAPID VISUAL BREAKDOWN",
                    "photo_queries": entities[:4] if len(entities) >= 2 else [long_plan.title, entities[0]],
                },
                mood="momentum",
            )

        used_in_short.add(re.sub(r"\W+", "", hook.narration_text.lower())[:90])
        rotated = pool[(i * 2) % len(pool) :] + pool[: (i * 2) % len(pool)]
        selected: list[StoryBeat] = [hook]
        for cand in rotated:
            if len(selected) >= 4:
                break
            c_copy = cand.model_copy(deep=True)
            norm = re.sub(r"\W+", "", c_copy.narration_text.lower())[:90]
            if norm in used_in_short:
                alt = _pick_unused_fact(used_in_short, "")
                if alt:
                    c_copy.narration_text = alt
                    norm = re.sub(r"\W+", "", alt.lower())[:90]
                else:
                    continue
            used_in_short.add(norm)
            selected.append(c_copy)

        while len(selected) < 3 and pool:
            selected.append(pool[len(selected) % len(pool)].model_copy(deep=True))

        temp = DirectorPlan(
            title=long_plan.title[:50],
            hook_summary=long_plan.hook_summary,
            beats=[b.model_copy(update={"beat_id": f"s{i + 1}_{j:02d}"}) for j, b in enumerate(selected, start=1)],
        )
        diversified = _enforce_visual_diversity(temp, settings, f"{long_plan.title}_short_{i}", dossier=dossier)
        arcs.append(
            ShortArc(
                short_id=f"short_{i + 1:02d}",
                hook_title=long_plan.title[:50],
                beats=diversified.beats,
            )
        )
    return ShortsBatchPlan(shorts=arcs)


def mine_shorts_plans(
    prompt: str,
    long_plan: DirectorPlan,
    dossier: ResearchDossier,
    settings: AppSettings,
    num_shorts: int = 1,
) -> ShortsBatchPlan:
    """Extract 1-3 self-contained 30-50s Shorts/Reels loops with strong 3-second hooks."""
    router = FreeLLMRouter(settings)
    if not router.has_any_key():
        return _offline_shorts_from_plan(long_plan, num_shorts, settings, dossier=dossier)

    sys_inst = (
        "You are a viral YouTube Shorts & Instagram Reels editor in the MagnatesMedia style. "
        "Each Short must open with a punchy 2-3s visual hook (KineticQuote3D, SpotlightStat3D, or PhotoMontage3D), "
        "escalate tension every 3-5 seconds across 4-6 distinct primitives (including PhotoMontage3D, TimelineTrack3D), "
        "never repeat narration sentences or asset_query strings, and end on a sharp payoff."
    )
    llm_prompt = (
        f"Topic: {prompt}\n"
        f"Generate exactly {max(1, min(3, num_shorts))} distinct vertical Shorts (30-45 seconds each).\n"
        f"Long-Form Plan Reference:\n{long_plan.model_dump_json(indent=2)}\n"
        f"Research Dossier:\n{dossier.model_dump_json(indent=2)}"
    )
    return router.generate_structured(llm_prompt, ShortsBatchPlan, system_instruction=sys_inst)


def build_shorts_outputs(
    prompt: str,
    job_dir: Path,
    long_plan: DirectorPlan,
    dossier: ResearchDossier,
    settings: AppSettings,
    num_shorts: int = 1,
) -> list[tuple[Path, SceneGraph]]:
    """Synthesize, align, render, and compose 1080x1920 Shorts/Reels MP4s under output/shorts/."""
    shorts_plan_path = job_dir / "01_shorts_plan.json"
    if shorts_plan_path.exists():
        batch = ShortsBatchPlan.model_validate_json(shorts_plan_path.read_text(encoding="utf-8"))
    else:
        batch = mine_shorts_plans(prompt, long_plan, dossier, settings, num_shorts=num_shorts)
        shorts_plan_path.write_text(batch.model_dump_json(indent=2), encoding="utf-8")

    outputs: list[tuple[Path, SceneGraph]] = []
    shorts_cfg = settings.pipeline.render.shorts
    out_root = job_dir / "output" / "shorts"
    out_root.mkdir(parents=True, exist_ok=True)

    for arc in batch.shorts[:num_shorts]:
        arc_dir = job_dir / "shorts_work" / arc.short_id
        arc_dir.mkdir(parents=True, exist_ok=True)

        temp_plan = DirectorPlan(title=arc.hook_title, hook_summary=arc.hook_title, beats=arc.beats)
        narration_wav = arc_dir / "02_narration.wav"
        spans_json = arc_dir / "02_beat_spans.json"
        alignment_json = arc_dir / "alignment.json"
        if narration_wav.exists() and spans_json.exists():
            beat_spans = [tuple(pair) for pair in json.loads(spans_json.read_text(encoding="utf-8"))]
        else:
            beat_inputs = [(b.narration_text, b.pause_after_ms, getattr(b, "speech_speed", 1.0)) for b in temp_plan.beats]
            _, beat_spans = synthesize_beats_narration(beat_inputs, narration_wav, settings, speed=1.04)
            spans_json.write_text(json.dumps(beat_spans, indent=2), encoding="utf-8")

        if alignment_json.exists():
            words = [WordTimestamp.model_validate(x) for x in json.loads(alignment_json.read_text(encoding="utf-8"))]
        else:
            kw_hint = ", ".join([*dossier.entities, *dossier.topic_keywords])
            words = align_audio_words(narration_wav, alignment_json, settings, initial_prompt=kw_hint)

        dur_out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(narration_wav)],
            text=True,
        ).strip()
        total_ms = max(1200, int(round(float(dur_out) * 1000)) + 600)

        sg = build_synced_scene_graph(
            f"{job_dir.name}_{arc.short_id}",
            temp_plan,
            words,
            total_ms,
            settings,
            fmt=FormatType.SHORTS,
            beat_spans=beat_spans,
            topic_keywords=dossier.topic_keywords,
        )
        sg = populate_scene_graph_assets(sg, arc_dir, settings, dossier=dossier)
        (arc_dir / "01_scene_graph.json").write_text(sg.model_dump_json(indent=2), encoding="utf-8")

        mix_wav = arc_dir / "05_mix.wav"
        all_sfx = [cue for shot in sg.shots for cue in shot.sfx]
        music_path = Path(sg.music_cues[0].track_path) if sg.music_cues and sg.music_cues[0].track_path else None
        mix_soundscape(narration_wav, mix_wav, all_sfx, settings, music_path=music_path, tail_pad_ms=600, music_cues=sg.music_cues)

        shot_mp4s = render_scene_graph_shots(sg, arc_dir, settings)
        final_mp4 = out_root / f"{arc.short_id}_1080x1920.mp4"
        concat_shots_nvenc(
            shot_mp4s,
            final_mp4,
            audio_wav=mix_wav,
            codec=shorts_cfg.codec,
            cq=shorts_cfg.cq,
            post_grade=settings.theme.post_grade,
        )
        outputs.append((final_mp4, sg))

    return outputs
