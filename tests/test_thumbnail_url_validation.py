"""Testes de regressão para validação de URLs de miniaturas e allowlist de chaves de IA."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.ai.parsing import parse_ai_json_response
from app.ai.youtube import ALLOWED_AI_KEYS, normalize_ai_data
from app.thumbnails import is_safe_thumbnail_url, sanitize_thumbnails

ROOT = Path(__file__).resolve().parent.parent
THUMBNAILS_JS = ROOT / "app" / "static" / "js" / "thumbnails.js"


def test_normalize_ai_data_and_parser_strip_unexpected_keys():
    payload = {
        "main_game": "Lethal Company",
        "other_games": ["REPO"],
        "session_summary": "Sessão caótica na lua.",
        "title_options": ["[Lethal Company] Deu tudo errado"],
        "chapters": [{"timestamp": "00:00:00", "title": "Início"}],
        "topics": [{"topic": "Monstro na porta", "timestamp": "00:01:00", "tags": ["susto"]}],
        "highlights": [{"start": 10, "end": 40, "score": 92, "title": "Grito geral", "reason": "Hype"}],
        "speaker_mapping": {"Voz_1": {"name": "João"}},
        "thumbnails": {
            "frames": [{"name": "marker.jpg", "url": "inert-scheme:boundary-marker", "time_label": "00:00:00"}],
            "texts": ["INJETADO"],
        },
        "extra_key": "nao-deveria-passar",
        "segments": [{"speaker": "Invasor", "text": "ignorado"}],
    }

    normalized = normalize_ai_data(payload, duration_sec=300.0)
    assert set(normalized.keys()) <= set(ALLOWED_AI_KEYS)
    assert "thumbnails" not in normalized
    assert "extra_key" not in normalized
    assert "segments" not in normalized
    assert normalized["main_game"] == "Lethal Company"
    assert normalized["session_summary"] == "Sessão caótica na lua."
    assert normalized["other_games"] == ["REPO"]
    assert normalized["title_options"] == ["Lethal Company - Deu tudo errado"]
    assert normalized["speaker_mapping"] == {"Voz_1": {"name": "João"}}
    assert normalized["youtube_tags_csv"]
    assert normalized["youtube_description"]

    parsed = parse_ai_json_response(json.dumps(payload), duration_sec=300.0)
    assert set(parsed.keys()) <= set(ALLOWED_AI_KEYS)
    assert "thumbnails" not in parsed
    assert "extra_key" not in parsed


@pytest.mark.parametrize(
    "url,expected",
    [
        ("/mosaics/1_thumb_1.jpg", True),
        ("/mosaics/42_thumb_5.jpg", True),
        ("inert-scheme:boundary-marker", False),
        ("javascript:alert(1)", False),
        ("data:text/html,<script>alert(1)</script>", False),
        ("https://example.com/mosaics/1_thumb_1.jpg", False),
        ("/mosaics/../secret.jpg", False),
        ("/mosaics/1_thumb_1.jpg?x=1", False),
        ("/mosaics/evil.html", False),
        ("/other/1_thumb_1.jpg", False),
        ("", False),
        (None, False),
        (123, False),
        (["/mosaics/1_thumb_1.jpg"], False),
    ],
)
def test_is_safe_thumbnail_url(url, expected):
    assert is_safe_thumbnail_url(url) is expected


def test_sanitize_thumbnails_handles_malformed_and_invalid_entries():
    assert sanitize_thumbnails(None) == {"frames": [], "texts": []}
    assert sanitize_thumbnails("invalido") == {"frames": [], "texts": []}
    assert sanitize_thumbnails({"frames": "nao-lista", "texts": 123}) == {"frames": [], "texts": []}

    raw = {
        "frames": [
            None,
            "string",
            {"name": "sem_url.jpg"},
            {"name": "null_url.jpg", "url": None},
            {"name": "num_url.jpg", "url": 999},
            {"name": "marker.jpg", "url": "inert-scheme:boundary-marker", "time_label": "00:00:00"},
            {"name": "xss.jpg", "url": "javascript:alert(1)", "time_label": "00:00:05"},
            {"name": "traversal.jpg", "url": "/mosaics/../etc/passwd", "time_label": "00:00:10"},
            {"name": "7_thumb_1.jpg", "url": "/mosaics/7_thumb_1.jpg", "time_label": "00:01:00"},
        ],
        "texts": ["CHAMADA BOA", None, 42, "OUTRA CHAMADA"],
    }
    clean = sanitize_thumbnails(raw)
    assert clean == {
        "frames": [{"name": "7_thumb_1.jpg", "url": "/mosaics/7_thumb_1.jpg", "time_label": "00:01:00"}],
        "texts": ["CHAMADA BOA", "OUTRA CHAMADA"],
    }


def _setup_video_db(tmp_path, monkeypatch, initial_ai_data):
    from app import database as db
    from app import main as m
    from app.routers import ai as rai

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "test.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(rai, "_ensure_not_busy", lambda *a, **k: None)
    db.init_db()

    conn = db.get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status, duration_sec, game_name) VALUES (?, ?, 'completed', 300.0, 'GTA V')",
        ("sessao.mkv", str(tmp_path / "sessao.mkv")),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos").fetchone()[0]
    conn.close()

    db.save_video_result(
        video_id=vid,
        game_name="GTA V",
        duration=300.0,
        mosaic_path="",
        srt_path="",
        ai_data=initial_ai_data,
    )
    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})
    return vid, client, db


def test_claude_import_discards_injected_thumbnails_and_does_not_persist(tmp_path, monkeypatch):
    vid, client, db = _setup_video_db(
        tmp_path,
        monkeypatch,
        {"main_game": "GTA V", "raw_transcript_prompt": "transcricao"},
    )

    injected = {
        "main_game": "GTA V",
        "session_summary": "Resumo da sessão.",
        "title_options": ["Corrida insana"],
        "chapters": [{"timestamp": "00:00:00", "title": "Início"}],
        "topics": [],
        "highlights": [{"start": 10, "end": 40, "score": 90, "title": "Momento", "reason": "Top"}],
        "thumbnails": {
            "frames": [{"name": "marker.jpg", "url": "inert-scheme:boundary-marker", "time_label": "00:00:00"}],
            "texts": ["INJETADO"],
        },
        "unexpected_server_key": "evil",
    }

    resp = client.post(f"/api/claude-import/{vid}", json={"claude_response": json.dumps(injected)})
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert "thumbnails" not in body["data"]
    assert "unexpected_server_key" not in body["data"]

    stored = db.get_video_by_id(vid)
    assert "thumbnails" not in stored["data"]
    assert "unexpected_server_key" not in stored["data"]

    detail = client.get(f"/api/video/{vid}")
    assert detail.status_code == 200
    assert "inert-scheme:boundary-marker" not in detail.text
    assert "thumbnails" not in detail.json()["data"]


def test_claude_import_preserves_existing_valid_server_thumbnails(tmp_path, monkeypatch):
    valid_thumbs = {
        "frames": [{"name": "1_thumb_1.jpg", "url": "/mosaics/1_thumb_1.jpg", "time_label": "00:01:20"}],
        "texts": ["DEU RUIM"],
    }
    vid, client, db = _setup_video_db(
        tmp_path,
        monkeypatch,
        {"main_game": "GTA V", "thumbnails": valid_thumbs},
    )

    payload = {
        "main_game": "GTA V",
        "session_summary": "Resumo atualizado.",
        "title_options": ["Novo título"],
        "chapters": [{"timestamp": "00:00:00", "title": "Início"}],
        "topics": [],
        "highlights": [],
        "thumbnails": {
            "frames": [{"name": "marker.jpg", "url": "inert-scheme:boundary-marker", "time_label": "00:00:00"}],
            "texts": [],
        },
    }

    resp = client.post(f"/api/claude-import/{vid}", json={"claude_response": json.dumps(payload)})
    assert resp.status_code == 200
    assert resp.json()["data"]["thumbnails"] == valid_thumbs

    stored = db.get_video_by_id(vid)
    assert stored["data"]["thumbnails"] == valid_thumbs


def test_read_endpoints_filter_invalid_stored_thumbnail_urls(tmp_path, monkeypatch):
    # Simula dados gravados diretamente no banco (ex.: após restaurar um backup não confiável).
    vid, client, _ = _setup_video_db(
        tmp_path,
        monkeypatch,
        {
            "main_game": "GTA V",
            "thumbnails": {
                "frames": [
                    {"name": "marker.jpg", "url": "inert-scheme:boundary-marker", "time_label": "00:00:00"},
                    {"name": "xss.jpg", "url": "javascript:alert(1)", "time_label": "00:00:01"},
                    {"name": "traversal.jpg", "url": "/mosaics/../secret.jpg", "time_label": "00:00:02"},
                    {"name": "missing.jpg"},
                    {"name": "1_thumb_2.jpg", "url": "/mosaics/1_thumb_2.jpg", "time_label": "00:02:00"},
                ],
                "texts": ["TEXTO OK"],
            },
        },
    )

    expected_thumbs = {
        "frames": [{"name": "1_thumb_2.jpg", "url": "/mosaics/1_thumb_2.jpg", "time_label": "00:02:00"}],
        "texts": ["TEXTO OK"],
    }

    r_thumbs = client.get(f"/api/thumbnails/{vid}")
    assert r_thumbs.status_code == 200
    assert r_thumbs.json() == expected_thumbs

    r_video = client.get(f"/api/video/{vid}")
    assert r_video.status_code == 200
    assert r_video.json()["data"]["thumbnails"] == expected_thumbs
    assert "inert-scheme:boundary-marker" not in r_video.text
    assert "javascript:alert(1)" not in r_video.text


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_frontend_render_thumbnails_rejects_unsafe_urls():
    script = r"""
const fs = require("fs");
const vm = require("vm");

function makeEl(tag) {
    return {
        tagName: tag.toUpperCase(),
        children: [],
        attrs: {},
        className: "",
        textContent: "",
        replaceChildren() { this.children = []; },
        append(...items) { this.children.push(...items); },
        appendChild(item) { this.children.push(item); return item; },
        addEventListener() {},
    };
}

const grid = makeEl("div");
const texts = makeEl("div");
const context = {
    Date,
    Array,
    String,
    Object,
    setTimeout() {},
    document: {
        getElementById(id) {
            if (id === "thumbnail-grid") return grid;
            if (id === "thumbnail-texts") return texts;
            return null;
        },
        createElement(tag) { return makeEl(tag); },
        addEventListener() {},
    },
};

const code = fs.readFileSync(process.argv[1], "utf8");
vm.runInNewContext(code, context);

// Entradas nulas ou malformadas não devem lançar erro
context.renderThumbnails(null);
context.renderThumbnails({});
context.renderThumbnails({ frames: [null, "bad", {}, { url: null }, { url: 123 }], texts: [null, 42] });
if (grid.children.length !== 0 || texts.children.length !== 0) {
    throw new Error("Esperava containers vazios para entradas malformadas");
}

// Mistura de URLs inválidas e uma URL segura em /mosaics/
context.renderThumbnails({
    frames: [
        { name: "marker.jpg", url: "inert-scheme:boundary-marker", time_label: "00:00:00" },
        { name: "xss.jpg", url: "javascript:alert(1)", time_label: "00:00:01" },
        { name: "data.jpg", url: "data:text/html,hi", time_label: "00:00:02" },
        { name: "http.jpg", url: "https://evil.example/a.jpg", time_label: "00:00:03" },
        { name: "trav.jpg", url: "/mosaics/../secret.jpg", time_label: "00:00:04" },
        { name: "dot.jpg", url: "/mosaics/.", time_label: "00:00:05" },
        { name: "7_thumb_2.jpg", url: "/mosaics/7_thumb_2.jpg", time_label: "00:02:15" },
    ],
    texts: ["CHAMADA SEGURA"],
});

if (grid.children.length !== 1) {
    throw new Error("Esperava exatamente 1 miniatura renderizada, obteve " + grid.children.length);
}
const fig = grid.children[0];
const img = fig.children[0];
const cap = fig.children[1];
const anchor = cap.children[1];
if (!img.src.startsWith("/mosaics/7_thumb_2.jpg?t=")) {
    throw new Error("img.src inesperado: " + img.src);
}
if (anchor.href !== "/mosaics/7_thumb_2.jpg") {
    throw new Error("a.href inesperado: " + anchor.href);
}
if (anchor.download !== "7_thumb_2.jpg") {
    throw new Error("a.download inesperado: " + anchor.download);
}
if (texts.children.length !== 1) {
    throw new Error("Esperava 1 texto renderizado");
}
"""
    res = subprocess.run(
        ["node", "-e", script, str(THUMBNAILS_JS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Falha no teste JS:\nstdout: {res.stdout}\nstderr: {res.stderr}"


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_frontend_thumbnail_state_and_video_switch_guards():
    videos_js = ROOT / "app" / "static" / "js" / "videos.js"
    assert "resetThumbnailState" in videos_js.read_text(encoding="utf-8")

    script = r"""
const assert = require("assert");
const fs = require("fs");
const vm = require("vm");

function makeEl(tag) {
    return {
        tagName: tag.toUpperCase(),
        children: [],
        attrs: {},
        className: "",
        textContent: "",
        value: "",
        disabled: false,
        replaceChildren() { this.children = []; },
        append(...items) { this.children.push(...items); },
        appendChild(item) { this.children.push(item); return item; },
        addEventListener() {},
        setAttribute(k, v) { this.attrs[k] = v; },
    };
}

function deferred() {
    let resolve;
    let reject;
    const promise = new Promise((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
}

function buildContext(apiImpl) {
    const grid = makeEl("div");
    const texts = makeEl("div");
    const status = makeEl("span");
    const btn = makeEl("button");
    const engine = makeEl("select");
    engine.value = "gemini";
    const model = makeEl("select");
    model.value = "gemini-2.5-flash";
    const toasts = [];
    const calls = [];

    const elements = {
        "thumbnail-grid": grid,
        "thumbnail-texts": texts,
        "thumbnail-status": status,
        "btn-suggest-thumbnails": btn,
        "select-engine": engine,
        "select-active-model": model,
    };

    const context = {
        Date,
        Array,
        String,
        Object,
        Promise,
        activeVideoId: 101,
        setTimeout() {},
        apiJson(url, opts) {
            calls.push({ url, opts });
            return apiImpl(url, opts);
        },
        formatApiError(e, fallback) {
            return (e && e.message) || fallback;
        },
        showToast(msg, opts) {
            toasts.push({ msg, opts });
        },
        document: {
            getElementById(id) { return elements[id] || null; },
            createElement(tag) { return makeEl(tag); },
            addEventListener() {},
        },
    };
    const code = fs.readFileSync(process.argv[1], "utf8");
    vm.runInNewContext(code, context);
    return { context, grid, texts, status, btn, toasts, calls };
}

(async () => {
    // 1. Resposta atrasada após troca de vídeo é descartada sem sobrescrever o vídeo atual
    {
        const reqA = deferred();
        const env = buildContext(() => reqA.promise);
        const pA = env.context.suggestThumbnails();
        assert.strictEqual(env.calls[0].url, "/api/thumbnails/101");
        assert.strictEqual(env.btn.disabled, true);
        assert.ok(env.status.textContent.includes("Escolhendo quadros"));

        // Simula troca de vídeo (selectVideo -> activeVideoId = 202 + resetThumbnailState + renderThumbnails de B)
        env.context.activeVideoId = 202;
        env.context.resetThumbnailState();
        assert.strictEqual(env.status.textContent, "");
        assert.strictEqual(env.btn.disabled, false);

        env.context.renderThumbnails({
            frames: [{ name: "202_thumb_1.jpg", url: "/mosaics/202_thumb_1.jpg", time_label: "00:00:10" }],
            texts: ["TEXTO B"],
        });
        assert.strictEqual(env.grid.children.length, 1);
        assert.strictEqual(env.texts.children.length, 1);

        // Resposta atrasada do vídeo 101 chega agora e deve ser ignorada
        reqA.resolve({
            frames: [{ name: "101_thumb_1.jpg", url: "/mosaics/101_thumb_1.jpg", time_label: "00:01:00" }],
            texts: ["TEXTO A"],
        });
        await pA;

        assert.strictEqual(env.grid.children.length, 1);
        assert.ok(env.grid.children[0].children[0].src.startsWith("/mosaics/202_thumb_1.jpg?t="));
        assert.strictEqual(env.status.textContent, "");
        assert.strictEqual(env.toasts.length, 0);
        assert.strictEqual(env.btn.disabled, false);
    }

    // 2. Erro atrasado após troca de vídeo é descartado sem alterar status nem disparar toast
    {
        const reqA = deferred();
        const env = buildContext(() => reqA.promise);
        const pA = env.context.suggestThumbnails();

        env.context.activeVideoId = 202;
        env.context.resetThumbnailState();

        reqA.reject(new Error("Falha antiga do vídeo 101"));
        await pA;

        assert.strictEqual(env.status.textContent, "");
        assert.strictEqual(env.toasts.length, 0);
        assert.strictEqual(env.btn.disabled, false);
    }

    // 3. resetThumbnailState() limpa tudo e reabilita botão; renderThumbnails() limpa status anterior
    {
        const env = buildContext(() => Promise.resolve({ frames: [], texts: [] }));
        env.context.renderThumbnails({
            frames: [{ name: "101_thumb_1.jpg", url: "/mosaics/101_thumb_1.jpg", time_label: "00:00:30" }],
            texts: ["CHAMADA ANTIGA"],
        });
        env.status.textContent = "Pronto.";
        env.btn.disabled = true;

        env.context.resetThumbnailState();
        assert.strictEqual(env.grid.children.length, 0);
        assert.strictEqual(env.texts.children.length, 0);
        assert.strictEqual(env.status.textContent, "");
        assert.strictEqual(env.btn.disabled, false);

        env.status.textContent = "Mensagem residual";
        env.context.renderThumbnails({ frames: [], texts: [] });
        assert.strictEqual(env.status.textContent, "");
    }

    // 4. Sem destravamento prematuro do botão quando uma segunda requisição está ativa em outro vídeo
    {
        const reqA = deferred();
        const reqB = deferred();
        const queue = [reqA, reqB];
        const env = buildContext(() => queue.shift().promise);

        const pA = env.context.suggestThumbnails();
        assert.strictEqual(env.calls[0].url, "/api/thumbnails/101");
        assert.strictEqual(env.btn.disabled, true);

        env.context.activeVideoId = 202;
        env.context.resetThumbnailState();
        assert.strictEqual(env.btn.disabled, false);

        const pB = env.context.suggestThumbnails();
        assert.strictEqual(env.calls[1].url, "/api/thumbnails/202");
        assert.strictEqual(env.btn.disabled, true);

        // Requisição antiga (101) termina primeiro: botão deve continuar travado para 202
        reqA.resolve({
            frames: [{ name: "101_thumb_1.jpg", url: "/mosaics/101_thumb_1.jpg", time_label: "00:00:05" }],
            texts: ["TEXTO A"],
        });
        await pA;
        assert.strictEqual(env.btn.disabled, true);
        assert.strictEqual(env.grid.children.length, 0);
        assert.ok(env.status.textContent.includes("Escolhendo quadros"));

        // Requisição atual (202) termina: renderiza 202 e libera botão
        reqB.resolve({
            frames: [{ name: "202_thumb_2.jpg", url: "/mosaics/202_thumb_2.jpg", time_label: "00:02:00" }],
            texts: ["TEXTO B"],
        });
        await pB;
        assert.strictEqual(env.btn.disabled, false);
        assert.strictEqual(env.grid.children.length, 1);
        assert.ok(env.grid.children[0].children[0].src.startsWith("/mosaics/202_thumb_2.jpg?t="));
        assert.strictEqual(env.status.textContent, "Pronto.");
    }

    // 5. DOM parcial sem #thumbnail-status ou #btn-suggest-thumbnails não lança exceção
    {
        const context = {
            Date,
            Array,
            String,
            Object,
            Promise,
            activeVideoId: 303,
            setTimeout() {},
            apiJson: () => Promise.resolve({ frames: [], texts: [] }),
            formatApiError: (_e, fb) => fb,
            showToast() {},
            document: {
                getElementById() { return null; },
                createElement(tag) { return makeEl(tag); },
                addEventListener() {},
            },
        };
        const code = fs.readFileSync(process.argv[1], "utf8");
        vm.runInNewContext(code, context);
        context.resetThumbnailState();
        context.renderThumbnails({ frames: [], texts: [] });
        await context.suggestThumbnails();
    }
})().catch((err) => {
    console.error(err);
    process.exit(1);
});
"""
    res = subprocess.run(
        ["node", "-e", script, str(THUMBNAILS_JS)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Falha no teste JS:\nstdout: {res.stdout}\nstderr: {res.stderr}"
