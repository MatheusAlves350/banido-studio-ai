"""C3: fila de cortes."""

import time

import pytest

from app import cut_batch


@pytest.fixture(autouse=True)
def _limpa(monkeypatch):
    cut_batch._JOBS.clear()
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *a, **k: None)
    yield
    cut_batch._JOBS.clear()


def _espera(job_id, tempo=5):
    fim = time.time() + tempo
    while time.time() < fim:
        j = cut_batch.get_job(job_id)
        if j["state"] != "running":
            return j
        time.sleep(0.02)
    raise AssertionError("fila não terminou")


def test_fila_em_ordem_cronologica_e_continua_apos_falha(monkeypatch, tmp_path):
    chamados = []

    def falso(mkv, start, end, title, **kw):
        chamados.append(title)
        if title == "ruim":
            return {"success": False, "error": "boom"}
        return {
            "success": True,
            "filename": f"{title}.mkv",
            "clip_path": str(tmp_path / title),
            "duration": end - start,
            "verification": {"status": "ok", "message": "Corte conferido."},
        }

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", falso)
    jid = cut_batch.start_batch(
        1,
        tmp_path / "v.mkv",
        [
            {"start_sec": 100, "end_sec": 130, "title": "c"},
            {"start_sec": 10, "end_sec": 40, "title": "ruim"},
            {"start_sec": 50, "end_sec": 80, "title": "b"},
        ],
        {},
    )
    job = _espera(jid)
    assert chamados == ["ruim", "b", "c"]  # cronológica
    assert job["state"] == "done"
    assert (job["total"], job["ok"], job["failed"], job["finished"]) == (3, 2, 1, 3)
    assert job["items"][0]["error"] == "boom"
    assert job["items"][1]["result"]["verification"]["status"] == "ok"


def test_so_uma_fila_por_vez(monkeypatch, tmp_path):
    monkeypatch.setattr(cut_batch, "export_lossless_highlight", lambda *a, **k: (time.sleep(0.3), {"success": True})[1])
    cut_batch.start_batch(1, tmp_path / "v.mkv", [{"start_sec": 0, "end_sec": 5, "title": "a"}], {})
    with pytest.raises(RuntimeError):
        cut_batch.start_batch(1, tmp_path / "v.mkv", [{"start_sec": 0, "end_sec": 5, "title": "a"}], {})


def test_cancelar_pula_itens_restantes(monkeypatch, tmp_path):
    def lento(*a, **k):
        time.sleep(0.3)
        return {"success": True}

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", lento)
    jid = cut_batch.start_batch(
        1,
        tmp_path / "v.mkv",
        [{"start_sec": 0, "end_sec": 5, "title": "a"}, {"start_sec": 10, "end_sec": 15, "title": "b"}],
        {},
    )
    assert cut_batch.cancel_job(jid)
    job = _espera(jid)
    assert job["state"] == "cancelled"
    assert job["items"][1]["status"] == "skipped"


def test_validacoes(tmp_path):
    with pytest.raises(ValueError):
        cut_batch.start_batch(1, tmp_path / "v.mkv", [], {})
    with pytest.raises(ValueError):
        cut_batch.start_batch(1, tmp_path / "v.mkv", [{"start_sec": 9, "end_sec": 3, "title": "x"}], {})


def test_sem_espaco_nao_inicia(monkeypatch, tmp_path):
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *a, **k: "Espaço insuficiente")
    with pytest.raises(RuntimeError):
        cut_batch.start_batch(1, tmp_path / "v.mkv", [{"start_sec": 0, "end_sec": 5, "title": "a"}], {})


def test_video_ocupado_no_meio_da_fila(monkeypatch, tmp_path):
    monkeypatch.setattr(cut_batch, "export_lossless_highlight", lambda *a, **k: {"success": True})

    def ocupado():
        raise RuntimeError("em processamento")

    jid = cut_batch.start_batch(
        1, tmp_path / "v.mkv", [{"start_sec": 0, "end_sec": 5, "title": "a"}], {}, busy_check=ocupado
    )
    job = _espera(jid)
    assert job["items"][0]["status"] == "error"


def test_estimativa_e_espaco():
    assert cut_batch.estimate_batch_bytes([{"start_sec": 0, "end_sec": 10}], 1000, 100) == int(
        10 * 10 * cut_batch.SIZE_SAFETY
    )
    assert cut_batch.estimate_batch_bytes([{"start_sec": 0, "end_sec": 10}], 0, 0) == 0


def test_lote_de_cortes_sonda_mkv_de_origem_uma_unica_vez(monkeypatch, tmp_path):
    import json
    from pathlib import Path
    from types import SimpleNamespace
    import app.lossless_media as lm

    src = tmp_path / "2026-11-20 20-00-00.mkv"
    src.write_bytes(b"fake-mkv-header")
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "cortes")

    probe_json = json.dumps(
        {
            "format": {"duration": "600.0", "tags": {}},
            "streams": [
                {"codec_type": "video"},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2},
            ],
        }
    )
    source_ffprobe_calls = 0
    ffmpeg_calls = 0
    verify_calls = 0

    def _fake_run_silent(cmd, **kw):
        nonlocal source_ffprobe_calls, ffmpeg_calls
        if cmd[0] == "ffprobe":
            if str(src) in cmd:
                source_ffprobe_calls += 1
            return SimpleNamespace(returncode=0, stdout=probe_json, stderr="")
        if cmd[0] == "ffmpeg":
            ffmpeg_calls += 1
            Path(cmd[-1]).write_bytes(b"clip-bytes")
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        raise AssertionError(f"Comando inesperado: {cmd}")

    def _fake_verify_clip(clip_path, expected_dur, expected_tracks, expected_dimensions=None):
        nonlocal verify_calls
        verify_calls += 1
        return {"status": "ok", "message": "Corte conferido."}

    monkeypatch.setattr(lm, "run_silent", _fake_run_silent)
    monkeypatch.setattr(lm, "verify_clip", _fake_verify_clip)

    items = [{"start_sec": i * 30, "end_sec": i * 30 + 15, "title": f"Corte {i + 1}"} for i in range(5)]
    jid = cut_batch.start_batch(1, src, items, {"boost_discord": True})
    job = _espera(jid)

    assert job["state"] == "done"
    assert job["ok"] == 5
    assert job["failed"] == 0
    assert ffmpeg_calls == 5
    assert verify_calls == 5
    assert source_ffprobe_calls == 1


def test_running_job_id_e_endpoint_batch_active(monkeypatch, tmp_path):
    import threading
    from fastapi.testclient import TestClient
    from app.main import API_AUTH_TOKEN, app
    from app.routers import media as media_router

    client = TestClient(app)
    headers = {"X-Banido-Token": API_AUTH_TOKEN}

    assert cut_batch.running_job_id() is None
    res_idle = client.get("/api/cut/batch/active", headers=headers)
    assert res_idle.status_code == 200
    assert res_idle.json() == {"active": None}

    mkv = tmp_path / "2026-11-20 21-00-00 - Overwatch 2.mkv"
    mkv.write_bytes(b"fake-mkv" * 64)
    started = threading.Event()
    release = threading.Event()

    def lento(path, start, end, title, **kw):
        started.set()
        release.wait(timeout=5)
        return {"success": True, "filename": f"{title}.mkv", "duration": end - start}

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", lento)
    monkeypatch.setattr(
        media_router,
        "get_video_by_id",
        lambda video_id, include_data=False: {
            "id": video_id,
            "filename": mkv.name,
            "game_name": "Overwatch 2",
            "file_path": str(mkv),
            "file_size_bytes": 1024,
            "duration_sec": 300.0,
        },
    )
    monkeypatch.setattr(media_router, "_ensure_not_busy", lambda *a, **k: None)

    try:
        res_start = client.post(
            "/api/cut/batch",
            headers=headers,
            json={
                "video_id": 7,
                "items": [{"start_sec": 10.33, "end_sec": 25.67, "title": "Combo"}],
            },
        )
        assert res_start.status_code == 200
        job_id = res_start.json()["job_id"]
        assert started.wait(timeout=3)
        assert cut_batch.running_job_id() == job_id

        res_active = client.get("/api/cut/batch/active", headers=headers)
        assert res_active.status_code == 200
        active_payload = res_active.json()
        assert active_payload["job_id"] == job_id
        assert active_payload["video_id"] == 7
        assert active_payload["state"] == "running"
        assert active_payload["video_filename"] == mkv.name

        # Segunda fila enquanto a primeira está rodando retorna 409
        res_conflict = client.post(
            "/api/cut/batch",
            headers=headers,
            json={
                "video_id": 8,
                "items": [{"start_sec": 5.0, "end_sec": 15.0, "title": "Outro"}],
            },
        )
        assert res_conflict.status_code == 409
    finally:
        release.set()

    _espera(job_id)
    assert cut_batch.running_job_id() is None
    res_after = client.get("/api/cut/batch/active", headers=headers)
    assert res_after.status_code == 200
    assert res_after.json() == {"active": None}


def test_estimate_batch_bytes_dobra_quando_merge_ativo():
    items = [{"start_sec": 0, "end_sec": 20}, {"start_sec": 40, "end_sec": 70}]
    normal = cut_batch.estimate_batch_bytes(items, 10_000, 100.0, merge=False)
    merged = cut_batch.estimate_batch_bytes(items, 10_000, 100.0, merge=True)
    assert merged == normal * 2
    assert merged > 0


def test_concat_lossless_clips_escapa_caminhos_e_usa_copy_e_faststart(monkeypatch, tmp_path):
    from types import SimpleNamespace
    import app.lossless_media as lm

    seg1 = tmp_path / "pasta com espaco" / "corte'1.mkv"
    seg2 = tmp_path / "pasta com espaco" / "corte 2.mkv"
    seg1.parent.mkdir(parents=True, exist_ok=True)
    seg1.write_bytes(b"seg1")
    seg2.write_bytes(b"seg2")

    captured = []
    list_contents = []

    def _fake_run_silent(cmd, **kw):
        captured.append(cmd)
        idx_i = cmd.index("-i")
        list_path = tmp_path.parent / cmd[idx_i + 1] if not cmd[idx_i + 1].startswith("/") else None
        from pathlib import Path

        lp = Path(cmd[idx_i + 1]) if list_path is None else list_path
        list_contents.append(lp.read_text(encoding="utf-8"))
        Path(cmd[-1]).write_bytes(b"merged-video-bytes")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(lm, "run_silent", _fake_run_silent)

    out_mkv = tmp_path / "compilacao.mkv"
    res_mkv = lm.concat_lossless_clips([seg1, seg2], out_mkv, container="mkv")
    assert res_mkv["success"] is True
    assert out_mkv.exists()
    cmd_mkv = captured[0]
    assert "-f" in cmd_mkv and cmd_mkv[cmd_mkv.index("-f") + 1] == "concat"
    assert "-safe" in cmd_mkv and cmd_mkv[cmd_mkv.index("-safe") + 1] == "0"
    assert "-c" in cmd_mkv and cmd_mkv[cmd_mkv.index("-c") + 1] == "copy"
    assert "-movflags" not in cmd_mkv
    assert "'\\''" in list_contents[0]
    assert "\\" not in list_contents[0].replace("'\\''", "")
    assert not list(tmp_path.glob(".concat_*.txt"))

    out_mp4 = tmp_path / "compilacao.mp4"
    res_mp4 = lm.concat_lossless_clips([seg1, seg2], out_mp4, container="mp4")
    assert res_mp4["success"] is True
    cmd_mp4 = captured[1]
    assert "-c" in cmd_mp4 and cmd_mp4[cmd_mp4.index("-c") + 1] == "copy"
    assert "-movflags" in cmd_mp4 and cmd_mp4[cmd_mp4.index("-movflags") + 1] == "+faststart"


@pytest.mark.parametrize("container", ["mkv", "mp4"])
def test_api_cut_batch_merge_gera_arquivo_unico_lossless_e_limpa_temporarios(monkeypatch, tmp_path, container):
    import json
    from pathlib import Path
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    import app.lossless_media as lm
    from app.main import API_AUTH_TOKEN, app
    from app.routers import media as media_router

    clips_dir = tmp_path / "Cortes"
    monkeypatch.setattr(lm, "CLIPS_DIR", clips_dir)
    monkeypatch.setattr(cut_batch, "CLIPS_DIR", clips_dir)

    src = tmp_path / "2026-12-28 21-10-00 - Overwatch 2.mkv"
    src.write_bytes(b"original-obs-recording" * 32)
    orig_bytes = src.read_bytes()

    probe_json = json.dumps(
        {
            "format": {"duration": "600.0", "tags": {"BANIDO_AUDIO_NORM": "youtube_gold_v1"}},
            "streams": [
                {"codec_type": "video"},
                {"codec_type": "audio", "codec_name": "aac", "channels": 2},
            ],
        }
    )
    ffmpeg_cmds = []
    verify_segment_counts = []

    def _fake_run_silent(cmd, **kw):
        if cmd[0] == "ffprobe":
            return SimpleNamespace(returncode=0, stdout=probe_json, stderr="")
        if cmd[0] == "ffmpeg":
            ffmpeg_cmds.append(list(cmd))
            Path(cmd[-1]).write_bytes(b"video-data" * 16)
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")
        raise AssertionError(f"Comando inesperado: {cmd}")

    def _fake_verify_clip(clip_path, expected_dur, expected_tracks, expected_dimensions=None, segment_count=1):
        verify_segment_counts.append(segment_count)
        return {"status": "ok", "message": "Corte conferido.", "duration": round(expected_dur, 2)}

    monkeypatch.setattr(lm, "run_silent", _fake_run_silent)
    monkeypatch.setattr(lm, "verify_clip", _fake_verify_clip)
    monkeypatch.setattr(cut_batch, "verify_clip", _fake_verify_clip)
    monkeypatch.setattr(
        media_router,
        "get_video_by_id",
        lambda video_id, include_data=False: {
            "id": video_id,
            "filename": src.name,
            "game_name": "Overwatch 2",
            "file_path": str(src),
            "file_size_bytes": len(orig_bytes),
            "duration_sec": 600.0,
        },
    )
    monkeypatch.setattr(media_router, "_ensure_not_busy", lambda *a, **k: None)

    client = TestClient(app)
    headers = {"X-Banido-Token": API_AUTH_TOKEN}
    res = client.post(
        "/api/cut/batch",
        headers=headers,
        json={
            "video_id": 42,
            "merge": True,
            "orientation": "16_9",
            "container": container,
            "exact_cut": False,
            "items": [
                {"start_sec": 90.0, "end_sec": 110.0, "title": "Terceiro"},
                {"start_sec": 10.0, "end_sec": 30.0, "title": "Primeiro"},
                {"start_sec": 50.0, "end_sec": 70.0, "title": "Segundo"},
            ],
        },
    )
    assert res.status_code == 200
    job_id = res.json()["job_id"]
    _espera(job_id)

    res_status = client.get(f"/api/cut/batch/{job_id}", headers=headers)
    assert res_status.status_code == 200
    payload = res_status.json()

    assert payload["state"] == "done"
    assert payload["merge"] is True
    assert payload["error"] is None
    assert payload["merged_result"] is not None
    mr = payload["merged_result"]
    assert mr["filename"].endswith(f".{container}")
    assert Path(mr["clip_path"]).exists()
    assert mr["duration"] == 60.0
    assert mr["verification"]["status"] == "ok"

    # 3 extrações lossless (-c:v copy) + 1 concatenação (-f concat -safe 0 ... -c copy)
    assert len(ffmpeg_cmds) == 4
    for extract_cmd in ffmpeg_cmds[:3]:
        assert "-c:v" in extract_cmd and extract_cmd[extract_cmd.index("-c:v") + 1] == "copy"
    concat_cmd = ffmpeg_cmds[3]
    assert "-f" in concat_cmd and concat_cmd[concat_cmd.index("-f") + 1] == "concat"
    assert "-safe" in concat_cmd and concat_cmd[concat_cmd.index("-safe") + 1] == "0"
    assert "-c" in concat_cmd and concat_cmd[concat_cmd.index("-c") + 1] == "copy"
    if container == "mp4":
        assert "-movflags" in concat_cmd and concat_cmd[concat_cmd.index("-movflags") + 1] == "+faststart"
    else:
        assert "-movflags" not in concat_cmd

    # Exatamente 1 arquivo final em CLIPS_DIR e nenhuma pasta temporária restante
    final_entries = list(clips_dir.iterdir())
    assert len(final_entries) == 1
    assert final_entries[0] == Path(mr["clip_path"])
    assert 3 in verify_segment_counts
    # Gravação original intacta
    assert src.read_bytes() == orig_bytes


def test_merge_falha_em_segmento_limpa_temporarios_e_nao_concatena(monkeypatch, tmp_path):
    clips_dir = tmp_path / "Cortes"
    monkeypatch.setattr(cut_batch, "CLIPS_DIR", clips_dir)
    concat_called = False

    def _fake_export(mkv, start, end, title, **kw):
        if title == "Falha":
            return {"success": False, "error": "erro simulado"}
        out = kw["clips_dir"] / f"{title}.mkv"
        out.write_bytes(b"ok")
        return {"success": True, "filename": out.name, "clip_path": str(out), "duration": end - start}

    def _fake_concat(*a, **k):
        nonlocal concat_called
        concat_called = True
        return {"success": True}

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", _fake_export)
    monkeypatch.setattr(cut_batch, "concat_lossless_clips", _fake_concat)

    src = tmp_path / "origem.mkv"
    src.write_bytes(b"origem")
    jid = cut_batch.start_batch(
        1,
        src,
        [
            {"start_sec": 0, "end_sec": 10, "title": "Bom"},
            {"start_sec": 20, "end_sec": 30, "title": "Falha"},
            {"start_sec": 40, "end_sec": 50, "title": "Depois"},
        ],
        {"merge": True},
    )
    job = _espera(jid)

    assert job["state"] == "done"
    assert job["merged_result"] is None
    assert job["error"]
    assert not concat_called
    assert job["items"][2]["status"] == "skipped"
    assert list(clips_dir.iterdir()) == []
    assert src.read_bytes() == b"origem"


def test_merge_validacao_bad_descarta_temporario_sem_gerar_arquivo_final(monkeypatch, tmp_path):
    clips_dir = tmp_path / "Cortes"
    monkeypatch.setattr(cut_batch, "CLIPS_DIR", clips_dir)

    def _fake_export(mkv, start, end, title, **kw):
        out = kw["clips_dir"] / f"{title}.mkv"
        out.write_bytes(b"seg")
        return {"success": True, "filename": out.name, "clip_path": str(out), "duration": end - start}

    def _fake_concat(segs, output_path, **kw):
        output_path.write_bytes(b"truncado")
        return {"success": True, "output_path": str(output_path)}

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", _fake_export)
    monkeypatch.setattr(cut_batch, "concat_lossless_clips", _fake_concat)
    monkeypatch.setattr(
        cut_batch,
        "verify_clip",
        lambda *a, **k: {"status": "bad", "message": "Arquivo truncado."},
    )

    src = tmp_path / "origem.mkv"
    src.write_bytes(b"origem")
    jid = cut_batch.start_batch(
        1,
        src,
        [{"start_sec": 0, "end_sec": 10, "title": "A"}, {"start_sec": 20, "end_sec": 30, "title": "B"}],
        {"merge": True},
    )
    job = _espera(jid)

    assert job["merged_result"] is None
    assert "truncado" in (job["error"] or "").lower()
    assert list(clips_dir.iterdir()) == []


def test_frontend_cut_batch_merge_toggle_envio_e_status():
    import json
    import subprocess
    from pathlib import Path

    cut_batch_js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "cut_batch.js").read_text(
        encoding="utf-8"
    )
    script = f"""
const assert = require("assert");
const els = {{}};
function makeEl(id, tag = "div") {{
    const listeners = {{}};
    const classes = new Set();
    const el = {{
        id,
        tagName: tag.toUpperCase(),
        checked: false,
        disabled: false,
        hidden: false,
        textContent: "",
        children: [],
        classList: {{
            toggle(c, force) {{ if (force) classes.add(c); else classes.delete(c); }},
            contains(c) {{ return classes.has(c); }},
        }},
        addEventListener(ev, fn) {{ (listeners[ev] = listeners[ev] || []).push(fn); }},
        dispatch(ev) {{ (listeners[ev] || []).forEach(fn => fn({{ target: el }})); }},
        replaceChildren() {{ el.children = []; }},
        appendChild(ch) {{ el.children.push(ch); }},
    }};
    els[id] = el;
    return el;
}}
makeEl("btn-batch-select-all", "button");
makeEl("btn-batch-export", "button");
makeEl("btn-batch-cancel", "button");
makeEl("chk-batch-merge", "input");
makeEl("batch-merge-preview", "p");
makeEl("batch-cut-status", "p");
makeEl("batch-cut-list", "ul");

const document = {{
    hidden: false,
    getElementById: (id) => els[id] || null,
    createElement: (tag) => makeEl("dyn_" + Math.random(), tag),
    addEventListener: () => {{}},
}};
let activeVideoId = 7;
let lastReq = null;
function describeCutVerification(v) {{ return v && v.message ? " - " + v.message : ""; }}
function formatSecondsToHHMMSS(s) {{ return "00:00:" + String(Math.floor(s)).padStart(2, "0"); }}
function showToast() {{}}
function formatApiError(e) {{ return String(e); }}
async function apiJson(url, opts) {{
    lastReq = {{ url, opts }};
    return {{
        job_id: "abc123",
        state: "done",
        total: 2,
        finished: 2,
        ok: 2,
        failed: 0,
        merge: true,
        merge_status: "done",
        merged_result: {{
            filename: "2026-12-28 21-10-00 - Corte - Compilacao (2 cortes).mkv",
            clip_path: "/tmp/comp.mkv",
            duration: 30,
            verification: {{ status: "ok", message: "Corte conferido." }},
        }},
        items: [
            {{ start_sec: 10, end_sec: 25, title: "A", status: "done" }},
            {{ start_sec: 40, end_sec: 55, title: "B", status: "done" }},
        ],
    }};
}}

{cut_batch_js}

setupBatchCutBar();
const cb1 = makeEl("cb1", "input"); cb1.checked = true;
const cb2 = makeEl("cb2", "input"); cb2.checked = true;
registerBatchCard(cb1, () => ({{ startSec: 10, endSec: 25 }}), () => "A");
registerBatchCard(cb2, () => ({{ startSec: 40, endSec: 55 }}), () => "B");
updateBatchButton();
assert.strictEqual(els["btn-batch-export"].textContent, "Exportar selecionados (2)");
assert.strictEqual(els["batch-merge-preview"].hidden, true);

els["chk-batch-merge"].checked = true;
els["chk-batch-merge"].dispatch("change");
assert.strictEqual(els["btn-batch-export"].textContent, "Exportar compilação (2)");
assert.strictEqual(els["batch-merge-preview"].hidden, false);
assert.ok(els["batch-merge-preview"].textContent.includes("Compilação cronológica:"));

(async () => {{
    await startBatchCut();
    assert.strictEqual(lastReq.url, "/api/cut/batch");
    assert.strictEqual(lastReq.opts.body.merge, true);
    assert.ok(els["batch-cut-status"].textContent.includes("Compilacao (2 cortes).mkv"));
    assert.ok(els["batch-cut-status"].textContent.includes("Corte conferido."));
    console.log(JSON.stringify({{ ok: true }}));
}})().catch(err => {{ console.error(err); process.exit(1); }});
"""
    proc = subprocess.run(["node"], input=script, text=True, encoding="utf-8", capture_output=True, check=False)
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert json.loads(proc.stdout.strip().splitlines()[-1]) == {"ok": True}


def test_unir_em_um_video_recusa_junto_com_remover_pausas():
    from fastapi import HTTPException

    from app.routers.media import CutBatchRequest, start_cut_batch

    req = CutBatchRequest(
        video_id=1,
        items=[{"start_sec": 0, "end_sec": 20, "title": "A"}],
        merge=True,
        remove_silence=True,
    )
    with pytest.raises(HTTPException) as erro:
        start_cut_batch(req)
    assert erro.value.status_code == 400
    assert "Remover pausas" in erro.value.detail
