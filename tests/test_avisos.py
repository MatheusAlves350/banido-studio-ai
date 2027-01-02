"""Item E4: PC acordado durante o job e avisos ao terminar."""

import json
import pathlib
import subprocess
import threading

import pytest
from fastapi.testclient import TestClient

from app import keep_awake, notifications, win_subproc
from app.database import create_job_record, finish_job_record, get_setting, save_setting
from app.main import app, API_AUTH_TOKEN

WEBHOOK = "https://discord.com/api/webhooks/123456789/AbC-dEf_123"


def test_stay_awake_liga_e_libera():
    chamadas = []
    with keep_awake.stay_awake(setter=lambda f: chamadas.append(f) or 1) as ativo:
        assert ativo is True
        assert chamadas == [keep_awake.ES_CONTINUOUS | keep_awake.ES_SYSTEM_REQUIRED]
    assert chamadas[-1] == keep_awake.ES_CONTINUOUS  # só ES_CONTINUOUS: o Windows volta ao normal


def test_stay_awake_libera_mesmo_com_erro_no_job():
    chamadas = []
    with pytest.raises(RuntimeError):
        with keep_awake.stay_awake(setter=lambda f: chamadas.append(f) or 1):
            raise RuntimeError("job falhou")
    assert chamadas[-1] == keep_awake.ES_CONTINUOUS


def test_stay_awake_nao_quebra_se_o_windows_recusar():
    def recusa(_flags):
        raise OSError("sem permissão")

    with keep_awake.stay_awake(setter=recusa) as ativo:
        assert ativo is False


def test_keep_awake_delega_para_win_power_com_windll_e_tipagem_uint32(monkeypatch):
    import ctypes
    import types

    from app import win_power

    loaded_dlls: list[tuple[str, bool]] = []
    received_flags: list[int] = []

    class FakeSetExecState:
        def __init__(self) -> None:
            self.argtypes = None
            self.restype = None

        def __call__(self, flags: int) -> int:
            received_flags.append(flags)
            return flags

    fake_fn = FakeSetExecState()
    fake_k32 = types.SimpleNamespace(SetThreadExecutionState=fake_fn)

    def fake_win_dll(name: str, use_last_error: bool = False):
        loaded_dlls.append((name, use_last_error))
        return fake_k32

    monkeypatch.setattr(keep_awake.os, "name", "nt")
    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setattr(win_power.ctypes, "WinDLL", fake_win_dll, raising=False)
    monkeypatch.setattr(win_power.ctypes, "windll", None, raising=False)

    with keep_awake.stay_awake() as ativo:
        assert ativo is True

    expected_acquire = keep_awake.ES_CONTINUOUS | keep_awake.ES_SYSTEM_REQUIRED
    assert received_flags == [expected_acquire, keep_awake.ES_CONTINUOUS]
    assert loaded_dlls == [("kernel32", True), ("kernel32", True)]
    assert fake_fn.argtypes == [ctypes.c_uint32]
    assert fake_fn.restype is ctypes.c_uint32
    assert keep_awake._windows_set_state(expected_acquire) == expected_acquire


def test_webhook_so_aceita_links_do_discord():
    assert notifications.is_valid_webhook(WEBHOOK)
    assert not notifications.is_valid_webhook("https://exemplo.com/api/webhooks/1/abc")
    assert not notifications.is_valid_webhook("http://discord.com/api/webhooks/1/abc")
    assert not notifications.is_valid_webhook("")


def test_texto_do_aviso_de_sucesso_e_de_falha():
    ok = notifications.describe_job_end({"status": "completed", "filename": "a.mkv", "elapsed_sec": 3700})
    assert ok["kind"] == "ok" and "a.mkv" in ok["text"] and "1h 01min" in ok["text"]
    falha = notifications.describe_job_end(
        {"status": "error", "filename": "a.mkv", "error_detail": "CUDA out of memory", "elapsed_sec": 5}
    )
    assert falha["kind"] == "error" and "placa de vídeo ficou sem memória" in falha["text"]
    assert notifications.describe_job_end({"status": "cancelled", "filename": "a.mkv"}) is None
    assert notifications.describe_job_end(None) is None


def test_notify_job_end_manda_aviso_do_job(monkeypatch):
    enviados = []
    monkeypatch.setattr(notifications, "notify", lambda t, x: enviados.append((t, x)) or {})
    job = create_job_record(video_id=0, filename="noite.mkv", engine="gemini", model="m", manual_game="")
    finish_job_record(job["job_id"], status="completed")
    notifications.notify_job_end(job["job_id"], wait=True)
    assert len(enviados) == 1 and "noite.mkv" in enviados[0][1]


def test_notify_envia_ao_discord_so_se_houver_link(monkeypatch):
    discord = []
    monkeypatch.setattr(notifications, "send_windows_toast", lambda t, x: True)
    monkeypatch.setattr(notifications, "send_discord", lambda url, txt: discord.append(url) or True)
    save_setting(notifications.WEBHOOK_SETTING, "")
    assert notifications.notify("t", "x") == {"windows": True, "discord": False}
    save_setting(notifications.WEBHOOK_SETTING, WEBHOOK)
    assert notifications.notify("t", "x")["discord"] is True
    assert discord == [WEBHOOK]
    save_setting(notifications.WEBHOOK_SETTING, "")


def test_falha_do_discord_nao_vaza_o_link(monkeypatch):
    def explode(*a, **k):
        raise OSError(f"falha em {WEBHOOK}")

    monkeypatch.setattr(notifications.urllib.request, "urlopen", explode)
    assert notifications.send_discord(WEBHOOK, "oi") is False


def test_api_do_webhook_mascara_valida_e_remove():
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    ruim = client.post("/api/notify/webhook", json={"url": "https://exemplo.com/x"})
    assert ruim.status_code == 400
    vazio = client.post("/api/notify/webhook", json={"url": " "})
    assert vazio.status_code == 400

    r = client.post("/api/notify/webhook", json={"url": WEBHOOK}).json()
    assert r["has_discord_webhook"] is True
    assert WEBHOOK not in str(r) and "..." in r["discord_webhook_masked"]
    assert WEBHOOK not in str(client.get("/api/notify").json())
    assert get_setting(notifications.WEBHOOK_SETTING, "") == WEBHOOK

    r = client.post("/api/notify/webhook", json={"clear": True}).json()
    assert r["has_discord_webhook"] is False


def test_aviso_de_teste(monkeypatch):
    monkeypatch.setattr(notifications, "send_windows_toast_result", lambda t, x: {"status": "unsupported", "error": ""})
    save_setting(notifications.WEBHOOK_SETTING, "")
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    r = client.post("/api/notify/test").json()
    assert r["success"] is True and r["discord_configured"] is False and r["discord_unsaved"] is False
    assert r["windows"] is False and r["windows_status"] == "unsupported" and r["windows_error"] == ""


def test_aviso_de_teste_usa_url_digitada_sem_salvar_no_banco(monkeypatch):
    enviados = []
    monkeypatch.setattr(notifications, "send_windows_toast_result", lambda t, x: {"status": "sent", "error": ""})
    monkeypatch.setattr(notifications, "send_discord", lambda url, txt: enviados.append((url, txt)) or True)
    save_setting(notifications.WEBHOOK_SETTING, "")
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    try:
        resp = client.post("/api/notify/test", json={"url": f"  {WEBHOOK}  "})
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert data["discord"] is True
        assert data["discord_configured"] is True
        assert data["discord_unsaved"] is True
        assert len(enviados) == 1 and enviados[0][0] == WEBHOOK
        assert get_setting(notifications.WEBHOOK_SETTING, "") == ""
    finally:
        save_setting(notifications.WEBHOOK_SETTING, "")


def test_aviso_de_teste_url_digitada_sobrescreve_salvo_sem_alterar_banco(monkeypatch):
    old_hook = "https://discord.com/api/webhooks/111111111/Antigo_Hook"
    new_hook = "https://discord.com/api/webhooks/999999999/Novo_Hook"
    enviados = []
    monkeypatch.setattr(notifications, "send_windows_toast_result", lambda t, x: {"status": "sent", "error": ""})
    monkeypatch.setattr(notifications, "send_discord", lambda url, txt: enviados.append(url) or True)
    save_setting(notifications.WEBHOOK_SETTING, old_hook)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    try:
        resp = client.post("/api/notify/test", json={"url": new_hook})
        assert resp.status_code == 200
        data = resp.json()
        assert data["discord"] is True
        assert data["discord_configured"] is True
        assert data["discord_unsaved"] is True
        assert enviados == [new_hook]
        assert get_setting(notifications.WEBHOOK_SETTING, "") == old_hook

        enviados.clear()
        resp_vazio = client.post("/api/notify/test", json={"url": "   "})
        assert resp_vazio.status_code == 200
        data_vazio = resp_vazio.json()
        assert data_vazio["discord"] is True
        assert data_vazio["discord_configured"] is True
        assert data_vazio["discord_unsaved"] is False
        assert enviados == [old_hook]

        enviados.clear()
        resp_sem_corpo = client.post("/api/notify/test")
        assert resp_sem_corpo.status_code == 200
        data_sem_corpo = resp_sem_corpo.json()
        assert data_sem_corpo["discord"] is True
        assert data_sem_corpo["discord_configured"] is True
        assert data_sem_corpo["discord_unsaved"] is False
        assert enviados == [old_hook]
    finally:
        save_setting(notifications.WEBHOOK_SETTING, "")


def test_aviso_de_teste_url_invalida_retorna_400_sem_acionar_salvo(monkeypatch):
    old_hook = "https://discord.com/api/webhooks/111111111/Antigo_Hook"
    bad_url = "https://exemplo.com/api/webhooks/999/segredo-invalido"
    discord_calls = []
    win_calls = []
    monkeypatch.setattr(
        notifications,
        "send_windows_toast_result",
        lambda t, x: win_calls.append((t, x)) or {"status": "sent", "error": ""},
    )
    monkeypatch.setattr(notifications, "send_discord", lambda url, txt: discord_calls.append(url) or True)
    save_setting(notifications.WEBHOOK_SETTING, old_hook)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    try:
        resp = client.post("/api/notify/test", json={"url": bad_url})
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        assert "https://discord.com/api/webhooks/" in detail
        assert bad_url not in detail
        assert discord_calls == []
        assert win_calls == []
        assert get_setting(notifications.WEBHOOK_SETTING, "") == old_hook
    finally:
        save_setting(notifications.WEBHOOK_SETTING, "")


def test_resolve_powershell_exe_usa_system_root_e_fallback(monkeypatch):
    monkeypatch.delenv("SYSTEMROOT", raising=False)
    monkeypatch.setenv("SystemRoot", r"D:\WinSys")
    assert win_subproc.resolve_powershell_exe() == r"D:\WinSys\System32\WindowsPowerShell\v1.0\powershell.exe"

    monkeypatch.delenv("SystemRoot", raising=False)
    monkeypatch.delenv("SYSTEMROOT", raising=False)
    assert win_subproc.resolve_powershell_exe() == r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"


def test_toast_script_usa_winrt_com_escape_e_fallback_seguro():
    script = notifications._TOAST_SCRIPT
    assert "Windows.UI.Notifications.ToastNotificationManager" in script
    assert "Windows.Data.Xml.Dom.XmlDocument" in script
    assert "[System.Security.SecurityElement]::Escape" in script
    assert "$env:BANIDO_TOAST_TITLE" in script
    assert "$env:BANIDO_TOAST_TEXT" in script
    assert "NotifyIcon" in script
    assert "finally" in script
    assert "$n.Visible = $false" in script
    assert "$n.Dispose()" in script


def test_send_windows_toast_sucesso_usa_powershell_absoluto_e_run_silent(monkeypatch):
    chamadas = []
    monkeypatch.setenv("SystemRoot", r"C:\Windows")

    def fake_run_silent(cmd, **kwargs):
        chamadas.append((cmd, kwargs))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(notifications, "run_silent", fake_run_silent)

    with monkeypatch.context() as mp:
        mp.setattr(notifications.os, "name", "nt")
        res = notifications.send_windows_toast_result("Título <A & B>", "Texto com acentuação & símbolos")
        ok = notifications.send_windows_toast("Título", "Texto")

    assert res == {"status": "sent", "error": ""}
    assert ok is True

    cmd, kwargs = chamadas[0]
    assert cmd[0] == r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
    assert "-NoProfile" in cmd and "-NonInteractive" in cmd and "-Command" in cmd
    assert kwargs["capture_output"] is True
    assert kwargs["text"] is True
    assert kwargs["encoding"] == "utf-8"
    assert kwargs["errors"] == "replace"
    assert kwargs["timeout"] == 15
    assert kwargs["env"]["BANIDO_TOAST_TITLE"] == "Título <A & B>"
    assert kwargs["env"]["BANIDO_TOAST_TEXT"] == "Texto com acentuação & símbolos"


def test_send_windows_toast_e_api_reportam_erro_quando_powershell_falha(monkeypatch):
    """Sem mock de send_windows_toast: simula Windows + run_silent com returncode=1 e stderr."""
    from app.routers import notify as notify_router

    monkeypatch.setenv("SystemRoot", r"C:\Windows")

    def fake_run_silent(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Erro ao inicializar ToastNotificationManager\n")

    monkeypatch.setattr(notifications, "run_silent", fake_run_silent)
    monkeypatch.setattr(notify_router, "get_setting", lambda _k, default="": "")
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    with monkeypatch.context() as mp:
        mp.setattr(notifications.os, "name", "nt")
        ok = notifications.send_windows_toast("Teste", "Corpo")
        res = notifications.send_windows_toast_result("Teste", "Corpo")
        api_res = client.post("/api/notify/test").json()

    assert ok is False
    assert res["status"] == "error"
    assert "ToastNotificationManager" in res["error"]
    assert api_res["success"] is True
    assert api_res["windows"] is False
    assert api_res["windows_status"] == "error"
    assert "ToastNotificationManager" in api_res["windows_error"]


def test_send_windows_toast_timeout_retorna_erro_e_false(monkeypatch):
    def fake_timeout(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=15)

    monkeypatch.setattr(notifications, "run_silent", fake_timeout)

    with monkeypatch.context() as mp:
        mp.setattr(notifications.os, "name", "nt")
        res = notifications.send_windows_toast_result("Teste", "Corpo")
        ok = notifications.send_windows_toast("Teste", "Corpo")

    assert res["status"] == "error"
    assert "demorou demais" in res["error"].lower()
    assert ok is False


def test_api_notify_test_distingue_sent_e_unsupported(monkeypatch):
    from app.routers import notify as notify_router

    monkeypatch.setattr(notify_router, "get_setting", lambda _k, default="": "")
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    with monkeypatch.context() as mp:
        mp.setattr(notifications.os, "name", "posix")
        r_posix = client.post("/api/notify/test").json()
    assert r_posix["windows"] is False
    assert r_posix["windows_status"] == "unsupported"
    assert r_posix["windows_error"] == ""

    monkeypatch.setattr(
        notifications,
        "run_silent",
        lambda cmd, **kwargs: subprocess.CompletedProcess(cmd, 0, stdout="", stderr=""),
    )
    with monkeypatch.context() as mp:
        mp.setattr(notifications.os, "name", "nt")
        r_win = client.post("/api/notify/test").json()
    assert r_win["windows"] is True
    assert r_win["windows_status"] == "sent"
    assert r_win["windows_error"] == ""


def test_notify_async_executa_em_segundo_plano_sem_bloquear(monkeypatch):
    iniciado = threading.Event()
    liberar = threading.Event()
    chamados = []

    def fake_notify(title, text):
        iniciado.set()
        liberar.wait(timeout=2.0)
        chamados.append((title, text))
        return {"windows": True, "discord": False}

    monkeypatch.setattr(notifications, "notify", fake_notify)
    notifications.notify_async("Fila", "Concluída")
    assert iniciado.wait(timeout=2.0)
    assert chamados == []
    liberar.set()
    for _ in range(50):
        if chamados:
            break
        threading.Event().wait(0.02)
    assert chamados == [("Fila", "Concluída")]


def test_avisos_js_send_test_distingue_sent_unsupported_e_error():
    avisos_js = (pathlib.Path(__file__).resolve().parents[1] / "app" / "static" / "avisos.js").read_text(
        encoding="utf-8"
    )
    node_script = """
const fs = require("fs");
const vm = require("vm");
const code = fs.readFileSync(0, "utf8");
const fb = { textContent: "", innerHTML: "" };
const classes = new Set();
const attrs = {};
const input = {
  value: "",
  classList: {
    add: (c) => classes.add(c),
    remove: (c) => classes.delete(c),
    contains: (c) => classes.has(c),
  },
  setAttribute: (k, v) => { attrs[k] = v; },
  removeAttribute: (k) => { delete attrs[k]; },
  addEventListener: () => {},
};
const listeners = {};
const apiCalls = [];
const ctx = {
  window: { addEventListener: () => {} },
  document: {
    getElementById: (id) => {
      if (id === "notify-test-feedback") return fb;
      if (id === "input-discord-webhook") return input;
      if (id === "btn-test-notify") {
        return { addEventListener: (ev, fn) => { listeners[ev] = fn; } };
      }
      return null;
    },
    addEventListener: (ev, fn) => { if (ev === "DOMContentLoaded") fn(); },
  },
  escapeHtml: (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"),
  formatApiError: (e) => String(e && e.message || e),
  apiJson: async (path, method, body) => {
    apiCalls.push({ path, method, body });
    if (ctx.__err) {
      const err = ctx.__err;
      ctx.__err = null;
      throw err;
    }
    return ctx.__resp;
  },
  withButtonBusy: async (_target, fn) => fn(),
  __resp: null,
  __err: null,
};
vm.runInNewContext(code, ctx);
(async () => {
  const out = {};
  input.value = "";
  ctx.__resp = { success: true, windows: true, windows_status: "sent", windows_error: "", discord: false, discord_configured: false, discord_unsaved: false };
  await listeners.click();
  out.sent = { text: fb.textContent, html: fb.innerHTML, call: apiCalls[apiCalls.length - 1] };

  fb.textContent = ""; fb.innerHTML = "";
  input.value = "   ";
  ctx.__resp = { success: true, windows: false, windows_status: "unsupported", windows_error: "", discord: false, discord_configured: false, discord_unsaved: false };
  await listeners.click();
  out.unsupported = { text: fb.textContent, html: fb.innerHTML, call: apiCalls[apiCalls.length - 1] };

  fb.textContent = ""; fb.innerHTML = "";
  input.value = "";
  ctx.__resp = { success: true, windows: false, windows_status: "error", windows_error: "<script>alert(1)</script> bloqueado.", discord: true, discord_configured: true, discord_unsaved: false };
  await listeners.click();
  out.error = { text: fb.textContent, html: fb.innerHTML };

  fb.textContent = ""; fb.innerHTML = "";
  input.value = "  https://discord.com/api/webhooks/123456789/AbC-dEf_123  ";
  ctx.__resp = { success: true, windows: true, windows_status: "sent", windows_error: "", discord: true, discord_configured: true, discord_unsaved: true };
  await listeners.click();
  out.typedUnsaved = {
    text: fb.textContent,
    html: fb.innerHTML,
    call: apiCalls[apiCalls.length - 1],
    invalid: classes.has("is-invalid"),
    ariaInvalid: attrs["aria-invalid"] || null,
  };

  fb.textContent = ""; fb.innerHTML = "";
  input.value = "https://discord.com/api/webhooks/123456789/Falha_123";
  ctx.__resp = { success: true, windows: true, windows_status: "sent", windows_error: "", discord: false, discord_configured: true, discord_unsaved: true };
  await listeners.click();
  out.discordFail = { text: fb.textContent, html: fb.innerHTML };

  fb.textContent = ""; fb.innerHTML = "";
  input.value = "https://exemplo.com/invalido";
  ctx.__err = { status: 400, message: "<b>Esse link</b> não parece um webhook do Discord." };
  await listeners.click();
  out.http400 = {
    text: fb.textContent,
    html: fb.innerHTML,
    call: apiCalls[apiCalls.length - 1],
    invalid: classes.has("is-invalid"),
    ariaInvalid: attrs["aria-invalid"] || null,
  };

  fb.textContent = ""; fb.innerHTML = "";
  input.value = "";
  ctx.__resp = { success: true, windows: true, windows_status: "sent", windows_error: "", discord: false, discord_configured: false, discord_unsaved: false };
  await listeners.click();
  out.clearedAfter400 = {
    invalid: classes.has("is-invalid"),
    ariaInvalid: attrs["aria-invalid"] || null,
  };

  process.stdout.write(JSON.stringify(out));
})();
"""
    res = subprocess.run(
        ["node", "-e", node_script],
        input=avisos_js,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=15,
    )
    out = json.loads(res.stdout)
    assert out["sent"]["text"] == "aviso do Windows enviado."
    assert "body" not in out["sent"]["call"] or out["sent"]["call"]["body"] is None
    assert out["unsupported"]["text"] == "o aviso do Windows só funciona no Windows."
    assert "body" not in out["unsupported"]["call"] or out["unsupported"]["call"]["body"] is None
    assert "<script>" not in out["error"]["html"]
    assert "&lt;script&gt;alert(1)&lt;/script&gt; bloqueado" in out["error"]["html"]
    assert "Discord enviado" in out["error"]["html"]
    assert "clique em Salvar alterações" not in out["error"]["html"]
    assert 'class="text-error"' in out["error"]["html"]

    assert out["typedUnsaved"]["call"] == {
        "path": "/api/notify/test",
        "method": "POST",
        "body": {"url": WEBHOOK},
    }
    assert out["typedUnsaved"]["text"] == (
        "aviso do Windows enviado; Discord enviado (clique em Salvar alterações para guardar o link)."
    )
    assert out["typedUnsaved"]["invalid"] is False
    assert out["typedUnsaved"]["ariaInvalid"] is None

    assert 'class="text-error"' in out["discordFail"]["html"]
    assert "o Discord não recebeu (confira o link)" in out["discordFail"]["html"]

    assert out["http400"]["call"] == {
        "path": "/api/notify/test",
        "method": "POST",
        "body": {"url": "https://exemplo.com/invalido"},
    }
    assert out["http400"]["invalid"] is True
    assert out["http400"]["ariaInvalid"] == "true"
    assert 'class="text-error"' in out["http400"]["html"]
    assert "<b>" not in out["http400"]["html"]
    assert "&lt;b&gt;Esse link&lt;/b&gt; não parece um webhook do Discord." in out["http400"]["html"]

    assert out["clearedAfter400"]["invalid"] is False
    assert out["clearedAfter400"]["ariaInvalid"] is None
