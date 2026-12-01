"""Sophisticated multi-archetype Director Agent with strict anti-repetition & 12-primitive choreography."""

from __future__ import annotations

import hashlib
import re
import textwrap
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.agents.llm_client import FreeLLMRouter
from src.agents.researcher import ResearchDossier
from src.agents.script_surgeon import PACE_SPEED_MAP, RefinedScriptPackage
from src.core.config import AppSettings
from src.core.schema import CameraPreset, PrimitiveType, TransitionLiteral

CAMERAS = [
    CameraPreset.DOLLY_IN,
    CameraPreset.ORBIT_RIGHT,
    CameraPreset.WHIP_ZOOM,
    CameraPreset.ORBIT_LEFT,
    CameraPreset.DOLLY_OUT,
    CameraPreset.HANDHELD_DRIFT,
]

TRANSITIONS: list[TransitionLiteral] = [
    "whip_pan",
    "zoom_burst",
    "slide_up",
    "flash_cut",
    "iris_wipe",
    "cross_dissolve",
]

VARIANTS_BY_PRIMITIVE: dict[PrimitiveType, list[str]] = {
    PrimitiveType.CHAPTER_CARD: ["orbital_rings", "monolith_pillars", "minimal_split"],
    PrimitiveType.CHART_ORBIT: ["bars_and_curve", "area_glow", "step_staircase"],
    PrimitiveType.DOCUMENT_HIGHLIGHT: ["editorial_paper", "dark_dossier"],
    PrimitiveType.BROLL_HUD: ["angled_left", "angled_right", "floating_pip"],
    PrimitiveType.KINETIC_QUOTE: ["center_pill", "diagonal_kinetic", "backdrop_giant"],
    PrimitiveType.PHOTO_MONTAGE: ["fan_stack", "depth_carousel"],
    PrimitiveType.INFOGRAPHIC_BOARD: ["evidence_corkboard", "process_pipeline", "redacted_dossier", "terminal_signal"],
    PrimitiveType.NEWSPAPER_BRIEF: ["broadsheet_photo"],
    PrimitiveType.SCENE_DIAGRAM: ["feedback_loop", "scale_balance", "funnel_drop", "causal_chain"],
}


class StoryBeat(BaseModel):
    beat_id: str
    primitive: PrimitiveType
    camera: CameraPreset = CameraPreset.DOLLY_IN
    transition_in: TransitionLiteral = "cut"
    accent_color: str = "#F5A623"
    narration_text: str = Field(min_length=5)
    pause_after_ms: int = Field(default=380, ge=0, le=1500)
    asset_query: str | None = None
    params: dict[str, Any] = Field(default_factory=dict)
    chapter_tag: str | None = None
    mood: Literal["mystery", "momentum", "crisis", "resolution"] = "mystery"
    sfx_word: str | None = None
    sfx_name: str | None = None
    speech_speed: float = 1.0
    visual_signature: str | None = None


class DirectorPlan(BaseModel):
    title: str
    hook_summary: str
    beats: list[StoryBeat] = Field(min_length=3)


def _domain_publication(domain: str) -> str:
    return {
        "finance_business": "MARKET & LEDGER REPORT",
        "psychology_mind": "COGNITIVE SCIENCE BRIEF",
        "tech_science": "TECHNICAL RESEARCH NOTE",
        "history_mystery": "ARCHIVAL CASE DOSSIER",
        "general": "DOCUMENTARY BRIEF",
    }.get(domain, "DOCUMENTARY BRIEF")


def _enforce_visual_diversity(
    plan: DirectorPlan,
    settings: AppSettings,
    seed_key: str,
    dossier: ResearchDossier | None = None,
) -> DirectorPlan:
    """Guarantee zero consecutive identical primitives, cameras, variants, or asset_query repeats."""
    pal = list(settings.theme.director_profile.get("accent_palette") or ["#F5A623", "#E53935", "#29B6F6"])
    is_light = settings.theme.mode == "light"
    seed = int(hashlib.sha256(seed_key.encode("utf-8")).hexdigest()[:8], 16)
    seen_variants: dict[PrimitiveType, int] = {}
    used_variants_by_prim: dict[PrimitiveType, set[str]] = {}
    seen_queries: set[str] = set()

    query_pool: list[str] = []
    if dossier:
        for item in [*dossier.entities, *dossier.topic_keywords, dossier.topic]:
            clean = str(item or "").strip()
            if clean and clean.lower() not in {q.lower() for q in query_pool}:
                query_pool.append(clean)
    if not query_pool:
        query_pool = [seed_key]

    updated_beats: list[StoryBeat] = []
    prev_cam: CameraPreset | None = None
    prev_prim: PrimitiveType | None = None
    prev_query_norm: str | None = None
    prev_tr: TransitionLiteral | None = None
    theme_red = str(settings.theme.palette.get("accent_red") or (pal[1] if len(pal) > 1 else pal[0]))
    theme_cyan = str(settings.theme.palette.get("accent_cyan") or pal[-1])
    theme_gold = str(settings.theme.palette.get("accent_gold") or pal[0])

    for idx, beat in enumerate(plan.beats):
        b = beat.model_copy(deep=True)

        # Never allow two consecutive PhotoMontage3D beats or consecutive identical primitives
        if prev_prim is not None and b.primitive == prev_prim:
            if b.primitive == PrimitiveType.PHOTO_MONTAGE:
                b.primitive = PrimitiveType.BROLL_HUD
                b.params.setdefault("hud_title", (b.asset_query or seed_key)[:28].upper())
                b.params.setdefault("hud_stat", "KEY VISUAL")
                b.params.setdefault("hud_desc", textwrap.shorten(b.narration_text, 108, placeholder="..."))
            elif b.primitive == PrimitiveType.BROLL_HUD:
                b.primitive = PrimitiveType.PHOTO_MONTAGE
                b.params.setdefault("title", (b.asset_query or seed_key)[:28].upper())
                b.params.setdefault("photo_queries", query_pool[:4])
            else:
                b.primitive = PrimitiveType.PHOTO_MONTAGE
                b.params.setdefault("title", (b.asset_query or seed_key)[:28].upper())
                b.params.setdefault("photo_queries", query_pool[:4])
        prev_prim = b.primitive

        # Rotate camera away from previous beat's camera
        if b.camera == prev_cam:
            b.camera = CAMERAS[(idx + seed) % len(CAMERAS)]
            if b.camera == prev_cam:
                b.camera = CAMERAS[(idx + seed + 1) % len(CAMERAS)]
        prev_cam = b.camera

        # Mood-coordinated semantic accent color harmonized with the theme palette
        if b.mood == "crisis":
            b.accent_color = theme_red
        elif b.mood == "resolution":
            b.accent_color = theme_gold
        elif b.mood == "momentum" and (not b.accent_color or b.accent_color not in pal):
            b.accent_color = theme_cyan
        elif not b.accent_color or b.accent_color not in pal:
            b.accent_color = pal[(idx + seed) % len(pal)]

        # Ensure every beat carries a distinct asset_query so broll_scout never stalls on duplicates
        raw_q = (b.asset_query or "").strip()
        q_norm = raw_q.lower()
        if not raw_q or q_norm == prev_query_norm or q_norm in seen_queries:
            cand = next((q for q in query_pool if q.lower() not in seen_queries and q.lower() != prev_query_norm), None)
            if not cand:
                base_q = raw_q or query_pool[idx % len(query_pool)]
                cand = f"{base_q} {b.primitive.value.replace('3D', '').lower()}"
            b.asset_query = cand
            q_norm = cand.lower()
        seen_queries.add(q_norm)
        prev_query_norm = q_norm

        # Rotate primitive layout variants strictly so repeats inside a video never look alike
        if b.primitive in VARIANTS_BY_PRIMITIVE:
            opts = VARIANTS_BY_PRIMITIVE[b.primitive]
            if is_light and b.primitive == PrimitiveType.DOCUMENT_HIGHLIGHT:
                opts = ["editorial_paper"]
            used_set = used_variants_by_prim.setdefault(b.primitive, set())
            v_idx = seen_variants.get(b.primitive, seed)
            chosen_var = str(b.params.get("variant") or "").strip()
            if not chosen_var or chosen_var not in opts or (chosen_var in used_set and len(used_set) < len(opts)):
                fresh = [o for o in opts if o not in used_set]
                chosen_var = fresh[v_idx % len(fresh)] if fresh else opts[v_idx % len(opts)]
            b.params["variant"] = chosen_var
            used_set.add(chosen_var)
            seen_variants[b.primitive] = v_idx + 1

        b.visual_signature = f"{b.primitive.value}:{b.params.get('variant', 'default')}:{b.camera.value}:{q_norm}"

        # Choreograph varied non-repetitive transitions keyed to narrative turn & primitive
        if idx > 0 and (b.transition_in == "cut" or b.transition_in == prev_tr):
            if b.mood == "crisis":
                chosen_tr: TransitionLiteral = "glitch_split" if not is_light else "flash_cut"
            elif b.primitive in (PrimitiveType.SCENE_DIAGRAM, PrimitiveType.MAP_FLYOVER, PrimitiveType.SPOTLIGHT_STAT):
                chosen_tr = "iris_wipe"
            elif b.primitive in (PrimitiveType.PHOTO_MONTAGE, PrimitiveType.DEPTH_PARALLAX):
                chosen_tr = "flash_cut"
            elif b.primitive in (PrimitiveType.AROLL_PUNCH_HUD, PrimitiveType.BROLL_HUD):
                chosen_tr = "slide_up" if idx % 2 == 1 else "zoom_burst"
            else:
                chosen_tr = TRANSITIONS[(idx + seed) % len(TRANSITIONS)]
            if chosen_tr == prev_tr:
                chosen_tr = TRANSITIONS[(TRANSITIONS.index(chosen_tr) + 1) % len(TRANSITIONS)] if chosen_tr in TRANSITIONS else "whip_pan"
            b.transition_in = chosen_tr
        prev_tr = b.transition_in

        updated_beats.append(b)

    return DirectorPlan(title=plan.title, hook_summary=plan.hook_summary, beats=updated_beats)


def _build_unique_fact_pool(prompt: str, dossier: ResearchDossier) -> list[str]:
    """Return an ordered pool of non-duplicate factual narration sentences."""
    seen: set[str] = set()
    pool: list[str] = []

    def _add(text: str) -> None:
        clean = " ".join(str(text or "").split()).strip()
        if len(clean) < 12:
            return
        norm = re.sub(r"\W+", "", clean.lower())[:96]
        if norm and norm not in seen:
            seen.add(norm)
            pool.append(clean)

    for fact in dossier.key_facts:
        _add(fact)
    if dossier.summary:
        for sent in re.split(r"(?<=[.!?])\s+", dossier.summary):
            _add(sent)

    entities = list(dossier.entities) or [prompt]
    ent_1 = entities[0]
    ent_2 = entities[1] if len(entities) > 1 else prompt
    series = dossier.numeric_series or [18, 34, 56, 78, 92]

    synthesized_fallbacks = [
        f"Closer examination of {prompt} reveals how {ent_1} reshaped incentives across the landscape.",
        f"Behind the headlines, {ent_2} introduced structural shifts that compounded over multiple cycles.",
        f"Tracing {dossier.series_title.lower()} from {series[0]:g} to {series[-1]:g} highlights the inflection point clearly.",
        f"Each decision around {ent_1} created downstream effects that competitors struggled to anticipate.",
        f"Evaluating the primary timeline shows why early execution gave {ent_1} a durable structural advantage.",
        f"Taken together, the empirical trajectory around {prompt} underscores how small edges scale over time.",
    ]
    for fb in synthesized_fallbacks:
        _add(fb)
    return pool


def _build_unique_query_pool(prompt: str, dossier: ResearchDossier) -> list[str]:
    """Build distinct photographic search queries tailored to the topic and its entities."""
    seen: set[str] = set()
    queries: list[str] = []

    def _add(q: str) -> None:
        clean = " ".join(str(q or "").split()).strip()
        if clean and clean.lower() not in seen:
            seen.add(clean.lower())
            queries.append(clean)

    entities = [e.strip() for e in dossier.entities if e and e.strip()]
    kws = [k.strip() for k in dossier.topic_keywords if k and k.strip()]

    for ent in entities[:5]:
        _add(ent)
    _add(prompt)
    for loc in dossier.locations[:2]:
        if loc.get("to_label"):
            _add(f"{loc['to_label']} cityscape skyline")
        if loc.get("from_label"):
            _add(f"{loc['from_label']} architecture")
    for ent in entities[:3]:
        _add(f"{ent} technology")
        _add(f"{ent} headquarters portrait")
    for kw in kws[:4]:
        _add(f"{prompt} {kw}")
    return queries or [prompt]


def _offline_fallback_plan(
    prompt: str,
    dossier: ResearchDossier,
    settings: AppSettings,
    target_duration_sec: int = 120,
) -> DirectorPlan:
    """Build a varied, topic-grounded plan with zero duplicated facts and distinct asset queries."""
    dir_cfg = settings.theme.director_profile
    tone = dir_cfg.get("tone", "magnates_suspense")
    pal = list(dir_cfg.get("accent_palette") or ["#F5A623", "#E53935", "#29B6F6"])
    c1, c2, c3 = pal[0], pal[1 % len(pal)], pal[2 % len(pal)]

    fact_pool = _build_unique_fact_pool(prompt, dossier)
    fact_cursor = [0]

    def next_fact() -> str:
        idx = fact_cursor[0]
        fact_cursor[0] += 1
        if idx < len(fact_pool):
            return fact_pool[idx]
        return f"Further analysis of {prompt} highlights stage {idx + 1} in this unfolding story."

    query_pool = _build_unique_query_pool(prompt, dossier)
    query_cursor = [0]

    def next_query(preferred: str | None = None) -> str:
        if preferred:
            clean = " ".join(preferred.split()).strip()
            if clean:
                return clean
        q = query_pool[query_cursor[0] % len(query_pool)]
        query_cursor[0] += 1
        return q

    entities = list(dossier.entities) or [prompt]
    ent_1 = entities[0]
    ent_2 = entities[1] if len(entities) > 1 else prompt
    has_real_series = len(dossier.numeric_series) >= 3
    series = list(dossier.numeric_series) if has_real_series else []
    short_title = prompt[:48]
    pub_name = _domain_publication(dossier.domain)
    is_warm = tone == "warm_editorial"
    pause_short = 280 if is_warm else 420
    pause_long = 360 if is_warm else 580

    unit_prefix = "$" if dossier.domain == "finance_business" else ""
    unit_suffix = "B" if dossier.domain == "finance_business" else ("%" if dossier.domain == "psychology_mind" else "")
    top_kw = [k.upper() for k in dossier.topic_keywords[:3]] or [prompt.split()[0].upper()]
    lead_hook = next_fact()
    if ent_1.lower() in prompt.lower():
        quote_phrase = textwrap.shorten(f"{prompt}: every small inflection point reshaped the industry.", width=78, placeholder=".")
    else:
        quote_phrase = textwrap.shorten(f"Inside {ent_1}: every small inflection point reshaped what came next.", width=78, placeholder=".")

    # Select archetype deterministically from topic hash so different topics open differently
    archetype = int(hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:4], 16) % 4

    # Use real grounded timeline events when available
    if len(dossier.timeline_events) >= 2:
        milestones = dossier.timeline_events[:4]
    else:
        stage_1 = fact_pool[1] if len(fact_pool) > 1 else lead_hook
        stage_2 = fact_pool[2] if len(fact_pool) > 2 else f"Core mechanism behind {ent_1}"
        stage_3 = fact_pool[3] if len(fact_pool) > 3 else f"Long-term scale of {prompt}"
        milestones = [
            {"tag": "STAGE 01", "title": ent_1.upper()[:24], "detail": textwrap.shorten(stage_1, 82, placeholder="...")},
            {"tag": "STAGE 02", "title": ent_2.upper()[:24], "detail": textwrap.shorten(stage_2, 82, placeholder="...")},
            {"tag": "STAGE 03", "title": "INFLECTION", "detail": textwrap.shorten(stage_3, 82, placeholder="...")},
        ]

    # Unique case-insensitive network node labels from entities + keywords + proper nouns
    raw_candidates = [
        *entities,
        *dossier.topic_keywords,
        *re.findall(r"\b[A-Z][a-zA-Z]{3,}\b", " ".join(fact_pool[:5])),
    ]
    network_nodes: list[str] = []
    seen_nodes: set[str] = set()
    for cand in raw_candidates:
        clean = cand.strip().upper()
        if clean and clean not in seen_nodes and clean not in {"THE", "THIS", "THAT", "WITH", "FROM"}:
            seen_nodes.add(clean)
            network_nodes.append(clean[:18])
        if len(network_nodes) >= 4:
            break
    while len(network_nodes) < 4:
        network_nodes.append(f"PILLAR {len(network_nodes) + 1}")

    montage_queries = []
    for cand in [*entities, *dossier.topic_keywords, prompt]:
        c_str = str(cand or "").strip()
        if c_str and c_str.lower() not in {m.lower() for m in montage_queries}:
            montage_queries.append(c_str)
        if len(montage_queries) >= 4:
            break
    while len(montage_queries) < 4:
        montage_queries.append(query_pool[len(montage_queries) % len(query_pool)])

    def make_chapter() -> StoryBeat:
        return StoryBeat(
            beat_id="b_chapter",
            primitive=PrimitiveType.CHAPTER_CARD,
            camera=CameraPreset.DOLLY_IN,
            accent_color=c1,
            narration_text=lead_hook,
            pause_after_ms=pause_long,
            asset_query=next_query(f"{ent_1} iconic portrait"),
            params={"chapter_num": "01", "title": short_title, "subtitle": f"{ent_1.upper()} — DEEP ANALYSIS"},
            mood="mystery",
        )

    def make_spotlight() -> StoryBeat:
        if not has_real_series:
            return make_scene_diagram("causal_chain")
        text = next_fact() if archetype != 0 else lead_hook
        return StoryBeat(
            beat_id="b_spotlight",
            primitive=PrimitiveType.SPOTLIGHT_STAT,
            camera=CameraPreset.WHIP_ZOOM if not is_warm else CameraPreset.DOLLY_IN,
            accent_color=c2,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{ent_1} milestone"),
            params={
                "stat_label": dossier.series_title or f"{ent_1.upper()} METRICS",
                "counter_start": series[0],
                "counter_end": series[-1],
                "prefix": unit_prefix,
                "suffix": unit_suffix,
                "gauge_pct": min(96, max(28, int(abs(series[-1]) % 100) or 78)),
                "subtitle": textwrap.shorten(text, 90, placeholder="..."),
            },
            mood="mystery",
        )

    def make_parallax() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_parallax",
            primitive=PrimitiveType.DEPTH_PARALLAX,
            camera=CameraPreset.ORBIT_RIGHT,
            accent_color=c1,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(ent_1),
            params={"label_badge": ent_1.upper(), "enable_cutout": True},
            mood="mystery",
        )

    def make_montage() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_montage",
            primitive=PrimitiveType.PHOTO_MONTAGE,
            camera=CameraPreset.ORBIT_LEFT,
            accent_color=c2,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{prompt} visual archive"),
            params={
                "title": f"{ent_1.upper()[:22]} GALLERY",
                "subtitle": textwrap.shorten(f"{prompt} — KEY ARTIFACTS & SCENES", 64, placeholder="..."),
                "photo_queries": montage_queries,
            },
            mood="momentum",
        )

    def make_split() -> StoryBeat:
        text = next_fact()
        compare_left = textwrap.shorten(dossier.summary or lead_hook, 90, placeholder="...")
        return StoryBeat(
            beat_id="b_split",
            primitive=PrimitiveType.SPLIT_COMPARISON,
            camera=CameraPreset.DOLLY_IN,
            accent_color=c3,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{ent_1} vs {ent_2}"),
            params={
                "left_label": "EARLY ERA",
                "left_stat": f"{series[0]:g}{unit_suffix}" if has_real_series else "BEFORE",
                "left_detail": compare_left,
                "right_label": f"{ent_1.upper()[:18]} SCALE",
                "right_stat": f"{series[-1]:g}{unit_suffix}" if has_real_series else "REAL SHIFT",
                "right_detail": textwrap.shorten(text, 90, placeholder="..."),
            },
            mood="momentum",
        )

    def make_network() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_network",
            primitive=PrimitiveType.NETWORK_NODES,
            camera=CameraPreset.ORBIT_LEFT,
            accent_color=c3,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{ent_2} ecosystem"),
            params={"center_label": ent_1[:26], "nodes": network_nodes},
            mood="momentum",
        )

    def make_doc() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_document",
            primitive=PrimitiveType.DOCUMENT_HIGHLIGHT,
            camera=CameraPreset.DOLLY_IN,
            accent_color=c1,
            narration_text=text,
            pause_after_ms=pause_long,
            asset_query=next_query(f"{prompt} document report"),
            params={
                "publication": pub_name,
                "date_str": ent_1.upper()[:24],
                "headline": f"KEY INSIGHT: {prompt[:42].upper()}",
                "quote": text,
            },
            mood="momentum",
        )

    def make_timeline() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_timeline",
            primitive=PrimitiveType.TIMELINE_TRACK,
            camera=CameraPreset.DOLLY_OUT,
            accent_color=c1,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{ent_1} history timeline"),
            params={"milestones": milestones},
            mood="momentum",
        )

    def make_chart() -> StoryBeat:
        if not has_real_series:
            return make_split()
        text = next_fact()
        return StoryBeat(
            beat_id="b_chart",
            primitive=PrimitiveType.CHART_ORBIT,
            camera=CameraPreset.ORBIT_LEFT,
            accent_color=c2,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{prompt} growth data"),
            params={
                "title": dossier.series_title or f"{ent_1.upper()} METRICS",
                "series": series,
                "counter_start": series[0],
                "counter_end": series[-1],
                "unit_prefix": unit_prefix,
                "unit_suffix": unit_suffix,
            },
            mood="momentum",
        )

    def make_hud() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_broll_hud",
            primitive=PrimitiveType.BROLL_HUD,
            camera=CameraPreset.DOLLY_OUT,
            accent_color=c3,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(ent_2),
            params={
                "hud_title": ent_2.upper()[:28],
                "hud_stat": (f"{series[-1]:g}{unit_suffix}" if (has_real_series and unit_suffix) else ent_1.upper()[:20]),
                "hud_desc": textwrap.shorten(text, width=108, placeholder="..."),
            },
            mood="momentum",
        )

    def make_map_or_hud() -> StoryBeat:
        if dossier.locations:
            text = next_fact()
            loc = dossier.locations[0]
            return StoryBeat(
                beat_id="b_map",
                primitive=PrimitiveType.MAP_FLYOVER,
                camera=CameraPreset.DOLLY_IN,
                accent_color=c2,
                narration_text=text,
                pause_after_ms=pause_short,
                asset_query=next_query(f"{loc.get('to_label', ent_1)} aerial"),
                params=loc,
                mood="crisis",
            )
        return make_hud()

    def make_quote() -> StoryBeat:
        return StoryBeat(
            beat_id="b_quote",
            primitive=PrimitiveType.KINETIC_QUOTE,
            camera=CameraPreset.WHIP_ZOOM if not is_warm else CameraPreset.DOLLY_IN,
            accent_color=c3,
            narration_text=quote_phrase,
            pause_after_ms=pause_long,
            asset_query=next_query(f"{prompt} future vision"),
            params={"phrase": quote_phrase, "highlight_words": top_kw},
            mood="resolution",
        )

    def make_infographic(variant: str = "evidence_corkboard") -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_infographic",
            primitive=PrimitiveType.INFOGRAPHIC_BOARD,
            camera=CameraPreset.DOLLY_IN,
            accent_color=c1,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{ent_1} evidence record"),
            params={
                "variant": variant,
                "board_tag": ent_1.upper()[:28],
                "highlight_phrase": top_kw[0] if top_kw else ent_1.upper(),
                "photo_queries": montage_queries[:3],
                "numbers_cited": [f"{series[-1]:g}{unit_suffix}"] if has_real_series else [],
            },
            mood="momentum",
        )

    def make_scene_diagram(variant: str = "feedback_loop") -> StoryBeat:
        text = next_fact()
        words = [w.upper() for w in re.findall(r"[A-Za-z0-9%$]+", text) if len(w) > 3]
        stages = [
            " ".join(words[0:2]) or ent_1.upper()[:18],
            " ".join(words[2:4]) or "COMPOUND SHIFT",
            " ".join(words[4:6]) or "CORE IMPACT",
        ]
        return StoryBeat(
            beat_id="b_diagram",
            primitive=PrimitiveType.SCENE_DIAGRAM,
            camera=CameraPreset.ORBIT_RIGHT,
            accent_color=c1,
            narration_text=text,
            pause_after_ms=pause_short,
            asset_query=next_query(f"{ent_1} mechanism visual"),
            params={
                "variant": variant,
                "diagram_title": (top_kw[0] if top_kw else ent_1).upper()[:32],
                "stages": stages,
                "photo_queries": montage_queries[:2],
            },
            mood="momentum",
        )

    def make_newspaper() -> StoryBeat:
        text = next_fact()
        return StoryBeat(
            beat_id="b_newspaper",
            primitive=PrimitiveType.NEWSPAPER_BRIEF,
            camera=CameraPreset.ORBIT_RIGHT,
            accent_color=c2,
            narration_text=text,
            pause_after_ms=pause_long,
            asset_query=next_query(f"{ent_2} archive headline"),
            params={
                "publication": pub_name,
                "date_str": ent_1.upper()[:22],
                "headline": textwrap.shorten(f"{prompt}: {text}", 68, placeholder="..."),
                "quote": text,
            },
            mood="crisis",
        )

    if archetype == 0:
        beats = [make_spotlight(), make_parallax(), make_infographic("evidence_corkboard"), make_scene_diagram("feedback_loop"), make_newspaper(), make_map_or_hud(), make_quote()]
    elif archetype == 1:
        beats = [make_chapter(), make_network(), make_montage(), make_scene_diagram("causal_chain"), make_chart(), make_map_or_hud(), make_quote()]
    elif archetype == 2:
        beats = [make_chapter(), make_parallax(), make_newspaper(), make_montage(), make_timeline(), make_scene_diagram("scale_balance"), make_quote()]
    else:
        beats = [make_spotlight(), make_infographic("redacted_dossier"), make_newspaper(), make_scene_diagram("funnel_drop"), make_hud(), make_chart(), make_quote()]

    # For longer target durations (> 75s), enrich further with remaining unused primitives
    if target_duration_sec > 75:
        used_prims = {b.primitive for b in beats}
        extras = [
            (PrimitiveType.SCENE_DIAGRAM, lambda: make_scene_diagram("causal_chain")),
            (PrimitiveType.INFOGRAPHIC_BOARD, lambda: make_infographic("terminal_signal")),
            (PrimitiveType.NEWSPAPER_BRIEF, make_newspaper),
            (PrimitiveType.NETWORK_NODES, make_network),
            (PrimitiveType.DOCUMENT_HIGHLIGHT, make_doc),
            (PrimitiveType.TIMELINE_TRACK, make_timeline),
            (PrimitiveType.DEPTH_PARALLAX, make_parallax),
            (PrimitiveType.SPLIT_COMPARISON, make_split),
            (PrimitiveType.CHART_ORBIT, make_chart),
            (PrimitiveType.BROLL_HUD, make_hud),
        ]
        insert_pos = len(beats) - 1
        max_beats = min(12, max(8, round(target_duration_sec / 8.0)))
        for prim, builder in extras:
            if len(beats) >= max_beats:
                break
            if prim not in used_prims:
                beats.insert(insert_pos, builder())
                insert_pos += 1
                used_prims.add(prim)

    renumbered = [b.model_copy(update={"beat_id": f"b{i + 1:02d}_{b.primitive.value.lower()[:8]}"}) for i, b in enumerate(beats)]
    raw_plan = DirectorPlan(title=prompt[:70], hook_summary=lead_hook, beats=renumbered)
    return _enforce_visual_diversity(raw_plan, settings, prompt, dossier=dossier)


def director_plan_from_refined_script(
    pkg: RefinedScriptPackage,
    settings: AppSettings,
    dossier: ResearchDossier | None = None,
) -> DirectorPlan:
    """Convert a Script Surgeon RefinedScriptPackage into a strictly non-repetitive 14-primitive DirectorPlan."""
    dir_cfg = settings.theme.director_profile
    pal = list(dir_cfg.get("accent_palette") or ["#F5A623", "#E53935", "#29B6F6"])
    pub_name = _domain_publication(dossier.domain if dossier else "general")
    top_ents = list(dossier.entities) if (dossier and dossier.entities) else [pkg.title.split(":")[0]]

    # Extract percentage/numeric series directly from refined beats if present before using dossier fallback
    pct_vals: list[float] = []
    for rb_item in pkg.beats:
        for tok in rb_item.numbers_cited:
            if "%" in tok:
                try:
                    pct_vals.append(float(re.sub(r"[^0-9.]", "", tok)))
                except ValueError:
                    pass
    if len(pct_vals) >= 2:
        series = [pct_vals[0] * 0.4, pct_vals[0], (pct_vals[0] + pct_vals[-1]) * 0.5, pct_vals[-1]]
        unit_prefix, unit_suffix, series_label = "", "%", "VERIFIED METRICS (%)"
        has_verified_series = True
    elif dossier and len(dossier.numeric_series) >= 3:
        series = list(dossier.numeric_series)
        unit_prefix = "$" if (dossier.domain == "finance_business" and any(v >= 1.0 for v in series[-2:])) else ""
        unit_suffix = "B" if unit_prefix == "$" else "%"
        series_label = dossier.series_title or "KEY METRIC"
        has_verified_series = True
    else:
        series, unit_prefix, unit_suffix, series_label = [], "", "", "KEY INSIGHT"
        has_verified_series = False

    # Prefer script-derived year milestones over unrelated Wikipedia article prehistory
    script_milestones: list[dict[str, str]] = []
    seen_ms_yr: set[str] = set()
    for rb_item in pkg.beats:
        ym = re.search(r"\b(19\d{2}|20[0-2]\d)\b", rb_item.spoken_text)
        if ym and ym.group(1) not in seen_ms_yr:
            seen_ms_yr.add(ym.group(1))
            script_milestones.append(
                {
                    "tag": ym.group(1),
                    "title": (rb_item.highlight_phrase or top_ents[0])[:24].upper(),
                    "detail": textwrap.shorten(rb_item.spoken_text, 84, placeholder="..."),
                }
            )

    valid_prims = {p.value: p for p in PrimitiveType}
    beats: list[StoryBeat] = []
    for idx, rb in enumerate(pkg.beats):
        prim = valid_prims.get(rb.preferred_primitive, PrimitiveType.INFOGRAPHIC_BOARD)
        c = pal[idx % len(pal)]
        params: dict[str, Any] = {"variant": rb.visual_layout} if rb.visual_layout else {}

        if prim == PrimitiveType.INFOGRAPHIC_BOARD:
            params.update(
                {
                    "variant": rb.visual_layout or "evidence_corkboard",
                    "board_tag": (rb.highlight_phrase or rb.asset_query)[:28],
                    "highlight_phrase": rb.highlight_phrase,
                    "numbers_cited": rb.numbers_cited,
                    "photo_queries": [rb.asset_query, f"{rb.asset_query} context", top_ents[idx % len(top_ents)]],
                }
            )
        elif prim == PrimitiveType.SCENE_DIAGRAM:
            words = [w.upper() for w in re.findall(r"[A-Za-z0-9%$]+", rb.spoken_text) if len(w) > 3]
            stages = [
                " ".join(words[0:2]) or (rb.highlight_phrase or top_ents[0])[:18].upper(),
                " ".join(words[2:4]) or "MECHANISM",
                " ".join(words[4:6]) or "OUTCOME",
            ]
            params.update(
                {
                    "variant": rb.visual_layout or "feedback_loop",
                    "diagram_title": (rb.highlight_phrase or rb.asset_query)[:34],
                    "stages": stages,
                    "left_label": stages[0],
                    "right_label": stages[2],
                    "photo_queries": [rb.asset_query, *top_ents[:2]],
                }
            )
        elif prim == PrimitiveType.NEWSPAPER_BRIEF:
            params.update(
                {
                    "publication": pub_name,
                    "date_str": (rb.numbers_cited[0] if rb.numbers_cited else top_ents[0])[:22],
                    "headline": textwrap.shorten(pkg.title, 54, placeholder="..."),
                    "quote": rb.spoken_text,
                }
            )
        elif prim == PrimitiveType.DEPTH_PARALLAX:
            params.update({"label_badge": (rb.highlight_phrase or rb.asset_query).upper()[:24], "enable_cutout": True})
        elif prim == PrimitiveType.PHOTO_MONTAGE:
            params.update(
                {
                    "title": (rb.highlight_phrase or pkg.title)[:24].upper(),
                    "subtitle": textwrap.shorten(rb.spoken_text, 64, placeholder="..."),
                    "photo_queries": [rb.asset_query, f"{rb.asset_query} detail", *top_ents[:2]],
                }
            )
        elif prim == PrimitiveType.CHART_ORBIT:
            if not has_verified_series:
                prim = PrimitiveType.SPLIT_COMPARISON
                params.update(
                    {
                        "left_label": "CONVENTIONAL VIEW",
                        "left_stat": "ASSUMPTION",
                        "left_detail": textwrap.shorten(rb.original_excerpt or pkg.title, 82, placeholder="..."),
                        "right_label": (rb.highlight_phrase or top_ents[0])[:18].upper(),
                        "right_stat": rb.numbers_cited[0] if rb.numbers_cited else "KEY SHIFT",
                        "right_detail": textwrap.shorten(rb.spoken_text, 82, placeholder="..."),
                    }
                )
            else:
                params.update(
                    {
                        "title": series_label,
                        "series": series,
                        "counter_start": series[0],
                        "counter_end": series[-1],
                        "unit_prefix": unit_prefix,
                        "unit_suffix": unit_suffix,
                    }
                )
        elif prim == PrimitiveType.SPOTLIGHT_STAT:
            if rb.numbers_cited:
                raw_tok = rb.numbers_cited[0]
                num_hint = float(re.sub(r"[^0-9.]", "", raw_tok) or (series[-1] if series else 0))
                stat_pre = "$" if "$" in raw_tok else ""
                stat_suf = "%" if "%" in raw_tok else ("M" if "million" in raw_tok.lower() else ("B" if "billion" in raw_tok.lower() else ""))
                params.update(
                    {
                        "stat_label": (rb.highlight_phrase or series_label).upper()[:24],
                        "counter_start": 0,
                        "counter_end": num_hint,
                        "prefix": stat_pre,
                        "suffix": stat_suf,
                        "gauge_pct": min(95, max(35, int(num_hint) if stat_suf == "%" else 78)),
                        "subtitle": textwrap.shorten(rb.spoken_text, 88, placeholder="..."),
                    }
                )
            elif has_verified_series:
                params.update(
                    {
                        "stat_label": (rb.highlight_phrase or series_label).upper()[:24],
                        "counter_start": 0,
                        "counter_end": series[-1],
                        "prefix": unit_prefix,
                        "suffix": unit_suffix,
                        "gauge_pct": min(95, max(35, int(series[-1]) if unit_suffix == "%" else 78)),
                        "subtitle": textwrap.shorten(rb.spoken_text, 88, placeholder="..."),
                    }
                )
            else:
                prim = PrimitiveType.BROLL_HUD
                params.update(
                    {
                        "hud_title": (rb.highlight_phrase or top_ents[0])[:26].upper(),
                        "hud_stat": "KEY INSIGHT",
                        "hud_desc": textwrap.shorten(rb.spoken_text, 96, placeholder="..."),
                    }
                )
        elif prim == PrimitiveType.SPLIT_COMPARISON:
            params.update(
                {
                    "left_label": "SURFACE BELIEF",
                    "left_stat": "BEFORE",
                    "left_detail": textwrap.shorten(rb.original_excerpt or pkg.title, 82, placeholder="..."),
                    "right_label": "REAL MECHANISM",
                    "right_stat": rb.numbers_cited[0] if rb.numbers_cited else "SHIFT",
                    "right_detail": textwrap.shorten(rb.spoken_text, 82, placeholder="..."),
                }
            )
        elif prim == PrimitiveType.TIMELINE_TRACK:
            ms = (
                script_milestones[:4]
                if len(script_milestones) >= 2
                else (
                    dossier.timeline_events[:4]
                    if dossier and len(dossier.timeline_events) >= 2
                    else [
                        {"tag": "PHASE 01", "title": top_ents[0][:20].upper(), "detail": textwrap.shorten(pkg.winning_hook.text, 78, placeholder="...")},
                        {"tag": "PHASE 02", "title": "ESCALATION", "detail": textwrap.shorten(rb.spoken_text, 78, placeholder="...")},
                        {"tag": "PHASE 03", "title": "PAYOFF", "detail": textwrap.shorten(pkg.beats[-1].spoken_text, 78, placeholder="...")},
                    ]
                )
            )
            params.update({"milestones": ms})
        elif prim == PrimitiveType.MAP_FLYOVER:
            if dossier and dossier.locations:
                params.update(dossier.locations[0])
            else:
                prim = PrimitiveType.BROLL_HUD
                params.update({"hud_title": rb.asset_query[:26].upper(), "hud_stat": rb.numbers_cited[0] if rb.numbers_cited else "KEY FACT", "hud_desc": textwrap.shorten(rb.spoken_text, 96, placeholder="...")})
        elif prim == PrimitiveType.NETWORK_NODES:
            nodes = [e[:18].upper() for e in top_ents[:4]]
            while len(nodes) < 4:
                nodes.append(f"PILLAR {len(nodes) + 1}")
            params.update({"center_label": top_ents[0][:24], "nodes": nodes})
        elif prim == PrimitiveType.DOCUMENT_HIGHLIGHT:
            params.update({"publication": pub_name, "date_str": top_ents[0][:22].upper(), "headline": pkg.title[:48].upper(), "quote": rb.spoken_text})
        elif prim == PrimitiveType.BROLL_HUD:
            params.update({"hud_title": (rb.highlight_phrase or rb.asset_query)[:28].upper(), "hud_stat": rb.numbers_cited[0] if rb.numbers_cited else "EVIDENCE", "hud_desc": textwrap.shorten(rb.spoken_text, 102, placeholder="...")})
        elif prim == PrimitiveType.CHAPTER_CARD:
            params.update({"chapter_num": f"{idx + 1:02d}", "title": pkg.title[:48], "subtitle": rb.highlight_phrase.upper()})
        elif prim == PrimitiveType.KINETIC_QUOTE:
            hl = [w.upper() for w in rb.highlight_phrase.split()[:2]] or [top_ents[0].upper()]
            params.update({"phrase": textwrap.shorten(rb.spoken_text, 88, placeholder="."), "highlight_words": hl})

        beats.append(
            StoryBeat(
                beat_id=f"b{idx + 1:02d}_{prim.value.lower()[:8]}",
                primitive=prim,
                camera=CAMERAS[idx % len(CAMERAS)],
                accent_color=c,
                narration_text=rb.spoken_text,
                pause_after_ms=rb.pause_after_ms,
                asset_query=rb.asset_query,
                params=params,
                mood=rb.mood,
                sfx_word=rb.sfx_word,
                sfx_name=rb.sfx_name,
                speech_speed=PACE_SPEED_MAP.get(rb.pace, 1.0),
            )
        )

    raw_plan = DirectorPlan(title=pkg.recommended_title[:70], hook_summary=pkg.winning_hook.text, beats=beats)
    return _enforce_visual_diversity(raw_plan, settings, f"{pkg.title}_{pkg.format}", dossier=dossier)


def create_director_plan(
    prompt: str,
    dossier: ResearchDossier,
    settings: AppSettings,
    target_duration_sec: int = 120,
) -> DirectorPlan:
    """Generate a high-variety, anti-repetitive 14-primitive 3D plan matched to topic and style."""
    router = FreeLLMRouter(settings)
    if not router.has_any_key():
        return _offline_fallback_plan(prompt, dossier, settings, target_duration_sec=target_duration_sec)

    dir_cfg = settings.theme.director_profile
    tone = dir_cfg.get("tone", "magnates_suspense")
    pal = list(dir_cfg.get("accent_palette") or ["#F5A623", "#E53935", "#29B6F6"])
    min_s = float(dir_cfg.get("shot_min_sec", 3.5))
    max_s = float(dir_cfg.get("shot_max_sec", 7.0))
    avg_beat = (min_s + max_s) / 2.0
    target_beats = max(6, min(42, round(target_duration_sec / avg_beat)))

    tone_instructions = {
        "warm_editorial": (
            "You are an editorial video essayist blending Vox's visual clarity with Ali Abdaal's warm, curious tone. "
            "Write empathetic, conversational narration with zero movie-trailer doom."
        ),
        "cyber_analytical": (
            "You are a futuristic tech & science documentary director. Write crisp, crystal-clear technical narration "
            "breaking complex mechanisms into concrete visual metaphors."
        ),
        "noir_investigative": (
            "You are an investigative cold-case documentary director (Lemmino style). Write measured, atmospheric, "
            "fact-driven narration grounded strictly in dates, places, and evidence."
        ),
        "magnates_suspense": (
            "You are an elite documentary director crafting MagnatesMedia-style 3D visual essays. "
            "Write sharp, suspenseful, concrete narration grounded in real figures and events."
        ),
    }
    sys_inst = tone_instructions.get(tone, tone_instructions["magnates_suspense"])

    llm_prompt = (
        f"Topic: {prompt}\n"
        f"Domain: {dossier.domain}\n"
        f"Target duration: ~{target_duration_sec} seconds (~{target_beats} beats, {min_s}-{max_s}s per beat).\n"
        f"Grounded Dossier:\n{dossier.model_dump_json(indent=2)}\n\n"
        "STRICT VISUAL VARIETY & RELEVANCE RULES:\n"
        "1. NEVER repeat the same primitive on consecutive beats, and NEVER repeat narration sentences or key_facts across beats.\n"
        "2. Assign a UNIQUE, specific photographic `asset_query` on EVERY beat (never repeat asset_query across beats).\n"
        "3. Use InfographicBoard3D, NewspaperBrief3D, and PhotoMontage3D prominently alongside 3D scenes.\n"
        "4. Use the FULL 15-primitive palette dynamically:\n"
        "   - SceneDiagram3D: asset_query='<primary concept photo>', params={variant:'feedback_loop'|'scale_balance'|'funnel_drop'|'causal_chain', diagram_title:'...', stages:['...','...','...'], photo_queries:[...]}\n"
        "   - InfographicBoard3D: asset_query='<primary visual query>', params={variant:'evidence_corkboard'|'process_pipeline'|'redacted_dossier'|'terminal_signal', board_tag:'...', highlight_phrase:'...', numbers_cited:[...], photo_queries:[...]}\n"
        "   - NewspaperBrief3D: asset_query='<photo inside article>', params={publication:'...', date_str:'...', headline:'...', quote:'...'}\n"
        "   - ChapterCard3D: asset_query='<opener photo>', params={variant:'orbital_rings'|'monolith_pillars'|'minimal_split', chapter_num:'01', title:'...', subtitle:'...'}\n"
        "   - DepthParallax3D: asset_query='<specific topic photo>', params={label_badge:'...', enable_cutout:true}\n"
        "   - PhotoMontage3D: asset_query='<primary gallery query>', params={variant:'fan_stack'|'depth_carousel', title:'...', subtitle:'...', photo_queries:['<q1>','<q2>','<q3>','<q4>']}\n"
        "   - DocumentHighlight3D: asset_query='<archival photo>', params={variant:'editorial_paper'|'dark_dossier', publication:'...', date_str:'...', headline:'...', quote:'...'}\n"
        "   - ChartOrbit3D: asset_query='<topic backdrop photo>', params={variant:'bars_and_curve'|'area_glow'|'step_staircase', title:'...', series:[...], counter_start:n, counter_end:n, unit_prefix:'', unit_suffix:'%'}\n"
        "   - MapFlyover3D: ONLY if real geography applies: asset_query='<destination city photo>', params={from_label:'...', to_label:'...', from_coords:[lat,lon], to_coords:[lat,lon]}\n"
        "   - BrollHUDComposite: asset_query='<specific topic visual>', params={variant:'angled_left'|'angled_right'|'floating_pip', hud_title:'...', hud_stat:'...', hud_desc:'...'}\n"
        "   - KineticQuote3D: asset_query='<thematic photo>', params={variant:'center_pill'|'diagonal_kinetic'|'backdrop_giant', phrase:'...', highlight_words:['...']}\n"
        "   - SplitComparison3D: asset_query='<comparison backdrop>', params={left_label:'...', left_stat:'...', left_detail:'...', right_label:'...', right_stat:'...', right_detail:'...'}\n"
        "   - TimelineTrack3D: asset_query='<historical era photo>', params={milestones:[{tag:'...', title:'...', detail:'...'}, ...]}\n"
        "   - NetworkNodes3D: asset_query='<ecosystem photo>', params={center_label:'...', nodes:['...', '...', '...', '...']}\n"
        "   - SpotlightStat3D: asset_query='<subject portrait/event>', params={stat_label:'...', counter_start:0, counter_end:n, prefix:'', suffix:'%', gauge_pct:80, subtitle:'...'}\n\n"
        f"Allowed accent_color hexes: {', '.join(pal)}.\n"
        "Vary camera presets and transition_in ('whip_pan', 'zoom_burst', 'flash_cut', 'slide_up', 'iris_wipe', 'cross_dissolve', 'glitch_split') across beats."
    )
    try:
        raw_plan = router.generate_structured(llm_prompt, DirectorPlan, system_instruction=sys_inst)
        return _enforce_visual_diversity(raw_plan, settings, prompt, dossier=dossier)
    except Exception:
        return _offline_fallback_plan(prompt, dossier, settings, target_duration_sec=target_duration_sec)
