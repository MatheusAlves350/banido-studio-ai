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
