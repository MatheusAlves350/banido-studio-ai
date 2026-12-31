"""Testes unitários para Windows Job Objects, --context-file, rollback de spawn,
cancelamento sincronizado e timeouts em ffmpeg/ffprobe.
"""

import ast
import ctypes
import os
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any

import pytest

from app import audio_pipeline
from app import lossless_media
from app import mosaic_generator
from app import voice_bank
from app import voice_bank_samples
from app import win_subproc
from app import worker
from app import worker_control as wc
from app.routers import processing as processing_router
from app.transcription import voice_ipc


# ------------------------------------------------------------------ 1. Windows Job Objects e fallback


class _FakeKernel32:
    def __init__(self, *, set_info_ok: int = 1, assign_ok: int = 1, terminate_ok: int = 1) -> None:
        self.set_info_ok = set_info_ok
        self.assign_ok = assign_ok
        self.terminate_ok = terminate_ok
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.last_limit_flags: int | None = None

    def CreateJobObjectW(self, attrs: Any, name: Any) -> int:
        self.calls.append(("CreateJobObjectW", (attrs, name)))
        return 0x1234

    def SetInformationJobObject(self, handle: Any, info_class: int, info_ptr: Any, info_len: int) -> int:
        # Lê LimitFlags da estrutura passada por referência
        struct_obj = ctypes.cast(info_ptr, ctypes.POINTER(win_subproc._JOBOBJECT_EXTENDED_LIMIT_INFORMATION)).contents
        self.last_limit_flags = int(struct_obj.BasicLimitInformation.LimitFlags)
        self.calls.append(("SetInformationJobObject", (handle, info_class, info_len)))
        return self.set_info_ok

    def OpenProcess(self, access: int, inherit: bool, pid: int) -> int:
        self.calls.append(("OpenProcess", (access, inherit, pid)))
        return 0x5678

    def AssignProcessToJobObject(self, job_handle: Any, proc_handle: Any) -> int:
        self.calls.append(("AssignProcessToJobObject", (job_handle, proc_handle)))
        return self.assign_ok

    def TerminateJobObject(self, job_handle: Any, exit_code: int) -> int:
        self.calls.append(("TerminateJobObject", (job_handle, exit_code)))
        return self.terminate_ok

    def CloseHandle(self, handle: Any) -> int:
        self.calls.append(("CloseHandle", (handle,)))
        return 1


def test_windows_job_object_configura_kill_on_close_associa_e_encerra(monkeypatch):
    fake_k32 = _FakeKernel32()
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc, "_get_kernel32", lambda: fake_k32)

    proc = types.SimpleNamespace(pid=4242, _handle=0x9999, wait=lambda timeout=None: 0)
    job = win_subproc.assign_process_to_new_job(proc)

    assert job is not None
    assert fake_k32.last_limit_flags == win_subproc.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    assert ("AssignProcessToJobObject", (0x1234, 0x9999)) in fake_k32.calls

    win_subproc.terminate_process_tree(proc, job, wait_timeout=2.0)
    assert ("TerminateJobObject", (0x1234, 1)) in fake_k32.calls
    assert ("CloseHandle", (0x1234,)) in fake_k32.calls
    assert job.handle is None


def test_windows_job_object_usa_open_process_quando_proc_nao_tem_handle(monkeypatch):
    fake_k32 = _FakeKernel32()
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc, "_get_kernel32", lambda: fake_k32)

    proc = types.SimpleNamespace(pid=7777)
    job = win_subproc.assign_process_to_new_job(proc)
    assert job is not None
    assert (
        "OpenProcess",
        (win_subproc.PROCESS_SET_QUOTA | win_subproc.PROCESS_TERMINATE, False, 7777),
    ) in fake_k32.calls
    assert ("AssignProcessToJobObject", (0x1234, 0x5678)) in fake_k32.calls
    # Handle temporário do OpenProcess deve ter sido fechado imediatamente
    assert ("CloseHandle", (0x5678,)) in fake_k32.calls
    job.close()
    assert ("CloseHandle", (0x1234,)) in fake_k32.calls


def test_windows_job_object_fecha_handle_e_faz_fallback_taskkill_quando_assign_falha(monkeypatch):
    fake_k32 = _FakeKernel32(assign_ok=0)
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc, "_get_kernel32", lambda: fake_k32)

    proc = types.SimpleNamespace(pid=8888, _handle=0x1111, wait=lambda timeout=None: 0)
    job = win_subproc.assign_process_to_new_job(proc)
    assert job is None
    # Job Object criado deve ter sido fechado ao falhar AssignProcessToJobObject
    assert ("CloseHandle", (0x1234,)) in fake_k32.calls

    taskkill_calls: list[tuple[Any, dict[str, Any]]] = []

    def fake_run_silent(cmd, **kwargs):
        taskkill_calls.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(win_subproc, "run_silent", fake_run_silent)
    wc.kill_process_tree(8888, job_object=job, proc=proc, timeout=7.5, wait_timeout=1.0)

    assert len(taskkill_calls) == 1
    cmd, kwargs = taskkill_calls[0]
    assert cmd == ["taskkill", "/F", "/T", "/PID", "8888"]
    assert kwargs["timeout"] == 7.5


def test_windows_job_object_fecha_handle_quando_set_information_falha(monkeypatch):
    fake_k32 = _FakeKernel32(set_info_ok=0)
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc, "_get_kernel32", lambda: fake_k32)

    assert win_subproc.WindowsJobObject.create_kill_on_close() is None
    assert ("CloseHandle", (0x1234,)) in fake_k32.calls


# ------------------------------------------------------------------ 2. Encerramento de árvore (filho + neto) em timeout


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


@pytest.mark.skipif(os.name == "nt", reason="Teste de os.killpg / processo neto POSIX")
def test_run_silent_tree_encerra_filho_e_neto_em_timeout(tmp_path):
    pid_file = tmp_path / "grandchild.pid"
    child_code = (
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "gc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        f"Path({str(pid_file)!r}).write_text(str(gc.pid), encoding='utf-8')\n"
        "time.sleep(30)\n"
    )
    with pytest.raises(subprocess.TimeoutExpired):
        win_subproc.run_silent_tree(
            [sys.executable, "-c", child_code],
            capture_output=True,
            text=True,
            timeout=0.6,
        )

    assert pid_file.exists()
    gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
    # Aguarda um instante para o kernel colher o processo neto
    deadline = time.time() + 2.0
    while time.time() < deadline and _pid_alive(gc_pid):
        time.sleep(0.05)
    assert not _pid_alive(gc_pid), f"Processo neto {gc_pid} ficou órfão após timeout"


@pytest.mark.skipif(os.name == "nt", reason="Teste de grupo de processo POSIX")
def test_voice_cluster_subprocess_timeout_encerra_neto_e_limpa_ipc(tmp_path, monkeypatch):
    fake_root = tmp_path / "fake_proj"
    pkg = fake_root / "app"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("", encoding="utf-8")
    gc_pid_file = tmp_path / "gc_cluster.pid"
    (pkg / "voice_bank.py").write_text(
        "import subprocess, sys, time\n"
        "from pathlib import Path\n"
        "gc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
        f"Path({str(gc_pid_file)!r}).write_text(str(gc.pid), encoding='utf-8')\n"
        "print('iniciado', flush=True)\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    ipc_parent = tmp_path / "ipc_parent"
    ipc_parent.mkdir()
    monkeypatch.setattr(voice_ipc.tempfile, "tempdir", str(ipc_parent))
    monkeypatch.setattr(voice_ipc, "PROJECT_ROOT", fake_root)
    monkeypatch.setattr(voice_ipc, "VENV_PYTHON", Path(sys.executable))

    raw = [{"start": 0.0, "end": 2.0, "speaker": "Discord", "text": "teste"}]
    out_segs, out_samples = voice_ipc.run_voice_cluster_subprocess(
        tmp_path / "disc.wav", raw, exclude_host=True, timeout_sec=0.6
    )
    assert out_segs is raw
    assert out_samples == {}
    assert list(ipc_parent.glob("banido_cluster_ipc_*")) == []
    assert gc_pid_file.exists()
    gc_pid = int(gc_pid_file.read_text(encoding="utf-8").strip())
    deadline = time.time() + 2.0
    while time.time() < deadline and _pid_alive(gc_pid):
        time.sleep(0.05)
    assert not _pid_alive(gc_pid), f"Processo neto {gc_pid} do voice_ipc ficou órfão"


def test_voice_harvest_e_rebuild_usam_run_silent_tree_e_limpam_tmp_em_timeout(tmp_path, monkeypatch):
    tmp_parent = tmp_path / "harvest_tmp"
    tmp_parent.mkdir()
    monkeypatch.setattr(wc.tempfile, "tempdir", str(tmp_parent))

    def _raise_timeout(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))

    monkeypatch.setattr(wc, "run_silent_tree", _raise_timeout)

    with pytest.raises(subprocess.TimeoutExpired):
        wc._run_voice_harvest_subprocess("harvest", tmp_path / "v.mkv", [{"start": 0, "end": 2}])
    assert list(tmp_parent.glob("banido_harvest_ipc_*")) == []

    with pytest.raises(subprocess.TimeoutExpired):
        wc._run_voice_rebuild_subprocess(friend_name="Joao", timeout=15)


def test_voice_harvest_batch_e_rebuild_multi_usam_run_silent_tree_timeout_proporcional_e_limpam_tmp(
    tmp_path, monkeypatch
):
    assert wc._compute_voice_batch_timeout(1, base_timeout=240, per_item_sec=60, max_timeout=900) == 240
    assert wc._compute_voice_batch_timeout(5, base_timeout=240, per_item_sec=60, max_timeout=900) == 480
    assert wc._compute_voice_batch_timeout(20, base_timeout=240, per_item_sec=60, max_timeout=900) == 900

    tmp_parent = tmp_path / "harvest_batch_tmp"
    tmp_parent.mkdir()
    monkeypatch.setattr(wc.tempfile, "tempdir", str(tmp_parent))

    seen_timeouts: list[int] = []
    seen_cmds: list[list[str]] = []

    def _raise_timeout(cmd, **kwargs):
        seen_cmds.append(list(cmd))
        seen_timeouts.append(int(kwargs.get("timeout", 0)))
        raise subprocess.TimeoutExpired(cmd, kwargs.get("timeout", 1))

    monkeypatch.setattr(wc, "run_silent_tree", _raise_timeout)

    assignments = [(f"Voz_{i}", f"Amigo_{i}") for i in range(5)]
    with pytest.raises(subprocess.TimeoutExpired):
        wc._run_voice_harvest_batch_subprocess(
            tmp_path / "v.mkv",
            [{"start": 0, "end": 2}],
            assignments,
            video_id=10,
        )
    assert list(tmp_parent.glob("banido_harvest_batch_ipc_*")) == []
    assert seen_timeouts[-1] == 480
    assert "--mode" in seen_cmds[-1] and seen_cmds[-1][seen_cmds[-1].index("--mode") + 1] == "friend-batch"

    with pytest.raises(subprocess.TimeoutExpired):
        wc._run_voice_rebuild_subprocess(friend_names=["Kaio", "Rafa", "Léo", "Bia", "Duda"])
    assert seen_timeouts[-1] == 600
    assert seen_cmds[-1].count("--friend-name") == 5


# ------------------------------------------------------------------ 3. --context-file (> 40.000 chars)


def test_launch_worker_envia_contexto_longo_por_arquivo_utf8_e_worker_limpa(tmp_path, monkeypatch):
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(wc, "TEMP_DIR", tmp_path / "temp")
    monkeypatch.setattr(wc, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir(parents=True)
    monkeypatch.setattr(
        wc, "get_video_by_id", lambda vid, include_data=True: {"id": vid, "filename": "v.mkv", "status": "unprocessed"}
    )
    monkeypatch.setattr(wc, "check_process_space", lambda *a: {"level": "ok", "message": ""})
    monkeypatch.setattr(wc, "update_video_game_and_context", lambda **kw: None)
    monkeypatch.setattr(wc, "create_job_record", lambda **kw: {"job_id": 501})
    monkeypatch.setattr(wc, "update_video_progress", lambda *a, **k: None)
    monkeypatch.setattr(wc, "set_job_pid", lambda *a: None)

    captured_cmd: list[str] = []

    def _fake_spawn(cmd, boot_log):
        captured_cmd.extend(cmd)
        return types.SimpleNamespace(pid=9001, poll=lambda: None), None, None

    monkeypatch.setattr(wc, "_spawn_worker", _fake_spawn)

    long_context = ("Contexto épico com acentuação — " * 1600) + "FIM"
    assert len(long_context) > 40000

    res = wc.launch_worker_subprocess(12, "ai_only", "Valorant", "gemini", "m", extra_context=long_context)
    assert res["success"] is True
    assert "--context" not in captured_cmd
    assert "--context-file" in captured_cmd

    ctx_file_str = captured_cmd[captured_cmd.index("--context-file") + 1]
    ctx_path = Path(ctx_file_str)
    assert ctx_path.is_file()
    assert wc.ACTIVE_PROCESSES[12]["context_file"] == ctx_path

    # Worker lê e remove o arquivo temporário
    loaded = worker._resolve_extra_context("", ctx_file_str)
    assert loaded == long_context
    assert not ctx_path.exists()

    # Retrocompatibilidade com --context direto
    assert worker._resolve_extra_context("contexto legado", "") == "contexto legado"


# ------------------------------------------------------------------ 4. Fechamento de handles e rollback de spawn


def test_spawn_worker_fecha_boot_fh_quando_popen_falha(tmp_path, monkeypatch):
    boot_log = tmp_path / "job_1_boot.log"
    opened_handles: list[Any] = []
    real_open = open

    def _spy_open(*args, **kwargs):
        fh = real_open(*args, **kwargs)
        opened_handles.append(fh)
        return fh

    monkeypatch.setattr("builtins.open", _spy_open)
    monkeypatch.setattr(wc, "popen_silent", lambda *a, **k: (_ for _ in ()).throw(OSError("WinError 206")))

    with pytest.raises(OSError, match="WinError 206"):
        wc._spawn_worker(["python", "-m", "app.worker"], boot_log)

    assert len(opened_handles) == 1
    assert opened_handles[0].closed is True


def test_segmented_audio_extractor_fecha_err_fh_quando_popen_falha(tmp_path, monkeypatch):
    mkv = tmp_path / "video.mkv"
    mkv.write_bytes(b"fake")
    seg_dir = tmp_path / "seg"
    seg_dir.mkdir()

    monkeypatch.setattr(audio_pipeline, "get_audio_stream_count_and_duration", lambda *a: (1, 10.0))

    opened_handles: list[Any] = []
    real_open = open

    extractor = audio_pipeline.SegmentedAudioExtractor(mkv, seg_dir)

    def _spy_open(path, *args, **kwargs):
        fh = real_open(path, *args, **kwargs)
        if Path(path) == extractor.stderr_log:
            opened_handles.append(fh)
        return fh

    monkeypatch.setattr("builtins.open", _spy_open)
    monkeypatch.setattr(audio_pipeline, "popen_silent", lambda *a, **k: (_ for _ in ()).throw(OSError("spawn failed")))

    with pytest.raises(OSError, match="spawn failed"):
        extractor.start()

    assert len(opened_handles) == 1
    assert opened_handles[0].closed is True


def test_launch_worker_faz_rollback_de_status_job_e_context_file_em_falha_de_spawn(tmp_path, monkeypatch):
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(wc, "TEMP_DIR", tmp_path / "temp")
    monkeypatch.setattr(wc, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir(parents=True)
    monkeypatch.setattr(
        wc,
        "get_video_by_id",
        lambda vid, include_data=True: {"id": vid, "filename": "v.mkv", "status": "unprocessed", "progress_pct": 0.0},
    )
    monkeypatch.setattr(wc, "check_process_space", lambda *a: {"level": "ok", "message": ""})
    monkeypatch.setattr(wc, "update_video_game_and_context", lambda **kw: None)
    monkeypatch.setattr(wc, "create_job_record", lambda **kw: {"job_id": 601})

    progress_calls: list[tuple[Any, ...]] = []
    finish_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(wc, "update_video_progress", lambda *a, **k: progress_calls.append(a))
    monkeypatch.setattr(wc, "finish_job_record", lambda job_id, **kw: finish_calls.append({"job_id": job_id, **kw}))
    monkeypatch.setattr(wc, "_spawn_worker", lambda cmd, log: (_ for _ in ()).throw(OSError("falha spawn")))

    with pytest.raises(OSError, match="falha spawn"):
        wc.launch_worker_subprocess(20, "full", "CS2", "gemini", "m", extra_context="contexto")

    assert 20 not in wc.ACTIVE_PROCESSES
    assert progress_calls[0][3] == "processing"
    assert progress_calls[-1][3] == "unprocessed"
    assert finish_calls == [
        {
            "job_id": 601,
            "status": "error",
            "last_step": "Falha ao iniciar processo worker",
            "error_detail": "Falha ao iniciar processo worker: falha spawn",
        }
    ]
    assert list((tmp_path / "temp").glob("job_601_context_*.txt")) == []


def test_start_normalize_batch_faz_rollback_de_job_em_falha_de_spawn(tmp_path, monkeypatch):
    monkeypatch.setattr(processing_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(processing_router, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir(parents=True)
    monkeypatch.setattr(processing_router, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(processing_router, "sync_obs_videos", lambda *a: None)
    monkeypatch.setattr(processing_router, "create_job_record", lambda **kw: {"job_id": 701})
    finish_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        processing_router,
        "finish_job_record",
        lambda job_id, **kw: finish_calls.append({"job_id": job_id, **kw}),
    )
    monkeypatch.setattr(
        processing_router, "_spawn_worker", lambda cmd, log: (_ for _ in ()).throw(OSError("spawn batch err"))
    )

    with pytest.raises(OSError, match="spawn batch err"):
        processing_router._start_normalize_batch_locked()

    assert 0 not in processing_router.ACTIVE_PROCESSES
    assert len(finish_calls) == 1
    assert finish_calls[0]["job_id"] == 701
    assert finish_calls[0]["status"] == "error"


# ------------------------------------------------------------------ 5. Cancelamento sincronizado e ordem wait -> cleanup


def test_cancel_normalize_batch_e_reset_video_aguardam_wait_antes_de_cleanup(monkeypatch):
    events: list[str] = []

    class _OrderedProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def poll(self) -> None:
            return None

        def wait(self, timeout: float | None = None) -> int:
            events.append(f"wait:{self.pid}")
            return 0

    class _FakeJob:
        def terminate(self, code: int = 1) -> bool:
            events.append("job_terminate")
            return True

        def close(self) -> None:
            events.append("job_close")

    active_map: dict[int, dict[str, Any]] = {
        0: {"proc": _OrderedProc(100), "job_id": 10, "mode": "normalize_batch", "job_object": _FakeJob()},
        7: {"proc": _OrderedProc(200), "job_id": 20, "mode": "full", "job_object": _FakeJob()},
    }
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", active_map)
    monkeypatch.setattr(processing_router, "ACTIVE_PROCESSES", active_map)
    monkeypatch.setattr(processing_router, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(
        processing_router,
        "_cleanup_boot_log",
        lambda info, append_to_job_log=False: events.append(f"cleanup_boot:{info['job_id']}"),
    )
    monkeypatch.setattr(
        processing_router,
        "_cleanup_orphan_audio_norm_temps",
        lambda *a: events.append("cleanup_temps"),
    )
    monkeypatch.setattr(processing_router, "get_all_videos", lambda: [])
    monkeypatch.setattr(processing_router, "get_job_by_id", lambda jid: None)
    monkeypatch.setattr(processing_router, "finish_job_record", lambda *a, **k: None)
    monkeypatch.setattr(processing_router, "get_video_by_id", lambda vid, **kw: {"id": vid, "file_path": "/tmp/a.mkv"})
    monkeypatch.setattr(processing_router, "has_video_data", lambda vid: False)
    monkeypatch.setattr(processing_router, "reset_video_status", lambda *a, **k: None)

    res_batch = processing_router.cancel_normalize_batch()
    assert res_batch["cancelled"] is True
    assert (
        events.index("job_terminate")
        < events.index("wait:100")
        < events.index("cleanup_boot:10")
        < events.index("cleanup_temps")
    )

    events.clear()
    res_vid = processing_router.reset_video(7)
    assert res_vid["cancelled_job_id"] == 20
    assert (
        events.index("job_terminate")
        < events.index("wait:200")
        < events.index("cleanup_boot:20")
        < events.index("cleanup_temps")
    )


def test_cancelamento_concorrente_com_reconcile_nao_causa_corrida(monkeypatch):
    class _SlowProc:
        def __init__(self, pid: int) -> None:
            self.pid = pid

        def poll(self) -> None:
            return None

        def wait(self, timeout: float | None = None) -> int:
            time.sleep(0.02)
            return 0

    active_map: dict[int, dict[str, Any]] = {
        0: {"proc": _SlowProc(301), "job_id": 31, "mode": "normalize_batch"},
        9: {"proc": _SlowProc(302), "job_id": 32, "mode": "full"},
    }
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", active_map)
    monkeypatch.setattr(processing_router, "ACTIVE_PROCESSES", active_map)
    monkeypatch.setattr(processing_router, "kill_process_tree", lambda *a, **k: None)
    monkeypatch.setattr(processing_router, "_cleanup_boot_log", lambda *a, **k: None)
    monkeypatch.setattr(processing_router, "_cleanup_orphan_audio_norm_temps", lambda *a, **k: None)
    monkeypatch.setattr(processing_router, "get_all_videos", lambda: [])
    monkeypatch.setattr(processing_router, "get_job_by_id", lambda jid: None)
    monkeypatch.setattr(processing_router, "finish_job_record", lambda *a, **k: None)
    monkeypatch.setattr(processing_router, "get_video_by_id", lambda vid, **kw: None)
    monkeypatch.setattr(processing_router, "has_video_data", lambda vid: False)
    monkeypatch.setattr(processing_router, "reset_video_status", lambda *a, **k: None)

    batch_results: list[bool] = []
    reset_results: list[Any] = []
    errors: list[Exception] = []

    def _run_cancel() -> None:
        try:
            batch_results.append(processing_router.cancel_normalize_batch()["cancelled"])
        except Exception as exc:
            errors.append(exc)

    def _run_reset() -> None:
        try:
            reset_results.append(processing_router.reset_video(9)["cancelled_job_id"])
        except Exception as exc:
            errors.append(exc)

    def _run_reconcile() -> None:
        try:
            wc.reconcile_worker_processes()
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=_run_cancel),
        threading.Thread(target=_run_cancel),
        threading.Thread(target=_run_reset),
        threading.Thread(target=_run_reset),
        threading.Thread(target=_run_reconcile),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert batch_results.count(True) == 1
    assert reset_results.count(32) == 1
    assert active_map == {}


# ------------------------------------------------------------------ 6. Timeouts nas 11 chamadas de ffmpeg/ffprobe


def test_timeouts_lossless_media_limpam_temporarios_e_retornam_erro(tmp_path, monkeypatch):
    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"0" * 4096)

    # 1) export_lossless_highlight
    monkeypatch.setattr(lossless_media, "CLIPS_DIR", tmp_path / "clips")
    monkeypatch.setattr(lossless_media, "get_audio_stream_count_and_duration", lambda *a: (1, 120.0))

    def _timeout_export(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        Path(cmd[-1]).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(lossless_media, "run_silent", _timeout_export)
    res_exp = lossless_media.export_lossless_highlight(mkv, 0.0, 10.0, "corte_teste")
    assert res_exp["success"] is False
    assert "tempo limite" in res_exp["error"]
    assert list((tmp_path / "clips").glob("*")) == []

    # 2) embed_chapters_into_mkv
    monkeypatch.setattr(lossless_media, "find_mkvpropedit", lambda: None)

    def _timeout_chapters(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        Path(cmd[-1]).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(lossless_media, "run_silent", _timeout_chapters)
    res_ch = lossless_media.embed_chapters_into_mkv(mkv, [{"timestamp": "00:00:00", "title": "Intro"}], [])
    assert res_ch["success"] is False
    assert "tempo limite" in res_ch["error"]
    assert not mkv.with_name(f".{mkv.stem}.chapters_tmp.mkv").exists()

    # 3) remove_original_mix_backup
    monkeypatch.setattr(
        lossless_media,
        "inspect_mkv_audio_norm",
        lambda *a: {"audio_streams": 2, "video_streams": 1, "original_backup_index": 1},
    )

    def _timeout_strip(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        Path(cmd[-1]).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(lossless_media, "run_silent", _timeout_strip)
    res_rm = lossless_media.remove_original_mix_backup(mkv)
    assert res_rm["success"] is False
    assert "tempo limite" in res_rm["error"]
    assert not mkv.with_name(f".{mkv.stem}.strip_backup_tmp.mkv").exists()


def test_timeouts_voice_bank_e_samples_limpam_temporarios(tmp_path, monkeypatch):
    mkv = tmp_path / "v.mkv"
    mkv.write_bytes(b"fake")

    # 4 & 5) voice_bank.extract_voice_preview_wav e extract_highlight_preview_wav
    monkeypatch.setattr(voice_bank, "get_audio_stream_count_and_duration", lambda *a: (3, 60.0))

    def _timeout_vb(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        Path(cmd[-1]).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(voice_bank, "run_silent", _timeout_vb)

    wav1 = tmp_path / "preview_voice.wav"
    assert voice_bank.extract_speaker_preview_wav(mkv, 1.0, 5.0, wav1, is_host=False) is False
    assert not wav1.exists()

    wav2 = tmp_path / "preview_hl.wav"
    assert voice_bank.extract_highlight_preview_wav(mkv, 1.0, 10.0, wav2) is False
    assert not wav2.exists()

    # 6 & 7) voice_bank_samples.harvest_voice_samples_from_mkv e harvest_host_voice_samples_from_mkv
    monkeypatch.setattr(voice_bank, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(voice_bank, "get_classifier", lambda: object())
    monkeypatch.setattr(voice_bank_samples, "get_audio_stream_count_and_duration", lambda *a: (3, 60.0))
    monkeypatch.setattr(voice_bank_samples, "_save_embeddings_to_bank", lambda *a, **k: None)

    def _timeout_vbs(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        Path(cmd[-1]).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(voice_bank_samples, "run_silent", _timeout_vbs)

    segs_friend = [{"start": 1.0, "end": 5.0, "speaker": "Voz_1", "text": "fala longa de teste"}]
    res_f = voice_bank_samples.harvest_friend_voice_samples_from_mkv(mkv, segs_friend, "Voz_1", "Amigo", max_samples=1)
    assert res_f["samples_saved"] == []

    segs_host = [
        {"start": 1.0, "end": 5.0, "speaker": voice_bank_samples.HOST_SPEAKER_NAME, "text": "fala longa do host"}
    ]
    res_h = voice_bank_samples.harvest_host_voice_samples_from_mkv(mkv, segs_host, max_samples=1)
    assert res_h["samples_saved"] == []


def test_timeouts_mosaic_generator_em_ffprobe_single_e_lotes_cuda_cpu(tmp_path, monkeypatch):
    mkv = tmp_path / "v.mkv"
    mkv.write_bytes(b"fake")

    # 8) get_video_duration (ffprobe) -> generate_video_mosaic retorna False e remove temp_dir
    def _timeout_probe(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(mosaic_generator, "run_silent", _timeout_probe)
    out_jpg = tmp_path / "mosaico.jpg"
    assert mosaic_generator.generate_video_mosaic(mkv, out_jpg) is False
    assert not (tmp_path / "temp_mosaic_mosaico").exists()

    # 9) _extract_single_frame
    def _timeout_single(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        Path(cmd[-1]).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(mosaic_generator, "run_silent", _timeout_single)
    single_frame = tmp_path / "single.jpg"
    assert mosaic_generator._extract_single_frame(mkv, "10.00", single_frame, 560, 315, use_cuda=False) is False
    assert not single_frame.exists()

    # 10 & 11) extract_frames (lote CUDA + lote CPU)
    seen_timeouts: list[tuple[bool, float]] = []

    def _timeout_batches(cmd, **kwargs):
        assert kwargs.get("timeout", 0) > 0
        seen_timeouts.append(("-hwaccel" in cmd, float(kwargs["timeout"])))
        for arg in cmd:
            if arg.endswith(".jpg"):
                Path(arg).write_bytes(b"parcial")
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(mosaic_generator, "run_silent", _timeout_batches)
    frames_dir = tmp_path / "frames"
    frames_dir.mkdir()
    frames, used_cuda = mosaic_generator.extract_frames(mkv, [10.0, 20.0], frames_dir, 560, 315)
    assert used_cuda is False
    assert frames == [None, None]
    assert list(frames_dir.glob("*.jpg")) == []
    # Deve ter tentado lote CUDA (True) e lote CPU (False) com timeout explícito
    assert any(is_cuda for is_cuda, _ in seen_timeouts)
    assert any(not is_cuda for is_cuda, _ in seen_timeouts)


# ------------------------------------------------------------------ 7. Limite AST e auxiliares de início do worker


def _cyclomatic_complexity(node: ast.AST) -> int:
    complexity = 1
    for child in ast.walk(node):
        if isinstance(
            child,
            (
                ast.If,
                ast.For,
                ast.AsyncFor,
                ast.While,
                ast.ExceptHandler,
                ast.IfExp,
                ast.With,
                ast.AsyncWith,
                ast.Assert,
            ),
        ):
            complexity += 1
        elif isinstance(child, ast.BoolOp):
            complexity += len(child.values) - 1
        elif isinstance(child, ast.comprehension):
            complexity += len(child.ifs)
    return complexity


def test_launch_worker_locked_respeita_limites_ast_de_linhas_e_complexidade():
    source_path = Path(__file__).resolve().parents[1] / "app" / "worker_control.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"), filename=str(source_path))
    funcs = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}

    for helper_name in (
        "_validate_worker_launch",
        "_resolve_effective_model",
        "_build_worker_command",
        "_rollback_failed_spawn",
        "_launch_worker_locked",
    ):
        assert helper_name in funcs, f"Função esperada ausente em worker_control.py: {helper_name}"

    launch_fn = funcs["_launch_worker_locked"]
    assert launch_fn.end_lineno is not None
    line_count = launch_fn.end_lineno - launch_fn.lineno + 1
    cc = _cyclomatic_complexity(launch_fn)

    assert line_count < 70, f"_launch_worker_locked excedeu o limite de linhas: {line_count}"
    assert cc < 15, f"_launch_worker_locked excedeu o limite de complexidade ciclomática: {cc}"


def test_validate_worker_launch_cobre_guardas_http_already_running_e_aviso_disco(monkeypatch):
    from fastapi import HTTPException

    monkeypatch.setattr(wc, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {0: {"proc": types.SimpleNamespace(pid=1), "job_id": 1}})
    with pytest.raises(HTTPException) as exc_batch:
        wc._validate_worker_launch(10, "full", False)
    assert exc_batch.value.status_code == 409

    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(wc, "get_video_by_id", lambda vid, include_data=False: None)
    with pytest.raises(HTTPException) as exc_missing:
        wc._validate_worker_launch(10, "full", False)
    assert exc_missing.value.status_code == 404

    sample_video = {"id": 10, "filename": "v.mkv", "audio_normalized": 0}
    monkeypatch.setattr(wc, "get_video_by_id", lambda vid, include_data=False: sample_video)
    monkeypatch.setattr(
        wc,
        "ACTIVE_PROCESSES",
        {10: {"proc": types.SimpleNamespace(pid=321), "job_id": 44, "mode": "full"}},
    )
    vid, warning, already = wc._validate_worker_launch(10, "full", False)
    assert vid is sample_video
    assert warning == ""
    assert (
        already is not None and already["already_running"] is True and already["job_id"] == 44 and already["pid"] == 321
    )

    monkeypatch.setattr(
        wc,
        "ACTIVE_PROCESSES",
        {99: {"proc": types.SimpleNamespace(pid=654), "job_id": 45, "mode": "full"}},
    )
    with pytest.raises(HTTPException) as exc_gpu:
        wc._validate_worker_launch(10, "full", False)
    assert exc_gpu.value.status_code == 409

    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(
        wc,
        "check_process_space",
        lambda *a: {"level": wc.SPACE_BLOCKED, "message": "Sem espaço"},
    )
    with pytest.raises(HTTPException) as exc_space:
        wc._validate_worker_launch(10, "full", True)
    assert exc_space.value.status_code == 507

    monkeypatch.setattr(
        wc,
        "check_process_space",
        lambda *a: {"level": wc.SPACE_WARNING, "message": "Espaço baixo"},
    )
    vid_ok, warning_ok, already_ok = wc._validate_worker_launch(10, "full", False)
    assert vid_ok is sample_video
    assert warning_ok == "Espaço baixo"
    assert already_ok is None


def test_resolve_effective_model_por_provedor_e_custom(monkeypatch):
    settings = {
        "google_model": "gemini-custom",
        "nvidia_model": "nvidia-custom",
        "ollama_model": "qwen3:8b",
    }
    monkeypatch.setattr(wc, "get_setting", lambda key, default="": settings.get(key, default))

    assert wc._resolve_effective_model("gemini", "modelo-manual") == "modelo-manual"
    assert wc._resolve_effective_model("gemini", "") == "gemini-custom"
    assert wc._resolve_effective_model("nvidia", "") == "nvidia-custom"
    assert wc._resolve_effective_model("ollama", "") == "qwen3:8b"

    settings["ollama_model"] = ""
    assert wc._resolve_effective_model("ollama", "") == "ollama-local"
    assert wc._resolve_effective_model("claude-web", "") == "claude-web-manual"


def test_build_worker_command_monta_flags_context_file_e_python(tmp_path, monkeypatch):
    monkeypatch.setattr(wc, "TEMP_DIR", tmp_path / "temp")
    monkeypatch.setattr(wc, "VENV_PYTHON", tmp_path / "nao_existe_python")

    cmd, ctx_file = wc._build_worker_command(
        job_id=77,
        video_id=5,
        mode="full",
        manual_game="CS2",
        engine="gemini",
        effective_model="gemini-2.5",
        extra_context="ação com acentuação",
        normalize_audio=True,
        separate_tracks=False,
        notify_end=False,
    )

    assert cmd[0] == sys.executable
    assert "--normalize-audio" in cmd
    assert "--no-separate-tracks" in cmd
    assert "--no-notify" in cmd
    assert ctx_file is not None and ctx_file.is_file()
    assert ctx_file.read_text(encoding="utf-8") == "ação com acentuação"
    assert cmd[cmd.index("--context-file") + 1] == str(ctx_file)

    fake_venv_py = tmp_path / "venv_python"
    fake_venv_py.write_text("", encoding="utf-8")
    monkeypatch.setattr(wc, "VENV_PYTHON", fake_venv_py)

    cmd_ai, ctx_none = wc._build_worker_command(
        job_id=78,
        video_id=5,
        mode="ai_only",
        manual_game="",
        engine="",
        effective_model="",
        extra_context="",
        normalize_audio=True,
        separate_tracks=True,
        notify_end=True,
    )
    assert cmd_ai[0] == str(fake_venv_py)
    assert ctx_none is None
    assert "--context-file" not in cmd_ai
    assert "--normalize-audio" not in cmd_ai
    assert "--separate-tracks" not in cmd_ai
    assert "--no-notify" not in cmd_ai


def test_rollback_failed_spawn_limpa_temporarios_e_restaura_status_processing(tmp_path, monkeypatch):
    ctx_file = tmp_path / "job_10_context.txt"
    boot_log = tmp_path / "job_10_boot.log"
    ctx_file.write_text("ctx", encoding="utf-8")
    boot_log.write_text("err", encoding="utf-8")

    progress_calls: list[tuple[Any, ...]] = []
    finish_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(wc, "update_video_progress", lambda *a: progress_calls.append(a))
    monkeypatch.setattr(wc, "finish_job_record", lambda jid, **kw: finish_calls.append({"job_id": jid, **kw}))
    monkeypatch.setattr(wc, "has_video_data", lambda vid: True)

    wc._rollback_failed_spawn(
        video_id=30,
        job_id=10,
        video={"status": "processing", "progress_pct": 0.4},
        context_file=ctx_file,
        boot_log=boot_log,
        spawn_err=OSError("boom"),
    )

    assert not ctx_file.exists()
    assert not boot_log.exists()
    assert progress_calls[-1][2:] == (1.0, "completed")
    assert finish_calls[-1]["job_id"] == 10 and finish_calls[-1]["status"] == "error"

    monkeypatch.setattr(wc, "has_video_data", lambda vid: False)
    wc._rollback_failed_spawn(
        video_id=31,
        job_id=11,
        video={"status": "processing", "progress_pct": 0.4},
        context_file=None,
        boot_log=tmp_path / "missing_boot.log",
        spawn_err=RuntimeError("sem dados"),
    )
    assert progress_calls[-1][2:] == (0.0, "error")
