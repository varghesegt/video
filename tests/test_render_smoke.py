"""Milestone 2 smoke test: renders all 7 3D primitives cleanly."""

from __future__ import annotations

from pathlib import Path

from src.core.config import load_settings
from src.core.schema import CameraPreset, CaptionBurst, FormatType, PrimitiveType, SceneGraph, SceneNode
from src.render.shot_runner import concat_shots_nvenc, render_scene_graph_shots


def build_smoke_scene_graph(fmt: FormatType) -> SceneGraph:
    w, h = (1920, 1080) if fmt == FormatType.LONG_FORM else (1080, 1920)
    return SceneGraph(
        job_id="m2_smoke",
        title="MagnatesMedia 7-Primitive Showcase",
        format=fmt,
        fps=30,
        width=w,
        height=h,
        shots=[
            SceneNode(
                shot_id="p1_chapter",
                primitive=PrimitiveType.CHAPTER_CARD,
                start_ms=0,
                end_ms=2000,
                camera=CameraPreset.DOLLY_IN,
                accent_color="#F5A623",
                params={"chapter_num": "01", "title": "THE SECRET LEDGER", "subtitle": "HOW $4.2 BILLION VANISHED"},
            ),
            SceneNode(
                shot_id="p2_parallax",
                primitive=PrimitiveType.DEPTH_PARALLAX,
                start_ms=2000,
                end_ms=4000,
                camera=CameraPreset.ORBIT_RIGHT,
                accent_color="#F5A623",
                params={"label_badge": "NEW YORK — OCTOBER 2008"},
                captions=[CaptionBurst(text="Wall Street stayed silent", start_ms=2100, end_ms=3900, highlight_words=["silent"])],
            ),
            SceneNode(
                shot_id="p3_document",
                primitive=PrimitiveType.DOCUMENT_HIGHLIGHT,
                start_ms=4000,
                end_ms=6500,
                camera=CameraPreset.DOLLY_IN,
                accent_color="#F5A623",
                params={
                    "publication": "THE FINANCIAL CHRONICLE",
                    "date_str": "OCT 14, 2008",
                    "headline": "AUDITORS UNCOVER HIDDEN $4.2B TRANSFER",
                    "quote": "Internal records confirm billions moved off balance sheet hours before bankruptcy.",
                },
            ),
            SceneNode(
                shot_id="p4_chart",
                primitive=PrimitiveType.CHART_ORBIT,
                start_ms=6500,
                end_ms=8500,
                camera=CameraPreset.ORBIT_LEFT,
                accent_color="#E53935",
                params={"title": "RESERVE SHORTFALL", "series": [1.2, 2.8, 5.4, 8.9, 4.1, 0.4], "counter_start": 1.2, "counter_end": 8.9, "unit_prefix": "$", "unit_suffix": "B"},
                captions=[CaptionBurst(text="losses hit $8.9B", start_ms=6600, end_ms=8400, highlight_words=["$8.9B"], icon_name="trend_down")],
            ),
            SceneNode(
                shot_id="p5_map",
                primitive=PrimitiveType.MAP_FLYOVER,
                start_ms=8500,
                end_ms=10500,
                accent_color="#E53935",
                params={"from_label": "NEW YORK", "to_label": "NASSAU", "from_coords": [40.71, -74.0], "to_coords": [25.03, -77.39]},
            ),
            SceneNode(
                shot_id="p6_broll_hud",
                primitive=PrimitiveType.BROLL_HUD,
                start_ms=10500,
                end_ms=12500,
                accent_color="#29B6F6",
                params={"hud_title": "SEC FILING 8-K", "hud_stat": "98.4% WIPED OUT", "hud_desc": "Shareholder equity erased within 72 hours."},
            ),
            SceneNode(
                shot_id="p7_quote",
                primitive=PrimitiveType.KINETIC_QUOTE,
                start_ms=12500,
                end_ms=14500,
                camera=CameraPreset.WHIP_ZOOM,
                accent_color="#F5A623",
                params={"phrase": "NOBODY NOTICED UNTIL IT WAS TOO LATE.", "highlight_words": ["NOBODY", "TOO", "LATE"]},
            ),
        ],
    )


def test_render_smoke_16_9_and_9_16(tmp_path: Path) -> None:
    settings = load_settings()
    for fmt in (FormatType.LONG_FORM, FormatType.SHORTS):
        sg = build_smoke_scene_graph(fmt)
        job_dir = tmp_path / fmt.value
        shots = render_scene_graph_shots(sg, job_dir, settings)
        assert len(shots) == 7
        assert all(p.exists() and p.stat().st_size > 10_000 for p in shots)
        out_mp4 = job_dir / f"showcase_{fmt.value}.mp4"
        concat_shots_nvenc(shots, out_mp4)
        assert out_mp4.exists() and out_mp4.stat().st_size > 50_000
        if fmt == FormatType.SHORTS:
            xf_mp4 = job_dir / "showcase_xfade.mp4"
            concat_shots_nvenc(shots[:2], xf_mp4, transitions=["cut", "whip_pan"], fps=30)
            assert xf_mp4.exists() and xf_mp4.stat().st_size > 20_000


def test_xfade_transition_durations_align_to_60fps_frame_grid() -> None:
    from src.render.shot_runner import XFADE_TRANSITION_MAP

    for name, (_xf, dur_s) in XFADE_TRANSITION_MAP.items():
        frames = dur_s * 60.0
        assert abs(frames - round(frames)) < 1e-6, f"Transition {name} duration {dur_s}s is not an integer 60fps frame multiple"
