def test_setup_check_endpoint():
    from fastapi.testclient import TestClient
    from app import main as app_main

    client = TestClient(app_main.app)
    assert client.get("/api/setup/check").status_code == 403
    r = client.get("/api/setup/check", headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})
    assert r.status_code == 200
    data = r.json()
    keys = {i["key"] for i in data["items"]}
    assert {"ffmpeg", "obs_folder", "ai_key", "gpu", "disk"} <= keys
    for item in data["items"]:
        assert item["status"] in ("ok", "warn", "error")
        assert item["title"]
    assert data["ready"] == (data["errors"] == 0)


def test_check_disk_pasta_ausente_nunca_retorna_ok_nem_menos_um_gb(monkeypatch, tmp_path):
    import app.setup_check as sc

    ausente = tmp_path / "nao_existe"
    temp_ok = tmp_path / "tmp_ok"
    temp_ok.mkdir()
    monkeypatch.setattr(sc, "OBS_RECORDINGS_DIR", ausente)
    monkeypatch.setattr(sc, "TEMP_DIR", temp_ok)

    item = sc._check_disk()
    assert item["status"] != sc.OK
    assert "-1 GB" not in item["detail"]
    assert "não disponível" in item["detail"]
    assert str(ausente) in item["detail"]


def test_check_disk_temp_inacessivel_retorna_aviso_claro(monkeypatch, tmp_path):
    import app.setup_check as sc

    rec_ok = tmp_path / "rec_ok"
    rec_ok.mkdir()
    temp_bad = tmp_path / "temp_ausente"
    monkeypatch.setattr(sc, "OBS_RECORDINGS_DIR", rec_ok)
    monkeypatch.setattr(sc, "TEMP_DIR", temp_bad)

    item = sc._check_disk()
    assert item["status"] == sc.WARN
    assert "-1 GB" not in item["detail"]
    assert str(temp_bad) in item["detail"]


def test_windows_probe_encontra_nvidia_smi_fora_do_path(monkeypatch, tmp_path):
    import app.windows_probe as wp

    nvsmi = tmp_path / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe"
    nvsmi.parent.mkdir(parents=True)
    nvsmi.write_text("", encoding="utf-8")

    monkeypatch.setattr(wp.shutil, "which", lambda name: None)
    monkeypatch.setattr(wp.os, "name", "nt")
    monkeypatch.delenv("SystemRoot", raising=False)
    monkeypatch.delenv("WINDIR", raising=False)
    monkeypatch.delenv("ProgramW6432", raising=False)
    monkeypatch.setenv("ProgramFiles", str(tmp_path))
    monkeypatch.delenv("ProgramFiles(x86)", raising=False)

    assert wp.find_nvidia_smi() == str(nvsmi)


def test_windows_probe_cpu_via_winreg_e_config_reutiliza_helper(monkeypatch):
    import sys
    import types
    import app.config as cfg
    import app.windows_probe as wp

    class _FakeKey:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    fake_winreg = types.SimpleNamespace(
        HKEY_LOCAL_MACHINE=object(),
        OpenKey=lambda root, subkey: _FakeKey(),
        QueryValueEx=lambda key, name: ("AMD Ryzen 7 7800X3D 8-Core Processor   ", 1),
    )

    monkeypatch.setattr(wp.os, "name", "nt")
    monkeypatch.setitem(sys.modules, "winreg", fake_winreg)
    monkeypatch.delenv("BANIDO_CPU_LABEL", raising=False)

    assert wp.detect_cpu_name() == "AMD Ryzen 7 7800X3D 8-Core Processor"
    assert cfg._detect_cpu_label().startswith("AMD Ryzen 7 7800X3D 8-Core Processor")


def test_config_detect_gpu_usa_windows_probe(monkeypatch):
    import app.config as cfg
    import app.windows_probe as wp

    monkeypatch.delenv("BANIDO_GPU_LABEL", raising=False)
    monkeypatch.setattr(wp, "detect_gpu_label", lambda: "NVIDIA GeForce RTX 4070, 12282 MiB")
    assert cfg._detect_gpu_name() == "NVIDIA GeForce RTX 4070, 12282 MiB"


def test_check_gpu_valida_prontidao_cuda_e_cudnn_sem_importar_torch(monkeypatch):
    import sys
    import types
    import app.setup_check as sc
    import app.windows_probe as wp

    antes_torch = "torch" in sys.modules
    antes_ct2 = "ctranslate2" in sys.modules

    monkeypatch.setattr(wp, "find_nvidia_smi", lambda: r"C:\Windows\System32\nvidia-smi.exe")
    monkeypatch.setattr(
        "subprocess.run",
        lambda *a, **k: types.SimpleNamespace(returncode=0, stdout="NVIDIA GeForce RTX 4070, 12282 MiB\n"),
    )

    # 1) GPU NVIDIA + cuDNN incompatível -> WARN
    monkeypatch.setattr(
        wp,
        "gpu_library_versions",
        lambda: [("ctranslate2", "4.5.0"), ("faster-whisper", "1.1.0"), ("torch", "2.3.1+cu121")],
    )
    item_mismatch = sc._check_gpu()
    assert item_mismatch["status"] == sc.WARN
    assert "0xC0000409" in item_mismatch["detail"]

    # 2) GPU NVIDIA + PyTorch somente CPU sem cuDNN -> WARN
    monkeypatch.setattr(
        wp,
        "gpu_library_versions",
        lambda: [("ctranslate2", "4.5.0"), ("faster-whisper", "1.1.0"), ("torch", "2.5.1+cpu")],
    )
    item_cpu_only = sc._check_gpu()
    assert item_cpu_only["status"] == sc.WARN
    assert "CPU" in item_cpu_only["detail"]

    # 3) GPU NVIDIA + bibliotecas CUDA/cuDNN alinhadas -> OK
    monkeypatch.setattr(
        wp,
        "gpu_library_versions",
        lambda: [
            ("ctranslate2", "4.5.0"),
            ("faster-whisper", "1.1.0"),
            ("torch", "2.5.1+cu124"),
            ("nvidia-cudnn-cu12", "9.1.0.70"),
        ],
    )
    item_ok = sc._check_gpu()
    assert item_ok["status"] == sc.OK
    assert "RTX 4070" in item_ok["detail"]

    if not antes_torch:
        assert "torch" not in sys.modules
    if not antes_ct2:
        assert "ctranslate2" not in sys.modules


def test_setup_check_sem_jargao_cli_ou_env_no_texto_padrao(monkeypatch, tmp_path):
    import app.setup_check as sc
    import app.windows_probe as wp

    monkeypatch.setattr(sc.shutil, "which", lambda name: None)
    monkeypatch.setattr(sc, "OBS_RECORDINGS_DIR", tmp_path / "obs_ausente")
    monkeypatch.setattr(sc, "TEMP_DIR", tmp_path / "tmp_ausente")
    monkeypatch.setattr(
        wp,
        "probe_gpu_readiness",
        lambda: {"has_nvidia": False, "cuda_ready": False, "gpu_label": ""},
    )

    items = {i["key"]: i for i in sc.run_setup_check()["items"]}

    for key in ("ffmpeg", "mkvtoolnix", "gpu", "obs_folder", "disk"):
        item = items[key]
        visivel = f"{item['title']} {item['detail']} {item['fix']}"
        for proibido in ("winget", "PowerShell", "BANIDO_WHISPER_MODEL", "BANIDO_OBS_DIR", "BANIDO_TEMP_DIR", ".env"):
            assert proibido not in visivel, f"{proibido!r} vazou em {key}: {visivel}"

    assert items["ffmpeg"]["action"] == "open-installer"
    assert items["ffmpeg"]["action_label"] == "Baixar instalador oficial"
    assert "winget install Gyan.FFmpeg" in items["ffmpeg"]["technical"]

    assert items["gpu"]["action"] == "open-env-settings"
    assert items["gpu"]["action_label"]
    assert items["obs_folder"]["action"] == "open-env-settings"
    assert items["obs_folder"]["action_label"]
    assert items["disk"]["action"] == "open-env-settings"


