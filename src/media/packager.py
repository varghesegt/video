"""Publish Packager: creates validated YouTube chapters, title/thumb pairs, SEO pack & retention audits."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.agents.hook_scorer import (
    TitleLintResult,
    generate_thumb_candidates,
    lint_title_and_thumb,
)
from src.agents.researcher import ResearchDossier
from src.agents.script_surgeon import RefinedScriptPackage
from src.core.schema import SceneGraph


def _fmt_mmss(ms: int) -> str:
    sec = max(0, int(ms // 1000))
    h, rem = sec // 3600, sec % 3600
    m, s = rem // 60, rem % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def build_validated_chapters(scene_graph: SceneGraph) -> tuple[bool, list[dict[str, Any]]]:
    """Build YouTube-compliant chapters directly from SceneGraph shots (00:00 start, >=3 entries, >=10s each)."""
    raw: list[dict[str, Any]] = []
    for shot in scene_graph.shots:
        title_hint = (
            shot.params.get("board_tag")
            or shot.params.get("headline")
            or shot.params.get("stat_label")
            or shot.params.get("hud_title")
            or shot.asset_query
            or shot.shot_id
        )
        raw_words = [w for w in str(title_hint).replace("_", " ").split() if len(w) > 1][:4]
        clean_title = " ".join(w[0].upper() + w[1:].lower() if w.isupper() else w for w in raw_words).strip() or "Story Beat"
        if not raw:
            raw.append({"start_ms": 0, "end_ms": shot.end_ms, "title": clean_title})
        else:
            prev_dur = raw[-1]["end_ms"] - raw[-1]["start_ms"]
            cur_dur = shot.end_ms - shot.start_ms
            # Merge segments under 10s so YouTube's native chapter rule never silently fails
            if prev_dur < 10_000 or cur_dur < 10_000:
                raw[-1]["end_ms"] = shot.end_ms
            else:
                raw.append({"start_ms": shot.start_ms, "end_ms": shot.end_ms, "title": clean_title})

    # Re-pass tail merge if last entry ended < 10s
    if len(raw) >= 2 and (raw[-1]["end_ms"] - raw[-1]["start_ms"]) < 10_000:
        raw[-2]["end_ms"] = raw[-1]["end_ms"]
        raw.pop()

    chapters = [
        {
            "timestamp": _fmt_mmss(item["start_ms"]),
            "start_ms": item["start_ms"],
            "end_ms": item["end_ms"],
            "seconds": round((item["end_ms"] - item["start_ms"]) / 1000.0, 1),
            "title": item["title"],
        }
        for item in raw
    ]
    valid = (
        len(chapters) >= 3
        and chapters[0]["timestamp"] in ("00:00", "0:00:00")
        and all(c["seconds"] >= 10.0 for c in chapters)
    )
    return valid, chapters


def build_publish_pack(
    scene_graph: SceneGraph,
    out_dir: Path,
    script_pkg: RefinedScriptPackage | None = None,
    dossier: ResearchDossier | None = None,
    thumbnail_path: Path | None = None,
) -> tuple[Path, dict[str, Any]]:
    """Write output/publish_pack.md and output/07_publish_pack.json with scored packaging, chapters & SEO."""
    out_dir.mkdir(parents=True, exist_ok=True)
    base_title = script_pkg.recommended_title if script_pkg else scene_graph.title
    entities = list(dossier.entities) if dossier else []
    nums = [n for b in script_pkg.beats for n in b.numbers_cited] if script_pkg else []
    thumb_cands = generate_thumb_candidates(base_title, nums[0] if nums else "", entities)
    if script_pkg and script_pkg.recommended_thumb_text:
        if script_pkg.recommended_thumb_text not in thumb_cands:
            thumb_cands.insert(0, script_pkg.recommended_thumb_text)

    stripped_title = re.sub(r"^(why|how)\s+", "", base_title, flags=re.I).strip()
    is_why_how = bool(re.match(r"^(why|how)\b", base_title, flags=re.I))
    title_variants = list(
        dict.fromkeys(
            [
                base_title,
                f"How {entities[0]} Triggered {stripped_title}" if entities and entities[0].lower() not in base_title.lower() else f"{base_title}: The Untold Turning Point",
                f"The Hidden Science: {stripped_title}" if is_why_how else f"Inside {entities[0]}: Why {stripped_title}",
                f"{stripped_title} — Explained" if is_why_how else f"What Actually Caused {stripped_title}?",
            ]
        )
    )
    linted: list[TitleLintResult] = []
    for idx, t in enumerate(title_variants):
        th = thumb_cands[idx % len(thumb_cands)] if thumb_cands else "THE REAL SHIFT"
        linted.append(lint_title_and_thumb(t, th))
    linted.sort(key=lambda r: r.score, reverse=True)
    winner_pkg = linted[0]

    chapters_valid, chapters = build_validated_chapters(scene_graph)
    chap_block = "\n".join(f"{c['timestamp']} {c['title']}" for c in chapters)

    hook_summary = script_pkg.winning_hook.text if script_pkg else scene_graph.shots[0].narration_text
    top_kws = (dossier.topic_keywords[:6] if dossier and dossier.topic_keywords else re.findall(r"[a-zA-Z]{4,}", base_title)[:5])
    tags = list(dict.fromkeys([*top_kws, *[e.lower() for e in entities[:6]], "documentary", "video essay"]))[:15]
    queries = [
        base_title.lower(),
        f"{entities[0].lower()} documentary" if entities else f"{top_kws[0]} breakdown",
        f"why {top_kws[0]} happened" if top_kws else "how it happened",
    ]
    lead_desc = (
        f"{hook_summary} Watch the complete breakdown of {base_title} with data, timelines, and primary records."
    )[:195]

    payload = {
        "winning_title": winner_pkg.title,
        "winning_thumb_text": winner_pkg.thumb_text,
        "packaging_score": winner_pkg.score,
        "title_candidates": [r.model_dump() for r in linted[:3]],
        "chapters_valid": chapters_valid,
        "chapters": chapters,
        "seo_queries": queries,
        "tags": tags,
        "description_snippet": lead_desc,
        "thumbnail_path": str(thumbnail_path) if thumbnail_path else None,
    }
    (out_dir / "07_publish_pack.json").write_text(json.dumps(payload, indent=2), encoding="utf-8")

    md_lines = [
        f"# Publish Pack — {winner_pkg.title}",
        "",
        "## 1. Title & Thumbnail Pairings (Linted)",
        f"- **Winner:** `{winner_pkg.title}` | Thumb Text: **`{winner_pkg.thumb_text}`** | Score: **{winner_pkg.score}/100**",
    ]
    if thumbnail_path:
        md_lines.append(f"- **Rendered Thumbnail (`1280x720`):** `{thumbnail_path}`")
    for rank, item in enumerate(linted[:3], start=1):
        iss = "; ".join(msg for _, msg in item.issues) or "None"
        md_lines.append(f"{rank}. **{item.score}/100** — `{item.title}` + `{item.thumb_text}` *(Notes: {iss})*")

    if script_pkg:
        md_lines.extend(
            [
                "",
                "## 2. Hook Battle & Retention Edits",
                f"- **Winning Hook ({script_pkg.winning_hook.verdict}/100 {script_pkg.winning_hook.band} — {script_pkg.winning_hook.matched_formula}):**",
                f"  > {script_pkg.winning_hook.text}",
                "- **Surgery Summary:**",
                *[f"  - {ch}" for ch in script_pkg.retention_changes],
            ]
        )

    md_lines.extend(
        [
            "",
            f"## 3. YouTube Chapters ({'VALIDATED' if chapters_valid else 'SHORT VIDEO <30s — REVIEW TIMESTAMPS'})",
            "```text",
            chap_block,
            "```",
            "",
            "## 4. Description, Target Search Queries & Tags",
            f"**Above-the-fold Search Snippet:**\n> {lead_desc}",
            "",
            "**Three Queries This Title+Description Target:**",
            *[f"- `{q}`" for q in queries],
            "",
            f"**Disambiguation Tags ({len(tags)}/15):** `{', '.join(tags)}`",
        ]
    )

    md_path = out_dir / "publish_pack.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    return md_path, payload
