import hashlib
import io
import os
from pathlib import Path

import pytest

from app import release_updater as ru
from app import updater


def _release(
    version="0.2.0",
    asset="https://github.com/o/r/releases/download/v0.2.0/BanidoStudio-Setup.exe",
    sha256=None,
):
    if sha256 is None:
        sha256 = f"{asset}.sha256" if asset else ""
    return {
        "tag": f"v{version}",
        "version": version,
        "name": f"Versão {version}",
        "body": "Novidades",
        "published_at": "2026-11-25T00:00:00Z",
        "html_url": f"https://github.com/o/r/releases/tag/v{version}",
        "asset_url": asset,
        "asset_size": 123,
        "sha256_url": sha256,
    }


def test_parse_and_compare_versions():
    assert ru.is_newer("0.1.2", "0.1.1")
    assert ru.is_newer("v0.2", "0.1.9")
    assert ru.is_newer("1.0.0", "0.9.9")
    assert not ru.is_newer("0.1.1", "0.1.1")
    assert not ru.is_newer("0.1.0", "0.1.1")
    assert ru.is_newer("0.1.0", "0.0.0-dev")


def test_read_installed_version(tmp_path: Path):
    assert ru.read_installed_version(tmp_path) == ""
    (tmp_path / "VERSION").write_text("v0.3.1\n", encoding="utf-8")
    assert ru.read_installed_version(tmp_path) == "0.3.1"


def test_check_update_available():
    out = ru.check("o/r", "0.1.0", fetch=lambda repo: _release(), windows=True)
    assert out["update_available"] is True
    assert out["can_apply"] is True
    assert out["latest_version"] == "0.2.0"
    assert out["commits"][0]["sha"] == "v0.2.0"


def test_check_up_to_date():
    out = ru.check("o/r", "0.2.0", fetch=lambda repo: _release(), windows=True)
    assert out["update_available"] is False
    assert out["can_apply"] is False
    assert "mais recente" in out["reason"]


def test_check_without_installer_asset_or_not_windows():
    out = ru.check("o/r", "0.1.0", fetch=lambda repo: _release(asset=""), windows=True)
    assert out["update_available"] is True and out["can_apply"] is False
    out = ru.check("o/r", "0.1.0", fetch=lambda repo: _release(), windows=False)
    assert out["update_available"] is True and out["can_apply"] is False


def test_check_network_error():
    def boom(repo):
        raise OSError("sem rede")

    out = ru.check("o/r", "0.1.0", fetch=boom, windows=True)
    assert out["error"] and out["update_available"] is False


def test_download_rejects_foreign_url():
    with pytest.raises(ValueError):
        ru.download_installer("https://example.com/BanidoStudio-Setup.exe", "o/r")


def test_updater_uses_release_mode_for_installer_copy(tmp_path: Path, monkeypatch):
    (tmp_path / "VERSION").write_text("0.1.0", encoding="utf-8")
    monkeypatch.setattr(ru, "fetch_latest_release", lambda repo: _release())
    assert updater.is_installer_install(tmp_path) is True
    info = updater.check_for_updates(root=tmp_path)
    assert info["local"]["mode"] == "installed"
    assert info["local"]["version"] == "0.1.0"
    assert info["update_available"] is True
    assert info["latest_version"] == "0.2.0"


def test_zip_copy_without_version_is_not_installer_install(tmp_path: Path):
    assert updater.is_installer_install(tmp_path) is False
    assert updater.get_local_version(tmp_path)["mode"] == "zip"


# ---- issue #129: tamanho e SHA-256 do instalador antes de executar ----
_PREFIX = "https://github.com/o/r/releases/download/v0.2.0/"
_EXE = b"MZ" + b"\x00" * 200_000


class _Resp(io.BytesIO):
    def __init__(self, data: bytes):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_urlopen(files):
    def _open(req, timeout=None):
        return _Resp(files[req.full_url])

    return _open


def _baixar(monkeypatch, tmp_path, files, **kw):
    monkeypatch.setattr(ru.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(ru.urllib.request, "urlopen", _fake_urlopen(files))
    return ru.download_installer(_PREFIX + "BanidoStudio-Setup.exe", "o/r", **kw)


def test_release_com_sha256_correto_libera_o_instalador(tmp_path, monkeypatch):
    sha = hashlib.sha256(_EXE).hexdigest()
    files = {
        _PREFIX + "BanidoStudio-Setup.exe": _EXE,
        _PREFIX + "BanidoStudio-Setup.exe.sha256": f"{sha}  BanidoStudio-Setup.exe".encode(),
    }
    exe = _baixar(
        monkeypatch, tmp_path, files, expected_size=len(_EXE), sha256_url=_PREFIX + "BanidoStudio-Setup.exe.sha256"
    )
    assert exe.read_bytes() == _EXE


def test_sha256_diferente_recusa_e_apaga(tmp_path, monkeypatch):
    files = {_PREFIX + "BanidoStudio-Setup.exe": _EXE, _PREFIX + "BanidoStudio-Setup.exe.sha256": ("0" * 64).encode()}
    with pytest.raises(RuntimeError, match="SHA-256"):
        _baixar(monkeypatch, tmp_path, files, sha256_url=_PREFIX + "BanidoStudio-Setup.exe.sha256")
    assert not list((tmp_path / "BanidoStudio-Update").glob("BanidoStudio-Setup.exe*"))


def test_download_incompleto_e_recusado(tmp_path, monkeypatch):
    sha = hashlib.sha256(_EXE).hexdigest()
    files = {
        _PREFIX + "BanidoStudio-Setup.exe": _EXE,
        _PREFIX + "BanidoStudio-Setup.exe.sha256": f"{sha}  BanidoStudio-Setup.exe".encode(),
    }
    with pytest.raises(RuntimeError, match="incompleto"):
        _baixar(
            monkeypatch,
            tmp_path,
            files,
            expected_size=len(_EXE) + 10,
            sha256_url=_PREFIX + "BanidoStudio-Setup.exe.sha256",
        )


def test_check_bloqueia_can_apply_quando_sha256_esta_ausente():
    out = ru.check("o/r", "0.1.0", fetch=lambda repo: _release(sha256=""), windows=True)
    assert out["update_available"] is True
    assert out["can_apply"] is False
    assert ".sha256" in out["reason"]


def test_download_recusa_release_sem_sha256(tmp_path, monkeypatch):
    files = {_PREFIX + "BanidoStudio-Setup.exe": _EXE}
    with pytest.raises(RuntimeError, match="SHA-256"):
        _baixar(monkeypatch, tmp_path, files, expected_size=len(_EXE), sha256_url="")
    assert not list((tmp_path / "BanidoStudio-Update").glob("BanidoStudio-Setup.exe*"))


def test_hash_de_outro_site_e_bloqueado(tmp_path, monkeypatch):
    files = {_PREFIX + "BanidoStudio-Setup.exe": _EXE}
    with pytest.raises(ValueError):
        _baixar(monkeypatch, tmp_path, files, sha256_url="https://example.com/x.sha256")


def test_check_repassa_tamanho_e_hash():
    rel = dict(_release(), sha256_url=_PREFIX + "BanidoStudio-Setup.exe.sha256")
    out = ru.check("o/r", "0.1.0", fetch=lambda repo: rel, windows=True)
    assert out["asset_size"] == 123 and out["sha256_url"].endswith(".sha256")


CORPO_RELEASE = """## Como instalar (Windows, para quem não programa)

1. Role até **Assets** e baixe **`BanidoStudio-Setup.exe`**.
2. Dê dois cliques e siga o assistente.

**Não baixe "Source code (zip)"**: são apenas o código-fonte.


## What's Changed
* Corrige: Gemini sem tempo limite by @MatheusAlves350 in https://github.com/o/r/pull/122
* feat(ui): tema claro opcional em Configurações by @MatheusAlves350 in https://github.com/o/r/pull/117
* Corrige: Gemini sem tempo limite by @MatheusAlves350 in https://github.com/o/r/pull/122
* Sem autor no fim

**Full Changelog**: https://github.com/o/r/compare/v1.0...v1.1
"""


def test_resumo_das_notas_tira_autor_link_e_texto_de_instalacao():
    assert ru.summarize_release_notes(CORPO_RELEASE) == [
        "Corrige: Gemini sem tempo limite",
        "feat(ui): tema claro opcional em Configurações",
        "Sem autor no fim",
    ]


def test_resumo_de_notas_vazias_ou_sem_lista():
    assert ru.summarize_release_notes("") == []
    assert ru.summarize_release_notes("Só texto, sem lista.") == []


def test_check_devolve_a_lista_de_mudancas():
    rel = _release()
    rel["body"] = CORPO_RELEASE
    out = ru.check("o/r", "0.1.0", fetch=lambda repo: rel, windows=True)
    assert out["changes"][0] == "Corrige: Gemini sem tempo limite" and len(out["changes"]) == 3
    assert ru.check("o/r", "0.2.0", fetch=lambda repo: rel, windows=True)["changes"] == []


def test_painel_mostra_a_lista_de_mudancas():
    js = (Path(__file__).resolve().parent.parent / "app" / "static" / "updater.js").read_text(encoding="utf-8")
    assert "upd-changes" in js and "info.changes" in js


def test_launch_installer_nao_suprime_caixas_de_alerta(monkeypatch, tmp_path: Path):
    chamadas: list[tuple[list[str], dict]] = []

    def fake_popen(args, **kwargs):
        chamadas.append((list(args), kwargs))
        return object()

    monkeypatch.setattr(ru.subprocess, "Popen", fake_popen)
    exe = tmp_path / "BanidoStudio-Setup.exe"
    ru.launch_installer(exe)

    assert len(chamadas) == 1
    args, kwargs = chamadas[0]
    assert args == [str(exe), "/SILENT", "/NORESTART", "/ATUALIZACAO=1", f"/SERVERPID={os.getpid()}"]
    assert "/SUPPRESSMSGBOXES" not in args
    assert not any(a.startswith("/DIR=") for a in args)
    assert kwargs["close_fds"] is True


def test_resolve_install_dir_detecta_pai_de_codigo_e_trata_fallbacks(tmp_path: Path):
    instalacao = tmp_path / "Banido Estúdio Teste"
    codigo = instalacao / "codigo"
    codigo.mkdir(parents=True)
    assert ru.resolve_install_dir(codigo) == instalacao.resolve()

    codigo_maiusculo = tmp_path / "Outra Cópia" / "CODIGO"
    codigo_maiusculo.mkdir(parents=True)
    assert ru.resolve_install_dir(codigo_maiusculo) == (tmp_path / "Outra Cópia").resolve()

    sem_codigo = tmp_path / "banido-studio-ai"
    sem_codigo.mkdir()
    assert ru.resolve_install_dir(sem_codigo) is None

    raiz_codigo = Path(tmp_path.anchor) / "codigo"
    assert ru.resolve_install_dir(raiz_codigo) is None


def test_launch_installer_passa_dir_com_espacos_e_acentos_sem_barra_final(monkeypatch, tmp_path: Path):
    chamadas: list[list[str]] = []

    def fake_popen(args, **kwargs):
        chamadas.append(list(args))
        return object()

    monkeypatch.setattr(ru.subprocess, "Popen", fake_popen)
    exe = tmp_path / "BanidoStudio-Setup.exe"
    install_dir = tmp_path / "Minha Cópia" / "Banido Estúdio"
    ru.launch_installer(exe, server_pid=4321, install_dir=install_dir)

    assert len(chamadas) == 1
    args = chamadas[0]
    dir_arg = f"/DIR={str(install_dir).rstrip(chr(92) + '/')}"
    assert args == [str(exe), "/SILENT", "/NORESTART", "/ATUALIZACAO=1", "/SERVERPID=4321", dir_arg]
    assert not dir_arg.endswith(("/", "\\"))


def test_launch_installer_ignora_install_dir_apenas_com_barras(monkeypatch, tmp_path: Path):
    chamadas: list[list[str]] = []

    def fake_popen(args, **kwargs):
        chamadas.append(list(args))
        return object()

    monkeypatch.setattr(ru.subprocess, "Popen", fake_popen)
    exe = tmp_path / "BanidoStudio-Setup.exe"
    ru.launch_installer(exe, install_dir=Path("/"))

    assert len(chamadas) == 1
    assert not any(a.startswith("/DIR=") for a in chamadas[0])


def test_updater_js_exibe_aviso_progressivo_com_instalacao_log_na_reconexao():
    js = (Path(__file__).resolve().parent.parent / "app" / "static" / "updater.js").read_text(encoding="utf-8")
    assert "RECONNECT_WARN_MS" in js
    assert "reconnectWarnTimer" in js
    assert "instalacao.log" in js
    assert "Área de Trabalho" in js
    assert 'setUpdFeedback(warnMsg, "warn")' in js
    assert "waitForServerAndReload(15 * 60 * 1000" in js
