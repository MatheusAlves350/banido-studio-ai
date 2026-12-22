"""IPC para executar o reconhecimento de vozes (SpeechBrain/PyTorch) em subprocesso isolado (issue #127).

Evita carregar PyTorch/CUDA no mesmo processo depois do Whisper/ctranslate2, prevenindo quedas nativas
como 0xC0000409 no Windows. Se o subprocesso falhar ou estourar o tempo limite, registra diagnóstico
e devolve as falas originais (mantendo a separação Anfitrião x Discord) sem perder o trabalho do Whisper.

Este módulo importa apenas biblioteca padrão e `app.config` para respeitar as fronteiras de importação.
"""
from collections import deque
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Any
from collections.abc import Callable

from app.config import PROJECT_ROOT, VENV_PYTHON
from app.win_subproc import (
    WindowsJobObject,
    assign_process_to_new_job,
    popen_silent,
    terminate_process_tree,
)

PROGRESS_PREFIX = "BANIDO_PROGRESS:"
DEFAULT_MIN_RECOGNITION_SEC = 0.45
STDERR_TAIL_LINES = 80


def has_eligible_discord_segments(
    segments: list[dict[str, Any]],
    host_speaker_name: str,
    min_sec: float = DEFAULT_MIN_RECOGNITION_SEC,
) -> bool:
    """Retorna True se houver ao menos uma fala fora do anfitrião com duração suficiente para o SpeechBrain."""
    host_low = str(host_speaker_name or "").strip().lower()
    for seg in segments or ():
        if not isinstance(seg, dict):
            continue
        speaker_low = str(seg.get("speaker") or "").strip().lower()
        if speaker_low == host_low:
            continue
        try:
            dur = float(seg.get("end", 0.0)) - float(seg.get("start", 0.0))
        except (TypeError, ValueError):
            continue
        if dur >= min_sec:
            return True
    return False


def _format_exit_code_hex(rc: int) -> str:
    return f"0x{rc & 0xFFFFFFFF:08X}"


def _build_ipc_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    existing_pp = env.get("PYTHONPATH", "")
    root_str = str(PROJECT_ROOT)
    env["PYTHONPATH"] = f"{root_str}{os.pathsep}{existing_pp}" if existing_pp else root_str
    return env


def _format_stderr_tail(stderr_lines: deque[str]) -> str:
    tail = "\n".join(stderr_lines).strip()
    if not tail:
        return ""
    return f"\n[VOZES] Últimas linhas de stderr do subprocesso:\n{tail}"


def run_voice_cluster_subprocess(
    audio_path: Path,
    raw_segments: list[dict[str, Any]],
    exclude_host: bool,
    progress_callback: Callable[[str, float], None] | None = None,
    chunk_timeline: list[tuple[float, float, Path]] | None = None,
    hype_scores: list[dict[str, Any]] | None = None,
    timeout_sec: float | None = None,
) -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]]]:
    """
    Executa `python -u -m app.voice_bank --mode cluster` em processo isolado com IPC via arquivos JSON.

    Em caso de falha (ex.: 0xC0000409, OOM, timeout ou JSON ausente/inválido), registra um aviso claro
    com o código hexadecimal e o final do stderr e retorna `(raw_segments, {})`.
    """
    effective_timeout = (
        float(timeout_sec)
        if timeout_sec is not None
        else float(max(600, int(len(raw_segments) * 1.5)))
    )
    python_exe = str(VENV_PYTHON) if VENV_PYTHON.exists() else sys.executable
    ipc_dir = Path(tempfile.mkdtemp(prefix="banido_cluster_ipc_"))
    input_json = ipc_dir / "input.json"
    output_json = ipc_dir / "output.json"

    proc: subprocess.Popen[str] | None = None
    job_obj: WindowsJobObject | None = None
    stderr_lines: deque[str] = deque(maxlen=STDERR_TAIL_LINES)
    stderr_thread: threading.Thread | None = None
    timed_out = threading.Event()
    timer: threading.Timer | None = None

    def _on_timeout() -> None:
        timed_out.set()
        if proc is not None and proc.poll() is None:
            terminate_process_tree(proc, job_obj, wait_timeout=2.0, force=True)

    try:
        serialized_timeline = (
            [[float(s), float(e), str(p)] for s, e, p in chunk_timeline]
            if chunk_timeline is not None
            else None
        )
        payload = {
            "audio_path": str(audio_path),
            "segments": raw_segments,
            "exclude_host": bool(exclude_host),
            "chunk_timeline": serialized_timeline,
            "hype_scores": hype_scores,
        }
        input_json.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        cmd = [
            python_exe,
            "-u",
            "-m",
            "app.voice_bank",
            "--mode",
            "cluster",
            "--input-json",
            str(input_json),
            "--output-json",
            str(output_json),
        ]
        popen_kwargs: dict[str, Any] = {
            "cwd": str(PROJECT_ROOT),
            "env": _build_ipc_env(),
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if os.name != "nt":
            popen_kwargs["start_new_session"] = True

        proc = popen_silent(cmd, **popen_kwargs)
        job_obj = assign_process_to_new_job(proc)

        def _drain_stderr() -> None:
            if proc is None or proc.stderr is None:
                return
            try:
                for line in proc.stderr:
                    stderr_lines.append(line.rstrip("\r\n"))
            except Exception:
                pass

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True)
        stderr_thread.start()

        timer = threading.Timer(effective_timeout, _on_timeout)
        timer.daemon = True
        timer.start()

        if proc.stdout is not None:
            for line in proc.stdout:
                if line.startswith(PROGRESS_PREFIX):
                    raw_evt = line[len(PROGRESS_PREFIX):].strip()
                    try:
                        evt = json.loads(raw_evt)
                    except (ValueError, TypeError):
                        print(line, end="", flush=True)
                        continue
                    if progress_callback and isinstance(evt, dict) and "msg" in evt and "pct" in evt:
                        try:
                            progress_callback(str(evt["msg"]), float(evt["pct"]))
                        except Exception as cb_err:
                            print(f"[VOZES] Aviso ao atualizar progresso: {cb_err}", flush=True)
                else:
                    print(line, end="", flush=True)

        try:
            rc = proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            timed_out.set()
            terminate_process_tree(proc, job_obj, wait_timeout=5.0, force=True)
            rc = proc.returncode if proc.returncode is not None else -1

        if timer is not None:
            timer.cancel()
        if stderr_thread is not None:
            stderr_thread.join(timeout=2.0)

        if timed_out.is_set():
            print(
                f"[VOZES] AVISO: subprocesso de reconhecimento de vozes excedeu o limite de {effective_timeout:.0f}s "
                f"e foi encerrado. Mantendo transcrição original (Anfitrião vs Discord)."
                f"{_format_stderr_tail(stderr_lines)}",
                flush=True,
            )
            return raw_segments, {}

        if rc != 0:
            hex_code = _format_exit_code_hex(rc)
            print(
                f"[VOZES] AVISO: subprocesso de reconhecimento de vozes encerrou com erro "
                f"(código {rc} / {hex_code}). Mantendo transcrição original (Anfitrião vs Discord) "
                f"sem perder o trabalho do Whisper."
                f"{_format_stderr_tail(stderr_lines)}",
                flush=True,
            )
            return raw_segments, {}

        if not output_json.is_file():
            print(
                "[VOZES] AVISO: subprocesso de reconhecimento de vozes terminou sem gerar o arquivo JSON de saída. "
                f"Mantendo transcrição original (Anfitrião vs Discord).{_format_stderr_tail(stderr_lines)}",
                flush=True,
            )
            return raw_segments, {}

        result = json.loads(output_json.read_text(encoding="utf-8"))
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("segments"), list)
            or not isinstance(result.get("speaker_samples"), dict)
        ):
            print(
                "[VOZES] AVISO: subprocesso de reconhecimento de vozes retornou JSON em formato inválido. "
                f"Mantendo transcrição original (Anfitrião vs Discord).{_format_stderr_tail(stderr_lines)}",
                flush=True,
            )
            return raw_segments, {}

        return result["segments"], result["speaker_samples"]

    except Exception as exc:
        if stderr_thread is not None and stderr_thread.is_alive():
            stderr_thread.join(timeout=1.0)
        print(
            f"[VOZES] AVISO: falha no subprocesso isolado de reconhecimento de vozes ({exc}). "
            f"Mantendo transcrição original (Anfitrião vs Discord).{_format_stderr_tail(stderr_lines)}",
            flush=True,
        )
        return raw_segments, {}

    finally:
        if timer is not None:
            timer.cancel()
        if proc is not None and proc.poll() is None:
            terminate_process_tree(proc, job_obj, wait_timeout=5.0, force=True)
        if job_obj is not None:
            try:
                job_obj.close()
            except Exception:
                pass
        if proc is not None:
            for stream in (proc.stdout, proc.stderr):
                if stream is not None:
                    try:
                        stream.close()
                    except Exception:
                        pass
        if stderr_thread is not None and stderr_thread.is_alive():
            stderr_thread.join(timeout=2.0)
        shutil.rmtree(ipc_dir, ignore_errors=True)
