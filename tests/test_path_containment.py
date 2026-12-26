"""Testes de contenção de diretórios (CWE-22) no helper compartilhado e em todos os sinks de caminho."""

import os
import pytest
from fastapi import HTTPException

from app import config, diagnostics, security, worker_control
from app.routers import media, transcript, voices


def test_resolve_contained_path_permite_subdiretorios_e_bloqueia_fugas(tmp_path):
    root = tmp_path / "root"
    sub = root / "ano" / "mes"
    sub.mkdir(parents=True)
    inside = sub / "video.mkv"
    inside.write_bytes(b"ok")

    outside = tmp_path / "fora.txt"
    outside.write_text("segredo", encoding="utf-8")

    symlink_escape = root / "link.mkv"
    os.symlink(outside, symlink_escape)

    assert security.resolve_contained_path(inside, root) == inside.resolve()
    assert security.resolve_contained_path(str(inside), root) == inside.resolve()
    assert security.resolve_contained_path(root, root) is None
    assert security.resolve_contained_path(outside, root) is None
    assert security.resolve_contained_path(str(root / ".." / "fora.txt"), root) is None
    assert security.resolve_contained_path(symlink_escape, root) is None
    assert security.resolve_contained_path("", root) is None
    assert security.resolve_contained_path("   ", root) is None
    assert security.resolve_contained_path(None, root) is None
    assert security.resolve_contained_path("/tmp/a\x00b", root) is None


def test_read_log_tail_e_diagnostics_exigem_logs_dir(tmp_path, monkeypatch):
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir()
    monkeypatch.setattr(config, "LOGS_DIR", logs_dir)

    ok_log = logs_dir / "job_1.log"
    ok_log.write_text("linha permitida\n", encoding="utf-8")

    canary = tmp_path / "canary.txt"
    canary.write_text("CANARY_SECRETO_123\n", encoding="utf-8")

    link_log = logs_dir / "escape.log"
    os.symlink(canary, link_log)

    assert "linha permitida" in worker_control.read_log_tail(str(ok_log))
    assert "linha permitida" in diagnostics._read_tail_file(str(ok_log), max_lines=50)

    for bad in (str(canary), str(logs_dir / ".." / "canary.txt"), str(link_log)):
        assert worker_control.read_log_tail(bad) == ""
        assert diagnostics._read_tail_file(bad, max_lines=50) == ""


def test_media_rename_e_export_chapters_rejeitam_caminhos_fora_de_obs_dir(tmp_path, monkeypatch):
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()
    outside_mkv = tmp_path / "externo.mkv"
    outside_mkv.write_bytes(b"x")

    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(media, "_ensure_not_busy", lambda vid, desc: None)
    monkeypatch.setattr(
        media,
        "get_video_by_id",
        lambda vid, include_data=True: {
            "id": vid,
            "file_path": str(outside_mkv),
            "game_name": "Jogo",
            "duration_sec": 60.0,
            "data": {"chapters": [{"timestamp": "00:00:00", "title": "Início"}]},
        },
    )
    monkeypatch.setattr(
        media,
        "get_video_data_fields",
        lambda vid, fields: {
            "id": vid,
            "file_path": str(outside_mkv),
            "duration_sec": 60.0,
            "mtime": 0.0,
            "has_data": True,
            "data": {"chapters": [{"timestamp": "00:00:00", "title": "Início"}]},
        },
    )

    with pytest.raises(HTTPException) as err_rename:
        media.rename_video(1, media.RenameRequest(title="Novo", game_name="Jogo"))
    assert err_rename.value.status_code == 400

    with pytest.raises(HTTPException) as err_chap:
        media.export_chapters_txt(1)
    assert err_chap.value.status_code == 400
    assert not (tmp_path / "externo - capitulos.txt").exists()


def test_confirm_speaker_e_transcript_persist_rejeitam_file_path_e_srt_fora_de_obs_dir(tmp_path, monkeypatch):
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()
    inside_mkv = obs_dir / "ok.mkv"
    inside_mkv.write_bytes(b"x")
    outside_mkv = tmp_path / "fora.mkv"
    outside_srt = tmp_path / "fora.srt"

    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(voices, "_ensure_not_busy", lambda vid, desc: None)
    monkeypatch.setattr(voices, "resolve_canonical_friend_name", lambda nome: nome)
    monkeypatch.setattr(
        voices, "export_srt_file", lambda segs, p: (_ for _ in ()).throw(AssertionError("não deveria gravar"))
    )
    monkeypatch.setattr(
        transcript, "export_srt_file", lambda segs, p: (_ for _ in ()).throw(AssertionError("não deveria gravar"))
    )

    # Caso 1: file_path fora de OBS_RECORDINGS_DIR
    bad_video_file = {
        "id": 1,
        "file_path": str(outside_mkv),
        "srt_path": "",
        "data": {"segments": [{"speaker": "S1", "text": "oi", "start": 0.0, "end": 1.0}]},
    }
    monkeypatch.setattr(voices, "get_video_by_id", lambda vid: bad_video_file)
    with pytest.raises(HTTPException) as e1:
        voices.confirm_speaker(voices.SpeakerConfirmRequest(video_id=1, speaker_tag="S1", friend_name="Ana"))
    assert e1.value.status_code == 400

    with pytest.raises(HTTPException) as e2:
        transcript._persist(bad_video_file, bad_video_file["data"]["segments"])
    assert e2.value.status_code == 400

    # Caso 2: file_path válido, mas srt_path fora de OBS_RECORDINGS_DIR
    bad_video_srt = {
        "id": 2,
        "file_path": str(inside_mkv),
        "srt_path": str(outside_srt),
        "data": {"segments": [{"speaker": "S1", "text": "oi", "start": 0.0, "end": 1.0}]},
    }
    monkeypatch.setattr(voices, "get_video_by_id", lambda vid: bad_video_srt)
    with pytest.raises(HTTPException) as e3:
        voices.confirm_speaker(voices.SpeakerConfirmRequest(video_id=2, speaker_tag="S1", friend_name="Ana"))
    assert e3.value.status_code == 400

    with pytest.raises(HTTPException) as e4:
        transcript._persist(bad_video_srt, bad_video_srt["data"]["segments"])
    assert e4.value.status_code == 400
    assert not outside_srt.exists()
