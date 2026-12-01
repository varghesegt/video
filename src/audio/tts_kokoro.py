"""Kokoro-82M narration synthesis with dramatic pause injection."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import soundfile as sf

from src.core.config import AppSettings
from src.core.vram_guard import gpu_stage

PAUSE_TAG_RE = re.compile(r"\[PAUSE:(\d+)ms\]", re.IGNORECASE)
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _split_segments(script_text: str, sentence_pause_ms: int, dramatic_pause_ms: int) -> list[tuple[str, int]]:
    """Split narration text into (spoken_text, trailing_pause_ms) chunks."""
    chunks: list[tuple[str, int]] = []
    # First split on explicit [PAUSE:NNNms] tags
    parts = PAUSE_TAG_RE.split(script_text.strip())
    i = 0
    while i < len(parts):
        text_block = parts[i].strip()
        explicit_pause = int(parts[i + 1]) if i + 1 < len(parts) else None
        if text_block:
            sentences = SENTENCE_SPLIT_RE.split(text_block)
            for idx, sent in enumerate(sentences):
                clean = sent.strip()
                if not clean:
                    continue
                is_last_in_block = idx == len(sentences) - 1
                if is_last_in_block and explicit_pause is not None:
                    pause = explicit_pause
                elif clean.endswith("...") or "—" in clean:
                    pause = dramatic_pause_ms
                else:
                    pause = sentence_pause_ms
                chunks.append((clean, pause))
        elif explicit_pause is not None and chunks:
            prev_text, prev_pause = chunks[-1]
            chunks[-1] = (prev_text, max(prev_pause, explicit_pause))
        i += 2
    return chunks


def synthesize_narration(
    script_text: str,
    output_wav: Path,
    settings: AppSettings,
    voice: str | None = None,
    speed: float | None = None,
) -> Path:
    """Synthesize dramatic documentary voiceover with Kokoro-82M and save 24kHz mono WAV."""
    tts_cfg = settings.audio.tts
    overrides = settings.theme.audio_overrides
    lang_code = str(tts_cfg.get("lang_code", "a"))
    voice_name = voice or str(overrides.get("voice") or tts_cfg.get("voice", "am_michael"))
    speech_speed = float(speed or overrides.get("speed") or tts_cfg.get("speed", 0.96))
    sentence_pause_ms = int(overrides.get("sentence_pause_ms") or tts_cfg.get("sentence_pause_ms", 360))
    dramatic_pause_ms = int(overrides.get("dramatic_pause_ms") or tts_cfg.get("dramatic_pause_ms", 620))

    segments = _split_segments(script_text, sentence_pause_ms, dramatic_pause_ms)
    if not segments:
        raise ValueError("Cannot synthesize empty narration script.")

    sample_rate = 24000
    audio_pieces: list[np.ndarray] = []

    with gpu_stage("kokoro_tts"):
        import torch
        from kokoro import KPipeline

        device = "cuda" if torch.cuda.is_available() else "cpu"
        pipeline = KPipeline(lang_code=lang_code, repo_id="hexgrad/Kokoro-82M", device=device)

        for spoken_text, pause_ms in segments:
            for _gs, _ps, audio in pipeline(spoken_text, voice=voice_name, speed=speech_speed):
                if audio is None:
                    continue
                arr = np.asarray(audio, dtype=np.float32).flatten()
                if arr.size > 0:
                    audio_pieces.append(arr)
            if pause_ms > 0:
                silence_samples = int(sample_rate * (pause_ms / 1000.0))
                audio_pieces.append(np.zeros(silence_samples, dtype=np.float32))

        del pipeline

    if not audio_pieces:
        raise RuntimeError("Kokoro produced zero audio samples.")

    combined = np.concatenate(audio_pieces)
    peak = float(np.max(np.abs(combined)))
    if peak > 0.98:
        combined = combined * (0.95 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), combined, sample_rate, subtype="PCM_16")
    return output_wav


def synthesize_beats_narration(
    beats: list[tuple[str, int] | tuple[str, int, float]],
    output_wav: Path,
    settings: AppSettings,
    voice: str | None = None,
    speed: float | None = None,
) -> tuple[Path, list[tuple[int, int]]]:
    """Synthesize each StoryBeat with optional per-beat speed prosody and return exact (start_ms, end_ms) spans."""
    tts_cfg = settings.audio.tts
    overrides = settings.theme.audio_overrides
    lang_code = str(tts_cfg.get("lang_code", "a"))
    voice_name = voice or str(overrides.get("voice") or tts_cfg.get("voice", "am_michael"))
    base_speed = float(speed or overrides.get("speed") or tts_cfg.get("speed", 0.96))
    default_pause = int(overrides.get("sentence_pause_ms") or tts_cfg.get("sentence_pause_ms", 360))

    sample_rate = 24000
    audio_pieces: list[np.ndarray] = []
    beat_spans: list[tuple[int, int]] = []
    cursor_samples = 0

    with gpu_stage("kokoro_tts"):
        import torch
        from kokoro import KPipeline

        device = "cuda" if torch.cuda.is_available() else "cpu"
        pipeline = KPipeline(lang_code=lang_code, repo_id="hexgrad/Kokoro-82M", device=device)

        for item in beats:
            beat_text = item[0]
            pause_ms = item[1]
            beat_mult = float(item[2]) if len(item) >= 3 else 1.0
            eff_speed = max(0.84, min(1.18, base_speed * beat_mult))

            beat_start_ms = int(round((cursor_samples / sample_rate) * 1000))
            clean_text = beat_text.strip()
            if clean_text:
                for _gs, _ps, audio in pipeline(clean_text, voice=voice_name, speed=eff_speed):
                    if audio is None:
                        continue
                    arr = np.asarray(audio, dtype=np.float32).flatten()
                    if arr.size > 0:
                        audio_pieces.append(arr)
                        cursor_samples += arr.size

            trail_ms = max(120, int(pause_ms or default_pause))
            silence_samples = int(sample_rate * (trail_ms / 1000.0))
            audio_pieces.append(np.zeros(silence_samples, dtype=np.float32))
            cursor_samples += silence_samples
            beat_end_ms = max(beat_start_ms + 1000, int(round((cursor_samples / sample_rate) * 1000)))
            beat_spans.append((beat_start_ms, beat_end_ms))

        del pipeline

    if not audio_pieces:
        raise RuntimeError("Kokoro produced zero audio samples.")

    combined = np.concatenate(audio_pieces)
    peak = float(np.max(np.abs(combined)))
    if peak > 0.98:
        combined = combined * (0.95 / peak)

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(output_wav), combined, sample_rate, subtype="PCM_16")
    return output_wav, beat_spans
