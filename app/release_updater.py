"""
Atualização para quem instalou pelo BanidoStudio-Setup.exe (sem pasta .git).

A versão instalada fica no arquivo VERSION (gravado pelo build da release). O painel consulta
`releases/latest` do GitHub, compara com a versão instalada e, se houver uma nova, baixa o
BanidoStudio-Setup.exe e o executa em modo silencioso. O instalador preserva o .env e a pasta de dados.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any
from collections.abc import Callable

from app.config import PROJECT_ROOT
from app.win_fs import safe_replace_windows

ASSET_NAME = "BanidoStudio-Setup.exe"
SHA256_ASSET_NAME = ASSET_NAME + ".sha256"
_UA = {"Accept": "application/vnd.github+json", "User-Agent": "banido-studio-updater"}


def read_installed_version(root: Path | None = None) -> str:
    """Versão gravada em VERSION (ex.: '0.1.1'); vazio se este não for um build do instalador."""
    try:
        return ((root or PROJECT_ROOT) / "VERSION").read_text(encoding="utf-8").strip().lstrip("vV")
    except Exception:
        return ""


def parse_version(text: str) -> tuple[int, ...]:
    base = str(text or "").strip().lstrip("vV").split("-")[0]
    nums = [int(n) for n in re.findall(r"\d+", base)][:4]
    return tuple(nums + [0] * (4 - len(nums)))


def is_newer(latest: str, installed: str) -> bool:
    return parse_version(latest) > parse_version(installed)


MAX_CHANGES = 80
_HEADINGS_CHANGES = ("what's changed", "o que mudou", "mudanças", "novidades")


def summarize_release_notes(body: str) -> list[str]:
    """
    Lista de mudanças em texto simples, tirada das notas da release (a lista "What's Changed" que o GitHub gera).
    Tira o " by @usuario in <link>" do fim de cada linha e ignora o texto de instalação e o "Full Changelog".
    """
    lines = (body or "").replace("\r", "").split("\n")
    start = 0
    for i, line in enumerate(lines):
        if line.lstrip("# ").strip().lower() in _HEADINGS_CHANGES and line.lstrip().startswith("#"):
            start = i + 1
            break
    out: list[str] = []
    for line in lines[start:]:
        text = line.strip()
        if not text.startswith(("* ", "- ")):
            continue
        item = re.sub(r"\s+by @\S+ in https?://\S+\s*$", "", text[2:].strip())
        item = re.sub(r"\s+by @\S+\s*$", "", item).strip()
        if item and item not in out:
            out.append(item)
        if len(out) >= MAX_CHANGES:
            break
    return out


def fetch_latest_release(repo: str) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{repo}/releases/latest"
    req = urllib.request.Request(url, headers=_UA)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    asset_url, asset_size, sha256_url = "", 0, ""
    for asset in data.get("assets") or []:
        if asset.get("name") == ASSET_NAME:
            asset_url = asset.get("browser_download_url") or ""
            asset_size = int(asset.get("size") or 0)
        elif asset.get("name") == SHA256_ASSET_NAME:
            sha256_url = asset.get("browser_download_url") or ""
    tag = str(data.get("tag_name") or "")
    return {
        "tag": tag,
        "version": tag.lstrip("vV"),
        "name": data.get("name") or tag,
        "body": data.get("body") or "",
        "published_at": data.get("published_at") or "",
        "html_url": data.get("html_url") or "",
        "asset_url": asset_url,
        "asset_size": asset_size,
        "sha256_url": sha256_url,
    }


def check(
    repo: str, installed: str, fetch: Callable[[str], dict[str, Any]] | None = None, windows: bool | None = None
) -> dict[str, Any]:
    """Campos de resultado no mesmo formato do atualizador por Git (para reaproveitar a tela)."""
    fetch = fetch or fetch_latest_release
    windows = (sys.platform == "win32") if windows is None else windows
    out: dict[str, Any] = {
        "update_available": False,
        "behind": 0,
        "commits": [],
        "can_apply": False,
        "reason": "",
        "error": "",
        "latest_version": "",
        "release_url": f"https://github.com/{repo}/releases/latest",
        "notes": "",
        "changes": [],
        "asset_url": "",
        "asset_size": 0,
        "sha256_url": "",
    }
    try:
        rel = fetch(repo)
    except Exception as e:
        out["error"] = f"Não foi possível consultar as versões no GitHub: {e}"
        return out

    out["latest_version"] = rel.get("version", "")
    out["release_url"] = rel.get("html_url") or out["release_url"]
    if not is_newer(rel.get("version", ""), installed):
        out["reason"] = "Você já está na versão mais recente."
        return out

    out.update(
        {
            "update_available": True,
            "behind": 1,
            "notes": rel.get("body", ""),
            "changes": summarize_release_notes(rel.get("body", "")),
            "asset_url": rel.get("asset_url", ""),
            "asset_size": int(rel.get("asset_size") or 0),
            "sha256_url": (rel.get("sha256_url") or "").strip(),
            "commits": [
                {
                    "sha": rel.get("tag", ""),
                    "date": rel.get("published_at", ""),
                    "subject": rel.get("name") or f"Versão {rel.get('version', '')}",
                }
            ],
        }
    )
    if not windows:
        out["reason"] = "A atualização automática pelo instalador só funciona no Windows."
    elif not out["asset_url"]:
        out["reason"] = (
            f"A versão {out['latest_version']} ainda não tem o {ASSET_NAME} anexado. "
            "Tente de novo em alguns minutos ou baixe na página de versões."
        )
    elif not out["sha256_url"]:
        out["reason"] = (
            f"A versão {out['latest_version']} não traz o arquivo de conferência {SHA256_ASSET_NAME}. "
            "Atualização automática bloqueada por segurança; baixe manualmente na página de versões."
        )
    else:
        out["can_apply"] = True
    return out


def _fetch_expected_sha256(sha256_url: str, prefix: str) -> str:
    """Lê o arquivo .sha256 publicado no release ('<64 hex>  BanidoStudio-Setup.exe')."""
    sha256_url = (sha256_url or "").strip()
    if not sha256_url:
        raise RuntimeError(
            f"O release não traz o arquivo de conferência SHA-256 ({SHA256_ASSET_NAME}). "
            "Atualização automática cancelada por segurança."
        )
    if not sha256_url.startswith(prefix):
        raise ValueError("Endereço do hash fora das releases do repositório; atualização bloqueada.")
    req = urllib.request.Request(sha256_url, headers={"User-Agent": _UA["User-Agent"]})
    with urllib.request.urlopen(req, timeout=30) as resp:
        text = resp.read(4096).decode("utf-8", errors="replace")
    match = re.search(r"\b([0-9a-fA-F]{64})\b", text)
    if not match:
        raise RuntimeError("O arquivo de conferência (SHA-256) do instalador está ilegível. Atualização cancelada.")
    return match.group(1).lower()


def download_installer(
    url: str,
    repo: str,
    progress: Callable[[str], None] | None = None,
    expected_size: int = 0,
    sha256_url: str = "",
) -> Path:
    """Baixa o instalador para a pasta temporária e confere antes de liberar para execução.

    Só aceita arquivos das releases do repositório configurado. Exige o arquivo
    BanidoStudio-Setup.exe.sha256 para conferir o hash SHA-256 do arquivo inteiro, além de
    conferir o tamanho informado pelo GitHub (download cortado no meio é recusado).
    """
    prefix = f"https://github.com/{repo}/releases/download/"
    if not url.startswith(prefix):
        raise ValueError("Endereço de download fora das releases do repositório; atualização bloqueada.")
    expected_sha = _fetch_expected_sha256(sha256_url, prefix)
    if not expected_sha:
        raise RuntimeError(
            f"Não foi possível obter o hash SHA-256 esperado ({SHA256_ASSET_NAME}). "
            "Atualização cancelada por segurança."
        )
    dest_dir = Path(tempfile.gettempdir()) / "BanidoStudio-Update"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / ASSET_NAME
    part = dest_dir / (ASSET_NAME + ".part")

    req = urllib.request.Request(url, headers={"User-Agent": _UA["User-Agent"]})
    done, last_bucket = 0, -1
    digest = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as resp, open(part, "wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            fh.write(chunk)
            digest.update(chunk)
            done += len(chunk)
            if progress and total:
                bucket = (done * 100 // total) // 25
                if bucket != last_bucket:
                    last_bucket = bucket
                    progress(f"Baixando o instalador... {done * 100 // total}%")

    with open(part, "rb") as fh:
        magic = fh.read(2)
    if done < 100_000 or magic != b"MZ":
        part.unlink(missing_ok=True)
        raise RuntimeError("O arquivo baixado não parece ser o instalador. Tente novamente.")
    if expected_size and done != expected_size:
        part.unlink(missing_ok=True)
        raise RuntimeError(
            f"O download do instalador veio incompleto ({done} de {expected_size} bytes). Tente novamente."
        )
    if digest.hexdigest() != expected_sha:
        part.unlink(missing_ok=True)
        raise RuntimeError(
            "O instalador baixado não confere com o publicado (SHA-256 diferente). "
            "Atualização cancelada por segurança; tente de novo mais tarde."
        )
    if progress:
        progress("Instalador conferido (SHA-256 igual ao publicado).")
    safe_replace_windows(part, dest)
    return dest


def resolve_install_dir(root: Path | None = None) -> Path | None:
    """Devolve a pasta raiz da instalação (<InstallDir>) quando o código roda em <InstallDir>/codigo."""
    code_root = (root or PROJECT_ROOT).resolve()
    if code_root.name.lower() != "codigo":
        return None
    parent = code_root.parent
    if parent == parent.parent:
        return None
    return parent


def launch_installer(exe: Path, server_pid: int | None = None, install_dir: Path | None = None) -> None:
    """Abre o instalador em modo silencioso (mostra só o progresso); /ATUALIZACAO=1 reabre o painel ao final."""
    pid = os.getpid() if server_pid is None else int(server_pid)
    flags = 0
    if os.name == "nt":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    args = [str(exe), "/SILENT", "/NORESTART", "/ATUALIZACAO=1", f"/SERVERPID={pid}"]
    if install_dir is not None:
        dir_str = str(install_dir).rstrip("\\/")
        if dir_str:
            args.append(f"/DIR={dir_str}")
    subprocess.Popen(
        args,
        creationflags=flags,
        close_fds=True,
    )
