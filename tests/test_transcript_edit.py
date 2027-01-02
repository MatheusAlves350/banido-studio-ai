import pytest
import math
import random

"""Editor de transcrição (A6): arquivo de edições, sugestões para o glossário e rotas."""

import json
import os
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient

from app.transcription import edits as ed


def test_salvar_carregar_e_apagar(tmp_path):
    assert ed.load_edits(7, tmp_path) == {}
    ed.save_edits(7, {"0": {"start": 1.0, "original": "a", "text": "b", "edited_at": "x"}}, tmp_path)
    assert ed.load_edits(7, tmp_path)["0"]["text"] == "b"
    ed.save_edits(7, {}, tmp_path)
    assert not (tmp_path / "7.json").exists()


def test_reaplica_pelo_instante_de_inicio():
    segs = [{"start": 0.0, "text": "oi"}, {"start": 10.2, "text": "e ai jett"}]
    edits = {
        "5": {"start": 10.0, "original": "e ai jett", "text": "E aí, Jett"},
        "9": {"start": 99.0, "original": "x", "text": "y"},
    }
    applied, updated = ed.reapply_edits(segs, edits)
    assert applied == 1
    assert segs[1]["text"] == "E aí, Jett" and segs[0]["text"] == "oi"
    assert "1" in updated and updated["1"]["start"] == 10.2
    assert "5" not in updated and "9" not in updated
    assert "unmatched_9" in updated


def test_palavras_corrigidas_e_sugestoes():
    assert ed.corrected_words("o jet foi la", "o Jett foi la") == ["Jett"]
    assert ed.corrected_words("oi tudo bem", "oi tudo bem agora") == []
    edits = {
        "1": {"original": "o jet foi", "text": "o Jett foi"},
        "2": {"original": "manda jet", "text": "manda Jett"},
        "3": {"original": "sova aqui", "text": "Sova aqui"},
    }
    assert ed.suggest_glossary_terms(edits, []) == ["Jett"]
    assert ed.suggest_glossary_terms(edits, ["jett"]) == []


def test_rotas_editar_e_desfazer(tmp_path, monkeypatch):
    from app import config
    from app import database as db
    from app import main as m
    from app.transcription import glossary

    obs = tmp_path / "obs"
    obs.mkdir()
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ed, "EDITS_DIR", tmp_path / "edicoes")
    monkeypatch.setattr(glossary, "GLOSSARY_PATH", tmp_path / "glossario.txt")
    monkeypatch.setattr("app.routers.transcript.list_known_voice_names", lambda exclude_host=False: [])
    db.init_db()

    mkv = obs / "sessao.mkv"
    mkv.write_bytes(b"x")
    os.utime(mkv, (time.time() - 3600, time.time() - 3600))  # arquivo "estável" para o sincronizador
    db.sync_obs_videos(obs)
    video = db.get_all_videos()[0]
    vid = video["id"]
    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "oi gente", "cluster_tag": "A"},
        {"start": 2.0, "end": 4.0, "speaker": "Beto", "text": "o jet chegou", "cluster_tag": "B"},
    ]
    db.save_video_result(vid, "Valorant", 4.0, "", str(mkv.with_suffix(".srt")), {"segments": segs, "hype_scores": []})

    client = TestClient(m.app)
    h = {"X-Banido-Token": m.API_AUTH_TOKEN}
    url = f"/api/video/{vid}/transcript"

    r = client.post(f"{url}/edit", json={"index": 1, "start": 2.0, "text": "  o   Jett chegou  "}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "o Jett chegou"
    assert "youtube_description" in r.json()
    assert r.json()["edits"]["1"]["original"] == "o jet chegou"
    assert "o Jett chegou" in mkv.with_suffix(".srt").read_text(encoding="utf-8")
    assert db.get_video_by_id(vid)["data"]["segments"][1]["text"] == "o Jett chegou"
    assert client.get(f"/api/video/{vid}", headers=h).json()["transcript_edits"]["1"]["text"] == "o Jett chegou"

    # segunda edição mantém o original da primeira
    r = client.post(f"{url}/edit", json={"index": 1, "start": 2.0, "text": "o Jett chegou logo"}, headers=h)
    assert r.json()["edits"]["1"]["original"] == "o jet chegou"

    r = client.post(f"{url}/undo", json={"index": 1, "start": 2.0}, headers=h)
    assert r.json()["text"] == "o jet chegou"
    assert r.json()["edits"] == {}
    assert "o jet chegou" in mkv.with_suffix(".srt").read_text(encoding="utf-8")

    # proteção contra chave antiga desalinhada no arquivo de edições (ex.: após reprocessar)
    ed.save_edits(vid, {"0": {"start": 99.0, "original": "texto de outra fala", "text": "outro", "edited_at": "x"}})
    assert client.post(f"{url}/undo", json={"index": 0, "start": 0.0}, headers=h).status_code == 404
    assert db.get_video_by_id(vid)["data"]["segments"][0]["text"] == "oi gente"

    assert client.post(f"{url}/undo", json={"index": 1, "start": 2.0}, headers=h).status_code == 404
    assert client.post(f"{url}/edit", json={"index": 1, "start": 2.0, "text": "  "}, headers=h).status_code == 400
    assert client.post(f"{url}/edit", json={"index": 1, "start": 50.0, "text": "x"}, headers=h).status_code == 409


def test_reaplica_texto_e_locutor_retrocompativel():
    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "oi"},
        {"start": 10.2, "end": 12.0, "speaker": "Vários", "text": "e ai", "multi_speaker": True},
    ]
    edits = {
        "0": {"start": 0.0, "original": "oi", "text": "olá"},
        "5": {
            "start": 10.0,
            "original": "e ai",
            "text": "E aí",
            "original_speaker": "Vários",
            "speaker": "Lucas",
            "original_multi_speaker": True,
            "multi_speaker": False,
        },
    }
    applied, updated = ed.reapply_edits(segs, edits)
    assert applied == 2
    assert segs[0]["text"] == "olá"
    assert segs[0]["speaker"] == "Ana"
    assert segs[1]["text"] == "E aí"
    assert segs[1]["speaker"] == "Lucas"
    assert segs[1]["multi_speaker"] is False
    assert updated["1"]["speaker"] == "Lucas"


def test_editar_desfazer_locutor_e_download_srt_txt(tmp_path, monkeypatch):
    from app import config
    from app import database as db
    from app import main as m
    from app.transcription import glossary

    obs = tmp_path / "obs"
    obs.mkdir()
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ed, "EDITS_DIR", tmp_path / "edicoes")
    monkeypatch.setattr(glossary, "GLOSSARY_PATH", tmp_path / "glossario.txt")
    monkeypatch.setattr("app.routers.transcript.list_known_voice_names", lambda exclude_host=False: ["Lucas", "Rafael"])
    db.init_db()

    mkv = obs / "2026-12-10 sessao.mkv"
    mkv.write_bytes(b"x")
    os.utime(mkv, (time.time() - 3600, time.time() - 3600))
    db.sync_obs_videos(obs)
    video = db.get_all_videos()[0]
    vid = video["id"]
    segs = [
        {"start": 0.0, "end": 2.5, "speaker": "Ana", "text": "oi gente"},
        {"start": 2.5, "end": 5.0, "speaker": "Beto", "text": "corre pro barco"},
        {"start": 5.0, "end": 7.0, "speaker": "Vários", "text": "socorro", "multi_speaker": True},
    ]
    db.save_video_result(
        vid, "Lethal Company", 7.0, "", str(mkv.with_suffix(".srt")), {"segments": segs, "hype_scores": []}
    )

    client = TestClient(m.app)
    h = {"X-Banido-Token": m.API_AUTH_TOKEN}
    url = f"/api/video/{vid}/transcript"

    # 1. Editar apenas o locutor de uma fala
    r = client.post(
        f"{url}/edit", json={"index": 1, "start": 2.5, "text": "corre pro barco", "speaker": "Lucas"}, headers=h
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["speaker"] == "Lucas"
    assert body["edits"]["1"]["original_speaker"] == "Beto"
    assert body["edits"]["1"]["speaker"] == "Lucas"
    assert "[Lucas]: corre pro barco" in mkv.with_suffix(".srt").read_text(encoding="utf-8")

    # 2. Reatribuir fala com multi_speaker=True para um locutor específico
    r_multi = client.post(
        f"{url}/edit", json={"index": 2, "start": 5.0, "text": "socorro!", "speaker": "Rafael"}, headers=h
    )
    assert r_multi.status_code == 200, r_multi.text
    assert "[Rafael]: socorro!" in mkv.with_suffix(".srt").read_text(encoding="utf-8")

    # 3. Download .srt e .txt refletindo as edições salvas em UTF-8
    r_srt = client.get(f"{url}/download?format=srt", headers=h)
    assert r_srt.status_code == 200
    assert "attachment" in r_srt.headers["content-disposition"]
    assert ".srt" in r_srt.headers["content-disposition"]
    srt_text = r_srt.content.decode("utf-8")
    assert "[Lucas]: corre pro barco" in srt_text
    assert "[Rafael]: socorro!" in srt_text

    r_txt = client.get(f"{url}/download?format=txt", headers=h)
    assert r_txt.status_code == 200
    assert ".txt" in r_txt.headers["content-disposition"]
    txt_text = r_txt.content.decode("utf-8")
    assert "[00:00:02] [Lucas]: corre pro barco" in txt_text
    assert "[00:00:05] [Rafael]: socorro!" in txt_text

    # Formato inválido e vídeo inexistente
    assert client.get(f"{url}/download?format=pdf", headers=h).status_code == 400
    assert client.get("/api/video/99999/transcript/download?format=srt", headers=h).status_code == 404

    # 4. Desfazer restaura texto, locutor e multi_speaker originais
    r_undo = client.post(f"{url}/undo", json={"index": 1, "start": 2.5}, headers=h)
    assert r_undo.status_code == 200
    assert r_undo.json()["speaker"] == "Beto"
    assert "[Beto]: corre pro barco" in mkv.with_suffix(".srt").read_text(encoding="utf-8")

    r_undo_multi = client.post(f"{url}/undo", json={"index": 2, "start": 5.0}, headers=h)
    assert r_undo_multi.status_code == 200
    assert r_undo_multi.json()["speaker"] == "Vários"
    assert db.get_video_by_id(vid)["data"]["segments"][2]["multi_speaker"] is True

    # 5. Retrocompatibilidade com JSON legado (sem original_speaker)
    ed.save_edits(vid, {"0": {"start": 0.0, "original": "oi gente", "text": "olá gente", "edited_at": "x"}})
    r_legacy_undo = client.post(f"{url}/undo", json={"index": 0, "start": 0.0}, headers=h)
    assert r_legacy_undo.status_code == 200
    assert r_legacy_undo.json()["text"] == "oi gente"
    assert r_legacy_undo.json()["speaker"] == "Ana"

    # Locutor vazio explícito retorna 400
    assert (
        client.post(
            f"{url}/edit", json={"index": 0, "start": 0.0, "text": "oi", "speaker": "   "}, headers=h
        ).status_code
        == 400
    )


def _setup_batch_test_env(tmp_path, monkeypatch, segments):
    from app import config
    from app import database as db
    from app import main as m
    from app.transcription import glossary

    obs = tmp_path / "obs"
    obs.mkdir()
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ed, "EDITS_DIR", tmp_path / "edicoes")
    monkeypatch.setattr(glossary, "GLOSSARY_PATH", tmp_path / "glossario.txt")
    monkeypatch.setattr("app.routers.transcript.list_known_voice_names", lambda exclude_host=False: [])
    db.init_db()

    mkv = obs / "sessao_longa.mkv"
    mkv.write_bytes(b"x")
    os.utime(mkv, (time.time() - 3600, time.time() - 3600))
    db.sync_obs_videos(obs)
    video = db.get_all_videos()[0]
    vid = video["id"]
    srt_path = mkv.with_suffix(".srt")
    db.save_video_result(vid, "Valorant", 20.0, "", str(srt_path), {"segments": segments, "hype_scores": []})
    client = TestClient(m.app)
    headers = {"X-Banido-Token": m.API_AUTH_TOKEN}
    return client, headers, vid, srt_path, db


def test_replace_all_e_undo_batch_com_filtros_e_export_unico(tmp_path, monkeypatch):
    from app.routers import transcript as transcript_router

    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Matheus", "text": "o jet entrou no bomb e o jet caiu"},
        {"start": 2.0, "end": 4.0, "speaker": "Lucas", "text": "esse objeto tem jetpack e Jet aqui"},
        {"start": 4.0, "end": 6.0, "speaker": "Beto", "text": "cuidado com o JET na garagem", "overlap": True},
        {"start": 6.0, "end": 8.0, "speaker": "Matheus", "text": "outra fala sem o termo"},
    ]
    client, headers, vid, srt_path, db = _setup_batch_test_env(tmp_path, monkeypatch, segs)
    url = f"/api/video/{vid}/transcript"

    # Editar manualmente fala 0 antes do lote para conferir preservação de `original`
    r_manual = client.post(
        f"{url}/edit",
        json={"index": 0, "start": 0.0, "text": "o jet entrou rápido no bomb e o jet caiu"},
        headers=headers,
    )
    assert r_manual.status_code == 200

    # Editar manualmente fala 3 (não afetada pelo lote) para garantir que undo-batch não a apague
    r_other = client.post(
        f"{url}/edit",
        json={"index": 3, "start": 6.0, "text": "outra fala ajustada à mão"},
        headers=headers,
    )
    assert r_other.status_code == 200

    srt_calls = []
    orig_export = transcript_router.export_srt_file

    def tracked_export(segments_arg, path_arg):
        srt_calls.append(path_arg)
        return orig_export(segments_arg, path_arg)

    monkeypatch.setattr(transcript_router, "export_srt_file", tracked_export)

    # 1. replace-all com whole_word=True e case_sensitive=False: ignora "objeto" e "jetpack"
    r_batch = client.post(
        f"{url}/replace-all",
        json={"find": "jet", "replace": "Jett", "whole_word": True, "case_sensitive": False},
        headers=headers,
    )
    assert r_batch.status_code == 200, r_batch.text
    body = r_batch.json()
    assert body["batch_id"]
    assert body["replaced_segments"] == 3
    assert body["replaced_occurrences"] == 4
    assert len(srt_calls) == 1  # export_srt_file chamado UMA única vez para todo o lote
    assert "Jett" in body["glossary_suggestions"]

    saved_segs = db.get_video_by_id(vid)["data"]["segments"]
    assert saved_segs[0]["text"] == "o Jett entrou rápido no bomb e o Jett caiu"
    assert saved_segs[1]["text"] == "esse objeto tem jetpack e Jett aqui"
    assert saved_segs[2]["text"] == "cuidado com o Jett na garagem"
    assert saved_segs[3]["text"] == "outra fala ajustada à mão"

    # Preserva o `original` da primeira edição individual na fala 0
    assert body["edits"]["0"]["original"] == "o jet entrou no bomb e o jet caiu"
    assert body["edits"]["0"]["batch_id"] == body["batch_id"]
    assert "o Jett entrou rápido no bomb e o Jett caiu" in srt_path.read_text(encoding="utf-8")

    # 2. undo-batch restaura exatamente o estado anterior de cada fala afetada em uma única gravação
    srt_calls.clear()
    r_undo = client.post(
        f"{url}/undo-batch",
        json={"batch_id": body["batch_id"]},
        headers=headers,
    )
    assert r_undo.status_code == 200, r_undo.text
    undo_body = r_undo.json()
    assert undo_body["restored_segments"] == 3
    assert len(srt_calls) == 1  # export_srt_file chamado UMA única vez no desfazer

    restored_segs = db.get_video_by_id(vid)["data"]["segments"]
    assert restored_segs[0]["text"] == "o jet entrou rápido no bomb e o jet caiu"
    assert restored_segs[1]["text"] == "esse objeto tem jetpack e Jet aqui"
    assert restored_segs[2]["text"] == "cuidado com o JET na garagem"
    # Edição manual da fala 3 continua intacta
    assert restored_segs[3]["text"] == "outra fala ajustada à mão"
    assert "3" in undo_body["edits"]
    # Edição manual prévia da fala 0 também foi restaurada com o `original` intacto
    assert undo_body["edits"]["0"]["original"] == "o jet entrou no bomb e o jet caiu"
    assert undo_body["edits"]["0"]["text"] == "o jet entrou rápido no bomb e o jet caiu"
    # Falas 1 e 2 não tinham edição anterior, então saem do mapa de edições
    assert "1" not in undo_body["edits"]
    assert "2" not in undo_body["edits"]

    # Tentar desfazer o mesmo lote de novo retorna 404
    assert client.post(f"{url}/undo-batch", json={"batch_id": body["batch_id"]}, headers=headers).status_code == 404


def test_undo_batch_preserva_metadados_de_locutor_editado_apos_lote(tmp_path, monkeypatch):
    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Beto", "text": "o jet chegou aqui"},
        {"start": 2.0, "end": 4.0, "speaker": "Vários", "text": "cuidado com o jet", "multi_speaker": True},
        {"start": 4.0, "end": 6.0, "speaker": "Ana", "text": "o jet subiu"},
    ]
    client, headers, vid, srt_path, db = _setup_batch_test_env(tmp_path, monkeypatch, segs)
    url = f"/api/video/{vid}/transcript"

    # 1. Substituição em lote nas três falas
    r_batch = client.post(
        f"{url}/replace-all",
        json={"find": "jet", "replace": "Jett", "whole_word": True, "case_sensitive": False},
        headers=headers,
    )
    assert r_batch.status_code == 200, r_batch.text
    batch_id = r_batch.json()["batch_id"]
    assert batch_id

    # 2. Editar locutor da fala 0 e da fala 1 (multi_speaker=True -> locutor único) depois do lote
    r_spk0 = client.post(
        f"{url}/edit",
        json={"index": 0, "start": 0.0, "text": "o Jett chegou aqui", "speaker": "Lucas"},
        headers=headers,
    )
    assert r_spk0.status_code == 200, r_spk0.text

    r_spk1 = client.post(
        f"{url}/edit",
        json={"index": 1, "start": 2.0, "text": "cuidado com o Jett", "speaker": "Rafael"},
        headers=headers,
    )
    assert r_spk1.status_code == 200, r_spk1.text

    # 3. Desfazer o lote: texto volta ao anterior, mas locutores e metadados em edits são preservados
    r_undo_batch = client.post(f"{url}/undo-batch", json={"batch_id": batch_id}, headers=headers)
    assert r_undo_batch.status_code == 200, r_undo_batch.text
    undo_body = r_undo_batch.json()
    assert undo_body["restored_segments"] == 3
    assert undo_body["glossary_suggestions"] == []

    saved_segs = db.get_video_by_id(vid)["data"]["segments"]
    assert saved_segs[0]["text"] == "o jet chegou aqui"
    assert saved_segs[0]["speaker"] == "Lucas"
    assert saved_segs[1]["text"] == "cuidado com o jet"
    assert saved_segs[1]["speaker"] == "Rafael"
    assert saved_segs[1]["multi_speaker"] is False
    assert saved_segs[2]["text"] == "o jet subiu"
    assert saved_segs[2]["speaker"] == "Ana"

    srt_content = srt_path.read_text(encoding="utf-8")
    assert "[Lucas]: o jet chegou aqui" in srt_content
    assert "[Rafael]: cuidado com o jet" in srt_content
    assert "[Ana]: o jet subiu" in srt_content

    # Fala 2 não teve edição de locutor, então sai de edits; falas 0 e 1 preservam metadados de locutor
    assert "2" not in undo_body["edits"]
    assert undo_body["edits"]["0"]["original"] == "o jet chegou aqui"
    assert undo_body["edits"]["0"]["text"] == "o jet chegou aqui"
    assert undo_body["edits"]["0"]["original_speaker"] == "Beto"
    assert undo_body["edits"]["0"]["speaker"] == "Lucas"
    assert undo_body["edits"]["1"]["original"] == "cuidado com o jet"
    assert undo_body["edits"]["1"]["text"] == "cuidado com o jet"
    assert undo_body["edits"]["1"]["original_speaker"] == "Vários"
    assert undo_body["edits"]["1"]["speaker"] == "Rafael"
    assert undo_body["edits"]["1"]["original_multi_speaker"] is True
    assert undo_body["edits"]["1"]["multi_speaker"] is False

    # Reaplicação após reprocessamento reaplica o locutor salvo sem reaplicar o texto desfeito do lote
    reprocessed = [
        {"start": 0.0, "end": 2.0, "speaker": "Beto", "text": "o jet chegou aqui"},
        {"start": 2.0, "end": 4.0, "speaker": "Vários", "text": "cuidado com o jet", "multi_speaker": True},
        {"start": 4.0, "end": 6.0, "speaker": "Ana", "text": "o jet subiu"},
    ]
    applied, _ = ed.reapply_edits(reprocessed, ed.load_edits(vid))
    assert applied == 2
    assert reprocessed[0]["text"] == "o jet chegou aqui"
    assert reprocessed[0]["speaker"] == "Lucas"
    assert reprocessed[1]["text"] == "cuidado com o jet"
    assert reprocessed[1]["speaker"] == "Rafael"
    assert reprocessed[1]["multi_speaker"] is False

    # 4. Desfazer individualmente retorna 200 e restaura locutor e multi_speaker originais
    r_undo0 = client.post(f"{url}/undo", json={"index": 0, "start": 0.0}, headers=headers)
    assert r_undo0.status_code == 200, r_undo0.text
    assert r_undo0.json()["text"] == "o jet chegou aqui"
    assert r_undo0.json()["speaker"] == "Beto"

    r_undo1 = client.post(f"{url}/undo", json={"index": 1, "start": 2.0}, headers=headers)
    assert r_undo1.status_code == 200, r_undo1.text
    assert r_undo1.json()["text"] == "cuidado com o jet"
    assert r_undo1.json()["speaker"] == "Vários"
    assert r_undo1.json()["edits"] == {}

    final_segs = db.get_video_by_id(vid)["data"]["segments"]
    assert final_segs[0]["speaker"] == "Beto"
    assert final_segs[1]["speaker"] == "Vários"
    assert final_segs[1]["multi_speaker"] is True


def test_undo_batch_com_edicao_previa_de_texto_e_trocas_de_locutor_antes_e_depois(tmp_path, monkeypatch):
    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Beto", "text": "o jet chegou"},
        {"start": 2.0, "end": 4.0, "speaker": "Ana", "text": "manda o jet"},
        {"start": 4.0, "end": 6.0, "speaker": "Vários", "text": "olha o jet", "multi_speaker": True},
    ]
    client, headers, vid, _srt_path, db = _setup_batch_test_env(tmp_path, monkeypatch, segs)
    url = f"/api/video/{vid}/transcript"

    # Antes do lote:
    # - fala 0: edita texto e locutor (Beto -> Lucas)
    # - fala 1: edita texto e locutor (Ana -> Carla), mas o usuário vai desfazer antes do undo-batch
    # - fala 2: edita apenas locutor (Vários -> Rafael), mas o usuário vai desfazer antes do undo-batch
    assert (
        client.post(
            f"{url}/edit",
            json={"index": 0, "start": 0.0, "text": "o jet chegou rápido", "speaker": "Lucas"},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{url}/edit",
            json={"index": 1, "start": 2.0, "text": "manda o jet agora", "speaker": "Carla"},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"{url}/edit",
            json={"index": 2, "start": 4.0, "text": "olha o jet", "speaker": "Rafael"},
            headers=headers,
        ).status_code
        == 200
    )

    # Aplica replace-all nas três falas
    r_batch = client.post(
        f"{url}/replace-all",
        json={"find": "jet", "replace": "Jett", "whole_word": True, "case_sensitive": False},
        headers=headers,
    )
    assert r_batch.status_code == 200, r_batch.text
    batch_id = r_batch.json()["batch_id"]

    # Depois do lote:
    # - fala 0: troca o locutor novamente (Lucas -> Rafael)
    # - fala 1 e fala 2: usuário desfaz individualmente antes de chamar undo-batch
    assert (
        client.post(
            f"{url}/edit",
            json={"index": 0, "start": 0.0, "text": "o Jett chegou rápido", "speaker": "Rafael"},
            headers=headers,
        ).status_code
        == 200
    )
    assert client.post(f"{url}/undo", json={"index": 1, "start": 2.0}, headers=headers).status_code == 200
    assert client.post(f"{url}/undo", json={"index": 2, "start": 4.0}, headers=headers).status_code == 200

    # Desfazer o lote
    r_undo_batch = client.post(f"{url}/undo-batch", json={"batch_id": batch_id}, headers=headers)
    assert r_undo_batch.status_code == 200, r_undo_batch.text
    edits_after = r_undo_batch.json()["edits"]

    # Fala 0: volta ao texto editado antes do lote, preserva original do texto e locutor mais recente (Rafael, original Beto)
    assert edits_after["0"]["original"] == "o jet chegou"
    assert edits_after["0"]["text"] == "o jet chegou rápido"
    assert edits_after["0"]["original_speaker"] == "Beto"
    assert edits_after["0"]["speaker"] == "Rafael"

    # Fala 1: tinha edição prévia de texto, mas locutor já foi desfeito -> não reintroduz campos obsoletos de locutor
    assert edits_after["1"]["original"] == "manda o jet"
    assert edits_after["1"]["text"] == "manda o jet agora"
    assert "original_speaker" not in edits_after["1"]
    assert "speaker" not in edits_after["1"]

    # Fala 2: tinha só edição prévia de locutor e já foi desfeita -> não reintroduz entrada fantasma nem locutor obsoleto
    assert "2" not in edits_after
    saved_after = db.get_video_by_id(vid)["data"]["segments"]
    assert saved_after[2]["speaker"] == "Vários"
    assert saved_after[2]["multi_speaker"] is True

    # Desfazer individualmente a fala 0 restaura texto original e locutor inicial (Beto)
    r_undo0 = client.post(f"{url}/undo", json={"index": 0, "start": 0.0}, headers=headers)
    assert r_undo0.status_code == 200, r_undo0.text
    assert r_undo0.json()["text"] == "o jet chegou"
    assert r_undo0.json()["speaker"] == "Beto"

    # Desfazer individualmente a fala 1 restaura o texto original mantendo o locutor já restaurado (Ana)
    r_undo1 = client.post(f"{url}/undo", json={"index": 1, "start": 2.0}, headers=headers)
    assert r_undo1.status_code == 200, r_undo1.text
    assert r_undo1.json()["text"] == "manda o jet"
    assert r_undo1.json()["speaker"] == "Ana"


def test_replace_all_case_sensitive_sem_whole_word_e_filtros(tmp_path, monkeypatch):
    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Matheus", "text": "objeto com jet e JET"},
        {"start": 2.0, "end": 4.0, "speaker": "Lucas", "text": "objeto com jet aqui", "overlap": True},
    ]
    client, headers, vid, _srt_path, db = _setup_batch_test_env(tmp_path, monkeypatch, segs)
    url = f"/api/video/{vid}/transcript"

    # Sem whole_word e com case_sensitive=True + filtro de speaker=Matheus
    r = client.post(
        f"{url}/replace-all",
        json={
            "find": "jet",
            "replace": "Jett",
            "whole_word": False,
            "case_sensitive": True,
            "speaker": "Matheus",
        },
        headers=headers,
    )
    assert r.status_code == 200, r.text
    assert r.json()["replaced_segments"] == 1
    assert r.json()["replaced_occurrences"] == 2  # "ob[jet]o" + "jet", mas não "JET"
    saved = db.get_video_by_id(vid)["data"]["segments"]
    assert saved[0]["text"] == "obJetto com Jett e JET"
    assert saved[1]["text"] == "objeto com jet aqui"  # Lucas não foi alterado

    # Filtro overlap_only=True afeta apenas a fala sobreposta (Lucas)
    r_ov = client.post(
        f"{url}/replace-all",
        json={"find": "jet", "replace": "Jett", "whole_word": True, "overlap_only": True},
        headers=headers,
    )
    assert r_ov.status_code == 200, r_ov.text
    assert r_ov.json()["replaced_segments"] == 1
    saved2 = db.get_video_by_id(vid)["data"]["segments"]
    assert saved2[1]["text"] == "objeto com Jett aqui"

    # Validação de entrada inválida (termo vazio / fala resultante vazia)
    assert client.post(f"{url}/replace-all", json={"find": "   ", "replace": "x"}, headers=headers).status_code == 400
    assert (
        client.post(
            f"{url}/replace-all",
            json={"find": "objeto com Jett aqui", "replace": ""},
            headers=headers,
        ).status_code
        == 400
    )


def test_export_srt_file_protege_contra_temporario_truncado(tmp_path, monkeypatch):
    from app.transcription import srt as srt_mod

    srt_path = tmp_path / "legenda.srt"
    original_content = "1\n00:00:00,000 --> 00:00:02,000\n[Ana]: conteúdo original intacto\n\n"
    srt_path.write_text(original_content, encoding="utf-8")

    # Simula conteúdo truncado/vazio (0 bytes): não deve sobrescrever o .srt original nem deixar .tmp
    monkeypatch.setattr(srt_mod, "format_srt_content", lambda _segs: "")
    try:
        srt_mod.export_srt_file([{"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "teste"}], srt_path)
        raise AssertionError("export_srt_file deveria falhar para temporário vazio/truncado")
    except OSError:
        pass

    assert srt_path.read_text(encoding="utf-8") == original_content
    assert list(tmp_path.glob("*.tmp")) == []


def test_export_srt_file_permite_lista_vazia_de_falas(tmp_path):
    from app.transcription import srt as srt_mod

    srt_path = tmp_path / "sem_falas.srt"
    srt_mod.export_srt_file([], srt_path)

    assert srt_path.exists()
    assert srt_path.stat().st_size == 0
    assert srt_path.read_text(encoding="utf-8") == ""
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []


def test_finalize_transcription_result_aceita_gravacao_sem_falas(tmp_path):
    import json

    from app.transcription.checkpoint import FINAL_TRANSCRIPTION_CHECKPOINT
    from app.transcription.pipeline import _finalize_transcription_result

    ckpt_dir = tmp_path / "ckpt"
    ckpt_dir.mkdir()
    srt_path = tmp_path / "silencio.srt"
    mkv_sig = "silencio.mkv|1024|1700000000"

    result = _finalize_transcription_result(
        audio_source_path=tmp_path / "audio.wav",
        raw_segments=[],
        has_isolated_mic=True,
        hype_scores=[],
        total_duration=12.5,
        mkv_sig=mkv_sig,
        temp_dir=ckpt_dir,
        output_srt_path=srt_path,
    )

    assert result["segments"] == []
    assert result["speaker_samples"] == {}
    assert result["srt_path"] == str(srt_path)
    assert srt_path.exists()
    assert srt_path.stat().st_size == 0
    assert list(tmp_path.glob("*.tmp")) == []
    assert list(tmp_path.glob(".*.tmp")) == []

    ckpt_path = ckpt_dir / FINAL_TRANSCRIPTION_CHECKPOINT
    assert ckpt_path.exists()
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    assert ckpt["mkv_sig"] == mkv_sig
    assert ckpt["segments"] == []
    assert ckpt["duration"] == 12.5


def _setup_optimized_video(tmp_path, monkeypatch, *, write_srt: bool = True):
    from app import config
    from app import database as db
    from app import main as m
    from app.transcription import glossary
    from app.transcription.srt import export_srt_file

    obs = tmp_path / "obs"
    obs.mkdir()
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs)
    monkeypatch.setattr(config, "DATABASE_DIR", tmp_path / "db_assets")
    (tmp_path / "db_assets" / "mosaics").mkdir(parents=True)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "opt.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ed, "EDITS_DIR", tmp_path / "edicoes")
    monkeypatch.setattr(glossary, "GLOSSARY_PATH", tmp_path / "glossario.txt")
    monkeypatch.setattr("app.routers.ai.list_known_voice_names", lambda exclude_host=False: ["Ana", "Beto", "Lucas"])
    db.init_db()

    mkv = obs / "sessao_longa.mkv"
    mkv.write_bytes(b"x")
    os.utime(mkv, (time.time() - 3600, time.time() - 3600))
    db.sync_obs_videos(obs)
    video = db.get_all_videos()[0]
    vid = video["id"]
    srt_path = mkv.with_suffix(".srt")
    segs = [
        {"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "oi gente", "cluster_tag": "A"},
        {"start": 2.0, "end": 4.5, "speaker": "Beto", "text": "o jet chegou", "cluster_tag": "B"},
    ]
    if write_srt:
        export_srt_file(segs, srt_path)
    db.save_video_result(
        vid,
        "Valorant",
        4.5,
        "",
        str(srt_path),
        {
            "main_game": "Valorant",
            "session_summary": "Partida acirrada.",
            "segments": segs,
            "hype_scores": [{"start": 0.0, "end": 5.0, "score": 82}],
            "raw_transcript_prompt": "[00:00] Ana: oi gente\n[00:02] Beto: o jet chegou",
            "youtube_description": "DESCRICAO_EXISTENTE_ORIGINAL",
            "chapters": [{"timestamp": "00:00:00", "title": "Início"}],
        },
    )
    client = TestClient(m.app)
    headers = {"X-Banido-Token": m.API_AUTH_TOKEN}
    return db, client, headers, vid, srt_path


def test_edicao_e_undo_texto_nao_chamam_save_video_result_prompt_ou_descricao(tmp_path, monkeypatch):
    import pytest
    from app.ai import prompt as ai_prompt
    from app.routers import transcript as rt

    db, client, h, vid, srt_path = _setup_optimized_video(tmp_path, monkeypatch)
    url = f"/api/video/{vid}/transcript"

    monkeypatch.setattr(
        db, "save_video_result", lambda *a, **k: pytest.fail("save_video_result não deve rodar em edit/undo")
    )
    monkeypatch.setattr(
        ai_prompt,
        "format_transcript_for_ai",
        lambda *a, **k: pytest.fail("format_transcript_for_ai não deve rodar em edit/undo"),
    )
    monkeypatch.setattr(
        rt,
        "build_youtube_description",
        lambda *a, **k: pytest.fail("build_youtube_description não deve rodar sem troca de locutor"),
    )

    # Edição somente de texto
    r_edit = client.post(f"{url}/edit", json={"index": 1, "start": 2.0, "text": "o Jett chegou"}, headers=h)
    assert r_edit.status_code == 200, r_edit.text
    assert r_edit.json()["text"] == "o Jett chegou"
    assert r_edit.json()["youtube_description"] == "DESCRICAO_EXISTENTE_ORIGINAL"
    assert "o Jett chegou" in srt_path.read_text(encoding="utf-8")

    # raw_transcript_prompt foi invalidado, mas segmento e demais campos foram preservados
    stored = db.get_video_by_id(vid)
    assert stored is not None
    assert "raw_transcript_prompt" not in stored["data"]
    assert stored["data"]["segments"][1]["text"] == "o Jett chegou"
    assert stored["data"]["youtube_description"] == "DESCRICAO_EXISTENTE_ORIGINAL"
    assert stored["data"]["hype_scores"] == [{"start": 0.0, "end": 5.0, "score": 82}]

    # Desfazer somente de texto também não chama save_video_result, format_transcript_for_ai nem build_youtube_description
    r_undo = client.post(f"{url}/undo", json={"index": 1, "start": 2.0}, headers=h)
    assert r_undo.status_code == 200, r_undo.text
    assert r_undo.json()["text"] == "o jet chegou"
    assert r_undo.json()["youtube_description"] == "DESCRICAO_EXISTENTE_ORIGINAL"
    assert "o jet chegou" in srt_path.read_text(encoding="utf-8")


def test_edicao_locutor_recalcula_descricao_e_prompt_reconstroi_sob_demanda(tmp_path, monkeypatch):
    import pytest
    from app.routers import ai as rai
    from app.routers import transcript as rt

    db, client, h, vid, _srt_path = _setup_optimized_video(tmp_path, monkeypatch)
    url = f"/api/video/{vid}/transcript"

    monkeypatch.setattr(
        db, "save_video_result", lambda *a, **k: pytest.fail("save_video_result não deve rodar ao trocar locutor")
    )
    desc_calls = {"count": 0}
    real_build_desc = rt.build_youtube_description

    def spy_build_desc(ai_data):
        desc_calls["count"] += 1
        return real_build_desc(ai_data)

    monkeypatch.setattr(rt, "build_youtube_description", spy_build_desc)

    # Troca de locutor recalcula a descrição e invalida raw_transcript_prompt
    r_spk = client.post(
        f"{url}/edit", json={"index": 1, "start": 2.0, "text": "o Jett chegou", "speaker": "Lucas"}, headers=h
    )
    assert r_spk.status_code == 200, r_spk.text
    assert desc_calls["count"] == 1
    assert "Lucas" in r_spk.json()["youtube_description"]
    assert "Beto" not in r_spk.json()["youtube_description"]

    stored = db.get_video_by_id(vid)
    assert stored is not None
    assert "raw_transcript_prompt" not in stored["data"]

    # Reconstrução sob demanda via get_claude_prompt persiste o prompt atualizado
    r_prompt = client.get(f"/api/claude-prompt/{vid}", headers=h)
    assert r_prompt.status_code == 200, r_prompt.text
    assert "o Jett chegou" in r_prompt.json()["prompt"]
    assert "Lucas" in r_prompt.json()["prompt"]

    stored_after_prompt = db.get_video_by_id(vid)
    assert stored_after_prompt is not None
    assert "o Jett chegou" in stored_after_prompt["data"].get("raw_transcript_prompt", "")

    # Chamada seguinte a estimate_ai_tokens reutiliza o prompt salvo sem chamar get_video_by_id
    monkeypatch.setattr(
        rai, "get_video_by_id", lambda *a, **k: pytest.fail("não deve recarregar vídeo inteiro quando prompt existe")
    )
    r_est = client.get(f"/api/ai/estimate/{vid}", headers=h)
    assert r_est.status_code == 200, r_est.text
    assert r_est.json()["total_tokens"] > 0

    # Nova edição invalida de novo; estimate_ai_tokens reconstrói sob demanda
    r_edit2 = client.post(f"{url}/edit", json={"index": 1, "start": 2.0, "text": "o Jett entrou no bomb"}, headers=h)
    assert r_edit2.status_code == 200, r_edit2.text
    assert desc_calls["count"] == 1  # só texto mudou, descrição não foi recalculada

    monkeypatch.setattr(rai, "get_video_by_id", db.get_video_by_id)
    r_est2 = client.get(f"/api/ai/estimate/{vid}", headers=h)
    assert r_est2.status_code == 200, r_est2.text
    assert r_est2.json()["total_tokens"] > 0

    stored_after_est = db.get_video_by_id(vid)
    assert stored_after_est is not None
    assert "o Jett entrou no bomb" in stored_after_est["data"].get("raw_transcript_prompt", "")


def test_download_srt_le_disco_direto_e_faz_fallback_quando_ausente(tmp_path, monkeypatch):
    import pytest
    from app.routers import transcript as rt

    db, client, h, vid, srt_path = _setup_optimized_video(tmp_path, monkeypatch, write_srt=True)
    url = f"/api/video/{vid}/transcript"

    # Sentinel no arquivo .srt prova que o download leu o arquivo diretamente sem reformatar
    disk_bytes = "1\n00:00:00,000 --> 00:00:02,000\n[Ana]: SENTINELA_DO_DISCO_UTF8_AÇÃO\n\n".encode("utf-8")
    srt_path.write_bytes(disk_bytes)

    monkeypatch.setattr(
        rt,
        "format_srt_content",
        lambda *a, **k: pytest.fail("format_srt_content não deve rodar quando .srt existe em disco"),
    )
    r_disk = client.get(f"{url}/download?format=srt", headers=h)
    assert r_disk.status_code == 200, r_disk.text
    assert r_disk.content == disk_bytes
    assert "sessao_longa.srt" in r_disk.headers["content-disposition"]

    # Quando o .srt não existe em disco, cai no fallback com get_video_data_fields + format_srt_content
    srt_path.unlink()
    fallback_calls = {"count": 0}
    from app.transcription.srt import format_srt_content as real_format_srt

    def spy_format_srt(segments):
        fallback_calls["count"] += 1
        return real_format_srt(segments)

    monkeypatch.setattr(rt, "format_srt_content", spy_format_srt)
    r_fb = client.get(f"{url}/download?format=srt", headers=h)
    assert r_fb.status_code == 200, r_fb.text
    assert fallback_calls["count"] == 1
    assert "[Beto]: o jet chegou" in r_fb.content.decode("utf-8")

    # Quando o .srt em disco está vazio, também cai no fallback
    srt_path.write_text("", encoding="utf-8")
    r_empty = client.get(f"{url}/download?format=srt", headers=h)
    assert r_empty.status_code == 200, r_empty.text
    assert fallback_calls["count"] == 2
    assert "[Ana]: oi gente" in r_empty.content.decode("utf-8")

    # Download .txt usa get_video_data_fields("segments")
    r_txt = client.get(f"{url}/download?format=txt", headers=h)
    assert r_txt.status_code == 200, r_txt.text
    assert "[00:00:00] [Ana]: oi gente" in r_txt.content.decode("utf-8")
    assert "sessao_longa.txt" in r_txt.headers["content-disposition"]


def test_update_transcript_segment_e_prompt_fallback_operational_error(tmp_path, monkeypatch):
    import sqlite3

    db, _client, _h, vid, srt_path = _setup_optimized_video(tmp_path, monkeypatch)
    real_get_conn = db.get_connection

    class NoJson1Cursor:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, params=()):
            if "json_set" in sql or "json_remove" in sql or "json_extract" in sql or "json_type" in sql:
                raise sqlite3.OperationalError("no such function: json_set")
            return self._inner.execute(sql, params)

        def fetchone(self):
            return self._inner.fetchone()

        @property
        def rowcount(self):
            return self._inner.rowcount

    class NoJson1Conn:
        def __init__(self, inner):
            self._inner = inner

        def cursor(self):
            return NoJson1Cursor(self._inner.cursor())

        def commit(self):
            return self._inner.commit()

        def close(self):
            return self._inner.close()

    monkeypatch.setattr(db, "get_connection", lambda: NoJson1Conn(real_get_conn()))

    # get_video_data_fields fallback inclui filename e srt_path
    proj = db.get_video_data_fields(vid, ("segments",))
    assert proj is not None
    assert proj["filename"] == "sessao_longa.mkv"
    assert proj["srt_path"] == str(srt_path)

    # update_transcript_segment fallback atualiza o segmento, invalida prompt e grava descrição
    ok_seg = db.update_transcript_segment(
        vid,
        1,
        {"start": 2.0, "end": 4.5, "speaker": "Lucas", "text": "texto via fallback", "cluster_tag": "B"},
        youtube_description="DESC_FALLBACK",
        srt_path=str(srt_path),
    )
    assert ok_seg is True

    # update_raw_transcript_prompt fallback grava o prompt reconstruído
    ok_prompt = db.update_raw_transcript_prompt(vid, "PROMPT_RECONSTRUIDO_FALLBACK")
    assert ok_prompt is True

    monkeypatch.setattr(db, "get_connection", real_get_conn)
    full = db.get_video_by_id(vid)
    assert full is not None
    assert full["data"]["segments"][1]["text"] == "texto via fallback"
    assert full["data"]["segments"][1]["speaker"] == "Lucas"
    assert full["data"]["youtube_description"] == "DESC_FALLBACK"
    assert full["data"]["raw_transcript_prompt"] == "PROMPT_RECONSTRUIDO_FALLBACK"


def test_format_vtt_e_filtros_de_locutor_e_horario_unitarios():
    from app.transcription.srt import (
        format_srt_content,
        format_txt_content,
        format_vtt_content,
        seconds_to_srt_time,
        seconds_to_vtt_time,
    )

    assert seconds_to_vtt_time(0.0) == "00:00:00.000"
    assert seconds_to_vtt_time(-1.5) == "00:00:00.000"
    assert seconds_to_srt_time(-1.5) == "00:00:00,000"
    assert seconds_to_vtt_time(3661.9999) == "01:01:01.999"
    assert seconds_to_srt_time(3661.9999) == "01:01:01,999"

    segs = [
        {"start": 0.0, "end": 2.5, "speaker": "Ana", "text": "oi gente"},
        {"start": 2.5, "end": 5.0, "speaker": "Vários", "text": "socorro", "multi_speaker": True},
        {"start": 5.0, "end": 7.0, "speaker": "Beto", "text": "corre", "overlap": True},
    ]

    vtt = format_vtt_content(segs)
    assert vtt.startswith("WEBVTT\n\n")
    assert "00:00:00.000 --> 00:00:02.500\n[Ana]: oi gente\n\n" in vtt
    assert "00:00:02.500 --> 00:00:05.000\n[Vários]: socorro\n\n" in vtt
    assert "00:00:05.000 --> 00:00:07.000\n[Beto | sobreposta]: corre\n\n" in vtt

    vtt_clean = format_vtt_content(segs, include_speakers=False)
    assert vtt_clean.startswith("WEBVTT\n\n")
    assert "00:00:00.000 --> 00:00:02.500\noi gente\n\n" in vtt_clean
    assert "[Ana]:" not in vtt_clean
    assert "[Vários]:" not in vtt_clean
    assert "[Beto | sobreposta]:" not in vtt_clean

    srt_clean = format_srt_content(segs, include_speakers=False)
    assert "1\n00:00:00,000 --> 00:00:02,500\noi gente\n\n" in srt_clean
    assert "[Ana]:" not in srt_clean

    assert format_txt_content(segs, include_speakers=True, include_timestamps=True).splitlines() == [
        "[00:00:00] [Ana]: oi gente",
        "[00:00:02] [Vários]: socorro",
        "[00:00:05] [Beto | sobreposta]: corre",
    ]
    assert format_txt_content(segs, include_speakers=False, include_timestamps=True).splitlines() == [
        "[00:00:00] oi gente",
        "[00:00:02] socorro",
        "[00:00:05] corre",
    ]
    assert format_txt_content(segs, include_speakers=True, include_timestamps=False).splitlines() == [
        "[Ana]: oi gente",
        "[Vários]: socorro",
        "[Beto | sobreposta]: corre",
    ]
    assert format_txt_content(segs, include_speakers=False, include_timestamps=False).splitlines() == [
        "oi gente",
        "socorro",
        "corre",
    ]


def test_download_webvtt_e_filtros_preservam_srt_em_disco(tmp_path, monkeypatch):
    _db, client, h, vid, srt_path = _setup_optimized_video(tmp_path, monkeypatch, write_srt=True)
    url = f"/api/video/{vid}/transcript"

    disk_bytes = "1\n00:00:00,000 --> 00:00:02,000\n[Ana]: SENTINELA_DO_DISCO\n\n".encode("utf-8")
    srt_path.write_bytes(disk_bytes)

    r_vtt = client.get(f"{url}/download?format=vtt", headers=h)
    assert r_vtt.status_code == 200, r_vtt.text
    assert r_vtt.headers["content-type"].startswith("text/vtt")
    assert "sessao_longa.vtt" in r_vtt.headers["content-disposition"]
    vtt_text = r_vtt.content.decode("utf-8")
    assert vtt_text.startswith("WEBVTT\n\n")
    assert "00:00:00.000 --> 00:00:02.000\n[Ana]: oi gente\n\n" in vtt_text
    assert "00:00:02.000 --> 00:00:04.500\n[Beto]: o jet chegou\n\n" in vtt_text

    r_vtt_clean = client.get(f"{url}/download?format=vtt&include_speakers=false", headers=h)
    assert r_vtt_clean.status_code == 200, r_vtt_clean.text
    vtt_clean_text = r_vtt_clean.content.decode("utf-8")
    assert vtt_clean_text.startswith("WEBVTT\n\n")
    assert "00:00:00.000 --> 00:00:02.000\noi gente\n\n" in vtt_clean_text
    assert "[Ana]:" not in vtt_clean_text
    assert "[Beto]:" not in vtt_clean_text

    # include_speakers=false em SRT ignora o cache em disco e não altera o .srt original
    r_srt_clean = client.get(f"{url}/download?format=srt&include_speakers=false", headers=h)
    assert r_srt_clean.status_code == 200, r_srt_clean.text
    srt_clean_text = r_srt_clean.content.decode("utf-8")
    assert "1\n00:00:00,000 --> 00:00:02,000\noi gente\n\n" in srt_clean_text
    assert "SENTINELA_DO_DISCO" not in srt_clean_text
    assert "[Ana]:" not in srt_clean_text
    assert srt_path.read_bytes() == disk_bytes

    r_txt_no_speakers = client.get(f"{url}/download?format=txt&include_speakers=false", headers=h)
    assert r_txt_no_speakers.status_code == 200, r_txt_no_speakers.text
    assert r_txt_no_speakers.content.decode("utf-8").splitlines() == [
        "[00:00:00] oi gente",
        "[00:00:02] o jet chegou",
    ]

    r_txt_no_ts = client.get(f"{url}/download?format=txt&include_timestamps=false", headers=h)
    assert r_txt_no_ts.status_code == 200, r_txt_no_ts.text
    assert r_txt_no_ts.content.decode("utf-8").splitlines() == [
        "[Ana]: oi gente",
        "[Beto]: o jet chegou",
    ]

    r_txt_plain = client.get(
        f"{url}/download?format=txt&include_speakers=false&include_timestamps=false",
        headers=h,
    )
    assert r_txt_plain.status_code == 200, r_txt_plain.text
    assert r_txt_plain.content.decode("utf-8").splitlines() == [
        "oi gente",
        "o jet chegou",
    ]


def test_transcript_batch_troca_de_video_restaura_rotulos_e_descarta_resposta_atrasada():
    js_path = Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "transcript_edit.js"
    transcript_edit_js = js_path.read_text(encoding="utf-8")

    script = (
        transcript_edit_js
        + "\n"
        + r"""
(async () => {
    function makeEl(id, text = "") {
        return {
            id,
            value: "",
            checked: false,
            disabled: false,
            hidden: false,
            textContent: text,
            style: {},
            children: [],
            focus() {},
            replaceChildren() { this.children = []; },
            appendChild(child) { this.children.push(child); },
        };
    }

    const elements = new Map([
        ["transcript-search-input", makeEl("transcript-search-input")],
        ["transcript-replace-input", makeEl("transcript-replace-input")],
        ["transcript-replace-whole-word", makeEl("transcript-replace-whole-word")],
        ["transcript-replace-case", makeEl("transcript-replace-case")],
        ["transcript-speaker-filter", makeEl("transcript-speaker-filter")],
        ["transcript-overlap-only", makeEl("transcript-overlap-only")],
        ["btn-transcript-replace-all", makeEl("btn-transcript-replace-all", "Substituir tudo")],
        ["btn-transcript-undo-batch", makeEl("btn-transcript-undo-batch", "Desfazer último lote")],
        ["transcript-feedback-strip", makeEl("transcript-feedback-strip")],
        ["glossary-suggestions", makeEl("glossary-suggestions")],
    ]);
    elements.get("transcript-search-input").value = "jet";
    elements.get("transcript-replace-input").value = "Jett";

    global.document = {
        getElementById(id) { return elements.get(id) || null; },
        createElement() { return makeEl(""); },
    };

    let renderCalls = 0;
    const toasts = [];
    const requests = [];

    global.activeVideoId = 1;
    global.activeSegments = [{ start: 0, text: "o jet entrou" }];
    global.allVideos = [
        { id: 1, data: { youtube_description: "" } },
        { id: 2, data: { youtube_description: "" } },
    ];
    global.renderTranscriptResults = () => {
        renderCalls++;
        const btn = elements.get("btn-transcript-replace-all");
        btn.disabled = Boolean(isTranscriptBatchBusy);
    };
    global.showToast = (msg, opts) => { toasts.push({ msg, kind: opts?.kind || "" }); };
    global.dismissToast = () => {};
    global.formatApiError = (err) => String(err?.message || err);
    global.apiJson = (url, opts) => new Promise((resolve, reject) => {
        requests.push({ url, method: opts?.method || "GET", resolve, reject });
    });

    const replaceBtn = elements.get("btn-transcript-replace-all");
    const undoBtn = elements.get("btn-transcript-undo-batch");
    const flushMicrotasks = () => new Promise((r) => setTimeout(r, 0));

    // Cenário 1: replace-all pendente no vídeo 1 -> troca para vídeo 2 -> novo replace-all no vídeo 2
    const pReplaceV1 = executeTranscriptReplaceAll();
    const duringV1 = {
        busy: isTranscriptBatchBusy,
        label: replaceBtn.textContent,
        disabled: replaceBtn.disabled,
    };

    global.activeVideoId = 2;
    global.activeSegments = [{ start: 0, text: "o jet no video 2" }];
    resetTranscriptReplaceState();
    renderTranscriptResults();
    const afterSwitchToV2 = {
        busy: isTranscriptBatchBusy,
        label: replaceBtn.textContent,
        disabled: replaceBtn.disabled,
        undoLabel: undoBtn.textContent,
        undoDisabled: undoBtn.disabled,
    };

    const pReplaceV2 = executeTranscriptReplaceAll();
    // Resposta atrasada do vídeo 1 chega enquanto vídeo 2 está em andamento
    requests[0].resolve({
        batch_id: "batch-v1",
        replaced_segments: 1,
        replaced_occurrences: 1,
        edits: { "0": { start: 0, text: "CORROMPIDO" } },
        updated_segments: [{ index: 0, text: "CORROMPIDO" }],
        glossary_suggestions: [],
    });
    await pReplaceV1;
    await flushMicrotasks();

    // Tenta disparar uma segunda requisição concorrente no vídeo 2 (deve ser bloqueada)
    await executeTranscriptReplaceAll();
    const afterStaleV1WhileV2Busy = {
        busy: isTranscriptBatchBusy,
        label: replaceBtn.textContent,
        disabled: replaceBtn.disabled,
        postCount: requests.length,
        v2Text: activeSegments[0].text,
        lastBatchId: lastTranscriptBatchId,
        toastCount: toasts.length,
    };

    // Agora a requisição ativa do vídeo 2 conclui normalmente
    requests[1].resolve({
        batch_id: "batch-v2",
        replaced_segments: 1,
        replaced_occurrences: 1,
        edits: { "0": { start: 0, text: "o Jett no video 2" } },
        updated_segments: [{ index: 0, text: "o Jett no video 2" }],
        glossary_suggestions: [],
    });
    await pReplaceV2;
    await flushMicrotasks();

    const afterV2Done = {
        busy: isTranscriptBatchBusy,
        label: replaceBtn.textContent,
        disabled: replaceBtn.disabled,
        v2Text: activeSegments[0].text,
        lastBatchId: lastTranscriptBatchId,
        toastCount: toasts.length,
    };

    // Cenário 2: A -> B -> A antes de a requisição antiga concluir (sucesso e erro atrasados descartados)
    global.activeVideoId = 1;
    global.activeSegments = [{ start: 0, text: "fala original v1" }];
    resetTranscriptReplaceState();
    const toastsBeforeABA = toasts.length;

    const pABA = executeTranscriptReplaceAll();
    const reqABA = requests[requests.length - 1];
    global.activeVideoId = 2;
    resetTranscriptReplaceState();
    global.activeVideoId = 1;
    resetTranscriptReplaceState();

    reqABA.resolve({
        batch_id: "batch-aba-stale",
        replaced_segments: 1,
        replaced_occurrences: 1,
        edits: { "0": { start: 0, text: "STALE_ABA" } },
        updated_segments: [{ index: 0, text: "STALE_ABA" }],
        glossary_suggestions: [],
    });
    await pABA;
    await flushMicrotasks();

    // Erro atrasado após troca de vídeo também não exibe toast
    const pStaleErr = executeTranscriptReplaceAll();
    const reqStaleErr = requests[requests.length - 1];
    global.activeVideoId = 2;
    resetTranscriptReplaceState();
    reqStaleErr.reject(new Error("falha de rede antiga"));
    await pStaleErr;
    await flushMicrotasks();

    const afterABAAndStaleErr = {
        v1Text: activeSegments[0].text,
        lastBatchId: lastTranscriptBatchId,
        newToasts: toasts.length - toastsBeforeABA,
        label: replaceBtn.textContent,
        busy: isTranscriptBatchBusy,
    };

    // Cenário 3: undoLastTranscriptBatch pendente -> troca de vídeo -> nova operação no vídeo 2
    global.activeVideoId = 1;
    global.activeSegments = [{ start: 0, text: "o Jett no v1" }];
    resetTranscriptReplaceState();
    lastTranscriptBatchId = "batch-to-undo";
    syncTranscriptFeedbackStrip();
    const toastsBeforeUndo = toasts.length;

    const pUndoV1 = undoLastTranscriptBatch();
    const reqUndoV1 = requests[requests.length - 1];
    const duringUndoV1 = {
        busy: isTranscriptBatchBusy,
        undoLabel: undoBtn.textContent,
        undoDisabled: undoBtn.disabled,
    };

    global.activeVideoId = 2;
    global.activeSegments = [{ start: 0, text: "o jet no v2 novamente" }];
    resetTranscriptReplaceState();
    const afterUndoSwitchToV2 = {
        busy: isTranscriptBatchBusy,
        undoLabel: undoBtn.textContent,
        undoDisabled: undoBtn.disabled,
        undoHidden: undoBtn.hidden,
    };

    const pReplaceV2AfterUndo = executeTranscriptReplaceAll();
    const reqReplaceV2AfterUndo = requests[requests.length - 1];
    const postCountBeforeStaleUndo = requests.length;

    // Undo atrasado do vídeo 1 falha enquanto vídeo 2 está ocupado
    reqUndoV1.reject(new Error("undo antigo falhou"));
    await pUndoV1;
    await flushMicrotasks();

    // Nova tentativa concorrente no vídeo 2 deve continuar bloqueada
    await executeTranscriptReplaceAll();
    const afterStaleUndoWhileV2Busy = {
        busy: isTranscriptBatchBusy,
        replaceLabel: replaceBtn.textContent,
        undoLabel: undoBtn.textContent,
        postCountDelta: requests.length - postCountBeforeStaleUndo,
        newToasts: toasts.length - toastsBeforeUndo,
    };

    reqReplaceV2AfterUndo.resolve({
        batch_id: "batch-v2-final",
        replaced_segments: 1,
        replaced_occurrences: 1,
        edits: { "0": { start: 0, text: "o Jett no v2 novamente" } },
        updated_segments: [{ index: 0, text: "o Jett no v2 novamente" }],
        glossary_suggestions: [],
    });
    await pReplaceV2AfterUndo;
    await flushMicrotasks();

    console.log(JSON.stringify({
        duringV1,
        afterSwitchToV2,
        afterStaleV1WhileV2Busy,
        afterV2Done,
        afterABAAndStaleErr,
        duringUndoV1,
        afterUndoSwitchToV2,
        afterStaleUndoWhileV2Busy,
        finalBusy: isTranscriptBatchBusy,
        finalReplaceLabel: replaceBtn.textContent,
        finalUndoLabel: undoBtn.textContent,
        renderCalls,
    }));
})();
"""
    )

    proc = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Node falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    res = json.loads(proc.stdout.strip().splitlines()[-1])

    assert res["duringV1"] == {"busy": True, "label": "Substituindo...", "disabled": True}
    assert res["afterSwitchToV2"] == {
        "busy": False,
        "label": "Substituir tudo",
        "disabled": False,
        "undoLabel": "Desfazer último lote",
        "undoDisabled": False,
    }
    assert res["afterStaleV1WhileV2Busy"] == {
        "busy": True,
        "label": "Substituindo...",
        "disabled": True,
        "postCount": 2,
        "v2Text": "o jet no video 2",
        "lastBatchId": None,
        "toastCount": 0,
    }
    assert res["afterV2Done"] == {
        "busy": False,
        "label": "Substituir tudo",
        "disabled": False,
        "v2Text": "o Jett no video 2",
        "lastBatchId": "batch-v2",
        "toastCount": 1,
    }
    assert res["afterABAAndStaleErr"] == {
        "v1Text": "fala original v1",
        "lastBatchId": None,
        "newToasts": 0,
        "label": "Substituir tudo",
        "busy": False,
    }
    assert res["duringUndoV1"] == {
        "busy": True,
        "undoLabel": "Desfazendo...",
        "undoDisabled": True,
    }
    assert res["afterUndoSwitchToV2"] == {
        "busy": False,
        "undoLabel": "Desfazer último lote",
        "undoDisabled": False,
        "undoHidden": True,
    }
    assert res["afterStaleUndoWhileV2Busy"] == {
        "busy": True,
        "replaceLabel": "Substituindo...",
        "undoLabel": "Desfazer último lote",
        "postCountDelta": 0,
        "newToasts": 0,
    }
    assert res["finalBusy"] is False
    assert res["finalReplaceLabel"] == "Substituir tudo"
    assert res["finalUndoLabel"] == "Desfazer último lote"
    assert res["renderCalls"] > 0


def _reapply_edits_linear_ref(segments, edits):
    """Implementação linear O(E * S) de referência para validar equivalência e benchmark."""
    applied = 0
    used_indices = set()
    updated = {}

    for raw_key, edit in edits.items():
        if not isinstance(edit, dict):
            continue
        target_start = edit.get("start", -1)
        best_idx = None
        best_diff = None
        for idx, seg in enumerate(segments):
            if idx in used_indices or not ed.segment_matches(seg, target_start):
                continue
            diff = abs(float(seg.get("start", 0.0)) - float(target_start))
            if best_diff is None or diff < best_diff:
                best_idx = idx
                best_diff = diff

        if best_idx is not None:
            seg = segments[best_idx]
            seg["text"] = edit.get("text", seg.get("text", ""))
            edited_speaker = ed.clean_speaker(edit.get("speaker")) if edit.get("speaker") is not None else ""
            if edited_speaker:
                seg["speaker"] = edited_speaker
                if "multi_speaker" in edit:
                    seg["multi_speaker"] = bool(edit["multi_speaker"])
                elif edited_speaker.lower() not in ("vários", "varios") and seg.get("multi_speaker"):
                    seg["multi_speaker"] = False
            used_indices.add(best_idx)
            new_entry = dict(edit)
            new_entry["start"] = seg.get("start", edit.get("start", 0.0))
            updated[str(best_idx)] = new_entry
            applied += 1
        else:
            unmatched_key = raw_key if str(raw_key).startswith("unmatched_") else f"unmatched_{raw_key}"
            while unmatched_key in updated:
                unmatched_key += "_"
            updated[unmatched_key] = dict(edit)

    return applied, updated


def test_reapply_edits_casos_de_borda_desempate_desordenado_e_invalidos():
    # Empate exato de diff com segmentos fora de ordem: deve vencer o menor idx original (0),
    # mesmo que parsed ordene (9.8, 1) antes de (10.2, 0).
    segs_tie = [
        {"start": 10.2, "text": "primeiro"},
        {"start": 9.8, "text": "segundo"},
    ]
    applied_tie, updated_tie = ed.reapply_edits(segs_tie, {"0": {"start": 10.0, "text": "empatado"}})
    assert applied_tie == 1
    assert segs_tie[0]["text"] == "empatado"
    assert segs_tie[1]["text"] == "segundo"
    assert "0" in updated_tie and updated_tie["0"]["start"] == 10.2

    # Borda exata de 0,5 s (inclusiva) e logo fora da borda (exclusiva)
    segs_edge = [
        {"start": 9.5, "text": "borda-esq"},
        {"start": 10.5, "text": "borda-dir"},
        {"start": 20.5001, "text": "fora"},
    ]
    edits_edge = {
        "a": {"start": 10.0, "text": "casou-esq"},
        "b": {"start": 10.0, "text": "casou-dir"},
        "c": {"start": 20.0, "text": "nao-casa"},
    }
    applied_edge, updated_edge = ed.reapply_edits(segs_edge, edits_edge)
    assert applied_edge == 2
    assert segs_edge[0]["text"] == "casou-esq"
    assert segs_edge[1]["text"] == "casou-dir"
    assert segs_edge[2]["text"] == "fora"
    assert "0" in updated_edge and "1" in updated_edge and "unmatched_c" in updated_edge

    # Valores start inválidos, ausentes, NaN e inf em segmentos e edições, mais colisão de unmatched_*
    segs_bad = [
        {"start": "invalido", "text": "ruim1"},
        {"start": None, "text": "ruim2"},
        {"start": float("nan"), "text": "nan"},
        {"start": float("inf"), "text": "inf"},
        {"start": float("-inf"), "text": "-inf"},
        {"text": "sem-start-default-zero"},
        {"start": 5.0, "text": "valido"},
    ]
    edits_bad = {
        "not_dict": "ignorar",
        "bad_str": {"start": "nao-numero", "text": "x"},
        "bad_nan": {"start": float("nan"), "text": "x"},
        "bad_inf": {"start": float("inf"), "text": "x"},
        "zero": {"start": 0.2, "text": "casou-default-zero"},
        "unmatched_9": {"start": 99.0, "text": "primeiro-unmatched"},
        "9": {"start": 98.0, "text": "colisao-unmatched"},
        "ok1": {"start": 5.0, "text": "disputa-vencedor"},
        "ok2": {"start": 5.1, "text": "disputa-perdedor"},
    }
    segs_ref = [dict(s) for s in segs_bad]
    applied_opt, updated_opt = ed.reapply_edits(segs_bad, edits_bad)
    applied_ref, updated_ref = _reapply_edits_linear_ref(segs_ref, edits_bad)
    assert applied_opt == applied_ref == 2
    assert segs_bad == segs_ref
    assert updated_opt == updated_ref
    assert "unmatched_9" in updated_opt and "unmatched_9_" in updated_opt
    assert "unmatched_ok2" in updated_opt
    assert "not_dict" not in updated_opt


def test_reapply_edits_equivalencia_com_referencia_linear_em_cenario_misto():
    rng = random.Random(42)
    # Segmentos desordenados com tempos duplicados, empates, lacunas e alguns valores inválidos
    base_segs = [{"start": round(rng.uniform(0.0, 200.0), 2), "text": f"seg-{i}"} for i in range(300)]
    base_segs.extend(
        [
            {"start": 50.0, "text": "dup-a"},
            {"start": 50.0, "text": "dup-b"},
            {"start": 49.7, "text": "tie-left"},
            {"start": 50.3, "text": "tie-right"},
            {"start": "bad", "text": "invalid"},
            {"start": float("nan"), "text": "nan"},
        ]
    )
    rng.shuffle(base_segs)

    edits = {}
    for i in range(180):
        t = round(rng.uniform(-1.0, 205.0), 2)
        edits[str(i)] = {
            "start": t,
            "original": f"orig-{i}",
            "text": f"edit-{i}",
            "speaker": "Lucas" if i % 3 == 0 else None,
        }
    edits["tie"] = {"start": 50.0, "text": "tie-winner"}
    edits["unmatched_5"] = {"start": 999.0, "text": "pre-unmatched"}
    edits["5"] = {"start": 998.0, "text": "collide-unmatched"}

    segs_opt = [dict(s) for s in base_segs]
    segs_ref = [dict(s) for s in base_segs]
    applied_opt, updated_opt = ed.reapply_edits(segs_opt, edits)
    applied_ref, updated_ref = _reapply_edits_linear_ref(segs_ref, edits)

    assert applied_opt == applied_ref
    assert segs_opt == segs_ref
    assert updated_opt == updated_ref


def test_reapply_edits_regressao_complexidade_nao_varre_segmentos_por_edicao():
    """Garante de forma determinística que reapply_edits lê 'start' em O(S + E), não O(E * S)."""

    class CountingSeg(dict):
        start_reads = 0

        def get(self, key, default=None):
            if key == "start":
                CountingSeg.start_reads += 1
            return super().get(key, default)

        def __getitem__(self, key):
            if key == "start":
                CountingSeg.start_reads += 1
            return super().__getitem__(key)

    n_segs = 2000
    n_edits = 400
    segs = [CountingSeg(start=float(i * 2), text=f"fala {i}") for i in range(n_segs)]
    edits = {str(i): {"start": float(i * 10 + 0.1), "text": f"corrigida {i}"} for i in range(n_edits)}

    CountingSeg.start_reads = 0
    applied, updated = ed.reapply_edits(segs, edits)

    assert applied == n_edits
    assert len(updated) == n_edits
    # 1 leitura por segmento na indexação + 1 leitura por edição casada ao gravar new_entry["start"].
    # Uma implementação O(E * S) faria >= n_segs * n_edits = 800.000 leituras.
    assert CountingSeg.start_reads <= n_segs + n_edits


@pytest.mark.benchmark
def test_benchmark_reapply_edits_12k_segmentos_e_1500_edicoes():
    """Microbenchmark sob demanda comparando varredura linear O(E * S) vs busca com bisect."""
    n_segs = 12_000
    n_edits = 1_500
    base_segs = [{"start": float(i * 1.5), "text": f"fala {i}", "speaker": "Ana"} for i in range(n_segs)]
    edits = {
        str(i): {"start": float((i * 8) * 1.5 + 0.15), "original": f"fala {i * 8}", "text": f"ajustada {i}"}
        for i in range(n_edits)
    }

    segs_before = [dict(s) for s in base_segs]
    t0_before = time.perf_counter()
    applied_before, updated_before = _reapply_edits_linear_ref(segs_before, edits)
    elapsed_before_ms = (time.perf_counter() - t0_before) * 1000.0

    segs_after = [dict(s) for s in base_segs]
    t0_after = time.perf_counter()
    applied_after, updated_after = ed.reapply_edits(segs_after, edits)
    elapsed_after_ms = (time.perf_counter() - t0_after) * 1000.0

    assert applied_after == applied_before == n_edits
    assert segs_after == segs_before
    assert updated_after == updated_before
    assert math.isfinite(elapsed_after_ms)
    assert elapsed_after_ms < elapsed_before_ms / 10.0, (
        f"Esperado ganho >10x: antes={elapsed_before_ms:.2f}ms, depois={elapsed_after_ms:.2f}ms"
    )
