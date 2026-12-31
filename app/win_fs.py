"""Utilitários seguros de sistema de arquivos para o Windows.

Centraliza operações de substituição, renomeação e remoção com retentativa
e backoff exponencial curto para erros transitórios de bloqueio no Windows
(ex.: Windows Defender, Explorer ou player com o arquivo aberto: WinError 5
e WinError 32), sem mascarar falhas reais (ENOSPC, FileNotFoundError, etc.)
e sem introduzir atrasos desnecessários em Linux/macOS.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar, Union

PathLikeStr = Union[str, os.PathLike[str]]
_T = TypeVar("_T")

WINDOWS_MAX_PATH_LEN = 259

_SHORT_TEMP_TAGS: dict[str, str] = {
    "audio_norm": "an",
    "audio_norm_err": "an",
    "chapters": "ch",
    "strip_backup": "sb",
}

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


def build_short_temp_path(
    target_path: PathLikeStr,
    tag: str,
    ext: str,
    max_path_len: int = WINDOWS_MAX_PATH_LEN,
    *,
    legacy_name: str | None = None,
) -> Path:
    """Gera um caminho temporário na mesma pasta respeitando ``max_path_len`` (padrão 259).

    Mantém o nome temporário legado quando o caminho completo couber em ``max_path_len``.
    Quando ultrapassar, usa um nome curto determinístico com hash SHA-256 de 8 dígitos
    hexadecimais do nome do arquivo (ex.: ``.b_<hash8>_an_tmp.mkv``).
    """
    target = Path(target_path)
    tag_clean = str(tag or "").strip("._ ")
    ext_clean = str(ext or "")

    if legacy_name is not None:
        legacy_path = target.with_name(legacy_name)
    elif tag_clean:
        legacy_path = target.with_name(f".{target.stem}.{tag_clean}{ext_clean}")
    else:
        legacy_path = target.with_name(f".{target.name}{ext_clean}")

    if len(str(legacy_path)) <= max_path_len:
        return legacy_path

    hash8 = hashlib.sha256(target.name.encode("utf-8")).hexdigest()[:8]
    short_tag = _SHORT_TEMP_TAGS.get(tag_clean, tag_clean[:4]) if tag_clean else ""
    short_name = f".b_{hash8}_{short_tag}{ext_clean}" if short_tag else f".b_{hash8}{ext_clean}"
    short_path = target.with_name(short_name)

    if (
        len(str(short_path)) > max_path_len
        and short_tag
        and not ext_clean.lower().endswith("_tmp.mkv")
        and not ext_clean.lower().endswith(".log")
    ):
        short_path = target.with_name(f".b_{hash8}{ext_clean}")

    if len(str(short_path)) > max_path_len:
        parent_len = len(str(target.parent))
        raise OSError(
            f"Caminho da pasta muito longo ({parent_len} caracteres; limite do Windows: {max_path_len}). "
            "Mova a gravação para uma pasta com nome mais curto e tente novamente."
        )

    return short_path


def safe_write_text_windows(
    dst: PathLikeStr,
    text: str,
    encoding: str = "utf-8",
    max_path_len: int = WINDOWS_MAX_PATH_LEN,
) -> Path:
    """Grava texto de forma atômica usando temporário curto, validação de tamanho e ``safe_replace_windows()``."""
    dst_path = Path(dst)
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    uid = uuid.uuid4().hex[:4]
    tmp_path = build_short_temp_path(
        dst_path,
        uid,
        ".tmp",
        max_path_len=max_path_len,
        legacy_name=f".{dst_path.name}.{uid}.tmp",
    )
    try:
        with open(tmp_path, "w", encoding=encoding) as f:
            f.write(text)
            f.flush()
        if not tmp_path.exists() or tmp_path.stat().st_size <= 0:
            raise OSError(f"Arquivo temporário vazio ou truncado: {tmp_path}")
        return safe_replace_windows(tmp_path, dst_path)
    except Exception:
        safe_unlink_windows(tmp_path, missing_ok=True)
        raise
