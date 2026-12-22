"""
Proteções de acesso do Banido Studio AI.

- Acesso pela rede (BANIDO_HOST diferente de 127.0.0.1/localhost): exige senha
  (BANIDO_ACCESS_PASSWORD) com cookie de sessão HttpOnly/SameSite=Strict. Sem senha, nega tudo.
- Limpeza da pasta de prévias de áudio (evita encher o disco).

O token X-Banido-Token (CSRF) continua separado, em app/main.py: ele protege contra outros
SITES; a senha protege contra outras PESSOAS da mesma rede.
"""
import hashlib
import hmac
import html
import secrets
import threading
import time
from pathlib import Path
from typing import Dict, List, Optional, Union
from urllib.parse import parse_qs

LOCAL_BIND_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
SESSION_COOKIE = "banido_session"
SESSION_MAX_AGE_SEC = 7 * 24 * 3600
SESSION_MAX_ACTIVE = 256
LOGIN_MAX_FAILURES = 5
LOGIN_WINDOW_SEC = 60

# Sessões ativas em memória (token -> timestamp de expiração). Reiniciar o servidor encerra todas.
_SESSIONS: Dict[str, float] = {}
_SESSIONS_LOCK = threading.Lock()
_FAILURES: Dict[str, List[float]] = {}


def is_network_mode(server_host: str) -> bool:
    return str(server_host or "").strip().lower() not in LOCAL_BIND_HOSTS


def _prune_expired_sessions_locked(now: float) -> None:
    expired = [tok for tok, exp in _SESSIONS.items() if exp <= now]
    for tok in expired:
        _SESSIONS.pop(tok, None)


def make_session_value(now: Optional[float] = None) -> str:
    current = time.time() if now is None else now
    token = secrets.token_urlsafe(32)
    with _SESSIONS_LOCK:
        _prune_expired_sessions_locked(current)
        _SESSIONS[token] = current + SESSION_MAX_AGE_SEC
        while len(_SESSIONS) > SESSION_MAX_ACTIVE:
            oldest = next(iter(_SESSIONS))
            _SESSIONS.pop(oldest, None)
    return token


def is_valid_session(cookie_value: Optional[str], now: Optional[float] = None) -> bool:
    if not cookie_value or not isinstance(cookie_value, str) or not cookie_value.isascii():
        return False
    current = time.time() if now is None else now
    with _SESSIONS_LOCK:
        _prune_expired_sessions_locked(current)
        exp = _SESSIONS.get(cookie_value)
        return exp is not None and exp > current


def revoke_session(cookie_value: Optional[str]) -> None:
    if not cookie_value or not isinstance(cookie_value, str):
        return
    with _SESSIONS_LOCK:
        _SESSIONS.pop(cookie_value, None)


def check_password(provided: str, expected: str) -> bool:
    if not expected:
        return False
    a = hashlib.sha256(provided.encode("utf-8")).digest()
    b = hashlib.sha256(expected.encode("utf-8")).digest()
    return hmac.compare_digest(a, b)


def login_blocked(client_id: str, now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    recent = [t for t in _FAILURES.get(client_id, []) if now - t < LOGIN_WINDOW_SEC]
    _FAILURES[client_id] = recent
    return len(recent) >= LOGIN_MAX_FAILURES


def register_login_failure(client_id: str, now: Optional[float] = None) -> None:
    _FAILURES.setdefault(client_id, []).append(time.time() if now is None else now)


def clear_login_failures(client_id: str) -> None:
    _FAILURES.pop(client_id, None)


def parse_login_body(raw: bytes) -> str:
    try:
        return (parse_qs(raw.decode("utf-8")).get("password") or [""])[0]
    except Exception:
        return ""


def login_page_html(message: str = "") -> str:
    msg = f'<p class="err">{html.escape(message)}</p>' if message else ""
    return f"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Banido Studio AI - Acesso</title>
<style>
body{{font-family:system-ui,sans-serif;background:#111;color:#eee;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}}
form{{background:#1b1b1b;border:1px solid #333;border-radius:8px;padding:24px;width:min(340px,90vw)}}
h1{{font-size:18px;margin:0 0 6px}} p{{font-size:13px;color:#aaa;margin:0 0 14px}}
label{{display:block;font-size:13px;font-weight:600;color:#e4e4e7;margin:0 0 6px}}
input,button{{width:100%;box-sizing:border-box;padding:10px;border-radius:6px;border:1px solid #828b98;font-size:14px}}
input{{background:#0e0e0e;color:#eee;margin-bottom:10px}} button{{background:#2d6cdf;border-color:#2d6cdf;color:#fff;cursor:pointer}}
:focus-visible{{outline:2px solid #f0be4a;outline-offset:2px}}
.err{{color:#ff8a80}}
.login-notice{{margin-top:12px;margin-bottom:0;font-size:11px;color:#a0a6ae}}
</style></head><body>
<main>
<form method="post" action="/login">
<h1>Banido Studio AI</h1>
<p>Este servidor está aberto na rede. Digite a senha definida em <code>BANIDO_ACCESS_PASSWORD</code>.</p>
{msg}
<label for="login-password">Senha de acesso</label>
<input id="login-password" type="password" name="password" placeholder="Digite a senha" autocomplete="current-password" autofocus required>
<button type="submit">Entrar</button>
<p class="login-notice">Conexão local HTTP (sem criptografia TLS): use apenas na sua rede privada/confiável.</p>
</form></main></body></html>"""


NO_PASSWORD_MESSAGE = (
    "Acesso pela rede bloqueado: o servidor foi iniciado em um endereço de rede "
    "(BANIDO_HOST) sem senha. Defina BANIDO_ACCESS_PASSWORD no arquivo .env, ou use "
    "BANIDO_HOST=127.0.0.1 para uso apenas neste computador."
)


def prune_directory(directory: Path, max_bytes: int = 200 * 1024 * 1024, keep_newest: int = 10) -> int:
    """Apaga os arquivos mais antigos de `directory` até ficar abaixo de `max_bytes`. Retorna quantos apagou."""
    try:
        entries = list(directory.iterdir())
    except OSError:
        return 0
    stats: list[tuple[float, int, Path]] = []
    for p in entries:
        try:
            if not p.is_file():
                continue
            st = p.stat()
            stats.append((st.st_mtime, st.st_size, p))
        except OSError:
            continue
    stats.sort(key=lambda item: item[0], reverse=True)
    total = sum(size for _, size, _ in stats)
    removed = 0
    for _, _, p in reversed(stats[keep_newest:]):  # do mais antigo para o mais novo
        if total <= max_bytes:
            break
        try:
            size = p.stat().st_size
            p.unlink()
            total -= size
            removed += 1
        except OSError:
            pass
    return removed


def resolve_contained_path(raw_path: Optional[Union[str, Path]], allowed_root: Path) -> Optional[Path]:
    """Resolve `raw_path` e devolve o Path somente se estiver estritamente dentro de `allowed_root`.

    Retorna None para caminhos vazios, inválidos, o próprio diretório raiz ou qualquer alvo
    (incluindo symlinks) que resolva fora de `allowed_root`.
    """
    if not raw_path:
        return None
    raw_str = str(raw_path).strip()
    if not raw_str:
        return None
    try:
        root = Path(allowed_root).resolve()
        target = Path(raw_str).resolve()
    except (OSError, RuntimeError, ValueError):
        return None
    if target == root or not target.is_relative_to(root):
        return None
    return target

