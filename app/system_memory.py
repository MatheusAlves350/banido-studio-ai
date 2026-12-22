"""Sondagem compartilhada de memória RAM do sistema (apenas biblioteca padrão)."""
import ctypes
from dataclasses import dataclass
import os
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


def get_system_memory() -> Optional[SystemMemorySnapshot]:
    """Retorna um snapshot da memória RAM no Windows ou None se não puder ser obtido."""
    try:
        if os.name == "nt":
            return _read_windows_memory()
        return None
    except Exception:
        return None
