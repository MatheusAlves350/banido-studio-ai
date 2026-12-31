import os
import shutil
import subprocess
import threading
import uuid
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git não instalado")


@pytest.fixture(autouse=True)
def _reset_updater_state():
    from app import updater

    with updater._state_lock:
        snapshot = dict(updater._apply_state)
        snapshot["log"] = list(updater._apply_state["log"])
    yield
    with updater._state_lock:
        updater._apply_state.clear()
        updater._apply_state.update(snapshot)


def _git(cwd: Path, *args: str) -> str:
    res = subprocess.run(
        ["git", "-c", "user.name=Teste", "-c", "user.email=teste@example.com", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return res.stdout.strip()


@pytest.fixture()
def repos(tmp_path):
    """Cria um 'GitHub' falso (repositório bare) + uma instalação local clonada dele."""
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    local = tmp_path / "local"
    _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    _git(tmp_path, "init", "-b", "main", str(seed))
    (seed / "README.md").write_text("v1\n", encoding="utf-8")
    (seed / "requirements.txt").write_text("fastapi\n", encoding="utf-8")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-m", "Versão inicial")
    _git(seed, "remote", "add", "origin", str(remote))
    _git(seed, "push", "-q", "origin", "main")
    _git(tmp_path, "clone", "-q", str(remote), str(local))
    return {"remote": remote, "seed": seed, "local": local}


def _publish(seed: Path, filename: str, content: str, message: str):
    (seed / filename).write_text(content, encoding="utf-8")
    _git(seed, "add", "-A")
    _git(seed, "commit", "-m", message)
    _git(seed, "push", "-q", "origin", "main")


def test_up_to_date(repos):
    from app import updater

    info = updater.check_for_updates(root=repos["local"])
    assert info["error"] == ""
    assert info["local"]["mode"] == "git"
    assert info["update_available"] is False
    assert info["can_apply"] is False
    assert "mais recente" in info["reason"]


def test_detects_and_applies_update(repos):
    from app import updater

    _publish(repos["seed"], "README.md", "v2\n", "Melhora a interface")

    info = updater.check_for_updates(root=repos["local"])
    assert info["update_available"] is True
    assert info["behind"] == 1
    assert info["can_apply"] is True
    assert info["requirements_changed"] is False
    assert info["commits"][0]["subject"] == "Melhora a interface"

    updater.start_apply(root=repos["local"], background=False)
    st = updater.get_apply_state()
    assert st["state"] == "done", st
    assert st["needs_restart"] is True
    assert (repos["local"] / "README.md").read_text(encoding="utf-8") == "v2\n"
    assert updater.check_for_updates(root=repos["local"])["update_available"] is False


def test_local_changes_block_update(repos):
    from app import updater

    _publish(repos["seed"], "README.md", "v2\n", "Atualização")
    (repos["local"] / "README.md").write_text("editado pelo usuário\n", encoding="utf-8")

    info = updater.check_for_updates(root=repos["local"])
    assert info["update_available"] is True
    assert info["can_apply"] is False
    assert "README.md" in info["dirty_files"]

    updater.start_apply(root=repos["local"], background=False)
    st = updater.get_apply_state()
    assert st["state"] == "error"
    # O arquivo do usuário continua intacto
    assert (repos["local"] / "README.md").read_text(encoding="utf-8") == "editado pelo usuário\n"


def test_requirements_change_is_flagged(repos):
    from app import updater

    _publish(repos["seed"], "requirements.txt", "fastapi\nhttpx\n", "Nova dependência")
    info = updater.check_for_updates(root=repos["local"])
    assert info["requirements_changed"] is True


def test_zip_install_without_git(tmp_path, monkeypatch):
    from app import updater

    monkeypatch.setattr(updater, "_fetch_github_latest_commit", lambda: {"sha": "abc1234", "date": "", "subject": "x"})
    info = updater.check_for_updates(root=tmp_path)
    assert info["local"]["mode"] == "zip"
    assert info["can_apply"] is False
    assert info["remote"]["sha"] == "abc1234"
    assert info["releases_url"].endswith("/releases/latest")


def test_build_torch_constraints_pins_torch_and_torchaudio(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from app import updater

    fake_out = "fastapi==0.115.0\ntorch==2.5.1+cu121\ntorchaudio==2.5.1+cu121\nnumpy==1.26.4\n"
    monkeypatch.setattr(
        updater.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=fake_out, stderr="")
    )
    c_path = updater._build_torch_constraints("python", tmp_path)
    assert c_path is not None and c_path.exists()
    lines = c_path.read_text(encoding="ascii").splitlines()
    assert lines == ["torch==2.5.1+cu121", "torchaudio==2.5.1+cu121"]


def test_update_endpoints_require_token_and_idle(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main as app_main

    monkeypatch.setattr(
        app_main.updater, "check_for_updates", lambda force=False: {"update_available": False, "local": {}}
    )
    client = TestClient(app_main.app)

    # Desde a correção da issue #7, o GET de status também exige o token (ele pode disparar git fetch)
    assert client.get("/api/update/status").status_code == 403
    headers = {"X-Banido-Token": app_main.API_AUTH_TOKEN}
    r = client.get("/api/update/status", headers=headers)
    assert r.status_code == 200
    assert "apply" in r.json()

    assert client.post("/api/update/apply").status_code == 403
    assert client.post("/api/update/restart").status_code == 403

    monkeypatch.delenv("BANIDO_LAUNCHER", raising=False)
    r = client.post("/api/update/restart", headers=headers)
    assert r.status_code == 200
    assert r.json()["restart_supported"] is False


def test_run_apply_installer_usa_codigo_de_saida_de_atualizacao(tmp_path, monkeypatch):
    from app import updater

    fake_exe = tmp_path / "BanidoStudio-Setup.exe"
    fake_exe.write_bytes(b"MZ")
    launched = []
    scheduled = []

    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(
        updater,
        "check_for_updates",
        lambda force=False, root=None: {
            "can_apply": True,
            "latest_version": "0.2.0",
            "asset_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
            "asset_size": 2,
            "sha256_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe.sha256",
        },
    )
    monkeypatch.setattr(updater.release_updater, "download_installer", lambda *a, **kw: fake_exe)
    monkeypatch.setattr(
        updater.release_updater,
        "launch_installer",
        lambda exe, install_dir=None: launched.append(exe),
    )
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))

    updater._run_apply_installer(root=tmp_path)

    assert updater.UPDATE_EXIT_CODE == 4
    assert updater.INSTALLER_EXIT_DELAY_SEC == 6.0
    assert launched == [fake_exe]
    assert scheduled == [(updater.INSTALLER_EXIT_DELAY_SEC, updater.UPDATE_EXIT_CODE)]
    assert updater.get_apply_state()["state"] == "done"
    assert updater.is_update_in_progress() is True


def test_is_update_in_progress_reflete_running_e_installer_started():
    from app import updater

    with updater._state_lock:
        updater._apply_state.update({"state": "idle", "installer_started": False})
    assert updater.is_update_in_progress() is False

    with updater._state_lock:
        updater._apply_state.update({"state": "running", "installer_started": False})
    assert updater.is_update_in_progress() is True

    with updater._state_lock:
        updater._apply_state.update({"state": "done", "installer_started": True})
    assert updater.is_update_in_progress() is True

    with updater._state_lock:
        updater._apply_state.update({"state": "done", "installer_started": False})
    assert updater.is_update_in_progress() is False

    with updater._state_lock:
        updater._apply_state.update({"state": "error", "installer_started": False})
    assert updater.is_update_in_progress() is False


def test_update_em_andamento_bloqueia_worker_e_lote_com_409():
    from fastapi import HTTPException
    from app import updater, worker_control
    from app.routers import processing

    with updater._state_lock:
        updater._apply_state.update({"state": "running", "installer_started": False})

    with pytest.raises(HTTPException) as exc_worker:
        worker_control.launch_worker_subprocess(
            video_id=1,
            mode="full",
            manual_game="",
            engine="gemini",
            custom_model="",
        )
    assert exc_worker.value.status_code == 409
    assert "atualização" in str(exc_worker.value.detail).lower()

    with pytest.raises(HTTPException) as exc_batch:
        with worker_control.PROCESS_LOCK:
            processing._start_normalize_batch_locked()
    assert exc_batch.value.status_code == 409
    assert "atualização" in str(exc_batch.value.detail).lower()


def test_queue_tick_nao_inicia_nem_falha_item_waiting_durante_atualizacao(tmp_path):
    from app import queue_manager as qm
    from app import updater
    from app.database import get_connection, save_setting

    qm.ensure_table()
    conn = get_connection()
    conn.execute("DELETE FROM process_queue")
    nome = f"upd_fila_{uuid.uuid4().hex[:8]}.mkv"
    conn.execute(
        "INSERT INTO videos (filename, file_path, status) VALUES (?, ?, ?)",
        (nome, str(tmp_path / nome), "unprocessed"),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()

    try:
        qm.add_to_queue([vid], start_time="23:00", now=datetime(2026, 11, 26, 21, 0))
        with updater._state_lock:
            updater._apply_state.update({"state": "running", "installer_started": False})

        chamadas = []

        def fake_launcher(**kw):
            chamadas.append(kw)
            return {"success": True, "already_running": False, "job_id": 999}

        estado = qm.tick(
            now=datetime(2026, 11, 26, 23, 5),
            launcher=fake_launcher,
            active_video_ids=lambda: set(),
            notifier=lambda t, x: None,
        )
        assert estado == "busy"
        assert chamadas == []
        itens = qm.list_items()
        assert len(itens) == 1
        assert itens[0]["status"] == qm.WAITING
    finally:
        conn = get_connection()
        conn.execute("DELETE FROM process_queue")
        conn.commit()
        conn.close()
        for k in (qm.K_START_AT, qm.K_AFTER, qm.K_ACTIVE, qm.K_ROUND_START):
            save_setting(k, "")


def test_run_apply_installer_recusa_abrir_instalador_se_surgir_worker_ativo(tmp_path, monkeypatch):
    from app import updater, worker_control

    fake_exe = tmp_path / "BanidoStudio-Setup.exe"
    fake_exe.write_bytes(b"MZ")
    launched = []
    scheduled = []

    class _ProcAtivo:
        pid = 43210

        def poll(self):
            return None

    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(
        updater,
        "check_for_updates",
        lambda force=False, root=None: {
            "can_apply": True,
            "latest_version": "0.2.0",
            "asset_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
            "asset_size": 2,
            "sha256_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe.sha256",
        },
    )

    def _download_com_worker_concorrente(*a, **kw):
        with worker_control.PROCESS_LOCK:
            worker_control.ACTIVE_PROCESSES[777] = {"proc": _ProcAtivo(), "job_id": 1, "mode": "full"}
        return fake_exe

    monkeypatch.setattr(updater.release_updater, "download_installer", _download_com_worker_concorrente)
    monkeypatch.setattr(
        updater.release_updater,
        "launch_installer",
        lambda exe, install_dir=None: launched.append(exe),
    )
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))

    try:
        updater._run_apply_installer(root=tmp_path)
    finally:
        with worker_control.PROCESS_LOCK:
            worker_control.ACTIVE_PROCESSES.pop(777, None)

    st = updater.get_apply_state()
    assert launched == []
    assert scheduled == []
    assert st["state"] == "error"
    assert st["installer_started"] is False
    assert "processamento" in st["error"].lower()


def test_launch_installer_passa_serverpid(monkeypatch, tmp_path):
    from app import release_updater

    chamadas: list[list[str]] = []
    monkeypatch.setattr(
        release_updater.subprocess,
        "Popen",
        lambda args, **kwargs: chamadas.append(list(args)) or SimpleNamespace(pid=1),
    )
    exe = tmp_path / "BanidoStudio-Setup.exe"
    release_updater.launch_installer(exe)

    assert len(chamadas) == 1
    assert f"/SERVERPID={os.getpid()}" in chamadas[0]


def test_schedule_restart_encerra_workers_antes_de_os_exit(monkeypatch):
    from app import updater, worker_control

    eventos: list[tuple[str, int | None]] = []
    concluido = threading.Event()

    monkeypatch.setattr(updater.time, "sleep", lambda _sec: None)
    monkeypatch.setattr(
        worker_control,
        "shutdown_active_workers",
        lambda wait_timeout=5.0: eventos.append(("shutdown", None)) or 0,
    )

    def fake_exit(code: int):
        eventos.append(("exit", code))
        concluido.set()

    monkeypatch.setattr(updater.os, "_exit", fake_exit)

    updater.schedule_restart(delay_sec=0.0, code=updater.UPDATE_EXIT_CODE)
    assert concluido.wait(timeout=3.0)
    assert eventos == [("shutdown", None), ("exit", updater.UPDATE_EXIT_CODE)]


def test_shutdown_active_workers_mata_arvore_e_limpa_boot_log(monkeypatch, tmp_path):
    from app import worker_control

    killed: list[int] = []
    cleaned: list[int] = []

    class _ProcAtivo:
        pid = 55123

        def poll(self):
            return None

    monkeypatch.setattr(
        worker_control,
        "kill_process_tree",
        lambda pid, **kw: killed.append(pid),
    )
    monkeypatch.setattr(
        worker_control,
        "_cleanup_boot_log",
        lambda info, append_to_job_log=False: cleaned.append(info["job_id"]),
    )

    with worker_control.PROCESS_LOCK:
        worker_control.ACTIVE_PROCESSES[888] = {
            "proc": _ProcAtivo(),
            "job_id": 42,
            "mode": "full",
            "boot_log": tmp_path / "boot.log",
        }

    try:
        total = worker_control.shutdown_active_workers(wait_timeout=1.0)
        assert total == 1
        assert killed == [55123]
        assert cleaned == [42]
        assert 888 not in worker_control.ACTIVE_PROCESSES
    finally:
        with worker_control.PROCESS_LOCK:
            worker_control.ACTIVE_PROCESSES.pop(888, None)


def test_start_apply_despacha_instalador_com_python_exe_informado(tmp_path, monkeypatch):
    from app import updater

    (tmp_path / "VERSION").write_text("0.1.0\n", encoding="utf-8")
    fake_exe = tmp_path / "BanidoStudio-Setup.exe"
    fake_exe.write_bytes(b"MZ")
    launched = []
    scheduled = []
    invalidated = []

    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(
        updater,
        "check_for_updates",
        lambda force=False, root=None: {
            "can_apply": True,
            "latest_version": "0.2.0",
            "asset_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
            "asset_size": 2,
            "sha256_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe.sha256",
        },
    )
    monkeypatch.setattr(updater.release_updater, "download_installer", lambda *a, **kw: fake_exe)
    monkeypatch.setattr(
        updater.release_updater,
        "launch_installer",
        lambda exe, install_dir=None: launched.append(exe),
    )
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))
    monkeypatch.setattr(updater, "invalidate_cache", lambda: invalidated.append(True))

    res = updater.start_apply(root=tmp_path, python_exe="/fake/python", background=False)
    st = updater.get_apply_state()

    assert res["started"] is True
    assert launched == [fake_exe]
    assert scheduled == [(updater.INSTALLER_EXIT_DELAY_SEC, updater.UPDATE_EXIT_CODE)]
    assert invalidated == [True]
    assert st["state"] == "done"
    assert st["needs_restart"] is False
    assert st["installer_started"] is True


def test_run_apply_installer_erro_define_estado_e_invalida_cache(tmp_path, monkeypatch):
    from app import updater

    invalidated = []
    scheduled = []

    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(
        updater,
        "check_for_updates",
        lambda force=False, root=None: {
            "can_apply": True,
            "latest_version": "0.2.0",
            "asset_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
            "asset_size": 2,
            "sha256_url": "",
        },
    )

    def _fail_download(*_a, **_kw):
        raise RuntimeError("falha no download do instalador")

    monkeypatch.setattr(updater.release_updater, "download_installer", _fail_download)
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))
    monkeypatch.setattr(updater, "invalidate_cache", lambda: invalidated.append(True))

    updater._run_apply_installer(root=tmp_path)
    st = updater.get_apply_state()

    assert st["state"] == "error"
    assert "falha no download do instalador" in st["error"]
    assert any("ERRO: falha no download do instalador" in line for line in st["log"])
    assert Path(st["log_file"]).exists()
    assert scheduled == []
    assert invalidated == [True]


def test_launcher_version_helpers(monkeypatch):
    from app import updater

    monkeypatch.delenv("BANIDO_LAUNCHER", raising=False)
    assert updater.launched_by_launcher() is False
    assert updater.launcher_supports_offline_deps() is False

    for val, launched, offline_deps in (
        ("", False, False),
        ("0", False, False),
        ("invalido", False, False),
        ("1", True, False),
        ("2", True, True),
        ("3", True, True),
    ):
        monkeypatch.setenv("BANIDO_LAUNCHER", val)
        assert updater.launched_by_launcher() is launched
        assert updater.launcher_supports_offline_deps() is offline_deps


def test_run_apply_delega_pip_install_ao_launcher_com_codigo_5(repos, tmp_path, monkeypatch):
    from app import updater

    _publish(repos["seed"], "requirements.txt", "fastapi\nhttpx\n", "Atualiza dependencias")
    logs_dir = tmp_path / "logs"
    scheduled: list[tuple[float, int]] = []
    real_run_silent = updater.run_silent

    def fake_run_silent(cmd, **kwargs):
        if len(cmd) >= 4 and cmd[1:3] == ["-m", "pip"]:
            if cmd[3] == "install":
                raise AssertionError("pip install não deve ser executado dentro do processo do servidor ativo")
            if cmd[3] == "freeze":
                return SimpleNamespace(
                    returncode=0,
                    stdout="fastapi==0.115.0\ntorch==2.5.1+cu121\ntorchaudio==2.5.1+cu121\n",
                    stderr="",
                )
        return real_run_silent(cmd, **kwargs)

    monkeypatch.setenv("BANIDO_LAUNCHER", "2")
    monkeypatch.setattr(updater, "LOGS_DIR", logs_dir)
    monkeypatch.setattr(updater, "run_silent", fake_run_silent)
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))

    updater.start_apply(root=repos["local"], python_exe="python", background=False)
    st = updater.get_apply_state()

    assert updater.UPDATE_DEPS_EXIT_CODE == 5
    assert st["state"] == "done", st
    assert st["needs_restart"] is False
    assert st["deps_pending_restart"] is True
    assert updater.is_update_in_progress() is True
    assert scheduled == [(2.5, updater.UPDATE_DEPS_EXIT_CODE)]
    assert (repos["local"] / "requirements.txt").read_text(encoding="utf-8") == "fastapi\nhttpx\n"

    constraints_file = logs_dir / "pending_torch_constraints.txt"
    assert constraints_file.exists()
    assert constraints_file.read_text(encoding="ascii").splitlines() == [
        "torch==2.5.1+cu121",
        "torchaudio==2.5.1+cu121",
    ]


@pytest.mark.parametrize("launcher_env", [None, "1"])
def test_run_apply_bloqueia_requirements_sem_launcher_v2_antes_do_git_merge(repos, tmp_path, monkeypatch, launcher_env):
    from app import updater

    _publish(repos["seed"], "requirements.txt", "fastapi\nhttpx\n", "Atualiza dependencias")
    head_antes = _git(repos["local"], "rev-parse", "HEAD")
    scheduled: list[tuple[float, int]] = []

    if launcher_env is None:
        monkeypatch.delenv("BANIDO_LAUNCHER", raising=False)
    else:
        monkeypatch.setenv("BANIDO_LAUNCHER", launcher_env)
    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))

    updater.start_apply(root=repos["local"], background=False)
    st = updater.get_apply_state()

    assert st["state"] == "error"
    assert st["deps_pending_restart"] is False
    assert "Iniciar_Banido_Studio.bat" in st["error"]
    assert "pip install -r requirements.txt" in st["error"]
    assert _git(repos["local"], "rev-parse", "HEAD") == head_antes
    assert (repos["local"] / "requirements.txt").read_text(encoding="utf-8") == "fastapi\n"
    assert scheduled == []


def test_run_apply_recusa_requirements_com_worker_ativo_antes_do_git_merge(repos, tmp_path, monkeypatch):
    from app import updater, worker_control

    _publish(repos["seed"], "requirements.txt", "fastapi\nhttpx\n", "Atualiza dependencias")
    head_antes = _git(repos["local"], "rev-parse", "HEAD")
    scheduled: list[tuple[float, int]] = []

    class _ProcAtivo:
        pid = 54321

        def poll(self):
            return None

    monkeypatch.setenv("BANIDO_LAUNCHER", "2")
    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: scheduled.append((delay_sec, code)))

    with worker_control.PROCESS_LOCK:
        worker_control.ACTIVE_PROCESSES[778] = {"proc": _ProcAtivo(), "job_id": 9, "mode": "full"}
    try:
        updater.start_apply(root=repos["local"], background=False)
    finally:
        with worker_control.PROCESS_LOCK:
            worker_control.ACTIVE_PROCESSES.pop(778, None)

    st = updater.get_apply_state()
    assert st["state"] == "error"
    assert "processamento" in st["error"].lower()
    assert _git(repos["local"], "rev-parse", "HEAD") == head_antes
    assert scheduled == []


def test_launcher_bat_e_updater_js_suportam_codigo_5_e_deps_pending_restart():
    raiz = Path(__file__).resolve().parent.parent
    ps1 = (raiz / "installer" / "Iniciar.ps1").read_text(encoding="ascii")
    assert "$env:BANIDO_LAUNCHER = '2'" in ps1
    assert "if ($exitCode -eq 5)" in ps1
    assert "pending_torch_constraints.txt" in ps1
    assert "pip_update.log" in ps1
    assert "$exitCode = 3" in ps1

    js = (raiz / "app" / "static" / "updater.js").read_text(encoding="utf-8")
    assert "deps_pending_restart" in js
    assert "waitForServerAndReload(15 * 60 * 1000" in js


def test_run_apply_installer_repassa_dir_da_instalacao_atual_para_popen(tmp_path, monkeypatch):
    from app import updater

    install_dir = tmp_path / "Minha Cópia"
    code_root = install_dir / "codigo"
    code_root.mkdir(parents=True)
    fake_exe = tmp_path / "BanidoStudio-Setup.exe"
    fake_exe.write_bytes(b"MZ")
    popen_calls: list[list[str]] = []

    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(
        updater,
        "check_for_updates",
        lambda force=False, root=None: {
            "can_apply": True,
            "latest_version": "0.2.0",
            "asset_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
            "asset_size": 2,
            "sha256_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe.sha256",
        },
    )
    monkeypatch.setattr(updater.release_updater, "download_installer", lambda *a, **kw: fake_exe)
    monkeypatch.setattr(
        updater.release_updater.subprocess,
        "Popen",
        lambda args, **kw: popen_calls.append(list(args)) or SimpleNamespace(pid=1),
    )
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: None)

    updater._run_apply_installer(root=code_root)

    assert len(popen_calls) == 1
    expected_dir = str(install_dir.resolve()).rstrip("\\/")
    assert f"/DIR={expected_dir}" in popen_calls[0]
    assert not expected_dir.endswith(("/", "\\"))


def test_run_apply_installer_omite_dir_quando_root_nao_termina_em_codigo(tmp_path, monkeypatch):
    from app import updater

    outro_root = tmp_path / "copia_fora_padrao"
    outro_root.mkdir()
    fake_exe = tmp_path / "BanidoStudio-Setup.exe"
    fake_exe.write_bytes(b"MZ")
    popen_calls: list[list[str]] = []

    monkeypatch.setattr(updater, "LOGS_DIR", tmp_path)
    monkeypatch.setattr(
        updater,
        "check_for_updates",
        lambda force=False, root=None: {
            "can_apply": True,
            "latest_version": "0.2.0",
            "asset_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
            "asset_size": 2,
            "sha256_url": "https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe.sha256",
        },
    )
    monkeypatch.setattr(updater.release_updater, "download_installer", lambda *a, **kw: fake_exe)
    monkeypatch.setattr(
        updater.release_updater.subprocess,
        "Popen",
        lambda args, **kw: popen_calls.append(list(args)) or SimpleNamespace(pid=1),
    )
    monkeypatch.setattr(updater, "schedule_restart", lambda delay_sec=0.8, code=0: None)

    updater._run_apply_installer(root=outro_root)

    assert len(popen_calls) == 1
    assert not any(arg.startswith("/DIR=") for arg in popen_calls[0])
