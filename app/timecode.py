"""Utilitários centrais de parsing e formatação de timestamps HH:MM:SS."""

import math
from typing import Any, Literal

RoundingMode = Literal["truncate", "round"]


def parse_timestamp_to_seconds(value: Any) -> float | None:
    """Converte int, float, string numérica, MM:SS ou HH:MM:SS em segundos.

    Retorna None para entradas inválidas ou não finitas (NaN, Infinity, -Infinity).
    """
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        sec = float(value)
        return sec if math.isfinite(sec) else None
    if not isinstance(value, str):
        return None
    txt = value.strip()
    if not txt:
        return None
    try:
        sec = float(txt)
        return sec if math.isfinite(sec) else None
    except ValueError:
        pass
    parts = txt.split(":")
    try:
        if len(parts) == 3:
            sec = float(parts[0]) * 3600 + float(parts[1]) * 60 + float(parts[2])
        elif len(parts) == 2:
            sec = float(parts[0]) * 60 + float(parts[1])
        else:
            return None
    except ValueError:
        return None
    return sec if math.isfinite(sec) else None


def format_seconds_to_hhmmss(seconds: float, mode: RoundingMode = "truncate") -> str:
    """Formata segundos em HH:MM:SS com piso zero.

    - mode="truncate": trunca frações sem adiantar o relógio (transcrição, áudio, MKV, mosaico).
    - mode="round": arredonda para o segundo mais próximo (YouTube, destaques, miniaturas).
    """
    if mode not in ("truncate", "round"):
        raise ValueError(f"Modo inválido de formatação: {mode!r}")
    if not math.isfinite(seconds):
        total_seconds = 0
    elif mode == "round":
        total_seconds = max(0, int(round(seconds)))
    else:
        total_seconds = max(0, int(seconds))
    hrs = total_seconds // 3600
    mins = (total_seconds % 3600) // 60
    rem = total_seconds % 60
    return f"{hrs:02d}:{mins:02d}:{rem:02d}"
