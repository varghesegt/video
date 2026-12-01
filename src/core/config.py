"""Typed configuration loaders for pipeline, theme, audio rules, and secrets."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field


PROJECT_ROOT = Path(__file__).resolve().parents[2]


class HardwareConfig(BaseModel):
    gpu_name: str
    gpu_vram_mb: int
    max_parallel_workers: int = 1
    strict_sequential_vram_unload: bool = True
    whisper_model: str = "small"
    whisper_compute_type: str = "int8_float16"
    depth_model: str = "depth-anything/Depth-Anything-V2-Small-hf"
    chromium_gpu: bool = True
    chromium_flags: list[str] = Field(default_factory=list)


class RenderTargetConfig(BaseModel):
    render_width: int
    render_height: int
    output_width: int
    output_height: int
    dpr: float = 1.0
    codec: str
    cq: int
    preset: str
    pixel_format: str
    audio_bitrate: str
    video_bitrate: str = "24M"
    max_bitrate: str = "36M"


class RenderConfig(BaseModel):
    fps: int = 60
    long_form: RenderTargetConfig
    shorts: RenderTargetConfig
    shot_duration_min_sec: float = 2.5
    shot_duration_max_sec: float = 8.5


class LLMConfig(BaseModel):
    primary_provider: str = "gemini"
    primary_model: str = "gemini-3.8-flash"
    vision_qa_model: str = "gemini-3.8-flash"
    fallback_provider: str = "groq"
    fallback_model: str = "llama-3.3-70b-versatile"
    temperature: float = 0.4


class PathsConfig(BaseModel):
    assets_dir: str = "assets"
    music_dir: str = "assets/music"
    sfx_dir: str = "assets/sfx"
    fonts_dir: str = "assets/fonts"
    textures_dir: str = "assets/textures"
    cache_dir: str = "assets/cache"
    jobs_dir: str = "jobs"
    renderer_dir: str = "renderer"

    def resolve(self, rel: str) -> Path:
        return (PROJECT_ROOT / rel).resolve()


class PipelineConfig(BaseModel):
    project_name: str
    hardware: HardwareConfig
    render: RenderConfig
    llm: LLMConfig
    paths: PathsConfig


class ThemeConfig(BaseModel):
    name: str
    mode: str = "dark"
    palette: dict[str, str]
    typography: dict[str, str]
    post_grade: dict[str, float]
    safe_zones: dict[str, dict[str, int]]
    audio_overrides: dict[str, Any] = Field(default_factory=dict)
    director_profile: dict[str, Any] = Field(default_factory=dict)


class AudioRulesConfig(BaseModel):
    tts: dict[str, Any]
    loudness: dict[str, float]
    music: dict[str, Any]
    sfx: dict[str, Any]


class AppSettings(BaseModel):
    root: Path = PROJECT_ROOT
    pipeline: PipelineConfig
    theme: ThemeConfig
    audio: AudioRulesConfig
    api_keys: dict[str, str] = Field(default_factory=dict)


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_settings(theme_name: str = "magnates_dark") -> AppSettings:
    """Load YAML configs and `.env` keys into a single validated settings object."""
    load_dotenv(PROJECT_ROOT / ".env", override=False)

    pipeline_raw = _load_yaml(PROJECT_ROOT / "config" / "pipeline.yaml")
    theme_raw = _load_yaml(PROJECT_ROOT / "config" / "themes" / f"{theme_name}.yaml")
    audio_raw = _load_yaml(PROJECT_ROOT / "config" / "audio_rules.yaml")

    key_names = (
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "OLLAMA_MODEL",
        "OLLAMA_BASE_URL",
        "PEXELS_API_KEY",
        "PIXABAY_API_KEY",
        "FREESOUND_API_KEY",
    )
    api_keys = {k: os.getenv(k, "").strip() for k in key_names}

    return AppSettings(
        pipeline=PipelineConfig.model_validate(pipeline_raw),
        theme=ThemeConfig.model_validate(theme_raw),
        audio=AudioRulesConfig.model_validate(audio_raw),
        api_keys=api_keys,
    )
