"""Testes para título editável no card, padrões de nome e subpasta por gravação."""

import json
import subprocess
import time
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

import app.lossless_media as lm
import app.routers.media as media
from app import cut_batch
from app.database import get_connection
from app.main import API_AUTH_TOKEN, app

client = TestClient(app, raise_server_exceptions=False)
H = {"X-Banido-Token": API_AUTH_TOKEN}
JS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


def _criar_video_db(tmp_path: Path, filename: str | None = None):
    nome = filename or f"2026-04-12 20-15-00 - Valorant_{uuid.uuid4().hex[:6]}.mkv"
    arq = tmp_path / nome
    arq.write_bytes(b"fake-mkv")
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status, file_size_bytes, duration_sec) VALUES (?, ?, 'completed', ?, ?)",
        (nome, str(arq), 500 * 1024**2, 1800.0),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid, arq


def _stub_export_env(monkeypatch, clips_dir: Path):
    captured = []
    monkeypatch.setattr(lm, "CLIPS_DIR", clips_dir)
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda _p: {
            "audio_streams": 2,
            "video_streams": 1,
            "duration": 1800.0,
            "is_normalized": True,
            "norm_tag": "youtube_gold_v1",
            "has_original_backup": False,
            "original_backup_index": None,
            "audio_codecs": ["aac", "aac"],
            "audio_channels": [2, 2],
        },
    )
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: captured.append(cmd))
    monkeypatch.setattr(lm, "verify_clip", lambda *a, **k: {"status": "ok", "message": "Corte conferido."})
    return captured


def test_build_clip_output_path_tres_padroes(tmp_path):
    clips_dir = tmp_path / "Cortes"
    mkv = tmp_path / "2026-04-12 20-15-00 - Valorant Ranked.mkv"

    p_padrao = lm.build_clip_output_path(
        mkv,
        "Clutch 1v4 no bomb B",
        start_sec=860.0,
        container="mkv",
        name_pattern="padrao",
        group_by_source=False,
        clips_dir=clips_dir,
    )
    assert p_padrao.parent == clips_dir
    assert p_padrao.name == "2026-04-12 20-15-00 - Corte - Clutch 1v4 no bomb B.mkv"

    p_titulo_primeiro = lm.build_clip_output_path(
        mkv,
        "Clutch 1v4 no bomb B",
        start_sec=860.0,
        container="mp4",
        name_pattern="titulo_primeiro",
        group_by_source=False,
        clips_dir=clips_dir,
    )
    assert p_titulo_primeiro.parent == clips_dir
    assert p_titulo_primeiro.name == "Clutch 1v4 no bomb B - 2026-04-12 20-15-00.mp4"

    p_titulo_tempo = lm.build_clip_output_path(
        mkv,
        "Clutch 1v4 no bomb B",
        start_sec=860.0,
        container="mkv",
        name_pattern="titulo_tempo",
        group_by_source=False,
        clips_dir=clips_dir,
    )
    assert p_titulo_tempo.parent == clips_dir
    assert p_titulo_tempo.name == "Clutch 1v4 no bomb B (00-14-20).mkv"


def test_build_clip_output_path_subpasta_contida_em_clips_dir(tmp_path):
    clips_dir = tmp_path / "Cortes"
    mkv = tmp_path / "2026-04-12 20-15-00 - Valorant Ranked.mkv"

    out = lm.build_clip_output_path(
        mkv,
        "Jogada insana",
        start_sec=45.0,
        container="mkv",
        name_pattern="titulo_primeiro",
        group_by_source=True,
        clips_dir=clips_dir,
    )
    assert out.parent.is_dir()
    assert out.parent.name == "2026-04-12 20-15-00 - Valorant Ranked"
    assert out.resolve().is_relative_to(clips_dir.resolve())
    assert out.name == "Jogada insana - 2026-04-12 20-15-00.mkv"

    # Nome de origem sem caracteres aproveitáveis cai em "Gravacao" dentro de CLIPS_DIR
    mkv_estranho = tmp_path / "....mkv"
    out_fallback = lm.build_clip_output_path(
        mkv_estranho,
        "   ",
        start_sec=10.0,
        name_pattern="padrao",
        group_by_source=True,
        clips_dir=clips_dir,
    )
    assert out_fallback.parent.name == "Gravacao"
    assert out_fallback.resolve().is_relative_to(clips_dir.resolve())
    assert "Corte" in out_fallback.stem


def test_build_clip_output_path_trunca_abaixo_de_windows_max_path_len(tmp_path):
    # Simula caminho base longo + subpasta longa + título longo
    deep_clips = tmp_path / ("Pasta_Muito_Longa_" * 6) / "Cortes"
    long_source = tmp_path / ("2026-04-12 20-15-00 - " + "Gravacao_Super_Extensa_" * 6 + ".mkv")
    long_title = "Titulo_Muito_Longo_Para_Testar_Limite_Do_Windows_" * 4

    out = lm.build_clip_output_path(
        long_source,
        long_title,
        start_sec=120.0,
        container="mkv",
        name_pattern="padrao",
        group_by_source=True,
        clips_dir=deep_clips,
    )
    assert out.resolve().is_relative_to(deep_clips.resolve())
    assert len(str(out)) <= lm.WINDOWS_MAX_PATH_LEN


def test_build_clip_output_path_sanitiza_caracteres_e_nomes_reservados_windows(tmp_path):
    clips_dir = tmp_path / "Cortes"
    mkv = tmp_path / "2026-04-12 20-15-00 - Sessao.mkv"

    for reserved in ("CON", "NUL", "AUX", "COM1", "LPT9"):
        out = lm.build_clip_output_path(
            mkv,
            reserved,
            start_sec=30.0,
            name_pattern="titulo_tempo",
            group_by_source=False,
            clips_dir=clips_dir,
        )
        assert out.stem.startswith(f"_{reserved}")
        assert out.resolve().is_relative_to(clips_dir.resolve())

    # Caracteres proibidos no Windows são removidos sem escapar de CLIPS_DIR
    out_chars = lm.build_clip_output_path(
        mkv,
        r'../../evil: *?"<>| Ace/Final',
        start_sec=12.0,
        name_pattern="titulo_primeiro",
        group_by_source=True,
        clips_dir=clips_dir,
    )
    assert out_chars.resolve().is_relative_to(clips_dir.resolve())
    for forbidden in ("\\", "/", ":", "*", "?", '"', "<", ">", "|"):
        assert forbidden not in out_chars.name


def test_build_clip_output_path_colisao_usa_unique_path_em_subpasta(tmp_path):
    clips_dir = tmp_path / "Cortes"
    mkv = tmp_path / "2026-04-12 20-15-00 - Partida.mkv"

    p1 = lm.build_clip_output_path(
        mkv,
        "Risada geral",
        name_pattern="titulo_primeiro",
        group_by_source=True,
        clips_dir=clips_dir,
    )
    p1.write_bytes(b"clip-1")

    p2 = lm.build_clip_output_path(
        mkv,
        "Risada geral",
        name_pattern="titulo_primeiro",
        group_by_source=True,
        clips_dir=clips_dir,
    )
    p2.write_bytes(b"clip-2")

    p3 = lm.build_clip_output_path(
        mkv,
        "Risada geral",
        name_pattern="titulo_primeiro",
        group_by_source=True,
        clips_dir=clips_dir,
    )

    assert p1.parent == p2.parent == p3.parent
    assert p2.name == f"{p1.stem} (2).mkv"
    assert p3.name == f"{p1.stem} (3).mkv"


def test_export_lossless_highlight_titulo_primeiro_e_subpasta(tmp_path, monkeypatch):
    """Regressão direta: envia name_pattern='titulo_primeiro' e group_by_source=True."""
    clips_dir = tmp_path / "Cortes"
    captured = _stub_export_env(monkeypatch, clips_dir)
    mkv = tmp_path / "2026-04-12 20-15-00 - Valorant Ranked.mkv"

    res = lm.export_lossless_highlight(
        mkv,
        860.0,
        905.0,
        "Clutch 1v4 no bomb B",
        name_pattern="titulo_primeiro",
        group_by_source=True,
    )

    assert res["success"] is True
    out_path = Path(res["clip_path"])
    assert out_path.parent == clips_dir / "2026-04-12 20-15-00 - Valorant Ranked"
    assert out_path.name == "Clutch 1v4 no bomb B - 2026-04-12 20-15-00.mkv"
    assert out_path.resolve().is_relative_to(clips_dir.resolve())
    assert captured and captured[0][-1] == str(out_path)


def test_export_lossless_highlight_fallback_sem_novos_parametros(tmp_path, monkeypatch):
    clips_dir = tmp_path / "Cortes"
    _stub_export_env(monkeypatch, clips_dir)
    mkv = tmp_path / "2026-04-12 20-15-00 - Partida.mkv"

    res = lm.export_lossless_highlight(mkv, 10.0, 25.0, "Jogada antiga")
    assert res["success"] is True
    out_path = Path(res["clip_path"])
    assert out_path.parent == clips_dir
    assert out_path.name == "2026-04-12 20-15-00 - Corte - Jogada antiga.mkv"


def test_api_cut_repassa_titulo_editado_padrao_e_subpasta(tmp_path, monkeypatch):
    vid, _ = _criar_video_db(tmp_path)
    chamadas = []

    def _fake_export(*args, **kwargs):
        chamadas.append((args, kwargs))
        return {"success": True, "filename": "Ace - 2026-04-12 20-15-00.mkv", "clip_path": str(tmp_path / "ok.mkv")}

    monkeypatch.setattr(media, "export_lossless_highlight", _fake_export)
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *_a, **_k: None)

    resp = client.post(
        "/api/cut",
        headers=H,
        json={
            "video_id": vid,
            "start_sec": 860.0,
            "end_sec": 905.0,
            "title": "Ace editado no card",
            "name_pattern": "titulo_primeiro",
            "group_by_source": True,
        },
    )
    assert resp.status_code == 200
    assert len(chamadas) == 1
    args, kwargs = chamadas[0]
    assert args[3] == "Ace editado no card"
    assert kwargs["name_pattern"] == "titulo_primeiro"
    assert kwargs["group_by_source"] is True

    # Chamador antigo omitindo name_pattern e group_by_source continua funcionando com padrão seguro
    resp_old = client.post(
        "/api/cut",
        headers=H,
        json={
            "video_id": vid,
            "start_sec": 10.0,
            "end_sec": 20.0,
            "title": "Chamador antigo",
        },
    )
    assert resp_old.status_code == 200
    _, kwargs_old = chamadas[1]
    assert kwargs_old["name_pattern"] == "padrao"
    assert kwargs_old["group_by_source"] is False


def test_api_cut_batch_repassa_titulos_editados_padrao_e_subpasta(tmp_path, monkeypatch):
    vid, _ = _criar_video_db(tmp_path)
    chamadas = []

    def _fake_export(mkv_path, start_sec, end_sec, clip_title, **kwargs):
        chamadas.append((start_sec, end_sec, clip_title, kwargs))
        return {"success": True, "filename": f"{clip_title}.mkv", "clip_path": str(tmp_path / f"{clip_title}.mkv")}

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", _fake_export)
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *_a, **_k: None)

    resp = client.post(
        "/api/cut/batch",
        headers=H,
        json={
            "video_id": vid,
            "items": [
                {"start_sec": 30.0, "end_sec": 55.0, "title": "Segundo editado"},
                {"start_sec": 5.0, "end_sec": 20.0, "title": "Primeiro editado"},
            ],
            "name_pattern": "titulo_tempo",
            "group_by_source": True,
        },
    )
    assert resp.status_code == 200
    job_id = resp.json()["job_id"]

    for _ in range(50):
        st = client.get(f"/api/cut/batch/{job_id}", headers=H).json()
        if st["state"] != "running":
            break
        time.sleep(0.02)

    assert st["state"] == "done"
    assert st["ok"] == 2
    assert [c[2] for c in chamadas] == ["Primeiro editado", "Segundo editado"]
    assert all(c[3]["name_pattern"] == "titulo_tempo" for c in chamadas)
    assert all(c[3]["group_by_source"] is True for c in chamadas)


def test_frontend_titulo_editavel_preview_e_lote_em_node():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    highlights_js = (JS_DIR / "highlights.js").read_text(encoding="utf-8")
    cut_batch_js = (JS_DIR / "cut_batch.js").read_text(encoding="utf-8")

    setup_js = r"""
const elements = {};
function makeEl(tag) {
    const el = {
        tagName: tag.toUpperCase(),
        className: "",
        value: "",
        checked: false,
        disabled: false,
        hidden: false,
        textContent: "",
        innerText: "",
        style: {},
        dataset: {},
        children: [],
        listeners: {},
        attrs: {},
        setAttribute(k, v) { this.attrs[k] = String(v); },
        addEventListener(ev, fn) { (this.listeners[ev] ||= []).push(fn); },
        dispatch(ev, extra = {}) {
            for (const fn of (this.listeners[ev] || [])) fn({ target: this, ...extra });
        },
        appendChild(c) { this.children.push(c); return c; },
        append(...args) { this.children.push(...args); },
        replaceChildren() { this.children = []; },
        blur() { this.dispatch("blur"); },
        querySelector(sel) {
            if (sel === ".highlight-title-input") return this._titleInput || null;
            if (sel === ".hl-range-label") return this._rangeEl || null;
            return null;
        },
    };
    Object.defineProperty(el, "innerHTML", {
        get() { return this._html || ""; },
        set(v) {
            this._html = String(v);
            if (this._html.includes("highlight-title-input")) {
                this._titleInput = makeEl("input");
                this._rangeEl = makeEl("span");
            }
        }
    });
    return el;
}

const grid = makeEl("div");
const previewEl = makeEl("div");
const patternSel = makeEl("select");
patternSel.value = "padrao";
const subfolderChk = makeEl("input");
subfolderChk.checked = false;
const batchBtn = makeEl("button");

elements["highlights-grid"] = grid;
elements["cut-filename-preview"] = previewEl;
elements["select-name-pattern"] = patternSel;
elements["chk-group-subfolder"] = subfolderChk;
elements["btn-batch-export"] = batchBtn;

global.document = {
    hidden: false,
    addEventListener() {},
    getElementById(id) { return elements[id] || null; },
    createElement(tag) { return makeEl(tag); },
    querySelector(sel) {
        if (sel === "#highlights-grid .highlight-title-input") {
            return grid.children[0]?._titleInput || null;
        }
        return null;
    },
    querySelectorAll() { return []; },
};
global.window = global;
global.activeVideoId = 7;
global.allVideos = [{ id: 7, filename: "2026-04-12 20-15-00 - Valorant Ranked.mkv" }];
global.studioConfig = { clips_dir: "Cortes" };
global.activePreviewUrls = [];
global.showToast = () => {};
global.showInlineFeedback = () => {};
global.openClipPreview = () => {};
global.formatSecondsToHHMMSS = (sec) => {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const h = String(Math.floor(s / 3600)).padStart(2, "0");
    const m = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
    const r = String(s % 60).padStart(2, "0");
    return `${h}:${m}:${r}`;
};
const apiCalls = [];
global.apiJson = async (url, opts) => {
    apiCalls.push({ url, body: opts?.body });
    return { job_id: "job1", state: "done", total: 1, finished: 1, ok: 1, failed: 0, items: [] };
};
"""

    run_js = r"""
setupCutOptions();
renderHighlights(7, [{ start: "00:14:20", end: "00:15:05", title: "Titulo original IA", score: 94 }]);

const card = grid.children[0];
const input = card._titleInput;
const initialValue = input.value;
const initialPreview = previewEl.textContent;

// Edita o título inline, muda padrão para titulo_primeiro e ativa subpasta
input.value = "Clutch 1v4 no bomb B";
input.dispatch("input");
patternSel.value = "titulo_primeiro";
patternSel.dispatch("change");
subfolderChk.checked = true;
subfolderChk.dispatch("change");
const editedPreview = previewEl.textContent;

// Marca o card no lote e dispara startBatchCut
batchCards[0].checkbox.checked = true;
(async () => {
    await startBatchCut();

    // Limpa o título e sai do foco -> restaura título original da IA
    input.value = "   ";
    input.dispatch("blur");
    const restoredValue = input.value;

    // Compatibilidade de registerBatchCard com string fixa
    const cbLegacy = makeEl("input");
    cbLegacy.checked = true;
    registerBatchCard(cbLegacy, () => ({ startSec: 1, endSec: 5 }), "Legado");
    const legacyTitle = batchCards[batchCards.length - 1].getTitle();

    console.log(JSON.stringify({
        initialValue,
        initialPreview,
        editedPreview,
        restoredValue,
        legacyTitle,
        batchReq: apiCalls[0],
        noTitleInInnerHtml: !card.innerHTML.includes("Titulo original IA"),
    }));
})();
"""

    script = setup_js + "\n" + utils_js + "\n" + cut_batch_js + "\n" + highlights_js + "\n" + run_js
    proc = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Node falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    assert out["initialValue"] == "Titulo original IA"
    assert out["noTitleInInnerHtml"] is True
    assert "2026-04-12 20-15-00 - Corte - Titulo original IA.mkv" in out["initialPreview"]
    assert (
        out["editedPreview"]
        == "Prévia do arquivo: 2026-04-12 20-15-00 - Valorant Ranked/Clutch 1v4 no bomb B - 2026-04-12 20-15-00.mkv"
    )
    assert out["restoredValue"] == "Titulo original IA"
    assert out["legacyTitle"] == "Legado"
    assert out["batchReq"]["url"] == "/api/cut/batch"
    assert out["batchReq"]["body"]["items"][0]["title"] == "Clutch 1v4 no bomb B"
    assert out["batchReq"]["body"]["name_pattern"] == "titulo_primeiro"
    assert out["batchReq"]["body"]["group_by_source"] is True
