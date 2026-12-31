"""Testes dos handlers globais de erro da API, confirmação parcial de falantes e cliente apiJson."""

import json
from pathlib import Path
import subprocess
import sys
import types
import uuid

import pytest
from fastapi.testclient import TestClient

import app.ai.gemini as ai_gemini
import app.ai.ollama as ai_ollama
import app.ai.titles as ai_titles
import app.config as config
import app.database as db_mod
import app.env_settings as env_settings
import app.obs_panel as obs_panel
import app.routers.media as media_router
import app.routers.voices as voices_router
import app.thumbnails as thumbnails_mod
from app import cut_batch, friendly_errors
from app.database import get_connection
from app.main import API_AUTH_TOKEN, app

client = TestClient(app, raise_server_exceptions=False)
H = {"X-Banido-Token": API_AUTH_TOKEN}


def _assert_error_shape(payload: dict):
    assert isinstance(payload.get("detail"), str) and payload["detail"].strip()
    info = payload.get("error_info")
    assert isinstance(info, dict)
    for key in ("known", "code", "what", "todo", "report", "technical"):
        assert key in info
    assert isinstance(info["what"], str) and info["what"].strip()
    assert isinstance(info["todo"], str) and info["todo"].strip()
    assert isinstance(info["report"], bool)
    return info


def _insert_video(path, ai_data=None):
    nome = f"err_{uuid.uuid4().hex[:8]}.mkv"
    arq = path / nome
    arq.write_bytes(b"fake-video")
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status, file_size_bytes, duration_sec) "
        "VALUES (?, ?, 'completed', ?, ?)",
        (nome, str(arq), 1024 * 1024, 60.0),
    )
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    if ai_data is not None:
        conn.execute(
            "INSERT INTO video_data (video_id, data_json) VALUES (?, ?)",
            (vid, json.dumps(ai_data)),
        )
    conn.commit()
    conn.close()
    return vid, arq


def test_raw_value_error_em_ai_router_vira_json_amigavel(monkeypatch):
    def _boom():
        raise ValueError("JSONDecodeError: resposta do Claude truncada na linha 1")

    monkeypatch.setattr(ai_ollama, "ollama_status", _boom)
    r = client.get("/api/ollama/status", headers=H)
    assert r.status_code == 500
    body = r.json()
    info = _assert_error_shape(body)
    assert info["known"] is True
    assert info["code"] == "erro_resposta_claude"
    assert "JSONDecodeError" not in body["detail"]
    assert "Traceback" not in body["detail"]


def test_raw_os_error_em_media_router_vira_json_amigavel(tmp_path, monkeypatch):
    def _boom(*a, **k):
        raise OSError("[Errno 28] No space left on device")

    monkeypatch.setattr(cut_batch, "free_bytes", lambda d: None)
    monkeypatch.setattr(media_router, "export_lossless_highlight", _boom)
    vid, _ = _insert_video(tmp_path)
    r = client.post("/api/cut", headers=H, json={"video_id": vid, "start_sec": 0, "end_sec": 10, "title": "Teste"})
    assert r.status_code == 500
    body = r.json()
    info = _assert_error_shape(body)
    assert info["known"] is True
    assert info["code"] == "sem_espaco_disco"
    assert "disco" in body["detail"].lower()


def test_raw_runtime_error_em_voices_router_vira_json_amigavel(monkeypatch):
    def _boom(**kwargs):
        raise RuntimeError("CUDA out of memory ao reconstruir banco de vozes")

    monkeypatch.setattr(voices_router, "_run_voice_rebuild_subprocess", _boom)
    r = client.post("/api/speakers/rebuild-bank", headers=H, json={})
    assert r.status_code == 500
    body = r.json()
    info = _assert_error_shape(body)
    assert info["known"] is True
    assert info["code"] == "sem_memoria_gpu"
    assert "memória" in body["detail"].lower() or "placa de vídeo" in body["detail"].lower()


def test_raw_runtime_error_em_obs_router_vira_json_amigavel(monkeypatch):
    def _boom():
        raise RuntimeError("Falha ao ler configuração do OBS: arquivo corrompido")

    monkeypatch.setattr(obs_panel, "read_state", _boom)
    r = client.get("/api/obs/state", headers=H)
    assert r.status_code == 500
    body = r.json()
    info = _assert_error_shape(body)
    assert info["known"] is True
    assert info["code"] == "erro_obs"
    assert "OBS" in body["detail"]


def test_http_4xx_de_dominio_preserva_detail_e_anexa_error_info(tmp_path, monkeypatch):
    monkeypatch.setattr(cut_batch, "free_bytes", lambda d: 100 * 1024**2)
    vid, _ = _insert_video(tmp_path)
    r = client.post("/api/cut", headers=H, json={"video_id": vid, "start_sec": 0, "end_sec": 30, "title": "Teste"})
    assert r.status_code == 400 or r.status_code == 409
    body = r.json()
    _assert_error_shape(body)

    r404 = client.post("/api/cut", headers=H, json={"video_id": 99999999, "start_sec": 0, "end_sec": 10, "title": "X"})
    assert r404.status_code == 404
    body404 = r404.json()
    _assert_error_shape(body404)
    assert body404["detail"] == "Vídeo não encontrado"


def test_validation_error_422_retorna_detail_string_e_error_info():
    r = client.post("/api/cut", headers=H, json={"video_id": "nao-e-numero", "start_sec": 0, "end_sec": 10})
    assert r.status_code == 422
    body = r.json()
    info = _assert_error_shape(body)
    assert info["code"] == "dados_invalidos"
    assert "inválido" in body["detail"].lower()


def test_auth_error_em_api_retorna_error_info():
    r = client.post("/api/cut", json={"video_id": 1, "start_sec": 0, "end_sec": 10})
    assert r.status_code == 403
    body = r.json()
    _assert_error_shape(body)


def test_confirm_speaker_retorna_harvest_ok_false_e_harvest_error_quando_coleta_falha(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", tmp_path)
    ai_data = {
        "segments": [
            {"start": 0.0, "end": 5.0, "speaker": "SPEAKER_01", "cluster_tag": "SPEAKER_01", "text": "olá"},
        ]
    }
    vid, _ = _insert_video(tmp_path, ai_data=ai_data)

    def _fail_harvest(**kwargs):
        raise RuntimeError("CUDA out of memory ao gerar embedding")

    monkeypatch.setattr(voices_router, "_run_voice_harvest_subprocess", _fail_harvest)
    r = client.post(
        "/api/speakers/confirm",
        headers=H,
        json={"video_id": vid, "speaker_tag": "SPEAKER_01", "friend_name": "Matheus"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["harvest_ok"] is False
    assert isinstance(body["harvest_error"], dict)
    assert body["harvest_error"]["code"] == "sem_memoria_gpu"
    assert body["harvest_error"]["known"] is True
    assert body["harvest_error"]["what"]
    assert body["harvest_error"]["todo"]


def test_confirm_speaker_retorna_harvest_ok_false_com_fallback_banco_vozes(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", tmp_path)
    ai_data = {
        "segments": [
            {"start": 0.0, "end": 5.0, "speaker": "SPEAKER_02", "cluster_tag": "SPEAKER_02", "text": "teste"},
        ]
    }
    vid, _ = _insert_video(tmp_path, ai_data=ai_data)

    def _fail_generic(**kwargs):
        raise RuntimeError("erro misterioso interno xyz123")

    monkeypatch.setattr(voices_router, "_run_voice_harvest_subprocess", _fail_generic)
    r = client.post(
        "/api/speakers/confirm",
        headers=H,
        json={"video_id": vid, "speaker_tag": "SPEAKER_02", "friend_name": "Lucas"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["harvest_ok"] is False
    assert body["harvest_error"]["code"] == "erro_banco_vozes"
    assert "erro misterioso interno xyz123" in body["harvest_error"]["technical"]


def test_confirm_speaker_sucesso_retorna_harvest_ok_true(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", tmp_path)
    ai_data = {
        "segments": [
            {"start": 0.0, "end": 5.0, "speaker": "SPEAKER_03", "cluster_tag": "SPEAKER_03", "text": "oi"},
        ]
    }
    vid, _ = _insert_video(tmp_path, ai_data=ai_data)
    monkeypatch.setattr(voices_router, "_run_voice_harvest_subprocess", lambda **kw: {"added": 2, "total": 5})

    r = client.post(
        "/api/speakers/confirm",
        headers=H,
        json={"video_id": vid, "speaker_tag": "SPEAKER_03", "friend_name": "Pedro"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert body["harvest_ok"] is True
    assert body["harvest_error"] is None
    assert body["harvest"]["added"] == 2


def test_frontend_api_json_e_speakers_confirm_warn_toast():
    script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const apiCode = fs.readFileSync("app/static/js/api.js", "utf8");
const speakersCode = fs.readFileSync("app/static/js/speakers.js", "utf8");

function makeRes(status, body, ok) {
    return {
        status,
        ok: ok !== undefined ? ok : (status >= 200 && status < 300),
        async json() {
            if (typeof body === "string") throw new SyntaxError("Unexpected token");
            return body;
        },
        async text() {
            return typeof body === "string" ? body : JSON.stringify(body);
        },
    };
}

let fetchImpl = async () => makeRes(200, { ok: true });
const toasts = [];
const sandbox = {
    console,
    setTimeout,
    clearTimeout,
    URLSearchParams,
    encodeURIComponent,
    window: {
        fetch: (...args) => fetchImpl(...args),
    },
    document: {
        getElementById: () => null,
        querySelector: () => null,
        querySelectorAll: () => [],
    },
    currentVideoId: 42,
    escapeHtml: (s) => String(s),
    showToast: (msg, opts) => { toasts.push({ msg, opts }); },
    fetchVideoDetails: async () => {},
    loadVoiceBank: async () => {},
    loadVideos: async () => {},
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(apiCode + "\nglobalThis.ApiError = ApiError;", sandbox);
vm.runInContext(speakersCode, sandbox);

(async () => {
    // 1. apiJson(url, init) sucesso
    fetchImpl = async (url, init) => {
        assert.strictEqual(url, "/api/test");
        assert.strictEqual(init.method, "POST");
        assert.strictEqual(init.headers["Content-Type"], "application/json");
        assert.strictEqual(init.body, JSON.stringify({ a: 1 }));
        return makeRes(200, { ok: true, valor: 7 });
    };
    const okData = await sandbox.apiJson("/api/test", { method: "POST", body: { a: 1 } });
    assert.strictEqual(okData.valor, 7);

    // 2. apiJson(path, method, body) legado sucesso
    const okLegacy = await sandbox.apiJson("/api/test", "POST", { a: 1 });
    assert.strictEqual(okLegacy.valor, 7);

    // 3. apiJson erro HTTP com detail + error_info
    fetchImpl = async () => makeRes(500, {
        detail: "O disco ficou sem espaço.",
        error_info: {
            known: true,
            code: "sem_espaco_disco",
            what: "O disco ficou sem espaço.",
            todo: "Libere alguns gigas no disco e tente de novo.",
        },
    }, false);
    let caught = null;
    try {
        await sandbox.apiJson("/api/cut", { method: "POST", body: {} });
    } catch (err) {
        caught = err;
    }
    assert.ok(caught instanceof sandbox.ApiError);
    assert.strictEqual(caught.status, 500);
    assert.strictEqual(caught.detail, "O disco ficou sem espaço.");
    assert.strictEqual(caught.errorInfo.code, "sem_espaco_disco");
    const formatted = sandbox.formatApiError(caught);
    assert.ok(formatted.includes("O disco ficou sem espaço."));
    assert.ok(formatted.includes("Libere alguns gigas"));
    assert.ok(!formatted.startsWith("Error:"));

    // 4. apiJson erro de rede
    fetchImpl = async () => { throw new TypeError("Failed to fetch"); };
    let netErr = null;
    try {
        await sandbox.apiJson("/api/status");
    } catch (err) {
        netErr = err;
    }
    assert.ok(netErr instanceof sandbox.ApiError);
    assert.strictEqual(netErr.status, 0);
    assert.ok(sandbox.formatApiError(netErr).includes("Não foi possível falar com o servidor local"));

    // 5. apiJson resposta não-JSON 502
    fetchImpl = async () => makeRes(502, "<html>Bad Gateway</html>", false);
    let htmlErr = null;
    try {
        await sandbox.apiJson("/api/status");
    } catch (err) {
        htmlErr = err;
    }
    assert.ok(htmlErr instanceof sandbox.ApiError);
    assert.strictEqual(htmlErr.status, 502);
    assert.ok(!sandbox.formatApiError(htmlErr).includes("<html>"));

    // 6. confirmSpeakerName com harvest_ok: false emite toast warn persistente
    toasts.length = 0;
    const fakeBtn = { disabled: false, textContent: "Confirmar", closest: () => null };
    const fakeInput = { value: "Matheus", closest: () => null, focus: () => {} };
    fetchImpl = async () => makeRes(200, {
        success: true,
        friend_name: "Matheus",
        updated_segments: 3,
        harvest_ok: false,
        harvest_error: {
            what: "A placa de vídeo ficou sem memória.",
            todo: "Feche programas pesados e tente de novo.",
        },
        harvest: {},
    });
    await sandbox.confirmSpeakerName(42, "SPEAKER_01", fakeInput, fakeBtn);
    assert.strictEqual(toasts.length, 1);
    assert.strictEqual(toasts[0].opts.kind, "warn");
    assert.strictEqual(toasts[0].opts.persistent, true);
    assert.ok(toasts[0].msg.includes("A placa de vídeo ficou sem memória."));
    assert.ok(toasts[0].msg.includes("Feche programas pesados"));

    // 7. confirmSpeakerName com harvest_ok: true emite toast ok
    toasts.length = 0;
    fetchImpl = async () => makeRes(200, {
        success: true,
        friend_name: "Matheus",
        updated_segments: 3,
        harvest_ok: true,
        harvest_error: null,
        harvest: { added: 2, total: 5 },
    });
    await sandbox.confirmSpeakerName(42, "SPEAKER_01", fakeInput, fakeBtn);
    assert.strictEqual(toasts.length, 1);
    assert.strictEqual(toasts[0].opts.kind, "ok");

    console.log("JS_TESTS_OK");
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
    assert res.returncode == 0, f"Falha nos testes JS:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "JS_TESTS_OK" in res.stdout


@pytest.mark.parametrize(
    "raw_err,expected_code,forbidden_sub",
    [
        ("400 API key not valid. Please pass a valid API key.", "chave_ia_invalida", "API key not valid"),
        ("429 RESOURCE_EXHAUSTED: quota exceeded", "limite_ia", "RESOURCE_EXHAUSTED"),
    ],
)
def test_google_key_retorna_erro_amigavel_em_http_200(monkeypatch, raw_err, expected_code, forbidden_sub):
    class FakeModels:
        def generate_content(self, model, contents):
            raise RuntimeError(raw_err)

    monkeypatch.setattr(
        ai_gemini,
        "make_gemini_client",
        lambda api_key, timeout_sec=None: types.SimpleNamespace(models=FakeModels()),
    )
    r = client.post("/api/test-google-key", headers=H, json={"key": "chave-teste", "model": "gemini-2.5-flash"})
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is False
    assert body["model"] == "gemini-2.5-flash"
    expected = friendly_errors.explain(raw_err)
    assert body["error"] == f"{expected['what']} {expected['todo']}"
    assert forbidden_sub not in body["error"]
    assert body["error_info"]["code"] == expected_code
    assert body["error_info"]["technical"] == raw_err


@pytest.mark.parametrize(
    "raw_err,expected_code,forbidden_sub",
    [
        ("400 API key not valid. Please pass a valid API key.", "chave_ia_invalida", "API key not valid"),
        ("429 RESOURCE_EXHAUSTED: rate limit exceeded", "limite_ia", "RESOURCE_EXHAUSTED"),
    ],
)
def test_nvidia_key_retorna_erro_amigavel_em_http_200(monkeypatch, raw_err, expected_code, forbidden_sub):
    class FakeCompletions:
        def create(self, **kwargs):
            raise RuntimeError(raw_err)

    class FakeOpenAI:
        def __init__(self, **kwargs):
            self.chat = types.SimpleNamespace(completions=FakeCompletions())

    fake_openai = types.SimpleNamespace(OpenAI=FakeOpenAI)
    monkeypatch.setitem(sys.modules, "openai", fake_openai)

    r = client.post(
        "/api/test-nvidia-key",
        headers=H,
        json={"key": "nvapi-teste", "model": "meta/llama-3.3-70b-instruct"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is False
    assert body["model"] == "meta/llama-3.3-70b-instruct"
    expected = friendly_errors.explain(raw_err)
    assert body["error"] == f"{expected['what']} {expected['todo']}"
    assert forbidden_sub not in body["error"]
    assert body["error_info"]["code"] == expected_code
    assert body["error_info"]["technical"] == raw_err


@pytest.mark.parametrize(
    "raw_err,expected_code,forbidden_sub",
    [
        ("400 API key not valid. Please pass a valid API key.", "chave_ia_invalida", "API key not valid"),
        ("429 RESOURCE_EXHAUSTED", "limite_ia", "RESOURCE_EXHAUSTED"),
    ],
)
def test_thumbnails_retorna_nota_amigavel_quando_ia_falha_em_http_200(
    tmp_path, monkeypatch, raw_err, expected_code, forbidden_sub
):
    vid, _ = _insert_video(tmp_path, ai_data={"main_game": "Jogo", "segments": []})
    fake_frames = [{"name": f"{vid}_thumb_1.jpg", "url": f"/mosaics/{vid}_thumb_1.jpg", "time_label": "00:10"}]

    monkeypatch.setattr(thumbnails_mod, "generate_thumbnails", lambda *a, **k: fake_frames)
    monkeypatch.setattr(ai_titles, "make_generator", lambda *a, **k: object())

    def _boom_texts(*a, **k):
        raise RuntimeError(raw_err)

    monkeypatch.setattr(thumbnails_mod, "suggest_thumbnail_texts", _boom_texts)
    monkeypatch.setattr(
        db_mod,
        "get_setting",
        lambda key, default="": "chave-fake" if key in ("google_api_key", "nvidia_api_key") else default,
    )

    r = client.post(f"/api/thumbnails/{vid}", headers=H, json={"engine": "gemini", "model": "gemini-2.5-flash"})
    assert r.status_code == 200
    body = r.json()
    assert body["frames"] == fake_frames
    assert body["texts"] == []
    expected = friendly_errors.explain(raw_err)
    assert body["note"] == f"Quadros prontos, mas a IA não sugeriu textos. {expected['what']} {expected['todo']}"
    assert forbidden_sub not in body["note"]
    assert body["note_error_info"]["code"] == expected_code
    assert body["note_error_info"]["technical"] == raw_err


def test_frontend_key_test_e_thumbnails_exibem_erros_amigaveis_escapados():
    script = r"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

const apiCode = fs.readFileSync("app/static/js/api.js", "utf8");
const settingsCode = fs.readFileSync("app/static/js/settings.js", "utf8");
const thumbsCode = fs.readFileSync("app/static/js/thumbnails.js", "utf8");

function makeRes(status, body) {
    return {
        status,
        ok: status >= 200 && status < 300,
        async json() { return body; },
        async text() { return JSON.stringify(body); },
    };
}

const elements = {
    "input-google-key": { value: "chave-ruim" },
    "select-google-default-model": { value: "gemini-2.5-flash" },
    "google-key-feedback": { textContent: "", innerHTML: "" },
    "input-nvidia-key": { value: "nvapi-ruim" },
    "select-nvidia-default-model": { value: "meta/llama" },
    "nvidia-key-feedback": { textContent: "", innerHTML: "" },
    "thumbnail-status": { textContent: "" },
    "btn-suggest-thumbnails": { disabled: false, addEventListener: () => {} },
    "select-engine": { value: "gemini" },
    "select-active-model": { value: "gemini-2.5-flash" },
    "thumbnail-grid": { replaceChildren: () => {}, appendChild: () => {} },
    "thumbnail-texts": { replaceChildren: () => {}, appendChild: () => {} },
};

let fetchImpl = async () => makeRes(200, {});
const sandbox = {
    console,
    setTimeout,
    clearTimeout,
    Date,
    window: {
        fetch: (...args) => fetchImpl(...args),
    },
    document: {
        getElementById: (id) => elements[id] || null,
        querySelector: () => null,
        querySelectorAll: () => [],
        addEventListener: () => {},
        createElement: () => ({
            className: "",
            append: () => {},
            appendChild: () => {},
            addEventListener: () => {},
        }),
    },
    activeVideoId: 10,
    escapeHtml: (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;"),
    showToast: () => {},
    withButtonBusy: async (_target, fn) => fn(),
};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(apiCode, sandbox);
vm.runInContext(settingsCode, sandbox);
vm.runInContext(thumbsCode, sandbox);

(async () => {
    fetchImpl = async () => makeRes(200, {
        success: false,
        model: "gemini-2.5-flash",
        error: "Fallback",
        error_info: {
            what: "A IA recusou a chave <script>.",
            todo: "Abra Configurações e tente de novo.",
        },
    });
    await sandbox.testGoogleKey();
    assert.ok(elements["google-key-feedback"].innerHTML.includes("A IA recusou a chave &lt;script&gt;."));
    assert.ok(!elements["google-key-feedback"].innerHTML.includes("<script>"));

    fetchImpl = async () => makeRes(200, {
        success: false,
        model: "meta/llama",
        error: "Limite atingido.",
        error_info: {
            what: "A IA recusou o pedido por limite de uso.",
            todo: "Espere alguns minutos.",
        },
    });
    await sandbox.testNvidiaKey();
    assert.ok(elements["nvidia-key-feedback"].innerHTML.includes("A IA recusou o pedido por limite de uso."));
    assert.ok(elements["nvidia-key-feedback"].innerHTML.includes("Espere alguns minutos."));

    fetchImpl = async () => makeRes(200, {
        frames: [],
        texts: [],
        note: "Quadros prontos, mas a IA não sugeriu textos. A IA recusou a chave de acesso.",
        note_error_info: { code: "chave_ia_invalida" },
    });
    await sandbox.suggestThumbnails();
    assert.strictEqual(
        elements["thumbnail-status"].textContent,
        "Quadros prontos, mas a IA não sugeriu textos. A IA recusou a chave de acesso."
    );
    console.log("JS_FRIENDLY_OK");
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""
    res = subprocess.run(["node", "-e", script], capture_output=True, text=True, encoding="utf-8", check=False)
    assert res.returncode == 0, f"Falha nos testes JS:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
    assert "JS_FRIENDLY_OK" in res.stdout


def test_textos_reescritos_sem_jargoes_tecnicos():
    root = Path(__file__).resolve().parent.parent
    index_html = (root / "app" / "static" / "index.html").read_text(encoding="utf-8")
    avisos_js = (root / "app" / "static" / "avisos.js").read_text(encoding="utf-8")
    speakers_js = (root / "app" / "static" / "js" / "speakers.js").read_text(encoding="utf-8")
    glossary_js = (root / "app" / "static" / "js" / "glossary.js").read_text(encoding="utf-8")
    transcript_edit_js = (root / "app" / "static" / "js" / "transcript_edit.js").read_text(encoding="utf-8")
    tokens_js = (root / "app" / "static" / "js" / "tokens.js").read_text(encoding="utf-8")
    voices_py = (root / "app" / "routers" / "voices.py").read_text(encoding="utf-8")

    assert "Embeddings recalculados" not in speakers_js
    assert "Perfis de voz atualizados." in speakers_js

    assert "bloco JSON inteiro" not in index_html
    assert "Link do webhook do Discord" not in index_html
    assert "Link de avisos do Discord" in index_html
    assert "No Discord: Editar canal, Integrações, Webhooks, Novo webhook, Copiar URL." in index_html
    assert "Ajuda o Whisper" not in index_html
    assert "arquivo <code>.env</code>" not in index_html
    assert "arquivo .env" not in index_html

    assert "Remover webhook do Discord" not in avisos_js
    assert "Remover link do Discord" in avisos_js

    assert "Ajuda o Whisper" not in glossary_js
    assert "ajuda o Whisper" not in transcript_edit_js

    tokens_visible = "\n".join(line for line in tokens_js.splitlines() if not line.lstrip().startswith("//"))
    assert "tokens" not in tokens_visible.replace("total_tokens", "").replace("limit_tokens", "")
    assert "unidades de texto" in tokens_visible

    assert "erro ao recalcular embeddings" not in voices_py
    assert "erro ao atualizar o banco de vozes" in voices_py

    ctx_field = env_settings.FIELDS_BY_KEY["BANIDO_OLLAMA_CTX_MAX"]
    assert "token" not in (ctx_field["label"] + " " + ctx_field["help"]).lower()

    cuda_field = env_settings.FIELDS_BY_KEY["BANIDO_MOSAIC_CUDA_BATCH"]
    cuda_text = (cuda_field["label"] + " " + cuda_field["help"]).lower()
    for termo in ("cuda", "ffmpeg", "nvdec"):
        assert termo not in cuda_text
