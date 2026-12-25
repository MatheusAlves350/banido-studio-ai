"""Editor de transcrição (A6): arquivo de edições, sugestões para o glossário e rotas."""

import os
import time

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
