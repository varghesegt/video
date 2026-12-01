"""Documentary-tuned hook evaluator & title-thumbnail packaging linter.

Adapts the deterministic scoring principles from Jakeschincariol/youtube-agent-skill
(MIT License) with documentary-narrative alignment so third-person essays are scored fairly
against curiosity, specificity, stakes, brevity, and title confirmation.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from src.core.config import PROJECT_ROOT

FILLER_WORDS = {
    "basically", "actually", "literally", "just", "really", "very", "so",
    "kind", "sort", "like", "guys", "hey", "welcome", "today", "video",
    "subscribe", "channel", "everyone", "hello", "intro",
}
VAGUE_WORDS = {
    "amazing", "incredible", "insane", "crazy", "huge", "massive", "game",
    "changer", "secret", "powerful", "ultimate", "best", "revolutionary",
    "mind", "blowing", "unbelievable", "epic", "perfect", "complete", "everything",
}
TITLE_STOPWORDS = {
    "the", "a", "an", "of", "for", "to", "in", "on", "and", "or", "is",
    "are", "was", "were", "with", "your", "you", "my", "this", "that",
    "it", "how", "what", "why", "who", "when", "even",
}

CONCRETE_RE = re.compile(
    r"\b(\d[\d,.]*\s?(%|k|m|b|t|x|s|h)?|\$\d[\d,.]*|US\$\d[\d,.]*|(18|19|20)\d{2}|\d+\s?(second|minute|hour|day|week|month|year)s?)\b",
    re.I,
)
YOU_RE = re.compile(r"\b(you|your|you're|youre|yourself)\b", re.I)
STAKE_RE = re.compile(
    r"\b(lose|lost|wasting|waste|quit|fail|failed|broke|bankrupt|cost|risk|before|stop|never|"
    r"die|dying|dead|vanish|vanished|collapse|collapsed|erased|wiped|bet|gambled|trap|threat|"
    r"survival|secretly|until|wrong|rebellion|disaster|breakthrough|trillion|billion)\b",
    re.I,
)
CURIOSITY_RE = re.compile(
    r"\b(why|how|what|which|until|before|but|yet|despite|nobody|almost|except|reason|"
    r"actually|without|instead|unless|hidden|missed|turned|flipped)\b",
    re.I,
)

HOOK_FIX_HINTS = {
    "SPECIFICITY": "Replace vague adjectives with a concrete figure, year, company, or place name.",
    "TITLE_FIT": "Mirror key nouns from the title (or address 'you' early) within the first sentence.",
    "STAKES": "Clarify what was at risk—collapse, wasted effort, massive upside, or irreversible cost.",
    "CURIOSITY": "Trim self-explaining 'because...' conclusions and leave an open paradox.",
    "BREVITY": "Tighten spoken length to 9–26 words (~4–10 seconds aloud).",
}


class HookEvaluation(BaseModel):
    hook: str
    properties: dict[str, int]
    verdict: int
    band: Literal["STRONG", "WORKABLE", "WEAK"]
    formula: str
    matched_patterns: int
    weakest: str
    fix_hint: str


class TitleLintResult(BaseModel):
    title: str
    thumb_text: str | None = None
    chars: int
    score: int
    issues: list[tuple[str, str]] = Field(default_factory=list)
    good: list[str] = Field(default_factory=list)


@lru_cache(maxsize=1)
def load_hook_formulas() -> list[dict]:
    path = PROJECT_ROOT / "config" / "hooks_documentary.json"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8")).get("hooks", [])


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9'%$.]+", text.lower())


def _specificity(text: str) -> int:
    w = _words(text)
    if not w:
        return 0
    nums = len(CONCRETE_RE.findall(text))
    vague = sum(1 for x in w if x in VAGUE_WORDS)
    filler = sum(1 for x in w if x in FILLER_WORDS)
    proper_nouns = sum(1 for x in text.split()[1:] if x[:1].isupper())
    score = 34 + nums * 22 - vague * 15 - filler * 6 + min(22, proper_nouns * 7)
    return max(0, min(100, score))


def _title_fit_or_address(text: str, title: str | None, mode: str) -> int:
    if mode == "creator" or not title:
        n = len(YOU_RE.findall(text))
        early = 30 if YOU_RE.search(" ".join(text.split()[:6])) else 0
        # Still reward strong documentary contrast keywords in titleless mode
        if mode == "documentary":
            doc_signal = 24 if re.search(r"\b(yet|but|in \d{4}|inside|behind|one)\b", text, re.I) else 0
            return max(0, min(100, 42 + n * 18 + early + doc_signal))
        return max(0, min(100, 26 + n * 20 + early))

    t_tokens = {w for w in re.findall(r"[a-z0-9]{3,}", title.lower()) if w not in TITLE_STOPWORDS}
    h_text = text.lower()
    if not t_tokens:
        return 75
    hits = sum(1 for tok in t_tokens if tok in h_text or tok[:5] in h_text)
    ratio = hits / len(t_tokens)
    you_bonus = 18 if YOU_RE.search(" ".join(text.split()[:10])) else 0
    return max(0, min(100, int(round(32 + ratio * 68 + you_bonus))))


def _stakes(text: str) -> int:
    n = len(STAKE_RE.findall(text))
    return max(0, min(100, 24 + n * 24 + (16 if CONCRETE_RE.search(text) else 0)))


def _curiosity(text: str) -> int:
    n = len(CURIOSITY_RE.findall(text))
    q = 18 if text.strip().endswith("?") else 0
    dash_turn = 14 if ("—" in text or "–" in text or "yet " in text.lower()) else 0
    closed = -16 if re.search(r"\b(because|so that|which means)\b", text, re.I) else 0
    return max(0, min(100, 24 + n * 16 + q + dash_turn + closed))


def _brevity(text: str) -> int:
    n = len(_words(text))
    if n == 0:
        return 0
    if 9 <= n <= 26:
        return 100
    if n < 9:
        return max(30, 100 - (9 - n) * 11)
    return max(15, 100 - (n - 26) * 6)


def classify_formula(text: str) -> tuple[str, int]:
    best_name, best_hits = "Unclassified", 0
    for f in load_hook_formulas():
        hits = sum(1 for pat in f.get("match", []) if re.search(pat, text, re.I))
        if hits > best_hits:
            best_name, best_hits = f["name"], hits
    return best_name, best_hits


def score_hook(
    text: str,
    title: str | None = None,
    mode: Literal["documentary", "creator"] = "documentary",
) -> HookEvaluation:
    """Evaluate a spoken opening line across 5 deterministic retention dimensions."""
    clean = " ".join(text.split()).strip()
    fit_label = "TITLE_FIT" if mode == "documentary" else "ADDRESS"
    props = {
        "SPECIFICITY": _specificity(clean),
        fit_label: _title_fit_or_address(clean, title, mode),
        "STAKES": _stakes(clean),
        "CURIOSITY": _curiosity(clean),
        "BREVITY": _brevity(clean),
    }
    vals = list(props.values())
    verdict = round(0.6 * (sum(vals) / len(vals)) + 0.4 * min(vals))
    band: Literal["STRONG", "WORKABLE", "WEAK"] = "STRONG" if verdict >= 72 else "WORKABLE" if verdict >= 55 else "WEAK"
    formula, hits = classify_formula(clean)
    weakest = min(props, key=lambda k: props[k])
    return HookEvaluation(
        hook=clean,
        properties=props,
        verdict=verdict,
        band=band,
        formula=formula,
        matched_patterns=hits,
        weakest=weakest,
        fix_hint=HOOK_FIX_HINTS.get(weakest, "Tighten phrasing and add concrete contrast."),
    )


def rank_hooks(
    candidates: list[str],
    title: str | None = None,
    mode: Literal["documentary", "creator"] = "documentary",
) -> list[HookEvaluation]:
    """Score and rank candidate hooks highest verdict first."""
    scored = [score_hook(c, title=title, mode=mode) for c in candidates if c and c.strip()]
    scored.sort(key=lambda r: (r.verdict, r.matched_patterns), reverse=True)
    return scored


def lint_title_and_thumb(title: str, thumb_text: str | None = None) -> TitleLintResult:
    """Check title length (mobile 40 / desktop 60), vagueness, and zero thumbnail duplication."""
    t = " ".join(title.split()).strip()
    n = len(t)
    issues: list[tuple[str, str]] = []
    good: list[str] = []

    if n > 100:
        issues.append(("length", f"{n} chars exceeds YouTube's 100-char hard limit"))
    elif n > 60:
        issues.append(("length", f"{n} chars truncates in desktop search (>60)"))
    else:
        good.append(f"{n} chars fits desktop search cut (<=60)")

    if n > 40:
        head = t[:40].rsplit(" ", 1)[0]
        issues.append(("mobile", f'Mobile feed cuts near "{head}..."'))
    else:
        good.append(f"{n} chars survives 40-char mobile truncation")

    caps = [w for w in t.split() if len(w) > 2 and w.isupper()]
    if len(caps) > 2:
        issues.append(("shouting", f"{len(caps)} all-caps words (>2 reads spammy)"))
    elif caps:
        good.append(f"{len(caps)} emphasis caps word")

    w_title = re.findall(r"[a-z0-9']+", t.lower())
    vague_hits = sorted({w for w in w_title if w in VAGUE_WORDS})
    if vague_hits:
        issues.append(("vague", f"Avoid fluff words: {', '.join(vague_hits)}"))

    nums = re.findall(r"\d[\d,.]*%?", t)
    if nums:
        good.append(f"Anchored with concrete number ({', '.join(nums[:2])})")

    if t.endswith("?"):
        good.append("Opens curiosity question directly in title")

    front = [w for w in w_title[:3] if w not in TITLE_STOPWORDS]
    if not front:
        issues.append(("front-load", "First 3 words are filler; pull core subject forward"))

    if thumb_text:
        th_words = re.findall(r"[a-z0-9']+", thumb_text.lower())
        tw = set(w_title) - TITLE_STOPWORDS
        hw = set(th_words) - TITLE_STOPWORDS
        shared = sorted(tw & hw)
        if shared:
            issues.append(("duplicate", f"Thumbnail repeats title on: {', '.join(shared)}"))
        else:
            good.append("Thumbnail and title carry zero duplicate words")
        if len(th_words) > 3:
            issues.append(("thumb-length", f"{len(th_words)} thumbnail words (max 3 for mobile clarity)"))
        else:
            good.append(f"{len(th_words)} crisp thumbnail words (<=3)")

    score = max(0, min(100, 100 - 14 * len(issues) + 4 * len(good)))
    return TitleLintResult(title=t, thumb_text=thumb_text, chars=n, score=score, issues=issues, good=good)


def generate_thumb_candidates(title: str, key_figure: str = "", entities: list[str] | None = None) -> list[str]:
    """Generate <=3-word thumbnail options strictly avoiding non-stopword duplication with title."""
    title_toks = set(re.findall(r"[a-z0-9']+", title.lower())) - TITLE_STOPWORDS
    candidates: list[str] = []

    if key_figure and all(tok not in title_toks for tok in re.findall(r"[a-z0-9]+", key_figure.lower())):
        candidates.append(key_figure.upper()[:18])

    for ent in entities or []:
        ent_toks = re.findall(r"[a-z0-9]+", ent.lower())
        if ent_toks and not (set(ent_toks) & title_toks) and len(ent.split()) <= 2:
            candidates.append(f"{ent.upper()} TRAP")
            candidates.append(f"INSIDE {ent.upper()}")

    fallbacks = ["HIDDEN MECHANISM", "THE REAL SHIFT", "WHO PAID?", "ZERO MARGIN", "ONE BET"]
    for fb in fallbacks:
        fb_toks = set(re.findall(r"[a-z0-9]+", fb.lower())) - TITLE_STOPWORDS
        if not (fb_toks & title_toks):
            candidates.append(fb)

    seen: set[str] = set()
    unique: list[str] = []
    for c in candidates:
        clean = " ".join(c.split()[:3]).strip()
        if clean and clean not in seen:
            seen.add(clean)
            unique.append(clean)
    return unique[:5]
