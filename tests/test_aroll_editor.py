"""Tests for Talking-Head A-Roll retake removal, silence tightening, and beat segmentation."""

from __future__ import annotations

from src.audio.aroll_editor import _split_words_into_visual_beats, plan_clean_speech_intervals
from src.core.schema import WordTimestamp


def test_plan_clean_speech_removes_silence_and_stumble_retakes() -> None:
    words = [
        WordTimestamp(word="DMart", start_ms=1330, end_ms=2070),
        WordTimestamp(word="is", start_ms=2070, end_ms=2270),
        WordTimestamp(word="cheap,", start_ms=2270, end_ms=2900),
        # Gap > 260ms
        WordTimestamp(word="Low", start_ms=4200, end_ms=4450),
        WordTimestamp(word="prices", start_ms=4450, end_ms=4800),
        WordTimestamp(word="are", start_ms=4800, end_ms=5050),
        WordTimestamp(word="actually", start_ms=5050, end_ms=5400),
        WordTimestamp(word="part", start_ms=5400, end_ms=5700),
        WordTimestamp(word="of", start_ms=5700, end_ms=5900),
        WordTimestamp(word="their", start_ms=5900, end_ms=6200),
        WordTimestamp(word="DMart,", start_ms=6200, end_ms=6700),
        # Clean recovery after stumble
        WordTimestamp(word="actually", start_ms=7200, end_ms=7600),
        WordTimestamp(word="part", start_ms=7600, end_ms=7900),
        WordTimestamp(word="of", start_ms=7900, end_ms=8050),
        WordTimestamp(word="the", start_ms=8050, end_ms=8200),
        WordTimestamp(word="plan.", start_ms=8200, end_ms=8700),
    ]
    intervals, splices = plan_clean_speech_intervals(words, total_duration_ms=11000)
    joined = " ".join(iv.text for iv in intervals)
    assert "their DMart," not in joined
    assert "Low prices are" in joined
    assert "actually part of the plan." in joined
    assert len(splices) >= 1
    assert intervals[0].start_ms > 1000
    assert intervals[-1].end_ms < 9000


def test_split_words_forces_broll_coverage_over_retake_splice() -> None:
    words = [
        WordTimestamp(word="DMart", start_ms=0, end_ms=600),
        WordTimestamp(word="sells", start_ms=600, end_ms=1100),
        WordTimestamp(word="cheap,", start_ms=1100, end_ms=1800),
        WordTimestamp(word="Low", start_ms=1950, end_ms=2300),
        WordTimestamp(word="prices", start_ms=2300, end_ms=2700),
        WordTimestamp(word="drive", start_ms=2700, end_ms=3200),
        WordTimestamp(word="actually", start_ms=3400, end_ms=3900),
        WordTimestamp(word="huge", start_ms=3900, end_ms=4300),
        WordTimestamp(word="profit.", start_ms=4300, end_ms=4900),
    ]
    beats = _split_words_into_visual_beats(words, total_ms=5000, raw_splice_times_ms=[3400])
    assert len(beats) >= 2
    assert any(b[3] is True for b in beats)


def test_dynamic_aroll_storyboard_has_zero_dmart_leakage_and_temporal_matte(tmp_path) -> None:
    import numpy as np
    from src.agents.researcher import ResearchDossier, classify_topic_domain
    from src.audio.aroll_editor import _smooth_alpha_sequence, plan_aroll_storyboard
    from src.core.config import load_settings
    from src.core.schema import PrimitiveType

    assert classify_topic_domain("How DMart Makes Profit") == "finance_business"

    # Temporal smoothing reduces harsh binary frame flicker between consecutive masks
    a0 = np.full((8, 8), 200, dtype=np.uint8)
    a1 = np.full((8, 8), 40, dtype=np.uint8)
    smoothed = _smooth_alpha_sequence([a0, a1], blend=0.28)
    assert smoothed[1].mean() > 75

    settings = load_settings("cyber_hud")
    settings.api_keys = {"GEMINI_API_KEY": "", "GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "OLLAMA_MODEL": "off"}
    dossier = ResearchDossier(
        topic="Why Quantum Chips Overheat",
        domain="tech_science",
        summary="Quantum processors need millikelvin refrigeration.",
        entities=["Quantum Chips", "Dilution Fridge"],
    )
    visual_beats = [
        (0, 2200, "Quantum chips fail at room temperature.", False),
        (2200, 4400, "Thermal noise destroys qubit coherence rapidly.", False),
        (4400, 6600, "Superconducting loops drop electrical resistance completely.", True),
        (6600, 8800, "Isolation keeps quantum computation stable.", False),
    ]
    slices = [tmp_path / f"b{i}.mp4" for i in range(4)]
    plan = plan_aroll_storyboard(
        title="Why Quantum Chips Overheat",
        notes="qubits cryogenic cooling",
        visual_beats=visual_beats,
        dossier=dossier,
        beat_slice_paths=slices,
        matte_frames=[],
        face_y=0.42,
        settings=settings,
    )
    dumped = plan.model_dump_json().lower()
    for banned in ("dmart", "loss leader", "below mrp", "grocery", "supermarket", "footfall"):
        assert banned not in dumped, f"Hardcoded leftover leaked into storyboard: {banned}"
    assert any(b.primitive == PrimitiveType.AROLL_PUNCH_HUD and b.params.get("layout_variant") == "split_50_50" for b in plan.beats)


def test_breathable_visual_beat_pacing_avoids_mid_clause_microcuts() -> None:
    words = [
        WordTimestamp(word="than", start_ms=0, end_ms=300),
        WordTimestamp(word="everyone", start_ms=300, end_ms=700),
        WordTimestamp(word="else,", start_ms=700, end_ms=1100),
        WordTimestamp(word="here", start_ms=1200, end_ms=1500),
        WordTimestamp(word="is", start_ms=1500, end_ms=1700),
        WordTimestamp(word="the", start_ms=1700, end_ms=1850),
        WordTimestamp(word="part", start_ms=1850, end_ms=2150),
        WordTimestamp(word="most", start_ms=2150, end_ms=2450),
        WordTimestamp(word="people", start_ms=2450, end_ms=2800),
        WordTimestamp(word="miss.", start_ms=2800, end_ms=3200),
        WordTimestamp(word="Low", start_ms=3400, end_ms=3600),
        WordTimestamp(word="prices", start_ms=3600, end_ms=4000),
        WordTimestamp(word="drive", start_ms=4000, end_ms=4400),
        WordTimestamp(word="volume", start_ms=4400, end_ms=5200),
        WordTimestamp(word="fast.", start_ms=5200, end_ms=6100),
    ]
    beats = _split_words_into_visual_beats(words, total_ms=6300, raw_splice_times_ms=[])
    assert len(beats) == 2
    assert beats[0][2].endswith("miss.")
    assert (beats[0][1] - beats[0][0]) >= 2800


def test_four_act_grammar_and_speaker_payoff_return(tmp_path: Path) -> None:
    from src.agents.researcher import ResearchDossier
    from src.audio.aroll_editor import _ensure_four_act_beats, plan_aroll_storyboard
    from src.core.config import load_settings
    from src.core.schema import PrimitiveType

    sample_words = [
        ("Most", 0, 350), ("people", 350, 750), ("miss", 750, 1200), ("this.", 1200, 1700),
        ("People", 1900, 2300), ("think", 2300, 2700), ("discount", 2700, 3300), ("stores", 3300, 3800), ("barely", 3800, 4400), ("earn.", 4400, 5000),
        ("Low", 5200, 5600), ("prices", 5600, 6200), ("are", 6200, 6600), ("actually", 6600, 7200),
        ("part", 7200, 7800), ("of", 7800, 8200), ("how", 8200, 8800), ("it", 8800, 9200), ("makes", 9200, 9800), ("money.", 9800, 10600),
    ]
    words = [WordTimestamp(word=w, start_ms=s, end_ms=e) for w, s, e in sample_words]
    raw_beats = _split_words_into_visual_beats(words, total_ms=10750, raw_splice_times_ms=[])
    four_beats = _ensure_four_act_beats(raw_beats, words, total_ms=10750, raw_splice_times_ms=[])
    assert len(four_beats) == 4
    assert all((b[1] - b[0]) >= 1700 for b in four_beats)

    settings = load_settings("magnates_dark")
    settings.api_keys = {"GEMINI_API_KEY": "", "GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "OLLAMA_MODEL": "off"}
    dossier = ResearchDossier(
        topic="How Discount Giants Scale",
        domain="finance_business",
        summary="High inventory velocity turns low prices into bulk profit.",
        entities=["Discount Stores", "Retail"],
    )
    slices = [tmp_path / f"aroll_b0{i+1}.mp4" for i in range(4)]
    plan = plan_aroll_storyboard(
        title="How Discount Giants Scale",
        notes="",
        visual_beats=four_beats,
        dossier=dossier,
        beat_slice_paths=slices,
        matte_frames=[],
        face_y=0.42,
        settings=settings,
    )
    assert [b.primitive for b in plan.beats] == [
        PrimitiveType.AROLL_CUTOUT_HOOK,
        PrimitiveType.AROLL_PUNCH_HUD,
        PrimitiveType.SCENE_DIAGRAM,
        PrimitiveType.AROLL_PUNCH_HUD,
    ]
    assert plan.beats[1].params.get("layout_variant") == "split_50_50"
    assert plan.beats[3].params.get("layout_variant") == "minimal_tag"
    assert plan.beats[0].params.get("matte_fps") == 60.0


def test_synced_aroll_pts_offset_and_zero_cut_drift(tmp_path: Path) -> None:
    import subprocess
    from src.audio.aroll_editor import (
        CutInterval,
        _audio_pts_sync_filter,
        _snap_beats_to_frame_grid,
        build_tight_aroll_master,
        probe_video_info,
    )

    pos_flt = _audio_pts_sync_filter(0.0, 0.0671)
    assert "adelay=67.100:all=1" in pos_flt
    neg_flt = _audio_pts_sync_filter(0.050, 0.0)
    assert "atrim=start=0.050000" in neg_flt

    snapped = _snap_beats_to_frame_grid(
        [(0, 3810, "a", False), (3810, 6590, "b", False), (6590, 10670, "c", False)],
        total_ms=10670,
        fps=60,
    )
    assert snapped[0][1] % 50 == 0 and snapped[1][1] % 50 == 0 and snapped[-1][1] == 10670

    raw_mp4 = tmp_path / "raw_sync.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=navy:s=320x480:r=30:d=3.0",
            "-itsoffset", "0.067", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3.0",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            str(raw_mp4),
        ],
        check=True,
    )
    clean_mp4 = tmp_path / "clean.mp4"
    clean_wav = tmp_path / "clean.wav"
    spans = build_tight_aroll_master(
        raw_mp4,
        [CutInterval(start_ms=0, end_ms=1200, text="one"), CutInterval(start_ms=1500, end_ms=2700, text="two", had_stumble_cut=True)],
        clean_mp4,
        clean_wav,
        target_w=320,
        target_h=480,
        fps=60,
    )
    v_info = probe_video_info(clean_mp4)
    w_dur = float(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(clean_wav)],
            text=True,
        ).strip()
    )
    assert abs((v_info["duration_ms"] / 1000.0) - w_dur) <= 0.017
    assert spans == [(0, 1200, "one", False), (1200, 2400, "two", True)]
