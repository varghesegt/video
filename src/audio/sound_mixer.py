"""3-track FFmpeg documentary soundscape mixer (voice -14 LUFS + sidechain music + CC0 SFX)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from src.audio.music_indexer import ensure_fallback_dark_bed, ensure_procedural_sfx, index_music_library
from src.core.config import AppSettings
from src.core.schema import MusicCue, SfxCue

EBUR_SUMMARY_I_RE = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?)\s+LUFS", re.MULTILINE)
EBUR_SUMMARY_TP_RE = re.compile(r"^\s*True peak:\s*\n?\s*Peak:\s*(-?\d+(?:\.\d+)?)\s+dBFS", re.MULTILINE)


def measure_loudness(audio_path: Path) -> tuple[float, float]:
    """Measure integrated LUFS and true peak (dBTP) using FFmpeg ebur128."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(audio_path),
            "-af",
            "ebur128=peak=true",
            "-f",
            "null",
            "-",
        ],
        text=True,
        capture_output=True,
        check=True,
    )
    stderr = proc.stderr
    # Grab last Summary block matches
    i_matches = EBUR_SUMMARY_I_RE.findall(stderr)
    tp_matches = EBUR_SUMMARY_TP_RE.findall(stderr)
    integrated = float(i_matches[-1]) if i_matches else -24.0
    true_peak = float(tp_matches[-1]) if tp_matches else -3.0
    return integrated, true_peak


def _enforce_sfx_density(cues: list[SfxCue], max_per_10s: int) -> list[SfxCue]:
    """Enforce rolling 10s SFX cap while preventing heavy sub-bass collision and duplicate SFX spam."""
    heavy_sub = {"sub_boom", "sub_drop"}
    # Prioritize louder structural/impact cues first, then chronological order
    prioritized = sorted(cues, key=lambda c: (-c.gain_db, c.at_ms))
    kept: list[SfxCue] = []
    for cue in prioritized:
        if any(prev.name == cue.name and abs(cue.at_ms - prev.at_ms) < 380 for prev in kept):
            continue
        if cue.name in heavy_sub and any(prev.name in heavy_sub and abs(cue.at_ms - prev.at_ms) < 1300 for prev in kept):
            continue
        window_count = sum(1 for prev in kept if abs(cue.at_ms - prev.at_ms) < 5000)
        if window_count < max_per_10s:
            kept.append(cue)
    return sorted(kept, key=lambda c: c.at_ms)


def mix_soundscape(
    narration_wav: Path,
    output_wav: Path,
    sfx_cues: list[SfxCue],
    settings: AppSettings,
    music_path: Path | None = None,
    tail_pad_ms: int = 800,
    music_cues: list[MusicCue] | None = None,
) -> Path:
    """Mix voice (-14 LUFS), multi-act sidechain-ducked music stems, twist dips, and word-synced SFX."""
    music_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.music_dir)
    sfx_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.sfx_dir)
    sfx_map = ensure_procedural_sfx(sfx_dir)

    if music_path is None:
        catalog_file = music_dir / "catalog.json"
        if not catalog_file.exists():
            tracks = index_music_library(music_dir)
        else:
            tracks = json.loads(catalog_file.read_text(encoding="utf-8"))
        desired_mood = str(settings.theme.audio_overrides.get("music_mood", "")).strip().lower()
        chosen = next((t for t in tracks if t.get("mood") == desired_mood), None) if desired_mood else None
        if desired_mood and not chosen:
            tracks = index_music_library(music_dir)
            chosen = next((t for t in tracks if t.get("mood") == desired_mood), None)
        if chosen:
            music_path = Path(chosen["path"])
        elif tracks:
            music_path = Path(tracks[0]["path"])
        else:
            music_path = ensure_fallback_dark_bed(music_dir)

    # Probe narration duration
    probe = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(narration_wav),
        ],
        text=True,
    ).strip()
    total_dur_sec = max(1.0, float(probe) + (tail_pad_ms / 1000.0))

    loud_cfg = settings.audio.loudness
    music_cfg = settings.audio.music
    sfx_cfg = settings.audio.sfx

    target_i = float(loud_cfg.get("target_lufs", -14.0))
    target_tp = float(loud_cfg.get("true_peak_db", -1.5))
    target_lra = float(loud_cfg.get("lra", 7.0))

    music_vol_db = float(settings.theme.audio_overrides.get("music_volume_db", music_cfg.get("default_volume_db", -14.0)))
    duck_thresh = float(music_cfg.get("duck_threshold", 0.018))
    duck_ratio = float(music_cfg.get("duck_ratio", 6.0))
    duck_attack = int(music_cfg.get("duck_attack_ms", 60))
    duck_release = int(music_cfg.get("duck_release_ms", 420))

    max_sfx = int(sfx_cfg.get("max_sfx_per_10s", 2))
    filtered_cues = _enforce_sfx_density(sfx_cues, max_sfx)
    valid_cues = [c for c in filtered_cues if (sfx_dir / f"{c.name}.wav").exists() or c.name in sfx_map]
    active_acts = [
        mc for mc in (music_cues or [])
        if mc.track_path and Path(mc.track_path).exists() and mc.end_ms > mc.start_ms
    ]
    use_multi_act = len(active_acts) >= 2 and len({str(a.track_path) for a in active_acts}) >= 2

    cmd: list[str] = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(narration_wav),
    ]

    filter_parts: list[str] = [
        (
            f"[0:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"apad=pad_dur={tail_pad_ms / 1000.0:.3f},"
            f"highpass=f=78,"
            f"equalizer=f=145:t=q:w=1.2:g=1.8,"
            f"equalizer=f=270:t=q:w=1.3:g=-1.8,"
            f"equalizer=f=3200:t=q:w=1.4:g=2.2,"
            f"equalizer=f=9000:t=q:w=1.2:g=1.4,"
            f"acompressor=threshold=-19dB:ratio=2.8:attack=10:release=135:makeup=1.5,"
            f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra},"
            f"asplit=2[voice_mix][voice_sc]"
        ),
    ]

    if use_multi_act:
        act_labels: list[str] = []
        input_idx = 1
        for act_i, act in enumerate(active_acts):
            act_dur = max(0.8, (act.end_ms - act.start_ms) / 1000.0)
            act_delay = max(0, act.start_ms)
            cmd.extend(["-stream_loop", "-1", "-t", f"{act_dur:.3f}", "-i", str(act.track_path)])
            lbl = f"[m_act_{act_i}]"
            fade_d = min(0.45, act_dur * 0.25)
            filter_parts.append(
                f"[{input_idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                f"afade=t=in:st=0:d={fade_d:.2f},"
                f"afade=t=out:st={max(0.0, act_dur - fade_d):.2f}:d={fade_d:.2f},"
                f"adelay={act_delay}|{act_delay}{lbl}"
            )
            act_labels.append(lbl)
            input_idx += 1

        # Optional crisp 320ms musical breath dip right before a crisis shift
        crisis_dips = [
            f"volume=0.20:enable='between(t,{max(0.1, a.start_ms / 1000.0 - 0.32):.2f},{a.start_ms / 1000.0:.2f})'"
            for a in active_acts[1:]
            if a.mood == "crisis"
        ]
        dip_chain = ("," + ",".join(crisis_dips)) if crisis_dips else ""
        filter_parts.append(
            f"{''.join(act_labels)}amix=inputs={len(act_labels)}:duration=longest:normalize=0,"
            f"equalizer=f=1800:t=q:w=0.8:g=-3.5,equalizer=f=3200:t=q:w=1.0:g=-3.0,"
            f"volume={music_vol_db}dB{dip_chain}[music_raw]"
        )
        sfx_start_idx = input_idx
    else:
        cmd.extend(["-stream_loop", "-1", "-t", f"{total_dur_sec:.3f}", "-i", str(music_path)])
        filter_parts.append(
            f"[1:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"equalizer=f=1800:t=q:w=0.8:g=-3.5,equalizer=f=3200:t=q:w=1.0:g=-3.0,"
            f"volume={music_vol_db}dB,"
            f"afade=t=in:st=0:d=0.6,"
            f"afade=t=out:st={max(0.0, total_dur_sec - 0.9):.3f}:d=0.9[music_raw]"
        )
        sfx_start_idx = 2

    filter_parts.append(
        f"[music_raw][voice_sc]sidechaincompress="
        f"threshold={duck_thresh}:ratio={max(duck_ratio, 6.5)}:attack={min(duck_attack, 35)}:release={min(duck_release, 360)}[music_ducked]"
    )

    for cue in valid_cues:
        cue_path = sfx_map.get(cue.name, sfx_dir / f"{cue.name}.wav")
        cmd.extend(["-i", str(cue_path)])

    mix_inputs = ["[voice_mix]", "[music_ducked]"]
    for idx, cue in enumerate(valid_cues, start=sfx_start_idx):
        lbl = f"[sfx_{idx}]"
        delay = max(0, cue.at_ms)
        filter_parts.append(
            f"[{idx}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
            f"afade=t=in:st=0:d=0.004,"
            f"volume={cue.gain_db}dB,adelay={delay}|{delay}{lbl}"
        )
        mix_inputs.append(lbl)

    mix_str = "".join(mix_inputs)
    n_inputs = len(mix_inputs)
    filter_parts.append(
        f"{mix_str}amix=inputs={n_inputs}:duration=first:normalize=0,"
        f"alimiter=limit=0.84:attack=3:release=45,"
        f"loudnorm=I={target_i}:TP={target_tp}:LRA={target_lra}[out_a]"
    )

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[out_a]",
            "-c:a",
            "pcm_s16le",
            "-ar",
            "48000",
            str(output_wav),
        ]
    )

    subprocess.run(cmd, check=True)
    return output_wav
