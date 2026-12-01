"""Tests for Milestone 1 audio synthesis, alignment, beat indexing, and LUFS mixing."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from src.audio.music_indexer import ensure_procedural_sfx, index_music_library
from src.audio.sound_mixer import measure_loudness, mix_soundscape
from src.core.config import load_settings
from src.core.schema import SfxCue


def test_sfx_music_and_loudness_mix(tmp_path: Path) -> None:
    settings = load_settings()
    sfx_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.sfx_dir)
    music_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.music_dir)

    sfx_map = ensure_procedural_sfx(sfx_dir)
    for req in ("sub_boom", "whip_whoosh", "zoom_swoosh", "flash_shutter", "cash_chime", "glitch_zap", "riser_short", "caption_tick"):
        assert req in sfx_map and sfx_map[req].exists()

    from src.audio.sound_mixer import _enforce_sfx_density

    dense_cues = [
        SfxCue(name="caption_tick", at_ms=500, gain_db=-14.0),
        SfxCue(name="sub_boom", at_ms=600, gain_db=-8.0),
        SfxCue(name="sub_drop", at_ms=900, gain_db=-8.5),  # should be dropped due to 1300ms sub separation
        SfxCue(name="whip_whoosh", at_ms=2500, gain_db=-9.5),
    ]
    filtered = _enforce_sfx_density(dense_cues, max_per_10s=7)
    assert any(c.name == "sub_boom" for c in filtered)
    assert not any(c.name == "sub_drop" for c in filtered)
    assert any(c.name == "whip_whoosh" for c in filtered)

    tracks = index_music_library(music_dir)
    assert len(tracks) >= 1
    assert tracks[0]["bpm"] > 0

    # Create a 5-second synthetic speech-like signal for deterministic mixer testing
    sr = 24000
    t = np.linspace(0, 5.0, int(sr * 5.0), endpoint=False)
    voice_sim = (
        0.25 * np.sin(2 * np.pi * 155 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 3.5 * t))
        + 0.10 * np.sin(2 * np.pi * 310 * t)
    ).astype(np.float32)
    narration_wav = tmp_path / "narration.wav"
    sf.write(str(narration_wav), voice_sim, sr, subtype="PCM_16")

    cues = [
        SfxCue(name="sub_boom", at_ms=200, gain_db=-8.0),
        SfxCue(name="whoosh_deep", at_ms=2400, gain_db=-9.0),
    ]
    out_wav = tmp_path / "mix.wav"
    mix_soundscape(narration_wav, out_wav, cues, settings)
    assert out_wav.exists()

    integrated, true_peak = measure_loudness(out_wav)
    assert -15.8 <= integrated <= -12.2, f"Unexpected LUFS: {integrated}"
    assert true_peak <= -0.8, f"True peak too hot: {true_peak}"
