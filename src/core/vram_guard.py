"""VRAM/RAM isolation helpers for 4 GB VRAM sequential execution."""

from __future__ import annotations

import gc
import subprocess
import sys
from contextlib import contextmanager
from typing import Iterator


def release_vram() -> None:
    """Explicitly release Python references and CUDA allocator cache."""
    gc.collect()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
            torch.cuda.ipc_collect()
    except ImportError:
        pass


@contextmanager
def gpu_stage(stage_name: str) -> Iterator[None]:
    """Ensure CUDA cache is swept cleanly when entering and exiting a GPU stage."""
    release_vram()
    try:
        yield
    finally:
        release_vram()


def run_isolated_module(module_path: str, args: list[str], cwd: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run a heavy GPU stage in a fresh Python subprocess so all VRAM is freed on exit."""
    cmd = [sys.executable, "-m", module_path, *args]
    return subprocess.run(cmd, cwd=cwd, text=True, capture_output=False, check=True)


def query_nvidia_vram() -> tuple[str, int, int] | None:
    """Return (gpu_name, total_mb, free_mb) via nvidia-smi, or None if unavailable."""
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total,memory.free",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
        if not out:
            return None
        first_line = out.splitlines()[0]
        name, total, free = [part.strip() for part in first_line.split(",")]
        return name, int(total), int(free)
    except Exception:
        return None
