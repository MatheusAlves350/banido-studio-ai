"""Testes da exportação unificada de linha do tempo e marcadores para NLE."""

import csv
import io
import json
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import config, database, lossless_media, main, nle_export


# ---------------------------------------------------------------------------
# 1. Timecode e taxas de quadros (24, 29.97, 30, 59.94, 60 fps)
# ---------------------------------------------------------------------------


def test_timecode_taxas_inteiras_24_30_60():
    assert nle_export.seconds_to_timecode(0.0, 24.0) == "00:00:00:00"
    assert nle_export.seconds_to_timecode(60.0, 24.0) == "00:01:00:00"
    assert nle_export.seconds_to_timecode(1.5, 24.0) == "00:00:01:12"

    assert nle_export.seconds_to_timecode(60.0, 30.0) == "00:01:00:00"
    assert nle_export.seconds_to_timecode(3661.5, 30.0) == "01:01:01:15"

    assert nle_export.seconds_to_timecode(60.0, 60.0) == "00:01:00:00"
    assert nle_export.seconds_to_timecode(1.5, 60.0) == "00:00:01:30"


def test_timecode_drop_frame_29_97_e_59_94():
    rate_2997 = nle_export.normalize_frame_rate(29.97)
    assert rate_2997.drop_frame is True
    assert rate_2997.ntsc is True
    assert rate_2997.timebase == 30
    # Frame 1800 em 29.97 DF pula 00:01:00;00 e 00:01:00;01 -> 00:01:00;02
    assert nle_export.frames_to_timecode(1800, rate_2997) == "00:01:00;02"
    # Múltiplo de 10 minutos (17982 frames) NÃO pula
    assert nle_export.frames_to_timecode(17982, rate_2997) == "00:10:00;00"

    rate_5994 = nle_export.normalize_frame_rate(59.94)
    assert rate_5994.drop_frame is True
    assert rate_5994.timebase == 60
    # Frame 3600 em 59.94 DF pula 4 frames -> 00:01:00;04
    assert nle_export.frames_to_timecode(3600, rate_5994) == "00:01:00;04"
    # Múltiplo de 10 minutos (35964 frames) NÃO pula
    assert nle_export.frames_to_timecode(35964, rate_5994) == "00:10:00;00"


# ---------------------------------------------------------------------------
# 2. Escape de XML, EDL CMX 3600 e CSV do DaVinci Resolve
# ---------------------------------------------------------------------------


def test_fcpxml_e_xmeml_escapam_xml_e_removem_controles(tmp_path):
    mkv = tmp_path / "2026-12-10 - Overwatch & Co (Test).mkv"
    mkv.write_bytes(b"fake")
    chapters = [
        {"timestamp": "00:00:00", "title": 'Início <A & B>\x00\x0b "Ao vivo"'},
        {"timestamp": "00:12:30", "title": "Chefe 'Final' & Explosão"},
    ]
    highlights = [
        {"start": "00:12:30", "end": "00:13:45", "title": "Clutch 1v4 <Insano> & Gritos\x07"},
    ]
    probe = {"fps": 59.94, "width": 3840, "height": 2160, "duration": 1800.0, "audio_tracks": 6}

    fcpxml_res = nle_export.generate_nle_export(
        fmt="fcpxml",
        scope="both",
        media_path=mkv,
        probe_info=probe,
        chapters=chapters,
        highlights=highlights,
    )
    root_fcp = ET.fromstring(fcpxml_res["content"])
    assert root_fcp.tag == "fcpxml"
    assert root_fcp.attrib["version"] == "1.10"
    fmt_el = root_fcp.find("./resources/format")
    assert fmt_el is not None
    assert fmt_el.attrib["frameDuration"] == "1001/60000s"
    assert fmt_el.attrib["width"] == "3840"
    seq_el = root_fcp.find(".//sequence")
    assert seq_el is not None
    assert seq_el.attrib["tcFormat"] == "DF"
    markers = root_fcp.findall(".//marker")
    assert len(markers) == 3
    assert any("<A & B>" in m.attrib["value"] for m in markers)
    assert "\x00" not in fcpxml_res["content"]

    xmeml_res = nle_export.generate_nle_export(
        fmt="xmeml",
        scope="highlights",
        media_path=mkv,
        probe_info=probe,
        chapters=chapters,
        highlights=highlights,
    )
    root_xml = ET.fromstring(xmeml_res["content"])
    assert root_xml.tag == "xmeml"
    assert root_xml.attrib["version"] == "4"
    clip_name = root_xml.findtext(".//clipitem/name")
    assert clip_name == "Clutch 1v4 <Insano> & Gritos"
    assert root_xml.findtext(".//sequence/rate/timebase") == "60"
    assert root_xml.findtext(".//sequence/rate/ntsc") == "TRUE"
    assert root_xml.findtext(".//file/pathurl", "").startswith("file://")


def test_edl_cmx3600_estrutura_de_linhas_e_fcm(tmp_path):
    mkv = tmp_path / "2026-12-10 - Partida.mkv"
    highlights = [
        {"start_sec": 60.0, "end_sec": 90.0, "title": "Jogada 1 | Insana"},
        {"start_sec": 120.0, "end_sec": 150.0, "title": "Jogada 2"},
    ]
    res = nle_export.generate_nle_export(
        fmt="edl",
        scope="selected",
        media_path=mkv,
        probe_info={"fps": 60.0, "duration": 600.0},
        highlights=highlights,
    )
    lines = res["content"].splitlines()
    assert lines[0].startswith("TITLE: ")
    assert lines[1] == "FCM: NON-DROP FRAME"
    assert "001  AX       V     C        00:01:00:00 00:01:30:00 01:00:00:00 01:00:30:00" in lines
    assert "002  AX       V     C        00:02:00:00 00:02:30:00 01:00:30:00 01:01:00:00" in lines
    assert f"* FROM CLIP NAME: {mkv.name}" in lines
    assert any("|M:Jogada 1 - Insana |D:1" in line for line in lines)
    assert res["count"] == 2


def test_resolve_csv_cabecalhos_e_protecao_contra_formula_injection(tmp_path):
    mkv = tmp_path / "2026-12-10 - Live.mkv"
    chapters = [
        {"timestamp": "00:00:00", "title": "=CMD|' /C calc'!A0", "note": "+1+1"},
        {"timestamp": "00:05:00", "title": "-Ataque surpresa", "note": "@SUM(A1:A5)"},
        {"timestamp": "00:10:00", "title": "Momento seguro", "note": "Normal"},
    ]
    res = nle_export.generate_nle_export(
        fmt="csv",
        scope="chapters",
        media_path=mkv,
        probe_info={"fps": 30.0, "duration": 900.0},
        chapters=chapters,
    )
    rows = list(csv.reader(io.StringIO(res["content"])))
    assert rows[0] == ["#", "Record In", "Record Out", "Duration", "Color", "Name", "Notes"]
    assert len(rows) == 4
    assert rows[1][1] == "01:00:00:00"
    assert rows[1][5].startswith("'=CMD")
    assert rows[1][6].startswith("'+1+1")
    assert rows[2][5].startswith("'-Ataque")
    assert rows[2][6].startswith("'@SUM")
    assert rows[3][5] == "Momento seguro"


# ---------------------------------------------------------------------------
# 3. Sondagem ffprobe com fallback seguro de 30 fps
# ---------------------------------------------------------------------------


def test_probe_media_for_nle_sucesso_e_fallback(tmp_path, monkeypatch):
    mkv = tmp_path / "teste.mkv"
    mkv.write_bytes(b"0")

    fake_json = json.dumps(
        {
            "format": {"duration": "3600.5"},
            "streams": [
                {
                    "codec_type": "video",
                    "width": 2560,
                    "height": 1440,
                    "avg_frame_rate": "60000/1001",
                },
                {"codec_type": "audio", "sample_rate": "48000", "channels": 2},
                {"codec_type": "audio", "sample_rate": "48000", "channels": 2},
            ],
        }
    )
    monkeypatch.setattr(
        lossless_media,
        "run_silent",
        lambda *a, **kw: SimpleNamespace(stdout=fake_json, returncode=0),
    )
    info = lossless_media.probe_media_for_nle(mkv, fallback_duration=100.0)
    assert info["fps"] == pytest.approx(59.94, abs=0.01)
    assert info["width"] == 2560
    assert info["height"] == 1440
    assert info["duration"] == pytest.approx(3600.5)
    assert info["audio_tracks"] == 2

    def _fail(*_a, **_kw):
        raise FileNotFoundError("ffprobe ausente")

    monkeypatch.setattr(lossless_media, "run_silent", _fail)
    fallback = lossless_media.probe_media_for_nle(mkv, fallback_duration=420.0)
    assert fallback["fps"] == 30.0
    assert fallback["width"] == 1920
    assert fallback["height"] == 1080
    assert fallback["duration"] == 420.0
    assert fallback["audio_tracks"] == 1


# ---------------------------------------------------------------------------
# 4. Endpoint POST /api/nle/export/{video_id}
# ---------------------------------------------------------------------------


def _seed_video(tmp_path: Path, monkeypatch, *, data: dict | None) -> tuple[int, Path]:
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(exist_ok=True)
    mkv = obs_dir / "2026-12-10 - Overwatch 2.mkv"
    mkv.write_bytes(b"original-mkv-bytes")

    db_path = tmp_path / "studio.db"
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(database, "DB_PATH", db_path)
    database.init_db()

    with database.get_connection() as conn:
        cur = conn.execute(
            """
            INSERT INTO videos (filename, file_path, file_size_bytes, mtime, status, duration_sec)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                mkv.name,
                str(mkv),
                mkv.stat().st_size,
                1700000000.0,
                "unprocessed",
                1800.0,
            ),
        )
        video_id = int(cur.lastrowid)
        conn.commit()
    if data is not None:
        database.save_video_result(video_id, "Overwatch 2", 1800.0, "", "", data)

    monkeypatch.setattr(
        "app.routers.media.probe_media_for_nle",
        lambda _p, fallback_duration=0.0: {
            "fps": 60.0,
            "fps_num": 60,
            "fps_den": 1,
            "width": 1920,
            "height": 1080,
            "duration": fallback_duration or 1800.0,
            "audio_tracks": 2,
            "audio_sample_rate": 48000,
            "audio_channels": 2,
        },
    )
    return video_id, mkv


def test_endpoint_nle_exige_csrf_e_retorna_404_sem_dados(tmp_path, monkeypatch):
    video_id, _ = _seed_video(tmp_path, monkeypatch, data=None)
    client = TestClient(main.app)

    # Sem X-Banido-Token -> 403
    r_unauth = client.post(f"/api/nle/export/{video_id}", json={"format": "fcpxml", "scope": "both"})
    assert r_unauth.status_code == 403

    # Com token mas sem capítulos/melhores momentos -> 404 em português
    headers = {"X-Banido-Token": main.API_AUTH_TOKEN}
    r_empty = client.post(
        f"/api/nle/export/{video_id}",
        headers=headers,
        json={"format": "fcpxml", "scope": "both", "delivery": "sidecar"},
    )
    assert r_empty.status_code == 404
    detail = r_empty.json()["detail"].lower()
    assert "capítulos" in detail or "melhores momentos" in detail


def test_endpoint_nle_sidecar_e_download_todos_formatos_e_limites_ajustados(tmp_path, monkeypatch):
    ai_data = {
        "chapters": [
            {"timestamp": "00:00:00", "title": "Abertura"},
            {"timestamp": "00:10:00", "title": "Partida 1"},
        ],
        "highlights": [
            {"start": "00:12:30", "end": "00:13:45", "title": "Ultimates no ponto B"},
        ],
    }
    video_id, mkv = _seed_video(tmp_path, monkeypatch, data=ai_data)
    client = TestClient(main.app)
    headers = {"X-Banido-Token": main.API_AUTH_TOKEN}

    # Sidecar em todos os 4 formatos
    expected_exts = {"edl": "edl", "fcpxml": "fcpxml", "xmeml": "xml", "csv": "csv"}
    for fmt, ext in expected_exts.items():
        r = client.post(
            f"/api/nle/export/{video_id}",
            headers=headers,
            json={"format": fmt, "scope": "both", "delivery": "sidecar"},
        )
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["success"] is True
        assert body["filename"] == f"{mkv.stem} - timeline.{ext}"
        assert body["count"] == 3
        assert body["fps"] == 60.0
        out_file = Path(body["path"])
        assert out_file.is_file()
        assert out_file.parent == mkv.parent

    # O arquivo MKV original permanece intacto
    assert mkv.read_bytes() == b"original-mkv-bytes"

    # Modo download com limites ajustados (-5s / +5s) pelo usuário em scope="selected"
    adjusted_items = [
        {"start_sec": 745.0, "end_sec": 830.0, "title": "Ultimates ajustado"},
    ]
    r_dl = client.post(
        f"/api/nle/export/{video_id}",
        headers=headers,
        json={
            "format": "edl",
            "scope": "selected",
            "items": adjusted_items,
            "delivery": "download",
        },
    )
    assert r_dl.status_code == 200
    assert "text/plain" in r_dl.headers["content-type"]
    assert "attachment;" in r_dl.headers["content-disposition"]
    assert r_dl.headers["x-nle-count"] == "1"
    assert r_dl.headers["x-nle-fps"] == "60"
    # 745s = 00:12:25:00 e 830s = 00:13:50:00
    assert "00:12:25:00 00:13:50:00" in r_dl.text
    assert "Ultimates ajustado" in r_dl.text


# ---------------------------------------------------------------------------
# 5. Integração JS: cut_batch.js envia limites ajustados e atualiza escopo
# ---------------------------------------------------------------------------


def test_frontend_nle_le_limites_ajustados_de_cut_batch():
    cut_batch_js = (Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "cut_batch.js").read_text(
        encoding="utf-8"
    )
    script = f"""
const elements = new Map();
function mkEl(id, value = "") {{
    const el = {{
        id, value, textContent: "", disabled: false, hidden: true, className: "",
        listeners: {{}},
        addEventListener(type, fn) {{ (this.listeners[type] ||= []).push(fn); }},
        replaceChildren() {{}},
    }};
    elements.set(id, el);
    return el;
}}
const btnBatch = mkEl("btn-batch-export");
const optSel = mkEl("nle-scope-selected-opt");
const optAll = mkEl("nle-scope-highlights-opt");
const fmtSel = mkEl("nle-format-select", "fcpxml");
const scopeSel = mkEl("nle-scope-select", "selected");
const fbEl = mkEl("nle-export-feedback");

global.document = {{
    hidden: false,
    getElementById: (id) => elements.get(id) || null,
    addEventListener: () => {{}},
}};
global.activeVideoId = 42;
let capturedCall = null;
global.apiJson = async (url, opts) => {{
    capturedCall = {{ url, opts }};
    return {{ success: true, path: "/obs/video - timeline.fcpxml", filename: "video - timeline.fcpxml", count: 1, fps: 60 }};
}};
global.showToast = () => {{}};

{cut_batch_js}

let s1 = 750, e1 = 825;
const cb1 = {{ checked: true, addEventListener: () => {{}} }};
const cb2 = {{ checked: false, addEventListener: () => {{}} }};
registerBatchCard(cb1, () => ({{ startSec: s1, endSec: e1 }}), () => "Jogada ajustada");
registerBatchCard(cb2, () => ({{ startSec: 900, endSec: 950 }}), () => "Outra jogada");
// Simula cliques -5s no início e +5s no fim
s1 -= 5;
e1 += 5;
updateBatchButton();

(async () => {{
    await exportNleFromMoments("sidecar");
    console.log(JSON.stringify({{
        optSelText: optSel.textContent,
        optAllText: optAll.textContent,
        capturedCall,
        fbText: fbEl.textContent,
        fbHidden: fbEl.hidden,
    }}));
}})();
"""
    res = subprocess.run(["node"], input=script, text=True, encoding="utf-8", capture_output=True, check=True)
    out = json.loads(res.stdout.strip())
    assert out["optSelText"] == "Selecionados (1)"
    assert out["optAllText"] == "Todos os momentos (2)"
    assert out["capturedCall"]["url"] == "/api/nle/export/42"
    assert out["capturedCall"]["opts"]["body"]["format"] == "fcpxml"
    assert out["capturedCall"]["opts"]["body"]["scope"] == "selected"
    assert out["capturedCall"]["opts"]["body"]["items"] == [
        {"start_sec": 745, "end_sec": 830, "title": "Jogada ajustada"}
    ]
    assert "video - timeline.fcpxml" in out["fbText"]
    assert out["fbHidden"] is False
