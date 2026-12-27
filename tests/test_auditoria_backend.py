"""Testes das correções de backend da auditoria (#132.2, #132.3, #132.5 e segurança/corridas)."""

import ctypes
import io
import json
import os
import subprocess
import tempfile
import types
import zipfile
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


def test_sanitize_filename_windows_and_edge_cases():
    from app.lossless_media import sanitize_filename

    for reserved in ("CON", "con", "PRN", "AUX", "NUL", "COM1", "COM9", "LPT1", "LPT9"):
        assert sanitize_filename(reserved).upper() != reserved
        assert sanitize_filename(reserved).startswith("_")
    assert sanitize_filename("CON.mkv") == "_CON.mkv"
    assert sanitize_filename("CON .mkv") == "_CON .mkv"
    assert sanitize_filename("lpt1.tar.gz") == "_lpt1.tar.gz"
    # Nomes parecidos que NÃO são reservados devem ficar intactos
    assert sanitize_filename("CONAN") == "CONAN"
    assert sanitize_filename("COM10") == "COM10"

    # Caracteres de controle \x00-\x1f removidos
    assert sanitize_filename("a\x00b\x1fc\nd\re") == "abcde"

    # Pontos e espaços finais removidos inclusive após o corte [:max_len]
    assert sanitize_filename("nome...") == "nome"
    assert sanitize_filename("aaaaaaaaaa .txt", max_len=12) == "aaaaaaaaaa"
    assert sanitize_filename("CON" + " " * 20, max_len=10) == "_CON"

    # Nunca retorna string vazia
    for empty_like in ("", "***", "///", "...", " - . "):
        assert sanitize_filename(empty_like) == "video"


def test_run_power_action_sleep_uses_ctypes(monkeypatch):
    from app import queue_manager as qm

    chamadas = []

    class FakeSetSuspend:
        argtypes = None
        restype = None

        def __call__(self, *args):
            chamadas.append(args)
            return self._ret

    fake_fn = FakeSetSuspend()
    fake_fn._ret = 1
    fake_powrprof = types.SimpleNamespace(SetSuspendState=fake_fn)
    fake_windll = types.SimpleNamespace(powrprof=fake_powrprof)

    loaded_dlls = []

    def fake_win_dll(name, use_last_error=False):
        loaded_dlls.append((name, use_last_error))
        return getattr(fake_windll, name, None)

    monkeypatch.setattr(qm.os, "name", "nt")
    monkeypatch.setattr(qm.ctypes, "WinDLL", fake_win_dll, raising=False)
    monkeypatch.setattr(qm.ctypes, "windll", None, raising=False)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("não deveria usar rundll32/Popen"))

    assert qm.run_power_action("sleep") is True
    assert ("powrprof", True) in loaded_dlls
    assert fake_fn.argtypes == [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
    assert fake_fn.restype is ctypes.c_ubyte
    assert chamadas == [(False, False, False)]

    fake_fn._ret = 0
    assert qm.run_power_action("sleep") is False

    monkeypatch.setattr(qm.os, "name", "posix")
    assert qm.run_power_action("sleep") is False


def test_pick_folder_windows_uses_env_var_without_interpolation(monkeypatch):
    from app import first_run

    capturado = {}
    caminho_utf8 = r"C:\Vídeos\Gravações OBS"

    def fake_run(cmd, **kwargs):
        capturado["cmd"] = cmd
        capturado["env"] = kwargs.get("env") or {}
        out_file = capturado["env"].get("BANIDO_DIALOG_OUT")
        assert out_file and os.path.isfile(out_file)
        with open(out_file, "w", encoding="utf-8") as fh:
            fh.write(caminho_utf8)
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    titulo_malicioso = "x'); Write-Host ‘boom’;"
    monkeypatch.setattr(first_run.os, "name", "nt")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")
    monkeypatch.setattr(first_run.subprocess, "run", fake_run)

    out = first_run.pick_folder_windows(titulo_malicioso)
    assert out == caminho_utf8
    assert not os.path.exists(capturado["env"]["BANIDO_DIALOG_OUT"])
    assert capturado["cmd"][0] == r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    script = capturado["cmd"][-1]
    assert "$env:BANIDO_DIALOG_TITLE" in script
    assert "$env:BANIDO_DIALOG_OUT" in script
    assert "TopMost = $true" in script
    assert "IFileOpenDialog" in script
    assert "FOS_PICKFOLDERS = 0x20" in script
    assert "FOS_FORCEFILESYSTEM = 0x40" in script
    assert "0x800704C7" in script
    assert "[System.IO.File]::WriteAllText" in script
    assert "[Console]::OutputEncoding" not in script
    assert "GetDirectoryName" not in script
    assert "OpenFileDialog" not in script
    assert "FolderBrowserDialog" not in script
    assert titulo_malicioso not in script
    assert "boom" not in script
    assert capturado["env"]["BANIDO_DIALOG_TITLE"] == titulo_malicioso


def test_pick_folder_windows_trata_erro_returncode_e_cancelamento(monkeypatch):
    from app import first_run

    monkeypatch.setattr(first_run.os, "name", "nt")
    vistos = []

    # Cancelamento normal: returncode 0 e arquivo de saída vazio não geram erro
    def fake_cancel(*args, **kwargs):
        out_file = kwargs["env"]["BANIDO_DIALOG_OUT"]
        vistos.append(out_file)
        assert os.path.isfile(out_file)
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(first_run.subprocess, "run", fake_cancel)
    assert first_run.pick_folder_windows("Cancelar") == ""
    assert not os.path.exists(vistos[-1])

    # Falha do PowerShell: returncode != 0 levanta RuntimeError com stderr e limpa arquivo temporário
    def fake_error(*args, **kwargs):
        out_file = kwargs["env"]["BANIDO_DIALOG_OUT"]
        vistos.append(out_file)
        return types.SimpleNamespace(returncode=1, stdout=b"", stderr="Falha COM no dialogo".encode("utf-8"))

    monkeypatch.setattr(first_run.subprocess, "run", fake_error)
    with pytest.raises(RuntimeError, match="Falha COM no dialogo"):
        first_run.pick_folder_windows("Erro")
    assert not os.path.exists(vistos[-1])


def test_pick_folder_windows_rejeita_concorrencia_e_libera_trava(monkeypatch):
    import threading
    from app import first_run

    # Fora do Windows retorna vazio sem prender a trava
    monkeypatch.setattr(first_run.os, "name", "posix")
    assert first_run.pick_folder_windows("Linux") == ""
    assert not first_run._FOLDER_PICKER_LOCK.locked()

    # No Windows, segunda chamada concorrente falha com FolderPickerBusyError
    monkeypatch.setattr(first_run.os, "name", "nt")
    entered = threading.Event()
    release = threading.Event()
    arquivos_temp = []

    def slow_run(*args, **kwargs):
        out_file = kwargs["env"]["BANIDO_DIALOG_OUT"]
        arquivos_temp.append(out_file)
        entered.set()
        release.wait(timeout=5)
        with open(out_file, "w", encoding="utf-8") as fh:
            fh.write("D:\\OBS")
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(first_run.subprocess, "run", slow_run)

    resultados = {}

    def worker():
        resultados["folder"] = first_run.pick_folder_windows("Primeiro")

    t = threading.Thread(target=worker)
    t.start()
    assert entered.wait(timeout=5)
    try:
        with pytest.raises(first_run.FolderPickerBusyError):
            first_run.pick_folder_windows("Segundo")
    finally:
        release.set()
        t.join(timeout=5)

    assert resultados["folder"] == "D:\\OBS"
    assert not os.path.exists(arquivos_temp[-1])
    assert not first_run._FOLDER_PICKER_LOCK.locked()

    # Libera trava e remove arquivo temporário mesmo em TimeoutExpired
    def timeout_run(*args, **kwargs):
        arquivos_temp.append(kwargs["env"]["BANIDO_DIALOG_OUT"])
        raise subprocess.TimeoutExpired(cmd="powershell.exe", timeout=600)

    monkeypatch.setattr(first_run.subprocess, "run", timeout_run)
    with pytest.raises(subprocess.TimeoutExpired):
        first_run.pick_folder_windows("Timeout")
    assert not os.path.exists(arquivos_temp[-1])
    assert not first_run._FOLDER_PICKER_LOCK.locked()


def test_cancel_waiting_and_invalid_deadline(tmp_path, monkeypatch):
    from app import database as db
    from app import queue_manager as qm

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "q.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()
    qm.ensure_table()

    conn = db.get_connection()
    conn.execute("INSERT INTO videos (filename, file_path) VALUES ('a.mkv', ?)", (str(tmp_path / "a.mkv"),))
    conn.commit()
    vid = conn.execute("SELECT id FROM videos").fetchone()[0]
    conn.close()

    qm.add_to_queue([vid], start_time="23:00", after="shutdown", confirm_power=True)
    db.save_setting(qm.K_POWER_ACTION, "shutdown")
    db.save_setting(qm.K_POWER_DEADLINE, "nao-e-numero")

    assert qm.pending_power() is None
    assert qm.cancel_waiting() == 1
    assert db.get_setting(qm.K_START_AT, "") == ""
    assert db.get_setting(qm.K_POWER_ACTION, "") == ""
    assert db.get_setting(qm.K_POWER_DEADLINE, "") == ""
    assert db.get_setting(qm.K_AFTER, "") == "none"

    # tick() com deadline inválido não explode
    db.save_setting(qm.K_POWER_ACTION, "shutdown")
    db.save_setting(qm.K_POWER_DEADLINE, "invalido")
    res = qm.tick(active_video_ids=set, launcher=lambda **k: None, power=lambda a: False, notifier=lambda t, x: None)
    assert res == "waiting_power"


def test_prune_directory_ignores_oserror_on_stat(tmp_path, monkeypatch):
    from app.security import prune_directory

    sumiu = tmp_path / "sumiu.wav"
    sumiu.write_bytes(b"a" * 2000)
    antigo = tmp_path / "antigo.wav"
    antigo.write_bytes(b"b" * 2000)
    novo = tmp_path / "novo.wav"
    novo.write_bytes(b"c" * 2000)
    os.utime(antigo, (1000, 1000))
    os.utime(novo, (2000, 2000))

    real_stat = Path.stat

    def fake_stat(self, *args, **kwargs):
        if self == sumiu:
            raise FileNotFoundError("apagado por outra requisição")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", fake_stat)
    removed = prune_directory(tmp_path, max_bytes=2000, keep_newest=1)
    assert removed == 1
    assert not antigo.exists()
    assert novo.exists()


def test_is_non_retryable_ai_error_word_boundary():
    from app.ai.base import _is_non_retryable_ai_error

    assert _is_non_retryable_ai_error(RuntimeError("token 4012 exceeded")) is False
    assert _is_non_retryable_ai_error(RuntimeError("error code 4030")) is False
    assert _is_non_retryable_ai_error(RuntimeError("request id 1401")) is False
    assert _is_non_retryable_ai_error(RuntimeError("503 Service Unavailable")) is False

    assert _is_non_retryable_ai_error(RuntimeError("HTTP 401")) is True
    assert _is_non_retryable_ai_error(RuntimeError("HTTP 403 forbidden")) is True
    assert _is_non_retryable_ai_error(RuntimeError("401 API_KEY_INVALID")) is True


def test_nvidia_stream_non_retryable_does_not_fallback():
    from app.ai.nvidia import _call_nvidia_single

    chamadas = []

    class FakeCompletions:
        def create(self, **kwargs):
            chamadas.append(kwargs.get("stream"))
            raise RuntimeError("HTTP 401 Unauthorized")

    fake_client = types.SimpleNamespace(chat=types.SimpleNamespace(completions=FakeCompletions()))
    with pytest.raises(RuntimeError, match="401"):
        _call_nvidia_single(fake_client, [{"role": "user", "content": "hi"}], model_name="deepseek-r1")
    assert chamadas == [True]


def test_backup_verify_uri_special_chars_and_size_limit(tmp_path, monkeypatch):
    from app import backup as bk
    from app import config
    from app import database as db

    monkeypatch.setattr(config, "BASE_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "banido.db")
    monkeypatch.setattr(config, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(config, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(db, "DB_PATH", config.DB_PATH)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", config.SETTINGS_JSON_PATH)
    config.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
    db.init_db()

    zpath = bk.create_backup(folder=tmp_path / "backups")

    special_dir = tmp_path / ("bk#1%2" if os.name == "nt" else "bk#1%2?3")
    special_dir.mkdir()

    @contextmanager
    def fake_tmpdir():
        yield str(special_dir)

    monkeypatch.setattr(tempfile, "TemporaryDirectory", fake_tmpdir)
    info = bk.verify_backup(zpath)
    assert info["banco_sera_substituido"] is True

    # Limite de tamanho máximo do SQLite dentro do zip
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(bk.MANIFEST, json.dumps({"formato": bk.FORMAT_VERSION}))
        zf.writestr(bk.DB_NAME_IN_ZIP, b"x" * 64)
    buf.seek(0)
    monkeypatch.setattr(bk, "MAX_DB_BYTES", 16)
    with zipfile.ZipFile(buf, "r") as zf:
        with pytest.raises(bk.BackupError, match="grande demais"):
            bk._extract_db_checked(zf, tmp_path / "out.db")


def test_session_context_preserved_when_empty(tmp_path, monkeypatch):
    from app import database as db
    from app import main as m
    from app import worker_control as wc

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "ctx.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()
    conn = db.get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, game_name, session_context) VALUES ('v.mkv', ?, 'Valorant', 'rankeada com amigos')",
        (str(tmp_path / "v.mkv"),),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos").fetchone()[0]
    conn.close()

    # Rota POST /api/video/{id}/game com session_context vazio preserva o contexto salvo
    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})
    resp = client.post(f"/api/video/{vid}/game", json={"game_name": "CS2", "session_context": ""})
    assert resp.status_code == 200
    assert resp.json()["game_name"] == "CS2"
    assert resp.json()["session_context"] == "rankeada com amigos"
    assert db.get_video_by_id(vid, include_data=False)["session_context"] == "rankeada com amigos"

    # launch_worker_subprocess também passa session_context=None quando extra_context é vazio
    visto = {}
    monkeypatch.setattr(wc, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(
        wc,
        "get_video_by_id",
        lambda v, include_data=True: {
            "id": v,
            "filename": "v.mkv",
            "size_gb": 1.0,
            "file_path": str(tmp_path / "v.mkv"),
        },
    )
    monkeypatch.setattr(wc, "update_video_game_and_context", lambda **kw: visto.update(kw))
    monkeypatch.setattr(wc, "create_job_record", lambda **kw: {"job_id": 99})
    monkeypatch.setattr(wc, "update_video_progress", lambda *a, **k: None)
    monkeypatch.setattr(wc, "set_job_pid", lambda *a, **k: None)
    monkeypatch.setattr(wc, "_spawn_worker", lambda cmd, log: (types.SimpleNamespace(pid=12345), None))

    wc.launch_worker_subprocess(vid, "ai_only", "CS2", "gemini", "m", extra_context="   ")
    assert visto["game_name"] == "CS2"
    assert visto["session_context"] is None
    assert visto["save_default_context"] is False


def test_transcript_rechecks_busy_inside_lock(monkeypatch):
    from app import main as m
    from app.routers import transcript as rt

    chamadas = {"n": 0}

    def fake_busy(vid, desc):
        chamadas["n"] += 1
        if chamadas["n"] >= 2:
            raise HTTPException(status_code=409, detail="ocupado")

    monkeypatch.setattr(rt, "_ensure_not_busy", fake_busy)
    monkeypatch.setattr(rt, "_load_segment", lambda *a, **k: pytest.fail("não deveria carregar ocupado"))

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})
    r1 = client.post("/api/video/1/transcript/edit", json={"index": 0, "start": 0.0, "text": "oi"})
    assert r1.status_code == 409
    assert chamadas["n"] == 2

    chamadas["n"] = 0
    r2 = client.post("/api/video/1/transcript/undo", json={"index": 0, "start": 0.0})
    assert r2.status_code == 409
    assert chamadas["n"] == 2


def test_ai_router_busy_and_empty_data(monkeypatch):
    from app import main as m
    from app.routers import ai as rai

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})

    # data == {} (retorno padrão quando data_json está vazio) deve dar 404
    monkeypatch.setattr(rai, "get_video_by_id", lambda vid: {"id": vid, "data": {}})
    monkeypatch.setattr(
        rai,
        "get_video_data_fields",
        lambda vid, fields: {
            "id": vid,
            "file_path": "",
            "duration_sec": 0.0,
            "mtime": 0.0,
            "has_data": False,
            "data": {},
        },
    )
    monkeypatch.setattr(rai, "_ensure_not_busy", lambda *a, **k: None)
    assert client.get("/api/ai/estimate/1").status_code == 404
    assert client.get("/api/validate-metadata/1").status_code == 404
    assert client.get("/api/thumbnails/1").status_code == 404
    assert client.get("/api/claude-prompt/1").status_code == 404
    assert client.post("/api/titles/regenerate/1", json={"index": 0}).status_code == 404
    assert client.post("/api/thumbnails/1", json={}).status_code == 404
    assert client.post("/api/claude-import/1", json={"claude_response": "{}"}).status_code == 404

    # regenerate_video_title recusa com 409 quando vídeo está ocupado
    def busy(*a, **k):
        raise HTTPException(status_code=409, detail="ocupado")

    monkeypatch.setattr(rai, "_ensure_not_busy", busy)
    assert client.post("/api/titles/regenerate/1", json={"index": 0}).status_code == 409


def test_test_google_key_uses_30s_timeout(monkeypatch):
    from app import main as m
    from app.ai import gemini

    visto = {}

    class FakeModels:
        def generate_content(self, model, contents):
            return types.SimpleNamespace(text="OK")

    def fake_client(api_key, timeout_sec=None):
        visto["api_key"] = api_key
        visto["timeout_sec"] = timeout_sec
        return types.SimpleNamespace(models=FakeModels())

    monkeypatch.setattr(gemini, "make_gemini_client", fake_client)
    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})
    r = client.post("/api/test-google-key", json={"key": "fake-key", "model": "gemini-2.5-flash"})
    assert r.status_code == 200 and r.json()["success"] is True
    assert visto == {"api_key": "fake-key", "timeout_sec": 30.0}


def test_backup_restore_checks_active_under_process_lock(monkeypatch):
    from app import main as m
    from app.routers import backup as rb

    estado = {"held": False, "saw_held": False}

    class SpyLock:
        def __enter__(self):
            estado["held"] = True
            return self

        def __exit__(self, *args):
            estado["held"] = False

    def fake_reconcile():
        estado["saw_held"] = estado["held"]

    monkeypatch.setattr(rb, "PROCESS_LOCK", SpyLock())
    monkeypatch.setattr(rb, "reconcile_worker_processes", fake_reconcile)
    monkeypatch.setattr(rb, "ACTIVE_PROCESSES", {1: {}})
    monkeypatch.setattr(rb.backup, "restore_backup", MagicMock())

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})
    r = client.post("/api/backup/restore", json={"name": "banido-backup-20260101-000000.zip"})
    assert r.status_code == 409
    assert estado["saw_held"] is True
