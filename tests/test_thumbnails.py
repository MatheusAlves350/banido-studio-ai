"""B6: sugestão de miniatura."""

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app import thumbnails as th
from app.main import API_AUTH_TOKEN, app
from app.routers import ai as ai_router


def test_candidatos_nos_picos_afastados_entre_si():
    d = {
        "hype_scores": [
            {"start": 100, "end": 105, "score": 95},
            {"start": 110, "end": 115, "score": 90},  # perto do primeiro
            {"start": 500, "end": 505, "score": 80},
            {"start": 900, "end": 905, "score": 60},
        ],
        "highlights": [],
    }
    t = th.candidate_times(d, 2000)
    assert 102.5 in t and 502.5 in t and 112.5 not in t and 902.5 not in t


def test_sem_telemetria_usa_melhores_momentos_e_depois_fracoes():
    d = {"hype_scores": [], "highlights": [{"start": 100, "end": 140, "score": 90}]}
    t = th.candidate_times(d, 1000)
    assert 120 in t and len(t) >= 5
    assert th.candidate_times({}, 0) == []


def _img(kind):
    im = Image.new("RGB", (320, 180), (120, 120, 120))
    d = ImageDraw.Draw(im)
    if kind == "nitido":
        for x in range(0, 320, 8):
            d.rectangle([x, 0, x + 3, 179], fill=(250, 250, 250) if (x // 8) % 2 else (10, 10, 10))
    elif kind == "preto":
        im = Image.new("RGB", (320, 180), (2, 2, 2))
    elif kind == "liso":
        pass
    return im


def test_qualidade_rejeita_escuro_e_tela_lisa_e_aceita_nitido():
    assert th.is_usable(th.frame_quality(_img("nitido")))
    assert not th.is_usable(th.frame_quality(_img("preto")))
    assert not th.is_usable(th.frame_quality(_img("liso")))


def test_pick_best_mais_nitidos_e_nunca_vazio():
    bons = [(0, {"brightness": 100, "contrast": 50, "sharpness": s}) for s in (50, 10, 90, 30, 70, 20, 40)]
    assert th.pick_best(bons) == [2, 4, 0, 6, 3]
    ruins = [(0, {"brightness": 1, "contrast": 1, "sharpness": s}) for s in (1, 2, 3, 4)]
    assert len(th.pick_best(ruins)) == th.MIN_PICK


def test_texto_curto_sem_colchetes():
    assert th.clean_thumbnail_text("1. [Que isso] gente, olha só isso aqui!") == "Que isso gente, olha"
    assert th.clean_thumbnail_text("") == ""
    out = th.suggest_thumbnail_texts(
        {"main_game": "GTA V"}, lambda s, u, t: "NÃO ACREDITO\n- Deu ruim demais\nnão acredito\nterceiro texto"
    )
    assert out == ["NÃO ACREDITO", "Deu ruim demais"]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")
def test_gera_miniaturas_em_video_sintetico(tmp_path):
    video = tmp_path / "v.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=10:duration=60",
            "-c:v",
            "libx264",
            "-g",
            "10",
            str(video),
        ],
        check=True,
    )
    d = {
        "hype_scores": [{"start": 10, "end": 15, "score": 90}, {"start": 40, "end": 45, "score": 85}],
        "highlights": [],
    }
    out = th.generate_thumbnails(video, tmp_path / "m", 3, d, 60.0)
    assert 3 <= len(out) <= 5
    for f in out:
        with Image.open(tmp_path / "m" / f["name"]) as im:
            assert im.size == (1280, 720)
    assert not list((tmp_path / "m").glob("temp_thumb_*"))


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg ausente")
def test_capture_thumbnail_frame_em_video_sintetico_e_preservacao_no_generate(tmp_path):
    video = tmp_path / "v.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=640x360:rate=10:duration=12",
            "-c:v",
            "libx264",
            "-g",
            "10",
            str(video),
        ],
        check=True,
    )
    out_dir = tmp_path / "mosaics"
    frame = th.capture_thumbnail_frame(video, out_dir, 7, 4.5)
    assert frame["source"] == "manual"
    assert th.is_safe_thumbnail_url(frame["url"])
    assert frame["name"].startswith("7_thumb_manual_")
    manual_file = out_dir / frame["name"]
    assert manual_file.exists()
    with Image.open(manual_file) as im:
        assert im.size == (1280, 720)
    assert not list(out_dir.glob("*.tmp.jpg"))

    # Regenerar miniaturas automáticas não pode apagar o arquivo manual
    d = {"hype_scores": [], "highlights": []}
    auto = th.generate_thumbnails(video, out_dir, 7, d, 12.0)
    assert len(auto) >= 1
    assert manual_file.exists()


@pytest.mark.parametrize("payload", [b"", b"short" * 10, b"NOT_A_JPEG" * 200])
def test_capture_thumbnail_frame_rejeita_temporario_vazio_truncado_ou_corrompido(tmp_path, monkeypatch, payload):
    out_dir = tmp_path / "mosaics"
    out_dir.mkdir()
    existing = out_dir / "9_thumb_1.jpg"
    existing.write_bytes(b"existing-thumb-bytes")
    video = tmp_path / "v.mkv"
    video.write_bytes(b"fake-mkv")

    def fake_run_silent(cmd, **_kwargs):
        Path(cmd[-1]).write_bytes(payload)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(th, "run_silent", fake_run_silent)

    with pytest.raises(RuntimeError):
        th.capture_thumbnail_frame(video, out_dir, 9, 2.0)

    assert existing.read_bytes() == b"existing-thumb-bytes"
    assert not list(out_dir.glob("*.tmp.jpg"))
    assert not list(out_dir.glob("9_thumb_manual_*.jpg"))


def test_rota_capture_thumbnail_preserva_miniaturas_e_valida_limites(tmp_path, monkeypatch):
    from app import config as app_config

    db_dir = tmp_path / "db"
    mosaics_dir = db_dir / "mosaics"
    mosaics_dir.mkdir(parents=True)
    video = tmp_path / "sessao.mkv"
    video.write_bytes(b"fake-mkv")

    stored_ai_data = {
        "main_game": "Valorant",
        "thumbnails": {
            "frames": [
                {
                    "name": "5_thumb_1.jpg",
                    "url": "/mosaics/5_thumb_1.jpg",
                    "time": 10.0,
                    "time_label": "00:00:10",
                }
            ],
            "texts": ["CLUTCH INSANO"],
        },
    }
    saved_calls = []

    monkeypatch.setattr(app_config, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(ai_router, "_ensure_not_busy", lambda _vid, _action: None)
    monkeypatch.setattr(
        ai_router,
        "get_video_by_id",
        lambda vid: {
            "id": vid,
            "file_path": str(video),
            "duration_sec": 60.0,
            "game_name": "Valorant",
            "mosaic_path": "",
            "srt_path": "",
            "data": stored_ai_data,
        },
    )

    def fake_save_video_result(**kwargs):
        saved_calls.append(kwargs["ai_data"]["thumbnails"])

    monkeypatch.setattr(ai_router, "save_video_result", fake_save_video_result)

    def fake_run_silent(cmd, **_kwargs):
        img = _img("nitido").resize((1280, 720))
        img.save(cmd[-1], format="JPEG", quality=92)
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(th, "run_silent", fake_run_silent)

    client = TestClient(app)
    headers = {"X-Banido-Token": API_AUTH_TOKEN}

    # Fora da duração -> 400
    assert client.post("/api/thumbnails/5/capture", json={"time_sec": -1.0}, headers=headers).status_code == 400
    assert client.post("/api/thumbnails/5/capture", json={"time_sec": 61.0}, headers=headers).status_code == 400

    # Captura válida -> 200 e preserva miniaturas e textos anteriores
    res = client.post("/api/thumbnails/5/capture", json={"time_sec": 15.25}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["frame"]["source"] == "manual"
    assert th.is_safe_thumbnail_url(body["frame"]["url"])
    assert (mosaics_dir / body["frame"]["name"]).exists()
    assert len(body["thumbnails"]["frames"]) == 2
    assert body["thumbnails"]["frames"][0]["name"] == "5_thumb_1.jpg"
    assert body["thumbnails"]["frames"][1]["source"] == "manual"
    assert body["thumbnails"]["texts"] == ["CLUTCH INSANO"]
    assert len(saved_calls) == 1

    # Regeneração automática preserva o quadro manual recém-capturado
    monkeypatch.setattr(
        th,
        "generate_thumbnails",
        lambda _vp, _od, _vid, _ai, _dur: [
            {"name": "5_thumb_1.jpg", "url": "/mosaics/5_thumb_1.jpg", "time": 20.0, "time_label": "00:00:20"}
        ],
    )
    regen = client.post("/api/thumbnails/5", json={"engine": "", "model": ""}, headers=headers)
    assert regen.status_code == 200
    regen_frames = regen.json()["frames"]
    assert len(regen_frames) == 2
    assert any(f.get("source") == "manual" for f in regen_frames)
