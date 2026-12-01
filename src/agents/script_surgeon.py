"""Script & Title Surgeon: analyzes raw title+script and rewrites for high retention, hooks, and bespoke visuals."""

from __future__ import annotations

import hashlib
import re
import textwrap
from typing import Literal

from pydantic import BaseModel, Field

from src.agents.hook_scorer import (
    HookEvaluation,
    TitleLintResult,
    generate_thumb_candidates,
    lint_title_and_thumb,
    load_hook_formulas,
    rank_hooks,
    score_hook,
)
from src.agents.llm_client import FreeLLMRouter
from src.agents.researcher import KNOWN_CITIES, ResearchDossier
from src.core.config import PROJECT_ROOT, AppSettings
from src.media.visual_matcher import synthesize_broll_queries

PACE_SPEED_MAP: dict[str, float] = {
    "slow": 0.90,
    "normal": 0.97,
    "fast": 1.02,
}

BANNED_OPENERS_RE = re.compile(
    r"^(?:(?:in today'?s video|welcome back(?: to the channel)?|hey guys|hello everyone|"
    r"before we (?:get started|begin)|without further ado|today we are going to talk about|"
    r"let'?s dive (?:right )?into(?: it)?|so basically|as we all know)[,:\s—-]*)+",
    re.I,
)

VOICE_DEFAULT_BANNED = {
    "unlock", "game-changer", "let's dive into", "let's dive", "dive right into", "dive into", "dive in",
    "let's get into it", "today's video", "delve", "tapestry", "revolutionize", "revolutionized",
    "mind-blowing", "buckle up", "needless to say",
}


class HookCandidate(BaseModel):
    formula_hint: str
    text: str
    verdict: int = 0
    band: str = "WORKABLE"
    matched_formula: str = "Unclassified"


class RefinedBeat(BaseModel):
    beat_id: str
    spoken_text: str = Field(min_length=5)
    original_excerpt: str = ""
    pace: Literal["slow", "normal", "fast"] = "normal"
    pause_after_ms: int = Field(default=320, ge=120, le=1200)
    mood: Literal["mystery", "momentum", "crisis", "resolution"] = "mystery"
    sfx_word: str | None = None
    sfx_name: str | None = None
    visual_intent: str = ""
    preferred_primitive: str = "InfographicBoard3D"
    visual_layout: str = "evidence_corkboard"
    asset_query: str = ""
    highlight_phrase: str = ""
    numbers_cited: list[str] = Field(default_factory=list)


class RefinedScriptPackage(BaseModel):
    title: str
    format: Literal["long_form", "short_form"] = "long_form"
    recommended_title: str
    recommended_thumb_text: str
    title_lint: TitleLintResult
    hook_candidates: list[HookCandidate] = Field(min_length=1)
    winning_hook: HookCandidate
    retention_changes: list[str] = Field(default_factory=list)
    beats: list[RefinedBeat] = Field(min_length=3)


class _LLMRefinedOutput(BaseModel):
    recommended_title: str
    recommended_thumb_text: str
    hook_candidates: list[str] = Field(min_length=3, max_length=7)
    retention_changes: list[str] = Field(default_factory=list)
    beats: list[RefinedBeat] = Field(min_length=3)


def load_voice_profile() -> tuple[str, set[str]]:
    """Read config/voice.md and parse custom banned phrases if available."""
    vp = PROJECT_ROOT / "config" / "voice.md"
    if not vp.exists():
        return "", set(VOICE_DEFAULT_BANNED)
    raw = vp.read_text(encoding="utf-8")
    banned = set(VOICE_DEFAULT_BANNED)
    m = re.search(r"## Words & Clichés We Never Use\s+([\s\S]*?)(?:\n## |\Z)", raw, re.I)
    if m:
        for item in re.findall(r'"([^"]+)"', m.group(1)):
            banned.add(item.strip().lower())
    return raw, banned


def _strip_fluff_and_cliches(text: str, banned: set[str]) -> str:
    clean = " ".join(text.split()).strip()
    clean = BANNED_OPENERS_RE.sub("", clean).strip()
    for phrase in sorted(banned, key=len, reverse=True):
        if len(phrase) >= 4:
            clean = re.sub(rf"\b{re.escape(phrase)}\b", "", clean, flags=re.I)
    clean = re.sub(r"\s+([,.;!?])", r"\1", clean)
    clean = re.sub(r"\s{2,}", " ", clean).strip()
    if clean and clean[0].islower():
        clean = clean[0].upper() + clean[1:]
    return clean


def _split_script_sentences(raw_script: str, is_shorts: bool) -> list[str]:
    """Break user draft into crisp, single-idea spoken sentences."""
    text = re.sub(r"\r\n?", "\n", raw_script).strip()
    raw_lines = [ln.strip() for ln in re.split(r"(?<=[.!?])\s+|\n+", text) if ln.strip()]
    beats: list[str] = []
    max_words = 20 if is_shorts else 27
    for chunk in raw_lines:
        words = chunk.split()
        if len(words) <= max_words:
            beats.append(chunk)
        else:
            # Split cleanly on dramatic clause pivots first
            parts = re.split(r"\s*(?:;|—|,\s+(?:but|yet|until|while|which|because)\s+)\s*", chunk)
            for p in parts:
                p = p.strip(" ,;")
                if not p:
                    continue
                if p[-1] not in ".!?":
                    p += "."
                beats.append(p)
    return [b for b in beats if len(b.split()) >= 4]


def _extract_metrics_and_entities(text: str) -> tuple[list[str], list[str], list[str]]:
    numbers = re.findall(
        r"(?:US)?\$?\d[\d,.]*(?:\s?(?:trillion|billion|million|percent|%|[KMBT]\b|years?|months?|days?|minutes?|hours?))?",
        text,
        re.I,
    )
    clean_nums = list(dict.fromkeys(" ".join(n.split()) for n in numbers if any(ch.isdigit() for ch in n)))
    years = list(dict.fromkeys(re.findall(r"\b(18\d{2}|19\d{2}|20[0-2]\d)\b", text)))
    ents: list[str] = []
    skip_words = {
        "The", "This", "That", "When", "Then", "Most", "Every", "Behind", "Inside",
        "Here", "Why", "How", "Yet", "Until", "Despite", "Actually", "Still",
        "Meanwhile", "However", "Today", "Welcome", "Because", "Since", "Although",
        "Within", "Outside", "During", "Between", "Morning", "Evening", "Afternoon",
        "Night", "Early", "English", "Dutch", "Scots", "Latin", "French",
    }
    for m in re.finditer(r"\b([A-Z][a-zA-Z0-9-]+(?:\s+[A-Z][a-zA-Z0-9-]+){0,2})\b", text):
        cand = m.group(1).strip()
        if cand in skip_words or cand.split()[0] in skip_words or len(cand) < 3:
            continue
        if cand not in ents:
            ents.append(cand)
    return clean_nums, years, ents[:10]


def _build_beat_asset_query(sentence: str, title: str, entities: list[str], used_queries: set[str], idx: int) -> str:
    """Derive a distinct photographic B-roll query aligned semantically to the exact spoken sentence."""
    low = sentence.lower()
    for city_key, loc in KNOWN_CITIES.items():
        if city_key in low:
            city_label = loc[0] if isinstance(loc, (tuple, list)) else str(loc)
            q = f"{city_label} architecture cityscape"
            if q.lower() not in used_queries:
                used_queries.add(q.lower())
                return q

    line_ents = [e for e in entities if e.lower() in low]
    core_subj = line_ents[0] if line_ents else (entities[idx % len(entities)] if entities else "")
    sem_cands = synthesize_broll_queries(
        spoken_line=sentence,
        title=title,
        domain="general",
        main_entity=core_subj,
        is_establish=(idx == 0),
        used_queries=used_queries,
    )
    if sem_cands:
        used_queries.add(sem_cands[0].lower())
        return sem_cands[0]
    fallback = f"{core_subj or title} scene {idx + 1}".strip()
    used_queries.add(fallback.lower())
    return fallback


def _pick_word_and_sfx(sentence: str, mood: str) -> tuple[str | None, str | None]:
    """Identify the most impactful spoken anchor word in the line and matching SFX."""
    m_dollar = re.search(r"(\$[\d,.]+\w*|\d+(?:\.\d+)?%)", sentence)
    if m_dollar:
        return m_dollar.group(1), ("sub_drop" if mood == "crisis" else "ticker_rise")
    m_year = re.search(r"\b(19\d{2}|20[0-2]\d)\b", sentence)
    if m_year:
        return m_year.group(1), "typewriter_click"
    m_turn = re.search(r"\b(until|collapsed|vanished|flipped|exploded|erased|secretly|suddenly|bankrupt)\b", sentence, re.I)
    if m_turn:
        return m_turn.group(1), "sub_drop"
    m_doc = re.search(r"\b(memo|report|filing|document|study|leak|patent|letter)\b", sentence, re.I)
    if m_doc:
        return m_doc.group(1), "paper_slap"
    return None, None


def _select_unique_visual_engine(
    sentence: str,
    idx: int,
    total_beats: int,
    used_layouts: list[str],
    has_location: bool,
    is_shorts: bool,
) -> tuple[str, str, str]:
    """Choose a bespoke non-repetitive visual primitive + sub-layout matched to the line's semantics."""
    low = sentence.lower()
    prev_prim = used_layouts[-1].split(":")[0] if used_layouts else ""

    candidates: list[tuple[str, str, str]] = []
    if has_location and "MapFlyover3D" not in [u.split(":")[0] for u in used_layouts]:
        candidates.append(("MapFlyover3D", "vector_arc", "Geographic hub flight path grounded in this line"))
    if re.search(r"\b(versus|vs\.?|compare|compared|instead|while rivals|before|after|trade-?off|balance|cost)\b", low):
        candidates.append(("SceneDiagram3D", "scale_balance", "Animated balance fulcrum weighing opposing forces"))
        candidates.append(("SplitComparison3D", "split_cards", "Head-to-head contrasting comparison cards"))
    if re.search(r"\b(loop|cycle|habit|compoun|snowball|spiral|feedback|reinforce)\b", low):
        candidates.append(("SceneDiagram3D", "feedback_loop", "Circular glowing feedback loop diagram with photo core"))
    if re.search(r"\b(filter|shrink|concentrate|only|top \d|narrow|drop)\b", low):
        candidates.append(("SceneDiagram3D", "funnel_drop", "Animated multi-stage narrowing funnel diagram"))
    if re.search(r"\b(\d+%|\$\d|billion|trillion|million|growth|revenue|climb|drop|surge)\b", low):
        candidates.append(("ChartOrbit3D", "area_glow" if idx % 2 == 0 else "bars_and_curve", "Animated 3D metric curve synced to figure"))
        candidates.append(("SpotlightStat3D", "radial_gauge", "Hero numeric counter & radial gauge"))
    if idx > 0 and re.search(r"\b(19\d{2}|20[0-2]\d|decade|timeline|first|then|later)\b", low):
        candidates.append(("TimelineTrack3D", "rail_milestones", "Chronological milestone gallery with thumbnails"))
    if re.search(r"\b(secret|hidden|memo|file|filing|proof|evidence|internal|report|leak)\b", low):
        candidates.append(("InfographicBoard3D", "redacted_dossier", "Declassified dossier with animated redaction unmask"))
        candidates.append(("NewspaperBrief3D", "broadsheet_photo", "Multi-column editorial press clipping with photo"))
    if re.search(r"\b(step|process|system|cause|triggers|chain|network|connect|leads to)\b", low):
        candidates.append(("SceneDiagram3D", "causal_chain", "Animated cascading cause-and-effect diagram"))
        candidates.append(("InfographicBoard3D", "process_pipeline", "Animated causal diagram parsed from sentence mechanics"))
        candidates.append(("NetworkNodes3D", "photo_medallions", "Interactive orbital node network"))
    if re.search(r"\b(code|data|algorithm|chip|market|ticker|stock|server)\b", low):
        candidates.append(("InfographicBoard3D", "terminal_signal", "Live technical signal terminal & photo vignette"))

    # Rich rotation fallback across all 15 visual engines so zero repetition happens
    palette_cycle: list[tuple[str, str, str]] = [
        ("DepthParallax3D", "cutout_focus", "2.5D depth-separated hero photo cutout"),
        ("SceneDiagram3D", "feedback_loop" if idx % 2 == 0 else "causal_chain", "Bespoke animated SVG + 3D concept architecture"),
        ("InfographicBoard3D", "evidence_corkboard", "Pinned photo evidence corkboard with connector lines"),
        ("NewspaperBrief3D", "broadsheet_photo", "Archival press headline with marker sweep & embedded photo"),
        ("PhotoMontage3D", "fan_stack" if idx % 2 == 0 else "depth_carousel", "Multi-photo animated showcase stack"),
        ("BrollHUDComposite", "angled_left" if idx % 2 == 0 else "angled_right", "3D angled visual card with glass proof overlay"),
        ("InfographicBoard3D", "process_pipeline", "Visual process breakdown board"),
        ("SpotlightStat3D", "radial_gauge", "Focal stat ring & bold anchor metric"),
        ("KineticQuote3D", "backdrop_giant" if is_shorts else "diagonal_kinetic", "High-contrast kinetic typographic climax"),
    ]
    candidates.extend(palette_cycle)

    for prim, layout, intent in candidates:
        sig = f"{prim}:{layout}"
        if prim == prev_prim:
            continue
        # Allow repeating a broad primitive only if its structural sub-layout hasn't appeared yet
        if sig not in used_layouts:
            used_layouts.append(sig)
            return prim, layout, intent

    # Ultimate fallback avoiding consecutive primitive match
    for prim, layout, intent in palette_cycle:
        if prim != prev_prim:
            used_layouts.append(f"{prim}:{layout}")
            return prim, layout, intent
    return "PhotoMontage3D", "fan_stack", "Curated multi-photo visual sequence"


def _synthesize_5_hooks_offline(title: str, sentences: list[str], nums: list[str], years: list[str], ents: list[str]) -> list[str]:
    """Construct 5 distinct high-retention hook variations anchored strictly to title + real script facts."""
    subject = ents[0] if ents else title.split(":")[0]
    fact_fig = nums[0] if nums else (years[0] if years else "")
    core_fact = next((s for s in sentences if any(c.isdigit() for c in s)), sentences[0] if sentences else title)
    core_short = textwrap.shorten(core_fact.rstrip("."), 88, placeholder="")
    clean_title = title.rstrip(".?!")

    cands = [
        # 1. Consequence-first / Scale Contrast
        (
            f"{clean_title}: behind {fact_fig} sat one overlooked flaw nobody priced in—until the bill arrived."
            if fact_fig
            else f"{clean_title}: on the surface it looked unstoppable, yet one hidden mechanism changed everything."
        ),
        # 2. Mystery Paradox grounded in core fact
        f"{core_short}—yet almost everyone missed the real trigger behind {subject}.",
        # 3. Timeline Reversal
        (
            f"Back in {years[0]}, nobody guessed {subject} would flip {clean_title.lower()} upside down."
            if years
            else f"It started quietly with {subject}, long before anyone saw the real cost coming."
        ),
        # 4. Broken Expectation
        f"Most people assume {clean_title.lower()} was an overnight accident—yet the warning signs were public from day one.",
        # 5. Paradox Question
        f"Why did {subject} trigger {clean_title.lower()} even when every surface metric looked completely fine?",
    ]
    return [c.strip() for c in cands if c and len(c.split()) >= 6]


def _refine_offline(
    title: str,
    raw_script: str,
    fmt: Literal["long_form", "short_form"],
    dossier: ResearchDossier | None,
) -> RefinedScriptPackage:
    _, banned = load_voice_profile()
    is_shorts = fmt == "short_form"
    cleaned_full = _strip_fluff_and_cliches(raw_script, banned)
    raw_beats = _split_script_sentences(cleaned_full, is_shorts=is_shorts)
    anchor_words = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", f"{title} {cleaned_full}")} - {
        "that", "this", "with", "from", "your", "have", "will", "into", "they", "when", "what", "about", "there", "faster", "within", "early"
    }
    if dossier and len(raw_beats) < 4:
        for f in dossier.key_facts:
            f_words = {w.lower() for w in re.findall(r"[A-Za-z]{4,}", f)}
            if len(anchor_words & f_words) >= 2 and f not in raw_beats:
                raw_beats.append(f)

    # Expand 3-line short drafts into punchy micro-beats without leaving the user's topic
    if is_shorts and len(raw_beats) < 4 and len(raw_beats) >= 2:
        expanded: list[str] = []
        for b in raw_beats:
            sub = [s.strip() for s in re.split(r",\s+|—|\s+(?:triggering|causing|making)\s+", b) if len(s.split()) >= 4]
            if len(sub) >= 2:
                expanded.extend(p if p[-1] in ".!?" else f"{p}." for p in sub)
            else:
                expanded.append(b)
        if len(expanded) >= len(raw_beats):
            raw_beats = expanded

    nums, years, ents = _extract_metrics_and_entities(cleaned_full + " " + title)
    if not ents:
        # Derive clean visual noun anchors directly from title & script when no Proper Nouns exist
        toks = [w.strip(",.;:!?\"'()") for w in f"{title} {cleaned_full}".split() if len(w.strip(",.;:!?\"'()")) >= 5]
        ents = [t for t in dict.fromkeys(toks) if t.lower() not in {"beats", "wakes", "faster", "within", "outside", "healthy", "minutes", "triggering"}][:6]
    if dossier and dossier.entities:
        relevant_dossier_ents = [
            e for e in dossier.entities
            if any(tok in anchor_words for tok in re.findall(r"[A-Za-z]{4,}", e.lower()))
        ]
        ents = list(dict.fromkeys([*ents, *relevant_dossier_ents]))

    hook_strings = _synthesize_5_hooks_offline(title, raw_beats, nums, years, ents)
    evals: list[HookEvaluation] = rank_hooks(hook_strings, title=title, mode="documentary")
    candidates = [
        HookCandidate(
            formula_hint=f"Auto-synthesized ({ev.formula})",
            text=ev.hook,
            verdict=ev.verdict,
            band=ev.band,
            matched_formula=ev.formula,
        )
        for ev in evals
    ]
    winner = candidates[0]

    # Build retention changes report
    changes = [
        f"Tested 5 hook variations; selected '{winner.matched_formula}' ({winner.verdict}/100 {winner.band}).",
        "Stripped throat-clearing intros/filler phrases and aligned Beat 1 directly to the title promise.",
        f"Segmented script into {len(raw_beats)} pace-controlled single-idea beats with word-synced SFX anchors.",
    ]

    # Replace weak flat opening line if winner brings sharper tension
    body_lines = list(raw_beats)
    if body_lines:
        raw_first_eval = score_hook(body_lines[0], title=title, mode="documentary")
        if winner.verdict > raw_first_eval.verdict + 5:
            body_lines[0] = winner.text
            changes.append(f"Upgraded Beat 1 hook verdict from {raw_first_eval.verdict} ({raw_first_eval.band}) -> {winner.verdict} ({winner.band}).")
        else:
            winner = HookCandidate(
                formula_hint="Original Opening Retained",
                text=body_lines[0],
                verdict=raw_first_eval.verdict,
                band=raw_first_eval.band,
                matched_formula=raw_first_eval.formula,
            )

    if is_shorts:
        # Keep tight 4-6 beats for Shorts & add seamless loop-back line
        body_lines = body_lines[:5]
        if len(body_lines) >= 3 and "?" not in body_lines[-1]:
            body_lines[-1] = textwrap.shorten(
                f"{body_lines[-1].rstrip('.')}—and that takes you right back to the very first clue.",
                145,
                placeholder=".",
            )

    used_queries: set[str] = set()
    used_layouts: list[str] = []
    beats: list[RefinedBeat] = []
    total = len(body_lines)
    for idx, line in enumerate(body_lines):
        clean_line = _strip_fluff_and_cliches(line, banned)
        ratio = idx / max(1, total - 1)
        if idx == 0:
            mood: Literal["mystery", "momentum", "crisis", "resolution"] = "mystery"
        elif ratio < 0.45:
            mood = "momentum"
        elif ratio < 0.82:
            mood = "crisis" if re.search(r"\b(crash|fail|lost|debt|trap|crisis|bankrupt|risk|delay|threat)\b", clean_line, re.I) else "momentum"
        else:
            mood = "resolution"

        pace: Literal["slow", "normal", "fast"] = (
            "slow"
            if (idx == 0 or idx == total - 1 or re.search(r"\b(until|vanished|collapsed|million|billion|trillion)\b", clean_line, re.I))
            else ("fast" if len(clean_line.split()) <= 14 else "normal")
        )
        pause_ms = 340 if is_shorts else (520 if pace == "slow" else 380)
        has_loc = any(c in clean_line.lower() for c in KNOWN_CITIES)
        prim, layout, intent = _select_unique_visual_engine(clean_line, idx, total, used_layouts, has_loc, is_shorts)
        a_query = _build_beat_asset_query(clean_line, title, ents, used_queries, idx)
        sfx_word, sfx_name = _pick_word_and_sfx(clean_line, mood)
        beat_nums = re.findall(r"(?:US)?\$?\d[\d,.]*(?:\s?(?:%|billion|trillion|million))?", clean_line, re.I)
        hl_words = [w.strip(",.;:!?") for w in clean_line.split() if len(w) > 4][:4]

        beats.append(
            RefinedBeat(
                beat_id=f"r{idx + 1:02d}",
                spoken_text=clean_line,
                original_excerpt=line[:90],
                pace=pace,
                pause_after_ms=pause_ms,
                mood=mood,
                sfx_word=sfx_word,
                sfx_name=sfx_name,
                visual_intent=intent,
                preferred_primitive=prim,
                visual_layout=layout,
                asset_query=a_query,
                highlight_phrase=" ".join(hl_words),
                numbers_cited=beat_nums,
            )
        )

    thumbs = generate_thumb_candidates(title, nums[0] if nums else "", ents)
    best_thumb = thumbs[0] if thumbs else "THE HIDDEN SHIFT"
    t_lint = lint_title_and_thumb(title, best_thumb)

    return RefinedScriptPackage(
        title=title,
        format=fmt,
        recommended_title=title,
        recommended_thumb_text=best_thumb,
        title_lint=t_lint,
        hook_candidates=candidates,
        winning_hook=winner,
        retention_changes=changes,
        beats=beats,
    )


def analyze_and_refine_script(
    title: str,
    raw_script: str,
    settings: AppSettings,
    fmt: Literal["long_form", "short_form"] = "long_form",
    dossier: ResearchDossier | None = None,
) -> RefinedScriptPackage:
    """Analyze Title + Script and drastically refine hooks, structure, pacing, SFX anchors & unique visual intents."""
    router = FreeLLMRouter(settings)
    if not router.has_any_key():
        return _refine_offline(title, raw_script, fmt, dossier)

    voice_raw, _ = load_voice_profile()
    formulas_summary = "\n".join(
        f"- {f['name']}: {f['shape']}" for f in load_hook_formulas()[:12]
    )
    sys_inst = (
        "You are an elite documentary script surgeon & YouTube retention editor (Vox + MagnatesMedia caliber). "
        "CRITICAL: Never fabricate statistics, dollar amounts, years, or quotes absent from the source script. "
        "Cut bloated exposition ruthlessly, confirm the Title promise immediately in Beat 1, maintain curiosity "
        "loops every 20-35 seconds, assign UNIQUE non-repetitive visual concepts per spoken line, and follow voice.md."
    )
    llm_prompt = (
        f"Format: {fmt}\n"
        f"Title: {title}\n"
        f"Voice Profile:\n{voice_raw[:1200]}\n\n"
        f"Raw User Script:\n{raw_script}\n\n"
        f"Hook Formulas Reference:\n{formulas_summary}\n\n"
        "TASKS:\n"
        "1. Propose recommended_title (<=58 chars if improv needed, else keep Title) & <=3-word non-duplicating recommended_thumb_text.\n"
        "2. Generate 5 competing opening hooks (9-24 words each) confirming the Title.\n"
        "3. Rewrite the full script into tight spoken beats (each beat one concrete idea, 9-26 words for long_form, 8-18 for short_form).\n"
        "4. For EVERY beat assign: pace ('slow'|'normal'|'fast'), pause_after_ms, mood ('mystery'|'momentum'|'crisis'|'resolution'), "
        "sfx_word (exact word inside spoken_text to trigger audio punch), sfx_name ('sub_drop'|'ticker_rise'|'typewriter_click'|'paper_slap'|'camera_shutter'|'ui_pop'|'tension_riser'), "
        "preferred_primitive across ALL 15 engines (SceneDiagram3D, InfographicBoard3D, NewspaperBrief3D, DepthParallax3D, PhotoMontage3D, ChartOrbit3D, MapFlyover3D, SplitComparison3D, TimelineTrack3D, NetworkNodes3D, SpotlightStat3D, BrollHUDComposite, DocumentHighlight3D, ChapterCard3D, KineticQuote3D), "
        "visual_layout (e.g. 'feedback_loop'|'scale_balance'|'funnel_drop'|'causal_chain'|'evidence_corkboard'|'process_pipeline'|'redacted_dossier'|'terminal_signal'|'broadsheet_photo'|'cutout_focus'|'area_glow'), "
        "and a UNIQUE concrete photographic asset_query tailored strictly to that line.\n"
        "5. Summarize your key edits in retention_changes."
    )
    llm_out = router.generate_structured(llm_prompt, _LLMRefinedOutput, system_instruction=sys_inst)
    evals = rank_hooks(llm_out.hook_candidates, title=title, mode="documentary")
    candidates = [
        HookCandidate(
            formula_hint="LLM Candidate",
            text=ev.hook,
            verdict=ev.verdict,
            band=ev.band,
            matched_formula=ev.formula,
        )
        for ev in evals
    ]
    winner = candidates[0]
    beats = list(llm_out.beats)
    if beats:
        beats[0] = beats[0].model_copy(update={"spoken_text": winner.text})

    # Ensure strictly distinct asset_query & non-consecutive primitives
    used_q: set[str] = set()
    used_layouts: list[str] = []
    _, years, ents = _extract_metrics_and_entities(raw_script + " " + title)
    final_beats: list[RefinedBeat] = []
    for idx, b in enumerate(beats):
        q = b.asset_query.strip()
        if not q or q.lower() in used_q:
            q = _build_beat_asset_query(b.spoken_text, title, ents, used_q, idx)
        else:
            used_q.add(q.lower())
        prim = b.preferred_primitive
        layout = b.visual_layout
        if idx > 0 and prim == final_beats[-1].preferred_primitive:
            prim, layout, _ = _select_unique_visual_engine(
                b.spoken_text, idx, len(beats), used_layouts, False, fmt == "short_form"
            )
        else:
            used_layouts.append(f"{prim}:{layout}")
        final_beats.append(b.model_copy(update={"beat_id": f"r{idx + 1:02d}", "asset_query": q, "preferred_primitive": prim, "visual_layout": layout}))

    t_lint = lint_title_and_thumb(llm_out.recommended_title or title, llm_out.recommended_thumb_text)
    return RefinedScriptPackage(
        title=title,
        format=fmt,
        recommended_title=llm_out.recommended_title or title,
        recommended_thumb_text=llm_out.recommended_thumb_text,
        title_lint=t_lint,
        hook_candidates=candidates,
        winning_hook=winner,
        retention_changes=llm_out.retention_changes,
        beats=final_beats,
    )
