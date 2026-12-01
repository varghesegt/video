"""Music beat-grid indexer (librosa) and procedural CC0 SFX/music bed synthesizer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf

SUPPORTED_AUDIO_EXTS = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}


def _stereo_shape(samples: np.ndarray, width_samples: int = 160, fade_ms: int = 6, sr: int = 48000) -> np.ndarray:
    """Apply smooth edge fades and subtle stereo Haas widening so SFX sit cleanly in wide stereo field."""
    n = samples.size
    if n == 0:
        return np.zeros((0, 2), dtype=np.float32)
    f_len = min(n // 4, max(8, int(sr * fade_ms / 1000)))
    shaped = samples.astype(np.float64, copy=True)
    shaped[:f_len] *= np.linspace(0.0, 1.0, f_len)
    shaped[-f_len:] *= np.linspace(1.0, 0.0, f_len)
    peak = float(np.max(np.abs(shaped)))
    norm = shaped / max(peak, 1e-6) * 0.85
    if width_samples > 0 and n > width_samples:
        right = np.concatenate([np.zeros(width_samples, dtype=np.float64), norm[:-width_samples]]) * 0.96
    else:
        right = norm
    return np.column_stack([norm, right]).astype(np.float32)


def ensure_procedural_sfx(sfx_dir: Path) -> dict[str, Path]:
    """Generate clean stereo studio CC0 SFX assets if missing or pre-v2."""
    sfx_dir.mkdir(parents=True, exist_ok=True)
    sr = 48000
    stamp_file = sfx_dir / ".sfx_v2.stamp"
    upgrade_all = not stamp_file.exists()
    created: dict[str, Path] = {}

    def _save(name: str, samples: np.ndarray, stereo_spread: int = 140) -> None:
        path = sfx_dir / f"{name}.wav"
        created[name] = path
        if path.exists() and not upgrade_all:
            return
        sf.write(str(path), _stereo_shape(samples, width_samples=stereo_spread, sr=sr), sr, subtype="PCM_16")

    # 1. sub_boom (deep cinematic 68Hz -> 30Hz drop with warm low-mid click)
    t = np.linspace(0, 1.35, int(sr * 1.35), endpoint=False)
    freq = 68.0 * np.exp(-2.4 * t) + 29.0
    phase = 2 * np.pi * np.cumsum(freq) / sr
    env = np.minimum(1.0, t / 0.012) * np.exp(-2.8 * t)
    sub_click = np.sin(2 * np.pi * 190 * t) * np.exp(-55 * t) * 0.22
    _save("sub_boom", np.sin(phase) * env + sub_click, stereo_spread=60)

    # 2. whoosh_deep (warm low-mid swept airflow with sweeping resonant peak)
    t = np.linspace(0, 0.72, int(sr * 0.72), endpoint=False)
    rng = np.random.default_rng(42)
    noise = rng.normal(0, 1, t.size)
    smooth = np.convolve(noise, np.hanning(95) / np.sum(np.hanning(95)), mode="same")
    sweep_tone = np.sin(2 * np.pi * np.cumsum(110.0 + 260.0 * np.sin(np.pi * t / 0.72)) / sr) * 0.18
    env = np.sin(np.pi * (t / 0.72)) ** 1.5
    _save("whoosh_deep", (smooth * 2.2 + sweep_tone) * env, stereo_spread=240)

    # 3. whoosh_soft (silky mid-band editorial slide)
    t = np.linspace(0, 0.38, int(sr * 0.38), endpoint=False)
    smooth = np.convolve(rng.normal(0, 1, t.size), np.hanning(49) / np.sum(np.hanning(49)), mode="same")
    env = np.sin(np.pi * (t / 0.38)) ** 1.8
    _save("whoosh_soft", smooth * env * 2.0, stereo_spread=200)

    # 4. camera_shutter (crisp double mechanical leaf click)
    t = np.linspace(0, 0.18, int(sr * 0.18), endpoint=False)
    c1 = (np.exp(-190 * t) * rng.normal(0, 1, t.size) + 0.35 * np.sin(2 * np.pi * 1200 * t) * np.exp(-140 * t))
    c2 = np.exp(-210 * np.maximum(0, t - 0.052)) * (t >= 0.052) * rng.normal(0, 1, t.size)
    _save("camera_shutter", c1 * 0.8 + c2 * 0.65, stereo_spread=110)

    # 5. paper_slap (snappy organic card impact + linen flick)
    t = np.linspace(0, 0.26, int(sr * 0.26), endpoint=False)
    thump = np.sin(2 * np.pi * 145 * t) * np.exp(-34 * t)
    rustle = np.convolve(rng.normal(0, 1, t.size), np.hanning(29) / 14.5, mode="same") * np.exp(-20 * t)
    _save("paper_slap", thump * 0.7 + rustle * 0.52, stereo_spread=160)

    # 6. marker_swipe (textured felt highlighter drag)
    t = np.linspace(0, 0.40, int(sr * 0.40), endpoint=False)
    diff = np.convolve(np.diff(rng.normal(0, 1, t.size), prepend=0.0), np.hanning(11) / 5.5, mode="same")
    env = np.sin(np.pi * (t / 0.40)) ** 1.25
    _save("marker_swipe", diff * env * 0.55, stereo_spread=180)

    # 7. ticker_rise (warm glass marimba ascending telemetry arpeggio)
    t = np.linspace(0, 0.48, int(sr * 0.48), endpoint=False)
    sig = np.zeros_like(t)
    for idx, f in enumerate((523.25, 659.25, 783.99, 1046.5)):
        start = int(idx * 0.095 * sr)
        dur = min(t.size - start, int(0.11 * sr))
        if dur > 0:
            lt = np.linspace(0, dur / sr, dur, endpoint=False)
            sig[start : start + dur] += (np.sin(2 * np.pi * f * lt) + 0.25 * np.sin(4 * np.pi * f * lt)) * np.exp(-38 * lt)
    _save("ticker_rise", sig * 0.55, stereo_spread=180)

    # 8. ui_pop (velvety bubble pop)
    t = np.linspace(0, 0.14, int(sr * 0.14), endpoint=False)
    freq = 290.0 + 410.0 * np.exp(-48 * t)
    phase = 2 * np.pi * np.cumsum(freq) / sr
    _save("ui_pop", np.sin(phase) * np.exp(-32 * t), stereo_spread=120)

    # 9. marimba_pop (warm wooden mallet tap for diagrams/charts)
    t = np.linspace(0, 0.24, int(sr * 0.24), endpoint=False)
    m_fund = np.sin(2 * np.pi * 440.0 * t) * np.exp(-22 * t)
    m_over = 0.22 * np.sin(2 * np.pi * 1760.0 * t) * np.exp(-70 * t)
    _save("marimba_pop", m_fund + m_over, stereo_spread=150)

    # 10. page_turn (silky broadsheet linen turn)
    t = np.linspace(0, 0.34, int(sr * 0.34), endpoint=False)
    smooth_pt = np.convolve(rng.normal(0, 1, t.size), np.hanning(39) / 19.5, mode="same")
    env_pt = np.sin(np.pi * (t / 0.34)) ** 1.4
    _save("page_turn", smooth_pt * env_pt * 0.9, stereo_spread=210)

    # 11. pencil_underline (gentle graphite stroke)
    t = np.linspace(0, 0.30, int(sr * 0.30), endpoint=False)
    raw_pu = np.convolve(np.diff(rng.normal(0, 1, t.size), prepend=0.0), np.hanning(15) / 7.5, mode="same")
    env_pu = np.sin(np.pi * (t / 0.30)) ** 1.3
    _save("pencil_underline", raw_pu * env_pu * 0.35, stereo_spread=170)

    # 12. air_whoosh (soft airy glide with zero sub mud)
    t = np.linspace(0, 0.45, int(sr * 0.45), endpoint=False)
    raw_aw = np.convolve(rng.normal(0, 1, t.size), np.hanning(51) / 25.5, mode="same")
    env_aw = np.sin(np.pi * (t / 0.45)) ** 2.0
    _save("air_whoosh", raw_aw * env_aw * 1.4, stereo_spread=260)

    # 13. data_blip (clean dual-sine cyber-HUD telemetry ping)
    t = np.linspace(0, 0.16, int(sr * 0.16), endpoint=False)
    sig_db = (np.sin(2 * np.pi * 880.0 * t) + 0.35 * np.sin(2 * np.pi * 1320.0 * t)) * np.exp(-38 * t)
    _save("data_blip", sig_db * 0.6, stereo_spread=130)

    # 14. typewriter_click (crisp dossier keystroke)
    t = np.linspace(0, 0.11, int(sr * 0.11), endpoint=False)
    sig_tc = rng.normal(0, 1, t.size) * np.exp(-170 * t) + 0.4 * np.sin(2 * np.pi * 250 * t) * np.exp(-62 * t)
    _save("typewriter_click", sig_tc * 0.85, stereo_spread=90)

    # 15. sub_drop (modern documentary bass punch)
    t = np.linspace(0, 0.90, int(sr * 0.90), endpoint=False)
    drop_f = 94.0 * np.exp(-5.2 * t) + 33.0
    drop_p = 2 * np.pi * np.cumsum(drop_f) / sr
    drop_hit = np.sin(drop_p) * np.minimum(1.0, t / 0.008) * np.exp(-3.6 * t)
    drop_click = rng.normal(0, 1, t.size) * np.exp(-120 * t) * 0.22
    _save("sub_drop", drop_hit + drop_click, stereo_spread=55)

    # 16. tension_riser (0.85s upward orchestral harmonic swell)
    t = np.linspace(0, 0.85, int(sr * 0.85), endpoint=False)
    rise_f = 150.0 + 540.0 * (t / 0.85) ** 2.2
    rise_p = 2 * np.pi * np.cumsum(rise_f) / sr
    rise_env = (t / 0.85) ** 1.7 * np.exp(-14.0 * np.maximum(0, t - 0.78))
    _save("tension_riser", (np.sin(rise_p) * 0.55 + np.sin(rise_p * 1.5) * 0.25) * rise_env, stereo_spread=240)

    # 17. clock_tick (horological wooden/metal tick)
    t = np.linspace(0, 0.08, int(sr * 0.08), endpoint=False)
    _save("clock_tick", (np.sin(2 * np.pi * 1650 * t) * 0.5 + rng.normal(0, 1, t.size) * 0.35) * np.exp(-120 * t), stereo_spread=100)

    # 18. whip_whoosh (razor-tight Doppler whip pan peaking cleanly at 52% duration)
    t = np.linspace(0, 0.26, int(sr * 0.26), endpoint=False)
    whip_noise = np.convolve(rng.normal(0, 1, t.size), np.hanning(33) / 16.5, mode="same")
    whip_tone = np.sin(2 * np.pi * np.cumsum(160.0 + 480.0 * np.sin(np.pi * t / 0.26)) / sr) * 0.28
    whip_env = (np.sin(np.pi * (t / 0.26)) ** 1.9) * np.exp(-2.2 * np.abs(t - 0.135))
    _save("whip_whoosh", (whip_noise * 2.4 + whip_tone) * whip_env, stereo_spread=320)

    # 19. zoom_swoosh (rising glassy suction whip into subtle low punch)
    t = np.linspace(0, 0.30, int(sr * 0.30), endpoint=False)
    z_f = 190.0 + 620.0 * ((t / 0.30) ** 2.0)
    z_tone = np.sin(2 * np.pi * np.cumsum(z_f) / sr) * 0.24
    z_air = np.convolve(rng.normal(0, 1, t.size), np.hanning(31) / 15.5, mode="same") * 1.8
    z_env = ((t / 0.30) ** 1.35) * np.exp(-11.0 * np.maximum(0, t - 0.22))
    _save("zoom_swoosh", (z_air + z_tone) * z_env, stereo_spread=280)

    # 20. flash_shutter (crisp high-fashion camera flash + silky air wash)
    t = np.linspace(0, 0.22, int(sr * 0.22), endpoint=False)
    f_snap = (rng.normal(0, 1, t.size) * np.exp(-145 * t) + 0.45 * np.sin(2 * np.pi * 2200 * t) * np.exp(-95 * t))
    f_tail = np.convolve(rng.normal(0, 1, t.size), np.hanning(41) / 20.5, mode="same") * np.exp(-14 * t) * 0.45
    _save("flash_shutter", f_snap * 0.75 + f_tail, stereo_spread=190)

    # 21. cash_chime (refined luxury dual-note profit harmonic chime, soft shimmer)
    t = np.linspace(0, 0.28, int(sr * 0.28), endpoint=False)
    ch1 = (np.sin(2 * np.pi * 987.77 * t) + 0.25 * np.sin(2 * np.pi * 1975.5 * t)) * np.exp(-24 * t)
    t2 = np.maximum(0.0, t - 0.055)
    ch2 = ((t >= 0.055) * (np.sin(2 * np.pi * 1318.5 * t2) + 0.25 * np.sin(2 * np.pi * 2637.0 * t2)) * np.exp(-18 * t2))
    _save("cash_chime", ch1 * 0.65 + ch2 * 0.80, stereo_spread=220)

    # 22. glitch_zap (short cyber/crisis chromatic tear transient)
    t = np.linspace(0, 0.16, int(sr * 0.16), endpoint=False)
    gz_f = 920.0 * np.exp(-18.0 * t) + 120.0
    gz_wave = np.tanh(2.2 * np.sin(2 * np.pi * np.cumsum(gz_f) / sr)) * 0.45
    gz_bit = np.sign(np.sin(2 * np.pi * 420 * t)) * rng.normal(0, 0.25, t.size) * np.exp(-45 * t)
    _save("glitch_zap", (gz_wave + gz_bit) * np.exp(-26 * t), stereo_spread=340)

    # 23. riser_short (0.55s silky tension lift leading straight into a reveal cut)
    t = np.linspace(0, 0.55, int(sr * 0.55), endpoint=False)
    rs_air = np.convolve(rng.normal(0, 1, t.size), np.hanning(45) / 22.5, mode="same")
    rs_tone = np.sin(2 * np.pi * np.cumsum(220.0 + 660.0 * (t / 0.55) ** 2.4) / sr) * 0.30
    rs_env = ((t / 0.55) ** 2.1) * np.exp(-18.0 * np.maximum(0, t - 0.50))
    _save("riser_short", (rs_air * 1.3 + rs_tone) * rs_env, stereo_spread=260)

    # 24. caption_tick (ultra-soft muffled glass tap for kinetic caption pop words)
    t = np.linspace(0, 0.075, int(sr * 0.075), endpoint=False)
    ct_f = 540.0 + 280.0 * np.exp(-90 * t)
    _save("caption_tick", np.sin(2 * np.pi * np.cumsum(ct_f) / sr) * np.exp(-75 * t), stereo_spread=80)

    stamp_file.write_text("sfx_v2_stereo\n", encoding="utf-8")
    return created


def _warm_pad_chord(lt: np.ndarray, freqs: list[float], detune_hz: float = 0.45) -> tuple[np.ndarray, np.ndarray]:
    """Generate a stereo warm detuned pad + soft octave harmonics."""
    sig_l = np.zeros_like(lt)
    sig_r = np.zeros_like(lt)
    for idx_n, f in enumerate(freqs):
        w = 0.24 / (idx_n * 0.25 + 1.0)
        sig_l += w * (np.sin(2 * np.pi * (f - detune_hz) * lt) + 0.28 * np.sin(2 * np.pi * (f * 2.0) * lt))
        sig_r += w * (np.sin(2 * np.pi * (f + detune_hz) * lt) + 0.28 * np.sin(2 * np.pi * (f * 2.0) * lt))
    return sig_l, sig_r


def _soft_stereo_delay(sig_l: np.ndarray, sig_r: np.ndarray, sr: int, delay_ms: int = 185, feedback: float = 0.28) -> tuple[np.ndarray, np.ndarray]:
    """Add subtle ping-pong echo taps for spaciousness without muddying narration."""
    d = int(sr * (delay_ms / 1000.0))
    if d <= 0 or d >= sig_l.size:
        return sig_l, sig_r
    out_l = sig_l.copy()
    out_r = sig_r.copy()
    out_l[d:] += sig_r[:-d] * feedback
    out_r[d:] += sig_l[:-d] * feedback
    d2 = min(sig_l.size - 1, d * 2)
    if d2 > d:
        out_l[d2:] += sig_l[:-d2] * (feedback * 0.45)
        out_r[d2:] += sig_r[:-d2] * (feedback * 0.45)
    return out_l, out_r


def ensure_cyber_synth_bed(music_dir: Path) -> Path:
    """Synthesize a crisp 124 BPM futuristic cyber-arpeggio + chord progression bed."""
    music_dir.mkdir(parents=True, exist_ok=True)
    out_path = music_dir / "cyber_pulse_124bpm.wav"
    if out_path.exists():
        return out_path

    sr = 48000
    bpm = 124.0
    beat_sec = 60.0 / bpm
    step_sec = beat_sec / 2.0  # 8th notes
    bar_sec = beat_sec * 4.0
    # 4-bar minor progression: Am -> F -> C -> G (repeated twice = 64 8th notes)
    prog = [
        (55.00, [220.00, 261.63, 329.63, 440.00]),
        (43.65, [174.61, 220.00, 261.63, 349.23]),
        (65.41, [196.00, 261.63, 329.63, 392.00]),
        (49.00, [196.00, 246.94, 293.66, 392.00]),
    ]
    total_steps = 64
    total_sec = total_steps * step_sec
    t = np.linspace(0, total_sec, int(sr * total_sec), endpoint=False)
    sig_l = np.zeros_like(t)
    sig_r = np.zeros_like(t)
    rng = np.random.default_rng(124)

    for b_idx in range(8):
        bass_f, chord_f = prog[b_idx % len(prog)]
        s0 = b_idx * bar_sec
        s1 = (b_idx + 1) * bar_sec
        mask = (t >= s0) & (t < s1)
        lt = t[mask] - s0
        pad_l, pad_r = _warm_pad_chord(lt, chord_f[:3], detune_hz=0.55)
        pad_env = np.minimum(1.0, lt / 0.12) * (0.72 + 0.28 * np.sin(2 * np.pi * lt / bar_sec))
        # Rich octave bassline pulsing on quarter/eighth feel
        bass_pulse = 0.55 + 0.45 * np.exp(-5.0 * (lt % step_sec))
        bass = (0.30 * np.sin(2 * np.pi * bass_f * lt) + 0.12 * np.sin(2 * np.pi * (bass_f * 2.0) * lt)) * bass_pulse
        sig_l[mask] += pad_l * pad_env * 0.45 + bass
        sig_r[mask] += pad_r * pad_env * 0.45 + bass

    for idx in range(total_steps):
        s0 = idx * step_sec
        s1 = (idx + 1) * step_sec
        mask = (t >= s0) & (t < s1)
        lt = t[mask] - s0
        _, chord_f = prog[(idx // 8) % len(prog)]
        f = chord_f[idx % len(chord_f)]
        env = np.minimum(1.0, lt / 0.006) * np.exp(-9.0 * lt)
        pluck = (0.20 * np.sin(2 * np.pi * f * lt) + 0.08 * np.sin(2 * np.pi * (f * 2.0) * lt)) * env
        pan = 0.62 if idx % 2 == 0 else 0.38
        sig_l[mask] += pluck * (1.15 - pan)
        sig_r[mask] += pluck * (0.15 + pan)
        # Soft kick on downbeats & subtle brushed hat on offbeats
        if idx % 4 == 0:
            kick = 0.28 * np.sin(2 * np.pi * (95.0 * np.exp(-18.0 * lt) + 46.0) * lt) * np.exp(-16.0 * lt)
            sig_l[mask] += kick
            sig_r[mask] += kick
        elif idx % 2 == 1:
            hat = rng.normal(0, 1, lt.size) * np.exp(-48.0 * lt) * 0.045
            sig_l[mask] += hat * 0.8
            sig_r[mask] += hat * 1.1

    sig_l, sig_r = _soft_stereo_delay(sig_l, sig_r, sr, delay_ms=int(step_sec * 750), feedback=0.26)
    fade_n = int(sr * 0.1)
    sig_l[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_r[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_l[-fade_n:] *= np.linspace(1, 0, fade_n)
    sig_r[-fade_n:] *= np.linspace(1, 0, fade_n)
    stereo = np.tanh(np.column_stack([sig_l, sig_r]) * 1.1).astype(np.float32) * 0.52
    sf.write(str(out_path), stereo, sr, subtype="PCM_16")
    return out_path


def ensure_noir_ambient_bed(music_dir: Path) -> Path:
    """Synthesize a sparse 72 BPM dark-noir piano & evolving drone bed for mystery/history."""
    music_dir.mkdir(parents=True, exist_ok=True)
    out_path = music_dir / "noir_ambient_72bpm.wav"
    if out_path.exists():
        return out_path

    sr = 48000
    total_sec = 24.0
    t = np.linspace(0, total_sec, int(sr * total_sec), endpoint=False)
    pad_l, pad_r = _warm_pad_chord(t, [65.41, 98.00, 155.56, 233.08], detune_hz=0.35)
    swell = 0.65 + 0.35 * np.sin(2 * np.pi * (t / 6.0))
    sig_l = pad_l * swell * 0.70
    sig_r = pad_r * swell * 0.70

    # Felt piano motif with soft room harmonics
    notes = [(0.6, 261.63), (3.6, 311.13), (6.8, 293.66), (10.2, 246.94), (13.6, 261.63), (17.2, 196.00), (20.4, 233.08)]
    for n_idx, (note_t, f) in enumerate(notes):
        mask = t >= note_t
        lt = t[mask] - note_t
        env = np.minimum(1.0, lt / 0.018) * np.exp(-0.75 * lt)
        tone = (0.24 * np.sin(2 * np.pi * f * lt) + 0.07 * np.sin(2 * np.pi * (f * 2.0) * lt) * np.exp(-2.5 * lt)) * env
        pan_l, pan_r = (0.95, 0.78) if n_idx % 2 == 0 else (0.78, 0.95)
        sig_l[mask] += tone * pan_l
        sig_r[mask] += tone * pan_r

    # Deep sparse pulse every 2.0s
    pulse_phase = t % 2.0
    sub_thump = 0.16 * np.sin(2 * np.pi * 55.0 * t) * np.exp(-7.0 * pulse_phase)
    sig_l += sub_thump
    sig_r += sub_thump

    sig_l, sig_r = _soft_stereo_delay(sig_l, sig_r, sr, delay_ms=260, feedback=0.32)
    fade_n = int(sr * 0.18)
    sig_l[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_r[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_l[-fade_n:] *= np.linspace(1, 0, fade_n)
    sig_r[-fade_n:] *= np.linspace(1, 0, fade_n)
    stereo = np.tanh(np.column_stack([sig_l, sig_r]) * 1.05).astype(np.float32) * 0.50
    sf.write(str(out_path), stereo, sr, subtype="PCM_16")
    return out_path


def ensure_warm_lofi_bed(music_dir: Path) -> Path:
    """Synthesize a warm 92 BPM Rhodes major-7th lo-fi groove with bassline & brushed percussion."""
    music_dir.mkdir(parents=True, exist_ok=True)
    out_path = music_dir / "warm_lofi_92bpm.wav"
    if out_path.exists():
        return out_path

    sr = 48000
    bpm = 92.0
    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0
    chords = [
        (87.31, [174.61, 220.00, 261.63, 329.63]),  # Fmaj7
        (82.41, [164.81, 196.00, 246.94, 293.66]),  # Em7
        (73.42, [146.83, 174.61, 220.00, 261.63]),  # Dm7
        (65.41, [130.81, 164.81, 196.00, 246.94]),  # Cmaj7
    ]
    bars_total = len(chords) * 2
    total_sec = bar_sec * bars_total
    t = np.linspace(0, total_sec, int(sr * total_sec), endpoint=False)
    sig_l = np.zeros_like(t)
    sig_r = np.zeros_like(t)
    rng = np.random.default_rng(92)

    for b_idx in range(bars_total):
        bass_f, chord = chords[b_idx % len(chords)]
        start_s = b_idx * bar_sec
        end_s = (b_idx + 1) * bar_sec
        mask = (t >= start_s) & (t < end_s)
        lt = t[mask] - start_s

        # Rhodes chord with stereo tremolo & warm bell harmonics
        env = np.minimum(1.0, lt / 0.035) * np.exp(-0.48 * lt)
        trem_l = 0.85 + 0.15 * np.sin(2 * np.pi * 3.4 * lt)
        trem_r = 0.85 + 0.15 * np.cos(2 * np.pi * 3.4 * lt)
        c_l, c_r = _warm_pad_chord(lt, chord, detune_hz=0.45)

        # Warm electric bass on beats 1 and 2-and
        bass_env = np.exp(-3.2 * (lt % (beat_sec * 1.5)))
        bass = 0.24 * np.sin(2 * np.pi * bass_f * lt) * bass_env

        # Soft acoustic pizzicato motif + gentle lo-fi brush drums
        pizz_env = np.exp(-8.5 * (lt % (beat_sec * 2.0)))
        pizz = 0.11 * np.sin(2 * np.pi * (chord[2] * 2.0) * lt) * pizz_env

        kick_phase = lt % (beat_sec * 2.0)
        kick = 0.20 * np.sin(2 * np.pi * (82.0 * np.exp(-22.0 * kick_phase) + 48.0) * kick_phase) * np.exp(-15.0 * kick_phase)
        hat_phase = lt % (beat_sec * 0.5)
        hat = rng.normal(0, 1, lt.size) * np.exp(-55.0 * hat_phase) * 0.032

        sig_l[mask] = (c_l * env * trem_l) + bass + pizz * 0.85 + kick + hat * 0.75
        sig_r[mask] = (c_r * env * trem_r) + bass + pizz * 1.15 + kick + hat * 1.05

    sig_l, sig_r = _soft_stereo_delay(sig_l, sig_r, sr, delay_ms=195, feedback=0.22)
    fade_n = int(sr * 0.12)
    sig_l[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_r[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_l[-fade_n:] *= np.linspace(1, 0, fade_n)
    sig_r[-fade_n:] *= np.linspace(1, 0, fade_n)
    stereo = np.tanh(np.column_stack([sig_l, sig_r]) * 1.12).astype(np.float32) * 0.54
    sf.write(str(out_path), stereo, sr, subtype="PCM_16")
    return out_path


def ensure_fallback_dark_bed(music_dir: Path) -> Path:
    """Create a rich 120 BPM documentary tension bed (progression, ostinato, sub pulse)."""
    music_dir.mkdir(parents=True, exist_ok=True)
    out_path = music_dir / "mystery_dark_pulse_120bpm.wav"
    if out_path.exists():
        return out_path

    sr = 48000
    bpm = 120.0
    beat_sec = 60.0 / bpm
    bar_sec = beat_sec * 4.0
    # 4-bar D-minor cinematic progression: Dm -> Bb -> Gm -> A (repeated 4x = 32s)
    prog = [
        (73.42, [146.83, 220.00, 261.63, 349.23]),
        (58.27, [116.54, 174.61, 220.00, 293.66]),
        (49.00, [146.83, 196.00, 233.08, 293.66]),
        (55.00, [138.59, 164.81, 220.00, 277.18]),
    ]
    bars_total = 16
    duration_sec = bars_total * bar_sec
    t = np.linspace(0, duration_sec, int(sr * duration_sec), endpoint=False)
    sig_l = np.zeros_like(t)
    sig_r = np.zeros_like(t)
    rng = np.random.default_rng(120)

    for b_idx in range(bars_total):
        bass_f, chord = prog[b_idx % len(prog)]
        s0 = b_idx * bar_sec
        s1 = (b_idx + 1) * bar_sec
        mask = (t >= s0) & (t < s1)
        lt = t[mask] - s0

        pad_l, pad_r = _warm_pad_chord(lt, chord[:3], detune_hz=0.40)
        pad_swell = 0.68 + 0.32 * np.sin(2 * np.pi * lt / bar_sec)
        sub_bass = (0.30 * np.sin(2 * np.pi * bass_f * lt) + 0.14 * np.sin(2 * np.pi * (bass_f * 2.0) * lt))
        # Staccato 8th-note documentary tension ostinato
        eighth_phase = lt % (beat_sec * 0.5)
        ost_env = np.minimum(1.0, eighth_phase / 0.008) * np.exp(-10.0 * eighth_phase)
        ost = (0.16 * np.sin(2 * np.pi * chord[1] * lt) + 0.08 * np.sin(2 * np.pi * chord[3] * lt)) * ost_env
        # Low documentary heartbeat kick + soft tick on offbeats
        beat_phase = lt % beat_sec
        kick = 0.22 * np.sin(2 * np.pi * (78.0 * np.exp(-16.0 * beat_phase) + 44.0) * beat_phase) * np.exp(-12.0 * beat_phase)
        tick = rng.normal(0, 1, lt.size) * np.exp(-60.0 * eighth_phase) * 0.028

        sig_l[mask] = (pad_l * pad_swell * 0.58) + (sub_bass * 0.85) + ost * 0.9 + kick + tick * 0.7
        sig_r[mask] = (pad_r * pad_swell * 0.58) + (sub_bass * 0.85) + ost * 1.1 + kick + tick * 1.0

    sig_l, sig_r = _soft_stereo_delay(sig_l, sig_r, sr, delay_ms=250, feedback=0.25)
    fade_n = int(sr * 0.15)
    sig_l[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_r[:fade_n] *= np.linspace(0, 1, fade_n)
    sig_l[-fade_n:] *= np.linspace(1, 0, fade_n)
    sig_r[-fade_n:] *= np.linspace(1, 0, fade_n)
    stereo = np.tanh(np.column_stack([sig_l, sig_r]) * 1.08).astype(np.float32) * 0.54
    sf.write(str(out_path), stereo, sr, subtype="PCM_16")
    return out_path


def index_music_library(music_dir: Path) -> list[dict[str, Any]]:
    """Analyze all tracks in assets/music/ using librosa to extract BPM and beat timestamps."""
    import librosa

    ensure_fallback_dark_bed(music_dir)
    ensure_warm_lofi_bed(music_dir)
    ensure_cyber_synth_bed(music_dir)
    ensure_noir_ambient_bed(music_dir)
    tracks: list[dict[str, Any]] = []

    for audio_file in sorted(music_dir.iterdir(), key=lambda p: (0 if p.name.startswith("cc0_") else 1, p.name)):
        if audio_file.suffix.lower() not in SUPPORTED_AUDIO_EXTS:
            continue
        y, sr = librosa.load(str(audio_file), sr=22050, mono=True, duration=120.0)
        tempo, beat_frames = librosa.beat.beat_track(y=y, sr=sr)
        beat_times = librosa.frames_to_time(beat_frames, sr=sr)
        bpm = float(np.atleast_1d(tempo)[0]) if np.size(tempo) else 100.0
        full_duration_ms = int(round(librosa.get_duration(path=str(audio_file)) * 1000))

        stem_lower = audio_file.stem.lower()
        if any(k in stem_lower for k in ("warm", "lofi", "lo-fi", "rhodes", "acoustic", "calm")):
            mood = "warm_lofi"
        elif any(k in stem_lower for k in ("cyber", "synth", "tech", "future", "sci")):
            mood = "cyber_synth"
        elif any(k in stem_lower for k in ("noir", "ambient", "crime", "mystery_slow")):
            mood = "noir_ambient"
        elif any(k in stem_lower for k in ("crisis", "dark", "tension", "alarm")):
            mood = "crisis"
        elif any(k in stem_lower for k in ("rise", "momentum", "drive", "pulse")):
            mood = "momentum"
        elif any(k in stem_lower for k in ("resolve", "hope", "outro")):
            mood = "resolution"
        else:
            mood = "mystery"

        tracks.append(
            {
                "filename": audio_file.name,
                "path": str(audio_file.resolve()),
                "mood": mood,
                "bpm": round(bpm, 2),
                "duration_ms": full_duration_ms,
                "beat_times_ms": [int(round(bt * 1000)) for bt in beat_times[:400]],
            }
        )

    tracks.sort(key=lambda t: (0 if str(t.get("filename", "")).startswith("cc0_") else 1, str(t.get("filename", ""))))
    catalog_path = music_dir / "catalog.json"
    catalog_path.write_text(json.dumps(tracks, indent=2), encoding="utf-8")
    return tracks
