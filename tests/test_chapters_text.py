"""C5: capítulos em texto para colar na descrição."""

from app.ai.youtube import build_chapters_text, build_youtube_description


def test_primeiro_capitulo_em_zero_e_formato():
    txt = build_chapters_text(
        [
            {"timestamp": "00:05:00", "title": "Fase 2"},
            {"timestamp": "00:20:10", "title": "Chefe"},
        ]
    )
    assert txt.splitlines() == ["00:00:00 - Início da Sessão", "00:05:00 - Fase 2", "00:20:10 - Chefe"]


def test_intervalo_minimo_de_10_segundos():
    txt = build_chapters_text(
        [
            {"timestamp": "00:00:00", "title": "A"},
            {"timestamp": "00:00:05", "title": "B"},
            {"timestamp": "00:01:00", "title": "C"},
        ]
    )
    assert txt.splitlines() == ["00:00:00 - A", "00:01:00 - C"]


def test_mesmas_linhas_da_descricao_completa():
    caps = [
        {"timestamp": "00:00:00", "title": "A"},
        {"timestamp": "00:10:00", "title": "B"},
        {"timestamp": "00:30:00", "title": "C"},
    ]
    desc = build_youtube_description({"main_game": "Jogo", "session_summary": "x", "chapters": caps})
    for linha in build_chapters_text(caps).splitlines():
        assert linha in desc


def test_sem_capitulos_devolve_inicio():
    assert build_chapters_text([]) == "00:00:00 - Início da Sessão"


def test_export_chapters_txt_escrita_atomica_retentativa_winerror_32_e_max_path(tmp_path, monkeypatch):
    import errno
    import os
    from pathlib import Path
    from fastapi import HTTPException
    from app import config, win_fs
    from app.routers import media

    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs_dir)

    mkv = obs_dir / "sessao.mkv"
    mkv.write_bytes(b"mkv")
    out_expected = obs_dir / "sessao - capitulos.txt"
    out_expected.write_text("conteudo antigo intacto\n", encoding="utf-8")

    monkeypatch.setattr(
        media,
        "_chapters_text_for_video",
        lambda _vid: (
            {"id": 1, "file_path": str(mkv), "duration_sec": 600.0},
            "00:00:00 - Início\n00:05:00 - Chefe\n00:10:00 - Final",
            3,
            None,
        ),
    )

    # 1) Retentativa bem-sucedida em PermissionError(winerror=32)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)
    real_replace = os.replace
    calls = {"n": 0}

    def flaky_replace(src, dst):
        calls["n"] += 1
        if calls["n"] < 3:
            err = PermissionError(errno.EACCES, "sharing violation")
            err.winerror = 32  # type: ignore[attr-defined]
            raise err
        return real_replace(src, dst)

    monkeypatch.setattr(win_fs.os, "replace", flaky_replace)
    res = media.export_chapters_txt(1)
    assert res["success"] is True
    assert calls["n"] == 3
    assert out_expected.read_text(encoding="utf-8").startswith("00:00:00 - Início")
    assert list(obs_dir.glob("*.tmp")) == []

    # 2) Falha durante escrita temporária preserva o arquivo original intacto
    saved_before = out_expected.read_text(encoding="utf-8")

    def fail_replace(src, dst):
        raise OSError(errno.ENOSPC, "disk full")

    monkeypatch.setattr(win_fs.os, "replace", fail_replace)
    try:
        media.export_chapters_txt(1)
        raise AssertionError("export_chapters_txt deveria falhar com HTTPException 500")
    except HTTPException as exc:
        assert exc.status_code == 500

    assert out_expected.read_text(encoding="utf-8") == saved_before
    assert list(obs_dir.glob("*.tmp")) == []

    # 3) Temporário vazio não corrompe o arquivo original
    monkeypatch.setattr(win_fs.os, "replace", real_replace)
    monkeypatch.setattr(
        media,
        "_chapters_text_for_video",
        lambda _vid: ({"id": 1, "file_path": str(mkv), "duration_sec": 600.0}, "", 0, None),
    )
    monkeypatch.setattr(
        media,
        "safe_write_text_windows",
        lambda dst, _text, encoding="utf-8": win_fs.safe_write_text_windows(dst, "", encoding=encoding),
    )
    try:
        media.export_chapters_txt(1)
        raise AssertionError("export_chapters_txt deveria falhar se temporário ficar vazio")
    except HTTPException as exc:
        assert exc.status_code == 500
    assert out_expected.read_text(encoding="utf-8") == saved_before
    assert list(obs_dir.glob("*.tmp")) == []

    # 4) Caminho de 250 caracteres trunca o stem para respeitar WINDOWS_MAX_PATH_LEN (259)
    monkeypatch.setattr(media, "safe_write_text_windows", win_fs.safe_write_text_windows)
    deep_parent = obs_dir / ("subpasta_" + "a" * 45) / ("temporada_" + "b" * 45)
    deep_parent.mkdir(parents=True, exist_ok=True)
    stem_len = 250 - len(str(deep_parent)) - 1 - len(".mkv")
    assert stem_len >= 20
    long_mkv = deep_parent / f"{'v' * stem_len}.mkv"
    long_mkv.write_bytes(b"mkv")
    assert len(str(long_mkv)) == 250

    monkeypatch.setattr(
        media,
        "_chapters_text_for_video",
        lambda _vid: (
            {"id": 2, "file_path": str(long_mkv), "duration_sec": 600.0},
            "00:00:00 - Início\n00:05:00 - Meio\n00:10:00 - Fim",
            3,
            None,
        ),
    )
    res_long = media.export_chapters_txt(2)
    assert res_long["success"] is True
    out_long = Path(res_long["path"])
    assert out_long.exists()
    assert len(str(out_long)) <= win_fs.WINDOWS_MAX_PATH_LEN
    assert out_long.name.endswith(" - capitulos.txt")
    assert list(deep_parent.glob("*.tmp")) == []
