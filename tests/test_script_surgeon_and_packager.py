"""Tests for CineForge v2: Documentary Hook Scorer, Script Surgeon, Visual Diversity, Audio & Publish Packager."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import soundfile as sf

from src.agents.director import director_plan_from_refined_script
from src.agents.hook_scorer import generate_thumb_candidates, lint_title_and_thumb, score_hook
from src.agents.researcher import ResearchDossier
from src.agents.script_surgeon import analyze_and_refine_script
from src.audio.sound_mixer import mix_soundscape
from src.core.config import load_settings
from src.core.schema import FormatType, MusicCue, PrimitiveType, SceneGraph, SceneNode, SfxCue
from src.media.packager import build_publish_pack, build_validated_chapters
from src.render.shot_planner import DEFAULT_SFX_BY_PRIMITIVE


def test_documentary_hook_scorer_and_title_lint() -> None:
    weak = score_hook(
        "Nvidia Corporation is an American multinational technology company headquartered in Santa Clara, California.",
        title="The Rise of Nvidia",
    )
    strong = score_hook(
        "The Rise of Nvidia: in 1997 Nvidia had 30 days of cash—yet one chip bet turned into $130B.",
        title="The Rise of Nvidia",
    )
    assert weak.band == "WEAK"
    assert strong.verdict > weak.verdict + 20

    dup_lint = lint_title_and_thumb("The Rise of Nvidia", "NVIDIA ROSE")
    clean_lint = lint_title_and_thumb("Why Nvidia Nearly Died in 1997", "$130B BET")
    assert any(k == "duplicate" for k, _ in dup_lint.issues)
    assert clean_lint.score > dup_lint.score

    thumbs = generate_thumb_candidates("Why Nvidia Nearly Died in 1997", "$130B", ["Jensen Huang"])
    assert len(thumbs) >= 1
    assert all(len(t.split()) <= 3 for t in thumbs)


def test_script_surgeon_long_and_short_and_director_wiring() -> None:
    settings = load_settings("magnates_dark")
    settings.api_keys = {"GEMINI_API_KEY": "", "GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "OLLAMA_MODEL": "off"}

    raw_script = (
        "In today's video we are going to unlock the game-changer story behind Coffee Roasters Inc. "
        "Welcome back everyone, let's dive in. "
        "Coffee Roasters Inc started in Seattle in 2012 with $45,000 in savings. "
        "Most cafes failed within 18 months because lease costs consumed 34% of gross revenue. "
        "Yet internal filings from 2019 revealed their subscription margin reached 68% versus 14% in retail stores. "
        "Then in 2021 expansion stalled across Chicago until one menu redesign cut waste by 40%."
    )
    dossier = ResearchDossier(
        topic="Why 90% of Coffee Chains Fail",
        domain="finance_business",
        summary="Margin mechanics behind retail coffee.",
        entities=["Coffee Roasters", "Seattle", "Chicago"],
    )

    for fmt in ("long_form", "short_form"):
        pkg = analyze_and_refine_script(
            "Why 90% of Coffee Chains Fail",
            raw_script,
            settings,
            fmt=fmt,
            dossier=dossier,
        )
        assert len(pkg.hook_candidates) >= 3
        assert pkg.winning_hook.verdict == max(h.verdict for h in pkg.hook_candidates)
        # Banned cliché phrases stripped
        joined = " ".join(b.spoken_text.lower() for b in pkg.beats)
        assert "welcome back" not in joined
        assert "game-changer" not in joined
        # Unique asset_query per beat
        queries = [b.asset_query.lower() for b in pkg.beats]
        assert all(queries) and len(queries) == len(set(queries))

        plan = director_plan_from_refined_script(pkg, settings, dossier=dossier)
        assert len(plan.beats) >= 3
        for a, b in zip(plan.beats, plan.beats[1:]):
            assert a.primitive != b.primitive
            assert a.camera != b.camera
            assert a.visual_signature != b.visual_signature

    assert DEFAULT_SFX_BY_PRIMITIVE[PrimitiveType.INFOGRAPHIC_BOARD] == "typewriter_click"
    assert DEFAULT_SFX_BY_PRIMITIVE[PrimitiveType.NEWSPAPER_BRIEF] == "page_turn"


def test_packager_valid_chapters_and_multi_act_mix(tmp_path: Path) -> None:
    settings = load_settings("magnates_dark")
    sg = SceneGraph(
        job_id="pack_test",
        title="How Nvidia Built a $130B Moat",
        format=FormatType.LONG_FORM,
        shots=[
            SceneNode(shot_id="s1", primitive=PrimitiveType.INFOGRAPHIC_BOARD, start_ms=0, end_ms=11000, asset_query="Nvidia campus", narration_text="Opening hook sentence."),
            SceneNode(shot_id="s2", primitive=PrimitiveType.NEWSPAPER_BRIEF, start_ms=11000, end_ms=22500, asset_query="GeForce chip", narration_text="Middle proof sentence."),
            SceneNode(shot_id="s3", primitive=PrimitiveType.CHART_ORBIT, start_ms=22500, end_ms=34000, asset_query="Data center", narration_text="Closing payoff sentence."),
        ],
    )
    valid, chapters = build_validated_chapters(sg)
    assert valid is True
    assert len(chapters) == 3
    assert chapters[0]["timestamp"] == "00:00"
    assert all(c["seconds"] >= 10.0 for c in chapters)

    md_path, data = build_publish_pack(sg, tmp_path / "out")
    assert md_path.exists()
    assert data["chapters_valid"] is True
    assert len(data["tags"]) <= 15

    # Multi-act FFmpeg soundscape mix test with two distinct synthetic act tracks + crisis dip
    sr = 24000
    t = np.linspace(0, 4.0, int(sr * 4.0), endpoint=False)
    voice = (0.25 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)
    narration_wav = tmp_path / "voice.wav"
    sf.write(str(narration_wav), voice, sr, subtype="PCM_16")

    m1 = tmp_path / "m1.wav"
    m2 = tmp_path / "m2.wav"
    sf.write(str(m1), (0.1 * np.sin(2 * np.pi * 110 * np.linspace(0, 2.0, sr * 2))).astype(np.float32), sr, subtype="PCM_16")
    sf.write(str(m2), (0.1 * np.sin(2 * np.pi * 165 * np.linspace(0, 2.0, sr * 2))).astype(np.float32), sr, subtype="PCM_16")

    out_mix = tmp_path / "mix_multi_act.wav"
    mix_soundscape(
        narration_wav,
        out_mix,
        [SfxCue(name="sub_drop", at_ms=2000, gain_db=-9.0)],
        settings,
        music_cues=[
            MusicCue(mood="mystery", start_ms=0, end_ms=2000, track_path=str(m1)),
            MusicCue(mood="crisis", start_ms=2000, end_ms=4200, track_path=str(m2)),
        ],
    )
    assert out_mix.exists() and out_mix.stat().st_size > 10000


def test_scene_diagram_wiring_and_ollama_auto_discovery(monkeypatch) -> None:
    import httpx
    from pydantic import BaseModel
    from src.agents.llm_client import FreeLLMRouter

    assert DEFAULT_SFX_BY_PRIMITIVE[PrimitiveType.SCENE_DIAGRAM] == "ui_pop"

    class _DummyOut(BaseModel):
        answer: str

    class _FakeResp:
        def __init__(self, data: dict) -> None:
            self._data = data

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return self._data

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args) -> None:
            return None

        def get(self, url: str):
            return _FakeResp({"models": [{"name": "llama3.1:8b"}, {"name": "llava:7b"}]})

        def post(self, url: str, json: dict):
            assert json["model"] == "llama3.1:8b"
            assert json.get("format") == "json"
            return _FakeResp({"message": {"content": '{"answer": "grounded"}'}})

    monkeypatch.setattr(httpx, "Client", _FakeClient)
    settings = load_settings("warm_essay")
    settings.api_keys = {"GEMINI_API_KEY": "", "GROQ_API_KEY": "", "OPENROUTER_API_KEY": "", "OLLAMA_MODEL": "auto"}
    router = FreeLLMRouter(settings)
    assert router.has_any_key() is True
    assert router.resolve_ollama_model() == "llama3.1:8b"
    assert router.resolve_ollama_vision_model() == "llava:7b"
    parsed = router.generate_structured("test json", _DummyOut, system_instruction="Return JSON")
    assert parsed.answer == "grounded"

