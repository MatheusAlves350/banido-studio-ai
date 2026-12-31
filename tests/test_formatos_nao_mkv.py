"""Gravações que não são MKV (#324): nada pode trocar o conteúdo do arquivo original."""

from app import config, lossless_media as lm


def test_ajuste_de_volume_recusa_mp4_sem_tocar_no_arquivo(tmp_path):
    video = tmp_path / "gravacao.mp4"
    video.write_bytes(b"original")

    assert lm.prepare_single_pass_norm(video)["should_run"] is False
    res = lm.normalize_mkv_audio_lossless(video)

    assert res == {"success": False, "error": lm.NON_MKV_AUDIO_MSG}
    assert video.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [video]


def test_varredura_ignora_cortes_e_temporarios_dentro_da_pasta_do_obs(tmp_path, monkeypatch):
    obs = tmp_path / "obs"
    cortes, temp, sub = obs / "Cortes", obs / "temp", obs / "semana"
    for pasta in (cortes, temp, sub):
        pasta.mkdir(parents=True)
        (pasta / "video.mkv").write_bytes(b"x")
    monkeypatch.setattr(config, "CLIPS_DIR", cortes.resolve())
    monkeypatch.setattr(config, "TEMP_DIR", temp.resolve())

    assert config.iter_supported_video_files(obs) == [sub / "video.mkv"]
