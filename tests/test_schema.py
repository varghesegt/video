"""Schema validation tests for the Scene Graph DSL."""

from __future__ import annotations

import pytest

from src.core.config import load_settings
from src.core.schema import CameraPreset, CaptionBurst, FormatType, PrimitiveType, SceneGraph, SceneNode


def test_load_settings() -> None:
    settings = load_settings()
    assert settings.pipeline.hardware.gpu_vram_mb == 4096
    assert settings.theme.name == "magnates_dark"
    assert settings.theme.mode == "dark"
    assert settings.audio.loudness["target_lufs"] == -14.0


def test_load_warm_essay_theme() -> None:
    settings = load_settings("warm_essay")
    assert settings.theme.name == "warm_essay"
    assert settings.theme.mode == "light"
    assert settings.theme.palette["bg_primary"] == "#F7F4EC"
    assert settings.theme.audio_overrides["voice"] == "af_heart"


def test_all_four_themes_and_auto_style_routing() -> None:
    from src.agents.researcher import suggest_style_for_topic

    for name in ("magnates_dark", "warm_essay", "cyber_hud", "noir_mystery"):
        s = load_settings(name)
        assert s.theme.name == name

    assert suggest_style_for_topic("How Enron Hid Billions") == "magnates_dark"
    assert suggest_style_for_topic("Why Your Brain Procrastinates") == "warm_essay"
    assert suggest_style_for_topic("How Quantum Computers Break Encryption") == "cyber_hud"
    assert suggest_style_for_topic("The 1971 Flight Mystery Hijacking") == "noir_mystery"


def test_scene_graph_valid() -> None:
    sg = SceneGraph(
        job_id="demo_01",
        title="Test Documentary",
        format=FormatType.LONG_FORM,
        shots=[
            SceneNode(
                shot_id="shot_001",
                primitive=PrimitiveType.CHAPTER_CARD,
                start_ms=0,
                end_ms=3500,
                camera=CameraPreset.DOLLY_IN,
                params={"chapter_num": "01", "title": "THE COLLAPSE"},
            ),
            SceneNode(
                shot_id="shot_002",
                primitive=PrimitiveType.CHART_ORBIT,
                start_ms=3500,
                end_ms=8000,
                transition_in="zoom_burst",
                params={"series": [10, 45, 90, 12]},
                captions=[
                    CaptionBurst(
                        text="Profit surged 40%",
                        start_ms=3600,
                        end_ms=5200,
                        highlight_words=["Profit", "40%"],
                        style="marker_sweep",
                        word_colors={"profit": "#10B981"},
                    )
                ],
            ),
        ],
    )
    assert len(sg.shots) == 2
    assert sg.shots[1].transition_in == "zoom_burst"
    assert sg.shots[1].captions[0].style == "marker_sweep"


def test_scene_graph_rejects_overlap() -> None:
    with pytest.raises(ValueError, match="before previous shot ended"):
        SceneGraph(
            job_id="bad_01",
            title="Overlap",
            shots=[
                SceneNode(
                    shot_id="s1",
                    primitive=PrimitiveType.KINETIC_QUOTE,
                    start_ms=0,
                    end_ms=4000,
                    params={"phrase": "First"},
                ),
                SceneNode(
                    shot_id="s2",
                    primitive=PrimitiveType.KINETIC_QUOTE,
                    start_ms=3500,
                    end_ms=6500,
                    params={"phrase": "Overlap"},
                ),
            ],
        )
