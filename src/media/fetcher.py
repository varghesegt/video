"""Multi-source copyright-safe asset fetcher (Wikipedia, Openverse CC, Wikimedia, Pexels, Pixabay, Freesound CC0)."""

from __future__ import annotations

import hashlib
import re
import sqlite3
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx

from src.core.config import AppSettings
from src.media.visual_matcher import (
    _has_letterbox_bars,
    clip_image_text_scores,
    score_image_composition,
    semantic_similarity_scores,
)

USER_AGENT = "CineForge/0.1 (Automated Documentary Studio; https://github.com/cineforge)"
SAFE_WIKIMEDIA_LICENSES = (
    "public domain",
    "cc0",
    "cc-by",
    "cc by",
    "pd-",
    "pd ",
    "no restrictions",
)
REJECT_IMAGE_TOKENS = (
    "collage",
    "montage",
    "events of",
    "flag of",
    "coat of arms",
    "signature",
    "icon",
    "logo_only",
    "block diagram",
    "biorhytm",
    "biorhythm",
    "diagram",
    "flowchart",
    "schematic",
    "equation",
    "formula",
    "line chart",
    "bar chart",
    "infographic",
    "engraving",
    "woodcut",
    "etching",
    "sportsman",
    "breeder",
    "book page",
    "illustration",
    "radar",
    "weather map",
    "satellite loop",
    "hurricane",
    "orchard",
    "peeler",
    "harvest",
    "grading and packing",
    "malus",
    "fruit",
    "corvette",
    "frigate",
    "warship",
    "marines",
    "screenshot",
    "screen shot",
    "street view",
    "shutterstock",
    "gettyimages",
    "istockphoto",
    "dreamstime",
    "depositphotos",
    "alamy",
)

_OFFTOPIC_FAMILIES: dict[tuple[str, ...], tuple[str, ...]] = {
    ("train", "railway", "rail", "subway", "tram", "locomotive", "metro", "transit", "commute"): (
        "local train", "cstm", "railway", "locomotive", "tramway", "train starting", "subway station",
    ),
    ("protest", "rally", "demonstration", "memorial", "election", "politics", "war", "march"): (
        "march in memory", "protest", "demonstration", "rally", "memorial", "boris nemtsov", "parade",
    ),
    ("bug", "insect", "nature", "plant", "flower", "garden", "biology"): (
        "beetle", "butterfly", "moth", "orchid", "mushroom",
    ),
    ("cricket", "sport", "match", "stadium"): ("cricket",),
    ("heraldry", "emblem", "coat of arms", "flag", "royal"): ("heraldry", "seal of"),
    ("tobacco", "cigarette", "smoking", "nicotine", "vape"): (
        "cigarette", "cigarettes", "tobacco", "cigar", "marlboro", "winston", "rauchen", "nikotin", "fumer",
    ),
    ("3d", "cartoon", "animation", "cgi", "anime", "illustrator"): (
        "cartoon", "3d animation", "cgi", "character animation", "motion graphics", "mascot",
    ),
}


def _is_offtopic_media(query: str, text: str) -> bool:
    """Reject diagrams/artifacts plus unrelated Wikimedia transport/botany unless topic family is requested."""
    q_low = re.sub(r"[_-]+", " ", query.lower())
    hay = re.sub(r"[_-]+", " ", text.lower())
    if any(re.search(rf"\b{re.escape(bad)}\b", hay) for bad in REJECT_IMAGE_TOKENS):
        return True
    for allowed_triggers, blocked_toks in _OFFTOPIC_FAMILIES.items():
        if any(trig in q_low for trig in allowed_triggers):
            continue
        if any(tok in hay for tok in blocked_toks):
            return True
    if "3d" not in q_low and "cartoon" not in q_low:
        if re.search(r"(?:^|[,\s_-])3d(?:$|[,\s_-])", hay):
            return True
    return False


class AssetCache:
    """Persistent SQLite index + local download store under assets/cache/."""

    def __init__(self, cache_dir: Path) -> None:
        self.cache_dir = cache_dir
        self.media_dir = cache_dir / "media"
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = cache_dir / "stock_index.sqlite"
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS assets (
                    id TEXT PRIMARY KEY,
                    source TEXT NOT NULL,
                    media_type TEXT NOT NULL,
                    query TEXT NOT NULL,
                    license TEXT NOT NULL,
                    local_path TEXT NOT NULL,
                    width INTEGER DEFAULT 0,
                    height INTEGER DEFAULT 0,
                    source_url TEXT DEFAULT ''
                )
                """
            )
            conn.commit()

    def lookup(
        self,
        query: str,
        media_type: str,
        exclude_paths: set[str] | None = None,
        orientation: str = "landscape",
        min_width: int = 0,
    ) -> dict[str, Any] | None:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute(
                "SELECT * FROM assets WHERE lower(query) = lower(?) AND media_type = ?",
                (query.strip(), media_type),
            ).fetchall()
            valid: list[tuple[float, dict[str, Any]]] = []
            for row in rows:
                lp = str(Path(row["local_path"]).resolve())
                if not Path(lp).exists() or (exclude_paths and lp in exclude_paths):
                    continue
                if _is_offtopic_media(query, str(row["source_url"] or "")):
                    continue
                w, h = int(row["width"] or 0), int(row["height"] or 0)
                if min_width and w < min_width:
                    continue
                if media_type == "image":
                    try:
                        import numpy as np
                        from PIL import Image
                        with Image.open(lp) as im:
                            if min_width and im.width < min_width:
                                continue
                            if im.width >= 120 and im.height >= 120:
                                arr = np.asarray(im.convert("RGB").resize((128, 128)), dtype=np.float32)
                                if _has_letterbox_bars(arr):
                                    continue
                                ok, _dims, aes = score_image_composition(Path(lp), orientation=orientation)
                                if not ok:
                                    continue
                                hd_boost = 0.25 if max(im.width, im.height) >= 1200 else 0.0
                                fname = unquote(str(row["source_url"] or "")).split("?")[0].rsplit("/", 1)[-1]
                                clean_q = re.sub(r"^(?:ov|canonical|pixabay):", "", query, flags=re.I)
                                sem = semantic_similarity_scores(clean_q, [f"{clean_q} {fname}"])[0]
                                valid.append((sem * 0.55 + aes * 0.45 + hd_boost, dict(row)))
                                continue
                    except Exception:
                        continue
                valid.append((float(w * h), dict(row)))
            if valid:
                valid.sort(key=lambda x: x[0], reverse=True)
                return valid[0][1]
        return None

    def save_record(self, rec: dict[str, Any]) -> None:
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO assets (id, source, media_type, query, license, local_path, width, height, source_url)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec["id"],
                    rec["source"],
                    rec["media_type"],
                    rec["query"],
                    rec["license"],
                    rec["local_path"],
                    int(rec.get("width", 0)),
                    int(rec.get("height", 0)),
                    rec.get("source_url", ""),
                ),
            )
            conn.commit()


def _download_file(url: str, dest: Path, headers: dict[str, str] | None = None) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    with httpx.Client(timeout=45.0, follow_redirects=True, headers=req_headers) as client:
        resp = client.get(url)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
    return dest


def _validate_photo(path: Path) -> tuple[int, int] | None:
    """Verify image decodes cleanly, meets minimum resolution, and has zero white-chart or screenshot artifacts."""
    ok, dims, _ = score_image_composition(path, orientation="landscape")
    return dims if ok else None


def _validate_and_score_photo(path: Path, orientation: str = "landscape") -> tuple[int, int, float] | None:
    """Validate image cleanliness and return (width, height, aesthetic_aspect_score)."""
    ok, dims, aes = score_image_composition(path, orientation=orientation)
    if not ok or not dims:
        return None
    return dims[0], dims[1], aes


def download_canonical_url(
    url: str,
    query_tag: str,
    cache: AssetCache,
    exclude_paths: set[str] | None = None,
) -> dict[str, Any] | None:
    """Download a verified Wikipedia canonical photo into cache, rejecting transparent diagrams."""
    cached = cache.lookup(f"canonical:{url}", "image", exclude_paths=exclude_paths)
    if cached:
        return cached
    ext = ".png" if url.lower().split("?")[0].endswith(".png") else ".jpg"
    key_hash = hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]
    local_path = cache.media_dir / f"wiki_lead_{key_hash}{ext}"
    if exclude_paths and str(local_path.resolve()) in exclude_paths:
        return None
    try:
        _download_file(url, local_path)
        dims = _validate_photo(local_path)
        if not dims:
            local_path.unlink(missing_ok=True)
            return None
        w, h = dims
    except Exception:
        return None

    rec = {
        "id": f"wiki_lead_{key_hash}",
        "source": "wikipedia_lead",
        "media_type": "image",
        "query": f"canonical:{url}",
        "license": "wikimedia-cc",
        "local_path": str(local_path.resolve()),
        "width": w,
        "height": h,
        "source_url": url,
    }
    cache.save_record(rec)
    return rec


def _relevance_score(query: str, title: str, desc: str) -> float:
    """Compute strict token-overlap relevance score between query terms and image metadata."""
    q_tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", query)}
    if not q_tokens:
        return 1.0
    haystack = f"{title} {desc}".lower()
    if _is_offtopic_media(query, haystack):
        return -1.0
    hits = sum(1 for tok in q_tokens if tok in haystack or tok[:5] in haystack)
    return hits / len(q_tokens)


def _rank_metadata_items(
    query: str,
    spoken_text: str,
    items_with_meta: list[tuple[dict[str, Any], str, int, int]],
    orientation: str,
    min_relevance: float,
) -> list[tuple[float, dict[str, Any], str]]:
    """Rank API metadata candidates using token gating + MiniLM semantic similarity + aspect fit."""
    filtered: list[tuple[float, dict[str, Any], str, int, int]] = []
    for raw_item, meta_str, w, h in items_with_meta:
        rel = _relevance_score(query, meta_str, "")
        if rel < min_relevance:
            continue
        filtered.append((rel, raw_item, meta_str, w, h))
    if not filtered:
        return []

    sem_query = f"{spoken_text}. {query}".strip() if spoken_text else query
    sem_scores = semantic_similarity_scores(sem_query, [m for _, _, m, _, _ in filtered])
    ranked: list[tuple[float, dict[str, Any], str]] = []
    for (rel, raw_item, meta_str, w, h), sem in zip(filtered, sem_scores):
        aspect = w / max(1.0, float(h))
        if orientation == "portrait":
            asp_fit = 0.24 if 0.50 <= aspect <= 1.15 else (0.12 if aspect <= 1.75 else -0.08)
        elif orientation == "square":
            asp_fit = 0.22 if 0.80 <= aspect <= 1.45 else 0.05
        else:
            asp_fit = 0.22 if 1.25 <= aspect <= 2.0 else 0.04
        res_bonus = 0.12 if min(w, h) >= 900 else 0.0
        score = rel * 0.45 + sem * 0.55 + asp_fit + res_bonus
        ranked.append((score, raw_item, meta_str))
    ranked.sort(key=lambda x: x[0], reverse=True)
    return ranked


def fetch_openverse_image(
    query: str,
    cache: AssetCache,
    exclude_paths: set[str] | None = None,
    min_relevance: float = 0.40,
    spoken_text: str = "",
    orientation: str = "landscape",
) -> dict[str, Any] | None:
    """Fetch the best semantic & aesthetic CC-licensed photo from Openverse API."""
    cached = cache.lookup(f"ov:{query}", "image", exclude_paths=exclude_paths, orientation=orientation, min_width=800)
    if cached:
        return cached

    try:
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(
                "https://api.openverse.org/v1/images/",
                params={
                    "q": query,
                    "license": "cc0,pdm,by,by-sa",
                    "page_size": 14,
                },
            )
            if resp.status_code != 200:
                return None
            results = resp.json().get("results") or []
    except Exception:
        return None

    meta_pool: list[tuple[dict[str, Any], str, int, int]] = []
    for item in results:
        url = item.get("url")
        if not url or ".svg" in url.lower():
            continue
        w = int(item.get("width") or 0)
        h = int(item.get("height") or 0)
        if w < 800 or h < 480:
            continue
        title = str(item.get("title") or "")
        tags = " ".join(str(t.get("name", "")) for t in (item.get("tags") or []))
        meta_pool.append((item, f"{title} {tags}".strip(), w, h))

    ranked = _rank_metadata_items(query, spoken_text, meta_pool, orientation=orientation, min_relevance=min_relevance)
    best_choice: tuple[float, dict[str, Any]] | None = None
    inspected = 0
    for meta_score, item, meta_str in ranked:
        url = item["url"]
        key_hash = hashlib.sha256(f"ov:{url}".encode("utf-8")).hexdigest()[:12]
        local_path = cache.media_dir / f"ov_{key_hash}.jpg"
        if exclude_paths and str(local_path.resolve()) in exclude_paths:
            continue
        try:
            _download_file(url, local_path)
            vs = _validate_and_score_photo(local_path, orientation=orientation)
            if not vs:
                local_path.unlink(missing_ok=True)
                continue
            w, h, aes_score = vs
        except Exception:
            continue
        rec = {
            "id": f"ov_{key_hash}",
            "source": "openverse",
            "media_type": "image",
            "query": f"ov:{query}",
            "license": str(item.get("license") or "cc-by"),
            "local_path": str(local_path.resolve()),
            "width": w,
            "height": h,
            "source_url": url,
        }
        cache.save_record(rec)
        rec["_rank_score"] = round(meta_score * 0.60 + aes_score * 0.40, 4)
        rec["_meta_text"] = meta_str
        if best_choice is None or rec["_rank_score"] > best_choice[0]:
            best_choice = (rec["_rank_score"], rec)
        inspected += 1
        if inspected >= 2:
            break
    return best_choice[1] if best_choice else None


def fetch_wikimedia_image(
    query: str,
    cache: AssetCache,
    min_relevance: float | None = None,
    exclude_paths: set[str] | None = None,
    spoken_text: str = "",
    orientation: str = "landscape",
) -> dict[str, Any] | None:
    """Fetch top public-domain/CC photos from Wikimedia Commons ranked by semantic & visual quality."""
    q_tokens = {t.lower() for t in re.findall(r"[A-Za-z0-9]{3,}", query)}
    if min_relevance is None:
        min_relevance = 0.45 if len(q_tokens) >= 4 else (0.50 if len(q_tokens) >= 2 else 0.50)
    cached = cache.lookup(query, "image", exclude_paths=exclude_paths, orientation=orientation, min_width=800)
    if cached:
        return cached

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"{query} filetype:bitmap",
        "gsrnamespace": 6,
        "gsrlimit": 14,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
        "iiurlwidth": 1600,
    }
    try:
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get("https://commons.wikimedia.org/w/api.php", params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    pages = (data.get("query") or {}).get("pages") or {}
    meta_pool: list[tuple[dict[str, Any], str, int, int]] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime", ""))
        if mime not in ("image/jpeg", "image/png", "image/webp"):
            continue
        w = int(info.get("thumbwidth") or info.get("width") or 0)
        h = int(info.get("thumbheight") or info.get("height") or 0)
        if w < 800 or h < 480:
            continue

        extmeta = info.get("extmetadata") or {}
        lic_short = str((extmeta.get("LicenseShortName") or {}).get("value", "")).lower()
        if lic_short and not any(tok in lic_short for tok in SAFE_WIKIMEDIA_LICENSES):
            continue

        desc = str((extmeta.get("ImageDescription") or {}).get("value", ""))
        title = str(page.get("title", ""))
        meta_str = f"{title} {re.sub(r'<[^>]+>', ' ', desc)}"
        meta_pool.append(({"info": info, "mime": mime, "w": w, "h": h, "lic": lic_short}, meta_str, w, h))

    ranked = _rank_metadata_items(query, spoken_text, meta_pool, orientation=orientation, min_relevance=min_relevance)
    best_choice: tuple[float, dict[str, Any]] | None = None
    inspected = 0
    for meta_score, item, meta_str in ranked:
        info = item["info"]
        img_url = info.get("thumburl") or info.get("url")
        if not img_url:
            continue
        ext = ".png" if item["mime"] == "image/png" else ".jpg"
        key_hash = hashlib.sha256(f"wikimedia:{query}:{img_url}".encode("utf-8")).hexdigest()[:12]
        local_path = cache.media_dir / f"wiki_{key_hash}{ext}"
        if exclude_paths and str(local_path.resolve()) in exclude_paths:
            continue
        try:
            _download_file(img_url, local_path)
            vs = _validate_and_score_photo(local_path, orientation=orientation)
            if not vs:
                local_path.unlink(missing_ok=True)
                continue
        except Exception:
            continue

        rec = {
            "id": f"wiki_{key_hash}",
            "source": "wikimedia",
            "media_type": "image",
            "query": query,
            "license": item["lic"] or "wikimedia-cc",
            "local_path": str(local_path.resolve()),
            "width": vs[0],
            "height": vs[1],
            "source_url": img_url,
        }
        cache.save_record(rec)
        rec["_rank_score"] = round(meta_score * 0.60 + vs[2] * 0.40, 4)
        rec["_meta_text"] = meta_str
        if best_choice is None or rec["_rank_score"] > best_choice[0]:
            best_choice = (rec["_rank_score"], rec)
        inspected += 1
        if inspected >= 2:
            break
    return best_choice[1] if best_choice else None


def fetch_wikimedia_video(
    query: str,
    cache: AssetCache,
    min_relevance: float = 0.68,
    exclude_paths: set[str] | None = None,
) -> dict[str, Any] | None:
    """Fetch a public-domain/CC-licensed stock video clip from Wikimedia Commons and transcode to seekable H.264 MP4."""
    cached = cache.lookup(f"wiki_v:{query}", "video", exclude_paths=exclude_paths)
    if cached:
        return cached

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": f"{query} filetype:video",
        "gsrnamespace": 6,
        "gsrlimit": 10,
        "prop": "imageinfo",
        "iiprop": "url|size|mime|extmetadata",
    }
    try:
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get("https://commons.wikimedia.org/w/api.php", params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    pages = (data.get("query") or {}).get("pages") or {}
    candidates: list[tuple[float, dict[str, Any]]] = []
    for page in pages.values():
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime", "")).lower()
        if not any(vt in mime for vt in ("video/webm", "video/mp4", "video/ogg", "application/ogg")):
            continue
        w = int(info.get("width") or 0)
        h = int(info.get("height") or 0)
        size_bytes = int(info.get("size") or 0)
        if w < 480 or size_bytes > 45_000_000:
            continue
        extmeta = info.get("extmetadata") or {}
        lic_short = str((extmeta.get("LicenseShortName") or {}).get("value", "")).lower()
        if lic_short and not any(tok in lic_short for tok in SAFE_WIKIMEDIA_LICENSES):
            continue
        desc = str((extmeta.get("ImageDescription") or {}).get("value", ""))
        title = str(page.get("title", ""))
        rel = _relevance_score(query, title, desc)
        if rel < min_relevance:
            continue
        candidates.append((rel, {"info": info, "w": w, "h": h, "lic": lic_short}))

    candidates.sort(key=lambda item: item[0], reverse=True)
    for _score, item in candidates:
        vid_url = item["info"].get("url")
        if not vid_url:
            continue
        key_hash = hashlib.sha256(f"wikimedia_v:{query}:{vid_url}".encode("utf-8")).hexdigest()[:12]
        raw_path = cache.media_dir / f"wiki_v_{key_hash}.raw"
        mp4_path = cache.media_dir / f"wiki_v_{key_hash}.mp4"
        if exclude_paths and str(mp4_path.resolve()) in exclude_paths:
            continue
        try:
            _download_file(vid_url, raw_path)
            proc = subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(raw_path),
                    "-t", "14",
                    "-vf", "scale='min(1280,iw)':-2,format=yuv420p",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "21",
                    "-g", "15", "-an", "-movflags", "+faststart",
                    str(mp4_path),
                ],
                capture_output=True,
                timeout=45,
            )
            raw_path.unlink(missing_ok=True)
            if proc.returncode != 0 or not mp4_path.exists() or mp4_path.stat().st_size < 16000:
                mp4_path.unlink(missing_ok=True)
                continue
            # Reject pitch-black / blank video clips by checking midpoint frame luma
            probe_jpg = cache.media_dir / f"wiki_v_{key_hash}_chk.jpg"
            subprocess.run(
                ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", "1.0", "-i", str(mp4_path), "-vframes", "1", str(probe_jpg)],
                capture_output=True,
                timeout=15,
            )
            too_dark = False
            if probe_jpg.exists():
                try:
                    import numpy as np
                    from PIL import Image
                    with Image.open(probe_jpg) as pim:
                        if float(np.asarray(pim.convert("L"), dtype=np.float32).mean()) < 26.0:
                            too_dark = True
                except Exception:
                    pass
                probe_jpg.unlink(missing_ok=True)
            if too_dark:
                mp4_path.unlink(missing_ok=True)
                continue
        except Exception:
            raw_path.unlink(missing_ok=True)
            mp4_path.unlink(missing_ok=True)
            continue

        rec = {
            "id": f"wiki_v_{key_hash}",
            "source": "wikimedia",
            "media_type": "video",
            "query": f"wiki_v:{query}",
            "license": item["lic"] or "wikimedia-cc",
            "local_path": str(mp4_path.resolve()),
            "width": item["w"],
            "height": item["h"],
            "source_url": vid_url,
        }
        cache.save_record(rec)
        return rec
    return None


def fetch_pexels_media(
    query: str,
    cache: AssetCache,
    api_key: str,
    media_type: str = "video",
    orientation: str = "landscape",
    exclude_paths: set[str] | None = None,
    spoken_text: str = "",
) -> dict[str, Any] | None:
    """Fetch royalty-free video or photo from Pexels API ranked by spoken relevance & framing."""
    if not api_key:
        return None
    cached = cache.lookup(f"{query}:{orientation}", media_type, exclude_paths=exclude_paths, orientation=orientation)
    if cached:
        return cached

    headers = {"Authorization": api_key, "User-Agent": USER_AGENT}
    endpoint = (
        "https://api.pexels.com/videos/search"
        if media_type == "video"
        else "https://api.pexels.com/v1/search"
    )
    try:
        with httpx.Client(timeout=20.0, headers=headers) as client:
            resp = client.get(endpoint, params={"query": query, "per_page": 10, "orientation": orientation})
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    sem_query = f"{spoken_text}. {query}".strip() if spoken_text else query
    if media_type == "video":
        vids = list(data.get("videos", []))
        if vids:
            v_descs = [f"{v.get('url', '').rsplit('/', 2)[-2].replace('-', ' ')} {v.get('duration', '')}" for v in vids]
            sims = semantic_similarity_scores(sem_query, v_descs)
            vids = [v for v, _ in sorted(zip(vids, sims), key=lambda x: x[1], reverse=True)]
        for vid in vids:
            files = sorted(vid.get("video_files", []), key=lambda f: int(f.get("width") or 0), reverse=True)
            chosen = next((f for f in files if 960 <= int(f.get("width") or 0) <= 1920), files[0] if files else None)
            if not chosen or not chosen.get("link"):
                continue
            url = chosen["link"]
            key_hash = hashlib.sha256(f"pexels_v:{url}".encode("utf-8")).hexdigest()[:12]
            local_path = cache.media_dir / f"pexels_{key_hash}.mp4"
            if exclude_paths and str(local_path.resolve()) in exclude_paths:
                continue
            try:
                _download_file(url, local_path)
            except Exception:
                continue
            rec = {
                "id": f"pexels_{key_hash}",
                "source": "pexels",
                "media_type": "video",
                "query": f"{query}:{orientation}",
                "license": "PEXELS_ROYALTY_FREE",
                "local_path": str(local_path.resolve()),
                "width": int(chosen.get("width") or 0),
                "height": int(chosen.get("height") or 0),
                "source_url": url,
            }
            cache.save_record(rec)
            return rec
    else:
        photos = list(data.get("photos", []))
        if photos:
            p_alts = [f"{p.get('alt', '')} {p.get('url', '').rsplit('/', 2)[-2].replace('-', ' ')}" for p in photos]
            sims = semantic_similarity_scores(sem_query, p_alts)
            photos_ranked = sorted(zip(photos, p_alts, sims), key=lambda x: x[2], reverse=True)
        else:
            photos_ranked = []
        best_choice: tuple[float, dict[str, Any]] | None = None
        inspected = 0
        for photo, alt_str, sem_s in photos_ranked:
            url = (photo.get("src") or {}).get("large2x") or (photo.get("src") or {}).get("large")
            if not url:
                continue
            key_hash = hashlib.sha256(f"pexels_i:{url}".encode("utf-8")).hexdigest()[:12]
            local_path = cache.media_dir / f"pexels_{key_hash}.jpg"
            if exclude_paths and str(local_path.resolve()) in exclude_paths:
                continue
            try:
                _download_file(url, local_path)
                vs = _validate_and_score_photo(local_path, orientation=orientation)
                if not vs:
                    local_path.unlink(missing_ok=True)
                    continue
            except Exception:
                continue
            rec = {
                "id": f"pexels_{key_hash}",
                "source": "pexels",
                "media_type": "image",
                "query": f"{query}:{orientation}",
                "license": "PEXELS_ROYALTY_FREE",
                "local_path": str(local_path.resolve()),
                "width": vs[0],
                "height": vs[1],
                "source_url": url,
            }
            cache.save_record(rec)
            rec["_rank_score"] = round(sem_s * 0.58 + vs[2] * 0.42, 4)
            rec["_meta_text"] = alt_str
            if best_choice is None or rec["_rank_score"] > best_choice[0]:
                best_choice = (rec["_rank_score"], rec)
            inspected += 1
            if inspected >= 2:
                break
        if best_choice:
            return best_choice[1]
    return None


def _score_video_frame_with_clip(
    mp4_path: Path,
    spoken_context: str,
    extra_negatives: list[str] | None = None,
) -> float | None:
    """Extract midpoint frame to reject pitch-black clips and score real video pixels via CLIP."""
    probe_jpg = mp4_path.with_name(f"{mp4_path.stem}_chk.jpg")
    try:
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", "1.5", "-i", str(mp4_path), "-vframes", "1", str(probe_jpg)],
            capture_output=True,
            timeout=15,
        )
        if not probe_jpg.exists():
            subprocess.run(
                ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-ss", "0.2", "-i", str(mp4_path), "-vframes", "1", str(probe_jpg)],
                capture_output=True,
                timeout=15,
            )
        if not probe_jpg.exists():
            return 0.45
        import numpy as np
        from PIL import Image

        with Image.open(probe_jpg) as pim:
            if float(np.asarray(pim.convert("L"), dtype=np.float32).mean()) < 24.0:
                return None
        return clip_image_text_scores(spoken_context, [probe_jpg], extra_negatives=extra_negatives)[0]
    except Exception:
        return 0.45
    finally:
        probe_jpg.unlink(missing_ok=True)


def fetch_custom_broll_library(
    query: str,
    broll_dir: Path,
    prefer_type: str = "video",
    exclude_paths: set[str] | None = None,
    spoken_text: str = "",
) -> dict[str, Any] | None:
    """Match user-supplied footage placed in `assets/broll_library/` via filename semantics + CLIP."""
    if not broll_dir.exists():
        return None
    exts = (".mp4", ".mov", ".webm", ".mkv") if prefer_type == "video" else (".jpg", ".jpeg", ".png", ".webp")
    files = [
        p
        for p in sorted(broll_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in exts and (not exclude_paths or str(p.resolve()) not in exclude_paths)
    ]
    if not files:
        return None
    ctx = f"{spoken_text}. {query}".strip() if spoken_text else query
    names = [re.sub(r"[_-]+", " ", p.stem) for p in files]
    sims = semantic_similarity_scores(ctx, names)
    best_idx, best_sim = max(enumerate(sims), key=lambda kv: kv[1])
    if best_sim < 0.42:
        return None
    chosen = files[best_idx]
    return {
        "id": f"custom_{hashlib.sha256(str(chosen).encode('utf-8')).hexdigest()[:10]}",
        "source": "custom_broll",
        "media_type": prefer_type,
        "query": query,
        "license": "USER_OWNED",
        "local_path": str(chosen.resolve()),
        "width": 1080,
        "height": 1920,
        "source_url": str(chosen),
        "_rank_score": round(best_sim, 4),
    }


def fetch_archive_video(
    query: str,
    cache: AssetCache,
    exclude_paths: set[str] | None = None,
) -> dict[str, Any] | None:
    """Keyless public-domain / CC0 video fallback from Internet Archive (`archive.org`)."""
    cached = cache.lookup(f"archive_v:{query}", "video", exclude_paths=exclude_paths)
    if cached:
        return cached
    try:
        q_clean = re.sub(r"[^A-Za-z0-9\s]", " ", query).strip()
        if not q_clean:
            return None
        search_q = f'mediatype:movies AND ({q_clean}) AND (licenseurl:*publicdomain* OR licenseurl:*zero*)'
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(
                "https://archive.org/advancedsearch.php",
                params={"q": search_q, "fl[]": ["identifier", "title"], "rows": 4, "output": "json"},
            )
            resp.raise_for_status()
            docs = ((resp.json().get("response") or {}).get("docs") or [])
            for doc in docs:
                ident = doc.get("identifier")
                title = str(doc.get("title") or "")
                if not ident or _is_offtopic_media(query, title):
                    continue
                meta_r = client.get(f"https://archive.org/metadata/{ident}/files")
                if meta_r.status_code != 200:
                    continue
                files = (meta_r.json().get("result") or [])
                mp4_f = next((f for f in files if str(f.get("name", "")).lower().endswith(".mp4") and 100_000 < int(f.get("size") or 0) < 35_000_000), None)
                if not mp4_f:
                    continue
                dl_url = f"https://archive.org/download/{ident}/{mp4_f['name']}"
                key_hash = hashlib.sha256(f"ia_v:{dl_url}".encode("utf-8")).hexdigest()[:12]
                raw_path = cache.media_dir / f"ia_v_{key_hash}.raw"
                mp4_path = cache.media_dir / f"ia_v_{key_hash}.mp4"
                if exclude_paths and str(mp4_path.resolve()) in exclude_paths:
                    continue
                _download_file(dl_url, raw_path)
                proc = subprocess.run(
                    [
                        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                        "-i", str(raw_path), "-t", "10",
                        "-vf", "scale='min(1280,iw)':-2,format=yuv420p",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20", "-g", "15", "-an",
                        str(mp4_path),
                    ],
                    capture_output=True,
                    timeout=45,
                )
                raw_path.unlink(missing_ok=True)
                if proc.returncode != 0 or not mp4_path.exists() or mp4_path.stat().st_size < 16000:
                    mp4_path.unlink(missing_ok=True)
                    continue
                rec = {
                    "id": f"ia_v_{key_hash}",
                    "source": "archive_org",
                    "media_type": "video",
                    "query": f"archive_v:{query}",
                    "license": "PUBLIC_DOMAIN",
                    "local_path": str(mp4_path.resolve()),
                    "width": 1280,
                    "height": 720,
                    "source_url": dl_url,
                }
                cache.save_record(rec)
                return rec
    except Exception:
        return None
    return None


def fetch_pixabay_media(
    query: str,
    cache: AssetCache,
    api_key: str,
    media_type: str = "video",
    exclude_paths: set[str] | None = None,
    spoken_text: str = "",
    orientation: str = "landscape",
    extra_negatives: list[str] | None = None,
) -> dict[str, Any] | None:
    """Fetch royalty-free video or photo from Pixabay API ranked by tags, CLIP pixels & HD resolution."""
    if not api_key:
        return None
    sem_query = f"{spoken_text}. {query}".strip() if spoken_text else query
    local_excl = set(exclude_paths or set())
    cached = cache.lookup(f"pixabay:{query}", media_type, exclude_paths=local_excl, orientation=orientation)
    if cached and extra_negatives and media_type == "video":
        for _ in range(3):
            if not cached:
                break
            cs = _score_video_frame_with_clip(Path(cached["local_path"]), sem_query, extra_negatives=extra_negatives)
            if cs is not None and cs < 0.36:
                local_excl.add(str(Path(cached["local_path"]).resolve()))
                cached = cache.lookup(f"pixabay:{query}", media_type, exclude_paths=local_excl, orientation=orientation)
            else:
                break
    if cached:
        return cached

    endpoint = "https://pixabay.com/api/videos/" if media_type == "video" else "https://pixabay.com/api/"
    params: dict[str, Any] = {"key": api_key, "q": query, "per_page": 12, "safesearch": "true"}
    if media_type == "image":
        params["orientation"] = "vertical" if orientation == "portrait" else ("horizontal" if orientation == "landscape" else "all")
        params["min_width"] = 900
    try:
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(endpoint, params=params)
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    raw_hits = [h for h in data.get("hits", []) if not _is_offtopic_media(query, str(h.get("tags") or ""))]
    if not raw_hits:
        return None

    tags_list = [str(h.get("tags") or "") for h in raw_hits]
    sims = semantic_similarity_scores(sem_query, tags_list)
    hits_ranked = sorted(zip(raw_hits, tags_list, sims), key=lambda x: x[2], reverse=True)

    best_choice: tuple[float, dict[str, Any]] | None = None
    inspected = 0
    for hit, tags_str, sem_s in hits_ranked:
        if media_type == "video":
            vids = hit.get("videos") or {}
            # Prefer crisp large/medium HD (up to 2560px) rather than low-res medium/tiny
            cands = [vids.get("large"), vids.get("medium"), vids.get("small")]
            chosen = next((v for v in cands if v and v.get("url") and int(v.get("width") or 0) <= 2560), None) or vids.get("medium") or vids.get("large")
            if not chosen or not chosen.get("url"):
                continue
            url = chosen["url"]
            key_hash = hashlib.sha256(f"pixabay_v:{url}".encode("utf-8")).hexdigest()[:12]
            local_path = cache.media_dir / f"pixabay_{key_hash}.mp4"
            if str(local_path.resolve()) in local_excl:
                continue
            try:
                _download_file(url, local_path)
            except Exception:
                continue
            clip_s = _score_video_frame_with_clip(local_path, sem_query, extra_negatives=extra_negatives)
            if clip_s is None or (extra_negatives and clip_s < 0.34):
                local_path.unlink(missing_ok=True)
                continue
            vw = int(chosen.get("width") or 0)
            vh = int(chosen.get("height") or 0)
            hd_b = 0.14 if vw >= 1920 else (0.08 if vw >= 1280 else 0.0)
            score = round(sem_s * 0.40 + clip_s * 0.46 + hd_b, 4)
            rec = {
                "id": f"pixabay_{key_hash}",
                "source": "pixabay",
                "media_type": "video",
                "query": f"pixabay:{query}",
                "license": "PIXABAY_ROYALTY_FREE",
                "local_path": str(local_path.resolve()),
                "width": vw,
                "height": vh,
                "source_url": url,
            }
            cache.save_record(rec)
            rec["_rank_score"] = score
            if best_choice is None or score > best_choice[0]:
                best_choice = (score, rec)
            inspected += 1
            if inspected >= 3 or (best_choice and best_choice[0] >= 0.72):
                break
            continue

        url = hit.get("largeImageURL") or hit.get("webformatURL")
        if not url:
            continue
        key_hash = hashlib.sha256(f"pixabay_i:{url}".encode("utf-8")).hexdigest()[:12]
        local_path = cache.media_dir / f"pixabay_{key_hash}.jpg"
        if str(local_path.resolve()) in local_excl:
            continue
        try:
            _download_file(url, local_path)
            vs = _validate_and_score_photo(local_path, orientation=orientation)
            if not vs:
                local_path.unlink(missing_ok=True)
                continue
        except Exception:
            continue
        clip_s = clip_image_text_scores(sem_query, [local_path], extra_negatives=extra_negatives)[0]
        rec = {
            "id": f"pixabay_{key_hash}",
            "source": "pixabay",
            "media_type": "image",
            "query": f"pixabay:{query}",
            "license": "PIXABAY_ROYALTY_FREE",
            "local_path": str(local_path.resolve()),
            "width": vs[0],
            "height": vs[1],
            "source_url": url,
        }
        cache.save_record(rec)
        rec["_rank_score"] = round(sem_s * 0.36 + clip_s * 0.38 + vs[2] * 0.26, 4)
        rec["_meta_text"] = tags_str
        if best_choice is None or rec["_rank_score"] > best_choice[0]:
            best_choice = (rec["_rank_score"], rec)
        inspected += 1
        if inspected >= 2:
            break
    return best_choice[1] if best_choice else None


def fetch_freesound_cc0(query: str, cache: AssetCache, api_key: str) -> dict[str, Any] | None:
    """Fetch strictly CC0 SFX from Freesound API."""
    if not api_key:
        return None
    cached = cache.lookup(query, "sfx")
    if cached:
        return cached

    try:
        with httpx.Client(timeout=20.0, headers={"User-Agent": USER_AGENT}) as client:
            resp = client.get(
                "https://freesound.org/apiv2/search/text/",
                params={
                    "query": query,
                    "filter": 'license:"Creative Commons 0" duration:[0.1 TO 4.0]',
                    "fields": "id,name,license,previews",
                    "page_size": 3,
                    "token": api_key,
                },
            )
            resp.raise_for_status()
            data = resp.json()
    except Exception:
        return None

    for item in data.get("results", []):
        previews = item.get("previews") or {}
        url = previews.get("preview-hq-mp3") or previews.get("preview-lq-mp3")
        if not url:
            continue
        key_hash = hashlib.sha256(f"fs:{item['id']}".encode("utf-8")).hexdigest()[:12]
        local_path = cache.media_dir / f"fs_{key_hash}.mp3"
        try:
            _download_file(url, local_path)
        except Exception:
            continue
        rec = {
            "id": f"fs_{key_hash}",
            "source": "freesound",
            "media_type": "sfx",
            "query": query,
            "license": "CC0",
            "local_path": str(local_path.resolve()),
            "width": 0,
            "height": 0,
            "source_url": url,
        }
        cache.save_record(rec)
        return rec
    return None


def _score_resolved_candidate(
    rec: dict[str, Any],
    spoken_context: str,
    orientation: str,
    extra_negatives: list[str] | None = None,
) -> float:
    """Compute final combined candidate score from MiniLM text semantics, CLIP photo pixels & HD framing."""
    raw_url = unquote(str(rec.get("source_url") or rec.get("local_path") or "")).split("?")[0]
    fname = raw_url.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    clean_q = re.sub(r"^(?:ov|canonical|pixabay):", "", str(rec.get("query") or ""), flags=re.I)
    meta_txt = str(rec.get("_meta_text") or f"{clean_q} {re.sub(r'[_-]+', ' ', fname)}".strip())
    sem_s = semantic_similarity_scores(spoken_context, [meta_txt])[0]
    lp = Path(rec["local_path"])
    vs = _validate_and_score_photo(lp, orientation=orientation)
    aes_s = vs[2] if vs else 0.35
    clip_s = clip_image_text_scores(spoken_context, [lp], extra_negatives=extra_negatives)[0] if vs else 0.5
    hd_bonus = 0.08 if (vs and max(vs[0], vs[1]) >= 1200) else 0.0
    return round(sem_s * 0.40 + clip_s * 0.36 + aes_s * 0.24 + hd_bonus, 4)


def resolve_visual_asset(
    query: str,
    settings: AppSettings,
    prefer_type: str = "image",
    orientation: str = "landscape",
    fallback_queries: list[str] | None = None,
    canonical_urls: list[str] | None = None,
    exclude_paths: set[str] | None = None,
    spoken_text: str = "",
    prefer_canonical: bool = False,
    concept_queries: list[str] | None = None,
    extra_negatives: list[str] | None = None,
    custom_only: bool = False,
) -> dict[str, Any] | None:
    """Resolve the highest-scoring, spoken-line-relevant image or video across free sources."""
    cache = AssetCache(settings.pipeline.paths.resolve(settings.pipeline.paths.cache_dir))
    broll_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.assets_dir) / "broll_library"
    pexels_key = settings.api_keys.get("PEXELS_API_KEY", "")
    pixabay_key = settings.api_keys.get("PIXABAY_API_KEY", "")
    queries_to_try = list(dict.fromkeys(q.strip() for q in [query, *(concept_queries or []), *(fallback_queries or [])] if q and q.strip()))
    spoken_ctx = f"{spoken_text}. {query}".strip() if spoken_text else query

    # 0. Check creator's local custom B-roll library first when a filename strongly matches this spoken line
    custom_hit = fetch_custom_broll_library(query, broll_dir, prefer_type=prefer_type, exclude_paths=exclude_paths, spoken_text=spoken_text)
    if custom_hit or custom_only:
        return custom_hit

    if prefer_type == "video":
        video_queries = [query.strip()] if query and query.strip() else []
        for q in [*(concept_queries or []), *(fallback_queries or [])]:
            qc = q.strip()
            if qc and len(qc.split()) >= 2 and qc not in video_queries:
                video_queries.append(qc)
        # Try Pexels/Pixabay stock videos ranked by CLIP + tags; fall back to Wikimedia & Archive.org keyless video
        for idx_q, q in enumerate(video_queries):
            hit = (
                fetch_pexels_media(q, cache, pexels_key, "video", orientation, exclude_paths=exclude_paths, spoken_text=spoken_text)
                or fetch_pixabay_media(q, cache, pixabay_key, "video", exclude_paths=exclude_paths, spoken_text=spoken_text, orientation=orientation, extra_negatives=extra_negatives)
                or (fetch_wikimedia_video(q, cache, min_relevance=0.72, exclude_paths=exclude_paths) if idx_q <= 1 else None)
                or (fetch_archive_video(q, cache, exclude_paths=exclude_paths) if idx_q <= 1 else None)
            )
            if hit:
                return hit
        return None

    def _try_canonical_pool() -> dict[str, Any] | None:
        if not canonical_urls:
            return None
        cands: list[tuple[float, dict[str, Any]]] = []
        canon_names = [u.split("?")[0].rsplit("/", 1)[-1].replace("_", " ") for u in canonical_urls]
        sims = semantic_similarity_scores(spoken_ctx, canon_names)
        ranked_canons = sorted(zip(canonical_urls, sims), key=lambda x: x[1], reverse=True)
        for url, _sim in ranked_canons[:4]:
            hit = download_canonical_url(url, query, cache, exclude_paths=exclude_paths)
            if hit:
                cands.append((_score_resolved_candidate(hit, spoken_ctx, orientation, extra_negatives=extra_negatives), hit))
        if cands:
            cands.sort(key=lambda x: x[0], reverse=True)
            return cands[0][1]
        return None

    # Only check Wikipedia article lead photos FIRST when explicitly establishing primary entity/person/brand
    if prefer_canonical and canonical_urls:
        canon_hit = _try_canonical_pool()
        if canon_hit:
            return canon_hit

    # Multi-candidate image tournament across spoken-concept queries so we pick the cleanest, best-fitting photo
    candidate_pool: list[tuple[float, dict[str, Any]]] = []
    local_excl = set(exclude_paths or set())
    for q in queries_to_try:
        for fn in (
            lambda qq: fetch_pexels_media(qq, cache, pexels_key, "image", orientation, exclude_paths=local_excl, spoken_text=spoken_text),
            lambda qq: fetch_pixabay_media(qq, cache, pixabay_key, "image", exclude_paths=local_excl, spoken_text=spoken_text, orientation=orientation, extra_negatives=extra_negatives),
            lambda qq: fetch_wikimedia_image(qq, cache, exclude_paths=local_excl, spoken_text=spoken_text, orientation=orientation),
            lambda qq: fetch_openverse_image(qq, cache, exclude_paths=local_excl, spoken_text=spoken_text, orientation=orientation),
        ):
            hit = fn(q)
            if hit:
                lp = str(Path(hit["local_path"]).resolve())
                if lp in local_excl:
                    continue
                local_excl.add(lp)
                sc = _score_resolved_candidate(hit, spoken_ctx, orientation, extra_negatives=extra_negatives)
                candidate_pool.append((sc, hit))
                if len(candidate_pool) >= 3:
                    break
        if len(candidate_pool) >= 3 or (candidate_pool and candidate_pool[0][0] >= 0.72):
            break

    if candidate_pool:
        candidate_pool.sort(key=lambda x: x[0], reverse=True)
        return candidate_pool[0][1]

    return _try_canonical_pool()
