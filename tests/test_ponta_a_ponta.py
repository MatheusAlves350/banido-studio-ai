"""Teste de ponta a ponta com um vídeo sintético de 20 s e 6 faixas de áudio (F5).

Percorre, com FFmpeg e ffprobe reais (sem GPU, sem modelos e sem rede), o caminho que um
vídeo faz fora da transcrição: entra na biblioteca, é inspecionado, vira um corte sem
recodificar e recebe capítulos no arquivo original. O objetivo é pegar quebras que os
testes com FFmpeg simulado não enxergam. Nada aqui mede a qualidade da transcrição ou das vozes.

Limite: no CI o caminho de capítulos usa o FFmpeg (o mkvpropedit não está instalado lá),
então o caminho do mkvpropedit continua coberto só pelos testes com simulação.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from app import database, lossless_media

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg ausente")

DURACAO = 20
FAIXAS_AUDIO = 6


def _gerar_video_obs(destino: Path) -> None:
    """Imita uma gravação do OBS: 1 vídeo e 6 faixas de áudio (Mix, Host, Discord, Jogo, Desktop, Soundpad)."""
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"testsrc=size=320x180:rate=15:duration={DURACAO}"]
    for i in range(FAIXAS_AUDIO):
        cmd += ["-f", "lavfi", "-i", f"sine=frequency={220 + 110 * i}:duration={DURACAO}"]
    cmd += ["-map", "0:v"]
    for i in range(FAIXAS_AUDIO):
        cmd += ["-map", f"{i + 1}:a"]
    cmd += ["-c:v", "libx264", "-g", "15", "-pix_fmt", "yuv420p", "-c:a", "aac", str(destino)]
    subprocess.run(cmd, check=True)


def _ffprobe(caminho: Path) -> dict:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            "-show_chapters",
            str(caminho),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(res.stdout)


def _contar(dados: dict, tipo: str) -> int:
    return len([s for s in dados["streams"] if s.get("codec_type") == tipo])


def test_video_sintetico_entra_vira_corte_e_recebe_capitulos(tmp_path, monkeypatch):
    obs = tmp_path / "obs"
    obs.mkdir()
    video = obs / "2026-01-01 10-00-00.mkv"
    _gerar_video_obs(video)

    # 1. Ingestão: a gravação aparece na biblioteca (sem esperar a idade mínima de estabilidade).
    monkeypatch.setattr(database, "DB_PATH", tmp_path / "e2e.db")
    database.init_db()
    database.sync_obs_videos(obs, min_stable_age_sec=0)
    biblioteca = database.get_all_videos()
    assert [v["filename"] for v in biblioteca] == [video.name]
    assert biblioteca[0]["file_size_bytes"] == video.stat().st_size

    # 2. Inspeção: o app enxerga as 6 faixas e sabe que o áudio ainda não foi normalizado.
    info = lossless_media.inspect_mkv_audio_norm(video)
    assert (info["video_streams"], info["audio_streams"]) == (1, FAIXAS_AUDIO)
    assert info["is_normalized"] is False
    assert info["duration"] == pytest.approx(DURACAO, abs=1.0)

    # 3. Corte sem recodificar, mantendo todas as faixas, e a verificação automática do corte.
    monkeypatch.setattr(lossless_media, "CLIPS_DIR", tmp_path / "Cortes")
    corte = lossless_media.export_lossless_highlight(
        video, 5.0, 15.0, "Momento de teste", boost_discord=False, keep_all_tracks=True
    )
    assert corte["success"], corte
    assert corte["verification"]["status"] in ("ok", "warn"), corte["verification"]
    arquivos = list((tmp_path / "Cortes").rglob(corte["filename"]))
    assert len(arquivos) == 1
    dados_corte = _ffprobe(arquivos[0])
    assert _contar(dados_corte, "audio") == FAIXAS_AUDIO
    assert float(dados_corte["format"]["duration"]) == pytest.approx(10.0, abs=2.0)

    # 4. Capítulos no arquivo original pelo caminho do FFmpeg (como no CI, sem mkvpropedit).
    monkeypatch.setattr(lossless_media, "find_mkvpropedit", lambda: None)
    mtime_antes = video.stat().st_mtime
    capitulos = [
        {"timestamp": "00:00:00", "title": "Começo"},
        {"timestamp": "00:00:08", "title": "Meio"},
        {"timestamp": "00:00:15", "title": "Fim"},
    ]
    res = lossless_media.embed_chapters_into_mkv(video, capitulos, [], mode="chapters")
    assert res["success"], res
    dados = _ffprobe(video)
    assert len(dados["chapters"]) == 3
    inicios = [float(c["start_time"]) for c in dados["chapters"]]
    assert inicios == pytest.approx([0.0, 8.0, 15.0], abs=0.3)
    assert [c["tags"]["title"] for c in dados["chapters"]] == ["Começo", "Meio", "Fim"]
    # O vídeo e as faixas continuam intactos, e a data do arquivo não mudou.
    assert (_contar(dados, "video"), _contar(dados, "audio")) == (1, FAIXAS_AUDIO)
    assert float(dados["format"]["duration"]) == pytest.approx(DURACAO, abs=1.0)
    assert video.stat().st_mtime == pytest.approx(mtime_antes, abs=1.0)
    assert not list(obs.glob(".*chapters_tmp.mkv"))
