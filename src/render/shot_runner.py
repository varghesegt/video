"""Hash-cached batch runner driving renderer/capture.mjs for SceneGraph shots."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

from src.core.config import PROJECT_ROOT, AppSettings
from src.core.schema import SceneGraph, SceneNode


def _to_web_path(path_str: str | None) -> str | None:
    """Convert an absolute workspace path to a server-relative /... URL for capture.mjs."""
    if not path_str:
        return None
    if path_str.startswith("/"):
        return path_str
    p = Path(path_str).resolve()
    try:
        rel = p.relative_to(PROJECT_ROOT.resolve())
        return "/" + rel.as_posix()
    except ValueError:
        return path_str


def _prepare_shot_dict(shot: SceneNode) -> dict[str, Any]:
    data = shot.model_dump(mode="json")
    params = dict(data.get("params", {}))
    for key in ("bg_image", "bg_video", "aroll_video", "corner_photo", "depth_map", "subject_cutout", "video_path", "image_path", "left_image", "right_image", "article_image"):
        if key in params and isinstance(params[key], str):
            params[key] = _to_web_path(params[key])
    for list_key in ("photos", "cut_photos", "node_images", "board_photos", "matte_frames"):
        if list_key in params and isinstance(params[list_key], list):
            params[list_key] = [_to_web_path(item) if isinstance(item, str) else item for item in params[list_key]]
    if "milestones" in params and isinstance(params["milestones"], list):
        updated_ms = []
        for ms in params["milestones"]:
            if isinstance(ms, dict) and isinstance(ms.get("image_path"), str):
                ms = {**ms, "image_path": _to_web_path(ms["image_path"])}
            updated_ms.append(ms)
        params["milestones"] = updated_ms
    data["params"] = params
    return data


def _shot_hash(shot_dict: dict[str, Any], meta: dict[str, Any]) -> str:
    payload = json.dumps({"shot": shot_dict, "meta": meta}, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:12]


def render_scene_graph_shots(
    scene_graph: SceneGraph,
    job_dir: Path,
    settings: AppSettings,
) -> list[Path]:
    """Render all uncached shots in a SceneGraph via batched GPU Chromium -> NVENC MP4s."""
    shots_dir = job_dir / "04_shots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    render_cfg = settings.pipeline.render.shorts if scene_graph.format.value == "shorts" else settings.pipeline.render.long_form
    use_dpr = 1.0 if scene_graph.job_id.startswith("m2_smoke") else float(getattr(render_cfg, "dpr", 1.5))
    meta = {
        "format": scene_graph.format.value,
        "mode": settings.theme.mode,
        "fps": scene_graph.fps,
        "width": scene_graph.width,
        "height": scene_graph.height,
        "dpr": use_dpr,
        "palette": settings.theme.palette,
    }

    ordered_outputs: list[Path] = []
    batch_jobs: list[dict[str, Any]] = []

    use_xfade = len(scene_graph.shots) > 1 and not scene_graph.job_id.startswith("m2_smoke")
    for idx, shot in enumerate(scene_graph.shots):
        shot_dict = _prepare_shot_dict(shot)
        if use_xfade:
            next_tr = scene_graph.shots[idx + 1].transition_in if idx + 1 < len(scene_graph.shots) else "cut"
            if next_tr != "cut":
                tail_sec = XFADE_TRANSITION_MAP.get(next_tr, ("dissolve", 0.250))[1]
                shot_dict["render_tail_ms"] = int(round(tail_sec * 1000))
            else:
                shot_dict["render_tail_ms"] = 0
            if idx > 0 and shot.transition_in != "cut":
                shot_dict.setdefault("params", {})["xfade_handled"] = True
        h = _shot_hash(shot_dict, meta)
        out_mp4 = shots_dir / f"{shot.shot_id}_{h}.mp4"
        ordered_outputs.append(out_mp4)
        if not out_mp4.exists():
            batch_jobs.append(
                {
                    "shot": shot_dict,
                    "meta": meta,
                    "outMp4": str(out_mp4.resolve()),
                }
            )

    if batch_jobs:
        manifest_path = shots_dir / f"batch_{scene_graph.format.value}.json"
        manifest_path.write_text(json.dumps(batch_jobs, indent=2), encoding="utf-8")
        subprocess.run(
            ["node", "renderer/capture.mjs", "--batch", str(manifest_path)],
            cwd=str(PROJECT_ROOT),
            check=True,
        )

    return ordered_outputs


XFADE_TRANSITION_MAP: dict[str, tuple[str, float]] = {
    "whip_pan": ("smoothleft", 0.250),
    "zoom_burst": ("zoomin", 0.250),
    "flash_cut": ("fadewhite", 0.150),
    "iris_wipe": ("circleopen", 0.250),
    "slide_up": ("coverup", 0.250),
    "glitch_split": ("hlslice", 0.200),
    "cross_dissolve": ("dissolve", 0.250),
    "j_cut": ("dissolve", 0.250),
}


def _probe_video_duration(mp4: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(mp4),
        ],
        text=True,
    ).strip()
    return max(0.2, float(out))


def concat_shots_nvenc(
    shot_files: list[Path],
    output_mp4: Path,
    audio_wav: Path | None = None,
    codec: str = "h264_nvenc",
    cq: int = 13,
    scale_width: int | None = None,
    scale_height: int | None = None,
    post_grade: dict[str, float] | None = None,
    video_bitrate: str = "24M",
    max_bitrate: str = "36M",
    audio_bitrate: str = "320k",
    preset: str = "p6",
    transitions: list[str] | None = None,
    fps: int = 60,
) -> Path:
    """Composite shot MP4s using true A+B FFmpeg xfade handles (when provided) or clean concat + Lanczos/unsharp/NVENC."""
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    vf_parts: list[str] = []
    if post_grade:
        sat = post_grade.get("saturation", 1.02)
        con = post_grade.get("contrast", 1.06)
        vf_parts.append(f"eq=contrast={con}:saturation={sat}")
    if scale_width and scale_height:
        vf_parts.append(f"scale={scale_width}:{scale_height}:flags=lanczos")
    vf_parts.append("unsharp=5:5:0.42:3:3:0.0")

    use_xfade = bool(transitions and len(shot_files) > 1 and len(transitions) == len(shot_files))
    cmd: list[str] = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error"]

    if use_xfade:
        for p in shot_files:
            cmd.extend(["-i", str(p)])
        audio_idx = len(shot_files)
        if audio_wav is not None:
            cmd.extend(["-i", str(audio_wav)])

        tb = fps * 1000
        filters: list[str] = [f"[{i}:v]fps={fps},settb=1/{tb}[s{i}]" for i in range(len(shot_files))]
        durations = [max(0.2, round(_probe_video_duration(p) * fps) / fps) for p in shot_files]
        cur_dur = durations[0]
        cur_lbl = "[s0]"

        for i in range(1, len(shot_files)):
            tr = transitions[i] if transitions else "cut"
            xf_name, d_sec = XFADE_TRANSITION_MAP.get(tr, ("dissolve", 0.050))
            d_sec = min(d_sec, max(0.050, min(cur_dur, durations[i]) * 0.4))
            offset = max(0.05, round((cur_dur - d_sec) * fps) / fps)
            out_lbl = f"[vx{i}]"
            filters.append(f"{cur_lbl}[s{i}]xfade=transition={xf_name}:duration={d_sec:.3f}:offset={offset:.3f}{out_lbl}")
            cur_lbl = out_lbl
            cur_dur = offset + durations[i]

        post_chain = ",".join(vf_parts)
        filters.append(f"{cur_lbl}{post_chain}[vout]")
        cmd.extend(["-filter_complex", ";".join(filters), "-map", "[vout]"])
        if audio_wav is not None:
            cmd.extend(["-map", f"{audio_idx}:a"])
    else:
        concat_txt = output_mp4.parent / f"{output_mp4.stem}_concat.txt"
        lines = [f"file '{p.resolve().as_posix()}'" for p in shot_files]
        concat_txt.write_text("\n".join(lines), encoding="utf-8")
        cmd.extend(["-f", "concat", "-safe", "0", "-i", str(concat_txt)])
        if audio_wav is not None:
            cmd.extend(["-i", str(audio_wav)])
        if vf_parts:
            cmd.extend(["-vf", ",".join(vf_parts)])

    cmd.extend([
        "-c:v", codec,
        "-preset", preset,
        "-rc", "vbr",
        "-cq", str(cq),
        "-b:v", video_bitrate,
        "-maxrate", max_bitrate,
        "-bufsize", max_bitrate,
        "-pix_fmt", "yuv420p",
    ])
    if audio_wav is not None:
        cmd.extend(["-c:a", "aac", "-b:a", audio_bitrate, "-ar", "48000", "-shortest"])
    cmd.extend(["-movflags", "+faststart", str(output_mp4)])

    subprocess.run(cmd, check=True)
    return output_mp4


def export_final_deliverables(
    shot_files: list[Path],
    out_dir: Path,
    audio_wav: Path,
    render_cfg: Any,
    is_shorts: bool,
    post_grade: dict[str, float] | None = None,
    skip_4k_variant: bool = False,
    transitions: list[str] | None = None,
    fps: int = 60,
) -> Path:
    """Render primary deliverable plus true 2160x3840 4K Vertical master for vertical Shorts/Reels."""
    final_name = "short_1080x1920.mp4" if is_shorts else "master_1440p.mp4"
    out_mp4 = concat_shots_nvenc(
        shot_files,
        out_dir / final_name,
        audio_wav=audio_wav,
        codec=render_cfg.codec,
        cq=render_cfg.cq,
        scale_width=render_cfg.output_width,
        scale_height=render_cfg.output_height,
        post_grade=post_grade,
        video_bitrate=render_cfg.video_bitrate,
        max_bitrate=render_cfg.max_bitrate,
        audio_bitrate=render_cfg.audio_bitrate,
        preset=render_cfg.preset,
        transitions=transitions,
        fps=fps,
    )
    if is_shorts and not skip_4k_variant:
        concat_shots_nvenc(
            shot_files,
            out_dir / "short_4k_2160x3840.mp4",
            audio_wav=audio_wav,
            codec=render_cfg.codec,
            cq=render_cfg.cq,
            scale_width=2160,
            scale_height=3840,
            post_grade=post_grade,
            video_bitrate="34M",
            max_bitrate="48M",
            audio_bitrate=render_cfg.audio_bitrate,
            preset=render_cfg.preset,
            transitions=transitions,
            fps=fps,
        )
    return out_mp4


def export_facebook_feed_variant(source_mp4: Path, out_fb_mp4: Path, is_vertical_source: bool = False) -> Path:
    """Export a high-bitrate 1080x1350 (4:5) Facebook/Instagram Feed MP4 cleanly from 16:9 or 9:16 master."""
    out_fb_mp4.parent.mkdir(parents=True, exist_ok=True)
    if is_vertical_source:
        vf = "scale=1080:1920:flags=lanczos,crop=1080:1350:0:285,unsharp=5:5:0.40:3:3:0.0"
    else:
        vf = (
            "split[bg][fg];"
            "[bg]scale=1080:1350:force_original_aspect_ratio=increase,crop=1080:1350,boxblur=18:2[b];"
            "[fg]scale=1080:-2:flags=lanczos,unsharp=5:5:0.40:3:3:0.0[f];"
            "[b][f]overlay=(W-w)/2:(H-h)/2"
        )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(source_mp4),
            "-filter_complex" if not is_vertical_source else "-vf",
            vf,
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p6",
            "-rc",
            "vbr",
            "-cq",
            "13",
            "-b:v",
            "20M",
            "-maxrate",
            "30M",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "320k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(out_fb_mp4),
        ],
        check=True,
    )
    return out_fb_mp4
