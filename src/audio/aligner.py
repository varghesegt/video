"""Word-level audio alignment using faster-whisper on CUDA."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import soundfile as sf
from scipy.signal import resample_poly

from src.core.config import AppSettings
from src.core.schema import WordTimestamp
from src.core.vram_guard import gpu_stage


def _load_16k_mono(audio_path: Path) -> np.ndarray:
    """Read WAV/FLAC audio via soundfile and resample to 16kHz mono float32 for Whisper."""
    data, sr = sf.read(str(audio_path), dtype="float32")
    if data.ndim > 1:
        data = np.mean(data, axis=1)
    if sr != 16000:
        from math import gcd

        g = gcd(sr, 16000)
        data = resample_poly(data, 16000 // g, sr // g).astype(np.float32)
    return np.ascontiguousarray(data, dtype=np.float32)


def align_audio_words(
    audio_path: Path,
    output_json: Path,
    settings: AppSettings,
    language: str = "en",
    initial_prompt: str | None = None,
) -> list[WordTimestamp]:
    """Transcribe audio with word-level timestamps and persist alignment.json."""
    hw = settings.pipeline.hardware
    words: list[WordTimestamp] = []
    audio_16k = _load_16k_mono(audio_path)

    with gpu_stage("whisper_align"):
        import torch
        from faster_whisper import WhisperModel

        use_cuda = torch.cuda.is_available()
        device = "cuda" if use_cuda else "cpu"
        compute_type = hw.whisper_compute_type if use_cuda else "int8"

        model = WhisperModel(hw.whisper_model, device=device, compute_type=compute_type)
        segments, _info = model.transcribe(
            audio_16k,
            language=language,
            initial_prompt=initial_prompt[:220] if initial_prompt else None,
            condition_on_previous_text=False,
            no_speech_threshold=0.65,
            word_timestamps=True,
            vad_filter=True,
            vad_parameters={"min_silence_duration_ms": 220},
        )
        for seg in segments:
            if not seg.words:
                continue
            for w in seg.words:
                token = (w.word or "").strip()
                if not token or not any(ch.isascii() and ch.isalnum() for ch in token):
                    continue
                start_ms = max(0, int(round(w.start * 1000)))
                end_ms = max(start_ms + 20, int(round(w.end * 1000)))
                conf = float(getattr(w, "probability", 1.0) or 1.0)
                if conf < 0.12:
                    continue
                words.append(
                    WordTimestamp(
                        word=token,
                        start_ms=start_ms,
                        end_ms=end_ms,
                        confidence=min(1.0, max(0.0, conf)),
                    )
                )
        del model

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(
        json.dumps([w.model_dump() for w in words], indent=2),
        encoding="utf-8",
    )
    return words
