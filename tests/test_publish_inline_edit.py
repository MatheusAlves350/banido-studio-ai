"""Testes de edição inline na aba Publicar, persistência em youtube_overrides e validação ao vivo."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.validator import validate_youtube_metadata
from app.ai.youtube import parse_chapters_text


def _seed_video(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ai_data: dict[str, Any] | None = None):
    import app.config as cfg
    import app.database as db
    from app.main import API_AUTH_TOKEN, app

    db_path = tmp_path / "banido_test.db"
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True, exist_ok=True)
    mkv = obs_dir / "2026-12-10_21-30-00.mkv"
    mkv.write_bytes(b"\x1a\x45\xdf\xa3" + b"0" * 4096)

    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(cfg, "OBS_RECORDINGS_DIR", obs_dir)
    db.init_db()

    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, is_missing)
        VALUES (?, ?, 1.0, 4096, 1800.0, 1700000000.0, 'completed', 0)
        """,
        (mkv.name, str(mkv)),
    )
    vid = int(cur.lastrowid or 0)
    conn.commit()
    conn.close()

    base_data = ai_data or {
        "main_game": "Lethal Company",
        "session_summary": "Sessão caótica na lua Titan com a galera.",
        "title_options": ["Lethal Company - A cota impossível na lua Titan"],
        "chapters": [
            {"timestamp": "00:00:00", "title": "Chegada na lua Titan"},
            {"timestamp": "00:08:15", "title": "Primeiro encontro com o Bracken"},
            {"timestamp": "00:21:40", "title": "Corrida para a nave"},
        ],
        "topics": [{"topic": "Lua Titan", "timestamp": "00:00:00", "tags": ["Lethal Company"]}],
        "highlights": [
            {
                "start": 60.0,
                "end": 90.0,
                "start_time": "00:01:00",
                "end_time": "00:01:30",
                "score": 95,
                "title": "Susto",
            }
        ],
        "segments": [{"start": 0.0, "end": 5.0, "speaker": "Host", "text": "Bora jogar!"}],
        "video_info": {"width": 1920, "height": 1080, "fps": 60.0},
    }
    db.save_video_result(
        video_id=vid,
        game_name="Lethal Company",
        duration=1800.0,
        mosaic_path="",
        srt_path="",
        ai_data=base_data,
    )

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    return client, vid, mkv, db


def test_parse_chapters_text_aceita_hhmmss_mmss_e_reporta_linhas_invalidas():
    texto = "\n".join(
        [
            "00:00:00 - Início",
            "05:30 - Chefe da fase",
            "linha totalmente inválida",
            "00:75 - Segundos inválidos",
            "01:10:05 - Final épico",
        ]
    )
    validos, invalidos = parse_chapters_text(texto)
    assert validos == [
        {"timestamp": "00:00:00", "title": "Início"},
        {"timestamp": "00:05:30", "title": "Chefe da fase"},
        {"timestamp": "01:10:05", "title": "Final épico"},
    ]
    assert invalidos == ["linha totalmente inválida", "00:75 - Segundos inválidos"]


def test_validate_youtube_metadata_aceita_chapters_e_chapters_text():
    base = {
        "main_game": "GTA V",
        "session_summary": "Perseguição caótica.",
        "youtube_description": "🎮 Perseguição caótica.",
        "youtube_tags_csv": "GTA V, Discord",
        "chapters": [
            {"timestamp": "00:00:00", "title": "Início"},
            {"timestamp": "00:05:00", "title": "Meio"},
            {"timestamp": "00:10:00", "title": "Fim"},
        ],
    }

    # Lista estruturada sobrescrita com erro de 00:00:00
    r_list = validate_youtube_metadata(
        base,
        title="GTA V - Perseguição",
        chapters=[
            {"timestamp": "00:00:15", "title": "A"},
            {"timestamp": "00:02:00", "title": "B"},
            {"timestamp": "00:04:00", "title": "C"},
        ],
    )
    assert not r_list["ok"]
    assert any(i["field"] == "capitulos" and i["level"] == "erro" for i in r_list["issues"])

    # Texto livre com MM:SS válido
    r_ok = validate_youtube_metadata(
        base,
        title="GTA V - Perseguição",
        chapters_text="00:00 - Início\n03:30 - Meio\n09:45 - Fim",
    )
    assert r_ok["ok"]
    assert r_ok["issues"] == []

    # Texto livre com linha inválida não derruba e sinaliza erro em capítulos
    r_bad = validate_youtube_metadata(
        base,
        title="GTA V - Perseguição",
        chapters_text="00:00:00 - Início\nisso não é timestamp\n00:05:00 - Meio\n00:10:00 - Fim",
    )
    assert not r_bad["ok"]
    assert any("Linha de capítulo inválida" in i["message"] for i in r_bad["issues"])


def test_patch_get_e_delete_youtube_metadata_preservam_ia_e_sobrescritas(tmp_path, monkeypatch):
    client, vid, _, db = _seed_video(tmp_path, monkeypatch)

    # Leitura inicial: sem overrides ativos
    r0 = client.get(f"/api/video/{vid}")
    assert r0.status_code == 200
    orig = r0.json()["data"]
    assert orig["youtube_overrides_active"] == {
        "youtube_description": False,
        "youtube_tags_csv": False,
        "chapters": False,
    }
    orig_desc = orig["youtube_description"]
    orig_tags = orig["youtube_tags_csv"]
    orig_chapters = orig["chapters"]

    # Salvar sobrescritas manuais (incluindo formato MM:SS e capítulo fora de 00:00:00 que NÃO deve ser reescrito)
    nova_desc = "Descrição manual do criador na lua Titan."
    novas_tags = "Lethal Company, CustomTag, Banido"
    novos_caps_texto = "00:05 - Intro editada\n02:15 - Bracken\n06:00 - Fuga"
    r_patch = client.patch(
        f"/api/video/{vid}/youtube-metadata",
        json={
            "youtube_description": nova_desc,
            "youtube_tags_csv": novas_tags,
            "chapters_text": novos_caps_texto,
        },
    )
    assert r_patch.status_code == 200
    body = r_patch.json()
    assert body["success"] is True
    assert body["youtube_description"] == nova_desc
    assert body["youtube_tags_csv"] == novas_tags
    assert body["chapters"] == [
        {"timestamp": "00:00:05", "title": "Intro editada"},
        {"timestamp": "00:02:15", "title": "Bracken"},
        {"timestamp": "00:06:00", "title": "Fuga"},
    ]
    assert body["youtube_overrides_active"] == {
        "youtube_description": True,
        "youtube_tags_csv": True,
        "chapters": True,
    }

    # Recarregar via GET /api/video/{id}: sobrescritas prevalecem e normalização não destrói edição manual
    r_get = client.get(f"/api/video/{vid}")
    assert r_get.status_code == 200
    reloaded = r_get.json()["data"]
    assert reloaded["youtube_description"] == nova_desc
    assert reloaded["youtube_tags_csv"] == novas_tags
    assert reloaded["chapters"][0] == {"timestamp": "00:00:05", "title": "Intro editada"}
    assert reloaded["youtube_overrides_active"] == {
        "youtube_description": True,
        "youtube_tags_csv": True,
        "chapters": True,
    }

    # Campos originais da IA permanecem intactos no SQLite
    raw_video = db.get_video_by_id(vid, include_data=True)
    assert raw_video is not None
    assert raw_video["data"]["chapters"] == orig_chapters
    assert "youtube_overrides" in raw_video["data"]

    # Restaurar padrão da IA via DELETE
    r_del = client.delete(f"/api/video/{vid}/youtube-metadata")
    assert r_del.status_code == 200
    restored = r_del.json()
    assert restored["success"] is True
    assert restored["youtube_description"] == orig_desc
    assert restored["youtube_tags_csv"] == orig_tags
    assert restored["chapters"] == orig_chapters
    assert restored["youtube_overrides_active"] == {
        "youtube_description": False,
        "youtube_tags_csv": False,
        "chapters": False,
    }

    # Novo GET confirma restauração definitiva
    r_after = client.get(f"/api/video/{vid}")
    assert r_after.status_code == 200
    assert r_after.json()["data"]["youtube_description"] == orig_desc
    assert r_after.json()["data"]["youtube_overrides_active"] == {
        "youtube_description": False,
        "youtube_tags_csv": False,
        "chapters": False,
    }


def test_patch_rejeita_linha_de_capitulo_invalida_e_respeita_video_ocupado(tmp_path, monkeypatch):
    import app.routers.videos as videos_router
    from fastapi import HTTPException

    client, vid, _, _ = _seed_video(tmp_path, monkeypatch)

    r_bad = client.patch(
        f"/api/video/{vid}/youtube-metadata",
        json={"chapters_text": "00:00:00 - Ok\nsem horario aqui"},
    )
    assert r_bad.status_code == 400
    assert "Linha de capítulo inválida" in r_bad.json()["detail"]

    def _busy(*args, **kwargs):
        raise HTTPException(status_code=409, detail="Vídeo em processamento")

    monkeypatch.setattr(videos_router, "_ensure_not_busy", _busy)
    assert client.patch(f"/api/video/{vid}/youtube-metadata", json={"youtube_tags_csv": "x"}).status_code == 409
    assert client.delete(f"/api/video/{vid}/youtube-metadata").status_code == 409


def test_post_e_get_validate_metadata_funcionam_com_rascunho_e_retrocompatibilidade(tmp_path, monkeypatch):
    client, vid, _, _ = _seed_video(tmp_path, monkeypatch)

    # GET continua retrocompatível
    r_get = client.get(f"/api/validate-metadata/{vid}?title=Lethal+Company+-+Titan")
    assert r_get.status_code == 200
    assert r_get.json()["ok"] is True

    # POST valida rascunho não salvo (descrição > 5000 e linha de capítulo inválida)
    r_post = client.post(
        f"/api/validate-metadata/{vid}",
        json={
            "title": "Lethal Company - Titan",
            "description": "a" * 5005,
            "tags_csv": "Lethal Company, lethal company",
            "chapters_text": "00:00 - Início\nlinha quebrada\n05:00 - Fim",
        },
    )
    assert r_post.status_code == 200
    res = r_post.json()
    assert res["ok"] is False
    fields = {i["field"] for i in res["issues"]}
    assert {"descricao", "tags", "capitulos"}.issubset(fields)


def test_capitulos_txt_e_embed_mkv_usam_capitulos_personalizados(tmp_path, monkeypatch):
    import app.routers.media as media_router

    client, vid, mkv, _ = _seed_video(tmp_path, monkeypatch)

    r_patch = client.patch(
        f"/api/video/{vid}/youtube-metadata",
        json={
            "chapters_text": "00:00 - Abertura custom\n04:10 - Parte custom\n12:00 - Encerramento custom",
        },
    )
    assert r_patch.status_code == 200

    # GET /api/chapters/text/{vid}
    r_txt = client.get(f"/api/chapters/text/{vid}")
    assert r_txt.status_code == 200
    expected_lines = "00:00:00 - Abertura custom\n00:04:10 - Parte custom\n00:12:00 - Encerramento custom"
    assert r_txt.json()["text"] == expected_lines
    assert r_txt.json()["count"] == 3
    assert r_txt.json()["warning"] is None

    # POST /api/chapters/export/{vid}
    r_exp = client.post(f"/api/chapters/export/{vid}")
    assert r_exp.status_code == 200
    txt_file = mkv.with_name(f"{mkv.stem} - capitulos.txt")
    assert txt_file.exists()
    assert txt_file.read_text(encoding="utf-8").strip() == expected_lines

    # POST /api/embed-chapters/{vid}
    captured: dict[str, Any] = {}

    def _fake_embed(*, mkv_path, chapters, highlights, mode):
        captured["chapters"] = chapters
        captured["mode"] = mode
        return {"success": True, "chapters_count": len(chapters)}

    monkeypatch.setattr(media_router, "embed_chapters_into_mkv", _fake_embed)
    r_emb = client.post(f"/api/embed-chapters/{vid}", json={"mode": "chapters"})
    assert r_emb.status_code == 200
    assert captured["chapters"] == [
        {"timestamp": "00:00:00", "title": "Abertura custom"},
        {"timestamp": "00:04:10", "title": "Parte custom"},
        {"timestamp": "00:12:00", "title": "Encerramento custom"},
    ]


def test_html_aba_publicar_remove_readonly_e_inclui_controles_de_salvamento():
    html = (Path(__file__).resolve().parent.parent / "app" / "static" / "index.html").read_text(encoding="utf-8")
    for field_id in ("pack-desc", "pack-tags", "pack-chapters"):
        assert f'id="{field_id}"' in html
        # Não deve mais conter readonly nesses campos
        idx = html.index(f'id="{field_id}"')
        tag = html[idx : html.index(">", idx) + 1]
        assert "readonly" not in tag, f"Campo #{field_id} ainda tem readonly: {tag}"

    for ctrl_id in (
        "pack-save-status",
        "btn-pack-reset",
        "btn-pack-save",
        "pack-desc-edited",
        "pack-tags-edited",
        "pack-chapters-edited",
    ):
        assert f'id="{ctrl_id}"' in html
