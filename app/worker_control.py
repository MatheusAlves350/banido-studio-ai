"""Controle dos processos worker: estado em memória, início, encerramento e limpeza."""

import os
import sys
import json
import shutil
import secrets
import tempfile
import threading
import subprocess
import weakref
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from fastapi import HTTPException

from app import config, security
from app.config import PROJECT_ROOT, OBS_RECORDINGS_DIR, TEMP_DIR, LOGS_DIR, VENV_PYTHON, HOST_SPEAKER_NAME
from app.disk_space import BLOCKED as SPACE_BLOCKED, WARNING as SPACE_WARNING, check_process_space
from app.database import (
    get_video_by_id,
    update_video_progress,
    get_setting,
    has_video_data,
    create_job_record,
    set_job_pid,
    finish_job_record,
    get_job_by_id,
    now_str,
    update_video_game_and_context,
)
from app import crash_capture
from app.model_catalog import DEFAULT_GOOGLE_MODEL, DEFAULT_NVIDIA_MODEL
from app.win_fs import build_short_temp_path, safe_unlink_windows
from app.win_subproc import (
    assign_process_to_new_job,
    popen_silent,
    run_silent_tree,
    terminate_process_tree,
)


class _ReadWriteLock:
    """Trava leitores-escritor com prioridade para escritores (barreira de restauração)."""

    def __init__(self) -> None:
        self._cond = threading.Condition(threading.Lock())
        self._readers = 0
        self._writer_active = False
        self._writers_waiting = 0

    @contextmanager
    def read_lock(self) -> Iterator[None]:
        with self._cond:
            while self._writer_active or self._writers_waiting > 0:
                self._cond.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._cond:
                self._readers -= 1
                if self._readers == 0:
                    self._cond.notify_all()

    @contextmanager
    def write_lock(self) -> Iterator[None]:
        with self._cond:
            self._writers_waiting += 1
            try:
                while self._writer_active or self._readers > 0:
                    self._cond.wait()
                self._writer_active = True
            finally:
                self._writers_waiting -= 1
        try:
            yield
        finally:
            with self._cond:
                self._writer_active = False
                self._cond.notify_all()


class _VideoLock:
    """Lock por vídeo com suporte a weakref para limpeza automática quando ocioso."""

    def __init__(self) -> None:
        self._lock = threading.Lock()

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        if timeout == -1:
            return self._lock.acquire(blocking)
        return self._lock.acquire(blocking, timeout)

    def release(self) -> None:
        self._lock.release()

    def locked(self) -> bool:
        return self._lock.locked()

    def __enter__(self) -> bool:
        return self._lock.acquire()

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self._lock.release()


# Mapa em memória dos processos worker ativos:
# video_id -> {"proc": Popen, "job_id": int, "mode": str, "boot_log": Path, "boot_fh": file}
ACTIVE_PROCESSES: dict[int, dict[str, Any]] = {}
# Hierarquia estrita de locks (sempre nesta ordem para evitar deadlocks):
#   1. RESTORE_RWLOCK (read_lock para mutações; write_lock exclusivo para backup_restore)
#   2. get_video_lock(video_id) OU VOICE_BANK_LOCK (nunca ambos ao mesmo tempo)
#   3. PROCESS_LOCK
RESTORE_RWLOCK = _ReadWriteLock()
VOICE_BANK_LOCK = threading.Lock()
_VIDEO_LOCKS_GUARD = threading.Lock()
_VIDEO_LOCKS: weakref.WeakValueDictionary[int, _VideoLock] = weakref.WeakValueDictionary()


def get_video_lock(video_id: int) -> _VideoLock:
    """Retorna o lock dedicado de um vídeo, removendo-o automaticamente quando não estiver em uso."""
    vid = int(video_id)
    with _VIDEO_LOCKS_GUARD:
        lock = _VIDEO_LOCKS.get(vid)
        if lock is None:
            lock = _VideoLock()
            _VIDEO_LOCKS[vid] = lock
        return lock


# Protege o "confere se está livre -> inicia -> registra" de ACTIVE_PROCESSES (#130). É RLock porque
# launch_worker_subprocess chama reconcile_worker_processes por dentro.
PROCESS_LOCK = threading.RLock()
# Modos que carregam Whisper/SpeechBrain na placa de vídeo: só um por vez (8 GB não aguentam dois).
GPU_MODES = ("full",)
# Cache em memória para evitar rodar ffprobe a cada clique em vídeos não normalizados (video_id -> (mtime, is_norm))
AUDIO_NORM_CHECK_CACHE: dict[int, tuple] = {}


# Token de sessão gerado a cada inicialização para proteção contra CSRF em chamadas locais
API_AUTH_TOKEN = (os.getenv("BANIDO_API_TOKEN") or "").strip() or secrets.token_urlsafe(32)


def _mask_secret(val: str) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:4]}...{s[-4:]}"


def _build_worker_env() -> dict[str, str]:
    worker_env = os.environ.copy()
    worker_env["PYTHONIOENCODING"] = "utf-8"
    worker_env["PYTHONUTF8"] = "1"
    existing_pp = worker_env.get("PYTHONPATH", "")
    worker_env["PYTHONPATH"] = f"{PROJECT_ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(PROJECT_ROOT)
    return worker_env


def _spawn_worker(cmd: list[str], boot_log: Path):
    boot_fh = open(boot_log, "w", encoding="utf-8", errors="replace")
    try:
        kwargs: dict[str, Any] = {
            "cwd": str(PROJECT_ROOT),
            "env": _build_worker_env(),
            "stdout": subprocess.DEVNULL,
            "stderr": boot_fh,
        }
        if os.name != "nt":
            kwargs["start_new_session"] = True
        proc = popen_silent(cmd, **kwargs)
    except Exception:
        try:
            boot_fh.close()
        except Exception:
            pass
        raise
    job_obj = assign_process_to_new_job(proc)
    return proc, boot_fh, job_obj


def _unpack_spawn_result(result: tuple[Any, ...]) -> tuple[Any, Any, Any]:
    """Aceita retorno de 3 itens (proc, boot_fh, job_obj) ou 2 itens em mocks legados."""
    if len(result) == 3:
        return result[0], result[1], result[2]
    return result[0], result[1], None


def _run_voice_harvest_subprocess(
    mode: str,
    mkv_path: Path,
    segments: list[dict[str, Any]],
    speaker_tag: str = "",
    friend_name: str = "",
    max_samples: int = 3,
    video_id: int | None = None,
) -> dict[str, Any]:
    """
    Executa a extração de embeddings SpeechBrain em um subprocesso isolado de vida curta,
    evitando carregar PyTorch/CUDA na memória do servidor FastAPI.
    """
    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    tmp_dir = Path(tempfile.mkdtemp(prefix="banido_harvest_ipc_"))
    seg_file = tmp_dir / "segments.json"
    try:
        seg_file.write_text(json.dumps(segments, ensure_ascii=False), encoding="utf-8")
        cmd = [
            python_exe,
            "-u",
            "-m",
            "app.voice_bank",
            "--mode",
            mode,
            "--mkv",
            str(mkv_path),
            "--segments-json",
            str(seg_file),
            "--max-samples",
            str(max_samples),
        ]
        if speaker_tag:
            cmd.extend(["--speaker-tag", speaker_tag])
        if friend_name:
            cmd.extend(["--friend-name", friend_name])
        if video_id is not None:
            cmd.extend(["--video-id", str(int(video_id))])

        run_kwargs: dict[str, Any] = {
            "cwd": str(PROJECT_ROOT),
            "env": _build_worker_env(),
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 240,
        }

        res = run_silent_tree(cmd, **run_kwargs)
        if res.returncode != 0:
            err_msg = (res.stderr or res.stdout or "").strip()[-400:]
            raise RuntimeError(f"Subprocesso de voz falhou (código {res.returncode}): {err_msg}")

        for line in reversed((res.stdout or "").splitlines()):
            if line.startswith("BANIDO_HARVEST_JSON:"):
                return json.loads(line.split("BANIDO_HARVEST_JSON:", 1)[1])
        return {"friend": friend_name or HOST_SPEAKER_NAME, "samples_saved": []}
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _compute_voice_batch_timeout(
    item_count: int,
    *,
    base_timeout: int = 240,
    per_item_sec: int = 60,
    max_timeout: int = 900,
) -> int:
    """Calcula timeout proporcional ao número de amigos com limite superior seguro."""
    extra = max(0, int(item_count) - 1) * per_item_sec
    return min(max_timeout, base_timeout + extra)


def _run_voice_harvest_batch_subprocess(
    mkv_path: Path,
    segments: list[dict[str, Any]],
    assignments: list[tuple[str, str]],
    max_samples: int = 3,
    video_id: int | None = None,
    timeout: int | None = None,
) -> list[dict[str, Any]]:
    """
    Executa a coleta de amostras de vários amigos em um único subprocesso isolado,
    gravando os segmentos uma única vez e reaproveitando o carregamento do SpeechBrain.
    """
    if not assignments:
        return []

    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    tmp_dir = Path(tempfile.mkdtemp(prefix="banido_harvest_batch_ipc_"))
    input_file = tmp_dir / "input.json"
    output_file = tmp_dir / "output.json"
    effective_timeout = (
        int(timeout)
        if timeout is not None
        else _compute_voice_batch_timeout(len(assignments), base_timeout=240, per_item_sec=60, max_timeout=900)
    )
    try:
        payload = {
            "mkv_path": str(mkv_path),
            "segments": segments,
            "assignments": [{"speaker_tag": tag, "friend_name": name} for tag, name in assignments],
            "max_samples": int(max_samples),
            "video_id": int(video_id) if video_id is not None else None,
        }
        input_file.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        cmd = [
            python_exe,
            "-u",
            "-m",
            "app.voice_bank",
            "--mode",
            "friend-batch",
            "--input-json",
            str(input_file),
            "--output-json",
            str(output_file),
        ]
        run_kwargs: dict[str, Any] = {
            "cwd": str(PROJECT_ROOT),
            "env": _build_worker_env(),
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": effective_timeout,
        }

        res = run_silent_tree(cmd, **run_kwargs)
        if res.returncode != 0:
            err_msg = (res.stderr or res.stdout or "").strip()[-400:]
            raise RuntimeError(f"Subprocesso de voz em lote falhou (código {res.returncode}): {err_msg}")

        if output_file.is_file():
            out_data = json.loads(output_file.read_text(encoding="utf-8"))
            items = out_data.get("items")
            if isinstance(items, list):
                return items

        raise RuntimeError(
            "Subprocesso de voz em lote terminou sem gravar o resultado; nenhuma amostra foi confirmada."
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _run_voice_rebuild_subprocess(
    friend_name: str | None = None,
    timeout: int | None = None,
    friend_names: list[str] | None = None,
) -> dict[str, Any]:
    """
    Executa o recálculo completo dos embeddings a partir dos arquivos .wav em vozes_amigos/
    em um subprocesso isolado, liberando memória PyTorch/CUDA ao finalizar.
    """
    clean_names = [str(n).strip() for n in (friend_names or []) if str(n or "").strip()]
    if friend_name and str(friend_name).strip():
        fn = str(friend_name).strip()
        if fn not in clean_names:
            clean_names.insert(0, fn)

    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    cmd = [python_exe, "-u", "-m", "app.voice_bank", "--mode", "rebuild"]
    for name in clean_names:
        cmd.extend(["--friend-name", name])

    effective_timeout = (
        int(timeout)
        if timeout is not None
        else (
            _compute_voice_batch_timeout(len(clean_names), base_timeout=360, per_item_sec=60, max_timeout=900)
            if len(clean_names) > 1
            else 360
        )
    )

    run_kwargs: dict[str, Any] = {
        "cwd": str(PROJECT_ROOT),
        "env": _build_worker_env(),
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": effective_timeout,
    }

    res = run_silent_tree(cmd, **run_kwargs)
    if res.returncode != 0:
        err_msg = (res.stderr or res.stdout or "").strip()[-400:]
        raise RuntimeError(f"Subprocesso de recálculo falhou (código {res.returncode}): {err_msg}")

    for line in reversed((res.stdout or "").splitlines()):
        if line.startswith("BANIDO_HARVEST_JSON:"):
            return json.loads(line.split("BANIDO_HARVEST_JSON:", 1)[1])
    return {"rebuilt_friends": [], "skipped_friends": [], "details": []}


def _ensure_not_busy(video_id: int | None, action_desc: str):
    with PROCESS_LOCK:
        reconcile_worker_processes()
        if 0 in ACTIVE_PROCESSES:
            raise HTTPException(
                status_code=409,
                detail=f"Não é possível {action_desc} enquanto a normalização de áudio em lote está em execução.",
            )
        if video_id is not None and video_id in ACTIVE_PROCESSES:
            raise HTTPException(
                status_code=409, detail=f"Não é possível {action_desc} enquanto este vídeo está sendo processado."
            )


def kill_process_tree(
    pid: int,
    *,
    job_object: Any = None,
    proc: Any = None,
    timeout: float = 10.0,
    wait_timeout: float = 5.0,
):
    if pid <= 0 and job_object is None and proc is None:
        return
    terminate_process_tree(
        proc=proc,
        job_object=job_object,
        pid=pid if pid > 0 else None,
        wait_timeout=wait_timeout,
        taskkill_timeout=timeout,
    )


def _cleanup_boot_log(info: dict[str, Any], append_to_job_log: bool = False):
    job_obj = info.get("job_object")
    if job_obj is not None:
        try:
            job_obj.close()
        except Exception:
            pass
    boot_fh = info.get("boot_fh")
    if boot_fh:
        try:
            boot_fh.close()
        except Exception:
            pass
    context_file: Path | None = info.get("context_file")
    if context_file and context_file.exists():
        try:
            context_file.unlink()
        except Exception:
            pass
    boot_log: Path | None = info.get("boot_log")
    if boot_log and boot_log.exists():
        if append_to_job_log:
            try:
                boot_txt = boot_log.read_text(encoding="utf-8", errors="replace").strip()
                if boot_txt:
                    job = get_job_by_id(info["job_id"])
                    if job and job.get("log_file"):
                        with open(job["log_file"], "a", encoding="utf-8") as lf:
                            lf.write(f"\n[{now_str()}] ❌ [ERRO DE INICIALIZAÇÃO DO WORKER]\n{boot_txt}\n")
            except Exception:
                pass
        try:
            boot_log.unlink()
        except Exception:
            pass


def shutdown_active_workers(wait_timeout: float = 5.0) -> int:
    """Encerra workers ativos e limpa recursos associados antes do encerramento do servidor."""
    with PROCESS_LOCK:
        active_items = list(ACTIVE_PROCESSES.items())
        ACTIVE_PROCESSES.clear()
    for _vid, info in active_items:
        proc = info.get("proc")
        job_obj = info.get("job_object")
        if proc and proc.poll() is None:
            kill_process_tree(proc.pid, job_object=job_obj, proc=proc, wait_timeout=wait_timeout)
        elif job_obj is not None:
            try:
                job_obj.close()
            except Exception:
                pass
        _cleanup_boot_log(info, append_to_job_log=False)
    return len(active_items)


def _cleanup_orphan_audio_norm_temps(mkv_path: Path | None = None):
    """Remove arquivos temporários de normalização (legados e curtos) caso um job seja cancelado."""
    targets: list[Path] = []
    if mkv_path is not None:
        targets.append(mkv_path.with_name(f".{mkv_path.stem}.audio_norm_tmp.mkv"))
        targets.append(mkv_path.with_name(f".{mkv_path.stem}.audio_norm_err.log"))
        for tag, ext in (("audio_norm", "_tmp.mkv"), ("audio_norm_err", ".log")):
            try:
                targets.append(build_short_temp_path(mkv_path, tag, ext))
            except OSError:
                pass
    elif OBS_RECORDINGS_DIR.exists():
        for pattern in (
            ".*.audio_norm_tmp.mkv",
            ".*.audio_norm_err.log",
            ".b_*_an_tmp.mkv",
            ".b_*_an.log",
        ):
            targets.extend(OBS_RECORDINGS_DIR.rglob(pattern))
    for p in dict.fromkeys(targets):
        try:
            safe_unlink_windows(p, missing_ok=True)
        except Exception:
            pass


def _record_worker_crash(info: dict[str, Any], ret: int) -> str:
    """F1: junta pilha, versões, RAM/VRAM e módulo que falhou; anexa ao log do job e devolve um resumo curto."""
    try:
        job_id = info["job_id"]
        pid = getattr(info.get("proc"), "pid", 0) or 0
        stage = crash_capture.last_known_stage(job_id, LOGS_DIR)
        crash = crash_capture.collect_crash_info(job_id, ret, LOGS_DIR, pid=pid, stage=stage)
        job = get_job_by_id(job_id)
        if job and job.get("log_file"):
            with open(job["log_file"], "a", encoding="utf-8") as lf:
                lf.write(f"\n[{now_str()}] ❌ [QUEDA DO PROCESSO]\n{crash['report_text']}\n")
        return crash["summary"]
    except Exception:
        return ""


def reconcile_worker_processes():
    """
    Verifica se algum subprocesso worker terminou e garante que o banco de dados
    nunca fique preso em 'processing' caso o subprocesso tenha morrido abruptamente.
    """
    # Cada processo encerrado é "reivindicado" (retirado do mapa) por uma única chamada. Antes, a fila,
    # as rotas e o painel podiam ver a mesma queda ao mesmo tempo e registrá-la/notificá-la duas vezes.
    claimed = []
    with PROCESS_LOCK:
        for vid, info in list(ACTIVE_PROCESSES.items()):
            ret = info["proc"].poll()
            if ret is not None and ACTIVE_PROCESSES.get(vid) is info:
                ACTIVE_PROCESSES.pop(vid, None)
                claimed.append((vid, info, ret))

    for vid, info, ret in claimed:
        job_id: int = info["job_id"]
        _cleanup_boot_log(info, append_to_job_log=(ret != 0))
        crash_summary = ""
        # ret == 1 com arquivos brutos ainda no disco = encerramento abrupto (ex.: Gerenciador de Tarefas no Windows)
        if ret != 0 and (ret != 1 or crash_capture.has_pending_crash_files(job_id, LOGS_DIR)):
            crash_summary = _record_worker_crash(info, ret)
        if vid == 0:
            job = get_job_by_id(job_id)
            if job and job.get("status") == "running":
                st = "completed" if ret == 0 else "error"
                finish_job_record(
                    job_id,
                    status=st,
                    error_detail="" if ret == 0 else f"Lote encerrou ({crash_summary or f'código {ret}'})",
                )
            if ret != 0:
                _cleanup_orphan_audio_norm_temps()
            continue

        video = get_video_by_id(vid, include_data=False)
        if video and video.get("status") == "processing":
            err_msg = f"Processo worker encerrou abruptamente ({crash_summary or f'código {ret}'}). Verifique o log."
            if has_video_data(vid):
                update_video_progress(vid, f"Aviso (transcrição e .SRT preservados!): {err_msg}", 1.0, "completed")
            else:
                update_video_progress(vid, f"Erro: {err_msg}", 0.0, "error")
            finish_job_record(job_id, status="error", last_step="Processo encerrado abruptamente", error_detail=err_msg)
            # O worker caiu sem avisar ninguém: o aviso de falha sai daqui (E4).
            from app.notifications import notify_job_end

            notify_job_end(job_id)
        else:
            job = get_job_by_id(job_id)
            if job and job.get("status") == "running":
                st = "completed" if ret == 0 else "error"
                finish_job_record(job_id, status=st)


def read_log_tail(log_path_str: str, max_lines: int = 250) -> str:
    p = security.resolve_contained_path(log_path_str, config.LOGS_DIR)
    if p is None or not p.is_file():
        return ""
    try:
        file_size = p.stat().st_size
        # Para arquivos grandes e leitura em cauda, faz seek nos últimos ~192 KB em O(1) em vez de ler o arquivo inteiro
        byte_window = max(65536, max_lines * 320) if max_lines > 0 else 0
        if max_lines > 0 and file_size > byte_window:
            with open(p, "rb") as fb:
                fb.seek(max(0, file_size - byte_window))
                chunk = fb.read().decode("utf-8", errors="replace")
            lines = chunk.splitlines(keepends=True)
            # Descartar a primeira linha parcial gerada pelo seek no meio da linha
            if len(lines) > 1:
                lines = lines[1:]
            tail_lines = lines[-max_lines:]
            return "... (linhas anteriores omitidas — abra no Histórico Completo para ver tudo) ...\n" + "".join(
                tail_lines
            )

        with open(p, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        if max_lines > 0 and len(lines) > max_lines:
            omitted = len(lines) - max_lines
            return (
                f"... ({omitted} linhas anteriores omitidas — abra no Histórico Completo para ver tudo) ...\n"
                + "".join(lines[-max_lines:])
            )
        return "".join(lines)
    except Exception as e:
        return f"[Erro ao ler arquivo de log: {e}]"


def launch_worker_subprocess(
    video_id: int,
    mode: str,
    manual_game: str,
    engine: str,
    custom_model: str,
    extra_context: str = "",
    normalize_audio: bool = False,
    separate_tracks: bool | None = None,
    notify_end: bool = True,
) -> dict[str, Any]:
    # Tudo dentro da trava: dois cliques (ou a fila + um clique) não podem iniciar dois workers juntos.
    with PROCESS_LOCK:
        return _launch_worker_locked(
            video_id,
            mode,
            manual_game,
            engine,
            custom_model,
            extra_context,
            normalize_audio,
            separate_tracks,
            notify_end,
        )


_START_MESSAGES_BY_MODE: dict[str, str] = {
    "normalize_audio": "Normalizando áudio YouTube Gold (Vídeo 4K 100% lossless)...",
    "ai_only": "Regerando análise criativa da IA...",
}
_DEFAULT_START_MESSAGE = "Inicializando processo dedicado de transcrição/IA..."


def _validate_worker_launch(
    video_id: int,
    mode: str,
    normalize_audio: bool,
) -> tuple[dict[str, Any], str, dict[str, Any] | None]:
    reconcile_worker_processes()
    from app import updater

    if updater.is_update_in_progress():
        raise HTTPException(
            status_code=409,
            detail="Há uma atualização em andamento. Aguarde a atualização terminar antes de iniciar um novo processamento.",
        )
    if 0 in ACTIVE_PROCESSES:
        raise HTTPException(
            status_code=409,
            detail="Já existe uma normalização de áudio em lote em execução. Aguarde ou cancele o lote antes.",
        )
    video = get_video_by_id(video_id, include_data=False)
    if not video:
        raise HTTPException(status_code=404, detail="Vídeo não encontrado")

    if video_id in ACTIVE_PROCESSES:
        existing = ACTIVE_PROCESSES[video_id]
        return (
            video,
            "",
            {
                "already_running": True,
                "job_id": existing["job_id"],
                "pid": existing["proc"].pid,
                "message": (
                    f"Este vídeo já está em processamento ativo (Job #{existing['job_id']}, PID {existing['proc'].pid})."
                ),
            },
        )

    # Um vídeo por vez na placa de vídeo: Whisper large-v3 + SpeechBrain não cabem duas vezes em 8 GB.
    if mode in GPU_MODES:
        em_gpu = [vid for vid, info in ACTIVE_PROCESSES.items() if vid != video_id and info.get("mode") in GPU_MODES]
        if em_gpu:
            raise HTTPException(
                status_code=409,
                detail=(
                    f"Já existe um vídeo sendo transcrito (vídeo #{em_gpu[0]}). A placa de vídeo só aguenta um "
                    "por vez: aguarde terminar ou coloque este vídeo na Fila."
                ),
            )

    # F8: confere o espaço em disco antes de começar (a normalização avulsa já faz a própria checagem)
    space_warning = ""
    if mode == "full":
        will_normalize = bool(normalize_audio) and not video.get("audio_normalized")
        space = check_process_space(video, will_normalize, TEMP_DIR, OBS_RECORDINGS_DIR)
        if space["level"] == SPACE_BLOCKED:
            raise HTTPException(status_code=507, detail=space["message"])
        if space["level"] == SPACE_WARNING:
            space_warning = space["message"]

    return video, space_warning, None


def _resolve_effective_model(engine: str, custom_model: str) -> str:
    if custom_model:
        return custom_model
    if engine == "gemini":
        return get_setting("google_model", DEFAULT_GOOGLE_MODEL)
    if engine == "nvidia":
        return get_setting("nvidia_model", DEFAULT_NVIDIA_MODEL)
    if engine == "ollama":
        return get_setting("ollama_model", "") or "ollama-local"
    return "claude-web-manual"


def _build_worker_command(
    job_id: int,
    video_id: int,
    mode: str,
    manual_game: str,
    engine: str,
    effective_model: str,
    extra_context: str,
    normalize_audio: bool,
    separate_tracks: bool | None,
    notify_end: bool,
) -> tuple[list[str], Path | None]:
    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    cmd = [
        python_exe,
        "-u",
        "-m",
        "app.worker",
        "--job-id",
        str(job_id),
        "--video-id",
        str(video_id),
        "--mode",
        mode,
        "--game",
        manual_game or "",
        "--engine",
        engine or "gemini",
        "--model",
        effective_model or "",
    ]
    context_file: Path | None = None
    if extra_context:
        TEMP_DIR.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f"job_{job_id}_context_",
            suffix=".txt",
            dir=str(TEMP_DIR),
            delete=False,
        ) as ctx_fh:
            ctx_fh.write(extra_context)
            context_file = Path(ctx_fh.name)
        cmd.extend(["--context-file", str(context_file)])
    if mode == "full" and normalize_audio:
        cmd.append("--normalize-audio")
    if mode == "full" and separate_tracks is not None:
        cmd.append("--separate-tracks" if separate_tracks else "--no-separate-tracks")
    if not notify_end:
        cmd.append("--no-notify")  # a fila manda um aviso só, no fim de tudo
    return cmd, context_file


def _rollback_failed_spawn(
    video_id: int,
    job_id: int,
    video: dict[str, Any],
    context_file: Path | None,
    boot_log: Path,
    spawn_err: Exception,
) -> None:
    if context_file is not None:
        try:
            context_file.unlink(missing_ok=True)
        except Exception:
            pass
    try:
        boot_log.unlink(missing_ok=True)
    except Exception:
        pass
    prev_status = str(video.get("status") or "unprocessed")
    prev_pct = float(video.get("progress_pct") or 0.0)
    err_detail = f"Falha ao iniciar processo worker: {spawn_err}"
    restore_status = (
        prev_status
        if prev_status and prev_status != "processing"
        else ("completed" if has_video_data(video_id) else "error")
    )
    restore_pct = prev_pct if restore_status == prev_status else (1.0 if restore_status == "completed" else 0.0)
    update_video_progress(video_id, err_detail[:200], restore_pct, restore_status)
    finish_job_record(
        job_id,
        status="error",
        last_step="Falha ao iniciar processo worker",
        error_detail=err_detail,
    )


def _launch_worker_locked(
    video_id: int,
    mode: str,
    manual_game: str,
    engine: str,
    custom_model: str,
    extra_context: str,
    normalize_audio: bool,
    separate_tracks: bool | None,
    notify_end: bool,
) -> dict[str, Any]:
    video, space_warning, already_running = _validate_worker_launch(video_id, mode, normalize_audio)
    if already_running is not None:
        return already_running
    # Salvar imediatamente o jogo e o contexto escolhidos no vídeo e no histórico de jogos
    clean_game, clean_ctx = manual_game.strip(), extra_context.strip()
    if mode in ("full", "ai_only") and (clean_game or clean_ctx):
        update_video_game_and_context(
            video_id=video_id,
            game_name=clean_game or None,
            session_context=clean_ctx or None,
            save_default_context=bool(clean_game and clean_ctx),
        )
    if mode == "normalize_audio" or (mode == "full" and normalize_audio):
        AUDIO_NORM_CHECK_CACHE.pop(video_id, None)
    effective_model = _resolve_effective_model(engine, custom_model)
    job_id = create_job_record(
        video_id=video_id, filename=video["filename"], engine=engine, model=effective_model, manual_game=manual_game
    )["job_id"]
    update_video_progress(video_id, _START_MESSAGES_BY_MODE.get(mode, _DEFAULT_START_MESSAGE), 0.02, "processing")
    cmd, context_file = _build_worker_command(
        job_id,
        video_id,
        mode,
        manual_game,
        engine,
        effective_model,
        extra_context,
        normalize_audio,
        separate_tracks,
        notify_end,
    )
    # Capturar stderr de inicialização (ex: ImportError / DLL CUDA) para nunca falhar silenciosamente
    boot_log = LOGS_DIR / f"job_{job_id}_boot.log"
    try:
        proc, boot_fh, job_obj = _unpack_spawn_result(_spawn_worker(cmd, boot_log))
    except Exception as spawn_err:
        _rollback_failed_spawn(video_id, job_id, video, context_file, boot_log, spawn_err)
        raise
    set_job_pid(job_id, proc.pid)
    ACTIVE_PROCESSES[video_id] = {
        "proc": proc,
        "job_id": job_id,
        "mode": mode,
        "boot_log": boot_log,
        "boot_fh": boot_fh,
        "job_object": job_obj,
        "context_file": context_file,
    }
    return {
        "success": True,
        "already_running": False,
        "job_id": job_id,
        "pid": proc.pid,
        "message": f"Processamento iniciado (Job #{job_id}, PID {proc.pid})",
        "space_warning": space_warning,
    }
