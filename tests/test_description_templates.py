"""Testes unitários e de API para múltiplos modelos de descrição com marcadores de posição."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.ai.youtube import (
    DEFAULT_DESCRIPTION_PROFILE_NAME,
    MAX_DESCRIPTION_PROFILES,
    MAX_DESCRIPTION_TEMPLATE_CHARS,
    YT_MAX_DESC_CHARS,
    build_youtube_description,
    find_unknown_description_placeholders,
    render_description_template,
)


def _setup_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, seed_video: bool = False):
    import app.config as cfg
    import app.database as db
    from app.main import API_AUTH_TOKEN, app

    db_path = tmp_path / "banido_tpl_test.db"
    settings_json = tmp_path / "settings.json"
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings_json)
    monkeypatch.setattr(cfg, "OBS_RECORDINGS_DIR", obs_dir)
    db._invalidate_settings_json_cache(settings_json)
    db.init_db()

    vid = 0
    if seed_video:
        mkv = obs_dir / "2026-12-10_21-30-00.mkv"
        mkv.write_bytes(b"\x1a\x45\xdf\xa3" + b"0" * 4096)
        conn = db.get_connection()
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, is_missing)
            VALUES (?, ?, 1.0, 4096, 3600.0, 1700000000.0, 'completed', 0)
            """,
            (mkv.name, str(mkv)),
        )
        vid = int(cur.lastrowid or 0)
        conn.commit()
        conn.close()

        ai_data: dict[str, Any] = {
            "main_game": "Phasmophobia",
            "session_summary": "Investigamos o corredor mais assombrado do mapa.",
            "title_options": ["Phasmophobia - O corredor amaldiçoado"],
            "chapters": [
                {"timestamp": "00:00:00", "title": "Introdução"},
                {"timestamp": "00:03:45", "title": "Primeiro susto no corredor"},
                {"timestamp": "00:08:12", "title": "Clutch no round final"},
            ],
            "topics": [{"topic": "Caçada no corredor", "timestamp": "00:03:45", "tags": ["Phasmophobia"]}],
            "highlights": [
                {
                    "start": 492.0,
                    "end": 540.0,
                    "start_time": "00:08:12",
                    "end_time": "00:09:00",
                    "score": 96,
                    "title": "Clutch final",
                }
            ],
            "segments": [{"start": 0.0, "end": 5.0, "speaker": "Banido", "text": "Entra no corredor!"}],
            "video_info": {"width": 1920, "height": 1080, "fps": 60.0},
        }
        db.save_video_result(
            video_id=vid,
            game_name="Phasmophobia",
            duration=3600.0,
            mosaic_path="",
            srt_path="",
            ai_data=ai_data,
        )

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    return client, vid, db


def test_perfil_customizado_ordem_blocos_ausentes_e_truncamento_antes_do_rodape():
    template = "{{resumo}}\n\n{{assuntos}}\n\n{{capitulos}}\n\nLinks: https://example.com"

    # 1) Ordem exata dos marcadores e omissão de bloco ausente (assuntos vazio) sem linhas em branco duplicadas
    ai_base = {
        "session_summary": "Resumo enxuto do corte curto.",
        "main_game": "Phasmophobia",
        "chapters": [
            {"timestamp": "00:00:00", "title": "Introdução"},
            {"timestamp": "00:03:45", "title": "Primeiro susto"},
            {"timestamp": "00:08:12", "title": "Clutch final"},
        ],
        "topics": [],
    }
    desc = build_youtube_description(ai_base, template_body=template)
    assert desc == (
        "Resumo enxuto do corte curto.\n\n"
        "00:00:00 - Introdução\n"
        "00:03:45 - Primeiro susto\n"
        "00:08:12 - Clutch final\n\n"
        "Links: https://example.com"
    )
    assert "FICHA TÉCNICA" not in desc
    assert "brincadeiras, ironias" not in desc
    assert "\n\n\n" not in desc

    # 2) Truncamento de capítulos antes do rodapé ao passar de 5.000 caracteres
    many_chapters = [
        {
            "timestamp": f"{i // 3600:02d}:{(i % 3600) // 60:02d}:{i % 60:02d}",
            "title": f"Capítulo longo {idx} " + ("x" * 55),
        }
        for idx, i in enumerate(range(0, 120 * 20, 20))
    ]
    ai_long = {
        "session_summary": "Resumo da partida longa.",
        "main_game": "Phasmophobia",
        "chapters": many_chapters,
    }
    desc_long = build_youtube_description(ai_long, max_chars=YT_MAX_DESC_CHARS, template_body=template)
    assert len(desc_long) <= YT_MAX_DESC_CHARS
    assert desc_long.startswith("Resumo da partida longa.")
    assert desc_long.endswith("Links: https://example.com")
    assert "00:00:00 - Capítulo longo 0" in desc_long


def test_marcadores_desconhecidos_nao_geram_erro_e_sao_detectados():
    template = "{{resumo}}\n\n{{inexistente}}\n\n{{outro_invalido}} Texto fixo {chaves_simples}"
    unknown = find_unknown_description_placeholders(template)
    assert unknown == ["{{inexistente}}", "{{outro_invalido}}"]

    rendered = render_description_template(template, {"resumo": "Resumo ok"})
    assert "Resumo ok" in rendered
    assert "Texto fixo {chaves_simples}" in rendered
    assert "{{inexistente}}" not in rendered
    assert "{{outro_invalido}}" not in rendered
    assert "\n\n\n" not in rendered


def test_perfil_padrao_salvo_usado_por_build_youtube_description(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, _vid, _db = _setup_env(tmp_path, monkeypatch, seed_video=False)

    # Cria perfil customizado e define como padrão
    res = client.post(
        "/api/description-templates",
        json={
            "name": "Corte curto",
            "body": "{{resumo}}\n\n{{capitulos}}\n\nDiscord: https://example.com/discord",
            "set_as_default": True,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["default_template_id"] == body["profile"]["id"]
    assert body["unknown_placeholders"] == []

    # build_youtube_description sem template_body usa o perfil padrão salvo
    desc = build_youtube_description(
        {
            "session_summary": "Jogada rápida",
            "main_game": "Valorant",
            "chapters": [
                {"timestamp": "00:00:00", "title": "Começo"},
                {"timestamp": "00:01:00", "title": "Final"},
            ],
        }
    )
    assert desc.startswith("Jogada rápida\n\n00:00:00 - Começo")
    assert desc.endswith("Discord: https://example.com/discord")
    assert "FICHA TÉCNICA" not in desc
    assert "brincadeiras, ironias" not in desc


def test_api_crud_limites_avisos_e_autenticacao(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, _vid, _db = _setup_env(tmp_path, monkeypatch, seed_video=False)

    # Sem X-Banido-Token -> 403
    from app.main import app

    unauth = TestClient(app)
    assert unauth.get("/api/description-templates").status_code == 403

    # Inicialização automática com Padrão Banido Studio
    r_list = client.get("/api/description-templates")
    assert r_list.status_code == 200
    data = r_list.json()
    assert len(data["profiles"]) == 1
    assert data["profiles"][0]["name"] == DEFAULT_DESCRIPTION_PROFILE_NAME
    default_id = data["default_template_id"]

    # Não permite excluir o último perfil restante
    r_del_last = client.delete(f"/api/description-templates/{default_id}")
    assert r_del_last.status_code == 400

    # Validação de tamanho máximo (4.000 caracteres)
    r_too_big = client.post(
        "/api/description-templates",
        json={"name": "Gigante", "body": "a" * (MAX_DESCRIPTION_TEMPLATE_CHARS + 1)},
    )
    assert r_too_big.status_code == 400

    # Criar com marcador desconhecido gera aviso claro sem falhar
    r_unknown = client.post(
        "/api/description-templates",
        json={"name": "Com aviso", "body": "{{resumo}}\n\n{{inexistente}}"},
    )
    assert r_unknown.status_code == 200
    payload_unknown = r_unknown.json()
    assert payload_unknown["unknown_placeholders"] == ["{{inexistente}}"]
    assert payload_unknown["warnings"]
    created_id = payload_unknown["profile"]["id"]

    # Atualizar e definir como padrão
    r_put = client.put(
        f"/api/description-templates/{created_id}",
        json={"name": "Com aviso editado", "set_as_default": True},
    )
    assert r_put.status_code == 200
    assert r_put.json()["default_template_id"] == created_id

    # Excluir perfil padrão promove o restante automaticamente
    r_del = client.delete(f"/api/description-templates/{created_id}")
    assert r_del.status_code == 200
    assert r_del.json()["default_template_id"] == default_id
    assert len(r_del.json()["profiles"]) == 1

    # Limite de 20 perfis
    for i in range(MAX_DESCRIPTION_PROFILES - 1):
        r_add = client.post(
            "/api/description-templates",
            json={"name": f"Perfil {i + 2}", "body": "{{resumo}}"},
        )
        assert r_add.status_code == 200

    r_over = client.post(
        "/api/description-templates",
        json={"name": "Perfil 21", "body": "{{resumo}}"},
    )
    assert r_over.status_code == 400


def test_apply_description_template_no_video(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    client, vid, _db = _setup_env(tmp_path, monkeypatch, seed_video=True)

    r_create = client.post(
        "/api/description-templates",
        json={
            "name": "Corte curto (sem ficha)",
            "body": "{{resumo}}\n\n{{capitulos}}\n\nTwitch: https://twitch.tv/banidostudio",
        },
    )
    assert r_create.status_code == 200
    tpl_id = r_create.json()["profile"]["id"]

    r_apply = client.post(
        f"/api/video/{vid}/apply-description-template",
        json={"template_id": tpl_id},
    )
    assert r_apply.status_code == 200
    res_body = r_apply.json()
    assert res_body["success"] is True
    assert res_body["template_id"] == tpl_id
    assert len(res_body["youtube_description"]) <= YT_MAX_DESC_CHARS
    assert "Investigamos o corredor mais assombrado do mapa." in res_body["youtube_description"]
    assert "00:00:00 - Introdução" in res_body["youtube_description"]
    assert "Twitch: https://twitch.tv/banidostudio" in res_body["youtube_description"]
    assert "FICHA TÉCNICA" not in res_body["youtube_description"]
    assert res_body["youtube_overrides_active"]["youtube_description"] is True

    # Recarregar vídeo mantém a descrição aplicada
    r_get = client.get(f"/api/video/{vid}")
    assert r_get.status_code == 200
    assert r_get.json()["data"]["youtube_description"] == res_body["youtube_description"]
