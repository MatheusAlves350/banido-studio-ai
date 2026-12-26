import re
import secrets
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from fastapi import FastAPI, Request
from fastapi.exception_handlers import (
    http_exception_handler as default_http_exception_handler,
    request_validation_exception_handler as default_validation_exception_handler,
)
from fastapi.exceptions import RequestValidationError
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from app import friendly_errors, security

from app.config import (
    OBS_RECORDINGS_DIR,
    DATABASE_DIR,
    VOICE_BANK_DIR,
    CLIPS_DIR,
    SERVER_HOST,
    SERVER_PORT,
    ALLOWED_HOSTS,
    ACCESS_PASSWORD,
)
from app.database import init_db, startup_maintenance, sync_obs_videos
from app.worker_control import (
    ACTIVE_PROCESSES,
    API_AUTH_TOKEN,
    AUDIO_NORM_CHECK_CACHE,
    PROCESS_LOCK,
    _cleanup_boot_log,
    kill_process_tree,
)
from app import queue_manager
from app import updater  # noqa: F401 (testes acessam app.main.updater)
from app.routers import (
    videos,
    processing,
    media,
    voices,
    ai,
    settings,
    setup,
    update,
    diagnostics,
    env_settings,
    glossary,
    transcript,
    backup as backup_routes,
    notify,
    queue,
    obs,
)
from app import backup


@asynccontextmanager
async def lifespan(app: FastAPI):
    startup_maintenance()
    if security.is_network_mode(SERVER_HOST):
        if ACCESS_PASSWORD:
            print(f"[SEGURANÇA] Servidor aberto na rede ({SERVER_HOST}): acesso protegido por senha.", flush=True)
        else:
            print(f"[SEGURANÇA] {security.NO_PASSWORD_MESSAGE}", flush=True)
        if ALLOWED_HOSTS == ["*"]:
            print(
                "[SEGURANÇA] Aviso: validação do cabeçalho Host está em modo curinga (*). "
                "Defina BANIDO_ALLOWED_HOSTS no .env (ex.: IP ou hostname da rede) para restringir os hosts aceitos.",
                flush=True,
            )
    AUDIO_NORM_CHECK_CACHE.clear()
    sync_obs_videos(OBS_RECORDINGS_DIR)
    # F4: backup automático semanal, em segundo plano para não atrasar a abertura
    threading.Thread(target=backup.maybe_auto_backup, daemon=True, name="auto-backup").start()
    queue_manager.start_scheduler()
    yield
    # No encerramento do servidor, mata workers ativos para não deixar processos zumbis
    with PROCESS_LOCK:
        active_items = list(ACTIVE_PROCESSES.items())
        ACTIVE_PROCESSES.clear()
    for _vid, info in active_items:
        proc = info.get("proc")
        job_obj = info.get("job_object")
        if proc and proc.poll() is None:
            kill_process_tree(proc.pid, job_object=job_obj, proc=proc, wait_timeout=5.0)
        elif job_obj is not None:
            try:
                job_obj.close()
            except Exception:
                pass
        _cleanup_boot_log(info, append_to_job_log=False)


init_db()
app = FastAPI(title="Banido Studio AI", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

_RAW_EXCEPTION_DETAIL_RE = re.compile(
    r"(?:Traceback|JSONDecodeError|Expecting value|Unterminated string|"
    r"\b(?:ValueError|TypeError|KeyError|AttributeError|RuntimeError|OSError|PermissionError|FileNotFoundError)\s*:|"
    r"\[(?:Errno|WinError)\s+\d+\]|"
    r"Erro ao interpretar resposta do Claude:|"
    r"CUDA out of memory|No space left on device)",
    re.IGNORECASE,
)


def _is_api_path(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def _normalize_detail_text(detail: Any, fallback: str = "") -> str:
    if isinstance(detail, str):
        return detail.strip() or fallback
    if detail is None:
        return fallback
    return str(detail).strip() or fallback


def _build_api_error_content(
    status_code: int,
    raw_detail: Any,
    *,
    preserve_domain_4xx: bool = False,
) -> dict[str, Any]:
    raw_text = _normalize_detail_text(raw_detail, f"Erro HTTP {status_code}.")
    info = friendly_errors.explain(raw_text)

    if preserve_domain_4xx and 400 <= status_code < 500:
        is_raw_technical = bool(_RAW_EXCEPTION_DETAIL_RE.search(raw_text))
        if is_raw_technical:
            detail = f"{info['what']} {info['todo']}"
        else:
            detail = raw_text
            if not info["known"]:
                info = {
                    **info,
                    "what": raw_text,
                    "todo": "Confira os dados e tente novamente.",
                    "report": False,
                }
    else:
        detail = f"{info['what']} {info['todo']}"

    return {"detail": detail, "error_info": info}


@app.exception_handler(StarletteHTTPException)
async def api_http_exception_handler(request: Request, exc: StarletteHTTPException):
    if not _is_api_path(request):
        return await default_http_exception_handler(request, exc)
    content = _build_api_error_content(
        exc.status_code,
        exc.detail,
        preserve_domain_4xx=True,
    )
    return JSONResponse(status_code=exc.status_code, content=content, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def api_validation_exception_handler(request: Request, exc: RequestValidationError):
    if not _is_api_path(request):
        return await default_validation_exception_handler(request, exc)
    parts: list[str] = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in (err.get("loc") or ()))
        msg = str(err.get("msg") or "valor inválido")
        parts.append(f"{loc}: {msg}" if loc else msg)
    technical = "; ".join(parts) or str(exc)
    what = "Os dados enviados estão incompletos ou em formato inválido."
    todo = "Revise os campos preenchidos e tente de novo."
    error_info = {
        "known": True,
        "code": "dados_invalidos",
        "what": what,
        "todo": todo,
        "report": False,
        "technical": technical,
    }
    return JSONResponse(
        status_code=422,
        content={"detail": f"{what} {todo}", "error_info": error_info},
    )


@app.exception_handler(Exception)
async def api_unhandled_exception_handler(request: Request, exc: Exception):
    if not _is_api_path(request):
        raise exc
    raw_text = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
    print(f"[API] Erro inesperado em {request.method} {request.url.path}: {raw_text}", flush=True)
    content = _build_api_error_content(500, raw_text, preserve_domain_4xx=False)
    return JSONResponse(status_code=500, content=content)


@app.middleware("http")
async def csrf_and_token_guard(request: Request, call_next):
    path = request.url.path
    method = request.method.upper()
    needs_token = path.startswith("/api/") or (path == "/logout" and method == "POST")
    if needs_token:
        provided = request.headers.get("X-Banido-Token", "")
        if not provided and method in ("GET", "HEAD") and path.startswith("/api/video/preview/"):
            provided = request.query_params.get("token", "")
        if not provided or not secrets.compare_digest(provided.encode("utf-8"), API_AUTH_TOKEN.encode("utf-8")):
            msg = "Token de sessão/CSRF inválido ou ausente. Recarregue a página."
            content = (
                _build_api_error_content(403, msg, preserve_domain_4xx=True)
                if path.startswith("/api/")
                else {"detail": msg}
            )
            return JSONResponse(status_code=403, content=content)
    return await call_next(request)


@app.middleware("http")
async def network_access_guard(request: Request, call_next):
    """Quando o servidor escuta na rede (BANIDO_HOST não local), exige senha de acesso."""
    if not security.is_network_mode(SERVER_HOST):
        return await call_next(request)

    path = request.url.path
    if not ACCESS_PASSWORD:
        content = (
            _build_api_error_content(403, security.NO_PASSWORD_MESSAGE, preserve_domain_4xx=True)
            if path.startswith("/api/")
            else {"detail": security.NO_PASSWORD_MESSAGE}
        )
        return JSONResponse(status_code=403, content=content)

    if path in ("/login", "/logout"):
        return await call_next(request)
    if security.is_valid_session(request.cookies.get(security.SESSION_COOKIE)):
        return await call_next(request)

    if path.startswith("/api/"):
        return JSONResponse(
            status_code=401,
            content=_build_api_error_content(401, "Acesso negado. Faça login em /login.", preserve_domain_4xx=True),
        )
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/login", status_code=303)


@app.get("/login")
def login_page():
    return HTMLResponse(content=security.login_page_html(), headers={"Cache-Control": "no-store"})


@app.post("/login")
async def login_submit(request: Request):
    from fastapi.responses import RedirectResponse

    client_id = request.client.host if request.client else "?"
    if security.login_blocked(client_id):
        return HTMLResponse(content=security.login_page_html("Muitas tentativas. Aguarde 1 minuto."), status_code=429)
    password = security.parse_login_body(await request.body())
    if not security.check_password(password, ACCESS_PASSWORD):
        security.register_login_failure(client_id)
        return HTMLResponse(content=security.login_page_html("Senha incorreta."), status_code=401)

    security.clear_login_failures(client_id)
    resp = RedirectResponse(url="/", status_code=303)
    resp.set_cookie(
        security.SESSION_COOKIE,
        security.make_session_value(),
        max_age=security.SESSION_MAX_AGE_SEC,
        httponly=True,
        samesite="strict",
        path="/",
    )
    return resp


@app.post("/logout")
def logout(request: Request):
    from fastapi.responses import RedirectResponse

    security.revoke_session(request.cookies.get(security.SESSION_COOKIE))
    resp = RedirectResponse(url="/login", status_code=303)
    resp.delete_cookie(security.SESSION_COOKIE, path="/")
    return resp


# Montar diretórios de arquivos estáticos
static_dir = Path(__file__).parent / "static"
static_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")

mosaics_dir = DATABASE_DIR / "mosaics"
mosaics_dir.mkdir(parents=True, exist_ok=True)
app.mount("/mosaics", StaticFiles(directory=str(mosaics_dir)), name="mosaics")
app.mount("/vozes_amigos", StaticFiles(directory=str(VOICE_BANK_DIR)), name="vozes_amigos")
app.mount("/cortes", StaticFiles(directory=str(CLIPS_DIR)), name="cortes")


@app.get("/")
def get_index():
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    meta_tag = f'<meta name="banido-token" content="{API_AUTH_TOKEN}">'
    if "<head>" in html:
        html = html.replace("<head>", f"<head>\n    {meta_tag}", 1)
    else:
        html = meta_tag + html
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store"})


# As rotas da API ficam em app/routers/. A ordem abaixo é a mesma de antes da separação.
for _modulo in (
    videos,
    processing,
    media,
    voices,
    ai,
    settings,
    setup,
    update,
    diagnostics,
    env_settings,
    glossary,
    transcript,
    backup_routes,
    notify,
    queue,
    obs,
):
    app.include_router(_modulo.router)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.main:app", host=SERVER_HOST, port=SERVER_PORT)
