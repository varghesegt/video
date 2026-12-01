"""Batched Depth Anything V2 Small depth maps + rembg cutouts with OpenCV background inpainting."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageFilter

from src.core.config import AppSettings
from src.core.vram_guard import gpu_stage


def batch_generate_depth_maps(
    image_paths: list[Path],
    output_dir: Path,
    settings: AppSettings,
) -> dict[Path, Path]:
    """Generate smoothed, tear-free grayscale depth map PNGs for a batch of images."""
    output_dir.mkdir(parents=True, exist_ok=True)
    results: dict[Path, Path] = {}
    todo: list[tuple[Path, Path]] = []

    for img_p in image_paths:
        out_p = output_dir / f"{img_p.stem}_depth_v2.png"
        results[img_p] = out_p
        if not out_p.exists():
            todo.append((img_p, out_p))

    if not todo:
        return results

    model_id = settings.pipeline.hardware.depth_model
    with gpu_stage("depth_anything_v2"):
        import torch
        from transformers import AutoImageProcessor, AutoModelForDepthEstimation

        use_cuda = torch.cuda.is_available()
        device = torch.device("cuda" if use_cuda else "cpu")
        dtype = torch.float16 if use_cuda else torch.float32

        processor = AutoImageProcessor.from_pretrained(model_id)
        model = AutoModelForDepthEstimation.from_pretrained(model_id, dtype=dtype).to(device).eval()

        with torch.inference_mode():
            for img_p, out_p in todo:
                image = Image.open(img_p).convert("RGB")
                inputs = processor(images=image, return_tensors="pt")
                inputs = {k: v.to(device=device, dtype=dtype if v.is_floating_point() else None) for k, v in inputs.items()}
                outputs = model(**inputs)
                predicted_depth = outputs.predicted_depth
                prediction = torch.nn.functional.interpolate(
                    predicted_depth.unsqueeze(1).float(),
                    size=image.size[::-1],
                    mode="bicubic",
                    align_corners=False,
                ).squeeze()
                arr = prediction.cpu().numpy()
                arr_min, arr_max = float(arr.min()), float(arr.max())
                norm = ((arr - arr_min) / max(arr_max - arr_min, 1e-6) * 255.0).clip(0, 255).astype(np.uint8)
                # Gentle Gaussian smooth prevents steep jagged 3D polygon tears/smudges
                depth_img = Image.fromarray(norm, mode="L").filter(ImageFilter.GaussianBlur(radius=3))
                depth_img.save(out_p, format="PNG")

        del model, processor

    return results


def _clean_cutout_and_inpaint_bg(src_rgba: Image.Image, cutout_rgba: Image.Image) -> tuple[Image.Image, Image.Image]:
    """Feather/erode cutout edge by 1px to remove halo fringes and inpaint subject out of background plate."""
    cut_np = np.array(cutout_rgba, dtype=np.uint8)
    alpha = cut_np[:, :, 3]

    # Erode slightly then Gaussian-feather alpha to eliminate white/dark fringe halos
    kernel_erode = np.ones((3, 3), np.uint8)
    alpha_clean = cv2.erode(alpha, kernel_erode, iterations=1)
    alpha_clean = cv2.GaussianBlur(alpha_clean, (3, 3), 0)
    cut_np[:, :, 3] = alpha_clean
    clean_cutout = Image.fromarray(cut_np, mode="RGBA")

    # Build dilated subject mask and inpaint + slightly defocus background plate (zero ghosting!)
    src_bgr = cv2.cvtColor(np.array(src_rgba.convert("RGB")), cv2.COLOR_RGB2BGR)
    mask = (alpha > 40).astype(np.uint8) * 255
    mask_dilated = cv2.dilate(mask, np.ones((15, 15), np.uint8), iterations=2)
    inpainted = cv2.inpaint(src_bgr, mask_dilated, 9, cv2.INPAINT_TELEA)
    soft_bg = cv2.GaussianBlur(inpainted, (9, 9), 0)
    clean_bg = Image.fromarray(cv2.cvtColor(soft_bg, cv2.COLOR_BGR2RGB), mode="RGB")
    return clean_cutout, clean_bg


def batch_generate_cutouts(
    image_paths: list[Path],
    output_dir: Path,
) -> dict[Path, tuple[Path, Path]]:
    """Extract clean RGBA cutouts + inpainted background plates, returning {src: (cutout_png, clean_bg_png)}."""
    output_dir.mkdir(parents=True, exist_ok=True)
    results: dict[Path, tuple[Path, Path]] = {}
    todo: list[tuple[Path, Path, Path]] = []

    for img_p in image_paths:
        cut_p = output_dir / f"{img_p.stem}_cutout_v2.png"
        bg_p = output_dir / f"{img_p.stem}_bgclean_v2.png"
        if cut_p.exists() and bg_p.exists():
            results[img_p] = (cut_p, bg_p)
        elif not cut_p.exists():
            todo.append((img_p, cut_p, bg_p))

    if not todo:
        return results

    with gpu_stage("rembg_cutouts"):
        from rembg import new_session, remove

        session = new_session("u2net")
        for img_p, cut_p, bg_p in todo:
            with Image.open(img_p).convert("RGBA") as src:
                cutout = remove(src, session=session)
                alpha = np.asarray(cutout.getchannel("A"))
                fg_ratio = float(np.mean(alpha > 32))
                # Only split foreground/background when a distinct centered subject is isolated cleanly
                if 0.10 <= fg_ratio <= 0.55:
                    clean_cut, clean_bg = _clean_cutout_and_inpaint_bg(src, cutout)
                    clean_cut.save(cut_p, format="PNG")
                    clean_bg.save(bg_p, format="PNG")
                    results[img_p] = (cut_p, bg_p)
        del session

    return results
