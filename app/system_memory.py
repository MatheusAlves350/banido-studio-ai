"""Sondagem compartilhada de memória RAM do sistema (apenas biblioteca padrão)."""
import ctypes
from dataclasses import dataclass
import os
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class SystemMemorySnapshot:
    """Instantâneo da memória física (e commit no Windows) do sistema."""

    total_phys_bytes: int
    avail_phys_bytes: Optional[int]
    memory_load_pct: Optional[int] = None
    total_pagefile_bytes: Optional[int] = None
    avail_pagefile_bytes: Optional[int] = None


class _MEMORYSTATUSEX(ctypes.Structure):
    """Estrutura Win32 MEMORYSTATUSEX para GlobalMemoryStatusEx."""

    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _read_windows_memory() -> Optional[SystemMemorySnapshot]:
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    stat = _MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    if not windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):
        return None
    return SystemMemorySnapshot(
        total_phys_bytes=int(stat.ullTotalPhys),
        avail_phys_bytes=int(stat.ullAvailPhys),
        memory_load_pct=int(stat.dwMemoryLoad),
        total_pagefile_bytes=int(stat.ullTotalPageFile),
        avail_pagefile_bytes=int(stat.ullAvailPageFile),
    )


def _read_proc_meminfo(meminfo_path: Path) -> Optional[SystemMemorySnapshot]:
    if not meminfo_path.is_file():
        return None
    mem_total_kb: Optional[int] = None
    mem_avail_kb: Optional[int] = None
    for line in meminfo_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("MemTotal:"):
            parts = line.split()
            if len(parts) >= 2:
                mem_total_kb = int(parts[1])
        elif line.startswith("MemAvailable:"):
            parts = line.split()
            if len(parts) >= 2:
                mem_avail_kb = int(parts[1])
        if mem_total_kb is not None and mem_avail_kb is not None:
            break
    if mem_total_kb is None or mem_total_kb <= 0:
        return None
    if mem_avail_kb is not None and mem_avail_kb < 0:
        return None
    return SystemMemorySnapshot(
        total_phys_bytes=mem_total_kb * 1024,
        avail_phys_bytes=(mem_avail_kb * 1024) if mem_avail_kb is not None else None,
    )


def get_system_memory(meminfo_path: Path = Path("/proc/meminfo")) -> Optional[SystemMemorySnapshot]:
    """Retorna um snapshot da memória RAM do sistema ou None se não puder ser obtido."""
    try:
        if os.name == "nt":
            return _read_windows_memory()
        return _read_proc_meminfo(meminfo_path)
    except Exception:
        return None
