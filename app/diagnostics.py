"""
Gerador de relatórios de diagnóstico / bug report com sanitização de privacidade.

Remove automaticamente chaves de API, tokens, senhas, nomes de usuário em caminhos
locais, endereços IP e (por padrão) falas transcritas da call antes de exibir ao
usuário para revisão, download (.txt) ou abertura de Issue pré-preenchida no GitHub.
"""

import platform
import re
import shutil
import sys
from datetime import datetime
from typing import Any
from collections.abc import Iterable
from urllib.parse import urlencode

from app import config, security, updater
from app.windows_probe import GPU_PACKAGES, cudnn_mismatch_hint, gpu_library_versions  # noqa: F401
from app.config import (
    ISOLATE_VOICE_SUBPROCESS,
    PC_SPECS,
    SEPARATE_TRACK_TRANSCRIPTION,
    WHISPER_COMPUTE_TYPE,
    WHISPER_DEVICE,
    WHISPER_MODEL_SIZE,
)

_SECRET_PATTERNS = [
    (re.compile(r"AIza[0-9A-Za-z\-_]{20,}"), "<GOOGLE_API_KEY>"),
    (re.compile(r"nvapi-[0-9A-Za-z\-_]{10,}"), "<NVIDIA_API_KEY>"),
    (re.compile(r"(?:ghp|gho|ghu|ghs|ghr|github_pat)_[0-9A-Za-z_]{10,}"), "<GITHUB_TOKEN>"),
    (re.compile(r"hf_[0-9A-Za-z]{10,}"), "<HF_TOKEN>"),
    (re.compile(r"sk-[0-9A-Za-z\-_]{16,}"), "<API_KEY>"),
    (re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]{12,}", re.IGNORECASE), r"\1<TOKEN>"),
    (
        re.compile(r"https://(?:(?:canary|ptb)\.)?(?:discord|discordapp)\.com/api/webhooks/\d+/[\w-]+", re.IGNORECASE),
        "<DISCORD_WEBHOOK>",
    ),
    (
        re.compile(
            r"((?:GOOGLE_API_KEY|NVIDIA_API_KEY|BANIDO_API_TOKEN|BANIDO_ACCESS_PASSWORD|X-Banido-Token)\s*[:=]\s*['\"]?)([^\s'\",;}{]+)",
            re.IGNORECASE,
        ),
        r"\1<REDACTED>",
    ),
]

_WIN_USER_PATH_RE = re.compile(
    r"((?:[A-Za-z]:(?:\\\\|\\|/)|\\\\|\\)Users(?:\\\\|\\|/))"
    r"([^\\/\r\n\"'<>|:*?\s](?:[^\\/\r\n\"'<>|:*?]*[^\\/\r\n\"'<>|:*?\s])?(?=[\\/])|[^\\/\r\n\"'<>|\s]+)",
    re.IGNORECASE,
)
_POSIX_USER_PATH_RE = re.compile(r"(/(?:home|Users)/)([^/\r\n\"'<>|]+(?=/)|[^/\r\n\"'<>|\s]+)")
_IPV4_RE = re.compile(r"(?<!\d\.)\b(\d{1,3}(?:\.\d{1,3}){3})\b(?!\.\d)")
_VERSION_CONTEXT_PREFIX_RE = re.compile(
    r"(?:"
    r"\bnvidia-[a-z0-9._-]+"
    r"|\b(?:cudnn|cublas|cuda|cudart|nccl|curand|cusolver|cusparse|cufft|nvrtc|nvjitlink"
    r"|torch|torchaudio|torchvision|ctranslate2|faster-whisper|whisper|speechbrain"
    r"|ffmpeg|ffprobe|mkvpropedit|python|pip|pydantic|fastapi|uvicorn|numpy|scipy"
    r"|scikit-learn|soundfile|pillow|huggingface-hub|google-genai|openai"
    r"|onnxruntime|triton|tensorrt)"
    r"|\b[a-z0-9_.-]+\.(?:dll|so|pyd|whl)"
    r"|\b(?:vers[aã]o|version|ver\.?|v\.?|build|release|driver|runtime|sdk|abi)"
    r")(?:\*{0,2})\s*(?:[:=]|==|>=|<=|~=|!=)?\s*(?:\*{0,2})\s*[`(\"']?$"
    r"|\b[a-z0-9_.-]+\s*(?:==|>=|<=|~=|!=)\s*[`\"']?$",
    re.IGNORECASE,
)
_VERSION_CONTEXT_SUFFIX_RE = re.compile(
    r"^(?:\+[a-z0-9][a-z0-9._-]*|-(?:alpha|beta|rc|dev|post|pre)[a-z0-9._-]*|\.(?:post|dev|rc|alpha|beta)\d*)",
    re.IGNORECASE,
)
_TRANSCRIPT_LINE_RE = re.compile(r"^(?:\[\d{2}:\d{2}:\d{2}\]\s*)?\[FALA #\d+\].*$")
_MEDIA_FILENAME_RE = re.compile(r"[^\\/\r\n\"'<>|:*?]+\.(mkv|mp4|srt|wav)\b", re.IGNORECASE)


MIN_LITERAL_SECRET_LEN = 6


def _is_valid_ipv4(candidate: str) -> bool:
    parts = candidate.split(".")
    if len(parts) != 4:
        return False
    return all(0 <= int(part) <= 255 for part in parts)


def _is_version_context(line: str, start: int, end: int) -> bool:
    prefix = line[:start]
    suffix = line[end:]
    if _VERSION_CONTEXT_SUFFIX_RE.search(suffix):
        return True
    return bool(_VERSION_CONTEXT_PREFIX_RE.search(prefix))


def _redact_ip(match: re.Match) -> str:
    ip = match.group(1)
    if not _is_valid_ipv4(ip):
        return ip
    if ip in ("127.0.0.1", "0.0.0.0"):
        return ip
    if _is_version_context(match.string, match.start(), match.end()):
        return ip
    return "<IP>"


def _runtime_literal_secrets() -> list[str]:
    """Coleta segredos literais configurados em tempo de execução (senha de acesso e token da API)."""
    valores: list[str] = []
    access_password = str(getattr(config, "ACCESS_PASSWORD", "") or "").strip()
    if len(access_password) >= MIN_LITERAL_SECRET_LEN:
        valores.append(access_password)
    try:
        from app import worker_control

        api_token = str(getattr(worker_control, "API_AUTH_TOKEN", "") or "").strip()
        if len(api_token) >= MIN_LITERAL_SECRET_LEN:
            valores.append(api_token)
    except Exception:
        pass
    return valores


def _normalize_literal_secrets(extra_secrets: Iterable[str] | None = None) -> list[str]:
    vistos = set()
    for raw in _runtime_literal_secrets():
        val = str(raw or "").strip()
        if len(val) >= MIN_LITERAL_SECRET_LEN:
            vistos.add(val)
    if extra_secrets:
        for raw in extra_secrets:
            val = str(raw or "").strip()
            if len(val) >= MIN_LITERAL_SECRET_LEN:
                vistos.add(val)
    return sorted(vistos, key=len, reverse=True)


def sanitize_log_text(
    text: str,
    *,
    strip_transcript_lines: bool = True,
    redact_filenames: bool = False,
    literal_secrets: Iterable[str] | None = None,
) -> str:
    """
    Limpa informações sensíveis de um log antes de compartilhamento externo.
    - Mascara chaves de API, tokens, senhas e IPs não-locais.
    - Oculta segredos literais configurados em tempo de execução (ou extras informados).
    - Oculta o nome de usuário em caminhos locais (C:\\Users\\... / /home/...).
    - Por padrão, substitui linhas '[FALA #...]' por um resumo numérico para não expor conversas.
    - Opcionalmente oculta nomes de arquivos .mkv/.mp4/.srt/.wav.
    """
    if not text:
        return ""

    segredos_literais = _normalize_literal_secrets(literal_secrets)
    out_lines = []
    omitted_speech = 0

    for raw_line in text.splitlines():
        if strip_transcript_lines and _TRANSCRIPT_LINE_RE.match(raw_line.strip()):
            omitted_speech += 1
            continue
        if omitted_speech > 0:
            out_lines.append(f"[... {omitted_speech} fala(s) transcrita(s) omitida(s) por privacidade ...]")
            omitted_speech = 0

        line = raw_line
        for pat, repl in _SECRET_PATTERNS:
            line = pat.sub(repl, line)
        for segredo in segredos_literais:
            if segredo in line:
                line = line.replace(segredo, "<REDACTED>")
        line = _WIN_USER_PATH_RE.sub(r"\1<USER>", line)
        line = _POSIX_USER_PATH_RE.sub(r"\1<USER>", line)
        line = _IPV4_RE.sub(_redact_ip, line)
        if redact_filenames:
            line = _MEDIA_FILENAME_RE.sub(lambda m: f"<ARQUIVO.{m.group(1).lower()}>", line)
        out_lines.append(line)

    if omitted_speech > 0:
        out_lines.append(f"[... {omitted_speech} fala(s) transcrita(s) omitida(s) por privacidade ...]")

    return "\n".join(out_lines)


def has_sensitive_content(
    text: str,
    *,
    strip_transcript_lines: bool = True,
    redact_filenames: bool = False,
    literal_secrets: Iterable[str] | None = None,
) -> bool:
    """
    Verifica se `text` ainda contém informação sensível que `sanitize_log_text`
    removeria ou mascararia, sem realocar ou reescrever a string inteira.
    """
    if not text:
        return False

    segredos_literais = _normalize_literal_secrets(literal_secrets)
    for segredo in segredos_literais:
        if segredo != "<REDACTED>" and segredo in text:
            return True

    if strip_transcript_lines and "[FALA #" in text:
        pos = 0
        while True:
            idx = text.find("[FALA #", pos)
            if idx == -1:
                break
            line_start = text.rfind("\n", 0, idx) + 1
            line_end = text.find("\n", idx)
            if line_end == -1:
                line_end = len(text)
            if _TRANSCRIPT_LINE_RE.match(text[line_start:line_end].strip()):
                return True
            pos = line_end + 1

    for pat, repl in _SECRET_PATTERNS:
        for match in pat.finditer(text):
            matched = match.group(0)
            if "\n" in matched or "\r" in matched:
                continue
            if match.expand(repl) != matched:
                return True

    if _WIN_USER_PATH_RE.search(text) or _POSIX_USER_PATH_RE.search(text):
        return True

    text_len = len(text)
    for match in _IPV4_RE.finditer(text):
        ip = match.group(1)
        if not _is_valid_ipv4(ip) or ip in ("127.0.0.1", "0.0.0.0"):
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        if line_end == -1:
            line_end = text_len
        if line_end > line_start and text[line_end - 1] == "\r":
            line_end -= 1
        line = text[line_start:line_end]
        if not _is_version_context(line, match.start() - line_start, match.end() - line_start):
            return True

    if redact_filenames:
        for match in _MEDIA_FILENAME_RE.finditer(text):
            start = match.start()
            end = match.end()
            if (
                start > 0
                and end < text_len
                and text[start - 1] == "<"
                and text[end] == ">"
                and match.group(0) == f"ARQUIVO.{match.group(1)}"
            ):
                continue
            return True

    return False


def _read_tail_file(path_str: str, max_lines: int) -> str:
    p = security.resolve_contained_path(path_str, config.LOGS_DIR)
    if p is None or not p.is_file():
        return ""
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        if max_lines > 0 and len(lines) > max_lines:
            omitted = len(lines) - max_lines
            return f"... ({omitted} linhas anteriores omitidas) ...\n" + "\n".join(lines[-max_lines:])
        return "\n".join(lines)
    except Exception as e:
        return f"[Não foi possível ler o arquivo de log: {e}]"


def _safe_version_label() -> str:
    local = updater.get_local_version()
    if local.get("mode") == "git" and local.get("sha"):
        return f"{local['sha']} ({local.get('branch', 'main')})"
    return "Instalador Windows / ZIP (sem Git)"


def build_diagnostic_report(
    job: dict[str, Any] | None = None,
    *,
    strip_transcript_lines: bool = True,
    redact_filenames: bool = False,
    max_log_lines: int = 220,
) -> dict[str, Any]:
    """
    Monta um relatório de diagnóstico pronto para revisão pelo usuário, download .txt
    ou abertura de Issue pré-preenchida no GitHub.
    """
    has_ffmpeg = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
    try:
        from app.lossless_media import find_mkvpropedit

        has_mkvpropedit = bool(find_mkvpropedit())
    except Exception:
        has_mkvpropedit = bool(shutil.which("mkvpropedit"))

    env_lines = [
        f"- **Data/Hora:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Versão:** {_safe_version_label()}",
        f"- **Sistema:** {platform.system()} {platform.release()} ({platform.machine()})",
        f"- **Python:** {sys.version.split()[0]}",
        f"- **CPU:** {PC_SPECS.get('cpu', 'Desconhecida')}",
        f"- **GPU:** {PC_SPECS.get('gpu', 'Desconhecida')}",
        f"- **FFmpeg:** {'OK' if has_ffmpeg else 'Não encontrado'} | **mkvpropedit:** {'OK' if has_mkvpropedit else 'Ausente'}",
        (
            f"- **Whisper:** `{WHISPER_MODEL_SIZE}` "
            f"(device=`{WHISPER_DEVICE}`, compute=`{WHISPER_COMPUTE_TYPE}`, "
            f"faixas_separadas=`{'1' if SEPARATE_TRACK_TRANSCRIPTION else '0'}`, "
            f"vozes_isoladas=`{'1' if ISOLATE_VOICE_SUBPROCESS else '0'}`)"
        ),
    ]
    gpu_versions = gpu_library_versions()
    env_lines.append("- **Bibliotecas de GPU:** " + " | ".join(f"{nome} `{ver}`" for nome, ver in gpu_versions))
    mismatch = cudnn_mismatch_hint(gpu_versions)
    if mismatch:
        env_lines.append(f"- **{mismatch}**")

    job_section = []
    log_sanitized = ""
    issue_title = "Relatório de bug / diagnóstico"

    if job:
        status = str(job.get("status") or "unknown").upper()
        engine = job.get("engine") or "-"
        model = job.get("model") or "-"
        elapsed = job.get("elapsed_sec")
        elapsed_txt = f"{float(elapsed):.1f}s" if elapsed is not None else "-"
        fname = "<ARQUIVO.mkv>" if redact_filenames else str(job.get("filename") or "-")
        err_detail = sanitize_log_text(
            str(job.get("error_detail") or ""),
            strip_transcript_lines=strip_transcript_lines,
            redact_filenames=redact_filenames,
        )
        last_step = sanitize_log_text(
            str(job.get("last_step") or ""),
            strip_transcript_lines=strip_transcript_lines,
            redact_filenames=redact_filenames,
        )
        job_section = [
            "### Execução selecionada",
            f"- **Job:** #{job.get('id', '?')} | **Status:** `{status}` | **Duração:** {elapsed_txt}",
            f"- **Arquivo:** `{fname}`",
            f"- **Engine / Modelo:** `{engine}` / `{model}`",
            f"- **Última etapa:** {last_step or '-'}",
        ]
        if err_detail:
            job_section.append(f"- **Erro registrado:** `{err_detail}`")
            issue_title = f"Erro ({engine}): {err_detail[:65]}"
        else:
            issue_title = f"Diagnóstico Job #{job.get('id', '?')} ({status})"

        raw_log = _read_tail_file(str(job.get("log_file") or ""), max_lines=max_log_lines)
        log_sanitized = sanitize_log_text(
            raw_log,
            strip_transcript_lines=strip_transcript_lines,
            redact_filenames=redact_filenames,
        )

    parts = [
        "### O que aconteceu?",
        "<!-- Descreva brevemente o problema ou o que você esperava que acontecesse -->",
        "",
        "### Ambiente",
        *env_lines,
    ]
    if job_section:
        parts.extend(["", *job_section])
    if log_sanitized:
        parts.extend(["", "### Log sanitizado", "```text", log_sanitized, "```"])

    report_md = "\n".join(parts)

    # Limita o body na URL do GitHub para evitar estouro de tamanho de URL (~5500 chars)
    url_body = report_md
    if len(url_body) > 5200:
        url_body = (
            url_body[:5000]
            + "\n```\n\n*(Log truncado por limite de URL — se necessário, anexe o arquivo .txt baixado pelo painel.)*"
        )

    qs = urlencode({"title": issue_title, "labels": "bug", "body": url_body})
    github_issue_url = f"https://github.com/{updater.UPDATE_REPO}/issues/new?{qs}"

    return {
        "issue_title": issue_title,
        "report_markdown": report_md,
        "github_issue_url": github_issue_url,
        "has_job": job is not None,
        "job_id": job.get("id") if job else None,
        "strip_transcripts": strip_transcript_lines,
        "redact_filenames": redact_filenames,
        "privacy_notice": (
            "Chaves de API, tokens, senhas, IPs e seu nome de usuário nos caminhos foram "
            "removidos automaticamente. Mesmo assim, revise o texto antes de enviar e apague "
            "qualquer nome de arquivo, apelido ou trecho pessoal que não queira compartilhar."
        ),
    }
