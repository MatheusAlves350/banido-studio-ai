"""F3: "Gerar relatório de problema": um .zip pronto para enviar, sem chaves, vídeos ou caminhos completos.

Analogia: o formulário com fotos do painel do carro. Quem recebe vê o que importa
(logs, versões, histórico, queda), e nada que seja pessoal.

Segurança em duas camadas:
1. Todo texto passa por `sanitize_log_text` (chaves, tokens, IPs, nome de usuário, falas,
   nomes de arquivo) e pelos apelidos de pasta (`<BASE_DIR>`, `<OBS_DIR>`...).
2. Antes de liberar, uma varredura final confere o conteúdo pronto: se achar padrão de
   chave, fala transcrita, caminho conhecido ou o valor de uma chave salva, o relatório é
   bloqueado (nada é entregue).
"""

import io
import json
import platform
import re
import sys
import zipfile
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Any

from app import config, security
from app.diagnostics import (
    _safe_version_label,
    build_diagnostic_report,
    cudnn_mismatch_hint,
    gpu_library_versions,
    has_sensitive_content,
    sanitize_log_text,
)
from app.database import get_job_history, get_settings

MAX_LOG_BYTES_TOTAL = 2 * 1024 * 1024  # "últimas 24 horas, ou os últimos 2 MB"
LOG_WINDOW = timedelta(hours=24)
MAX_LOG_FILES = 15
CRASH_WINDOW = timedelta(days=7)
MAX_CRASH_REPORTS = 5
MAX_CRASH_BYTES = 200 * 1024
HISTORY_LIMIT = 20

PACKAGES = [
    "fastapi",
    "uvicorn",
    "pydantic",
    "faster-whisper",
    "ctranslate2",
    "speechbrain",
    "torch",
    "torchaudio",
    "google-genai",
    "openai",
    "numpy",
    "scipy",
    "scikit-learn",
    "soundfile",
    "pillow",
    "huggingface-hub",
]
SAFE_SETTING_KEYS = ("ai_provider", "google_model", "nvidia_model")
SECRET_SETTING_KEYS = ("google_api_key", "nvidia_api_key", "discord_webhook_url")
REPORT_SETTING_KEYS = (*SAFE_SETTING_KEYS, *SECRET_SETTING_KEYS, "backup_dir")
MIN_SECRET_LEN = 6


class ReportBlocked(Exception):
    """A varredura final achou algo que não pode sair do computador."""


class _UnsetType:
    pass


_UNSET = _UnsetType()


def _resolve_target_job(job: dict[str, Any] | None | _UnsetType) -> dict[str, Any] | None:
    if isinstance(job, _UnsetType):
        recentes = get_job_history(limit=1)
        return recentes[0] if recentes else None
    return job


@dataclass(frozen=True)
class _ReportContext:
    settings: dict[str, str]
    secrets: tuple[str, ...]
    known_dirs: tuple[tuple[str, str], ...]
    known_dirs_re: re.Pattern[str] | None
    known_dirs_map: dict[str, str]


_REPORT_CTX: ContextVar[_ReportContext | None] = ContextVar("_problem_report_ctx", default=None)


def _load_report_settings(keys: Iterable[str] = REPORT_SETTING_KEYS) -> dict[str, str]:
    key_list = tuple(keys)
    try:
        return get_settings(key_list)
    except Exception:
        return {k: "" for k in key_list}


def _configured_secrets(settings: Mapping[str, str] | None = None) -> list[str]:
    """Coleta todos os segredos configurados (chaves salvas, webhook, senha de acesso e token da API)."""
    if settings is None:
        ctx = _REPORT_CTX.get()
        if ctx is not None:
            return list(ctx.secrets)
        settings = _load_report_settings(SECRET_SETTING_KEYS)

    valores: list[str] = []
    for k in SECRET_SETTING_KEYS:
        v = str(settings.get(k, "") or "").strip()
        if len(v) >= MIN_SECRET_LEN:
            valores.append(v)

    access_password = str(getattr(config, "ACCESS_PASSWORD", "") or "").strip()
    if len(access_password) >= MIN_SECRET_LEN:
        valores.append(access_password)

    try:
        from app import worker_control

        api_token = str(getattr(worker_control, "API_AUTH_TOKEN", "") or "").strip()
        if len(api_token) >= MIN_SECRET_LEN:
            valores.append(api_token)
    except Exception:
        pass

    return sorted(set(valores), key=len, reverse=True)


def _known_dirs(settings: Mapping[str, str] | None = None) -> list[tuple[str, str]]:
    if settings is None:
        ctx = _REPORT_CTX.get()
        if ctx is not None:
            return list(ctx.known_dirs)
        settings = _load_report_settings(("backup_dir",))

    pares: list[tuple[Any, str]] = [
        (config.OBS_RECORDINGS_DIR, "<OBS_DIR>"),
        (config.MODELS_DIR, "<MODELS_DIR>"),
        (config.VOICE_BANK_DIR, "<VOICE_BANK_DIR>"),
        (config.CLIPS_DIR, "<CLIPS_DIR>"),
        (config.TEMP_DIR, "<TEMP_DIR>"),
        (config.BASE_DIR, "<BASE_DIR>"),
        (config.PROJECT_ROOT, "<PROGRAM_DIR>"),
    ]
    raw_backup = str(settings.get("backup_dir", "") or "").strip()
    if raw_backup:
        expanded_backup = Path(raw_backup).expanduser()
        pares.append((expanded_backup, "<BACKUP_DIR>"))
        if raw_backup != str(expanded_backup):
            pares.append((raw_backup, "<BACKUP_DIR>"))
    variantes: list[tuple[str, str]] = []
    vistos: set[tuple[str, str]] = set()
    for caminho, apelido in pares:
        p = Path(caminho)
        brutos = {str(p), p.as_posix(), str(p).replace("\\", "\\\\")}
        expandidos = set(brutos)
        for texto in brutos:
            expandidos.add(sanitize_log_text(texto, strip_transcript_lines=False, redact_filenames=False))
        for texto in expandidos:
            if len(texto) > 3 and (texto, apelido) not in vistos:  # evita trocar "C:\" ou "/" sozinhos
                vistos.add((texto, apelido))
                variantes.append((texto, apelido))
    variantes.sort(key=lambda par: len(par[0]), reverse=True)  # o mais específico primeiro
    return variantes


def _compile_known_dirs(variantes: list[tuple[str, str]]) -> tuple[re.Pattern[str] | None, dict[str, str]]:
    lookup: dict[str, str] = {}
    patterns: list[str] = []
    for texto, apelido in variantes:
        chave = texto.lower()
        if chave not in lookup:
            lookup[chave] = apelido
            patterns.append(re.escape(texto))
    if not patterns:
        return None, {}
    return re.compile("|".join(patterns), re.IGNORECASE), lookup


def _build_report_context() -> _ReportContext:
    settings = _load_report_settings(REPORT_SETTING_KEYS)
    secrets = tuple(_configured_secrets(settings))
    variantes = _known_dirs(settings)
    known_dirs_re, known_dirs_map = _compile_known_dirs(variantes)
    return _ReportContext(
        settings=settings,
        secrets=secrets,
        known_dirs=tuple(variantes),
        known_dirs_re=known_dirs_re,
        known_dirs_map=known_dirs_map,
    )


@contextmanager
def _report_context() -> Iterator[_ReportContext]:
    existing = _REPORT_CTX.get()
    if existing is not None:
        yield existing
        return
    ctx = _build_report_context()
    token = _REPORT_CTX.set(ctx)
    try:
        yield ctx
    finally:
        _REPORT_CTX.reset(token)


def mask_known_paths(text: str) -> str:
    """Troca as pastas configuradas por apelidos (<BASE_DIR>, <OBS_DIR>...)."""
    if not text:
        return text
    ctx = _REPORT_CTX.get()
    if ctx is not None:
        pattern, lookup = ctx.known_dirs_re, ctx.known_dirs_map
    else:
        pattern, lookup = _compile_known_dirs(_known_dirs())
    if pattern is None:
        return text
    return pattern.sub(lambda m: lookup.get(m.group(0).lower(), m.group(0)), text)


def clean(text: str) -> str:
    """Apelidos de pasta + sanitização padrão (sem falas, nomes de arquivo ou segredos configurados)."""
    if not text:
        return ""
    with _report_context() as ctx:
        segredos = ctx.secrets
        limpo = sanitize_log_text(
            mask_known_paths(text),
            strip_transcript_lines=True,
            redact_filenames=True,
            literal_secrets=segredos,
        )
        for segredo in segredos:
            if segredo in limpo:
                limpo = limpo.replace(segredo, "<REDACTED>")
        return limpo


# ------------------------------------------------------------------ conteúdo


def _read_tail(path: Path, max_bytes: int) -> str:
    size = path.stat().st_size
    with open(path, "rb") as fh:
        if size > max_bytes:
            fh.seek(size - max_bytes)
        data = fh.read().decode("utf-8", errors="replace")
    prefix = "... (início do log omitido pelo limite de tamanho) ...\n" if size > max_bytes else ""
    return prefix + data


def _resolve_job_log_path(logs_dir: Path, job: dict[str, Any] | None) -> Path | None:
    if not job:
        return None
    raw_log = str(job.get("log_file") or "").strip()
    if raw_log:
        resolved = security.resolve_contained_path(raw_log, logs_dir)
        if resolved is not None and resolved.is_file():
            return resolved
    job_id = job.get("id")
    if job_id is not None:
        try:
            candidate = logs_dir / f"job_{int(job_id)}.log"
        except (TypeError, ValueError):
            return None
        resolved = security.resolve_contained_path(str(candidate), logs_dir)
        if resolved is not None and resolved.is_file():
            return resolved
    return None


def _resolve_job_crash_path(logs_dir: Path, job: dict[str, Any] | None) -> Path | None:
    if not job:
        return None
    job_id = job.get("id")
    if job_id is None:
        return None
    try:
        candidate = logs_dir / f"job_{int(job_id)}_crash_report.txt"
    except (TypeError, ValueError):
        return None
    resolved = security.resolve_contained_path(str(candidate), logs_dir)
    if resolved is not None and resolved.is_file():
        return resolved
    return None


def collect_logs(
    logs_dir: Path,
    now: datetime,
    target_job: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Logs das últimas 24 h (e o log da execução selecionada com prioridade), até 2 MB no total."""
    out: dict[str, str] = {}
    budget = MAX_LOG_BYTES_TOTAL
    target_path = _resolve_job_log_path(logs_dir, target_job)
    target_resolved = target_path.resolve() if target_path is not None else None

    arquivos = []
    for p in logs_dir.glob("job_*.log"):
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime)
        except OSError:
            continue
        if now - mtime <= LOG_WINDOW:
            arquivos.append((mtime, p))

    selecionados: list[Path] = []
    if target_path is not None:
        selecionados.append(target_path)
    for _, p in sorted(arquivos, reverse=True):
        if target_resolved is not None and p.resolve() == target_resolved:
            continue
        selecionados.append(p)

    for p in selecionados[:MAX_LOG_FILES]:
        if budget <= 0:
            break
        try:
            txt = _read_tail(p, budget)
        except OSError:
            continue
        budget -= len(txt.encode("utf-8", errors="replace"))
        out[f"logs/{p.name}"] = clean(txt)
    return out


def collect_crash_reports(
    logs_dir: Path,
    now: datetime,
    target_job: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Relatórios de queda do F1 (job_<id>_crash_report.txt), com prioridade para a execução selecionada."""
    out: dict[str, str] = {}
    target_path = _resolve_job_crash_path(logs_dir, target_job)
    target_resolved = target_path.resolve() if target_path is not None else None

    achados = []
    for p in logs_dir.glob("job_*_crash_report.txt"):
        try:
            mtime = datetime.fromtimestamp(p.stat().st_mtime)
        except OSError:
            continue
        if now - mtime <= CRASH_WINDOW:
            achados.append((mtime, p))

    selecionados: list[Path] = []
    if target_path is not None:
        selecionados.append(target_path)
    for _, p in sorted(achados, reverse=True):
        if target_resolved is not None and p.resolve() == target_resolved:
            continue
        selecionados.append(p)

    for p in selecionados[:MAX_CRASH_REPORTS]:
        try:
            out[f"queda/{p.name}"] = clean(_read_tail(p, MAX_CRASH_BYTES))
        except OSError:
            continue
    return out


def _versions_text() -> str:
    linhas = [
        f"Programa: {_safe_version_label()}",
        f"Sistema: {platform.system()} {platform.release()} ({platform.machine()})",
        f"Python: {sys.version.split()[0]}",
        f"GPU: {config.PC_SPECS.get('gpu', 'desconhecida')} | RAM: {config.PC_SPECS.get('ram', '?')} | CPU: {config.PC_SPECS.get('cpu', '?')}",
        "",
        "Bibliotecas principais:",
    ]
    for nome in PACKAGES:
        try:
            linhas.append(f"- {nome}: {metadata.version(nome)}")
        except Exception:
            linhas.append(f"- {nome}: não instalado")
    gpu = gpu_library_versions()
    nvidia = [(n, v) for n, v in gpu if n.startswith("nvidia-")]
    if nvidia:
        linhas.extend(["", "Pacotes NVIDIA (CUDA/cuDNN):"])
        linhas.extend(f"- {n}: {v}" for n, v in nvidia)
    aviso = cudnn_mismatch_hint(gpu)
    if aviso:
        linhas.extend(["", aviso])
    return "\n".join(linhas)


def _setup_check_text() -> str:
    try:
        from app.setup_check import run_setup_check

        res = run_setup_check()
    except Exception as e:  # o relatório sai mesmo se a checagem falhar
        return f"Não foi possível rodar a verificação: {e}"
    linhas = [
        f"Pronto para usar: {'sim' if res.get('ready') else 'não'} | erros: {res.get('errors')} | avisos: {res.get('warnings')}",
        "",
    ]
    for item in res.get("items", []):
        linhas.append(f"[{str(item.get('status', '?')).upper()}] {item.get('title', '')}")
        for k in ("detail", "fix"):
            if item.get(k):
                linhas.append(f"    {item[k]}")
    return "\n".join(linhas)


def _history_json(history: list[dict[str, Any]] | None = None) -> str:
    rows = get_job_history(limit=HISTORY_LIMIT) if history is None else history
    jobs = []
    for j in rows or []:
        jobs.append(
            {
                "id": j.get("id"),
                "status": j.get("status"),
                "engine": j.get("engine"),
                "model": j.get("model"),
                "started_at": j.get("started_at"),
                "elapsed_sec": j.get("elapsed_sec"),
                "last_step": clean(str(j.get("last_step") or "")),
                "error_detail": clean(str(j.get("error_detail") or "")),
            }
        )
    return json.dumps(jobs, ensure_ascii=False, indent=2)


def _settings_json() -> str:
    """Só opções que não são segredo. Chaves de API aparecem apenas como 'configurada: sim/não'."""
    ctx = _REPORT_CTX.get()
    settings = ctx.settings if ctx is not None else _load_report_settings((*SAFE_SETTING_KEYS, *SECRET_SETTING_KEYS))
    cfg = {
        "whisper_modelo": config.WHISPER_MODEL_SIZE,
        "whisper_dispositivo": config.WHISPER_DEVICE,
        "whisper_compute_type": config.WHISPER_COMPUTE_TYPE,
        "whisper_idioma": config.WHISPER_LANGUAGE,
        "faixas_separadas": config.SEPARATE_TRACK_TRANSCRIPTION,
        "pausar_ao_gravar": config.AUTO_PAUSE_ON_RECORDING,
        "servidor_em_rede": config.SERVER_HOST not in ("127.0.0.1", "localhost", "::1"),
        "porta": config.SERVER_PORT,
        "pastas": {
            "BASE_DIR": "<BASE_DIR>",
            "OBS_DIR": "<OBS_DIR>",
            "TEMP_DIR": "<TEMP_DIR>",
            "MODELS_DIR": "<MODELS_DIR>",
            "VOICE_BANK_DIR": "<VOICE_BANK_DIR>",
            "CLIPS_DIR": "<CLIPS_DIR>",
        },
    }
    for k in SAFE_SETTING_KEYS:
        cfg[k] = clean(settings.get(k, ""))
    for k in SECRET_SETTING_KEYS:
        cfg[f"{k}_configurada"] = bool(settings.get(k, ""))
    return json.dumps(cfg, ensure_ascii=False, indent=2)


def _diagnostic_markdown(job: dict[str, Any] | None | _UnsetType = _UNSET) -> str:
    selected_job = _resolve_target_job(job)
    rep = build_diagnostic_report(job=selected_job, strip_transcript_lines=True, redact_filenames=True)
    return clean(rep["report_markdown"])


LEIA_ME = """Relatório de problema do Banido Studio
Gerado em {agora}

O que tem aqui:
- ambiente.txt: versões do programa, do Python e das bibliotecas principais.
- diagnostico.txt: o resultado da verificação do programa e o resumo da execução selecionada.
- historico_jobs.json: as últimas execuções (etapa, duração, resultado e erro).
- configuracoes.json: opções do programa, sem nenhuma chave ou senha.
- logs/: registros da execução selecionada e das últimas 24 horas (no máximo 2 MB), sem falas transcritas.
- queda/: relatório de queda do processo, quando houve uma.

O que NÃO tem aqui: chaves de API, senhas, vídeos, áudios, transcrições, nomes dos arquivos
de gravação e caminhos completos de pasta (trocados por <BASE_DIR>, <OBS_DIR> e semelhantes).
Antes de gerar este arquivo, uma verificação automática conferiu isso.
"""


def build_report_files(
    now: datetime | None = None,
    job: dict[str, Any] | None | _UnsetType = _UNSET,
) -> dict[str, str]:
    now = now or datetime.now()
    with _report_context():
        history = get_job_history(limit=HISTORY_LIMIT) or []
        selected_job = (history[0] if history else None) if isinstance(job, _UnsetType) else job
        files: dict[str, str] = {
            "LEIA-ME.txt": LEIA_ME.format(agora=now.strftime("%Y-%m-%d %H:%M:%S")),
            "ambiente.txt": clean(_versions_text()),
            "diagnostico.txt": clean(_setup_check_text()) + "\n\n" + _diagnostic_markdown(selected_job),
            "historico_jobs.json": _history_json(history),
            "configuracoes.json": _settings_json(),
        }
        files.update(collect_logs(config.LOGS_DIR, now, target_job=selected_job))
        files.update(collect_crash_reports(config.LOGS_DIR, now, target_job=selected_job))
        return files


# ------------------------------------------------------------------ varredura final


def scan_for_leaks(files: dict[str, str]) -> list[str]:
    """Lista o que ainda parece vazamento (nome do arquivo + motivo; nunca o conteúdo)."""
    ctx = _REPORT_CTX.get() or _build_report_context()
    segredos = ctx.secrets
    dirs_re = ctx.known_dirs_re
    achados: list[str] = []
    for nome, texto in files.items():
        if nome == "LEIA-ME.txt":
            continue
        if has_sensitive_content(
            texto,
            strip_transcript_lines=True,
            redact_filenames=True,
            literal_secrets=segredos,
        ):
            achados.append(f"{nome}: padrão de chave, caminho de usuário, IP, fala ou nome de arquivo")
        if dirs_re is not None and dirs_re.search(texto):
            achados.append(f"{nome}: caminho completo de pasta")
        if any(s in texto for s in segredos):
            achados.append(f"{nome}: chave de API salva ou segredo configurado")
    return achados


def build_problem_zip(
    now: datetime | None = None,
    job: dict[str, Any] | None | _UnsetType = _UNSET,
) -> tuple:
    """Devolve (bytes do .zip, nome do arquivo). Levanta ReportBlocked se a varredura achar algo."""
    now = now or datetime.now()
    with _report_context():
        files = build_report_files(now, job=job)
        achados = scan_for_leaks(files)
    if achados:
        raise ReportBlocked(
            "O relatório foi bloqueado por segurança porque a verificação achou conteúdo que não deve sair: "
            + "; ".join(achados)
        )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for nome, texto in files.items():
            zf.writestr(nome, texto)
    return buf.getvalue(), f"banido-relatorio-{now.strftime('%Y%m%d-%H%M%S')}.zip"
