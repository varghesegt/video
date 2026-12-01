"""Tests for Milestone 5 Shorts miner and QA Critic."""

from __future__ import annotations

from pathlib import Path

from src.agents.director import DirectorPlan
from src.agents.qa_critic import audit_rendered_video
from src.agents.researcher import ResearchDossier
from src.agents.shorts_miner import mine_shorts_plans
from src.core.config import load_settings
from src.core.schema import CameraPreset, FormatType, PrimitiveType, SceneGraph, SceneNode


def test_shorts_miner_offline_plan() -> None:
    settings = load_settings()
    settings.api_keys["GEMINI_API_KEY"] = ""
    settings.api_keys["GROQ_API_KEY"] = ""
    settings.api_keys["OPENROUTER_API_KEY"] = ""

    dossier = ResearchDossier(topic="Enron", summary="Energy giant collapse.")
    from src.agents.director import StoryBeat

    long_plan = DirectorPlan(
        title="The Collapse of Enron",
        hook_summary="How $74 billion vanished in weeks.",
        beats=[
            StoryBeat(beat_id="b1", primitive=PrimitiveType.CHAPTER_CARD, narration_text="Chapter one begins."),
            StoryBeat(beat_id="b2", primitive=PrimitiveType.CHART_ORBIT, narration_text="Profits climbed steeply."),
            StoryBeat(beat_id="b3", primitive=PrimitiveType.DOCUMENT_HIGHLIGHT, narration_text="Auditors raised alarms."),
            StoryBeat(beat_id="b4", primitive=PrimitiveType.KINETIC_QUOTE, narration_text="Then the floor fell out."),
        ],
    )
    batch = mine_shorts_plans("Enron", long_plan, dossier, settings, num_shorts=2)
    assert len(batch.shorts) == 2
    assert len(batch.shorts[0].beats) >= 3
    all_short_prims = {b.primitive for arc in batch.shorts for b in arc.beats}
    assert PrimitiveType.PHOTO_MONTAGE in all_short_prims or PrimitiveType.SPOTLIGHT_STAT in all_short_prims
    for arc in batch.shorts:
        seen_narr = {b.narration_text.strip().lower() for b in arc.beats}
        assert len(seen_narr) == len(arc.beats)


def test_relevance_scoring_and_beat_sync_captions() -> None:
    from src.media.fetcher import _relevance_score
    from src.render.shot_planner import _build_captions_for_span
    from src.core.schema import WordTimestamp

    assert _relevance_score("Quantum computing chip", "File:IBM Quantum processor chip.jpg", "") > 0.5
    assert _relevance_score("Quantum computing chip", "File:Sunset beach vacation.jpg", "") == 0.0

    words = [
        WordTimestamp(word="Quantum", start_ms=100, end_ms=400),
        WordTimestamp(word="profit", start_ms=420, end_ms=700),
        WordTimestamp(word="two", start_ms=720, end_ms=850),
        WordTimestamp(word="-minute", start_ms=860, end_ms=1050),
    ]
    caps = _build_captions_for_span(words, is_shorts=True, topic_keywords=["quantum", "profit"])
    assert len(caps) >= 1
    assert "two-minute" in " ".join(c.text for c in caps)
    assert any("Quantum" in c.highlight_words or "profit" in c.highlight_words for c in caps)
    assert caps[0].word_colors.get("profit") == "#10B981"
    assert caps[0].word_colors.get("quantum") == "#38BDF8"


def test_phrase_aware_caption_chunking_avoids_single_word_orphans() -> None:
    from src.core.schema import WordTimestamp
    from src.render.shot_planner import _build_captions_for_span

    sentence_words = [
        WordTimestamp(word="Low", start_ms=100, end_ms=300),
        WordTimestamp(word="prices", start_ms=310, end_ms=560),
        WordTimestamp(word="are", start_ms=570, end_ms=720),
        WordTimestamp(word="actually", start_ms=730, end_ms=1050),
        WordTimestamp(word="part", start_ms=1180, end_ms=1380),
        WordTimestamp(word="of", start_ms=1390, end_ms=1510),
        WordTimestamp(word="how", start_ms=1520, end_ms=1710),
        WordTimestamp(word="DMart", start_ms=1720, end_ms=2020),
        WordTimestamp(word="makes", start_ms=2030, end_ms=2280),
        WordTimestamp(word="money.", start_ms=2290, end_ms=2620),
    ]
    caps = _build_captions_for_span(sentence_words, is_shorts=True, hero_style="pill_pop")
    assert all(len(c.text.split()) >= 2 for c in caps), f"Found orphan 1-word caption: {[c.text for c in caps]}"
    assert all(c.style == "pill_pop" for c in caps)


def test_director_anti_repetition_and_all_12_primitives() -> None:
    from src.agents.director import create_director_plan
    from src.render.shot_planner import DEFAULT_SFX_BY_PRIMITIVE

    assert DEFAULT_SFX_BY_PRIMITIVE[PrimitiveType.PHOTO_MONTAGE] == "camera_shutter"

    settings = load_settings("cyber_hud")
    settings.api_keys["GEMINI_API_KEY"] = ""
    settings.api_keys["GROQ_API_KEY"] = ""
    settings.api_keys["OPENROUTER_API_KEY"] = ""

    d1 = ResearchDossier(
        topic="Topic Alpha",
        domain="tech_science",
        summary="Alpha summary sentence one.",
        key_facts=[
            "Fact one about Alpha founding in 2010.",
            "Fact two about Alpha breakthrough architecture.",
            "Fact three about Alpha global expansion.",
            "Fact four about Alpha research milestone.",
            "Fact five about Alpha hardware scaling.",
            "Fact six about Alpha real-world impact.",
        ],
        entities=["Alpha Chip", "Alpha Labs", "Alpha Core"],
    )
    d2 = ResearchDossier(topic="Topic Beta", domain="finance_business", summary="Beta summary.", entities=["Beta Corp"])

    s2 = load_settings("magnates_dark")
    s2.api_keys["GEMINI_API_KEY"] = ""
    s2.api_keys["GROQ_API_KEY"] = ""
    s2.api_keys["OPENROUTER_API_KEY"] = ""
    p1 = create_director_plan("Topic Alpha", d1, settings, target_duration_sec=60)
    p2 = create_director_plan("Topic Beta", d2, s2, target_duration_sec=60)

    # Zero consecutive identical cameras/primitives, unique narration & unique non-empty asset_query per beat
    for plan in (p1, p2):
        assert any(b.primitive == PrimitiveType.PHOTO_MONTAGE for b in plan.beats)
        narr_set = [b.narration_text.strip().lower() for b in plan.beats]
        assert len(narr_set) == len(set(narr_set))
        query_set = [(b.asset_query or "").strip().lower() for b in plan.beats]
        assert all(query_set) and len(query_set) == len(set(query_set))
        for a, b in zip(plan.beats, plan.beats[1:]):
            assert a.primitive != b.primitive
            assert a.camera != b.camera


def test_qa_critic_flags_missing_mp4(tmp_path: Path) -> None:
    settings = load_settings()
    sg = SceneGraph(
        job_id="qa_missing",
        title="QA Test",
        format=FormatType.SHORTS,
        width=1080,
        height=1920,
        shots=[
            SceneNode(
                shot_id="s1",
                primitive=PrimitiveType.KINETIC_QUOTE,
                start_ms=0,
                end_ms=2000,
                camera=CameraPreset.DOLLY_IN,
                params={"phrase": "TEST"},
            )
        ],
    )
    report = audit_rendered_video(tmp_path / "missing.mp4", tmp_path / "mix.wav", sg, tmp_path, settings, run_vision_llm=False)
    assert not report.passed
    assert any(i.severity == "fatal" for i in report.issues)
