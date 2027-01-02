"""C1: prévia leve do trecho."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.clip_preview import (
    MAX_PREVIEW_SEC,
    WAVEFORM_MAX_BINS,
    WAVEFORM_MIN_BINS,
    build_preview_proxy,
    build_preview_waveform,
    clamp_waveform_bins,
    clamp_window,
)
from app.main import API_AUTH_TOKEN, app
from app.routers import media as media_router


def test_janela_respeita_limites():
    assert clamp_window(-5, 3) == (0.0, 3.0)
    s, e = clamp_window(10, 11)  # mínimo de 2 s
    assert (s, e) == (10.0, 12.0)
    s, e = clamp_window(0, 1000)  # máximo de 2 min
    assert e - s == MAX_PREVIEW_SEC
    s, e = clamp_window(95, 200, total_duration=100)  # não passa do fim do vídeo
    assert e <= 100 and e - s >= 2


def test_original_inexistente(tmp_path):
    assert build_preview_proxy(tmp_path / "x.mkv", 0, 5, tmp_path / "p.mp4") is False


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")
def test_gera_proxy_menor_sem_alterar_original(tmp_path):
    src = tmp_path / "src.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x480:rate=10:duration=10",
            "-f",
            "lavfi",
            "-i",
            "sine=duration=10",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
    )
    antes = src.read_bytes()
    out = tmp_path / "previews" / "p.mp4"
    assert build_preview_proxy(src, 2, 6, out)
    assert out.stat().st_size > 1000
    assert src.read_bytes() == antes
    assert not list(out.parent.glob("*.part.mp4"))


def _setup_preview_fixture(monkeypatch, tmp_path, *, build_real_mp4: bool = False, fps_rate: int = 60):
    src = tmp_path / "gravacao.mkv"
    if build_real_mp4 and shutil.which("ffmpeg"):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"testsrc=size=320x180:rate={fps_rate}:duration=4",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=4",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-c:a",
                "aac",
                str(src),
            ],
            check=True,
        )
    else:
        src.write_bytes(b"fake-mkv" * 512)

    temp_dir = tmp_path / "tmp_previews"
    monkeypatch.setattr(media_router, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(
        media_router,
        "get_video_by_id",
        lambda video_id, include_data=False: {
            "id": video_id,
            "file_path": str(src),
            "mtime": 1700000000,
            "duration_sec": 120.0,
        },
    )
    if not build_real_mp4:

        def _fake_proxy(_mkv, _s, _e, out_mp4: Path, **_opcoes) -> bool:
            out_mp4.parent.mkdir(parents=True, exist_ok=True)
            out_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"A" * 4096)
            return True

        monkeypatch.setattr(media_router, "build_preview_proxy", _fake_proxy)
    return src


def test_preview_clip_video_expoe_x_video_fps_e_suporta_range_206(monkeypatch, tmp_path):
    use_real_ffmpeg = bool(shutil.which("ffmpeg"))
    _setup_preview_fixture(monkeypatch, tmp_path, build_real_mp4=use_real_ffmpeg, fps_rate=60)
    if not use_real_ffmpeg:
        monkeypatch.setattr(media_router, "probe_video_format", lambda _p: {"width": 1920, "height": 1080, "fps": 60.0})

    client = TestClient(app)
    headers = {"X-Banido-Token": API_AUTH_TOKEN, "Range": "bytes=0-63"}
    res = client.get("/api/video/preview/1?start=0&end=4", headers=headers)
    assert res.status_code == 206
    assert res.headers.get("X-Video-Fps") == "60"
    assert res.headers.get("Accept-Ranges") == "bytes"
    assert res.headers.get("Content-Range", "").startswith("bytes 0-63/")
    assert len(res.content) == 64

    # Streaming via <video src="...&token=..."> deve funcionar sem cabeçalho customizado
    stream_res = client.get(
        f"/api/video/preview/1?start=0&end=4&token={API_AUTH_TOKEN}",
        headers={"Range": "bytes=0-0"},
    )
    assert stream_res.status_code == 206
    assert stream_res.headers.get("X-Video-Fps") == "60"
    assert len(stream_res.content) == 1

    # Sem token ou token inválido continua bloqueado com 403
    assert client.get("/api/video/preview/1?start=0&end=4").status_code == 403
    assert client.get("/api/video/preview/1?start=0&end=4&token=invalido").status_code == 403


def test_preview_clip_video_recorre_a_30fps_quando_ffprobe_retorna_vazio(monkeypatch, tmp_path):
    _setup_preview_fixture(monkeypatch, tmp_path, build_real_mp4=False)
    monkeypatch.setattr(media_router, "probe_video_format", lambda _p: {})

    client = TestClient(app)
    res = client.get(
        "/api/video/preview/7?start=5&end=15",
        headers={"X-Banido-Token": API_AUTH_TOKEN},
    )
    assert res.status_code == 200
    assert res.headers.get("X-Video-Fps") == "30"


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_clip_preview_js_atalhos_scrubber_fps_e_abort():
    repo_root = Path(__file__).resolve().parent.parent
    clip_preview_js = (repo_root / "app" / "static" / "js" / "clip_preview.js").read_text(encoding="utf-8")

    harness = """
const vm = require("vm");
const assert = require("assert");

class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.className = "";
        this.textContent = "";
        this.title = "";
        this.style = {};
        this.attrs = {};
        this.children = [];
        this.listeners = {};
        this.hidden = false;
        this.disabled = false;
        this.open = false;
        this.paused = true;
        this.currentTime = 0;
        this.duration = 20;
        this.playbackRate = 1;
        this.src = "";
        this.loadCalls = 0;
        this.playCalls = 0;
        this.pauseCalls = 0;
        this.removed = false;
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k] ?? null; }
    removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
    append(...nodes) {
        for (const n of nodes) {
            if (typeof n !== "string") this.children.push(n);
        }
    }
    appendChild(n) { this.children.push(n); return n; }
    prepend(n) { this.children.unshift(n); return n; }
    replaceChildren(...nodes) { this.children = [...nodes]; }
    contains(node) {
        if (node === this) return true;
        return this.children.some(c => typeof c.contains === "function" && c.contains(node));
    }
    remove() { this.removed = true; }
    addEventListener(type, fn) {
        (this.listeners[type] ||= []).push(fn);
    }
    dispatch(type, evt = {}) {
        const event = {
            preventDefault() { this.defaultPrevented = true; },
            stopPropagation() { this.stopped = true; },
            target: this,
            ...evt,
        };
        for (const fn of (this.listeners[type] || [])) fn(event);
        return event;
    }
    getBoundingClientRect() { return { left: 100, width: 200, top: 0, height: 40 }; }
    play() { this.paused = false; this.playCalls += 1; return Promise.resolve(); }
    pause() { this.paused = true; this.pauseCalls += 1; }
    load() { this.loadCalls += 1; }
}

function findAll(node, pred, out = []) {
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}

const body = new FakeElement("body");
const windowListeners = {};
const fetchCalls = [];
let pendingResolvers = [];

const sandbox = {
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Promise,
    AbortController,
    encodeURIComponent,
    URLSearchParams,
    setInterval,
    clearInterval,
    BANIDO_API_TOKEN: "tok-secret",
    activeSegments: [
        { start: 3, end: 7, speaker: "", text: "" },
        { start: 12, end: 15, speaker: "Matheus", text: "Boa jogada!" },
        { start: 40, end: 42, speaker: "Amigo", text: "Fora da janela" },
    ],
    formatSecondsToHHMMSS(s) {
        const total = Math.max(0, Math.floor(s));
        const h = String(Math.floor(total / 3600)).padStart(2, "0");
        const m = String(Math.floor((total % 3600) / 60)).padStart(2, "0");
        const sec = String(total % 60).padStart(2, "0");
        return `${h}:${m}:${sec}`;
    },
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; d.dispatch("close"); },
    document: {
        body,
        createElement: (tag) => new FakeElement(tag),
    },
    window: {
        addEventListener(t, fn) { (windowListeners[t] ||= []).push(fn); },
        removeEventListener(t, fn) {
            windowListeners[t] = (windowListeners[t] || []).filter(x => x !== fn);
        },
        dispatch(t, evt) { for (const fn of [...(windowListeners[t] || [])]) fn(evt); },
    },
    fetch(url, opts = {}) {
        const rec = { url, opts, aborted: false };
        fetchCalls.push(rec);
        if (opts.signal) {
            opts.signal.addEventListener("abort", () => { rec.aborted = true; });
        }
        return new Promise((resolve, reject) => {
            pendingResolvers.push({ resolve, reject, rec });
        });
    },
};

vm.runInNewContext(CLIP_PREVIEW_SRC, sandbox);

(async () => {
    let applied = null;
    sandbox.openClipPreview({
        videoId: 42,
        title: "Clutch 1v4",
        startSec: 10,
        endSec: 20,
        totalDurationSec: 120,
        fps: 60,
        onApply: (s, e) => { applied = [s, e]; },
    });

    const dialog = body.children[0];
    const video = findAll(dialog, el => el.tagName === "VIDEO")[0];
    const timeline = findAll(dialog, el => el.className.includes("clip-preview-timeline"))[0];
    const shortcutsBar = findAll(dialog, el => el.className.includes("clip-preview-shortcuts"))[0];
    const rangeLabel = findAll(dialog, el => el.className.includes("clip-preview-range"))[0];
    const fpsBadge = findAll(dialog, el => el.className.includes("clip-preview-fps-badge"))[0];
    const speechReadout = findAll(dialog, el => el.className.includes("clip-preview-speech-readout"))[0];
    const speechButtons = findAll(dialog, el => el.className.split(/\s+/).includes("clip-preview-speech"));
    const startHandle = findAll(dialog, el => el.className.includes("is-start"))[0];
    const endHandle = findAll(dialog, el => el.className.includes("is-end"))[0];
    const buttons = findAll(dialog, el => el.tagName === "BUTTON");
    const btnClose = buttons.find(b => b.textContent === "Fechar");
    const btnStartPlusFrame = buttons.filter(b => b.textContent === "+1 quadro")[0];
    const btnTestStart = buttons.find(b => b.textContent.includes("Testar o início"));
    const btnApply = buttons.find(b => b.textContent === "Usar estes tempos");

    assert.strictEqual(timeline.getAttribute("tabindex"), "0");
    assert.ok((shortcutsBar.getAttribute("aria-label") || "").includes("vídeo ou na linha do tempo"));
    assert.strictEqual(fpsBadge.textContent, "60 fps");
    assert.ok(speechReadout, "área de leitura da fala deve existir");
    assert.strictEqual(speechReadout.getAttribute("aria-live"), "polite");
    assert.strictEqual(speechReadout.textContent, "");
    assert.strictEqual(speechButtons.length, 2);
    assert.strictEqual(speechButtons[0].tagName, "BUTTON");
    assert.strictEqual(speechButtons[0].type, "button");
    assert.strictEqual(speechButtons[0].getAttribute("aria-label"), "00:00:03 [Discord]");
    assert.strictEqual(speechButtons[1].tagName, "BUTTON");
    assert.strictEqual(speechButtons[1].type, "button");
    assert.strictEqual(speechButtons[1].getAttribute("aria-label"), "00:00:12 [Matheus] Boa jogada!");
    assert.strictEqual(speechButtons[1].title, "00:00:12 [Matheus] Boa jogada!");

    // Focus and mouseenter update the live readout
    speechButtons[1].dispatch("focus");
    assert.strictEqual(speechReadout.textContent, "00:00:12 [Matheus] Boa jogada!");
    speechButtons[0].dispatch("mouseenter");
    assert.strictEqual(speechReadout.textContent, "00:00:03 [Discord]");

    // Pointerdown on a speech button must not trigger timeline seek drag
    video.currentTime = 9;
    const speechPointerEvt = timeline.dispatch("pointerdown", {
        button: 0,
        pointerId: 9,
        clientX: 250,
        target: speechButtons[1],
    });
    assert.strictEqual(speechPointerEvt.defaultPrevented, undefined);
    assert.strictEqual(video.currentTime, 9);

    // Click on speech button jumps video to segment start (windowStart=5 -> 12-5=7) and resets shuttle
    video.playbackRate = 2;
    speechButtons[1].dispatch("click");
    assert.strictEqual(video.playbackRate, 1);
    assert.strictEqual(video.currentTime, 7);

    // Segment starting before windowStart (3 < 5) clamps currentTime to 0
    speechButtons[0].dispatch("click");
    assert.strictEqual(video.currentTime, 0);

    assert.strictEqual(fetchCalls.length, 1);
    assert.strictEqual(fetchCalls[0].opts.headers.Range, "bytes=0-0");

    // Resolve first readiness fetch with 59.94 fps
    pendingResolvers.shift().resolve({
        ok: true,
        status: 206,
        headers: { get: (k) => (k === "X-Video-Fps" ? "59.94" : null) },
        body: { cancel: () => Promise.resolve() },
    });
    await new Promise(r => setImmediate(r));

    assert.strictEqual(fpsBadge.textContent, "59.94 fps");
    assert.strictEqual(speechReadout.textContent, "");
    assert.ok(video.src.includes("/api/video/preview/42?start=5.00&end=25.00"));
    assert.ok(video.src.includes("token=tok-secret"));

    // +1 quadro steps by 1 / 59.94
    btnStartPlusFrame.dispatch("click");
    // Keyboard shortcuts on video: ArrowRight steps 1 frame, Shift+ArrowRight steps 1s
    video.currentTime = 5;
    dialog.dispatch("keydown", { key: "ArrowRight", target: video });
    assert.ok(Math.abs(video.currentTime - (5 + 1 / 59.94)) < 1e-4);

    dialog.dispatch("keydown", { key: "ArrowRight", shiftKey: true, target: video });
    assert.ok(Math.abs(video.currentTime - (6 + 1 / 59.94)) < 1e-4);

    // Shuttle L increases playbackRate, K resets playbackRate to 1 and pauses, J steps backward
    dialog.dispatch("keydown", { key: "l", target: video });
    dialog.dispatch("keydown", { key: "l", target: video });
    assert.strictEqual(video.playbackRate, 1.5);
    dialog.dispatch("keydown", { key: "k", target: video });
    assert.strictEqual(video.playbackRate, 1);
    assert.strictEqual(video.paused, true);

    const beforeReverse = video.currentTime;
    dialog.dispatch("keydown", { key: "j", target: video });
    assert.ok(video.currentTime < beforeReverse);
    dialog.dispatch("keydown", { key: "k", target: video });
    assert.strictEqual(video.paused, true);

    // Space toggles play/pause and resets playbackRate when focused on video
    const spaceOnVideo1 = dialog.dispatch("keydown", { code: "Space", key: " ", target: video });
    assert.strictEqual(spaceOnVideo1.defaultPrevented, true);
    assert.strictEqual(video.paused, false);
    const spaceOnVideo2 = dialog.dispatch("keydown", { code: "Space", key: " ", target: video });
    assert.strictEqual(spaceOnVideo2.defaultPrevented, true);
    assert.strictEqual(video.paused, true);

    // Shortcuts ignored inside text inputs
    const fakeInput = new FakeElement("input");
    const keyOnInput = dialog.dispatch("keydown", { key: "i", target: fakeInput });
    assert.strictEqual(Boolean(keyOnInput.defaultPrevented), false);
    assert.strictEqual(video.paused, true);

    // Space and character shortcuts must NOT hijack buttons or the dialog container
    video.currentTime = 8; // windowStart=5 -> abs=13 (would change startSec if handled)
    for (const nonPlayerTarget of [btnApply, btnClose, dialog]) {
        const rangeBefore = rangeLabel.textContent;
        const pausedBefore = video.paused;
        const spaceEvt = dialog.dispatch("keydown", { code: "Space", key: " ", target: nonPlayerTarget });
        assert.strictEqual(Boolean(spaceEvt.defaultPrevented), false);
        assert.strictEqual(video.paused, pausedBefore);
        assert.strictEqual(rangeLabel.textContent, rangeBefore);

        const markEvt = dialog.dispatch("keydown", { key: "i", target: nonPlayerTarget });
        assert.strictEqual(Boolean(markEvt.defaultPrevented), false);
        assert.strictEqual(video.paused, pausedBefore);
        assert.strictEqual(rangeLabel.textContent, rangeBefore);
    }

    // I and O keys mark start/end when focused on video
    video.currentTime = 7; // windowStart=5 -> abs=12
    dialog.dispatch("keydown", { key: "i", target: video });
    video.currentTime = 11; // abs=16
    dialog.dispatch("keydown", { key: "o", target: video });
    assert.strictEqual(startHandle.getAttribute("aria-valuenow"), "12");
    assert.strictEqual(endHandle.getAttribute("aria-valuenow"), "16");

    // Timeline and its handles continue accepting Space and ArrowLeft/ArrowRight
    const spaceOnTimeline = dialog.dispatch("keydown", { code: "Space", key: " ", target: timeline });
    assert.strictEqual(spaceOnTimeline.defaultPrevented, true);
    assert.strictEqual(video.paused, false);
    dialog.dispatch("keydown", { code: "Space", key: " ", target: timeline });
    assert.strictEqual(video.paused, true);

    dialog.dispatch("keydown", { key: "ArrowRight", shiftKey: true, target: startHandle });
    assert.strictEqual(startHandle.getAttribute("aria-valuenow"), "13");
    dialog.dispatch("keydown", { key: "ArrowLeft", shiftKey: true, target: startHandle });
    assert.strictEqual(startHandle.getAttribute("aria-valuenow"), "12");
    const spaceOnStartHandle = dialog.dispatch("keydown", { code: "Space", key: " ", target: startHandle });
    assert.strictEqual(spaceOnStartHandle.defaultPrevented, true);
    assert.strictEqual(video.paused, false);

    dialog.dispatch("keydown", { key: "ArrowRight", shiftKey: true, target: endHandle });
    assert.strictEqual(endHandle.getAttribute("aria-valuenow"), "17");
    dialog.dispatch("keydown", { key: "ArrowLeft", shiftKey: true, target: endHandle });
    assert.strictEqual(endHandle.getAttribute("aria-valuenow"), "16");
    const spaceOnEndHandle = dialog.dispatch("keydown", { code: "Space", key: " ", target: endHandle });
    assert.strictEqual(spaceOnEndHandle.defaultPrevented, true);
    assert.strictEqual(video.paused, true);

    // Drag startHandle past endHandle: clamped to endSec - 1 (min 1s duration)
    startHandle.dispatch("pointerdown", { button: 0, pointerId: 1, clientX: 295 });
    sandbox.window.dispatch("pointerup", { pointerId: 1 });
    // Drag endHandle before startHandle: clamped to startSec + 1
    endHandle.dispatch("pointerdown", { button: 0, pointerId: 2, clientX: 105 });
    sandbox.window.dispatch("pointerup", { pointerId: 2 });

    // Trigger new preview fetch and close dialog while in-flight -> must abort and clear video.src
    btnTestStart.dispatch("click");
    assert.strictEqual(fetchCalls.length, 2);
    const inFlight = fetchCalls[1];

    btnApply.dispatch("click");
    assert.ok(applied !== null);
    assert.ok(applied[1] - applied[0] >= 1 - 1e-6, "duração mínima de 1s deve ser preservada");
    assert.strictEqual(inFlight.aborted, true);
    assert.strictEqual(video.src, "");
    assert.ok(video.loadCalls >= 1);
    console.log(JSON.stringify({ ok: true, applied }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    script = f"const CLIP_PREVIEW_SRC = {json.dumps(clip_preview_js)};\n{harness}"
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    assert '"ok":true' in res.stdout


def test_waveform_bins_limites():
    assert clamp_waveform_bins(5) == WAVEFORM_MIN_BINS
    assert clamp_waveform_bins(5000) == WAVEFORM_MAX_BINS
    assert clamp_waveform_bins(180) == 180


def test_waveform_original_inexistente(tmp_path):
    assert build_preview_waveform(tmp_path / "nao_existe.mkv", 0, 5, tmp_path / "w.json") is None


def test_gera_waveform_com_ffmpeg_ou_mock_sem_alterar_original(monkeypatch, tmp_path):
    src = tmp_path / "src_audio.mkv"
    out_json = tmp_path / "previews" / "wave.json"
    if shutil.which("ffmpeg"):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=160x90:rate=10:duration=4",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=4",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-c:a",
                "aac",
                str(src),
            ],
            check=True,
        )
    else:
        src.write_bytes(b"fake-mkv-audio")
        pcm = (b"\x00\x20" * 400) + (b"\x00\x60" * 400)
        monkeypatch.setattr(
            "app.clip_preview.run_silent",
            lambda *_a, **_kw: subprocess.CompletedProcess(["ffmpeg"], 0, stdout=pcm, stderr=b""),
        )

    antes = src.read_bytes()
    payload = build_preview_waveform(src, 0.0, 4.0, out_json, bins=64)
    assert payload is not None
    assert payload["has_audio"] is True
    assert len(payload["peaks"]) == 64
    assert all(0.0 <= p <= 1.0 for p in payload["peaks"])
    assert max(payload["peaks"]) == 1.0
    assert out_json.exists()
    assert not list(out_json.parent.glob("*.part.json"))
    assert src.read_bytes() == antes


def test_gera_waveform_video_sem_audio_retorna_has_audio_false(monkeypatch, tmp_path):
    src = tmp_path / "mudo.mkv"
    out_json = tmp_path / "previews" / "wave_mudo.json"
    if shutil.which("ffmpeg"):
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=160x90:rate=10:duration=3",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                str(src),
            ],
            check=True,
        )
    else:
        src.write_bytes(b"fake-mkv-mute")
        monkeypatch.setattr(
            "app.clip_preview.run_silent",
            lambda *_a, **_kw: subprocess.CompletedProcess(
                ["ffmpeg"], 1, stdout=b"", stderr=b"Output file does not contain any stream"
            ),
        )

    payload = build_preview_waveform(src, 0.0, 3.0, out_json, bins=48)
    assert payload is not None
    assert payload["has_audio"] is False
    assert payload["peaks"] == []
    assert out_json.exists()


def test_rota_waveform_cache_auth_e_validacao(monkeypatch, tmp_path):
    src = _setup_preview_fixture(monkeypatch, tmp_path, build_real_mp4=False)
    calls = {"count": 0}

    def _fake_waveform(_mkv, s, e, out_json: Path, bins: int = 240):
        calls["count"] += 1
        data = {
            "start": round(s, 3),
            "end": round(e, 3),
            "bins": bins,
            "peaks": [0.1, 0.5, 1.0, 0.25],
            "has_audio": True,
        }
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(data), encoding="utf-8")
        return data

    monkeypatch.setattr(media_router, "build_preview_waveform", _fake_waveform)
    client = TestClient(app)
    headers = {"X-Banido-Token": API_AUTH_TOKEN}

    # Sem token -> 403
    assert client.get("/api/video/waveform/1?start=0&end=10").status_code == 403
    # Tempos inválidos -> 400
    assert client.get("/api/video/waveform/1?start=nan&end=10", headers=headers).status_code == 400
    assert client.get("/api/video/waveform/1?start=0&end=inf", headers=headers).status_code == 400

    # Primeira chamada gera e grava cache em TEMP_DIR/previews
    res1 = client.get("/api/video/waveform/1?start=5&end=15&bins=120", headers=headers)
    assert res1.status_code == 200
    body1 = res1.json()
    assert body1["has_audio"] is True
    assert body1["peaks"] == [0.1, 0.5, 1.0, 0.25]
    assert calls["count"] == 1
    cache_files = list((media_router.TEMP_DIR / "previews").glob("wave_v1_*.json"))
    assert len(cache_files) == 1

    # Segunda chamada com mesma janela reutiliza cache sem chamar build_preview_waveform de novo
    res2 = client.get("/api/video/waveform/1?start=5&end=15&bins=120", headers=headers)
    assert res2.status_code == 200
    assert res2.json() == body1
    assert calls["count"] == 1

    # Vídeo sem áudio devolve has_audio: false sem erro
    def _fake_mute_waveform(_mkv, s, e, out_json: Path, bins: int = 240):
        data = {"start": round(s, 3), "end": round(e, 3), "bins": bins, "peaks": [], "has_audio": False}
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(data), encoding="utf-8")
        return data

    monkeypatch.setattr(media_router, "build_preview_waveform", _fake_mute_waveform)
    res_mute = client.get("/api/video/waveform/1?start=20&end=30&bins=64", headers=headers)
    assert res_mute.status_code == 200
    assert res_mute.json()["has_audio"] is False
    assert res_mute.json()["peaks"] == []
    assert src.exists()


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_clip_preview_js_waveform_canvas_abort_e_resize():
    repo_root = Path(__file__).resolve().parent.parent
    clip_preview_js = (repo_root / "app" / "static" / "js" / "clip_preview.js").read_text(encoding="utf-8")

    harness = """
const vm = require("vm");
const assert = require("assert");

class FakeCanvasContext2D {
    constructor() {
        this.fillStyle = "";
        this.clearCalls = 0;
        this.rects = [];
    }
    clearRect() { this.clearCalls += 1; this.rects = []; }
    fillRect(x, y, w, h) { this.rects.push({ x, y, w, h, fillStyle: this.fillStyle }); }
}

class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.className = "";
        this.textContent = "";
        this.title = "";
        this.style = {};
        this.attrs = {};
        this.children = [];
        this.listeners = {};
        this.hidden = false;
        this.disabled = false;
        this.open = false;
        this.paused = true;
        this.currentTime = 0;
        this.duration = 20;
        this.playbackRate = 1;
        this.src = "";
        this.width = 0;
        this.height = 0;
        this._ctx2d = this.tagName === "CANVAS" ? new FakeCanvasContext2D() : null;
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k] ?? null; }
    removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
    append(...nodes) { for (const n of nodes) { if (typeof n !== "string") this.children.push(n); } }
    appendChild(n) { this.children.push(n); return n; }
    prepend(n) { this.children.unshift(n); return n; }
    replaceChildren(...nodes) { this.children = [...nodes]; }
    contains(node) {
        if (node === this) return true;
        return this.children.some(c => typeof c.contains === "function" && c.contains(node));
    }
    remove() { this.removed = true; }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    dispatch(type, evt = {}) {
        const event = { preventDefault() {}, stopPropagation() {}, target: this, ...evt };
        for (const fn of (this.listeners[type] || [])) fn(event);
        return event;
    }
    getBoundingClientRect() {
        if (this.tagName === "CANVAS") return { left: 0, top: 4, width: 300, height: 40 };
        return { left: 100, width: 300, top: 0, height: 58 };
    }
    getContext(kind) { return kind === "2d" ? this._ctx2d : null; }
    play() { this.paused = false; return Promise.resolve(); }
    pause() { this.paused = true; }
    load() {}
}

function findAll(node, pred, out = []) {
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}

const body = new FakeElement("body");
const windowListeners = {};
const waveformCalls = [];
let waveformResolvers = [];
let currentThemeColor = "rgb(141, 149, 160)";

const sandbox = {
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Promise,
    AbortController,
    encodeURIComponent,
    URLSearchParams,
    setInterval,
    clearInterval,
    BANIDO_API_TOKEN: "tok-secret",
    activeSegments: [{ start: 12, end: 15, speaker: "Matheus", text: "Risada" }],
    formatSecondsToHHMMSS(s) {
        const total = Math.max(0, Math.floor(s));
        return `00:00:${String(total % 60).padStart(2, "0")}`;
    },
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; d.dispatch("close"); },
    getComputedStyle() { return { color: currentThemeColor }; },
    document: {
        body,
        documentElement: new FakeElement("html"),
        createElement: (tag) => new FakeElement(tag),
    },
    window: {
        devicePixelRatio: 1,
        addEventListener(t, fn) { (windowListeners[t] ||= []).push(fn); },
        removeEventListener(t, fn) {
            windowListeners[t] = (windowListeners[t] || []).filter(x => x !== fn);
        },
        dispatch(t, evt = {}) { for (const fn of [...(windowListeners[t] || [])]) fn(evt); },
    },
    fetch() {
        return Promise.resolve({
            ok: true,
            status: 206,
            headers: { get: () => "30" },
            body: { cancel: () => Promise.resolve() },
        });
    },
    apiJson(url, opts = {}) {
        const rec = { url, opts, aborted: false };
        waveformCalls.push(rec);
        if (opts.signal) {
            opts.signal.addEventListener("abort", () => { rec.aborted = true; });
        }
        return new Promise((resolve, reject) => {
            waveformResolvers.push({ resolve, reject, rec });
        });
    },
};

vm.runInNewContext(CLIP_PREVIEW_SRC, sandbox);

(async () => {
    sandbox.openClipPreview({
        videoId: 42,
        title: "Risada no chefe final",
        startSec: 10,
        endSec: 20,
        totalDurationSec: 120,
        fps: 60,
    });

    const dialog = body.children[0];
    const timeline = findAll(dialog, el => el.className.includes("clip-preview-timeline"))[0];
    const canvas = findAll(timeline, el => el.tagName === "CANVAS")[0];
    assert.ok(canvas, "canvas da forma de onda deve existir");
    assert.strictEqual(canvas.className, "clip-preview-waveform");
    assert.strictEqual(canvas.getAttribute("aria-hidden"), "true");

    // Verifica ordem de camadas: speechLayer < waveformCanvas < selectionBand < handles < playhead
    const childClasses = timeline.children.map(c => c.className);
    assert.ok(childClasses.indexOf("clip-preview-speech-layer") < childClasses.indexOf("clip-preview-waveform"));
    assert.ok(childClasses.indexOf("clip-preview-waveform") < childClasses.indexOf("clip-preview-selection"));
    assert.ok(childClasses.indexOf("clip-preview-selection") < childClasses.indexOf("clip-preview-playhead"));

    assert.strictEqual(waveformCalls.length, 1);
    assert.ok(waveformCalls[0].url.includes("/api/video/waveform/42?start=5.00&end=25.00&bins=240"));
    assert.ok(waveformCalls[0].opts.signal, "requisição de waveform deve enviar AbortSignal");

    // Resolve forma de onda com picos -> desenha no canvas com a cor do tema ativo
    waveformResolvers.shift().resolve({ has_audio: true, peaks: [0.2, 0.8, 1.0, 0.4] });
    await new Promise(r => setImmediate(r));
    assert.strictEqual(canvas.hidden, false);
    assert.strictEqual(canvas._ctx2d.rects.length, 4);
    assert.strictEqual(canvas._ctx2d.rects[0].fillStyle, "rgb(141, 149, 160)");

    // Resize redesenha com a nova cor computada do tema
    currentThemeColor = "rgb(107, 114, 125)";
    const clearsBefore = canvas._ctx2d.clearCalls;
    sandbox.window.dispatch("resize");
    assert.ok(canvas._ctx2d.clearCalls > clearsBefore);
    assert.strictEqual(canvas._ctx2d.rects[0].fillStyle, "rgb(107, 114, 125)");

    // Trocar de janela dispara nova requisição e cancela a anterior se pendente
    const btnTestStart = findAll(dialog, el => el.tagName === "BUTTON" && el.textContent.includes("Testar o início"))[0];
    const btnTestEnd = findAll(dialog, el => el.tagName === "BUTTON" && el.textContent.includes("Testar o fim"))[0];
    btnTestStart.dispatch("click");
    assert.strictEqual(waveformCalls.length, 2);
    const req2 = waveformCalls[1];
    const resolver2 = waveformResolvers.shift();

    btnTestEnd.dispatch("click");
    assert.strictEqual(waveformCalls.length, 3);
    assert.strictEqual(req2.aborted, true, "requisição antiga deve ser abortada ao trocar de janela");

    // Resposta atrasada da requisição antiga (loadSeq obsoleto) é ignorada
    resolver2.resolve({ has_audio: true, peaks: [0.9, 0.9] });
    await new Promise(r => setImmediate(r));
    assert.strictEqual(canvas.hidden, true);

    // Resposta has_audio: false mantém canvas oculto sem quebrar blocos de fala
    waveformResolvers.shift().resolve({ has_audio: false, peaks: [] });
    await new Promise(r => setImmediate(r));
    assert.strictEqual(canvas.hidden, true);

    // Fechar o modal limpa ouvintes de resize
    sandbox.closeDialog(dialog);
    assert.strictEqual((windowListeners.resize || []).length, 0);
    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    script = f"const CLIP_PREVIEW_SRC = {json.dumps(clip_preview_js)};\n{harness}"
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node waveform test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    assert '"ok":true' in res.stdout


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_clip_preview_js_captura_quadro_atalho_c_e_selo_manual():
    repo_root = Path(__file__).resolve().parent.parent
    clip_preview_js = (repo_root / "app" / "static" / "js" / "clip_preview.js").read_text(encoding="utf-8")
    thumbnails_js = (repo_root / "app" / "static" / "js" / "thumbnails.js").read_text(encoding="utf-8")

    harness = """
const vm = require("vm");
const assert = require("assert");

class FakeClassList {
    constructor(el) { this.el = el; this.set = new Set(); }
    add(...cls) { cls.forEach(c => this.set.add(c)); }
    remove(...cls) { cls.forEach(c => this.set.delete(c)); }
    contains(c) { return this.set.has(c); }
}

class FakeElement {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.className = "";
        this.classList = new FakeClassList(this);
        this.textContent = "";
        this.title = "";
        this.style = {};
        this.attrs = {};
        this.children = [];
        this.textParts = [];
        this.listeners = {};
        this.hidden = false;
        this.disabled = false;
        this.open = false;
        this.paused = true;
        this.currentTime = 0;
        this.duration = 20;
        this.playbackRate = 1;
        this.src = "";
    }
    setAttribute(k, v) { this.attrs[k] = String(v); }
    getAttribute(k) { return this.attrs[k] ?? null; }
    removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
    append(...nodes) {
        for (const n of nodes) {
            if (typeof n === "string") this.textParts.push(n);
            else this.children.push(n);
        }
    }
    appendChild(n) { this.children.push(n); return n; }
    prepend(n) { this.children.unshift(n); return n; }
    replaceChildren(...nodes) { this.children = [...nodes]; this.textParts = []; }
    contains(node) {
        if (node === this) return true;
        return this.children.some(c => typeof c.contains === "function" && c.contains(node));
    }
    remove() { this.removed = true; }
    addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
    dispatch(type, evt = {}) {
        const event = {
            preventDefault() { this.defaultPrevented = true; },
            stopPropagation() { this.stopped = true; },
            target: this,
            ...evt,
        };
        for (const fn of (this.listeners[type] || [])) fn(event);
        return event;
    }
    getBoundingClientRect() { return { left: 0, width: 200, top: 0, height: 40 }; }
    play() { this.paused = false; return Promise.resolve(); }
    pause() { this.paused = true; }
    load() {}
}

function findAll(node, pred, out = []) {
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}

const body = new FakeElement("body");
const thumbGrid = new FakeElement("div");
const thumbTexts = new FakeElement("div");
const apiCalls = [];
const toasts = [];
const renderCalls = [];
let pendingPreview = [];
let pendingApi = [];

const sandbox = {
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Promise,
    Date,
    AbortController,
    encodeURIComponent,
    URLSearchParams,
    setInterval,
    clearInterval,
    BANIDO_API_TOKEN: "tok-secret",
    activeVideoId: 42,
    activeSegments: [],
    formatSecondsToHHMMSS(s) {
        const total = Math.max(0, Math.round(s));
        const h = String(Math.floor(total / 3600)).padStart(2, "0");
        const m = String(Math.floor((total % 3600) / 60)).padStart(2, "0");
        const sec = String(total % 60).padStart(2, "0");
        return `${h}:${m}:${sec}`;
    },
    formatApiError(e, fallback) { return (e && e.message) || fallback; },
    showToast(msg, opts) { toasts.push({ msg, opts }); },
    apiJson(url, opts) {
        // A forma de onda (#333) também usa apiJson; não conta como captura.
        if (url.includes("/waveform/")) return Promise.resolve({});
        apiCalls.push({ url, opts });
        return new Promise((resolve, reject) => {
            pendingApi.push({ resolve, reject });
        });
    },
    openDialogModal(d) { d.open = true; },
    closeDialog(d) { d.open = false; d.dispatch("close"); },
    document: {
        body,
        createElement: (tag) => new FakeElement(tag),
        getElementById: (id) => (id === "thumbnail-grid" ? thumbGrid : id === "thumbnail-texts" ? thumbTexts : null),
        addEventListener() {},
    },
    window: { addEventListener() {}, removeEventListener() {} },
    fetch() {
        return new Promise((resolve, reject) => {
            pendingPreview.push({ resolve, reject });
        });
    },
};

vm.runInNewContext(THUMBNAILS_SRC, sandbox);
const realRenderThumbnails = sandbox.renderThumbnails;
sandbox.renderThumbnails = (payload) => {
    renderCalls.push(payload);
    return realRenderThumbnails(payload);
};
vm.runInNewContext(CLIP_PREVIEW_SRC, sandbox);

(async () => {
    sandbox.openClipPreview({
        videoId: 42,
        title: "Clutch no último segundo",
        startSec: 10,
        endSec: 20,
        totalDurationSec: 120,
        fps: 60,
    });

    const dialog = body.children[0];
    const video = findAll(dialog, el => el.tagName === "VIDEO")[0];
    const status = findAll(dialog, el => el.className.includes("clip-preview-status"))[0];
    const shortcutsBar = findAll(dialog, el => el.className.includes("clip-preview-shortcuts"))[0];
    const kbds = findAll(shortcutsBar, el => el.tagName === "KBD").map(el => el.textContent);
    const captureBtn = findAll(dialog, el => el.className.includes("clip-preview-capture-btn"))[0];

    assert.ok(kbds.includes("C"), "legenda deve incluir tecla C");
    assert.ok(captureBtn, "botão Capturar quadro deve existir no rodapé");
    assert.strictEqual(captureBtn.disabled, true, "botão começa desabilitado antes de carregar prévia");

    // Apertar C antes da prévia carregar não dispara requisição nem erro
    dialog.dispatch("keydown", { key: "c", target: video });
    assert.strictEqual(apiCalls.length, 0);

    // Conclui carregamento da prévia (windowStart = 5)
    pendingPreview.shift().resolve({
        ok: true,
        status: 206,
        headers: { get: () => "60" },
        body: { cancel: () => Promise.resolve() },
    });
    await new Promise(r => setImmediate(r));
    assert.strictEqual(captureBtn.disabled, false);

    // Apertar C dentro de input deve ser ignorado
    const fakeInput = new FakeElement("input");
    dialog.dispatch("keydown", { key: "c", target: fakeInput });
    assert.strictEqual(apiCalls.length, 0);

    // Apertar C no player dispara captura em windowStart (5) + currentTime (7.4) = 12.4
    video.currentTime = 7.4;
    dialog.dispatch("keydown", { key: "c", target: video });
    assert.strictEqual(apiCalls.length, 1);
    assert.strictEqual(apiCalls[0].url, "/api/thumbnails/42/capture");
    assert.strictEqual(apiCalls[0].opts.method, "POST");
    assert.ok(Math.abs(apiCalls[0].opts.body.time_sec - 12.4) < 1e-6);
    assert.strictEqual(captureBtn.disabled, true, "botão fica desabilitado durante a captura");

    // Clique/tecla duplicada enquanto em voo é ignorada
    captureBtn.dispatch("click");
    dialog.dispatch("keydown", { key: "c", target: video });
    assert.strictEqual(apiCalls.length, 1);

    // Resolve captura e verifica status verde, toast e selo Manual na Etapa 4
    pendingApi.shift().resolve({
        frame: {
            name: "42_thumb_manual_1.jpg",
            url: "/mosaics/42_thumb_manual_1.jpg",
            time: 12.4,
            time_label: "00:00:12",
            source: "manual",
        },
        thumbnails: {
            frames: [
                { name: "42_thumb_1.jpg", url: "/mosaics/42_thumb_1.jpg", time: 3.0, time_label: "00:00:03" },
                { name: "42_thumb_manual_1.jpg", url: "/mosaics/42_thumb_manual_1.jpg", time: 12.4, time_label: "00:00:12", source: "manual" },
            ],
            texts: ["CLUTCH INSANO"],
        },
    });
    await new Promise(r => setImmediate(r));

    assert.strictEqual(captureBtn.disabled, false);
    assert.ok(status.textContent.includes("00:00:12"));
    assert.ok(status.classList.contains("is-success"));
    assert.strictEqual(toasts.length, 1);
    assert.strictEqual(toasts[0].opts.kind, "ok");
    assert.strictEqual(renderCalls.length, 1);
    assert.strictEqual(thumbGrid.children.length, 2);
    const manualFig = thumbGrid.children[1];
    assert.ok(manualFig.className.includes("thumbnail-item-manual"));
    const badges = findAll(manualFig, el => el.className === "thumbnail-source-badge");
    assert.strictEqual(badges.length, 1);
    assert.strictEqual(badges[0].textContent, "Manual");

    // Se activeVideoId for outro vídeo, não sobrescreve a grade da Etapa 4
    sandbox.activeVideoId = 999;
    captureBtn.dispatch("click");
    assert.strictEqual(apiCalls.length, 2);
    pendingApi.shift().resolve({
        frame: { name: "42_thumb_manual_2.jpg", url: "/mosaics/42_thumb_manual_2.jpg", time: 12.4, time_label: "00:00:12", source: "manual" },
        thumbnails: { frames: [], texts: [] },
    });
    await new Promise(r => setImmediate(r));
    assert.strictEqual(renderCalls.length, 1);

    console.log(JSON.stringify({ ok: true }));
})().catch(err => {
    console.error(err);
    process.exit(1);
});
"""
    script = (
        f"const CLIP_PREVIEW_SRC = {json.dumps(clip_preview_js)};\n"
        f"const THUMBNAILS_SRC = {json.dumps(thumbnails_js)};\n"
        f"{harness}"
    )
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    assert '"ok":true' in res.stdout
