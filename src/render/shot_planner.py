"""Audio-first timeline synchronization using exact per-beat spans, beat snapping, and topic keyword captions."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.agents.director import DirectorPlan
from src.audio.music_indexer import index_music_library
from src.core.config import AppSettings
from src.core.schema import (
    CaptionBurst,
    CaptionStyleLiteral,
    FormatType,
    MusicCue,
    PrimitiveType,
    SceneGraph,
    SceneNode,
    SfxCue,
    WordTimestamp,
)

DEFAULT_SFX_BY_PRIMITIVE: dict[PrimitiveType, str] = {
    PrimitiveType.CHAPTER_CARD: "sub_boom",
    PrimitiveType.DEPTH_PARALLAX: "camera_shutter",
    PrimitiveType.DOCUMENT_HIGHLIGHT: "paper_slap",
    PrimitiveType.CHART_ORBIT: "ticker_rise",
    PrimitiveType.MAP_FLYOVER: "whoosh_deep",
    PrimitiveType.BROLL_HUD: "ui_pop",
    PrimitiveType.KINETIC_QUOTE: "whoosh_soft",
    PrimitiveType.SPLIT_COMPARISON: "whoosh_deep",
    PrimitiveType.TIMELINE_TRACK: "air_whoosh",
    PrimitiveType.NETWORK_NODES: "data_blip",
    PrimitiveType.SPOTLIGHT_STAT: "ticker_rise",
    PrimitiveType.PHOTO_MONTAGE: "camera_shutter",
    PrimitiveType.INFOGRAPHIC_BOARD: "typewriter_click",
    PrimitiveType.NEWSPAPER_BRIEF: "page_turn",
    PrimitiveType.SCENE_DIAGRAM: "ui_pop",
    PrimitiveType.AROLL_CUTOUT_HOOK: "sub_boom",
    PrimitiveType.AROLL_PUNCH_HUD: "ticker_rise",
}

TRANSITION_SFX_PRELAP: dict[str, tuple[str, int]] = {
    "whip_pan": ("whip_whoosh", 125),
    "zoom_burst": ("zoom_swoosh", 145),
    "flash_cut": ("flash_shutter", 40),
    "slide_up": ("air_whoosh", 110),
    "iris_wipe": ("whoosh_soft", 95),
    "glitch_split": ("glitch_zap", 35),
    "cross_dissolve": ("whoosh_deep", 160),
    "j_cut": ("air_whoosh", 130),
}

_WEALTH_WORDS = {
    "profit", "profits", "money", "revenue", "margin", "margins", "cash",
    "rich", "billion", "million", "crore", "growth", "soar", "surge", "value", "scale", "turnover",
}
_CRISIS_WORDS = {
    "not", "never", "dont", "lost", "loss", "losses", "cheap", "cheaper",
    "crash", "drop", "collapse", "fell", "mistake", "problem", "trap", "fail",
    "failed", "risk", "danger", "dead", "bankrupt", "wrong", "miss",
}
_SYSTEM_WORDS = {
    "volume", "flywheel", "system", "engine", "footfall", "quantum", "speed",
    "ai", "always", "every", "secret", "model", "data", "chips", "strategy",
}


def build_tagged_narration_script(plan: DirectorPlan) -> str:
    """Assemble narration script with explicit [PAUSE:NNNms] markers between beats."""
    parts: list[str] = []
    for beat in plan.beats:
        txt = beat.narration_text.strip()
        if not txt:
            continue
        parts.append(f"{txt} [PAUSE:{beat.pause_after_ms}ms]")
    return " ".join(parts)


def _merge_whisper_tokens(words: list[WordTimestamp]) -> list[WordTimestamp]:
    """Rejoin split hyphen/punctuation tokens like ['two', '-minute'] -> ['two-minute'] before chunking."""
    merged: list[WordTimestamp] = []
    for w in words:
        tok = w.word.strip()
        if not tok:
            continue
        if merged and (tok.startswith("-") or tok in (",", ".", "!", "?", ";", ":")):
            prev = merged[-1]
            merged[-1] = WordTimestamp(
                word=f"{prev.word}{tok}",
                start_ms=prev.start_ms,
                end_ms=max(prev.end_ms, w.end_ms),
                confidence=min(prev.confidence, w.confidence),
            )
        else:
            merged.append(WordTimestamp(word=tok, start_ms=w.start_ms, end_ms=w.end_ms, confidence=w.confidence))
    return merged


def _snap_to_beat(target_ms: int, beat_grid: list[int], window_ms: int, min_ms: int, max_ms: int) -> int:
    """Snap cut timestamp to nearest musical beat within window without invading spoken words."""
    best = target_ms
    best_dist = window_ms + 1
    for b in beat_grid:
        if min_ms <= b <= max_ms:
            dist = abs(b - target_ms)
            if dist < best_dist:
                best = b
                best_dist = dist
    return best


def _semantic_word_color(clean_lower: str, raw_tok: str, mode: str, mood: str) -> str | None:
    """Assign high-contrast semantic accent color to standout content words (never stain neutral fillers)."""
    if "$" in raw_tok or "billion" in clean_lower or "million" in clean_lower or clean_lower in _WEALTH_WORDS:
        return "#059669" if mode == "light" else "#10B981"
    if "%" in raw_tok or any(ch.isdigit() for ch in clean_lower):
        return "#D97706" if mode == "light" else "#F5A623"
    if clean_lower in _CRISIS_WORDS:
        return "#DC2626" if mode == "light" else "#EF4444"
    if clean_lower in _SYSTEM_WORDS:
        return "#0284C7" if mode == "light" else "#38BDF8"
    return None


_NO_BREAK_TRAILING = {
    "the", "a", "an", "of", "for", "to", "in", "on", "at", "by", "with", "from",
    "is", "are", "was", "were", "be", "my", "our", "your", "their", "this", "that",
    "how", "why", "and", "but", "or", "most", "very", "so", "not", "part", "here",
}
_PREFERRED_BREAK_BEFORE = {
    "for", "but", "yet", "than", "so", "because", "while", "until", "when", "where", "how", "which", "and",
}


def _group_words_into_phrases(words: list[WordTimestamp], is_shorts: bool) -> list[list[WordTimestamp]]:
    """Segment aligned words by syntax, punctuation, and spoken pauses with readable dwell times."""
    if not words:
        return []
    max_words = 4 if is_shorts else 7
    max_chars = 28 if is_shorts else 52

    # 1. Split first on sentence/clause punctuation or >= 135ms spoken pauses
    clauses: list[list[WordTimestamp]] = [[words[0]]]
    for w in words[1:]:
        prev = clauses[-1][-1]
        gap = w.start_ms - prev.end_ms
        has_punct = prev.word.strip().endswith((".", ",", "!", "?", ";", ":", "—", "-"))
        if has_punct or (gap >= 135 and len(clauses[-1]) >= 2):
            clauses.append([w])
        else:
            clauses[-1].append(w)

    # 2. Sub-chunk each clause with lookahead balance (prefer 2+2 or balanced 3-4 word phrases)
    phrases: list[list[WordTimestamp]] = []
    for clause in clauses:
        i = 0
        n = len(clause)
        while i < n:
            rem = n - i
            if rem <= max_words:
                txt = " ".join(x.word for x in clause[i:])
                if len(txt) <= max_chars + 6 or rem <= 2:
                    phrases.append(clause[i:])
                    break

            # Balance 5-word clause into 3+2 instead of 4+1 orphan
            if is_shorts and rem == 5:
                phrases.append(clause[i : i + 3])
                phrases.append(clause[i + 3 :])
                break

            take = min(max_words, rem)
            if take >= 3:
                last_clean = re.sub(r"[^a-z]", "", clause[i + take - 1].word.lower())
                next_clean = re.sub(r"[^a-z]", "", clause[i + take].word.lower()) if (i + take) < n else ""
                prev_clean = re.sub(r"[^a-z]", "", clause[i + take - 2].word.lower())
                if last_clean in _NO_BREAK_TRAILING and prev_clean not in _NO_BREAK_TRAILING and (rem - (take - 1)) >= 2:
                    take -= 1
                elif last_clean in _NO_BREAK_TRAILING and (i + take) < n and (rem - take) >= 2 and len(" ".join(x.word for x in clause[i : i + take + 1])) <= max_chars + 4:
                    take += 1
                elif next_clean in _PREFERRED_BREAK_BEFORE:
                    pass
                elif last_clean in _PREFERRED_BREAK_BEFORE and (rem - (take - 1)) >= 2:
                    take -= 1

            while take > 2 and len(" ".join(x.word for x in clause[i : i + take])) > max_chars:
                take -= 1

            phrases.append(clause[i : i + take])
            i += take

    # 3. Merge accidental 1-word tails OR rapid micro-flashes (< 780ms) if neighbor stays compact
    merged_out: list[list[WordTimestamp]] = []
    for ph in phrases:
        ph_dur = ph[-1].end_ms - ph[0].start_ms
        if (
            merged_out
            and not merged_out[-1][-1].word.strip().endswith((".", "!", "?"))
            and (len(ph) == 1 or ph_dur < 780)
            and len(merged_out[-1]) + len(ph) <= max_words + 1
            and len(" ".join(x.word for x in [*merged_out[-1], *ph])) <= max_chars + 10
        ):
            merged_out[-1].extend(ph)
        else:
            merged_out.append(ph)
    return merged_out


def _build_captions_for_span(
    words: list[WordTimestamp],
    is_shorts: bool,
    topic_keywords: list[str] | None = None,
    mode: str = "dark",
    mood: str = "momentum",
    hero_style: CaptionStyleLiteral | None = None,
) -> list[CaptionBurst]:
    """Group word timestamps into phrase-aware bursts with 1 cohesive hero style & semantic keyword color accents."""
    merged = _merge_whisper_tokens(words)
    if not merged:
        return []
    kw_set = {k.lower() for k in (topic_keywords or []) if len(k) >= 3}
    default_hero: CaptionStyleLiteral = hero_style or ("marker_sweep" if mode == "light" else "pill_pop")
    phrases = _group_words_into_phrases(merged, is_shorts=is_shorts)
    bursts: list[CaptionBurst] = []

    for grp in phrases:
        text = " ".join(w.word for w in grp).strip()
        if not text:
            continue
        start_ms = grp[0].start_ms
        end_ms = max(start_ms + 180, grp[-1].end_ms)

        hot: list[str] = []
        word_colors: dict[str, str] = {}
        has_crisis = False
        for tok in text.split():
            clean = re.sub(r"[^A-Za-z0-9$%-]", "", tok)
            cl = re.sub(r"[^a-z0-9]", "", tok.lower())
            if cl in _CRISIS_WORDS:
                has_crisis = True
            sem_col = _semantic_word_color(cl, tok, mode, mood)
            if sem_col:
                word_colors[cl] = sem_col
                hot.append(clean)
            elif any(ch.isdigit() for ch in clean) or "$" in tok or "%" in tok:
                hot.append(clean)
            elif cl in kw_set or any(kw in cl for kw in kw_set if len(kw) >= 5):
                hot.append(clean)

        if not hot:
            longest = max(text.split(), key=lambda t: len(re.sub(r"[^A-Za-z0-9]", "", t)))
            hot.append(re.sub(r"[^A-Za-z0-9$%-]", "", longest))

        icon = None
        lower = text.lower()
        if "$" in text or "billion" in lower or "million" in lower or any(w in lower for w in ("profit", "money", "revenue")):
            icon = "dollar"
        elif any(k in lower for k in ("crash", "loss", "drop", "collapse", "fell", "stress", "never")):
            icon = "trend_down"
        elif any(k in lower for k in ("soar", "surge", "peak", "growth", "quantum", "speed", "scale")):
            icon = "trend_up"

        # Single coherent hero caption system across the edit; crisis_shake triggers only on sharp contrast/risk moments
        cap_style: CaptionStyleLiteral = "crisis_shake" if (mood == "crisis" and has_crisis) else default_hero
        max_hl = 1 if is_shorts and len(grp) <= 2 else 2
        bursts.append(
            CaptionBurst(
                text=text[:96],
                start_ms=start_ms,
                end_ms=end_ms,
                highlight_words=list(dict.fromkeys(hot))[:max_hl],
                icon_name=icon,
                word_spans=grp,
                style=cap_style,
                word_colors=word_colors,
            )
        )
    return bursts


def build_synced_scene_graph(
    job_id: str,
    plan: DirectorPlan,
    words: list[WordTimestamp],
    total_audio_ms: int,
    settings: AppSettings,
    fmt: FormatType = FormatType.LONG_FORM,
    beat_spans: list[tuple[int, int]] | None = None,
    topic_keywords: list[str] | None = None,
) -> SceneGraph:
    """Lock each SceneNode strictly to its spoken beat span and snap cut edges cleanly to music beats."""
    music_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.music_dir)
    catalog_path = music_dir / "catalog.json"
    tracks = json.loads(catalog_path.read_text(encoding="utf-8")) if catalog_path.exists() else index_music_library(music_dir)

    desired_mood = str(settings.theme.audio_overrides.get("music_mood", "")).strip().lower()
    chosen_track = next((t for t in tracks if t.get("mood") == desired_mood), None) if desired_mood else None
    if desired_mood and not chosen_track:
        tracks = index_music_library(music_dir)
        chosen_track = next((t for t in tracks if t.get("mood") == desired_mood), None)
    if not chosen_track and tracks:
        chosen_track = tracks[0]

    beat_grid: list[int] = []
    if chosen_track:
        raw_beats = chosen_track.get("beat_times_ms") or []
        dur = max(1, int(chosen_track.get("duration_ms") or 32000))
        rep = 0
        while rep * dur <= total_audio_ms + dur and raw_beats:
            for b in raw_beats:
                ts = rep * dur + int(b)
                if ts <= total_audio_ms:
                    beat_grid.append(ts)
            rep += 1

    target_cfg = settings.pipeline.render.shorts if fmt == FormatType.SHORTS else settings.pipeline.render.long_form
    is_shorts = fmt == FormatType.SHORTS
    beat_window = int(settings.audio.music.get("beat_snap_window_ms", 180))
    sfx_override_map: dict[str, str] = dict(settings.theme.audio_overrides.get("sfx_map", {}))

    shots: list[SceneNode] = []
    prev_end_ms = 0

    for idx, beat in enumerate(plan.beats):
        is_last = idx == len(plan.beats) - 1
        if beat_spans and idx < len(beat_spans):
            span_start, span_end = beat_spans[idx]
            start_ms = prev_end_ms
            # Find words whose midpoints belong to this exact spoken beat
            beat_words = [
                w for w in words
                if span_start - 40 <= ((w.start_ms + w.end_ms) // 2) <= span_end + 40
            ]
            if is_last:
                end_ms = max(start_ms + 1200, total_audio_ms)
            else:
                last_word_end = beat_words[-1].end_ms if beat_words else span_end - 120
                next_span_start = beat_spans[idx + 1][0] if idx + 1 < len(beat_spans) else span_end
                end_ms = _snap_to_beat(
                    span_end,
                    beat_grid,
                    beat_window,
                    min_ms=max(start_ms + 1100, last_word_end + 25),
                    max_ms=max(start_ms + 1150, next_span_start + 80),
                )
        else:
            # Fallback if beat_spans unavailable (e.g., legacy job cache)
            start_ms = prev_end_ms
            per_beat_ms = max(1500, total_audio_ms // max(1, len(plan.beats)))
            end_ms = total_audio_ms if is_last else start_ms + per_beat_ms
            beat_words = [w for w in words if start_ms <= ((w.start_ms + w.end_ms) // 2) < end_ms]

        end_ms = max(start_ms + 1100, end_ms)

        sfx_name = sfx_override_map.get(beat.primitive.value) or DEFAULT_SFX_BY_PRIMITIVE.get(beat.primitive, "whoosh_soft")
        sfx_gain = -11.5 if settings.theme.mode == "light" else -8.5
        sfx_list: list[SfxCue] = []

        # 1. Pre-lapped transition swoosh/shutter peaking cleanly at cut boundary
        if idx > 0 and beat.transition_in in TRANSITION_SFX_PRELAP:
            tr_sfx, prelap = TRANSITION_SFX_PRELAP[beat.transition_in]
            sfx_list.append(SfxCue(name=tr_sfx, at_ms=max(0, start_ms - prelap), gain_db=sfx_gain - 1.0))

        # 2. Tension riser swelling right into major crisis or payoff turns
        if idx > 0 and start_ms >= 1400 and (beat.mood == "crisis" or is_last):
            sfx_list.append(SfxCue(name="riser_short", at_ms=max(0, start_ms - 520), gain_db=sfx_gain - 3.0))

        # 3. Primary visual primitive accent synced to HUD entrance (avoid double-boom on transitions)
        if not (beat.transition_in == "whip_pan" and sfx_name == "whoosh_deep"):
            sfx_list.append(SfxCue(name=sfx_name, at_ms=start_ms + 70, gain_db=sfx_gain))

        if beat.primitive in (PrimitiveType.DOCUMENT_HIGHLIGHT, PrimitiveType.NEWSPAPER_BRIEF, PrimitiveType.SCENE_DIAGRAM):
            hl_sfx = "pencil_underline" if settings.theme.mode == "light" else ("marker_swipe" if beat.primitive != PrimitiveType.SCENE_DIAGRAM else "marimba_pop")
            sfx_list.append(SfxCue(name=hl_sfx, at_ms=start_ms + 480, gain_db=sfx_gain - 2.0))

        # 4. Exact Whisper word-timestamped SFX (financial cash chime / crisis hit / caption pop)
        anchor_word = (getattr(beat, "sfx_word", None) or "").strip().lower()
        accent_sfx = getattr(beat, "sfx_name", None) or ("sub_drop" if beat.mood == "crisis" else "clock_tick")
        if anchor_word and beat_words:
            clean_anchor = re.sub(r"[^a-z0-9]", "", anchor_word)
            match_w = next(
                (w for w in beat_words if clean_anchor and clean_anchor in re.sub(r"[^a-z0-9]", "", w.word.lower())),
                None,
            )
            if match_w and match_w.start_ms > start_ms + 220:
                sfx_list.append(SfxCue(name=accent_sfx, at_ms=match_w.start_ms, gain_db=sfx_gain - 1.5))

        hero_cap_style: CaptionStyleLiteral = (
            "marker_sweep"
            if settings.theme.mode == "light"
            else ("kinetic_lift" if settings.theme.name == "cyber_hud" else "pill_pop")
        )
        captions = (
            _build_captions_for_span(
                beat_words,
                is_shorts=is_shorts,
                topic_keywords=topic_keywords,
                mode=settings.theme.mode,
                mood=beat.mood,
                hero_style=hero_cap_style,
            )
            if beat.primitive not in (PrimitiveType.CHAPTER_CARD, PrimitiveType.KINETIC_QUOTE)
            else []
        )
        # Strictly clamp caption intervals inside this shot's [start_ms, end_ms] bounds
        clamped_captions: list[CaptionBurst] = []
        word_sfx_added = False
        for cap in captions:
            c_start = max(start_ms + 20, cap.start_ms)
            c_end = min(end_ms - 20, cap.end_ms)
            if c_end > c_start + 80:
                clamped_captions.append(cap.model_copy(update={"start_ms": c_start, "end_ms": c_end}))
                # Add a delicate micro chime/tick synced to the standout highlight word of the burst
                if not word_sfx_added and cap.word_spans and cap.highlight_words:
                    hl_clean = re.sub(r"[^a-z0-9]", "", cap.highlight_words[0].lower())
                    hit_w = next((ws for ws in cap.word_spans if hl_clean and hl_clean in re.sub(r"[^a-z0-9]", "", ws.word.lower())), None)
                    if hit_w and hit_w.start_ms > start_ms + 320:
                        if any(k in hl_clean for k in _WEALTH_WORDS) or "$" in hit_w.word or "%" in hit_w.word:
                            w_sfx = "cash_chime"
                        elif hl_clean in _CRISIS_WORDS:
                            w_sfx = "glitch_zap" if beat.mood == "crisis" else "caption_tick"
                        else:
                            w_sfx = "caption_tick"
                        sfx_list.append(SfxCue(name=w_sfx, at_ms=hit_w.start_ms, gain_db=sfx_gain - 4.5))
                        word_sfx_added = True
        captions = clamped_captions

        shots.append(
            SceneNode(
                shot_id=beat.beat_id,
                primitive=beat.primitive,
                start_ms=start_ms,
                end_ms=end_ms,
                camera=beat.camera,
                transition_in=beat.transition_in,
                accent_color=beat.accent_color,
                params=dict(beat.params),
                captions=captions,
                sfx=sfx_list,
                narration_text=beat.narration_text,
                asset_query=beat.asset_query,
                sfx_word=getattr(beat, "sfx_word", None),
                speech_speed=getattr(beat, "speech_speed", 1.0),
                visual_signature=getattr(beat, "visual_signature", None),
            )
        )
        prev_end_ms = end_ms

    # Pair each shot's outgoing exit motion with the next shot's incoming transition for seamless cut seams
    for i in range(len(shots) - 1):
        shots[i].params["transition_out"] = shots[i + 1].transition_in

    # Build multi-act music_cues aligned to mood transitions (while keeping warm_essay cohesive)
    act_mood_tracks: dict[str, list[str]] = {
        "mystery": ["noir_ambient", "crisis", "dark"],
        "momentum": ["cyber_synth", "momentum", "warm_lofi"],
        "crisis": ["crisis", "noir_ambient", "dark"],
        "resolution": ["warm_lofi", "ambient"],
    }

    def _pick_track_for_mood(m: str) -> str | None:
        if desired_mood == "warm_lofi":
            return chosen_track["path"] if chosen_track else None
        prefs = act_mood_tracks.get(m, [desired_mood])
        for pref in prefs:
            hit = next((t for t in tracks if pref in str(t.get("mood", "")).lower() or pref in str(t.get("path", "")).lower()), None)
            if hit:
                return hit["path"]
        return chosen_track["path"] if chosen_track else None

    music_cues: list[MusicCue] = []
    if plan.beats and shots:
        cur_mood = plan.beats[0].mood
        cur_start = 0
        for b_idx, beat in enumerate(plan.beats):
            if beat.mood != cur_mood and shots[b_idx].start_ms > cur_start + 1500:
                music_cues.append(
                    MusicCue(
                        mood=cur_mood,
                        start_ms=cur_start,
                        end_ms=shots[b_idx].start_ms,
                        track_path=_pick_track_for_mood(cur_mood),
                    )
                )
                cur_mood = beat.mood
                cur_start = shots[b_idx].start_ms
        music_cues.append(
            MusicCue(
                mood=cur_mood,
                start_ms=cur_start,
                end_ms=prev_end_ms,
                track_path=_pick_track_for_mood(cur_mood),
            )
        )

    return SceneGraph(
        job_id=job_id,
        title=plan.title,
        format=fmt,
        fps=settings.pipeline.render.fps,
        width=target_cfg.render_width,
        height=target_cfg.render_height,
        theme=settings.theme.name,
        shots=shots,
        music_cues=music_cues,
    )
