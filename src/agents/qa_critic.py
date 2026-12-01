"""Automated Audio + Frame + Gemini Vision QA Critic for rendered MP4 deliverables."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from src.agents.llm_client import FreeLLMRouter
from src.audio.sound_mixer import measure_loudness
from src.core.config import AppSettings
from src.core.schema import PrimitiveType, QAIssue, QAReport, SceneGraph


class VisionAuditResult(BaseModel):
    issues: list[QAIssue] = Field(default_factory=list)


def _extract_shot_frames(scene_graph: SceneGraph, shots_dir: Path, qa_dir: Path) -> list[tuple[str, Path]]:
    qa_dir.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[str, Path]] = []
    for shot in scene_graph.shots:
        matches = sorted(shots_dir.glob(f"{shot.shot_id}_*.mp4"))
        if not matches:
            continue
        mid_sec = max(0.2, ((shot.end_ms - shot.start_ms) / 1000.0) * 0.55)
        out_png = qa_dir / f"{shot.shot_id}.png"
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{mid_sec:.2f}",
                "-i",
                str(matches[0]),
                "-frames:v",
                "1",
                str(out_png),
            ],
            check=True,
        )
        if out_png.exists():
            frames.append((shot.shot_id, out_png))
    return frames


def audit_rendered_video(
    mp4_path: Path,
    mix_wav: Path,
    scene_graph: SceneGraph,
    work_dir: Path,
    settings: AppSettings,
    run_vision_llm: bool = True,
) -> QAReport:
    """Audit loudness, clipping, blank/corrupt frames, and optional Gemini Vision layout checks."""
    issues: list[QAIssue] = []

    if not mp4_path.exists() or mp4_path.stat().st_size < 10_000:
        issues.append(
            QAIssue(
                severity="fatal",
                category="timing",
                message=f"Rendered MP4 missing or unexpectedly small: {mp4_path}",
            )
        )
        return QAReport(job_id=scene_graph.job_id, passed=False, issues=issues)

    # 1. Audio loudness & true peak check
    lufs, tp = measure_loudness(mix_wav)
    if not (-16.5 <= lufs <= -11.5):
        issues.append(
            QAIssue(
                severity="warning",
                category="audio",
                message=f"Integrated loudness {lufs:.2f} LUFS drifted outside [-16.5, -11.5]",
            )
        )
    if tp > -0.5:
        issues.append(
            QAIssue(
                severity="fatal",
                category="audio",
                message=f"Audio true peak clipping detected: {tp:.2f} dBTP",
            )
        )

    # 2. Frame integrity check (non-black / non-frozen variance)
    qa_dir = work_dir / "qa_frames"
    frames = _extract_shot_frames(scene_graph, work_dir / "04_shots", qa_dir)
    for shot_id, png_p in frames:
        arr = np.asarray(Image.open(png_p).convert("L"), dtype=np.float32)
        mean_luma = float(arr.mean())
        std_luma = float(arr.std())
        if mean_luma < 4.0 or std_luma < 6.0:
            issues.append(
                QAIssue(
                    shot_id=shot_id,
                    severity="fatal",
                    category="empty_frame",
                    message=f"Shot {shot_id} appears blank or flat (mean={mean_luma:.1f}, std={std_luma:.1f})",
                )
            )

    # 2b. Caption boundary, duplicate narration, pacing cadence, & visual asset relevance checks
    if len(scene_graph.shots) >= 2:
        avg_shot_ms = sum(max(0, s.end_ms - s.start_ms) for s in scene_graph.shots) / len(scene_graph.shots)
        if avg_shot_ms < 2100:
            issues.append(
                QAIssue(
                    severity="warning",
                    category="timing",
                    message=f"Average shot hold ({avg_shot_ms:.0f}ms) is too brisk; extend beat hold above 2.1s so visuals breathe",
                )
            )

    seen_narrations: dict[str, str] = {}
    for shot in scene_graph.shots:
        norm_narr = re.sub(r"\W+", "", (shot.narration_text or "").lower())
        if len(norm_narr) >= 16:
            if norm_narr in seen_narrations:
                issues.append(
                    QAIssue(
                        shot_id=shot.shot_id,
                        severity="warning",
                        category="timing",
                        message=f"Shot {shot.shot_id} duplicates narration from {seen_narrations[norm_narr]}",
                    )
                )
            else:
                seen_narrations[norm_narr] = shot.shot_id

        for cap in shot.captions:
            if cap.start_ms < shot.start_ms - 80 or cap.end_ms > shot.end_ms + 80:
                issues.append(
                    QAIssue(
                        shot_id=shot.shot_id,
                        severity="warning",
                        category="timing",
                        message=f"Caption '{cap.text}' ({cap.start_ms}-{cap.end_ms}ms) extends outside shot bounds ({shot.start_ms}-{shot.end_ms}ms)",
                    )
                )
        if shot.primitive == PrimitiveType.DEPTH_PARALLAX and not shot.params.get("bg_image"):
            issues.append(
                QAIssue(
                    shot_id=shot.shot_id,
                    severity="warning",
                    category="visual_clip",
                    message=f"Shot {shot.shot_id} used procedural backdrop instead of resolved topic photo",
                )
            )
        if shot.primitive == PrimitiveType.BROLL_HUD and not (shot.params.get("video_path") or shot.params.get("image_path")):
            issues.append(
                QAIssue(
                    shot_id=shot.shot_id,
                    severity="warning",
                    category="visual_clip",
                    message=f"Shot {shot.shot_id} used procedural HUD frame instead of resolved topic media",
                )
            )
        if shot.primitive == PrimitiveType.PHOTO_MONTAGE and not (shot.params.get("photos") or []):
            issues.append(
                QAIssue(
                    shot_id=shot.shot_id,
                    severity="warning",
                    category="visual_clip",
                    message=f"Shot {shot.shot_id} rendered PhotoMontage3D without resolved photos",
                )
            )

    # 3. Optional Gemini Vision layout/overlap inspection
    router = FreeLLMRouter(settings)
    if run_vision_llm and router.gemini_key and frames:
        sample_paths = [p for _, p in frames[:8]]
        shot_names = ", ".join(sid for sid, _ in frames[:8])
        prompt = (
            f"Inspect these rendered video keyframes for shots [{shot_names}] ({scene_graph.format.value}). "
            "Flag ONLY fatal defects: text clipped off screen, overlapping captions/cards, or unreadable text. "
            "Return empty issues list if frames look clean."
        )
        try:
            vis = router.generate_structured(prompt, VisionAuditResult, image_paths=sample_paths)
            issues.extend(vis.issues)
        except Exception as exc:
            issues.append(
                QAIssue(
                    severity="warning",
                    category="visual_clip",
                    message=f"Vision QA skipped due to API error: {exc}",
                )
            )

    fatal_count = sum(1 for i in issues if i.severity == "fatal")
    report = QAReport(
        job_id=scene_graph.job_id,
        passed=(fatal_count == 0),
        integrated_lufs=round(lufs, 2),
        true_peak_db=round(tp, 2),
        issues=issues,
    )
    (work_dir / "qa_report.json").write_text(report.model_dump_json(indent=2), encoding="utf-8")
    return report
