"""Regressão: foco exclusivo em Windows e retornos neutros seguros fora de Windows."""

import os
from pathlib import Path

from fastapi.testclient import TestClient

from app import config, crash_capture, game_guard, mosaic_generator, obs_fixer, obs_panel, setup_check, updater
from app.main import API_AUTH_TOKEN, app
from app.transcription import runtime as transcription_runtime


def test_start_sh_removido():
    assert not (Path(config.PROJECT_ROOT) / "start.sh").exists()


def test_setup_check_install_hint_apenas_windows():
    hint = setup_check._install_hint("Gyan.FFmpeg")
    assert "winget install Gyan.FFmpeg" in hint
    assert "brew" not in hint.lower()
    assert "apt" not in hint.lower()


def test_update_restart_sem_launcher_cita_apenas_bat(monkeypatch):
    monkeypatch.setattr(updater, "launched_by_launcher", lambda: False)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    res = client.post("/api/update/restart")
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is False
    assert "Iniciar_Banido_Studio.bat" in body["message"]
    assert "start.sh" not in body["message"]


def test_obs_panel_prefixos_audio_apenas_wasapi():
    assert obs_panel._AUDIO_ID_PREFIXES == ("wasapi_",)


def test_modulos_de_sistema_retornam_neutro_fora_do_windows(monkeypatch):
    monkeypatch.delenv("BANIDO_RAM_LABEL", raising=False)
    monkeypatch.setattr(os, "name", "posix")

    assert config._detect_ram_label() == "Auto-detectado"
    assert crash_capture.ram_mb() == {"free": None, "proc": None}
    assert transcription_runtime._log_memory_status() is None
    assert game_guard.lower_current_process_priority() is False
    assert game_guard._list_running_process_names() == set()
    assert obs_fixer._is_obs_running() is False
    assert mosaic_generator._load_timestamp_font() is not None
