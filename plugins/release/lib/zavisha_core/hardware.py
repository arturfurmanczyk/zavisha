"""Hardware detection and local model recommendation (read-only; nothing is installed or pulled)."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

from .spec_engine import run_bounded

GIB = 1024 ** 3
GPU_BUDGET = 0.8
CPU_BUDGET = 0.6
NO_FIT = "not enough memory for a local model"


@dataclass
class Hardware:
    ram_gb: float
    vram_gb: float | None
    gpu: str | None


class _MemoryStatusEx(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _total_ram_gb() -> float:
    try:
        if sys.platform == "win32":
            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return 0.0
            return status.ullTotalPhys / GIB
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / GIB
    except (OSError, ValueError, AttributeError):
        return 0.0


def _detect_gpu(run: Callable) -> tuple[str | None, float | None]:
    cmd = ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
    try:
        proc = run(cmd, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None, None
    if getattr(proc, "returncode", 1) != 0:
        return None, None
    best: tuple[str, float] | None = None
    for line in (proc.stdout or "").splitlines():
        name, _, mem = line.rpartition(",")
        try:
            gb = float(mem.strip()) / 1024  # nvidia-smi reports MiB
        except ValueError:
            continue
        if best is None or gb > best[1]:
            best = (name.strip(), gb)
    return (best[0], best[1]) if best else (None, None)


def detect_hardware(run: Callable = run_bounded) -> Hardware:
    gpu, vram = _detect_gpu(run)
    return Hardware(ram_gb=round(_total_ram_gb(), 1), vram_gb=None if vram is None else round(vram, 1), gpu=gpu)


def memory_budget_gb(hw: Hardware) -> float:
    if hw.vram_gb is not None:
        return GPU_BUDGET * hw.vram_gb
    return CPU_BUDGET * hw.ram_gb


def recommend_model(hw: Hardware, pulled: list[dict], catalog: list[dict]) -> tuple[str, str]:
    """(model, reason). Largest pulled model within the budget, else the largest catalog entry within
    it (marked not pulled), else ("", reason)."""
    budget = memory_budget_gb(hw)
    where = f"{hw.vram_gb:g} GB VRAM x {GPU_BUDGET}" if hw.vram_gb is not None else f"{hw.ram_gb:g} GB RAM x {CPU_BUDGET}"
    fitting = [m for m in pulled if m.get("size", 0) / GIB <= budget]
    if fitting:
        best = max(fitting, key=lambda m: m.get("size", 0))
        return best["name"], f"largest pulled model within the {budget:.1f} GB budget ({where})"
    candidates = [m for m in catalog if m.get("min_memory_gb", 0) <= budget]
    if candidates:
        best = max(candidates, key=lambda m: m.get("min_memory_gb", 0))
        return best["name"], f"not pulled; largest catalog model within the {budget:.1f} GB budget ({where})"
    return "", NO_FIT
