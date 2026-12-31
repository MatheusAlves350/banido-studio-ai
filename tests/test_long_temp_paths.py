"""Testes de caminhos longos (250+ caracteres) para temporários curtos com hash na mesma pasta."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from app import win_fs
from app.database import _is_temp_mkv_file


def _make_path_of_length(base_dir: Path, total_len: int, ext: str) -> Path:
    """Cria um caminho real dentro de ``base_dir`` com comprimento exato ``total_len``."""
    parent = base_dir
    target_parent_len = total_len - 1 - len(ext) - 40
    idx = 1
    while len(str(parent)) < target_parent_len:
        remaining = target_parent_len - len(str(parent)) - 1
        if remaining < 1:
            break
        seg_len = min(55, remaining)
        seg = (f"sub{idx}_" + "a" * seg_len)[:seg_len]
        parent = parent / seg
        idx += 1
    parent.mkdir(parents=True, exist_ok=True)
    stem_len = total_len - len(str(parent)) - 1 - len(ext)
    assert stem_len >= 10, f"base_dir muito longo para montar caminho de {total_len} chars"
    path = parent / f"{'g' * stem_len}{ext}"
    assert len(str(path)) == total_len
    return path


def test_build_short_temp_path_respeita_259_em_mkv_e_srt_de_250_chars_e_compativel_com_filtro(tmp_path):
    mkv_250 = _make_path_of_length(tmp_path, 250, ".mkv")
    srt_250 = _make_path_of_length(tmp_path, 250, ".srt")

    # Sem a correção, o legado ultrapassaria 259 caracteres
    assert len(str(mkv_250.with_name(f".{mkv_250.stem}.audio_norm_tmp.mkv"))) > win_fs.WINDOWS_MAX_PATH_LEN
    assert len(str(srt_250.with_name(f".{srt_250.name}.12345678.tmp"))) > win_fs.WINDOWS_MAX_PATH_LEN

    for tag, ext in (
        ("audio_norm", "_tmp.mkv"),
        ("chapters", "_tmp.mkv"),
        ("strip_backup", "_tmp.mkv"),
    ):
        short_tmp = win_fs.build_short_temp_path(mkv_250, tag, ext)
        assert short_tmp.parent == mkv_250.parent
        assert len(str(short_tmp)) <= win_fs.WINDOWS_MAX_PATH_LEN
        assert short_tmp.name.startswith(".b_")
        assert short_tmp.name.endswith("_tmp.mkv")
        assert _is_temp_mkv_file(short_tmp.name) is True
        # Determinístico para retomada
        assert win_fs.build_short_temp_path(mkv_250, tag, ext) == short_tmp

    short_log = win_fs.build_short_temp_path(mkv_250, "audio_norm_err", ".log")
    assert short_log.parent == mkv_250.parent
    assert len(str(short_log)) <= win_fs.WINDOWS_MAX_PATH_LEN
    assert short_log.name.startswith(".b_")
    assert short_log.name.endswith("_an.log")

    short_srt_tmp = win_fs.build_short_temp_path(srt_250, "abcd", ".tmp", legacy_name=f".{srt_250.name}.abcd1234.tmp")
    assert short_srt_tmp.parent == srt_250.parent
    assert len(str(short_srt_tmp)) <= win_fs.WINDOWS_MAX_PATH_LEN
    assert short_srt_tmp.name.startswith(".b_")
    assert short_srt_tmp.name.endswith(".tmp")


def test_build_short_temp_path_preserva_legado_quando_cabe_e_falha_amigavel_em_pasta_extrema(tmp_path):
    short_mkv = tmp_path / "curto.mkv"
    assert win_fs.build_short_temp_path(short_mkv, "audio_norm", "_tmp.mkv") == tmp_path / ".curto.audio_norm_tmp.mkv"
    assert win_fs.build_short_temp_path(short_mkv, "chapters", "_tmp.mkv") == tmp_path / ".curto.chapters_tmp.mkv"
    assert (
        win_fs.build_short_temp_path(short_mkv, "strip_backup", "_tmp.mkv") == tmp_path / ".curto.strip_backup_tmp.mkv"
    )
    assert win_fs.build_short_temp_path(short_mkv, "audio_norm_err", ".log") == tmp_path / ".curto.audio_norm_err.log"

    # Pasta pai sozinha > 240 chars -> erro amigável orientando mover para pasta mais curta
    fake_deep_parent = Path("/" + "/".join(["d" * 40] * 6))
    extreme_mkv = fake_deep_parent / "a.mkv"
    with pytest.raises(OSError, match="pasta com nome mais curto"):
        win_fs.build_short_temp_path(extreme_mkv, "audio_norm", "_tmp.mkv")


def test_export_srt_file_em_caminho_de_250_caracteres(tmp_path):
    from app.transcription.srt import export_srt_file

    srt_250 = _make_path_of_length(tmp_path, 250, ".srt")
    export_srt_file([{"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "olá mundo"}], srt_250)
    assert srt_250.exists()
    assert "[Ana]: olá mundo" in srt_250.read_text(encoding="utf-8")
    assert list(srt_250.parent.glob("*.tmp")) == []


def test_lossless_media_e_cleanup_orfaos_em_caminho_de_250_caracteres(tmp_path, monkeypatch):
    import app.lossless_media as lm
    import app.worker_control as wc

    mkv_250 = _make_path_of_length(tmp_path, 250, ".mkv")
    mkv_250.write_bytes(b"a" * 2000)

    # 1) prepare_single_pass_norm gera temp curto <= 259 e ignorado por _is_temp_mkv_file
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 120.0,
            "is_normalized": False,
            "has_original_backup": False,
            "norm_tag": "",
        },
    )
    monkeypatch.setattr(lm.shutil, "disk_usage", lambda p: SimpleNamespace(free=10 * 1024**3))
    prep = lm.prepare_single_pass_norm(mkv_250)
    assert prep["should_run"] is True
    assert len(str(prep["temp_mkv"])) <= win_fs.WINDOWS_MAX_PATH_LEN
    assert _is_temp_mkv_file(prep["temp_mkv"].name) is True

    # 2) normalize_mkv_audio_lossless retoma temporário curto determinístico sem reexecutar FFmpeg
    short_norm_tmp = prep["temp_mkv"]
    short_norm_tmp.write_bytes(b"b" * 2100)
    ffmpeg_calls = {"n": 0}
    monkeypatch.setattr(
        lm,
        "run_ffmpeg_with_progress",
        lambda *a, **kw: ffmpeg_calls.__setitem__("n", ffmpeg_calls["n"] + 1) or (0, ""),
    )
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: (
            {
                "audio_streams": 3,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": False,
                "has_original_backup": False,
                "norm_tag": "",
            }
            if Path(p) == mkv_250
            else {
                "audio_streams": 4,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": True,
                "has_original_backup": True,
                "norm_tag": lm.YOUTUBE_AUDIO_NORM_TAG,
            }
        ),
    )
    res_norm = lm.normalize_mkv_audio_lossless(mkv_250)
    assert res_norm["success"] is True
    assert res_norm.get("resumed") is True
    assert ffmpeg_calls["n"] == 0
    assert not short_norm_tmp.exists()

    # 3) remove_original_mix_backup retoma temporário curto determinístico sem reexecutar FFmpeg
    short_strip_tmp = win_fs.build_short_temp_path(mkv_250, "strip_backup", "_tmp.mkv")
    assert len(str(short_strip_tmp)) <= win_fs.WINDOWS_MAX_PATH_LEN
    short_strip_tmp.write_bytes(b"c" * 1800)
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: (
            {
                "audio_streams": 4,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": True,
                "has_original_backup": True,
                "original_backup_index": 3,
            }
            if Path(p) == mkv_250
            else {
                "audio_streams": 3,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": True,
                "has_original_backup": False,
                "original_backup_index": None,
            }
        ),
    )
    res_strip = lm.remove_original_mix_backup(mkv_250)
    assert res_strip["success"] is True
    assert res_strip.get("resumed") is True
    assert not short_strip_tmp.exists()

    # 4) _cleanup_orphan_audio_norm_temps remove padrão curto tanto por mkv_path quanto por varredura
    short_log = win_fs.build_short_temp_path(mkv_250, "audio_norm_err", ".log")
    short_norm_tmp.write_bytes(b"orfao")
    short_log.write_text("erro", encoding="utf-8")
    wc._cleanup_orphan_audio_norm_temps(mkv_250)
    assert not short_norm_tmp.exists()
    assert not short_log.exists()

    short_norm_tmp.write_bytes(b"orfao_varredura")
    short_log.write_text("erro_varredura", encoding="utf-8")
    monkeypatch.setattr(wc, "OBS_RECORDINGS_DIR", tmp_path)
    wc._cleanup_orphan_audio_norm_temps(None)
    assert not short_norm_tmp.exists()
    assert not short_log.exists()
