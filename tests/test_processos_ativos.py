"""Issue #130: processos ativos com trava (sem queda registrada duas vezes) e um vídeo por vez na GPU."""

import threading
import time

import pytest
from fastapi import HTTPException

import app.worker_control as wc


class _ProcFalso:
    def __init__(self, ret=None, pid=4321):
        self.ret, self.pid = ret, pid

    def poll(self):
        return self.ret


@pytest.fixture
def mapa_limpo(monkeypatch):
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    return wc.ACTIVE_PROCESSES


def test_queda_e_tratada_uma_vez_so_com_chamadas_simultaneas(mapa_limpo, monkeypatch):
    mapa_limpo[5] = {"proc": _ProcFalso(ret=3221226505), "job_id": 99, "mode": "full"}
    registros = []

    def _registrar(info, ret):
        time.sleep(0.05)  # janela em que, antes, a outra thread via o mesmo processo
        registros.append(ret)
        return "queda"

    monkeypatch.setattr(wc, "_record_worker_crash", _registrar)
    monkeypatch.setattr(wc, "_cleanup_boot_log", lambda info, append_to_job_log=False: None)
    monkeypatch.setattr(wc.crash_capture, "has_pending_crash_files", lambda *a: True)
    monkeypatch.setattr(wc, "get_video_by_id", lambda vid, include_data=True: {"status": "completed"})
    monkeypatch.setattr(wc, "get_job_by_id", lambda jid: {"status": "error"})

    threads = [threading.Thread(target=wc.reconcile_worker_processes) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert registros == [3221226505]
    assert 5 not in mapa_limpo


def _preparar_inicio(monkeypatch):
    monkeypatch.setattr(wc, "get_video_by_id", lambda vid, include_data=True: {"id": vid, "filename": f"{vid}.mkv"})
    monkeypatch.setattr(wc, "check_process_space", lambda *a: {"level": "ok", "message": ""})


def test_segundo_video_na_gpu_e_recusado(mapa_limpo, monkeypatch):
    _preparar_inicio(monkeypatch)
    mapa_limpo[1] = {"proc": _ProcFalso(), "job_id": 10, "mode": "full"}
    monkeypatch.setattr(wc, "create_job_record", lambda **k: pytest.fail("não deveria criar job"))
    with pytest.raises(HTTPException) as e:
        wc.launch_worker_subprocess(2, "full", "", "gemini", "")
    assert e.value.status_code == 409 and "um por vez" in e.value.detail


def test_reanalise_so_com_ia_nao_e_bloqueada_pela_gpu(mapa_limpo, monkeypatch):
    _preparar_inicio(monkeypatch)
    mapa_limpo[1] = {"proc": _ProcFalso(), "job_id": 10, "mode": "full"}
    monkeypatch.setattr(wc, "create_job_record", lambda **k: {"job_id": 77})
    monkeypatch.setattr(wc, "update_video_progress", lambda *a, **k: None)
    monkeypatch.setattr(wc, "set_job_pid", lambda *a: None)
    monkeypatch.setattr(wc, "_spawn_worker", lambda cmd, log: (_ProcFalso(pid=555), None))
    out = wc.launch_worker_subprocess(2, "ai_only", "", "gemini", "modelo")
    assert out["job_id"] == 77 and 2 in mapa_limpo


def test_dois_inicios_juntos_do_mesmo_video_criam_um_worker(mapa_limpo, monkeypatch):
    _preparar_inicio(monkeypatch)
    criados = []

    def _criar(**k):
        time.sleep(0.05)  # antes, a segunda chamada passava pela checagem neste intervalo
        criados.append(1)
        return {"job_id": len(criados)}

    monkeypatch.setattr(wc, "create_job_record", _criar)
    monkeypatch.setattr(wc, "update_video_progress", lambda *a, **k: None)
    monkeypatch.setattr(wc, "set_job_pid", lambda *a: None)
    monkeypatch.setattr(wc, "_spawn_worker", lambda cmd, log: (_ProcFalso(pid=555), None))
    resultados = []
    threads = [
        threading.Thread(target=lambda: resultados.append(wc.launch_worker_subprocess(3, "full", "", "gemini", "m")))
        for _ in range(2)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(criados) == 1
    assert sorted(r.get("already_running", False) for r in resultados) == [False, True]
