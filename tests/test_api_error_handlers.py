"""Testes dos handlers globais de erro da API, confirmação parcial de falantes e cliente apiJson."""

import json
from pathlib import Path
import subprocess
import sys
import types
import uuid

import os
from types import SimpleNamespace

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


_FORBIDDEN_TECH_TOKENS = (
    "Traceback",
    "JSONDecodeError",
    "Errno",
    "WinError",
    "RESOURCE_EXHAUSTED",
    "API key not valid",
    "Invalid data found when processing input",
    "Conversion failed!",
    "speechbrain",
    "COMError",
)


def _assert_clean_friendly_text(text: str, forbidden: tuple[str, ...] = _FORBIDDEN_TECH_TOKENS) -> None:
    assert isinstance(text, str) and text.strip()
    for token in forbidden:
        assert token not in text, f"Texto técnico vazou na mensagem amigável: {token!r} em {text!r}"


def test_ai_router_regenerate_title_e_claude_import_traduzem_erros_crus(tmp_path, monkeypatch):
    ai_data = {
        "main_game": "CS2",
        "title_options": ["Titulo 1"],
        "segments": [{"start": 0.0, "end": 5.0, "speaker": "Matheus", "text": "opa"}],
    }
    vid, _ = _insert_video(tmp_path, ai_data=ai_data)
    monkeypatch.setattr(db_mod, "get_setting", lambda k, d="": "chave-fake" if "key" in k else d)
    monkeypatch.setattr(ai_titles, "make_generator", lambda *a, **k: object())

    def _boom_sdk(*a, **k):
        raise RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded on Gemini SDK")

    monkeypatch.setattr(ai_titles, "regenerate_title", _boom_sdk)
    r_title = client.post(
        f"/api/titles/regenerate/{vid}",
        headers=H,
        json={"index": 0, "mode": "shorter", "engine": "gemini"},
    )
    assert r_title.status_code == 502
    body_title = r_title.json()
    info_title = _assert_error_shape(body_title)
    assert info_title["code"] == "limite_ia"
    _assert_clean_friendly_text(body_title["detail"])
    assert "RESOURCE_EXHAUSTED" in info_title["technical"]

    r_claude = client.post(
        f"/api/claude-import/{vid}",
        headers=H,
        json={"claude_response": "{incompleto"},
    )
    assert r_claude.status_code == 400
    body_claude = r_claude.json()
    info_claude = _assert_error_shape(body_claude)
    assert info_claude["code"] == "erro_resposta_claude"
    _assert_clean_friendly_text(body_claude["detail"])
    assert info_claude["technical"]


def test_media_e_processing_routers_traduzem_stderr_e_oserror(tmp_path, monkeypatch):
    import app.lossless_media as lm
    import app.routers.processing as processing_router

    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", tmp_path)
    monkeypatch.setattr(cut_batch, "free_bytes", lambda d: None)
    vid, arq = _insert_video(
        tmp_path,
        ai_data={
            "chapters": [{"timestamp": "00:00:00", "title": "Intro"}],
            "highlights": [],
            "segments": [],
        },
    )

    # 1. /api/rename com arquivo ausente não vaza caminho absoluto no detail
    arq.unlink()
    r_rename = client.post(f"/api/rename/{vid}", headers=H, json={"title": "Novo"})
    assert r_rename.status_code == 500
    body_rename = r_rename.json()
    info_rename = _assert_error_shape(body_rename)
    assert info_rename["code"] == "video_ausente"
    assert str(tmp_path) not in body_rename["detail"]
    assert str(arq) in info_rename["technical"]

    # Recria arquivo para testar os demais endpoints
    arq.write_bytes(b"fake-mkv")

    # 2. /api/cut com stderr cru do FFmpeg
    monkeypatch.setattr(
        media_router,
        "export_lossless_highlight",
        lambda *a, **k: {
            "success": False,
            "error": "[matroska,webm @ 0x1] Invalid data found when processing input\nConversion failed!",
        },
    )
    r_cut = client.post("/api/cut", headers=H, json={"video_id": vid, "start_sec": 0, "end_sec": 10, "title": "Clip"})
    assert r_cut.status_code == 500
    body_cut = r_cut.json()
    info_cut = _assert_error_shape(body_cut)
    assert info_cut["code"] == "falha_ffmpeg"
    _assert_clean_friendly_text(body_cut["detail"])
    assert "Invalid data found when processing input" in info_cut["technical"]

    # 3. /api/embed-chapters com falha de mkvpropedit
    monkeypatch.setattr(
        media_router,
        "embed_chapters_into_mkv",
        lambda *a, **k: {"success": False, "error": "mkvpropedit falhou: Error: The file could not be opened"},
    )
    r_emb = client.post(f"/api/embed-chapters/{vid}", headers=H, json={"mode": "both"})
    assert r_emb.status_code == 500
    body_emb = r_emb.json()
    info_emb = _assert_error_shape(body_emb)
    assert info_emb["code"] == "falha_mkvpropedit"
    _assert_clean_friendly_text(body_emb["detail"])
    assert "mkvpropedit falhou" in info_emb["technical"]

    # 4. /api/chapters/export com OSError de escrita
    def _boom_write(self, *a, **k):
        raise PermissionError("[Errno 13] Permission denied: '/tmp/capitulos.txt'")

    monkeypatch.setattr(media_router, "safe_write_text_windows", _boom_write)
    r_exp = client.post(f"/api/chapters/export/{vid}", headers=H)
    assert r_exp.status_code == 500
    body_exp = r_exp.json()
    info_exp = _assert_error_shape(body_exp)
    assert info_exp["code"] == "arquivo_em_uso"
    _assert_clean_friendly_text(body_exp["detail"])
    assert "Permission denied" in info_exp["technical"]

    # 5. /api/audio/remove-backup com stderr cru do FFmpeg
    monkeypatch.setattr(
        lm,
        "remove_original_mix_backup",
        lambda *a, **k: {"success": False, "error": "FFmpeg falhou ao remover backup: Conversion failed!"},
    )
    monkeypatch.setattr(processing_router, "_ensure_not_busy", lambda *a, **k: None)
    r_bak = client.post(f"/api/audio/remove-backup/{vid}", headers=H)
    assert r_bak.status_code == 500
    body_bak = r_bak.json()
    info_bak = _assert_error_shape(body_bak)
    assert info_bak["code"] == "falha_ffmpeg"
    _assert_clean_friendly_text(body_bak["detail"])
    assert "Conversion failed!" in info_bak["technical"]


def test_voices_router_traduz_stderr_e_preserva_aviso_parcial(tmp_path, monkeypatch):
    vid, _ = _insert_video(
        tmp_path,
        ai_data={"segments": [{"start": 0.0, "end": 5.0, "speaker": "Matheus", "text": "ola"}]},
    )
    stderr_voz = "Subprocesso de voz falhou (código 1): Traceback (most recent call last): speechbrain error"

    monkeypatch.setattr(
        voices_router, "_run_voice_harvest_subprocess", lambda **kw: (_ for _ in ()).throw(RuntimeError(stderr_voz))
    )
    r_harv = client.post(f"/api/speakers/harvest-host/{vid}", headers=H)
    assert r_harv.status_code == 500
    body_harv = r_harv.json()
    info_harv = _assert_error_shape(body_harv)
    assert info_harv["code"] == "erro_banco_vozes"
    _assert_clean_friendly_text(body_harv["detail"])
    assert "speechbrain error" in info_harv["technical"]

    stderr_rebuild = "Subprocesso de recálculo falhou (código 1): Traceback: speechbrain crash"
    monkeypatch.setattr(
        voices_router, "_run_voice_rebuild_subprocess", lambda **kw: (_ for _ in ()).throw(RuntimeError(stderr_rebuild))
    )

    r_reb = client.post("/api/speakers/rebuild-bank", headers=H, json={})
    assert r_reb.status_code == 500
    body_reb = r_reb.json()
    info_reb = _assert_error_shape(body_reb)
    assert info_reb["code"] == "erro_banco_vozes"
    _assert_clean_friendly_text(body_reb["detail"])
    assert "speechbrain crash" in info_reb["technical"]

    # Falha parcial em delete-samples informa que as amostras já foram excluídas
    monkeypatch.setattr(voices_router, "resolve_canonical_friend_name", lambda n: n)
    monkeypatch.setattr(
        voices_router,
        "delete_voice_bank_samples",
        lambda **kw: {"friend": "Lucas", "deleted_count": 1, "remaining_wavs": 2},
    )
    r_del = client.post(
        "/api/speakers/bank/delete-samples",
        headers=H,
        json={"friend_name": "Lucas", "filenames": ["a.wav"]},
    )
    assert r_del.status_code == 500
    body_del = r_del.json()
    info_del = _assert_error_shape(body_del)
    assert info_del["code"] == "erro_banco_vozes"
    assert "Amostras excluídas" in body_del["detail"]
    _assert_clean_friendly_text(body_del["detail"])
    assert "speechbrain crash" in info_del["technical"]

    # Falha parcial em profiles/merge informa que os perfis já foram mesclados
    monkeypatch.setattr(
        voices_router,
        "merge_voice_profiles",
        lambda src, dst: {"source_name": src, "target_name": dst, "total_target_wavs": 3},
    )
    r_merge = client.post(
        "/api/speakers/profiles/merge",
        headers=H,
        json={"source_name": "Lucas", "target_name": "Pedro"},
    )
    assert r_merge.status_code == 500
    body_merge = r_merge.json()
    info_merge = _assert_error_shape(body_merge)
    assert info_merge["code"] == "erro_banco_vozes"
    assert "Perfis mesclados" in body_merge["detail"]
    _assert_clean_friendly_text(body_merge["detail"])
    assert "speechbrain crash" in info_merge["technical"]


def test_obs_env_setup_glossary_e_backup_routers_traduzem_erros_crus(tmp_path, monkeypatch):
    import app.backup as backup_mod
    import app.first_run as first_run_mod
    import app.routers.env_settings as env_router
    import app.routers.glossary as glossary_router
    import app.routers.setup as setup_router

    # 1. OBS state
    monkeypatch.setattr(obs_panel, "read_state", lambda: (_ for _ in ()).throw(OSError("[Errno 13] Permission denied")))
    r_obs = client.get("/api/obs/state", headers=H)
    assert r_obs.status_code == 500
    body_obs = r_obs.json()
    info_obs = _assert_error_shape(body_obs)
    assert info_obs["code"] == "arquivo_em_uso"
    _assert_clean_friendly_text(body_obs["detail"])
    assert "Permission denied" in info_obs["technical"]

    # 2. env_settings pick-folder + save
    monkeypatch.setattr(env_router, "_can_pick_folder", lambda: True)
    monkeypatch.setattr(
        first_run_mod,
        "pick_folder_windows",
        lambda title="": (_ for _ in ()).throw(RuntimeError("Seletor de pastas retornou código 1: COMError")),
    )
    r_pick = client.post("/api/env-settings/pick-folder", headers=H)
    assert r_pick.status_code == 500
    body_pick = r_pick.json()
    info_pick = _assert_error_shape(body_pick)
    assert info_pick["code"] == "seletor_pastas"
    _assert_clean_friendly_text(body_pick["detail"])
    assert "COMError" in info_pick["technical"]

    monkeypatch.setattr(env_settings, "validate", lambda vals, **kw: ({"BANIDO_HOST_NAME": "Novo"}, {}))
    monkeypatch.setattr(env_settings, "changed_only", lambda clean, base: {"BANIDO_HOST_NAME": "Novo"})
    monkeypatch.setattr(
        first_run_mod,
        "upsert_env",
        lambda changes: (_ for _ in ()).throw(OSError("[Errno 30] Read-only file system")),
    )
    r_env = client.post("/api/env-settings", headers=H, json={"values": {"BANIDO_HOST_NAME": "Novo"}})
    assert r_env.status_code == 500
    body_env = r_env.json()
    info_env = _assert_error_shape(body_env)
    assert info_env["code"] == "falha_gravacao_arquivo"
    _assert_clean_friendly_text(body_env["detail"])
    assert "Read-only file system" in info_env["technical"]

    # 3. setup pick-folder + post_setup
    # Só o módulo do roteador enxerga "nt": trocar os.name global quebra o pathlib no Linux (Python 3.11).
    monkeypatch.setattr(setup_router, "os", SimpleNamespace(name="nt", path=os.path, environ=os.environ))
    monkeypatch.setattr(setup_router.security, "is_network_mode", lambda h: False)
    r_spick = client.post("/api/setup/pick-folder", headers=H)
    assert r_spick.status_code == 500
    body_spick = r_spick.json()
    info_spick = _assert_error_shape(body_spick)
    assert info_spick["code"] == "seletor_pastas"
    _assert_clean_friendly_text(body_spick["detail"])
    assert "COMError" in info_spick["technical"]

    monkeypatch.setattr(first_run_mod, "validate_folder", lambda p, **kw: (tmp_path, None))
    r_setup = client.post("/api/setup", headers=H, json={"obs_dir": str(tmp_path), "host_name": "Matheus"})
    assert r_setup.status_code == 500
    body_setup = r_setup.json()
    info_setup = _assert_error_shape(body_setup)
    assert info_setup["code"] == "falha_gravacao_arquivo"
    _assert_clean_friendly_text(body_setup["detail"])
    assert "Read-only file system" in info_setup["technical"]

    # 4. glossary
    monkeypatch.setattr(
        glossary_router,
        "save_glossary",
        lambda terms: (_ for _ in ()).throw(OSError("[Errno 28] No space left on device")),
    )
    r_gloss = client.post("/api/glossary", headers=H, json={"text": "Valorant"})
    assert r_gloss.status_code == 500
    body_gloss = r_gloss.json()
    info_gloss = _assert_error_shape(body_gloss)
    assert info_gloss["code"] == "sem_espaco_disco"
    _assert_clean_friendly_text(body_gloss["detail"])
    assert "No space left on device" in info_gloss["technical"]

    # 5. backup folder (400 com OSError sanitizado na origem em app/backup.py)
    def _boom_mkdir(self, *a, **k):
        raise PermissionError("[WinError 5] Access is denied")

    monkeypatch.setattr(Path, "mkdir", _boom_mkdir)
    r_bfolder = client.post("/api/backup/folder", headers=H, json={"folder": str(tmp_path / "sem_perm")})
    assert r_bfolder.status_code == 400
    body_bfolder = r_bfolder.json()
    info_bfolder = _assert_error_shape(body_bfolder)
    assert info_bfolder["code"] == "arquivo_em_uso"
    _assert_clean_friendly_text(body_bfolder["detail"])
    assert "WinError 5" in info_bfolder["technical"]
    assert backup_mod.BackupError is not None


def test_cut_batch_sanitiza_stderr_e_oserror_nos_itens_http_200(tmp_path, monkeypatch):
    import time

    cut_batch._JOBS.clear()
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *a, **k: None)

    def _fake_export(mkv, start, end, title, **kw):
        if title == "ffmpeg_err":
            return {
                "success": False,
                "error": "[matroska @ 0x1] Invalid data found when processing input\nConversion failed!",
            }
        raise OSError("[Errno 28] No space left on device")

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", _fake_export)
    jid = cut_batch.start_batch(
        1,
        tmp_path / "v.mkv",
        [
            {"start_sec": 0, "end_sec": 10, "title": "ffmpeg_err"},
            {"start_sec": 20, "end_sec": 30, "title": "disk_err"},
        ],
        {},
    )
    deadline = time.time() + 5
    job = cut_batch.get_job(jid)
    while job and job["state"] == "running" and time.time() < deadline:
        time.sleep(0.02)
        job = cut_batch.get_job(jid)
    assert job is not None and job["state"] == "done"

    item0, item1 = job["items"]
    assert item0["status"] == "error"
    _assert_clean_friendly_text(item0["error"])
    assert item0["error_info"]["code"] == "falha_ffmpeg"
    assert "Invalid data found when processing input" in item0["error_info"]["technical"]

    assert item1["status"] == "error"
    _assert_clean_friendly_text(item1["error"])
    assert item1["error_info"]["code"] == "sem_espaco_disco"
    assert "No space left on device" in item1["error_info"]["technical"]
    cut_batch._JOBS.clear()


def test_lossless_media_sanitiza_stderr_e_oserror_na_origem(tmp_path, monkeypatch):
    import app.lossless_media as lm

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"fake-mkv")

    # 1. export_lossless_highlight CalledProcessError com stderr cru
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "cortes")
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda *a, **k: {"audio_streams": 1, "duration": 60.0})

    def _boom_ffmpeg(*a, **k):
        raise subprocess.CalledProcessError(
            1,
            ["ffmpeg"],
            stderr=b"[matroska,webm @ 0x1] Invalid data found when processing input\nConversion failed!",
        )

    monkeypatch.setattr(lm, "run_silent", _boom_ffmpeg)
    res_cut = lm.export_lossless_highlight(mkv, 0.0, 10.0, "Corte", boost_discord=False)
    assert res_cut["success"] is False
    _assert_clean_friendly_text(res_cut["error"])
    assert res_cut["error_info"]["code"] == "falha_ffmpeg"
    assert "Invalid data found when processing input" in res_cut["error_info"]["technical"]

    # 2. embed_chapters_into_mkv com falha do mkvpropedit
    monkeypatch.setattr(lm, "find_mkvpropedit", lambda: "mkvpropedit")
    monkeypatch.setattr(lm, "get_audio_stream_count_and_duration", lambda *a, **k: (1, 60.0))
    monkeypatch.setattr(
        lm,
        "run_silent",
        lambda *a, **k: types.SimpleNamespace(returncode=2, stdout="", stderr="Error: The file could not be opened"),
    )
    res_ch = lm.embed_chapters_into_mkv(mkv, [{"timestamp": "00:00:00", "title": "Intro"}], [], mode="chapters")
    assert res_ch["success"] is False
    _assert_clean_friendly_text(res_ch["error"])
    assert res_ch["error_info"]["code"] == "falha_mkvpropedit"
    assert "The file could not be opened" in res_ch["error_info"]["technical"]

    # 3. rename_mkv_and_srt com PermissionError
    monkeypatch.setattr(
        lm,
        "safe_rename_windows",
        lambda *a, **k: (_ for _ in ()).throw(PermissionError("[WinError 32] being used by another process")),
    )
    res_ren = lm.rename_mkv_and_srt(mkv, "Novo Titulo")
    assert res_ren["success"] is False
    _assert_clean_friendly_text(res_ren["error"])
    assert res_ren["error_info"]["code"] == "arquivo_em_uso"
    assert "WinError 32" in res_ren["error_info"]["technical"]
