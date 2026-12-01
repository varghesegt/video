"""Semantic spoken-line B-roll query translator, offline MiniLM ranker, and photo aesthetic gate."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

_EMBEDDER_CACHE: dict[str, Any] = {"loaded": False, "tok": None, "model": None}
_CLIP_CACHE: dict[str, Any] = {"loaded": False, "proc": None, "model": None}
_CLIP_NEG_PROMPTS = [
    "cigarette pack tobacco warning label advertising",
    "3d cartoon animation character mascot render",
    "white background diagram chart text screenshot",
]


def detect_regional_negatives(topic_context: str) -> list[str]:
    """Return CLIP negative prompts to block mismatched US currency or foreign signage on regional stories."""
    low = f" {' '.join((topic_context or '').lower().split())} "
    if re.search(r"\b(usd|us dollar|dollars|united states|american|wall street|nasdaq|nyse|federal reserve|silicon valley)\b", low) or re.search(r"\$[0-9]", low):
        return []
    india_or_eu = bool(
        re.search(
            r"\b(india|indian|inr|rupee|rupees|mumbai|delhi|bengaluru|bangalore|hyderabad|chennai|"
            r"dmart|d-mart|avenue supermarts|reliance|jio|tata|infosys|wipro|flipkart|paytm|zomato|swiggy|upi|"
            r"uk|british|london|pound|gbp|euro|europe|germany|french|france)\b",
            low,
        )
    )
    other_non_us = bool(re.search(r"\b(japan|japanese|yen|tokyo|china|chinese|yuan|korea|korean|singapore)\b", low))
    negs: list[str] = []
    if india_or_eu or other_non_us:
        negs.append("american us dollar hundred dollar cash banknotes")
    if india_or_eu and not other_non_us:
        negs.append("chinese japanese korean east asian storefront sign characters")
    return negs

# Domain-general visual concepts translating abstract spoken concepts into real photography queries
_CONCEPT_VISUAL_RULES: tuple[tuple[tuple[str, ...], str, list[str]], ...] = (
    (
        ("cheap", "cheaper", "low price", "low prices", "discount", "affordable", "bargain", "deal", "underpriced", "mrp", "cost"),
        "discount retail pricing shelf tag",
        ["supermarket price tag", "grocery store discount aisle", "shopping basket retail store"],
    ),
    (
        ("profit", "money", "revenue", "margin", "margins", "cash", "earn", "making money", "makes money", "turnover", "billing", "sales"),
        "retail cashier checkout money business profit",
        ["supermarket checkout counter", "retail cashier payment", "grocery store shoppers line"],
    ),
    (
        ("everyone", "crowded", "crowd", "volume", "footfall", "shoppers", "customer", "customers", "scale", "bulk", "carts", "trolley"),
        "busy supermarket crowd shopping carts scale",
        ["shopping carts supermarket", "crowded grocery aisle", "retail warehouse pallets"],
    ),
    (
        ("understand", "secret", "hidden", "actually", "part", "real", "why", "flaw", "mistake", "trap", "fail", "loss", "lost", "problem"),
        "hidden retail strategy business mechanism contrast",
        ["supermarket interior aisle", "retail warehouse inventory", "financial ledger analysis"],
    ),
    (
        ("warehouse", "supply", "chain", "inventory", "stock", "delivery", "store", "real estate", "rent", "lease", "property"),
        "warehouse inventory retail store architecture",
        ["warehouse logistics pallets", "modern supermarket interior", "stocked retail shelves"],
    ),
    (
        ("chip", "chips", "gpu", "semiconductor", "quantum", "silicon", "processor", "ai", "compute", "server", "data center", "code"),
        "semiconductor microchip server computing lab",
        ["silicon wafer microchip", "data center server rack", "quantum laboratory cryostat"],
    ),
    (
        ("brain", "sleep", "stress", "habit", "dopamine", "psychology", "focus", "attention", "mind", "memory", "mental", "anxiety"),
        "cognitive brain focus human psychology sleep",
        ["human brain MRI scan", "late night workspace lamp", "alarm clock bedroom morning"],
    ),
    (
        ("bank", "crash", "fraud", "scandal", "stock", "market", "investor", "wall street", "valuation", "billion", "trillion", "collapse"),
        "financial stock market crisis trading floor",
        ["stock market chart red", "wall street skyline", "corporate boardroom glass"],
    ),
    (
        ("history", "archival", "war", "mystery", "flight", "vanish", "timeline", "decade", "founded", "document", "report", "memo"),
        "archival investigation press report evidence",
        ["vintage newspaper clippings", "declassified dossier desk", "historic architecture monochrome"],
    ),
)

_STOP_VISUAL_WORDS = {
    "about", "actually", "almost", "always", "around", "because", "before", "behind", "between",
    "could", "dont", "don't", "every", "everyone", "famous", "first", "here", "inside", "just",
    "make", "makes", "making", "more", "most", "other", "over", "part", "people", "really",
    "selling", "should", "since", "something", "still", "than", "that", "their", "them", "then",
    "there", "these", "thing", "things", "think", "this", "those", "through", "understand",
    "until", "very", "what", "when", "where", "which", "while", "with", "would", "your",
}


def _get_offline_clip() -> tuple[Any, Any] | None:
    """Lazy-load cached openai/clip-vit-base-patch32 offline for true pixel-level visual matching."""
    if _CLIP_CACHE["loaded"]:
        proc, mod = _CLIP_CACHE["proc"], _CLIP_CACHE["model"]
        return (proc, mod) if (proc is not None and mod is not None) else None
    _CLIP_CACHE["loaded"] = True
    try:
        from transformers import CLIPModel, CLIPProcessor

        prev_offline = os.environ.get("HF_HUB_OFFLINE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            proc = CLIPProcessor.from_pretrained("openai/clip-vit-base-patch32", local_files_only=True)
            mod = CLIPModel.from_pretrained("openai/clip-vit-base-patch32", local_files_only=True)
            mod.eval()
            _CLIP_CACHE["proc"] = proc
            _CLIP_CACHE["model"] = mod
            return proc, mod
        finally:
            if prev_offline is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = prev_offline
    except Exception:
        return None


def clip_image_text_scores(
    query_text: str,
    image_paths: list[Path],
    extra_negatives: list[str] | None = None,
) -> list[float]:
    """Score actual image pixels [0..1] against spoken query via CLIP (penalizing cartoons/tobacco/screenshots/region mismatches)."""
    if not image_paths:
        return []
    clip = _get_offline_clip()
    if clip is None:
        return [0.5] * len(image_paths)

    proc, mod = clip
    try:
        import torch

        imgs: list[Image.Image] = []
        valid_idxs: list[int] = []
        for idx, p in enumerate(image_paths):
            try:
                if p.exists():
                    with Image.open(p) as im:
                        imgs.append(im.convert("RGB").copy())
                        valid_idxs.append(idx)
            except Exception:
                continue
        if not imgs:
            return [0.0] * len(image_paths)

        prompts = [query_text[:180], *_CLIP_NEG_PROMPTS, *(extra_negatives or [])]
        inputs = proc(text=prompts, images=imgs, return_tensors="pt", padding=True, truncation=True)
        with torch.no_grad():
            outputs = mod(**inputs)
            # Raw cosine similarities from scaled logits / logit_scale (~100)
            logit_scale = mod.logit_scale.exp().item() if hasattr(mod, "logit_scale") else 100.0
            cos = (outputs.logits_per_image / max(1.0, logit_scale)).cpu().numpy()

        out_scores = [0.0] * len(image_paths)
        for row_i, orig_idx in enumerate(valid_idxs):
            pos_cos = float(cos[row_i, 0])
            neg_cos = float(cos[row_i, 1:].max()) if cos.shape[1] > 1 else 0.0
            norm_pos = min(1.0, max(0.0, (pos_cos - 0.14) / 0.18))
            if neg_cos > pos_cos + 0.012:
                norm_pos = max(0.0, norm_pos - 0.38)
            out_scores[orig_idx] = round(norm_pos, 4)
        return out_scores
    except Exception:
        return [0.5] * len(image_paths)


def _get_offline_embedder() -> tuple[Any, Any] | None:
    """Lazy-load cached sentence-transformers/all-MiniLM-L6-v2 offline without downloading from HF."""
    if _EMBEDDER_CACHE["loaded"]:
        tok, mod = _EMBEDDER_CACHE["tok"], _EMBEDDER_CACHE["model"]
        return (tok, mod) if (tok is not None and mod is not None) else None
    _EMBEDDER_CACHE["loaded"] = True
    try:
        from transformers import AutoModel, AutoTokenizer

        prev_offline = os.environ.get("HF_HUB_OFFLINE")
        os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            tok = AutoTokenizer.from_pretrained("sentence-transformers/all-MiniLM-L6-v2", local_files_only=True)
            mod = AutoModel.from_pretrained("sentence-transformers/all-MiniLM-L6-v2", local_files_only=True)
            mod.eval()
            _EMBEDDER_CACHE["tok"] = tok
            _EMBEDDER_CACHE["model"] = mod
            return tok, mod
        finally:
            if prev_offline is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = prev_offline
    except Exception:
        return None


def _lexical_similarity(query_text: str, candidate_text: str) -> float:
    q_toks = {t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", query_text) if t.lower() not in _STOP_VISUAL_WORDS}
    c_toks = {t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", candidate_text) if t.lower() not in _STOP_VISUAL_WORDS}
    if not q_toks or not c_toks:
        return 0.0
    exact = len(q_toks & c_toks)
    stem = sum(1 for qt in q_toks if any(qt[:5] in ct or ct[:5] in qt for ct in c_toks))
    return min(1.0, (exact * 0.65 + stem * 0.35) / max(1.0, min(len(q_toks), 4)))


def semantic_similarity_scores(query_text: str, candidate_texts: list[str]) -> list[float]:
    """Compute [0..1] semantic relevance scores via offline MiniLM embeddings (with lexical fallback)."""
    if not candidate_texts:
        return []
    clean_q = " ".join(query_text.split()).strip()
    if not clean_q:
        return [0.0] * len(candidate_texts)

    emb = _get_offline_embedder()
    if emb is not None:
        tok, mod = emb
        try:
            import torch

            texts = [clean_q, *[(" ".join(str(t or "").split()) or "photo") for t in candidate_texts]]
            encoded = tok(texts, padding=True, truncation=True, max_length=96, return_tensors="pt")
            with torch.no_grad():
                out = mod(**encoded)
                mask = encoded["attention_mask"].unsqueeze(-1).expand(out.last_hidden_state.size()).float()
                pooled = (out.last_hidden_state * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
                normed = torch.nn.functional.normalize(pooled, p=2, dim=1)
                sims = torch.matmul(normed[0], normed[1:].T).clamp(0.0, 1.0).cpu().tolist()
            return [float(s) for s in sims]
        except Exception:
            pass

    return [_lexical_similarity(clean_q, c) for c in candidate_texts]


def _extract_concrete_phrases(text: str, main_entity: str) -> list[str]:
    ent_low = main_entity.strip().lower()
    nouns: list[str] = []
    for raw in re.findall(r"[A-Za-z0-9'-]{3,}", text):
        cl = raw.strip("'-").lower()
        if cl in _STOP_VISUAL_WORDS or cl == ent_low or len(cl) < 4:
            continue
        if cl not in nouns:
            nouns.append(raw.strip("'-"))
    return nouns[:5]


def synthesize_broll_queries(
    spoken_line: str,
    title: str = "",
    domain: str = "general",
    main_entity: str = "",
    is_establish: bool = False,
    used_queries: set[str] | None = None,
) -> list[str]:
    """Translate exact spoken words into 3-4 photographable B-roll queries ranked by semantic concept fit."""
    low = f"{spoken_line} {title}".lower()
    line_low = spoken_line.lower()
    nouns = _extract_concrete_phrases(spoken_line, main_entity)

    matched_rules: list[tuple[int, str, list[str]]] = []
    for triggers, proto_desc, visual_cands in _CONCEPT_VISUAL_RULES:
        line_hits = sum(2 for trig in triggers if re.search(rf"\b{re.escape(trig)}\b", line_low))
        title_hits = sum(1 for trig in triggers if re.search(rf"\b{re.escape(trig)}\b", low))
        if line_hits or title_hits:
            matched_rules.append((line_hits * 3 + title_hits, proto_desc, visual_cands))

    # Rank matched visual prototypes via semantic similarity against the spoken sentence directly
    ranked_visuals: list[str] = []
    if matched_rules:
        protos = [r[1] for r in matched_rules]
        sem = semantic_similarity_scores(spoken_line or title, protos)
        scored_rules = sorted(
            zip(matched_rules, sem),
            key=lambda pair: (pair[0][0] * 0.18 + pair[1]),
            reverse=True,
        )
        for (_score, _proto, vcands), _sim in scored_rules:
            for vc in vcands:
                if vc.lower() not in {r.lower() for r in ranked_visuals}:
                    ranked_visuals.append(vc)

    ent = " ".join(main_entity.split()).strip()
    candidates: list[str] = []
    if is_establish and ent:
        candidates.extend([f"{ent} store shoppers", f"{ent} building exterior", ent])
        candidates.extend(ranked_visuals[:2])
    else:
        candidates.extend(ranked_visuals[:4])
        if ent and nouns:
            candidates.append(f"{ent} {' '.join(nouns[:2])}")
        if nouns:
            candidates.append(" ".join(nouns[:3]))
        if ent:
            candidates.append(f"{ent} interior")

    domain_defaults = {
        "finance_business": ["retail store interior aisle", "business financial office workspace", "modern warehouse logistics"],
        "tech_science": ["semiconductor technology laboratory", "server room fiber optic hardware", "engineer computer screen"],
        "psychology_mind": ["focused workspace desk lamp", "brain medical imaging monitor", "human portrait contemplative light"],
        "history_mystery": ["archival newspaper photograph desk", "historic architecture street fog", "investigative document close up"],
    }.get(domain, ["editorial documentary street scene", "modern workspace lighting"])
    candidates.extend(domain_defaults)

    seen_local: set[str] = set()
    used_low = {u.lower() for u in (used_queries or set())}
    filtered: list[str] = []
    for cand in candidates:
        clean = " ".join(cand.split()).strip()
        if not clean or clean.lower() in seen_local:
            continue
        seen_local.add(clean.lower())
        if clean.lower() not in used_low:
            filtered.append(clean)

    # Always return at least the un-excluded ordered candidates if everything was used
    if not filtered:
        filtered = [c for c in dict.fromkeys(" ".join(x.split()).strip() for x in candidates) if c]
    elif used_queries is not None and filtered:
        used_queries.add(filtered[0].lower())
    return filtered[:5]


def _has_letterbox_bars(rgb: np.ndarray) -> bool:
    """Detect screenshot crops or letterboxed frames containing uniform black/white border bars over an inner image."""
    h, w = rgb.shape[:2]
    if h < 120 or w < 120:
        return False
    inner = rgb[h // 6 : (5 * h) // 6, w // 6 : (5 * w) // 6]
    if float(inner.std()) < 12.0:
        # Uniform synthetic buffer (such as unit-test solid gray canvases) is not a letterbox screenshot
        return False

    band_h = max(4, int(h * 0.04))
    band_w = max(4, int(w * 0.04))
    strips = [rgb[:band_h, :, :], rgb[h - band_h :, :, :], rgb[:, :band_w, :], rgb[:, w - band_w :, :]]
    for st in strips:
        st_mean = float(st.mean())
        st_std = float(st.std())
        if st_std < 6.0 and (st_mean < 22.0 or st_mean > 238.0):
            return True
    return False


def score_image_composition(
    path: Path,
    orientation: str = "landscape",
) -> tuple[bool, tuple[int, int] | None, float]:
    """Validate photo cleanliness (no screenshots/charts/letterbox bars) and compute aesthetic score [0..1]."""
    try:
        with Image.open(path) as im:
            w, h = im.size
            if w < 480 or h < 320:
                return False, None, 0.0
            if im.mode in ("RGBA", "LA") or "transparency" in im.info:
                rgba = im.convert("RGBA")
                alpha = np.asarray(rgba.getchannel("A"))
                if float(np.mean(alpha > 200)) < 0.72:
                    return False, None, 0.0
                bg = Image.new("RGB", rgba.size, (12, 16, 24))
                bg.paste(rgba, mask=rgba.split()[3])
                bg.save(path, format="PNG")
                rgb_im = bg
            else:
                rgb_im = im.convert("RGB")

            small = np.asarray(rgb_im.resize((128, 128), Image.Resampling.BILINEAR), dtype=np.float32)
            white_mask = (small[:, :, 0] > 232) & (small[:, :, 1] > 232) & (small[:, :, 2] > 232)
            white_frac = float(np.mean(white_mask))
            luma = small.mean(axis=2)
            midtone_frac = float(np.mean((luma > 32) & (luma < 220)))
            if white_frac > 0.70 or (white_frac > 0.54 and midtone_frac < 0.28):
                return False, None, 0.0

            small_nearest = np.asarray(rgb_im.resize((128, 128), Image.Resampling.NEAREST), dtype=np.float32)
            if _has_letterbox_bars(small_nearest):
                return False, None, 0.0

            # Aesthetic & technical photography scoring
            aspect = w / max(1.0, float(h))
            if orientation == "portrait":
                # Vertical reels: ideal 0.50..1.08, solid 4:3 (<= 1.45), moderate <= 1.75, penalize banners > 2.1
                if 0.50 <= aspect <= 1.08:
                    aspect_score = 1.0
                elif aspect <= 1.45:
                    aspect_score = 0.80
                elif aspect <= 1.75:
                    aspect_score = 0.62
                elif aspect <= 2.10:
                    aspect_score = 0.35
                else:
                    aspect_score = 0.12
            elif orientation == "square":
                aspect_score = max(0.25, 1.0 - abs(aspect - 1.1) * 0.45)
            else:
                # Landscape 16:9: ideal 1.25..1.95
                if 1.25 <= aspect <= 1.95:
                    aspect_score = 1.0
                elif 0.90 <= aspect <= 2.25:
                    aspect_score = 0.68
                else:
                    aspect_score = 0.30

            # Detail/sharpness via spatial gradient magnitude
            gx = np.abs(np.diff(luma, axis=1)).mean()
            gy = np.abs(np.diff(luma, axis=0)).mean()
            sharp_score = min(1.0, float(gx + gy) / 26.0)

            # Resolution score (1600+ long edge preferred)
            res_score = min(1.0, min(w, h) / 960.0) * 0.5 + min(1.0, max(w, h) / 1600.0) * 0.5

            # Tonal dynamic range + color vibrancy
            mean_l = float(luma.mean())
            std_l = float(luma.std())
            exposure_ok = 1.0 - min(1.0, abs(mean_l - 122.0) / 110.0)
            contrast_score = min(1.0, std_l / 52.0)
            chroma = float(np.std(small, axis=2).mean())
            vibrancy_score = min(1.0, chroma / 22.0)
            tone_score = exposure_ok * 0.35 + contrast_score * 0.40 + vibrancy_score * 0.25

            total = round(
                aspect_score * 0.38 + sharp_score * 0.26 + res_score * 0.18 + tone_score * 0.18,
                4,
            )
            return True, (w, h), total
    except Exception:
        return False, None, 0.0
