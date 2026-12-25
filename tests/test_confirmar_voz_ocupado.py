"""Confirmar voz não pode gravar por cima de um processamento que começou no meio (issue #130)."""

import threading
import time

import pytest
from fastapi import HTTPException

from pathlib import Path
from app import config, worker_control
from app.routers import voices


class _ProcVivo:
    pid = 0

    def poll(self):
        return None


def _video():
    return {
        "id": 7,
        "file_path": "/tmp/nao_existe.mkv",
        "srt_path": "",
        "game_name": "Jogo",
        "duration_sec": 10.0,
        "mosaic_path": "",
        "data": {"segments": [{"speaker": "SPEAKER_01", "text": "oi", "start": 0.0, "end": 1.0}]},
    }


@pytest.fixture
def ambiente(monkeypatch):
    salvos = []
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", Path("/tmp"))
    monkeypatch.setattr(voices, "get_video_by_id", lambda vid: _video())
    monkeypatch.setattr(voices, "export_srt_file", lambda segs, path: None)
    monkeypatch.setattr(voices, "resolve_canonical_friend_name", lambda nome: nome)
    monkeypatch.setattr(voices, "format_transcript_for_ai", lambda *a, **k: "")
    monkeypatch.setattr(voices, "build_youtube_description", lambda data: "")
    monkeypatch.setattr(voices, "list_known_voice_names", lambda **k: [])
    monkeypatch.setattr(voices, "save_video_result", lambda **k: salvos.append(k))
    monkeypatch.setattr(voices, "_run_voice_harvest_subprocess", lambda **k: {"ok": True})
    worker_control.ACTIVE_PROCESSES.clear()
    yield salvos
    worker_control.ACTIVE_PROCESSES.clear()


def _req():
    return voices.SpeakerConfirmRequest(video_id=7, speaker_tag="SPEAKER_01", friend_name="Amigo")


def _marca_processando(vid=7):
    worker_control.ACTIVE_PROCESSES[vid] = {"proc": _ProcVivo(), "job_id": 1, "mode": "full"}


def test_confirmacao_normal_salva(ambiente):
    resp = voices.confirm_speaker(_req())
    assert resp["updated_segments"] == 1
    assert len(ambiente) == 1


def test_processamento_comeca_enquanto_espera_a_trava(ambiente):
    resultado = {}

    def confirmar():
        try:
            voices.confirm_speaker(_req())
            resultado["ok"] = True
        except HTTPException as e:
            resultado["status"] = e.status_code

    with worker_control.get_video_lock(7):
        t = threading.Thread(target=confirmar)
        t.start()
        time.sleep(0.1)  # a confirmação passou da primeira checagem e espera a trava
        _marca_processando()
    t.join(timeout=5)

    assert resultado == {"status": 409}
    assert ambiente == []


def test_processamento_comeca_durante_a_extracao_das_amostras(ambiente, monkeypatch):
    srt_chamadas = []
    monkeypatch.setattr(voices, "export_srt_file", lambda segs, path: srt_chamadas.append(path))

    def extrai_e_alguem_inicia(**k):
        _marca_processando()
        return {"ok": True}

    monkeypatch.setattr(voices, "_run_voice_harvest_subprocess", extrai_e_alguem_inicia)
    with pytest.raises(HTTPException) as erro:
        voices.confirm_speaker(_req())
    assert erro.value.status_code == 409
    assert ambiente == []
    assert srt_chamadas == []


def test_amostras_do_host_rechecam_dentro_da_trava(ambiente, monkeypatch):
    chamadas = []
    monkeypatch.setattr(voices, "_run_voice_harvest_subprocess", lambda **k: chamadas.append(k) or {})
    resultado = {}

    def coletar():
        try:
            voices.harvest_host_samples(7)
        except HTTPException as e:
            resultado["status"] = e.status_code

    with worker_control.VOICE_BANK_LOCK:
        t = threading.Thread(target=coletar)
        t.start()
        time.sleep(0.1)
        _marca_processando()
    t.join(timeout=5)

    assert resultado == {"status": 409}
    assert chamadas == []
