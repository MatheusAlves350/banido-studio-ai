"""Auxiliar compartilhado para produzir erros HTTP amigáveis e estruturados na API."""

from typing import Any

from fastapi import HTTPException

from app import friendly_errors


class FriendlyHTTPException(HTTPException):
    """HTTPException com `detail` em português simples e `error_info` completo."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        error_info: dict[str, Any],
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(status_code=status_code, detail=detail, headers=headers)
        self.error_info = error_info


def api_error(
    status_code: int,
    exc_or_msg: BaseException | str | None,
    *,
    fallback_code: str | None = None,
    prefix: str | None = None,
    context_hint: str | None = None,
    error_info: dict[str, Any] | None = None,
    log_label: str | None = None,
    headers: dict[str, str] | None = None,
) -> FriendlyHTTPException:
    """Converte exceção ou texto cru em `FriendlyHTTPException` com log técnico no servidor."""
    if isinstance(error_info, dict) and isinstance(exc_or_msg, str) and exc_or_msg.strip():
        detail = exc_or_msg.strip()
        info = dict(error_info)
        clean_prefix = (prefix or "").strip()
        if clean_prefix and not detail.startswith(clean_prefix):
            detail = f"{clean_prefix} {detail}".strip()
            what = str(info.get("what") or "").strip()
            if what and not what.startswith(clean_prefix):
                info["what"] = f"{clean_prefix} {what}".strip()
    else:
        detail, info = friendly_errors.format_friendly_error(
            exc_or_msg,
            fallback_code=fallback_code,
            prefix=prefix,
            context_hint=context_hint,
        )

    technical = str(info.get("technical") or "").strip()
    if technical and (log_label or status_code >= 500):
        tag = log_label or f"HTTP {status_code}"
        print(f"[API] Erro em {tag}: {technical}", flush=True)

    return FriendlyHTTPException(
        status_code=status_code,
        detail=detail,
        error_info=info,
        headers=headers,
    )
