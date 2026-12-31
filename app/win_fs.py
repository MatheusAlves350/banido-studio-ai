"""Utilitários seguros de sistema de arquivos para o Windows.

Centraliza operações de substituição, renomeação e remoção com retentativa
e backoff exponencial curto para erros transitórios de bloqueio no Windows
(ex.: Windows Defender, Explorer ou player com o arquivo aberto: WinError 5
e WinError 32), sem mascarar falhas reais (ENOSPC, FileNotFoundError, etc.)
e sem introduzir atrasos desnecessários em Linux/macOS.
"""

from __future__ import annotations

import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar, Union

PathLikeStr = Union[str, os.PathLike[str]]
_T = TypeVar("_T")

# Códigos WinError transitórios causados por antivírus, indexador ou player:
# 5  = ERROR_ACCESS_DENIED
# 32 = ERROR_SHARING_VIOLATION
TRANSIENT_WINDOWS_ERRORS = frozenset({5, 32})

DEFAULT_MAX_ATTEMPTS = 6
DEFAULT_INITIAL_DELAY = 0.05
DEFAULT_MAX_DELAY = 0.8
DEFAULT_BACKOFF_FACTOR = 2.0
DEFAULT_MAX_TOTAL_WAIT = 3.0


def is_windows_lock_error(exc: BaseException) -> bool:
    """Retorna True apenas quando a exceção representa bloqueio transitório no Windows.

    - Propaga imediatamente falhas não transitórias como FileNotFoundError,
      ENOSPC (disco cheio), IsADirectoryError ou diretórios inexistentes.
    - No Linux/macOS, retorna True apenas se a exceção carregar ``winerror``
      em ``{5, 32}`` (útil em testes), preservando semântica POSIX sem atrasos.
    - No Windows (``os.name == "nt"``), aceita ``winerror`` em ``{5, 32}`` ou
      ``PermissionError`` sem ``winerror`` explícito.
    """
    if not isinstance(exc, OSError):
        return False
    if isinstance(exc, (FileNotFoundError, IsADirectoryError, NotADirectoryError)):
        return False

    winerror = getattr(exc, "winerror", None)
    if winerror is not None:
        return int(winerror) in TRANSIENT_WINDOWS_ERRORS

    if os.name == "nt" and isinstance(exc, PermissionError):
        return True

    return False


def _retry_windows_fs(
    operation: Callable[[], _T],
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    initial_delay: float = DEFAULT_INITIAL_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    backoff_factor: float = DEFAULT_BACKOFF_FACTOR,
    max_total_wait: float = DEFAULT_MAX_TOTAL_WAIT,
) -> _T:
    attempts = max(1, int(max_attempts))
    delay = max(0.0, float(initial_delay))
    cap_delay = max(0.0, float(max_delay))
    factor = max(1.0, float(backoff_factor))
    wait_budget = max(0.0, float(max_total_wait))
    waited = 0.0

    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except OSError as exc:
            if attempt >= attempts or not is_windows_lock_error(exc):
                raise
            remaining = wait_budget - waited
            if remaining <= 0.0:
                raise
            sleep_for = min(delay, cap_delay, remaining)
            if sleep_for > 0.0:
                time.sleep(sleep_for)
                waited += sleep_for
            delay = min(delay * factor, cap_delay) if delay > 0.0 else 0.0

    # Inalcançável, mantido para o verificador de tipos.
    return operation()


def safe_replace_windows(
    src: PathLikeStr,
    dst: PathLikeStr,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    initial_delay: float = DEFAULT_INITIAL_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    backoff_factor: float = DEFAULT_BACKOFF_FACTOR,
    max_total_wait: float = DEFAULT_MAX_TOTAL_WAIT,
) -> Path:
    """Substitui ``dst`` por ``src`` de forma atômica, com retentativa para bloqueios no Windows."""
    _retry_windows_fs(
        lambda: os.replace(src, dst),
        max_attempts=max_attempts,
        initial_delay=initial_delay,
        max_delay=max_delay,
        backoff_factor=backoff_factor,
        max_total_wait=max_total_wait,
    )
    return Path(dst)


def safe_rename_windows(
    src: PathLikeStr,
    dst: PathLikeStr,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    initial_delay: float = DEFAULT_INITIAL_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    backoff_factor: float = DEFAULT_BACKOFF_FACTOR,
    max_total_wait: float = DEFAULT_MAX_TOTAL_WAIT,
) -> Path:
    """Renomeia ``src`` para ``dst`` com retentativa para bloqueios transitórios no Windows."""
    _retry_windows_fs(
        lambda: os.rename(src, dst),
        max_attempts=max_attempts,
        initial_delay=initial_delay,
        max_delay=max_delay,
        backoff_factor=backoff_factor,
        max_total_wait=max_total_wait,
    )
    return Path(dst)


def safe_unlink_windows(
    path: PathLikeStr,
    *,
    missing_ok: bool = True,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    initial_delay: float = DEFAULT_INITIAL_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    backoff_factor: float = DEFAULT_BACKOFF_FACTOR,
    max_total_wait: float = DEFAULT_MAX_TOTAL_WAIT,
) -> bool:
    """Remove ``path`` com retentativa para bloqueios transitórios no Windows.

    Retorna ``True`` se o arquivo foi removido ou ``False`` se não existia (com ``missing_ok=True``).
    """

    def _do_unlink() -> bool:
        try:
            os.unlink(path)
            return True
        except FileNotFoundError:
            if missing_ok:
                return False
            raise

    return _retry_windows_fs(
        _do_unlink,
        max_attempts=max_attempts,
        initial_delay=initial_delay,
        max_delay=max_delay,
        backoff_factor=backoff_factor,
        max_total_wait=max_total_wait,
    )


def safe_rmtree_windows(
    path: PathLikeStr,
    *,
    missing_ok: bool = True,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    initial_delay: float = DEFAULT_INITIAL_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
    backoff_factor: float = DEFAULT_BACKOFF_FACTOR,
    max_total_wait: float = DEFAULT_MAX_TOTAL_WAIT,
) -> bool:
    """Remove o diretório ``path`` recursivamente com retentativa para bloqueios transitórios no Windows.

    Retorna ``True`` se a pasta foi removida ou ``False`` se não existia (com ``missing_ok=True``).
    """

    def _do_rmtree() -> bool:
        try:
            shutil.rmtree(path)
            return True
        except FileNotFoundError:
            if missing_ok:
                return False
            raise

    return _retry_windows_fs(
        _do_rmtree,
        max_attempts=max_attempts,
        initial_delay=initial_delay,
        max_delay=max_delay,
        backoff_factor=backoff_factor,
        max_total_wait=max_total_wait,
    )
