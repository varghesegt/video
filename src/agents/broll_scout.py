"""B-Roll & Photo Scout: resolves unique copyright-free photos across ALL scenes & interactive elements."""

from __future__ import annotations

import re
from pathlib import Path

from src.agents.researcher import ResearchDossier
from src.core.config import AppSettings
from src.core.schema import FormatType, PrimitiveType, SceneGraph
from src.media.depth_cutout import batch_generate_cutouts, batch_generate_depth_maps
from src.media.fetcher import resolve_visual_asset
from src.media.visual_matcher import detect_regional_negatives, synthesize_broll_queries


def populate_scene_graph_assets(
    scene_graph: SceneGraph,
    job_dir: Path,
    settings: AppSettings,
    dossier: ResearchDossier | None = None,
) -> SceneGraph:
    """Resolve unique copyright-free photos/videos for every shot & interactive card without repeating."""
    prep_dir = job_dir / "03_assets"
    prep_dir.mkdir(parents=True, exist_ok=True)
    orientation = "portrait" if scene_graph.format == FormatType.SHORTS else "landscape"

    raw_fallbacks = list(dossier.entities) if dossier else [scene_graph.title]
    domain_hint = (dossier.domain if dossier else "general")
    tech_disambig = {
        "apple": "Apple computer microchip",
        "mac": "Apple Macintosh computer",
        "arm": "ARM microprocessor semiconductor",
        "intel": "Intel microprocessor silicon",
        "python": "Python programming code",
        "ruby": "Ruby programming code",
    }

    def _disambiguate_query(q_str: str) -> str:
        clean = " ".join(q_str.split()).strip()
        low = clean.lower()
        if low in tech_disambig:
            return tech_disambig[low]
        if domain_hint in ("tech_science", "finance_business"):
            if re.search(r"\bapple\b", low) and not any(t in low for t in ("silicon", "computer", "mac", "iphone", "chip", "processor", "company")):
                return f"{clean} computer technology"
            if re.search(r"\barm\b", low) and not any(t in low for t in ("processor", "chip", "silicon", "architecture", "cpu")):
                return f"{clean} microprocessor"
        return clean

    fallback_queries = [_disambiguate_query(q) for q in raw_fallbacks if q and len(q.strip()) >= 3]
    canonical_urls = list(dossier.wiki_image_urls) if dossier else []
    topic_ctx = f"{scene_graph.title} {dossier.summary if dossier else ''} {' '.join(raw_fallbacks)}".strip()
    regional_negs = detect_regional_negatives(topic_ctx)
    used_paths: set[str] = set()
    used_sigs: set[bytes] = set()

    def _photo_sig(path_str: str) -> bytes | None:
        try:
            import numpy as np
            from PIL import Image
            with Image.open(path_str) as im:
                g = np.asarray(im.convert("L").resize((16, 16)), dtype=np.uint8)
                center = np.asarray(im.crop((im.width // 4, im.height // 4, 3 * im.width // 4, 3 * im.height // 4)).convert("L").resize((8, 8)), dtype=np.uint8)
                return g.tobytes() + center.tobytes()
        except Exception:
            return None

    def _similar_sig_exists(sig: bytes | None) -> bool:
        if not sig:
            return False
        import numpy as np
        arr = np.frombuffer(sig[:256], dtype=np.uint8).astype(np.int16)
        for prev in used_sigs:
            if len(prev) >= 256:
                parr = np.frombuffer(prev[:256], dtype=np.uint8).astype(np.int16)
                if float(np.mean(np.abs(arr - parr))) < 7.5:
                    return True
        return False

    def _pick_unique_photo(
        query_str: str,
        spoken_text: str = "",
        concept_queries: list[str] | None = None,
        prefer_canonical: bool = False,
        target_orientation: str | None = None,
    ) -> str | None:
        orient = target_orientation or orientation
        rec = resolve_visual_asset(
            query_str,
            settings,
            prefer_type="image",
            orientation=orient,
            fallback_queries=fallback_queries,
            canonical_urls=canonical_urls,
            exclude_paths=used_paths,
            spoken_text=spoken_text,
            prefer_canonical=prefer_canonical,
            concept_queries=concept_queries,
            extra_negatives=regional_negs,
        )
        if not rec and used_paths:
            # Allow graceful reuse ONLY if entire pool was exhausted on long videos
            rec = resolve_visual_asset(
                query_str,
                settings,
                prefer_type="image",
                orientation=orient,
                fallback_queries=fallback_queries,
                canonical_urls=canonical_urls,
                spoken_text=spoken_text,
                prefer_canonical=prefer_canonical,
                concept_queries=concept_queries,
                extra_negatives=regional_negs,
            )
        if rec:
            lp = str(Path(rec["local_path"]).resolve())
            sig = _photo_sig(lp)
            if _similar_sig_exists(sig) and not (query_str in used_paths):
                used_paths.add(lp)
                retry_qs = concept_queries[1:] if concept_queries and len(concept_queries) > 1 else [f"{query_str} scene"]
                retry = resolve_visual_asset(
                    retry_qs[0],
                    settings,
                    prefer_type="image",
                    orientation=orient,
                    fallback_queries=fallback_queries,
                    exclude_paths=used_paths,
                    spoken_text=spoken_text,
                    concept_queries=retry_qs,
                    extra_negatives=regional_negs,
                )
                if retry:
                    lp = str(Path(retry["local_path"]).resolve())
                    sig = _photo_sig(lp)
            used_paths.add(lp)
            if sig:
                used_sigs.add(sig)
            return lp
        return None

    def _pick_video_if_available(
        query_str: str,
        spoken_text: str = "",
        concept_queries: list[str] | None = None,
        custom_only: bool = False,
    ) -> str | None:
        rec = resolve_visual_asset(
            query_str,
            settings,
            prefer_type="video",
            orientation=orientation,
            fallback_queries=fallback_queries,
            canonical_urls=canonical_urls,
            exclude_paths=used_paths,
            spoken_text=spoken_text,
            concept_queries=concept_queries,
            extra_negatives=regional_negs,
            custom_only=custom_only,
        )
        if rec and rec.get("media_type") == "video":
            lp = str(Path(rec["local_path"]).resolve())
            used_paths.add(lp)
            return lp
        return None

    def _attach_cinema_backdrop(
        shot_obj,
        query_str: str,
        allow_video: bool = True,
        concept_queries: list[str] | None = None,
        prefer_canonical: bool = False,
        target_orientation: str | None = None,
    ) -> None:
        """Ensure every shot receives either real video B-roll or a held topic-matched photo sequence without rapid flipping."""
        spoken = getattr(shot_obj, "narration_text", "") or ""
        if not shot_obj.params.get("bg_video") and not shot_obj.params.get("video_path"):
            if allow_video or shot_obj.primitive != PrimitiveType.DEPTH_PARALLAX:
                v_lp = _pick_video_if_available(
                    query_str,
                    spoken_text=spoken,
                    concept_queries=concept_queries,
                    custom_only=not allow_video,
                )
                if v_lp:
                    shot_obj.params["bg_video"] = v_lp
        dur_s = max(1.0, (shot_obj.end_ms - shot_obj.start_ms) / 1000.0)
        # Hold single hero photo cleanly on shots < 5.2s so viewers actually see the visual
        cut_count = 3 if dur_s >= 9.0 else (2 if dur_s >= 5.2 else 1)
        existing: list[str] = []
        if shot_obj.params.get("bg_image"):
            existing.append(str(shot_obj.params["bg_image"]))
        cut_queries = [query_str, *(concept_queries or []), *fallback_queries]
        for cq_idx, cq in enumerate(cut_queries):
            if len(existing) >= cut_count:
                break
            lp = _pick_unique_photo(
                cq,
                spoken_text=spoken,
                concept_queries=concept_queries,
                prefer_canonical=(prefer_canonical and cq_idx == 0),
                target_orientation=target_orientation,
            )
            if lp and lp not in existing:
                existing.append(lp)
        if existing:
            shot_obj.params.setdefault("bg_image", existing[0])
            shot_obj.params["cut_photos"] = existing

    images_for_depth: list[Path] = []
    images_for_cutout: list[Path] = []
    shot_image_map: dict[str, Path] = {}
    used_concept_qs: set[str] = set()
    main_ent = fallback_queries[0] if fallback_queries else scene_graph.title

    for idx, shot in enumerate(scene_graph.shots):
        spoken_line = (getattr(shot, "narration_text", "") or "").strip()
        is_establish = (idx <= 1 and shot.primitive in (PrimitiveType.CHAPTER_CARD, PrimitiveType.DEPTH_PARALLAX, PrimitiveType.AROLL_CUTOUT_HOOK))
        concept_qs = synthesize_broll_queries(
            spoken_line=spoken_line,
            title=scene_graph.title,
            domain=domain_hint,
            main_entity=main_ent,
            is_establish=is_establish,
            used_queries=used_concept_qs,
        )
        raw_q = (shot.asset_query or "").strip()
        if not raw_q:
            raw_q = concept_qs[0] if concept_qs else (fallback_queries[idx % len(fallback_queries)] if fallback_queries else scene_graph.title)
        base_q = _disambiguate_query(raw_q)
        prefer_canon = bool(is_establish or shot.primitive in (PrimitiveType.CHAPTER_CARD, PrimitiveType.DEPTH_PARALLAX))

        if shot.primitive == PrimitiveType.DEPTH_PARALLAX:
            lp = _pick_unique_photo(base_q, spoken_text=spoken_line, concept_queries=concept_qs, prefer_canonical=True)
            if lp:
                img_p = Path(lp)
                shot.params["bg_image"] = lp
                images_for_depth.append(img_p)
                shot_image_map[shot.shot_id] = img_p
                if shot.params.get("enable_cutout", True):
                    images_for_cutout.append(img_p)
            _attach_cinema_backdrop(shot, base_q, allow_video=False, concept_queries=concept_qs, prefer_canonical=True)

        elif shot.primitive == PrimitiveType.BROLL_HUD:
            v_lp = _pick_video_if_available(base_q, spoken_text=spoken_line, concept_queries=concept_qs)
            if v_lp:
                shot.params["video_path"] = v_lp
                shot.params["bg_video"] = v_lp
            else:
                lp = _pick_unique_photo(base_q, spoken_text=spoken_line, concept_queries=concept_qs, prefer_canonical=False)
                if lp:
                    shot.params["image_path"] = lp
                    shot.params["bg_image"] = lp
            _attach_cinema_backdrop(shot, base_q, allow_video=False, concept_queries=concept_qs, prefer_canonical=False)

        elif shot.primitive == PrimitiveType.PHOTO_MONTAGE:
            queries = list(dict.fromkeys([*(shot.params.get("photo_queries") or []), *concept_qs, base_q]))[:4]
            photos: list[str] = []
            for pq in queries:
                lp = _pick_unique_photo(str(pq), spoken_text=spoken_line, concept_queries=concept_qs)
                if lp and lp not in photos:
                    photos.append(lp)
            if photos:
                shot.params["photos"] = photos
                shot.params["bg_image"] = photos[0]

        elif shot.primitive == PrimitiveType.NETWORK_NODES:
            node_labels = list(shot.params.get("nodes") or [])
            node_imgs: list[str] = []
            for n_lbl in node_labels[:4]:
                lp = _pick_unique_photo(f"{scene_graph.title} {n_lbl}", spoken_text=spoken_line, concept_queries=concept_qs)
                if lp:
                    node_imgs.append(lp)
            if node_imgs:
                shot.params["node_images"] = node_imgs
            bg_lp = _pick_unique_photo(base_q, spoken_text=spoken_line, concept_queries=concept_qs)
            if bg_lp:
                shot.params["bg_image"] = bg_lp
            _attach_cinema_backdrop(shot, base_q, allow_video=True, concept_queries=concept_qs)

        elif shot.primitive == PrimitiveType.TIMELINE_TRACK:
            milestones = list(shot.params.get("milestones") or [])
            for m_idx, ms in enumerate(milestones):
                ms_q = f"{fallback_queries[0]} {ms.get('tag', '')} {ms.get('title', '')}".strip()
                lp = _pick_unique_photo(ms_q, spoken_text=ms.get("detail", spoken_line), prefer_canonical=(m_idx == 0))
                if lp:
                    ms["image_path"] = lp
            if milestones:
                shot.params["milestones"] = milestones
                if milestones[0].get("image_path"):
                    shot.params["bg_image"] = milestones[0]["image_path"]
            _attach_cinema_backdrop(shot, base_q, allow_video=True, concept_queries=concept_qs)

        elif shot.primitive == PrimitiveType.SPLIT_COMPARISON:
            left_lp = _pick_unique_photo(f"{base_q} {shot.params.get('left_label', '')}", spoken_text=spoken_line, concept_queries=concept_qs[:2])
            right_lp = _pick_unique_photo(f"{base_q} {shot.params.get('right_label', '')}", spoken_text=spoken_line, concept_queries=concept_qs[1:])
            if left_lp:
                shot.params["left_image"] = left_lp
                shot.params["bg_image"] = left_lp
            if right_lp:
                shot.params["right_image"] = right_lp

        elif shot.primitive in (PrimitiveType.INFOGRAPHIC_BOARD, PrimitiveType.SCENE_DIAGRAM):
            dur_s = max(1.0, (shot.end_ms - shot.start_ms) / 1000.0)
            max_board_cuts = 1 if (shot.primitive == PrimitiveType.SCENE_DIAGRAM and dur_s < 5.2) else (2 if dur_s < 9.0 else 3)
            queries = list(dict.fromkeys([*(shot.params.get("photo_queries") or []), *concept_qs, base_q]))[:3]
            b_photos: list[str] = []
            for pq_idx, pq in enumerate(queries):
                if len(b_photos) >= max_board_cuts:
                    break
                lp = _pick_unique_photo(
                    str(pq),
                    spoken_text=spoken_line,
                    concept_queries=concept_qs,
                    prefer_canonical=(pq_idx == 0 and bool(canonical_urls)),
                )
                if lp and lp not in b_photos:
                    b_photos.append(lp)
            if not b_photos:
                lp = _pick_unique_photo(base_q, spoken_text=spoken_line, concept_queries=concept_qs, prefer_canonical=bool(canonical_urls))
                if lp:
                    b_photos.append(lp)
            if b_photos:
                shot.params["board_photos"] = b_photos[:max_board_cuts]
                shot.params["bg_image"] = b_photos[0]
            use_video = (shot.primitive == PrimitiveType.INFOGRAPHIC_BOARD) or (not b_photos)
            _attach_cinema_backdrop(shot, base_q, allow_video=use_video, concept_queries=concept_qs, prefer_canonical=bool(canonical_urls))

        elif shot.primitive == PrimitiveType.NEWSPAPER_BRIEF:
            art_lp = _pick_unique_photo(base_q, spoken_text=spoken_line, concept_queries=concept_qs)
            if art_lp:
                shot.params["article_image"] = art_lp
                shot.params["bg_image"] = art_lp
            _attach_cinema_backdrop(shot, base_q, allow_video=True, concept_queries=concept_qs)

        elif shot.primitive == PrimitiveType.AROLL_CUTOUT_HOOK:
            # Uses creator's synced A-roll footage (`aroll_video` + `matte_frames`); never override backdrop with stock video
            continue

        elif shot.primitive == PrimitiveType.AROLL_PUNCH_HUD:
            # Attach brand-authentic media or motion B-roll for split_50_50, or clean corner photo on minimal_tag; leave full_punch pure A-roll
            lv = shot.params.get("layout_variant", "")
            if lv == "split_50_50":
                prefer_brand = bool(canonical_urls and idx <= 2)
                _attach_cinema_backdrop(
                    shot,
                    base_q,
                    allow_video=not prefer_brand,
                    concept_queries=concept_qs,
                    prefer_canonical=prefer_brand,
                    target_orientation="square",
                )
            elif lv != "full_punch" and not shot.params.get("corner_photo"):
                lp = _pick_unique_photo(base_q, spoken_text=spoken_line, concept_queries=concept_qs, prefer_canonical=False)
                if lp:
                    shot.params["corner_photo"] = lp
            continue

        else:
            # ChapterCard3D, DocumentHighlight3D, ChartOrbit3D, SpotlightStat3D, KineticQuote3D
            _attach_cinema_backdrop(shot, base_q, allow_video=True, concept_queries=concept_qs, prefer_canonical=prefer_canon)

    if images_for_depth:
        depth_map = batch_generate_depth_maps(list(dict.fromkeys(images_for_depth)), prep_dir, settings)
        for shot in scene_graph.shots:
            img_p = shot_image_map.get(shot.shot_id)
            if img_p and img_p in depth_map:
                shot.params["depth_map"] = str(depth_map[img_p])

    if images_for_cutout:
        cutout_map = batch_generate_cutouts(list(dict.fromkeys(images_for_cutout)), prep_dir)
        for shot in scene_graph.shots:
            img_p = shot_image_map.get(shot.shot_id)
            if img_p and img_p in cutout_map:
                cut_p, clean_bg_p = cutout_map[img_p]
                shot.params["subject_cutout"] = str(cut_p)
                shot.params["bg_image"] = str(clean_bg_p)

    return scene_graph
