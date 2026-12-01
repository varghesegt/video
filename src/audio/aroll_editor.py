"""Talking-Head A-Roll Editor: silence/retake removal, vocal polish, face framing, rembg matte hooks, and B-roll weaving."""

from __future__ import annotations

import json
import os
import re
import subprocess
import textwrap
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from src.agents.broll_scout import populate_scene_graph_assets
from src.agents.director import DirectorPlan, StoryBeat, _enforce_visual_diversity
from src.agents.hook_scorer import rank_hooks
from src.agents.llm_client import FreeLLMRouter
from src.agents.researcher import ResearchDossier, research_topic
from src.audio.aligner import align_audio_words
from src.audio.sound_mixer import mix_soundscape
from src.core.config import AppSettings
from src.core.schema import CameraPreset, FormatType, PrimitiveType, SceneGraph, WordTimestamp
from src.core.vram_guard import gpu_stage
from src.media.visual_matcher import synthesize_broll_queries
from src.render.shot_planner import build_synced_scene_graph
from src.render.shot_runner import export_final_deliverables, render_scene_graph_shots


class CutInterval(BaseModel):
    start_ms: int
    end_ms: int
    text: str = ""
    had_stumble_cut: bool = False


def probe_video_info(video_path: Path) -> dict[str, Any]:
    """Return width, height, fps, duration_ms, and stream start_time offsets of a local video clip."""
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,width,height,r_frame_rate,start_time",
            "-of",
            "json",
            str(video_path),
        ],
        text=True,
    )
    info = json.loads(out)
    dur_s = float(info.get("format", {}).get("duration") or 0.0)
    v_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    a_stream = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), {})
    fps_raw = str(v_stream.get("r_frame_rate") or "30/1")
    num, _, den = fps_raw.partition("/")
    fps = float(num) / max(1.0, float(den or 1.0))
    return {
        "width": int(v_stream.get("width") or 1080),
        "height": int(v_stream.get("height") or 1920),
        "fps": fps,
        "duration_ms": int(round(dur_s * 1000)),
        "video_start_time": float(v_stream.get("start_time") or 0.0),
        "audio_start_time": float(a_stream.get("start_time") or 0.0),
        "has_audio": bool(a_stream),
    }


def _audio_pts_sync_filter(video_start_s: float, audio_start_s: float) -> str:
    """Return FFmpeg audio filter locking raw audio PTS to video frame 0 (t=0.000s)."""
    delta_ms = (audio_start_s - video_start_s) * 1000.0
    base = "asetpts=PTS-STARTPTS,aformat=sample_rates=48000:channel_layouts=mono"
    if delta_ms > 0.5:
        return f"{base},adelay={delta_ms:.3f}:all=1"
    if delta_ms < -0.5:
        return f"asetpts=PTS-STARTPTS,atrim=start={(-delta_ms) / 1000.0:.6f},{base}"
    return base


def _extract_synced_raw_wav(raw_video: Path, raw_wav: Path, info: dict[str, Any] | None = None) -> None:
    """Extract 48kHz mono PCM WAV strictly phase-locked to video stream start_time."""
    meta = info or probe_video_info(raw_video)
    af = _audio_pts_sync_filter(meta.get("video_start_time", 0.0), meta.get("audio_start_time", 0.0))
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(raw_video), "-vn",
            "-af", af,
            "-acodec", "pcm_s16le", "-ar", "48000", "-ac", "1",
            str(raw_wav),
        ],
        check=True,
    )


def _norm_tok(w: str) -> str:
    return re.sub(r"[^a-z0-9]", "", w.lower())


def plan_clean_speech_intervals(
    words: list[WordTimestamp],
    total_duration_ms: int,
    max_gap_ms: int = 320,
    pad_ms: int = 165,
) -> tuple[list[CutInterval], list[int]]:
    """Trim dead air, breaths, and stumbled false starts cleanly while keeping natural cadence.

    Returns (intervals, splice_indices) where splice_indices marks intervals preceded by a retake removal.
    """
    if not words:
        return [CutInterval(start_ms=0, end_ms=max(1000, total_duration_ms))], []

    # 1. Group words into gap-delimited phrases (pause >= 190ms opens a new phrase group)
    phrases: list[list[WordTimestamp]] = [[words[0]]]
    for w in words[1:]:
        gap = w.start_ms - phrases[-1][-1].end_ms
        if gap >= 190:
            phrases.append([w])
        else:
            phrases[-1].append(w)

    # 2. Detect false-start / retake overlaps (e.g. "Low prices are actually part of their DMart" -> "actually part of how...")
    cleaned_phrases: list[list[WordTimestamp]] = []
    splice_after_idxs: set[int] = set()
    i = 0
    while i < len(phrases):
        cur = phrases[i]
        if i + 1 < len(phrases):
            nxt = phrases[i + 1]
            cur_toks = [_norm_tok(w.word) for w in cur]
            nxt_toks = [_norm_tok(w.word) for w in nxt]
            nxt_head = nxt_toks[:3]
            matched_pos: int | None = None
            if len(nxt_head) >= 2:
                # Search inside cur for a 2-word trigram/bigram repeated at the start of nxt
                for j in range(len(cur_toks) - 1):
                    if cur_toks[j : j + 2] == nxt_head[:2]:
                        matched_pos = j
                        break
            # Also drop standalone filler fragment ("DMart," / "uh") if 1 word between repeated phrases
            if matched_pos is None and i + 2 < len(phrases) and len(cur) <= 2:
                # Handled by trimming previous phrase tail below when bridging via i+2
                pass

            if matched_pos is not None:
                if matched_pos == 0:
                    # Whole phrase cur was a botched false start of nxt -> drop cur cleanly
                    splice_after_idxs.add(len(cleaned_phrases))
                    i += 1
                    continue
                else:
                    # Keep clean prefix before stumble, drop stumbled suffix + bridge straight to nxt
                    cur = cur[:matched_pos]
                    splice_after_idxs.add(len(cleaned_phrases) + 1)

            # Check single-word filler/stumble island inside i+1 before clean recovery in i+2
            elif i + 2 < len(phrases) and len(nxt) <= 2:
                nxt2_toks = [_norm_tok(w.word) for w in phrases[i + 2]]
                nxt2_head = nxt2_toks[:2]
                for j in range(len(cur_toks) - 1):
                    if len(nxt2_head) >= 2 and cur_toks[j : j + 2] == nxt2_head:
                        cur = cur[:j]
                        cleaned_phrases.append(cur)
                        splice_after_idxs.add(len(cleaned_phrases))
                        i += 2  # skip stumble island nxt completely!
                        break
                else:
                    cleaned_phrases.append(cur)
                    i += 1
                continue

        if cur:
            cleaned_phrases.append(cur)
        i += 1

    # 3. Convert phrases into millisecond cut intervals, collapsing long silences
    intervals: list[CutInterval] = []
    splice_list: list[int] = []
    for idx, ph in enumerate(cleaned_phrases):
        s_ms = max(0, ph[0].start_ms - pad_ms)
        e_ms = min(total_duration_ms, ph[-1].end_ms + (180 if idx == len(cleaned_phrases) - 1 else pad_ms))
        if intervals and s_ms - intervals[-1].end_ms <= max_gap_ms and idx not in splice_after_idxs:
            # Keep natural small pause intact without forcing a splice cut
            intervals[-1].end_ms = e_ms
            intervals[-1].text = f"{intervals[-1].text} {' '.join(w.word for w in ph)}".strip()
        else:
            had_splice = idx in splice_after_idxs
            if had_splice:
                splice_list.append(len(intervals))
            intervals.append(
                CutInterval(
                    start_ms=s_ms,
                    end_ms=max(s_ms + 250, e_ms),
                    text=" ".join(w.word for w in ph),
                    had_stumble_cut=had_splice,
                )
            )

    return intervals, splice_list


def detect_face_center(video_path: Path) -> tuple[float, float]:
    """Detect speaker face center (x_frac, y_frac) on sample frames using OpenCV Haar cascade."""
    try:
        import cv2

        cap = cv2.VideoCapture(str(video_path))
        total_f = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        sample_idxs = [max(0, int(total_f * f)) for f in (0.15, 0.45, 0.75)]
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        xs: list[float] = []
        ys: list[float] = []
        for idx in sample_idxs:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            h, w = frame.shape[:2]
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(int(w * 0.14), int(w * 0.14)))
            if len(faces) > 0:
                fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
                xs.append((fx + fw * 0.5) / max(1, w))
                ys.append((fy + fh * 0.5) / max(1, h))
        cap.release()
        if xs and ys:
            return round(sum(xs) / len(xs), 3), round(sum(ys) / len(ys), 3)
    except Exception:
        pass
    return 0.5, 0.42


def build_tight_aroll_master(
    src_video: Path,
    intervals: list[CutInterval],
    out_video: Path,
    out_wav: Path,
    target_w: int = 1080,
    target_h: int = 1920,
    fps: int = 60,
) -> list[tuple[int, int, str, bool]]:
    """Cut raw clip to tightened speech intervals with container PTS alignment & 0ms sample-locked A/V."""
    out_video.parent.mkdir(parents=True, exist_ok=True)
    src_info = probe_video_info(src_video)
    a_sync = _audio_pts_sync_filter(src_info.get("video_start_time", 0.0), src_info.get("audio_start_time", 0.0))

    # Normalize video FIRST onto exact CFR frame grid (eliminating VFR/HEVC start-offset drift)
    filters: list[str] = [
        f"[0:v]setpts=PTS-STARTPTS,fps={fps},"
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={target_w}:{target_h},unsharp=5:5:0.40:3:3:0.0,format=yuv420p[v_base]",
        f"[0:a]{a_sync}[a_base]",
    ]

    n_segs = len(intervals)
    if n_segs > 1:
        filters.append(f"[v_base]split={n_segs}" + "".join(f"[vin{i}]" for i in range(n_segs)))
        filters.append(f"[a_base]asplit={n_segs}" + "".join(f"[ain{i}]" for i in range(n_segs)))

    v_out_lbls: list[str] = []
    a_out_lbls: list[str] = []
    spans: list[tuple[int, int, str, bool]] = []
    cum_frames = 0

    for i, seg in enumerate(intervals):
        s_frame = max(0, round((seg.start_ms / 1000.0) * fps))
        e_frame = max(s_frame + max(1, round(0.25 * fps)), round((seg.end_ms / 1000.0) * fps))
        n_frames = e_frame - s_frame
        s_sec = s_frame / fps
        dur_sec = n_frames / fps

        vin = f"[vin{i}]" if n_segs > 1 else "[v_base]"
        ain = f"[ain{i}]" if n_segs > 1 else "[a_base]"
        vout = f"[v{i}]"
        aout = f"[a{i}]"
        filters.append(f"{vin}trim=start={s_sec:.6f}:duration={dur_sec:.6f},setpts=PTS-STARTPTS{vout}")

        # 5ms edge micro-fades remove jump-cut clicks without shortening audio vs video (0ms cumulative drift)
        fade_out_st = max(0.0, dur_sec - 0.005)
        filters.append(
            f"{ain}atrim=start={s_sec:.6f}:duration={dur_sec:.6f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:st=0:d=0.005,afade=t=out:st={fade_out_st:.6f}:d=0.005,"
            f"apad,atrim=duration={dur_sec:.6f}{aout}"
        )
        v_out_lbls.append(vout)
        a_out_lbls.append(aout)
        start_cur_ms = round((cum_frames * 1000.0) / fps)
        cum_frames += n_frames
        end_cur_ms = round((cum_frames * 1000.0) / fps)
        spans.append((start_cur_ms, end_cur_ms, seg.text, seg.had_stumble_cut))

    if n_segs > 1:
        filters.append("".join(v_out_lbls) + f"concat=n={n_segs}:v=1:a=0,format=yuv420p[vout]")
        filters.append("".join(a_out_lbls) + f"concat=n={n_segs}:v=0:a=1[a_joined]")
    else:
        filters.append(f"{v_out_lbls[0]}format=yuv420p[vout]")
        filters.append(f"{a_out_lbls[0]}acopy[a_joined]")

    # Single unified broadcast vocal chain across joined audio (never resets compressor/denoise mid-sentence)
    filters.append(
        "[a_joined]highpass=f=82,afftdn=nf=-26:tn=1,"
        "equalizer=f=240:t=q:w=1.2:g=-2.8,"
        "equalizer=f=3400:t=q:w=1.3:g=2.8,"
        "equalizer=f=8500:t=q:w=1.0:g=1.8,"
        "acompressor=threshold=-20dB:ratio=2.8:attack=8:release=120[aout]"
    )

    tmp_mov = out_video.with_suffix(".mov")
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src_video),
            "-filter_complex", ";".join(filters),
            "-map", "[vout]", "-map", "[aout]",
            "-r", str(fps), "-c:v", "h264_nvenc", "-cq", "14", "-preset", "p5", "-g", "15",
            "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "1",
            str(tmp_mov),
        ],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp_mov), "-vn", str(out_wav)],
        check=True,
    )
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(tmp_mov), "-c:v", "copy", "-an", "-movflags", "+faststart", str(out_video)],
        check=True,
    )
    tmp_mov.unlink(missing_ok=True)
    return spans


def _smooth_alpha_sequence(alphas: list[Any], blend: float = 0.28) -> list[Any]:
    """Temporal EMA smoothing across alpha masks to eliminate hair/edge flicker between frames."""
    if len(alphas) <= 1:
        return alphas
    import numpy as np

    smoothed: list[Any] = []
    prev_f = alphas[0].astype(np.float32)
    smoothed.append(alphas[0])
    w_curr = 1.0 - blend
    for arr in alphas[1:]:
        curr_f = arr.astype(np.float32)
        prev_f = w_curr * curr_f + blend * prev_f
        smoothed.append(np.clip(np.rint(prev_f), 0, 255).astype(np.uint8))
    return smoothed


def generate_aroll_matte_frames(clip_mp4: Path, out_dir: Path, max_frames: int = 600) -> list[str]:
    """Extract ALL temporal-smoothed GPU foreground person PNG mattes covering full beat duration + tail."""
    out_dir.mkdir(parents=True, exist_ok=True)
    clip_info = probe_video_info(clip_mp4)
    clip_fps = float(clip_info.get("fps") or 30.0)
    expected_frames = min(max_frames, max(1, round((clip_info.get("duration_ms", 0) / 1000.0) * clip_fps)))
    meta_file = out_dir / "matte_meta.json"
    existing = sorted(out_dir.glob("matte_*.png"))
    if existing and meta_file.exists():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if abs(float(meta.get("fps", 0)) - clip_fps) < 0.1 and len(existing) >= max(1, expected_frames - 2):
                return [str(p.resolve()) for p in existing]
        except Exception:
            pass
    for old_p in existing:
        old_p.unlink(missing_ok=True)

    import cv2
    import numpy as np
    from PIL import Image

    cap = cv2.VideoCapture(str(clip_mp4))
    raw_frames: list[Any] = []
    while len(raw_frames) < max_frames:
        ok, bgr = cap.read()
        if not ok or bgr is None:
            break
        raw_frames.append(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
    cap.release()
    if not raw_frames:
        return []

    saved: list[str] = []
    with gpu_stage("rembg_aroll_hook"):
        from rembg import new_session, remove

        u2net_home = Path(os.environ.get("U2NET_HOME") or (Path.home() / ".u2net"))
        offline_only = os.environ.get("HF_HUB_OFFLINE", "").strip() == "1"
        candidates = ("isnet-general-use", "birefnet-portrait", "u2net")
        session = None
        for model_name in candidates:
            if offline_only and not (u2net_home / f"{model_name}.onnx").exists():
                continue
            try:
                session = new_session(model_name)
                break
            except Exception:
                continue
        if session is None:
            session = new_session("u2net")

        kernel = np.ones((3, 3), np.uint8)
        cuts_rgba: list[Any] = []
        raw_alphas: list[Any] = []
        for rgb in raw_frames:
            h, w = rgb.shape[:2]
            target_w = min(840, w)
            small = Image.fromarray(rgb).resize((target_w, int(target_w * h / max(1, w))), Image.Resampling.LANCZOS)
            cut = np.array(remove(small, session=session), dtype=np.uint8)
            alpha = cv2.erode(cut[:, :, 3], kernel, iterations=1)
            alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
            cuts_rgba.append(cut)
            raw_alphas.append(alpha)

        smooth_alphas = _smooth_alpha_sequence(raw_alphas, blend=0.28)
        for i, (cut, alpha) in enumerate(zip(cuts_rgba, smooth_alphas)):
            cut[:, :, 3] = alpha
            out_p = out_dir / f"matte_{i:04d}.png"
            Image.fromarray(cut, mode="RGBA").save(out_p, format="PNG")
            saved.append(str(out_p.resolve()))
        meta_file.write_text(json.dumps({"fps": round(clip_fps, 4), "count": len(saved)}, indent=2), encoding="utf-8")
        del session
    return saved


def _split_words_into_visual_beats(
    words: list[WordTimestamp],
    total_ms: int,
    raw_splice_times_ms: list[int],
    max_beat_ms: int = 3900,
    min_beat_ms: int = 2500,
    fallback_topic: str = "Key story breakdown.",
) -> list[tuple[int, int, str, bool]]:
    """Split tightened speech into breathable 2.5-4.0s complete-thought visual beats so viewers can absorb B-roll."""
    if not words:
        return [(0, max(2000, total_ms), fallback_topic.strip() or "Key story breakdown.", False)]

    beats: list[tuple[int, int, str, bool]] = []
    cur_words: list[WordTimestamp] = []
    cur_start = 0

    for idx, w in enumerate(words):
        cur_words.append(w)
        dur = w.end_ms - cur_start
        raw_w = w.word.strip()
        at_sent_end = raw_w.endswith((".", "!", "?"))
        at_clause_punct = raw_w.endswith((",", ";", ":", "—"))
        near_splice = any(abs(w.start_ms - sp) < 350 for sp in raw_splice_times_ms)
        is_last = idx == len(words) - 1

        # Avoid slicing 1-3 words right before a natural sentence period unless approaching max hold
        sent_end_soon = False
        if not at_sent_end:
            for look_j in range(idx + 1, min(len(words), idx + 5)):
                if words[look_j].end_ms - w.end_ms > 1350:
                    break
                if words[look_j].word.strip().endswith((".", "!", "?")) and (words[look_j].end_ms - cur_start) <= max_beat_ms + 500:
                    sent_end_soon = True
                    break

        clean_cut_sent = at_sent_end and dur >= (min_beat_ms - 150)
        clean_cut_clause = at_clause_punct and dur >= (min_beat_ms + 150) and not sent_end_soon
        clean_cut_max = dur >= max_beat_ms and not sent_end_soon
        clean_cut_splice = near_splice and dur >= (min_beat_ms - 350)

        should_cut = is_last or clean_cut_sent or clean_cut_clause or clean_cut_max or clean_cut_splice
        if should_cut:
            end_ms = total_ms if is_last else min(total_ms, w.end_ms + 90)
            has_splice = any(cur_start - 150 <= sp <= end_ms + 150 for sp in raw_splice_times_ms)
            beats.append((cur_start, end_ms, " ".join(cw.word for cw in cur_words), has_splice))
            cur_words = []
            cur_start = end_ms

    return beats


_AR_STOPWORDS = {
    "about", "actually", "almost", "always", "because", "before", "behind", "between", "could",
    "dont", "don't", "else", "every", "everyone", "famous", "first", "here", "inside", "just",
    "makes", "making", "more", "most", "other", "part", "people", "really", "selling", "should",
    "since", "something", "still", "than", "their", "there", "these", "thing", "things", "think",
    "those", "through", "understand", "until", "what", "where", "which", "while", "would",
}


class _ARollBeatDirective(BaseModel):
    visual_query: str = ""
    hook_kicker: str = ""
    headline: str = ""
    sub_badge: str = ""
    diagram_title: str = ""
    diagram_stages: list[str] = Field(default_factory=list)


class _ARollStoryboardLLM(BaseModel):
    hook_subject: str
    hook_kicker: str
    hook_sub_badge: str
    beat_directives: list[_ARollBeatDirective] = Field(default_factory=list)


def _extract_meaningful_nouns(text: str, title: str = "", limit: int = 6) -> list[str]:
    found: list[str] = []
    for tok in re.findall(r"[A-Za-z0-9%$'-]{3,}", f"{text} {title}"):
        clean = tok.strip("'-")
        low = clean.lower()
        if low in _AR_STOPWORDS or len(low) < 4:
            continue
        if clean not in found:
            found.append(clean)
        if len(found) >= limit:
            break
    return found


def _ensure_four_act_beats(
    beats: list[tuple[int, int, str, bool]],
    words: list[WordTimestamp],
    total_ms: int,
    raw_splice_times_ms: list[int],
) -> list[tuple[int, int, str, bool]]:
    """Preserve the signature 4-Act creator arc (Hook -> 50/50 Split -> Mechanism/B-Roll -> Payoff) on >=9s clips."""
    if len(beats) != 3 or not words or total_ms < 8800:
        return beats

    # Prefer splitting a long (>=3.7s) final beat so Beat 4 returns to speaker; otherwise split the longest beat
    if (beats[-1][1] - beats[-1][0]) >= 3700:
        target_idx = len(beats) - 1
    else:
        target_idx = max(range(len(beats)), key=lambda k: beats[k][1] - beats[k][0])

    b_start, b_end, _b_text, _b_splice = beats[target_idx]
    if (b_end - b_start) < 3700:
        return beats

    seg_words = [w for w in words if (b_start - 40) <= ((w.start_ms + w.end_ms) // 2) <= (b_end + 40)]
    if len(seg_words) < 6:
        return beats

    best_split_idx: int | None = None
    best_dist = 999999
    target_mid = b_start + int((b_end - b_start) * 0.48)
    no_split_after = {"the", "a", "an", "of", "for", "to", "in", "on", "at", "by", "with", "how", "and", "or", "is", "are"}
    for i in range(2, len(seg_words) - 2):
        split_ms = seg_words[i].end_ms + 40
        dur1 = split_ms - b_start
        dur2 = b_end - split_ms
        if dur1 < 1680 or dur2 < 1680:
            continue
        cur_clean = re.sub(r"[^a-z]", "", seg_words[i].word.lower())
        if cur_clean in no_split_after:
            continue
        dist = abs(split_ms - target_mid)
        if seg_words[i].word.strip().endswith((".", "!", "?")):
            dist -= 1100
        # Prefer natural verb/clause boundaries (before prepositional phrase or noun pivot)
        next_clean = re.sub(r"[^a-z]", "", seg_words[i + 1].word.lower())
        if next_clean in ("part", "which", "that", "because", "so", "but", "how"):
            dist -= 450
        if dist < best_dist:
            best_dist = dist
            best_split_idx = i

    if best_split_idx is None:
        return beats

    cut_ms = min(b_end - 1680, max(b_start + 1680, seg_words[best_split_idx].end_ms + 40))
    w1_text = " ".join(w.word for w in seg_words[: best_split_idx + 1])
    w2_text = " ".join(w.word for w in seg_words[best_split_idx + 1 :])
    sp1 = any(b_start - 150 <= sp <= cut_ms + 150 for sp in raw_splice_times_ms)
    sp2 = any(cut_ms - 150 <= sp <= b_end + 150 for sp in raw_splice_times_ms)
    return [
        *beats[:target_idx],
        (b_start, cut_ms, w1_text, sp1),
        (cut_ms, b_end, w2_text, sp2),
        *beats[target_idx + 1 :],
    ]


def _derive_topic_diagram_stages(beat_text: str, full_transcript: str, title: str, fallback_ent: str) -> tuple[str, list[str]]:
    """Build 3 crisp causal/process diagram pillars strictly from topic concepts (never raw sentence glue)."""
    low = f"{beat_text} {full_transcript} {title}".lower()
    ent_up = fallback_ent[:14].upper() if fallback_ent else "CORE"

    if any(k in low for k in ("cheap", "low price", "discount")) and any(k in low for k in ("profit", "money", "revenue", "margin", "volume")):
        return f"{ent_up} FLYWHEEL", ["LOW PRICES", "HIGH FOOTFALL", "BULK PROFIT"]

    key_terms = _extract_meaningful_nouns(f"{beat_text} {full_transcript}", title, limit=8)
    up_terms = [t.upper() for t in key_terms if t.lower() != fallback_ent.lower()]
    s1 = f"{up_terms[0]}" if up_terms else f"{ent_up} TRIGGER"
    s2 = f"{up_terms[1]}" if len(up_terms) > 1 else "CORE MECHANISM"
    s3 = f"{up_terms[2]}" if len(up_terms) > 2 else ("NET PROFIT" if ("profit" in low or "money" in low) else "COMPOUND IMPACT")
    if s2 == s1:
        s2 = "CORE MECHANISM"
    if s3 in (s1, s2):
        s3 = f"{ent_up} OUTCOME"
    diag_title = f"{ent_up} ENGINE" if fallback_ent else "HOW IT WORKS"
    return diag_title, [s1[:20], s2[:20], s3[:20]]


def _derive_callout_headline(beat_text: str, main_ent: str, is_profit_line: bool, is_crisis_line: bool) -> str:
    low = beat_text.lower()
    if is_profit_line and any(k in low for k in ("low", "cheap", "discount", "price")):
        return "VOLUME FLYWHEEL"
    if is_profit_line:
        return f"{main_ent.upper()[:10]} ENGINE"
    if is_crisis_line:
        return "THE HIDDEN LEVER"
    nouns = _extract_meaningful_nouns(beat_text, "", 2)
    return (" ".join(n.upper() for n in nouns[:2]) or main_ent.upper())[:22]


def _derive_hook_badge_from_speech(beat_text: str, title: str) -> str:
    low = f"{beat_text} {title}".lower()
    if "cheap" in low or "discount" in low or "low price" in low:
        return "HOW IT WORKS"
    if "mistake" in low or "fail" in low or "lost" in low or "crash" in low:
        return "THE HIDDEN FLAW"
    nouns = _extract_meaningful_nouns(beat_text, title, limit=3)
    return " ".join(w.upper() for w in nouns[:3])[:22] or "THE REAL PLAY"


def _build_aroll_query(beat_text: str, title: str, notes: str, domain: str, main_ent: str, used: set[str], idx: int) -> str:
    combined = f"{beat_text} {notes}".strip()
    cands = synthesize_broll_queries(
        spoken_line=combined,
        title=title,
        domain=domain,
        main_entity=main_ent,
        is_establish=(idx == 0),
        used_queries=used,
    )
    return cands[0] if cands else (main_ent or title)


def plan_aroll_storyboard(
    title: str,
    notes: str,
    visual_beats: list[tuple[int, int, str, bool]],
    dossier: ResearchDossier,
    beat_slice_paths: list[Path],
    matte_frames: list[str],
    face_y: float,
    settings: AppSettings,
    matte_fps: float = 60.0,
) -> DirectorPlan:
    """Create a topic-grounded, non-repetitive A-roll storyboard with clean unboxed grammars & dynamic copy."""
    pal = list(settings.theme.director_profile.get("accent_palette") or ["#F5A623", "#E53935", "#29B6F6"])
    theme_gold = str(settings.theme.palette.get("accent_gold") or pal[0])
    theme_red = str(settings.theme.palette.get("accent_red") or (pal[1] if len(pal) > 1 else pal[0]))
    theme_cyan = str(settings.theme.palette.get("accent_cyan") or pal[-1])

    full_transcript = " ".join(b[2] for b in visual_beats).strip()
    title_nouns = _extract_meaningful_nouns(title, "", limit=4)
    ents = [e for e in dossier.entities if len(e) >= 3]
    main_ent = title_nouns[0] if title_nouns else (ents[0] if ents else title.split()[0])
    domain_kicker = {
        "finance_business": "BUSINESS BREAKDOWN",
        "psychology_mind": "MINDSET BRIEF",
        "tech_science": "TECH BREAKDOWN",
        "history_mystery": "CASE ARCHIVE",
    }.get(dossier.domain, f"{main_ent.upper()[:16]} BRIEF")

    llm_board: _ARollStoryboardLLM | None = None
    router = FreeLLMRouter(settings)
    if router.has_any_key():
        try:
            prompt = (
                f"Title: {title}\nNotes: {notes or 'None'}\n"
                f"Spoken Beats:\n" + "\n".join(f"{i+1}. {b[2]}" for i, b in enumerate(visual_beats)) + "\n\n"
                "Rules:\n"
                "- Never invent facts/stats absent from Spoken Beats.\n"
                "- hook_subject <= 12 chars (e.g., DMART); hook_kicker <= 20 chars; headline <= 22 chars punchy 2-3 word label.\n"
                "- For diagram_stages, write 3 causal 2-word mechanism steps (e.g. ['LOW PRICES', 'HIGH FOOTFALL', 'BULK PROFIT'])—never raw sentence fragments.\n"
                "- Return 1 visual_query per beat (2-4 concrete scene words; include company/brand context when helpful)."
            )
            llm_board = router.generate_structured(
                prompt,
                _ARollStoryboardLLM,
                system_instruction="You are an elite YouTube/Reels creative director. Return concise punchy titles & photographic B-roll queries.",
            )
        except Exception:
            llm_board = None

    hook_headline = (llm_board.hook_subject if llm_board and llm_board.hook_subject else main_ent).upper()[:14]
    hook_kicker = (llm_board.hook_kicker if llm_board and llm_board.hook_kicker else domain_kicker).upper()[:24]
    hook_sub = (llm_board.hook_sub_badge if llm_board and llm_board.hook_sub_badge else _derive_hook_badge_from_speech(visual_beats[0][2], title)).upper()[:24]

    used_queries: set[str] = set()
    beats: list[StoryBeat] = []
    topic_subject = (title_nouns[-1] if title_nouns else main_ent).upper()[:16]

    for idx, (s_ms, e_ms, b_text, has_splice) in enumerate(visual_beats):
        low_b = b_text.lower()
        is_crisis_line = any(k in low_b for k in ("don't", "never", "cheap", "loss", "not ", "problem", "trap", "mistake", "wrong"))
        is_profit_line = any(k in low_b for k in ("profit", "money", "revenue", "margin", "turnover", "scale", "growth"))
        anchor_tok = next(
            (w.strip(".,!?") for w in b_text.split() if any(k in w.lower() for k in ("profit", "money", "revenue", "margin", "scale", "%", "$")) or any(ch.isdigit() for ch in w)),
            None,
        ) or next(
            (w.strip(".,!?") for w in b_text.split() if any(k in w.lower() for k in ("cheaper", "cheap", "low", "loss", "never"))),
            b_text.split()[-1].strip(".,!?") if b_text.split() else "",
        )
        llm_dir = llm_board.beat_directives[idx] if (llm_board and idx < len(llm_board.beat_directives)) else None
        b_query = (llm_dir.visual_query if llm_dir and llm_dir.visual_query else _build_aroll_query(b_text, title, notes, dossier.domain, main_ent, used_queries, idx))
        b_id = f"b{idx + 1:02d}"

        if idx == 0:
            beats.append(
                StoryBeat(
                    beat_id=f"{b_id}_aroll_hook",
                    primitive=PrimitiveType.AROLL_CUTOUT_HOOK,
                    camera=CameraPreset.DOLLY_IN,
                    transition_in="flash_cut",
                    accent_color=theme_gold,
                    narration_text=b_text,
                    pause_after_ms=0,
                    asset_query=b_query,
                    params={
                        "aroll_video": str(beat_slice_paths[idx].resolve()),
                        "matte_frames": matte_frames,
                        "matte_fps": round(float(matte_fps), 4),
                        "hook_kicker": hook_kicker,
                        "behind_text": hook_headline,
                        "badge_sub": hook_sub,
                    },
                    mood="mystery",
                    sfx_word=anchor_tok or None,
                    sfx_name="cash_chime" if is_profit_line else "sub_boom",
                )
            )
        elif idx == len(visual_beats) - 1:
            end_kicker = (llm_dir.hook_kicker if llm_dir and llm_dir.hook_kicker else "CORE TAKEAWAY").upper()[:22]
            end_head = (llm_dir.headline if llm_dir and llm_dir.headline else _derive_callout_headline(b_text, main_ent, is_profit_line, is_crisis_line))[:24]
            # Always bookend back onto the creator for the final payoff punchline (signature 4-Act A-roll cadence)
            beats.append(
                StoryBeat(
                    beat_id=f"{b_id}_aroll_payoff",
                    primitive=PrimitiveType.AROLL_PUNCH_HUD,
                    camera=CameraPreset.WHIP_ZOOM,
                    transition_in="zoom_burst",
                    accent_color="#10B981" if settings.theme.mode == "dark" else theme_gold,
                    narration_text=b_text,
                    pause_after_ms=0,
                    asset_query=b_query,
                    params={
                        "layout_variant": "minimal_tag",
                        "aroll_video": str(beat_slice_paths[idx].resolve()),
                        "zoom_start": 1.12,
                        "zoom_end": 1.24,
                        "face_y_pct": round(face_y * 100),
                        "hud_kicker": end_kicker,
                        "hud_headline": end_head,
                    },
                    mood="resolution",
                    sfx_word=anchor_tok or None,
                    sfx_name="cash_chime" if is_profit_line else "sub_drop",
                )
            )
        elif has_splice or idx % 2 == 0:
            # Cut away cleanly: place unboxed Causal SceneDiagram first on Beat 3 (idx==2), then alternate with BrollHUD
            if idx % 4 == 2 or idx == 2:
                d_title, d_stages = _derive_topic_diagram_stages(b_text, full_transcript, title, main_ent)
                if llm_dir and llm_dir.diagram_stages and len(llm_dir.diagram_stages) >= 3:
                    d_stages = [s.upper()[:22] for s in llm_dir.diagram_stages[:3]]
                if llm_dir and llm_dir.diagram_title:
                    d_title = llm_dir.diagram_title.upper()[:30]
                diag_qs = synthesize_broll_queries(b_text, title, dossier.domain, main_ent, is_establish=True)
                beats.append(
                    StoryBeat(
                        beat_id=f"{b_id}_diagram",
                        primitive=PrimitiveType.SCENE_DIAGRAM,
                        camera=CameraPreset.ORBIT_RIGHT,
                        transition_in="iris_wipe" if idx % 3 == 0 else "whip_pan",
                        accent_color=theme_cyan,
                        narration_text=b_text,
                        pause_after_ms=0,
                        asset_query=b_query,
                        params={
                            "variant": "causal_chain",
                            "diagram_title": d_title,
                            "stages": d_stages,
                            "photo_queries": diag_qs[:3] if diag_qs else [b_query],
                        },
                        mood="momentum",
                        sfx_word=anchor_tok or None,
                        sfx_name="marimba_pop",
                    )
                )
            else:
                b_stat = (llm_dir.headline if llm_dir and llm_dir.headline else " ".join(_extract_meaningful_nouns(b_text, "", 2)).upper() or main_ent.upper())[:24]
                beats.append(
                    StoryBeat(
                        beat_id=f"{b_id}_broll",
                        primitive=PrimitiveType.BROLL_HUD,
                        camera=CameraPreset.DOLLY_OUT,
                        transition_in="slide_up",
                        accent_color=theme_gold if is_profit_line else theme_cyan,
                        narration_text=b_text,
                        pause_after_ms=0,
                        asset_query=b_query,
                        params={
                            "hud_title": (llm_dir.hook_kicker if llm_dir and llm_dir.hook_kicker else domain_kicker).upper()[:24],
                            "hud_stat": b_stat,
                            "hud_desc": textwrap.shorten(b_text, 88, placeholder="..."),
                        },
                        mood="momentum",
                        sfx_word=anchor_tok or None,
                        sfx_name="whoosh_deep",
                    )
                )
        else:
            # Alternate between 50/50 Split B-Roll+A-Roll and Clean Unboxed Eye-Line Jump Cut Punch-In!
            lv = "split_50_50" if idx % 4 == 1 else "full_punch"
            punch_head = (llm_dir.headline if llm_dir and llm_dir.headline else " ".join(_extract_meaningful_nouns(b_text, title, 3)).upper() or main_ent.upper())[:24]
            beats.append(
                StoryBeat(
                    beat_id=f"{b_id}_aroll_punch",
                    primitive=PrimitiveType.AROLL_PUNCH_HUD,
                    camera=CameraPreset.DOLLY_IN,
                    transition_in="glitch_split" if is_crisis_line else "slide_up",
                    accent_color=theme_red if is_crisis_line else pal[idx % len(pal)],
                    narration_text=b_text,
                    pause_after_ms=0,
                    asset_query=b_query,
                    params={
                        "layout_variant": lv,
                        "aroll_video": str(beat_slice_paths[idx].resolve()),
                        "zoom_start": 1.12,
                        "zoom_end": 1.22,
                        "face_y_pct": round(face_y * 100),
                        "hud_kicker": (llm_dir.hook_kicker if llm_dir and llm_dir.hook_kicker else ("KEY CONTRAST" if is_crisis_line else domain_kicker)).upper()[:20],
                        "hud_headline": punch_head,
                    },
                    mood="crisis" if is_crisis_line else "momentum",
                    sfx_word=anchor_tok or None,
                    sfx_name="sub_drop" if is_crisis_line else "ticker_rise",
                )
            )

    return DirectorPlan(title=title, hook_summary=visual_beats[0][2], beats=beats)


def _snap_beats_to_frame_grid(
    beats: list[tuple[int, int, str, bool]],
    total_ms: int,
    fps: int,
) -> list[tuple[int, int, str, bool]]:
    """Snap internal beat boundaries to exact 50ms (3-frame @ 60fps) boundaries so xfade offsets hit 0ms error."""
    if len(beats) <= 1:
        return beats
    step_ms = 50 if fps % 20 == 0 else 100
    snapped: list[tuple[int, int, str, bool]] = []
    cur_start = 0
    for idx, (_s, e_ms, txt, sp) in enumerate(beats):
        if idx == len(beats) - 1:
            end_ms = total_ms
        else:
            min_end = cur_start + 1200
            max_end = total_ms - 1200 * (len(beats) - 1 - idx)
            raw_snap = int(round(e_ms / step_ms) * step_ms)
            end_ms = max(min_end, min(max_end, raw_snap))
        snapped.append((cur_start, end_ms, txt, sp))
        cur_start = end_ms
    return snapped


def run_aroll_edit_pipeline(
    raw_video: Path,
    title: str,
    job_id: str,
    settings: AppSettings,
    fmt: FormatType = FormatType.SHORTS,
    dossier: ResearchDossier | None = None,
    notes: str = "",
) -> tuple[Path, SceneGraph, ResearchDossier]:
    """Edit raw creator talking-head clip end-to-end into a Tharun Speaks / After Effects documentary Short or Video."""
    job_dir = settings.pipeline.paths.resolve(settings.pipeline.paths.jobs_dir) / job_id
    aroll_dir = job_dir / "02_aroll"
    aroll_dir.mkdir(parents=True, exist_ok=True)
    is_shorts = fmt == FormatType.SHORTS
    target_w, target_h = (1080, 1920) if is_shorts else (1920, 1080)
    target_fps = int(settings.pipeline.render.fps or 60)
    context_prompt = f"{title}. {notes}".strip() if notes else title

    info = probe_video_info(raw_video)
    raw_wav = aroll_dir / "00_raw.wav"
    if not raw_wav.exists():
        _extract_synced_raw_wav(raw_video, raw_wav, info)

    raw_words_json = aroll_dir / "00_raw_words.json"
    if raw_words_json.exists():
        raw_words = [WordTimestamp.model_validate(item) for item in json.loads(raw_words_json.read_text(encoding="utf-8"))]
    else:
        raw_words = align_audio_words(raw_wav, raw_words_json, settings, initial_prompt=context_prompt)

    intervals, splice_idxs = plan_clean_speech_intervals(raw_words, info["duration_ms"])
    clean_mp4 = aroll_dir / "02_clean_aroll.mp4"
    clean_wav = job_dir / "02_narration.wav"
    clean_words_json = job_dir / "alignment.json"

    if not clean_mp4.exists() or not clean_wav.exists():
        cut_spans = build_tight_aroll_master(raw_video, intervals, clean_mp4, clean_wav, target_w=target_w, target_h=target_h, fps=target_fps)
        (aroll_dir / "01_cut_spans.json").write_text(json.dumps(cut_spans, indent=2), encoding="utf-8")
    else:
        cut_spans = json.loads((aroll_dir / "01_cut_spans.json").read_text(encoding="utf-8"))

    splice_times_ms = [int(sp[0]) for sp in cut_spans if sp[3]]
    clean_info = probe_video_info(clean_mp4)
    total_ms = clean_info["duration_ms"]

    if clean_words_json.exists():
        words = [WordTimestamp.model_validate(item) for item in json.loads(clean_words_json.read_text(encoding="utf-8"))]
    else:
        words = align_audio_words(clean_wav, clean_words_json, settings, initial_prompt=context_prompt)

    dossier_path = job_dir / "00_dossier.json"
    if dossier is None:
        if dossier_path.exists():
            dossier = ResearchDossier.model_validate_json(dossier_path.read_text(encoding="utf-8"))
        else:
            research_q = f"{title} {' '.join(notes.split()[:6])}".strip() if notes else title
            dossier = research_topic(research_q, settings)
            dossier_path.write_text(dossier.model_dump_json(indent=2), encoding="utf-8")

    face_x, face_y = detect_face_center(clean_mp4)
    visual_beats = _split_words_into_visual_beats(words, total_ms, splice_times_ms, fallback_topic=f"{title} breakdown.")
    visual_beats = _ensure_four_act_beats(visual_beats, words, total_ms, splice_times_ms)
    visual_beats = _snap_beats_to_frame_grid(visual_beats, total_ms, target_fps)
    beat_spans = [(b[0], b[1]) for b in visual_beats]

    # Slice cleaned talking-head MP4 all-intra (-g 1) at target_fps + 300ms transition handle so seeking & xfade never lag/freeze
    slices_dir = aroll_dir / "slices"
    slices_dir.mkdir(parents=True, exist_ok=True)
    beat_slice_paths: list[Path] = []
    for idx, (s_ms, e_ms, _, _) in enumerate(visual_beats):
        sl_p = slices_dir / f"aroll_b{idx + 1:02d}.mp4"
        if not sl_p.exists():
            handle_end_ms = min(total_ms, e_ms + 300)
            slice_dur_s = max(0.2, (handle_end_ms - s_ms) / 1000.0)
            subprocess.run(
                [
                    "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                    "-i", str(clean_mp4),
                    "-ss", f"{s_ms / 1000:.6f}", "-t", f"{slice_dur_s:.6f}",
                    "-r", str(target_fps), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-preset", "ultrafast", "-crf", "14", "-g", "1",
                    "-an", "-movflags", "+faststart",
                    str(sl_p),
                ],
                check=True,
            )
        beat_slice_paths.append(sl_p)

    # Generate temporal-smoothed foreground person frames covering 100% of Beat 1 + transition handle
    matte_frames = generate_aroll_matte_frames(beat_slice_paths[0], aroll_dir / "hook_matte")
    b1_fps = float(probe_video_info(beat_slice_paths[0]).get("fps") or target_fps)

    plan = plan_aroll_storyboard(
        title=title,
        notes=notes,
        visual_beats=visual_beats,
        dossier=dossier,
        beat_slice_paths=beat_slice_paths,
        matte_frames=matte_frames,
        face_y=face_y,
        settings=settings,
        matte_fps=b1_fps,
    )
    (job_dir / "01_director_plan.json").write_text(plan.model_dump_json(indent=2), encoding="utf-8")

    scene_graph = build_synced_scene_graph(
        job_id,
        plan,
        words,
        total_ms + 300,
        settings,
        fmt=fmt,
        beat_spans=beat_spans,
        topic_keywords=dossier.topic_keywords,
    )
    scene_graph = populate_scene_graph_assets(scene_graph, job_dir, settings, dossier=dossier)
    (job_dir / "01_scene_graph.json").write_text(scene_graph.model_dump_json(indent=2), encoding="utf-8")

    # Mix creator's studio-EQ'd voice with subtle multi-act music beds (-22dB) & word-synced SFX
    mix_wav = job_dir / "05_mix.wav"
    all_sfx = [cue for shot in scene_graph.shots for cue in shot.sfx]
    music_path = Path(scene_graph.music_cues[0].track_path) if scene_graph.music_cues and scene_graph.music_cues[0].track_path else None
    orig_vol = settings.audio.music.get("volume_db", -17.0)
    settings.audio.music["volume_db"] = -22.0
    try:
        mix_soundscape(
            clean_wav,
            mix_wav,
            all_sfx,
            settings,
            music_path=music_path,
            tail_pad_ms=300,
            music_cues=scene_graph.music_cues,
        )
    finally:
        settings.audio.music["volume_db"] = orig_vol

    shot_files = render_scene_graph_shots(scene_graph, job_dir, settings)
    render_cfg = settings.pipeline.render.shorts if is_shorts else settings.pipeline.render.long_form
    out_mp4 = export_final_deliverables(
        shot_files,
        job_dir / "output",
        audio_wav=mix_wav,
        render_cfg=render_cfg,
        is_shorts=is_shorts,
        post_grade=settings.theme.post_grade,
        transitions=[s.transition_in for s in scene_graph.shots],
        fps=scene_graph.fps,
    )
    return out_mp4, scene_graph, dossier
