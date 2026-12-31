"""
Assistente de primeira configuração.

Na primeira abertura do painel, o usuário informa o essencial (pasta das gravações do OBS, nome do
apresentador e do canal, chave do Gemini) sem editar o arquivo .env à mão. Este módulo valida as
respostas e grava os valores no .env (preservando comentários e as demais linhas).
"""

import os
import re
import subprocess  # noqa: F401 - mantido para compatibilidade com monkeypatch em testes
import sys
import tempfile
import threading
from pathlib import Path

from app.win_subproc import run_silent

from app.config import PROJECT_ROOT
from app.win_fs import safe_replace_windows, safe_unlink_windows

ENV_PATH = PROJECT_ROOT / ".env"
SETUP_DONE_KEY = "setup_done"
MAX_NAME_LEN = 60
FOLDER_MISSING_ERROR_PREFIX = "A pasta informada não existe:"
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FORBIDDEN_ENV_CHARS = ("\r", "\n", "\x00")
_FOLDER_PICKER_LOCK = threading.Lock()


class FolderPickerBusyError(RuntimeError):
    """Levantado quando já existe uma janela de seleção de pasta aberta."""


def _has_forbidden_env_chars(text: str) -> bool:
    return any(ch in text for ch in _FORBIDDEN_ENV_CHARS)


def is_missing_folder_error(error: str) -> bool:
    return FOLDER_MISSING_ERROR_PREFIX in (error or "")


def clean_name(raw: str | None, default: str) -> str:
    """Nome curto e seguro para o .env: sem quebras de linha, aspas ou '#'."""
    text = re.sub(r"[\r\n\t\"'#]", " ", raw or "")
    text = re.sub(r"\s+", " ", text).strip()[:MAX_NAME_LEN].strip()
    return text or default


def validate_folder(raw: str | None, create_if_missing: bool = False) -> tuple[Path | None, str]:
    """Aceita só caminho completo. Só cria a pasta se create_if_missing=True. Devolve (pasta, mensagem de erro)."""
    if raw and _has_forbidden_env_chars(raw):
        return None, "O caminho da pasta não pode conter quebras de linha ou caracteres de controle."
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        return None, "Informe a pasta onde o OBS salva as gravações."
    path = Path(text).expanduser()
    if not path.is_absolute():
        return None, "Informe o caminho completo da pasta, por exemplo E:\\Videos\\OBS."
    try:
        exists = path.exists()
    except OSError as e:
        return None, f"Não consegui acessar essa pasta: {e}"
    if not exists:
        if not create_if_missing:
            return None, f"{FOLDER_MISSING_ERROR_PREFIX} {path}"
        try:
            path.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return None, f"Não consegui acessar ou criar essa pasta: {e}"
    if not path.is_dir():
        return None, "O caminho informado não é uma pasta."
    return path.resolve(), ""


def _format_value(value: str) -> str:
    if _has_forbidden_env_chars(value):
        raise ValueError("Valor do .env não pode conter quebras de linha ou caractere NUL.")
    normalized = value if value.startswith("\\\\") else value.replace("\\", "/")
    return '"' + normalized.replace('"', "") + '"'


def upsert_env(updates: dict[str, str], path: Path | None = None) -> None:
    """Atualiza (ou acrescenta) chaves no .env sem mexer em comentários e nas outras linhas."""
    pending: dict[str, str] = {}
    for key, value in updates.items():
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"Chave do .env inválida: {key!r}")
        pending[key] = _format_value(value)

    env_path = path or ENV_PATH
    lines = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    out = []
    for line in lines:
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        line_key = match.group(1) if match else None
        if line_key in pending:
            out.append(f"{line_key}={pending.pop(line_key)}")
        else:
            out.append(line)
    for key, formatted_value in pending.items():
        out.append(f"{key}={formatted_value}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(env_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(out) + "\n")
        safe_replace_windows(tmp_name, env_path)
    except Exception:
        try:
            safe_unlink_windows(tmp_name, missing_ok=True)
        except OSError:
            pass
        raise


_PT_ACCENTED_CHARS = frozenset("áàâãéêíóôõúüçÁÀÂÃÉÊÍÓÔÕÚÜÇºª")


def _score_decoded_text(text: str) -> int:
    score = 0
    for ch in text:
        if ord(ch) < 128:
            continue
        if ch in _PT_ACCENTED_CHARS:
            score += 3
        elif ch.isalpha():
            score += 1
        else:
            score -= 2
    return score


def _decode_subprocess_stderr(raw: bytes) -> str:
    """Decodifica stderr tentando UTF-8 estrito antes de cp1252 e cp850, com fallback replace."""
    if not raw:
        return ""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass

    candidates: list[tuple[int, str]] = []
    for encoding in ("cp1252", "cp850"):
        try:
            decoded = raw.decode(encoding)
        except UnicodeDecodeError:
            continue
        candidates.append((_score_decoded_text(decoded), decoded))
    if candidates:
        return max(candidates, key=lambda item: item[0])[1]
    return raw.decode("utf-8", errors="replace")


def pick_folder_windows(title: str = "Escolha a pasta") -> str:
    """Abre a janela nativa moderna de pastas do Windows em primeiro plano. Vazio se cancelar."""
    if os.name != "nt":
        return ""
    if not _FOLDER_PICKER_LOCK.acquire(blocking=False):
        raise FolderPickerBusyError("Já existe uma janela de seleção de pasta aberta. Feche ou conclua a janela atual.")
    out_path = ""
    try:
        fd, out_path = tempfile.mkstemp(prefix="banido_folder_picker_", suffix=".txt")
        os.close(fd)
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["BANIDO_DIALOG_TITLE"] = str(title or "Escolha a pasta")
        env["BANIDO_DIALOG_OUT"] = out_path
        res = run_silent(
            [sys.executable, "-m", "app.win_folder_picker"],
            env=env,
            cwd=str(PROJECT_ROOT),
            capture_output=True,
            timeout=600,
        )
        returncode = getattr(res, "returncode", 0)
        if returncode != 0:
            raw_stderr = getattr(res, "stderr", None) or b""
            stderr = (
                raw_stderr.strip() if isinstance(raw_stderr, str) else _decode_subprocess_stderr(raw_stderr).strip()
            )
            raise RuntimeError(stderr or f"Seletor de pastas retornou código {returncode}.")
        try:
            with open(out_path, encoding="utf-8-sig") as fh:
                return fh.read().strip()
        except FileNotFoundError:
            return ""
    finally:
        if out_path:
            try:
                os.unlink(out_path)
            except OSError:
                pass
        _FOLDER_PICKER_LOCK.release()
