"""Testes da remoção opcional de silêncios com FFmpeg silencedetect na exportação de cortes."""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import app.config as app_config
import app.lossless_media as lm
import app.silence_trim as st
from app import cut_batch
from app.audio_pipeline import YOUTUBE_GOLD_FILTER_MULTI, YOUTUBE_GOLD_FILTER_SINGLE
from app.database import get_connection
from app.main import API_AUTH_TOKEN, app

client = TestClient(app, raise_server_exceptions=False)
HEADERS = {"X-Banido-Token": API_AUTH_TOKEN}
STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _criar_video_db(tmp_path: Path) -> tuple[int, Path]:
    nome = f"silence_{uuid.uuid4().hex[:8]}.mkv"
    arq = tmp_path / nome
    arq.write_bytes(b"fake-mkv-data")
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status, file_size_bytes, duration_sec) VALUES (?, ?, 'completed', ?, ?)",
        (nome, str(arq), 200 * 1024**2, 300.0),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid, arq


def _source_info(streams: int = 6, *, normalized: bool = False, duration: float = 120.0) -> dict:
    return {
        "audio_streams": streams,
        "video_streams": 1,
        "duration": duration,
        "is_normalized": normalized,
        "norm_tag": "youtube_gold_v1" if normalized else "",
        "has_original_backup": False,
        "original_backup_index": None,
        "audio_codecs": ["aac"] * streams,
        "audio_channels": [2] * streams,
    }


def test_parse_silencedetect_output_multiplas_pausas_e_pausa_aberta_no_fim():
    stderr = "\n".join(
        [
            "[silencedetect @ 0x1] silence_start: 3.500",
            "[silencedetect @ 0x1] silence_end: 6.250 | silence_duration: 2.750",
            "[silencedetect @ 0x1] silence_start: 12.0",
            "[silencedetect @ 0x1] silence_end: 14.5 | silence_duration: 2.5",
            "[silencedetect @ 0x1] silence_start: 18.0",
        ]
    )
    parsed = st.parse_silencedetect_output(stderr, total_duration=20.0)
    assert parsed == [(3.5, 6.25), (12.0, 14.5), (18.0, 20.0)]


def test_parse_silencedetect_output_vazio_e_limites():
    assert st.parse_silencedetect_output("", total_duration=20.0) == []
    stderr = "\n".join(
        [
            "[silencedetect @ 0x1] silence_start: -1.0",
            "[silencedetect @ 0x1] silence_end: 2.5 | silence_duration: 3.5",
            "[silencedetect @ 0x1] silence_start: 2.0",
            "[silencedetect @ 0x1] silence_end: 25.0 | silence_duration: 23.0",
        ]
    )
    assert st.parse_silencedetect_output(stderr, total_duration=10.0) == [(0.0, 10.0)]


def test_compute_active_segments_aplica_margem_e_mescla_sobreposicoes():
    # Trecho de 20s com duas pausas: [4, 7] (3s) e [12, 15] (3s)
    active, pauses = st.compute_active_segments(
        [(4.0, 7.0), (12.0, 15.0)],
        total_duration=20.0,
        min_duration=1.0,
        margin_sec=0.2,
    )
    assert pauses == 2
    assert active == [
        pytest.approx((0.0, 4.2)),
        pytest.approx((6.8, 12.2)),
        pytest.approx((14.8, 20.0)),
    ]

    # Pausa curta de 0.3s com margem 0.2s de cada lado -> segmentos se sobrepõem e fundem
    merged, pauses_merged = st.compute_active_segments(
        [(5.0, 5.3)],
        total_duration=10.0,
        min_duration=0.2,
        margin_sec=0.2,
    )
    assert pauses_merged == 0
    assert merged == [(0.0, 10.0)]


def test_compute_active_segments_ignora_pausa_abaixo_do_minimo_e_detecta_tudo_silencioso():
    active, pauses = st.compute_active_segments([(3.0, 3.6)], total_duration=10.0, min_duration=1.0, margin_sec=0.2)
    assert pauses == 0
    assert active == [(0.0, 10.0)]

    empty_active, empty_pauses = st.compute_active_segments(
        [(0.0, 10.0)], total_duration=10.0, min_duration=1.0, margin_sec=0.2
    )
    assert empty_active == []
    assert empty_pauses == 1


def test_remove_silence_false_nao_executa_silencedetect_e_preserva_lossless(tmp_path, monkeypatch):
    captured: list[list[str]] = []
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda _p: _source_info(streams=2, normalized=True))
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: captured.append(cmd))
    monkeypatch.setattr(lm, "verify_clip", lambda *a, **k: {"status": "ok", "message": "Corte conferido."})

    res = lm.export_lossless_highlight(
        tmp_path / "2026-01-01 10-00-00.mkv",
        10.0,
        30.0,
        "Original",
        remove_silence=False,
    )

    assert res["success"] is True
    assert len(captured) == 1
    cmd = captured[0]
    assert "-c:v" in cmd and cmd[cmd.index("-c:v") + 1] == "copy"
    assert not any("silencedetect" in str(arg) for arg in cmd)


@pytest.mark.parametrize("stream_count", [1, 2, 6])
def test_remove_silence_lossless_16_9_usa_copy_concat_limpa_temp_e_verifica(tmp_path, monkeypatch, stream_count):
    temp_dir = tmp_path / "tmp"
    clips_dir = tmp_path / "Cortes"
    monkeypatch.setattr(app_config, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(lm, "CLIPS_DIR", clips_dir)
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda _p: _source_info(streams=stream_count, normalized=False))

    captured: list[list[str]] = []
    verify_calls: list[tuple] = []
    silence_stderr = (
        "[silencedetect @ 0x1] silence_start: 5.0\n"
        "[silencedetect @ 0x1] silence_end: 9.0 | silence_duration: 4.0\n"
        "[silencedetect @ 0x1] silence_start: 14.0\n"
        "[silencedetect @ 0x1] silence_end: 17.0 | silence_duration: 3.0\n"
    )

    def _fake_run_silent(cmd, **kw):
        captured.append(list(cmd))
        if any("silencedetect" in str(a) for a in cmd):
            return SimpleNamespace(returncode=0, stdout="", stderr=silence_stderr)
        out_path = Path(cmd[-1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"fake-segment-or-clip")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    def _fake_verify(clip_path, expected_dur, expected_tracks, expected_dimensions=None):
        verify_calls.append((clip_path, expected_dur, expected_tracks, expected_dimensions))
        return {"status": "ok", "message": "Corte conferido."}

    monkeypatch.setattr(st, "run_silent", _fake_run_silent)
    monkeypatch.setattr(st, "verify_clip", _fake_verify)

    res = lm.export_lossless_highlight(
        tmp_path / "2026-01-01 10-00-00.mkv",
        10.0,
        30.0,
        f"SemPausas_{stream_count}",
        boost_discord=True,
        keep_all_tracks=(stream_count > 1),
        exact_cut=False,
        orientation="16_9",
        container="mkv",
        remove_silence=True,
        silence_noise_db=-35.0,
        silence_min_duration=1.0,
        silence_margin_sec=0.2,
    )

    assert res["success"] is True
    assert res["remove_silence"] is True
    assert res["silence_fallback"] is False
    assert res["silence_pauses_removed"] == 2
    # 20s total - 7s de pausas + 4*0.2s de margens = 13.8s ativo, 6.2s removidos
    assert res["duration"] == pytest.approx(13.8, abs=0.05)
    assert res["silence_removed_sec"] == pytest.approx(6.2, abs=0.05)
    assert res["exact_cut"] is False

    # 1 detecção + 3 segmentos + 1 concat = 5 comandos FFmpeg
    assert len(captured) == 5
    detect_cmd = captured[0]
    assert "-map" in detect_cmd and detect_cmd[detect_cmd.index("-map") + 1] == "0:a:0"
    assert any("silencedetect=noise=-35.0dB:d=1.00" in str(a) for a in detect_cmd)

    seg_cmds = captured[1:4]
    expected_gold = YOUTUBE_GOLD_FILTER_MULTI if stream_count >= 3 else YOUTUBE_GOLD_FILTER_SINGLE
    for seg_cmd in seg_cmds:
        assert seg_cmd[seg_cmd.index("-c:v") + 1] == "copy"
        assert expected_gold in seg_cmd[seg_cmd.index("-filter_complex") + 1]

    concat_cmd = captured[4]
    assert "-f" in concat_cmd and concat_cmd[concat_cmd.index("-f") + 1] == "concat"
    assert "-c" in concat_cmd and concat_cmd[concat_cmd.index("-c") + 1] == "copy"

    # verify_clip recebeu a soma das durações ativas e as faixas esperadas
    assert len(verify_calls) == 1
    assert verify_calls[0][1] == pytest.approx(13.8, abs=0.05)
    assert verify_calls[0][2] == (stream_count if stream_count > 1 else 1)

    # Diretório temporário foi limpo em TEMP_DIR
    assert list(temp_dir.glob("silence_trim_*")) == []


@pytest.mark.parametrize(
    ("orientation", "exact_cut", "expected_dims"),
    [
        ("16_9", True, None),
        ("9_16", False, (1080, 1920)),
    ],
)
def test_remove_silence_exato_ou_9_16_usa_libx264_crf16_e_trim_concat(
    tmp_path, monkeypatch, orientation, exact_cut, expected_dims
):
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda _p: _source_info(streams=6, normalized=False))

    captured: list[list[str]] = []
    verify_calls: list[tuple] = []
    silence_stderr = (
        "[silencedetect @ 0x1] silence_start: 4.0\n[silencedetect @ 0x1] silence_end: 8.0 | silence_duration: 4.0\n"
    )

    def _fake_run_silent(cmd, **kw):
        captured.append(list(cmd))
        if any("silencedetect" in str(a) for a in cmd):
            return SimpleNamespace(returncode=0, stdout="", stderr=silence_stderr)
        out_path = Path(cmd[-1])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(b"fake-encoded")
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(st, "run_silent", _fake_run_silent)
    monkeypatch.setattr(
        st,
        "verify_clip",
        lambda path, dur, tracks, expected_dimensions=None: (
            verify_calls.append((dur, tracks, expected_dimensions)),
            {"status": "ok", "message": "Corte conferido."},
        )[1],
    )

    res = lm.export_lossless_highlight(
        tmp_path / "src.mkv",
        20.0,
        35.0,
        "Exato",
        boost_discord=True,
        keep_all_tracks=True,
        exact_cut=exact_cut,
        orientation=orientation,
        container="mkv",
        remove_silence=True,
    )

    assert res["success"] is True
    assert res["exact_cut"] is True
    assert res["silence_pauses_removed"] == 1
    assert len(captured) == 2
    encode_cmd = captured[1]
    assert encode_cmd[encode_cmd.index("-c:v") + 1] == "libx264"
    assert encode_cmd[encode_cmd.index("-crf") + 1] == "16"
    assert encode_cmd[encode_cmd.index("-pix_fmt") + 1] == "yuv420p"
    fc = encode_cmd[encode_cmd.index("-filter_complex") + 1]
    assert "trim=start=" in fc
    assert "atrim=start=" in fc
    assert "concat=n=2:v=1:a=6" in fc
    assert verify_calls[0][2] == expected_dims


@pytest.mark.parametrize(
    ("stderr_text", "expected_snippet"),
    [
        ("", "Nenhuma pausa longa"),
        (
            "[silencedetect @ 0x1] silence_start: 0.0\n[silencedetect @ 0x1] silence_end: 15.0 | silence_duration: 15.0\n",
            "inteiro pareceu silencioso",
        ),
    ],
)
def test_remove_silence_fallback_seguro_sem_pausas_ou_tudo_silencioso(
    tmp_path, monkeypatch, stderr_text, expected_snippet
):
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda _p: _source_info(streams=2, normalized=True))

    lm_cmds: list[list[str]] = []
    monkeypatch.setattr(
        st,
        "run_silent",
        lambda cmd, **kw: SimpleNamespace(returncode=0, stdout="", stderr=stderr_text),
    )
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: lm_cmds.append(list(cmd)))
    monkeypatch.setattr(lm, "verify_clip", lambda *a, **k: {"status": "ok", "message": "Corte conferido."})

    res = lm.export_lossless_highlight(
        tmp_path / "src.mkv",
        10.0,
        25.0,
        "Fallback",
        remove_silence=True,
    )

    assert res["success"] is True
    assert res["remove_silence"] is True
    assert res["silence_fallback"] is True
    assert res["silence_removed_sec"] == 0.0
    assert res["silence_pauses_removed"] == 0
    assert expected_snippet in res["silence_notice"]
    # Caiu para o exportador contínuo padrão (-c:v copy, sem concat)
    assert len(lm_cmds) == 1
    assert lm_cmds[0][lm_cmds[0].index("-c:v") + 1] == "copy"


def test_remove_silence_limpa_temporarios_em_erro_ffmpeg(tmp_path, monkeypatch):
    temp_dir = tmp_path / "tmp"
    monkeypatch.setattr(app_config, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda _p: _source_info(streams=1, normalized=True))

    silence_stderr = (
        "[silencedetect @ 0x1] silence_start: 3.0\n[silencedetect @ 0x1] silence_end: 6.0 | silence_duration: 3.0\n"
    )
    call_idx = 0

    def _fail_on_second(cmd, **kw):
        nonlocal call_idx
        call_idx += 1
        if call_idx == 1:
            return SimpleNamespace(returncode=0, stdout="", stderr=silence_stderr)
        raise subprocess.CalledProcessError(1, cmd, stderr=b"erro simulado no ffmpeg")

    monkeypatch.setattr(st, "run_silent", _fail_on_second)

    res = lm.export_lossless_highlight(
        tmp_path / "src.mkv",
        0.0,
        10.0,
        "FalhaTemp",
        remove_silence=True,
    )

    assert res["success"] is False
    assert "erro simulado" in res["error"]
    assert list(temp_dir.glob("silence_trim_*")) == []


def test_rotas_cut_e_cut_batch_encaminham_parametros_de_silencio(tmp_path, monkeypatch):
    vid, _arq = _criar_video_db(tmp_path)
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *a, **k: None)
    cut_batch._JOBS.clear()

    single_kwargs: dict = {}

    def _fake_single(mkv_path, start_sec, end_sec, title, **kwargs):
        single_kwargs.update(kwargs)
        return {
            "success": True,
            "filename": "corte.mkv",
            "clip_path": str(tmp_path / "corte.mkv"),
            "duration": 10.0,
            "remove_silence": kwargs.get("remove_silence", False),
            "silence_removed_sec": 3.2,
            "silence_pauses_removed": 2,
            "silence_fallback": False,
        }

    monkeypatch.setattr("app.routers.media.export_lossless_highlight", _fake_single)
    resp = client.post(
        "/api/cut",
        headers=HEADERS,
        json={
            "video_id": vid,
            "start_sec": 10.0,
            "end_sec": 25.0,
            "title": "Jogada",
            "remove_silence": True,
            "silence_noise_db": -45.0,
            "silence_min_duration": 1.5,
            "silence_margin_sec": 0.25,
        },
    )
    assert resp.status_code == 200
    assert single_kwargs["remove_silence"] is True
    assert single_kwargs["silence_noise_db"] == -45.0
    assert single_kwargs["silence_min_duration"] == 1.5
    assert single_kwargs["silence_margin_sec"] == 0.25

    # Validação de valor inválido
    bad_resp = client.post(
        "/api/cut",
        headers=HEADERS,
        json={
            "video_id": vid,
            "start_sec": 10.0,
            "end_sec": 25.0,
            "title": "Invalido",
            "remove_silence": True,
            "silence_min_duration": -1.0,
        },
    )
    assert bad_resp.status_code == 422

    # Lote encaminha os mesmos parâmetros até export_lossless_highlight
    batch_kwargs: dict = {}

    def _fake_batch_export(mkv_path, start_sec, end_sec, title, **kwargs):
        batch_kwargs.update(kwargs)
        return {
            "success": True,
            "filename": f"{title}.mkv",
            "clip_path": str(tmp_path / f"{title}.mkv"),
            "duration": 11.0,
            "verification": {"status": "ok", "message": "Corte conferido."},
            "remove_silence": True,
            "silence_removed_sec": 4.0,
            "silence_pauses_removed": 2,
            "silence_fallback": False,
        }

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", _fake_batch_export)
    monkeypatch.setattr(cut_batch, "inspect_mkv_audio_norm", lambda _p: _source_info(streams=2))

    resp_batch = client.post(
        "/api/cut/batch",
        headers=HEADERS,
        json={
            "video_id": vid,
            "items": [{"start_sec": 5.0, "end_sec": 20.0, "title": "Lote1"}],
            "remove_silence": True,
            "silence_noise_db": -30.0,
            "silence_min_duration": 0.6,
            "silence_margin_sec": 0.2,
        },
    )
    assert resp_batch.status_code == 200
    job_id = resp_batch.json()["job_id"]
    deadline = time.time() + 5.0
    job = None
    while time.time() < deadline:
        job = cut_batch.get_job(job_id)
        if job and job["state"] != "running":
            break
        time.sleep(0.02)
    assert job is not None and job["state"] == "done"
    assert batch_kwargs["remove_silence"] is True
    assert batch_kwargs["silence_noise_db"] == -30.0
    assert batch_kwargs["silence_min_duration"] == 0.6
    assert batch_kwargs["silence_margin_sec"] == 0.2
    assert job["items"][0]["result"]["silence_removed_sec"] == 4.0
    assert job["items"][0]["result"]["silence_pauses_removed"] == 2
    cut_batch._JOBS.clear()


def test_ui_html_e_highlights_js_perfis_de_silencio():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="chk-remove-silence"' in html
    assert 'id="select-silence-profile"' in html
    assert 'id="help-remove-silence"' in html
    assert "Conservador para Discord baixo" in html

    highlights_src = (STATIC_DIR / "js" / "highlights.js").read_text(encoding="utf-8")
    script = f"""
const elements = {{
    "chk-remove-silence": {{ checked: false }},
    "select-silence-profile": {{ value: "padrao" }},
    "chk-keep-all-tracks": {{ checked: false }},
    "chk-exact-cut": {{ checked: false }},
    "select-name-pattern": {{ value: "padrao" }},
    "chk-group-subfolder": {{ checked: false }},
}};
const document = {{
    getElementById: (id) => elements[id] || null,
    querySelector: () => null,
    querySelectorAll: () => [],
}};
{highlights_src}
const off = getCutExportOptions();
elements["chk-remove-silence"].checked = true;
elements["select-silence-profile"].value = "conservador";
const cons = getCutExportOptions();
elements["select-silence-profile"].value = "agressivo";
const aggr = getCutExportOptions();
const msg = describeSilenceTrim({{ remove_silence: true, silence_removed_sec: 4.3, silence_pauses_removed: 2, silence_fallback: false }});
const fb = describeSilenceTrim({{ remove_silence: true, silence_fallback: true, silence_notice: "Nenhuma pausa longa encontrada." }});
console.log(JSON.stringify({{ off, cons, aggr, msg, fb }}));
"""
    res = subprocess.run(["node"], input=script, text=True, encoding="utf-8", capture_output=True, check=True)
    out = json.loads(res.stdout)
    assert out["off"]["remove_silence"] is False
    assert out["cons"]["remove_silence"] is True
    assert out["cons"]["silence_noise_db"] == -45.0
    assert out["cons"]["silence_min_duration"] == 1.5
    assert out["cons"]["silence_margin_sec"] == 0.2
    assert out["aggr"]["silence_noise_db"] == -30.0
    assert out["aggr"]["silence_min_duration"] == 0.6
    assert "2 pausas removidas" in out["msg"]
    assert "4,3s" in out["msg"]
    assert "Nenhuma pausa longa" in out["fb"]
