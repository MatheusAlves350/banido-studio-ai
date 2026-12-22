"""Testes de segurança para imposição de BANIDO_ALLOWED_HOSTS e TrustedHostMiddleware."""
import asyncio

from fastapi import FastAPI
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.testclient import TestClient

from app import config


def test_build_allowed_hosts_respeita_allowlist_em_modo_rede_ipv4(monkeypatch):
    monkeypatch.setattr(config, "SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "192.168.1.10")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    hosts = config._build_allowed_hosts()
    assert hosts == ["localhost", "127.0.0.1", "[::1]", "192.168.1.10"]
    assert "0.0.0.0" not in hosts
    assert "testserver" not in hosts


def test_build_allowed_hosts_respeita_allowlist_em_modo_rede_ipv6_e_limpa_espacos(monkeypatch):
    monkeypatch.setattr(config, "SERVER_HOST", "::")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "  studio.local , , 192.168.1.10 ,  ")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    hosts = config._build_allowed_hosts()
    assert hosts == ["localhost", "127.0.0.1", "[::1]", "studio.local", "192.168.1.10"]
    assert "::" not in hosts


def test_build_allowed_hosts_fallback_curinga_quando_vazio_no_modo_rede(monkeypatch):
    for bind_host in ("0.0.0.0", "::"):
        monkeypatch.setattr(config, "SERVER_HOST", bind_host)
        monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "")
        assert config._build_allowed_hosts() == ["*"]

        monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", " ,  , ")
        assert config._build_allowed_hosts() == ["*"]


def test_build_allowed_hosts_curinga_explicito(monkeypatch):
    monkeypatch.setattr(config, "SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "*")
    assert config._build_allowed_hosts() == ["*"]

    monkeypatch.setattr(config, "SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "192.168.1.10, *")
    assert config._build_allowed_hosts() == ["*"]


def test_build_allowed_hosts_inclui_server_host_nao_curinga(monkeypatch):
    monkeypatch.setattr(config, "SERVER_HOST", "192.168.1.5")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "studio.local")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    assert config._build_allowed_hosts() == [
        "localhost",
        "127.0.0.1",
        "[::1]",
        "192.168.1.5",
        "studio.local",
    ]


def test_build_allowed_hosts_testserver_somente_sob_pytest(monkeypatch):
    monkeypatch.setattr(config, "SERVER_HOST", "127.0.0.1")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "")

    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    assert "testserver" not in config._build_allowed_hosts()

    monkeypatch.setenv("PYTEST_CURRENT_TEST", "tests/test_security.py::test_exemplo")
    assert "testserver" in config._build_allowed_hosts()


def test_trusted_host_middleware_rejeita_host_nao_listado_com_400(monkeypatch):
    monkeypatch.setattr(config, "SERVER_HOST", "0.0.0.0")
    monkeypatch.setenv("BANIDO_ALLOWED_HOSTS", "192.168.1.10")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

    allowed = config._build_allowed_hosts()
    test_app = FastAPI()
    test_app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed)

    @test_app.get("/ping")
    def ping():
        return {"ok": True}

    client = TestClient(test_app)
    assert client.get("/ping", headers={"Host": "disallowed.example"}).status_code == 400
    assert client.get("/ping", headers={"Host": "testserver"}).status_code == 400
    assert client.get("/ping", headers={"Host": "0.0.0.0"}).status_code == 400
    assert client.get("/ping", headers={"Host": "192.168.1.10"}).status_code == 200
    assert client.get("/ping", headers={"Host": "127.0.0.1"}).status_code == 200


def test_lifespan_avisa_quando_allowed_hosts_curinga_em_modo_rede(monkeypatch, capsys):
    import app.main as m

    monkeypatch.setattr(m, "SERVER_HOST", "0.0.0.0")
    monkeypatch.setattr(m, "ACCESS_PASSWORD", "senha-segura")
    monkeypatch.setattr(m, "ALLOWED_HOSTS", ["*"])
    monkeypatch.setattr(m, "startup_maintenance", lambda: None)
    monkeypatch.setattr(m, "sync_obs_videos", lambda _dir: None)
    monkeypatch.setattr(m.backup, "maybe_auto_backup", lambda: None)
    monkeypatch.setattr(m.queue_manager, "start_scheduler", lambda: None)

    async def _run_lifespan():
        async with m.lifespan(m.app):
            pass

    asyncio.run(_run_lifespan())
    out_wildcard = capsys.readouterr().out
    assert "BANIDO_ALLOWED_HOSTS" in out_wildcard
    assert "curinga" in out_wildcard.lower()

    monkeypatch.setattr(m, "ALLOWED_HOSTS", ["localhost", "127.0.0.1", "[::1]", "192.168.1.10"])
    asyncio.run(_run_lifespan())
    out_restricted = capsys.readouterr().out
    assert "BANIDO_ALLOWED_HOSTS" not in out_restricted


def test_login_page_html_possui_rotulo_visivel_associado_a_senha():
    from app.security import login_page_html

    page = login_page_html()
    assert '<label for="login-password">Senha de acesso</label>' in page
    assert 'id="login-password"' in page
    assert 'type="password"' in page
    assert 'name="password"' in page
    assert 'autocomplete="current-password"' in page
    assert "required" in page
    assert "<style>" in page
    assert "/static/" not in page

    page_with_err = login_page_html("Senha incorreta.")
    assert '<p class="err">Senha incorreta.</p>' in page_with_err
    assert '<label for="login-password">Senha de acesso</label>' in page_with_err

