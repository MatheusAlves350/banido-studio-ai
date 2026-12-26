"""Testes para exportação desacoplada de orientação (16:9 / 9:16) e contêiner (MKV / MP4)."""

import shutil
import subprocess
import time
import uuid

import pytest
from fastapi.testclient import TestClient

import app.lossless_media as lm
import app.routers.media as media
from app import clip_preview, clip_verify, cut_batch
from app.audio_pipeline import YOUTUBE_GOLD_FILTER_MULTI, YOUTUBE_GOLD_FILTER_SINGLE
from app.database import get_connection
from app.main import API_AUTH_TOKEN, app

client = TestClient(app, raise_server_exceptions=False)
H = {"X-Banido-Token": API_AUTH_TOKEN}


def _criar_video_db(tmp_path):
    nome = f"orient_{uuid.uuid4().hex[:8]}.mkv"
    arq = tmp_path / nome
    arq.write_bytes(b"fake-mkv")
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status, file_size_bytes, duration_sec) VALUES (?, ?, 'completed', ?, ?)",
        (nome, str(arq), 500 * 1024**2, 600.0),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid, arq


def _gerar_mkv_teste(path, *, duration=6, width=320, height=180, audio_tracks=2, audio_codec="aac"):
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"testsrc=size={width}x{height}:rate=15:duration={duration}",
    ]
    for idx in range(audio_tracks):
        freq = 440 + idx * 220
        cmd.extend(["-f", "lavfi", "-i", f"sine=frequency={freq}:duration={duration}"])
    cmd.extend(["-map", "0:v"])
    for idx in range(audio_tracks):
        cmd.extend(["-map", f"{idx + 1}:a"])
    cmd.extend(["-c:v", "libx264", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", audio_codec, str(path)])
    subprocess.run(cmd, check=True)


def test_cmd_16_9_mp4_preserva_video_copy_e_faststart_com_audio_aac(tmp_path, monkeypatch):
    captured = []
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda _p: {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 120.0,
            "is_normalized": True,
            "norm_tag": "youtube_gold_v1",
            "has_original_backup": False,
            "original_backup_index": None,
            "audio_codecs": ["aac", "aac", "aac"],
            "audio_channels": [2, 2, 2],
        },
    )
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: captured.append(cmd))
    monkeypatch.setattr(lm, "verify_clip", lambda *a, **k: {"status": "ok", "message": "Corte conferido."})

    res = lm.export_lossless_highlight(
        tmp_path / "2026-01-01 10-00-00.mkv",
        10.0,
        25.0,
        "Jogada",
        boost_discord=True,
        keep_all_tracks=True,
        exact_cut=False,
        orientation="16_9",
        container="mp4",
    )

    assert res["success"] is True
    assert res["filename"].endswith(".mp4")
    assert res["orientation"] == "16_9"
    assert res["container"] == "mp4"
    cmd = captured[0]
    assert "-c:v" in cmd and cmd[cmd.index("-c:v") + 1] == "copy"
    assert "-c:a" in cmd and cmd[cmd.index("-c:a") + 1] == "copy"
    assert "-movflags" in cmd and cmd[cmd.index("-movflags") + 1] == "+faststart"
    assert "-filter_complex" not in cmd
    assert "0:a:0" in cmd and "0:a" not in cmd  # MP4 força faixa única


def test_cmd_16_9_mp4_converte_audio_incompativel_para_aac_320k_preservando_video_copy(tmp_path, monkeypatch):
    captured = []
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda _p: {
            "audio_streams": 1,
            "video_streams": 1,
            "duration": 60.0,
            "is_normalized": True,
            "norm_tag": "youtube_gold_v1",
            "has_original_backup": False,
            "original_backup_index": None,
            "audio_codecs": ["opus"],
            "audio_channels": [2],
        },
    )
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: captured.append(cmd))
    monkeypatch.setattr(lm, "verify_clip", lambda *a, **k: {"status": "ok", "message": "Corte conferido."})

    res = lm.export_lossless_highlight(
        tmp_path / "src.mkv",
        5.0,
        15.0,
        "OpusRemux",
        boost_discord=False,
        exact_cut=False,
        orientation="16_9",
        container="mp4",
    )

    assert res["success"] is True
    cmd = captured[0]
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert cmd[cmd.index("-c:a:0") + 1] == "aac"
    assert cmd[cmd.index("-b:a:0") + 1] == "320k"
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"


def test_cmd_16_9_mp4_com_normalizacao_ativa_mantem_video_copy(tmp_path, monkeypatch):
    captured = []
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda _p: {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 60.0,
            "is_normalized": False,
            "norm_tag": "",
            "has_original_backup": False,
            "original_backup_index": None,
            "audio_codecs": ["aac", "aac", "aac"],
            "audio_channels": [2, 2, 2],
        },
    )
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: captured.append(cmd))
    monkeypatch.setattr(lm, "verify_clip", lambda *a, **k: {"status": "ok", "message": "Corte conferido."})

    res = lm.export_lossless_highlight(
        tmp_path / "src.mkv",
        5.0,
        15.0,
        "NormMP4",
        boost_discord=True,
        keep_all_tracks=True,
        exact_cut=False,
        orientation="16_9",
        container="mp4",
    )

    assert res["success"] is True
    cmd = captured[0]
    assert cmd[cmd.index("-c:v") + 1] == "copy"
    assert YOUTUBE_GOLD_FILTER_MULTI in cmd[cmd.index("-filter_complex") + 1]
    assert cmd[cmd.index("-movflags") + 1] == "+faststart"
    assert "0:a:1" not in cmd  # MP4 sempre faixa única


def test_cmd_9_16_combina_filtro_video_com_youtube_gold_e_crf16(tmp_path, monkeypatch):
    captured = []
    verify_calls = []
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda _p: {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 60.0,
            "is_normalized": False,
            "norm_tag": "",
            "has_original_backup": False,
            "original_backup_index": None,
            "audio_codecs": ["aac", "aac", "aac"],
            "audio_channels": [2, 2, 2],
        },
    )
    monkeypatch.setattr(lm, "run_silent", lambda cmd, **kw: captured.append(cmd))
    monkeypatch.setattr(
        lm,
        "verify_clip",
        lambda path, dur, tracks, expected_dimensions=None: (
            verify_calls.append((tracks, expected_dimensions)) or {"status": "ok", "message": "Corte conferido."}
        ),
    )

    res = lm.export_lossless_highlight(
        tmp_path / "src.mkv",
        10.0,
        20.0,
        "SplitMKV",
        boost_discord=True,
        keep_all_tracks=True,
        exact_cut=False,
        orientation="9_16",
        container="mkv",
        vertical_layout="split_screen",
        cam_corner="bottom_right",
    )

    assert res["success"] is True
    assert res["filename"].endswith(".mkv")
    assert res["exact_cut"] is True
    cmd = captured[0]
    assert cmd[cmd.index("-c:v") + 1] == "libx264"
    assert cmd[cmd.index("-crf") + 1] == "16"
    assert cmd[cmd.index("-pix_fmt") + 1] == "yuv420p"
    fc = cmd[cmd.index("-filter_complex") + 1]
    assert "vstack=inputs=2" in fc
    assert "iw-iw/3:ih-ih/3" in fc
    assert YOUTUBE_GOLD_FILTER_MULTI in fc
    assert "[vout]" in cmd and "[aout]" in cmd
    assert "0:a:1" in cmd and "0:a:2" in cmd  # MKV preserva todas as faixas mesmo em 9:16
    assert "-movflags" not in cmd
    assert verify_calls == [(3, (1080, 1920))]


@pytest.mark.parametrize(
    (
        "already_normalized",
        "boost_discord",
        "stream_count",
        "primary_audio_codec",
        "primary_audio_channels",
        "keep_all_tracks",
        "exact_cut",
        "orientation",
        "container",
    ),
    [
        # Normalizado, 16:9, MKV, copy puro com todas as faixas
        (True, True, 3, "aac", 2, True, False, "16_9", "mkv"),
        # Normalizado, 16:9, MKV, exact_cut=True -> recodifica vídeo (-crf 16) e faixas extras com 192k
        (True, True, 3, "aac", 2, True, True, "16_9", "mkv"),
        # Normalizado, 16:9, MP4, áudio AAC estéreo -> copy puro e faixa única com faststart
        (True, True, 3, "aac", 2, True, False, "16_9", "mp4"),
        # Normalizado, 16:9, MP4, áudio multicanal -> transcodifica Faixa 1 para AAC estéreo e mantém -c:v copy
        (True, True, 2, "aac", 6, False, False, "16_9", "mp4"),
        # Normalizado, 9:16, MKV, keep_all_tracks=True -> vídeo vertical + faixas extras 192k
        (True, True, 3, "aac", 2, True, False, "9_16", "mkv"),
        # Não normalizado, boost_discord=False, 16:9, MKV -> sem filtro YouTube Gold, stream copy
        (False, False, 3, "aac", 2, False, False, "16_9", "mkv"),
        # Não normalizado, 16:9, MKV, 3 faixas, keep_all_tracks=True -> YOUTUBE_GOLD_FILTER_MULTI + copy extras
        (False, True, 3, "aac", 2, True, False, "16_9", "mkv"),
        # Não normalizado, 16:9, MKV, 2 faixas, exact_cut=True, keep_all_tracks=True -> SINGLE + aac extras
        (False, True, 2, "aac", 2, True, True, "16_9", "mkv"),
        # Não normalizado, 16:9, MP4, 3 faixas, keep_all_tracks=True -> MULTI + força faixa única + faststart
        (False, True, 3, "aac", 2, True, False, "16_9", "mp4"),
        # Não normalizado, 9:16, MKV, 3 faixas, keep_all_tracks=True -> vídeo;MULTI + aac extras + crf 16
        (False, True, 3, "aac", 2, True, False, "9_16", "mkv"),
        # Não normalizado, 9:16, MP4, 1 faixa -> vídeo;SINGLE + faststart + crf 16
        (False, True, 1, "aac", 2, False, False, "9_16", "mp4"),
    ],
)
def test_build_highlight_ffmpeg_cmd_combinacoes_fluxo_unificado(
    tmp_path,
    already_normalized,
    boost_discord,
    stream_count,
    primary_audio_codec,
    primary_audio_channels,
    keep_all_tracks,
    exact_cut,
    orientation,
    container,
):
    src = tmp_path / "2026-01-01 10-00-00.mkv"
    out = tmp_path / f"corte.{container}"

    cmd = lm._build_highlight_ffmpeg_cmd(
        mkv_path=src,
        output_clip_path=out,
        start_sec=10.0,
        dur=15.0,
        stream_count=stream_count,
        already_normalized=already_normalized,
        boost_discord=boost_discord,
        primary_audio_codec=primary_audio_codec,
        primary_audio_channels=primary_audio_channels,
        keep_all_tracks=keep_all_tracks,
        exact_cut=exact_cut,
        orientation=orientation,
        container=container,
    )

    reencode = orientation == "9_16" or exact_cut
    effective_keep_all = keep_all_tracks and container == "mkv"
    apply_norm = not already_normalized and boost_discord

    # Cabeçalho, seek e rodapé unificados
    assert cmd[:2] == ["ffmpeg", "-y"]
    if reencode:
        assert cmd[2:8] == ["-ss", "6.00", "-i", str(src), "-ss", "4.00"]
        assert cmd[cmd.index("-c:v") : cmd.index("-c:v") + 8] == [
            "-c:v",
            "libx264",
            "-preset",
            "fast",
            "-crf",
            "16",
            "-pix_fmt",
            "yuv420p",
        ]
    else:
        assert cmd[2:6] == ["-ss", "10.00", "-i", str(src)]
        assert cmd[cmd.index("-c:v") : cmd.index("-c:v") + 2] == ["-c:v", "copy"]

    assert cmd[cmd.index("-t") + 1] == "15.00"
    assert cmd[-1] == str(out)
    assert "-avoid_negative_ts" in cmd and cmd[cmd.index("-avoid_negative_ts") + 1] == "make_zero"
    if container == "mp4":
        assert cmd[-3:-1] == ["-movflags", "+faststart"]
    else:
        assert "-movflags" not in cmd

    # Filtros combinados (vídeo 9:16 e/ou normalização YouTube Gold)
    expected_audio_filter = None
    if apply_norm:
        expected_audio_filter = YOUTUBE_GOLD_FILTER_MULTI if stream_count >= 3 else YOUTUBE_GOLD_FILTER_SINGLE
    if orientation == "9_16" or expected_audio_filter:
        fc = cmd[cmd.index("-filter_complex") + 1]
        if orientation == "9_16":
            assert "[vout]" in fc
            assert cmd[cmd.index("-map") + 1] == "[vout]"
        else:
            assert cmd[cmd.index("-map") + 1] == "0:v:0"
        if expected_audio_filter:
            assert expected_audio_filter in fc
    else:
        assert "-filter_complex" not in cmd
        assert cmd[cmd.index("-map") + 1] == "0:v:0"

    # Áudio principal e faixas extras
    if apply_norm:
        assert "[aout]" in cmd
        assert cmd[cmd.index("-c:a:0") : cmd.index("-c:a:0") + 8] == list(lm._PRIMARY_AAC_ARGS)
        if effective_keep_all and stream_count > 1:
            expected_extra_codec = "aac" if reencode else "copy"
            for idx in range(1, stream_count):
                assert f"0:a:{idx}" in cmd
                pos = cmd.index(f"-c:a:{idx}")
                assert cmd[pos : pos + 2] == [f"-c:a:{idx}", expected_extra_codec]
        else:
            assert "0:a:1" not in cmd
    else:
        assert "[aout]" not in cmd
        expected_audio_map = "0:a" if effective_keep_all else "0:a:0"
        assert expected_audio_map in cmd
        mp4_needs_transcode = container == "mp4" and (primary_audio_codec != "aac" or primary_audio_channels > 2)
        if reencode or mp4_needs_transcode:
            assert cmd[cmd.index("-c:a:0") : cmd.index("-c:a:0") + 8] == list(lm._PRIMARY_AAC_ARGS)
        else:
            assert cmd[cmd.index("-c:a") : cmd.index("-c:a") + 2] == ["-c:a", "copy"]
        if reencode and effective_keep_all and stream_count > 1:
            for idx in range(1, stream_count):
                pos = cmd.index(f"-c:a:{idx}")
                assert cmd[pos : pos + 4] == [f"-c:a:{idx}", "aac", f"-b:a:{idx}", "192k"]
        else:
            assert "-c:a:1" not in cmd


def test_clip_verify_valida_dimensoes_9_16():
    probe_vertical = {
        "duration": 10.0,
        "video_streams": 1,
        "audio_streams": 1,
        "video_start": 0.0,
        "audio_start": 0.0,
        "width": 1080,
        "height": 1920,
    }
    ok = clip_verify.evaluate_clip(probe_vertical, 10.0, 1, expected_dimensions=(1080, 1920))
    assert ok["status"] == "ok"
    assert ok["width"] == 1080 and ok["height"] == 1920

    errado = clip_verify.evaluate_clip(
        {**probe_vertical, "width": 1920, "height": 1080},
        10.0,
        1,
        expected_dimensions=(1080, 1920),
    )
    assert errado["status"] == "bad"
    assert "1080x1920" in errado["message"]


def test_api_cut_compatibilidade_e_novos_campos(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        media,
        "export_lossless_highlight",
        lambda *a, **k: calls.append(k) or {"success": True, "filename": f"c.{k.get('container', 'mkv')}"},
    )
    monkeypatch.setattr(cut_batch, "free_bytes", lambda _d: None)
    vid, _ = _criar_video_db(tmp_path)

    # Sem os novos campos: mantém padrão retrocompatível 16_9 + mkv
    r_default = client.post(
        "/api/cut",
        headers=H,
        json={"video_id": vid, "start_sec": 5, "end_sec": 20, "title": "Padrao"},
    )
    assert r_default.status_code == 200
    assert calls[-1]["orientation"] == "16_9"
    assert calls[-1]["container"] == "mkv"
    assert calls[-1]["vertical_layout"] == "center_crop"
    assert calls[-1]["cam_corner"] == "top_left"

    # Com os novos campos preenchidos
    r_vert = client.post(
        "/api/cut",
        headers=H,
        json={
            "video_id": vid,
            "start_sec": 5,
            "end_sec": 20,
            "title": "Vertical",
            "orientation": "9_16",
            "container": "mp4",
            "vertical_layout": "blur_pad",
            "cam_corner": "top_right",
        },
    )
    assert r_vert.status_code == 200
    assert calls[-1]["orientation"] == "9_16"
    assert calls[-1]["container"] == "mp4"
    assert calls[-1]["vertical_layout"] == "blur_pad"
    assert calls[-1]["cam_corner"] == "top_right"

    # Valores inválidos são rejeitados com 422
    r_bad = client.post(
        "/api/cut",
        headers=H,
        json={"video_id": vid, "start_sec": 5, "end_sec": 20, "title": "Bad", "container": "avi"},
    )
    assert r_bad.status_code == 422


def test_api_cut_batch_propaga_orientacao_e_container(tmp_path, monkeypatch):
    cut_batch._JOBS.clear()
    monkeypatch.setattr(cut_batch, "check_free_space", lambda *a, **k: None)
    seen = []

    def _fake_export(mkv, s, e, title, **kw):
        seen.append((title, kw))
        return {
            "success": True,
            "filename": f"{title}.{kw['container']}",
            "clip_path": str(tmp_path / f"{title}.{kw['container']}"),
            "duration": e - s,
            "verification": {"status": "ok", "message": "Corte conferido."},
        }

    monkeypatch.setattr(cut_batch, "export_lossless_highlight", _fake_export)
    vid, _ = _criar_video_db(tmp_path)

    r = client.post(
        "/api/cut/batch",
        headers=H,
        json={
            "video_id": vid,
            "items": [
                {"start_sec": 10, "end_sec": 20, "title": "Um"},
                {"start_sec": 30, "end_sec": 45, "title": "Dois"},
            ],
            "orientation": "9_16",
            "container": "mp4",
            "vertical_layout": "split_screen",
            "cam_corner": "bottom_left",
        },
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]

    deadline = time.time() + 5
    while time.time() < deadline:
        job = cut_batch.get_job(job_id)
        if job and job["state"] != "running":
            break
        time.sleep(0.02)

    assert len(seen) == 2
    for _, kw in seen:
        assert kw["orientation"] == "9_16"
        assert kw["container"] == "mp4"
        assert kw["vertical_layout"] == "split_screen"
        assert kw["cam_corner"] == "bottom_left"
    cut_batch._JOBS.clear()


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg ausente")
def test_ffmpeg_real_16_9_mp4_remux_lossless(tmp_path, monkeypatch):
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    src = tmp_path / "2026-01-01 10-00-00.mkv"
    _gerar_mkv_teste(src, duration=8, width=320, height=180, audio_tracks=2, audio_codec="aac")

    res = lm.export_lossless_highlight(
        src,
        1.0,
        5.0,
        "RemuxMP4",
        boost_discord=False,
        keep_all_tracks=True,
        exact_cut=False,
        orientation="16_9",
        container="mp4",
    )
    assert res["success"], res
    assert res["filename"].endswith(".mp4")
    assert res["verification"]["status"] in ("ok", "warn")
    assert res["verification"]["audio_streams"] == 1
    assert res["verification"]["width"] == 320
    assert res["verification"]["height"] == 180


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg ausente")
@pytest.mark.parametrize(
    ("layout", "container", "keep_all", "expected_tracks"),
    [
        ("center_crop", "mp4", False, 1),
        ("blur_pad", "mp4", True, 1),
        ("split_screen", "mkv", True, 2),
    ],
)
def test_ffmpeg_real_9_16_layouts_em_mp4_e_mkv(tmp_path, monkeypatch, layout, container, keep_all, expected_tracks):
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "Cortes")
    src = tmp_path / "2026-01-01 10-00-00.mkv"
    _gerar_mkv_teste(src, duration=6, width=320, height=180, audio_tracks=2, audio_codec="aac")

    res = lm.export_lossless_highlight(
        src,
        1.0,
        4.0,
        f"Vert_{layout}_{container}",
        boost_discord=True,
        keep_all_tracks=keep_all,
        exact_cut=False,
        orientation="9_16",
        container=container,
        vertical_layout=layout,
        cam_corner="top_right",
    )
    assert res["success"], res
    assert res["filename"].endswith(f".{container}")
    assert res["verification"]["status"] == "ok", res["verification"]
    assert res["verification"]["width"] == 1080
    assert res["verification"]["height"] == 1920
    assert res["verification"]["audio_streams"] == expected_tracks


@pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg ausente")
def test_ffmpeg_real_preview_9_16(tmp_path):
    src = tmp_path / "src.mkv"
    _gerar_mkv_teste(src, duration=6, width=320, height=180, audio_tracks=1, audio_codec="aac")
    out = tmp_path / "previews" / "vert.mp4"
    ok = clip_preview.build_preview_proxy(
        src,
        1.0,
        4.0,
        out,
        orientation="9_16",
        vertical_layout="split_screen",
        cam_corner="bottom_left",
    )
    assert ok is True
    probe = clip_verify.probe_media(out)
    assert probe["width"] == clip_preview.PREVIEW_VERTICAL_WIDTH
    assert probe["height"] == clip_preview.PREVIEW_HEIGHT
