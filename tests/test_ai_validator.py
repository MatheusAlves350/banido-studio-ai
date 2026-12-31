"""B4: validador de metadados do YouTube e tag 4K 60fps só quando confirmada."""

import pytest

from app.ai.validator import validate_youtube_metadata, is_4k60
from app.ai.youtube import build_youtube_tags_csv, get_fixed_tags

BASE = {
    "main_game": "GTA V",
    "session_summary": "Noite de perseguições absurdas entre amigos.",
    "chapters": [
        {"timestamp": "00:00:00", "title": "a"},
        {"timestamp": "00:05:00", "title": "b"},
        {"timestamp": "00:10:00", "title": "c"},
    ],
    "youtube_tags_csv": "GTA V, Discord",
    "youtube_description": "🎮 Noite de perseguições absurdas entre amigos.\n...",
}


def campos(r, nivel):
    return {i["field"] for i in r["issues"] if i["level"] == nivel}


def test_tudo_certo_nao_tem_avisos():
    r = validate_youtube_metadata(BASE, title="GTA V - Perseguição absurda")
    assert r["ok"] and r["issues"] == []


def test_titulo_longo_e_erro_e_acima_de_70_e_aviso():
    assert "titulo" in campos(validate_youtube_metadata(BASE, title="GTA V - " + "a" * 100), "erro")
    r = validate_youtube_metadata(BASE, title="GTA V - " + "a" * 70)
    assert r["ok"] and "titulo" in campos(r, "aviso")


def test_titulo_sem_jogo_e_com_colchetes():
    r = validate_youtube_metadata(BASE, title="[GTA V] Algo")
    msgs = " ".join(i["message"] for i in r["issues"])
    assert "jogo principal" in msgs and "colchetes" in msgs


def test_capitulos_primeiro_fora_do_zero_e_intervalo():
    ruim = dict(BASE, chapters=[{"timestamp": "00:00:05", "title": "a"}, {"timestamp": "00:00:08", "title": "b"}])
    r = validate_youtube_metadata(ruim)
    assert not r["ok"] and "capitulos" in campos(r, "erro") and "capitulos" in campos(r, "aviso")


def test_tags_repetidas_e_4k_nao_confirmado():
    d = dict(BASE, youtube_tags_csv="GTA V, gta v, 4K 60fps")
    r = validate_youtube_metadata(d)
    msgs = " ".join(i["message"] for i in r["issues"])
    assert "repetidas" in msgs and "4K 60fps" in msgs
    d["video_info"] = {"width": 3840, "height": 2160, "fps": 60.0}
    assert "4K 60fps" not in " ".join(i["message"] for i in validate_youtube_metadata(d)["issues"])


def test_descricao_acima_do_limite_e_erro():
    r = validate_youtube_metadata(dict(BASE, youtube_description="x" * 5001))
    assert "descricao" in campos(r, "erro")


def test_tag_4k60_so_entra_com_ffprobe_confirmando():
    sem = build_youtube_tags_csv({"main_game": "GTA V"})
    assert "4K 60fps" not in sem and "Grupo Banido" in sem
    com = build_youtube_tags_csv({"main_game": "GTA V", "video_info": {"width": 3840, "fps": 59.94}})
    assert "4K 60fps" in com
    fhd = build_youtube_tags_csv({"main_game": "GTA V", "video_info": {"width": 1920, "fps": 60}})
    assert "4K 60fps" not in fhd
    assert is_4k60({"width": 3840, "fps": 60}) and not is_4k60({})


def test_tags_fixas_editaveis(monkeypatch):
    monkeypatch.setenv("BANIDO_FIXED_TAGS", "Meu Canal, Call")
    assert get_fixed_tags() == ["Meu Canal", "Call"]
    assert "Discord" not in build_youtube_tags_csv({"main_game": "X"})


def _fake_ffprobe_stdout(width: int = 3840, height: int = 2160, rate: str = "60/1") -> str:
    import json as _json

    return _json.dumps({"streams": [{"width": width, "height": height, "avg_frame_rate": rate}]})


def test_probe_video_format_cache_positivo_e_copia_isolada(tmp_path, monkeypatch):
    import types
    import app.ai.validator as val

    val.clear_probe_cache()
    video = tmp_path / "sessao.mkv"
    video.write_bytes(b"conteudo-inicial")

    calls = {"n": 0}

    def fake_run(*args, **kwargs):
        calls["n"] += 1
        return types.SimpleNamespace(stdout=_fake_ffprobe_stdout(3840, 2160, "60000/1001"))

    monkeypatch.setattr("subprocess.run", fake_run)

    first = val.probe_video_format(video)
    assert first == {"width": 3840, "height": 2160, "fps": 59.94}
    assert calls["n"] == 1

    # Mutar o retorno não pode corromper o valor em cache
    first["width"] = 640
    first["extra"] = True

    second = val.probe_video_format(video)
    assert second == {"width": 3840, "height": 2160, "fps": 59.94}
    assert "extra" not in second
    assert calls["n"] == 1


def test_probe_video_format_cache_erro_e_invalidacao_por_mtime_e_tamanho(tmp_path, monkeypatch):
    import os
    import types
    import app.ai.validator as val

    val.clear_probe_cache()
    video = tmp_path / "gravacao.mkv"
    video.write_bytes(b"12345")

    calls = {"n": 0, "fail": True}

    def fake_run(*args, **kwargs):
        calls["n"] += 1
        if calls["fail"]:
            raise RuntimeError("ffprobe falhou")
        return types.SimpleNamespace(stdout=_fake_ffprobe_stdout(1920, 1080, "60/1"))

    monkeypatch.setattr("subprocess.run", fake_run)

    # Erro também é cacheado como {}
    assert val.probe_video_format(video) == {}
    assert val.probe_video_format(video) == {}
    assert calls["n"] == 1

    # Alterar mtime invalida o cache
    calls["fail"] = False
    st = video.stat()
    os.utime(video, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
    res_mtime = val.probe_video_format(video)
    assert res_mtime == {"width": 1920, "height": 1080, "fps": 60.0}
    assert calls["n"] == 2

    # Alterar tamanho do arquivo invalida o cache mesmo mantendo mtime
    st2 = video.stat()
    video.write_bytes(b"1234567890")
    os.utime(video, ns=(st2.st_atime_ns, st2.st_mtime_ns))
    res_size = val.probe_video_format(video)
    assert res_size == {"width": 1920, "height": 1080, "fps": 60.0}
    assert calls["n"] == 3


def test_probe_video_format_pula_ffprobe_para_arquivo_ausente_e_recupera_apos_ttl(tmp_path, monkeypatch):
    import types
    import app.ai.validator as val

    val.clear_probe_cache()
    missing = tmp_path / "nao_existe.mkv"
    now = {"t": 1000.0}
    calls = {"n": 0}

    monkeypatch.setattr(val.time, "monotonic", lambda: now["t"])

    def fake_run(*args, **kwargs):
        calls["n"] += 1
        return types.SimpleNamespace(stdout=_fake_ffprobe_stdout(2560, 1440, "60/1"))

    monkeypatch.setattr("subprocess.run", fake_run)

    assert val.probe_video_format(missing) == {}
    assert val.probe_video_format(missing) == {}
    assert calls["n"] == 0

    # Restaura o arquivo no disco: dentro do TTL de 60s segue retornando {}
    missing.write_bytes(b"restaurado")
    now["t"] += 30.0
    assert val.probe_video_format(missing) == {}
    assert calls["n"] == 0

    # Após expirar o TTL de 60s, recupera sem reiniciar o servidor
    now["t"] += 31.0
    assert val.probe_video_format(missing) == {"width": 2560, "height": 1440, "fps": 60.0}
    assert calls["n"] == 1


def _seed_video_in_db(db, video_path, ai_data=None, insert_data_row=True):
    conn = db.get_connection()
    c = conn.cursor()
    c.execute(
        "INSERT INTO videos (filename, file_path, size_gb, duration_sec, mtime, status) VALUES (?, ?, ?, ?, ?, ?)",
        (video_path.name, str(video_path), 1.0, 600.0, 1000.0, "completed"),
    )
    vid = int(c.lastrowid)
    if insert_data_row:
        import json as _json

        raw = ai_data if isinstance(ai_data, str) else _json.dumps(ai_data or {}, ensure_ascii=False)
        c.execute("INSERT INTO video_data (video_id, data_json) VALUES (?, ?)", (vid, raw))
    conn.commit()
    conn.close()
    return vid


def test_validate_metadata_endpoint_equivalencia_404_probe_unico_e_sem_parse_de_transcricao(tmp_path, monkeypatch):
    import json as _json
    import types
    from fastapi.testclient import TestClient
    import app.ai.validator as val
    import app.database as db
    import app.main as m

    val.clear_probe_cache()
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "val_test.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    video_file = tmp_path / "gameplay_4k.mkv"
    video_file.write_bytes(b"video-bytes")

    large_transcript = "FALANTE_01: " + ("teste de transcricao muito longa " * 500)
    large_segments = [
        {"start": float(i), "end": float(i + 1), "speaker": "Host", "text": f"fala {i}"} for i in range(1500)
    ]
    payload = dict(
        BASE,
        youtube_tags_csv="GTA V, 4K 60fps",
        raw_transcript_prompt=large_transcript,
        segments=large_segments,
        hype_scores=[0.1] * 1500,
    )
    vid = _seed_video_in_db(db, video_file, payload)
    vid_sem_data = _seed_video_in_db(db, tmp_path / "sem_data.mkv", insert_data_row=False)
    vid_so_segments = _seed_video_in_db(db, tmp_path / "so_seg.mkv", {"segments": [{"text": "oi"}]})

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})

    # 404 para vídeo inexistente e vídeo sem linha em video_data
    r_missing = client.get("/api/validate-metadata/9999")
    assert r_missing.status_code == 404
    assert r_missing.json()["detail"] == "Dados de transcrição não encontrados"

    r_no_data = client.get(f"/api/validate-metadata/{vid_sem_data}")
    assert r_no_data.status_code == 404
    assert r_no_data.json()["detail"] == "Dados de transcrição não encontrados"

    # Vídeo com video_data não vazio (apenas segments) mantém 200
    r_so_seg = client.get(f"/api/validate-metadata/{vid_so_segments}")
    assert r_so_seg.status_code == 200

    # Espiona subprocess.run e json.loads em app.database
    probe_calls = {"n": 0}

    def fake_run(*args, **kwargs):
        probe_calls["n"] += 1
        return types.SimpleNamespace(stdout=_fake_ffprobe_stdout(3840, 2160, "60/1"))

    monkeypatch.setattr("subprocess.run", fake_run)

    real_loads = _json.loads
    parsed_inputs = []

    def spy_loads(s, *args, **kwargs):
        parsed_inputs.append(s)
        return real_loads(s, *args, **kwargs)

    monkeypatch.setattr(db.json, "loads", spy_loads)

    title = "GTA V - Perseguição absurda"
    r1 = client.get(f"/api/validate-metadata/{vid}", params={"title": title})
    r2 = client.get(f"/api/validate-metadata/{vid}", params={"title": title})
    assert r1.status_code == 200 and r2.status_code == 200

    # Equivalência exata com validate_youtube_metadata usando get_video_by_id
    monkeypatch.setattr(db.json, "loads", real_loads)
    full_video = db.get_video_by_id(vid)
    assert full_video is not None
    expected = validate_youtube_metadata(full_video["data"], title=title)
    assert r1.json() == expected
    assert r2.json() == expected

    # ffprobe chamado apenas uma vez e resultado persistido sem perder segments/raw_transcript_prompt
    assert probe_calls["n"] == 1
    assert full_video["data"]["video_info"] == {"width": 3840, "height": 2160, "fps": 60.0}
    assert len(full_video["data"]["segments"]) == 1500
    assert full_video["data"]["raw_transcript_prompt"] == large_transcript

    # Mesmo limpando o cache em memória (simulando reinício do servidor), video_info persistido evita novo ffprobe
    val.clear_probe_cache()
    r3 = client.get(f"/api/validate-metadata/{vid}", params={"title": title})
    assert r3.status_code == 200 and r3.json() == expected
    assert probe_calls["n"] == 1

    # Nenhum payload grande de segments ou raw_transcript_prompt foi passado para json.loads
    assert parsed_inputs
    assert all("raw_transcript_prompt" not in s and "fala 0" not in s for s in parsed_inputs)


def test_get_video_validation_metadata_fallback_json_malformado_e_operational_error(tmp_path, monkeypatch):
    import sqlite3
    import app.database as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fallback_test.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    # Caso 1: JSON malformado não gera exceção
    vid_bad = _seed_video_in_db(db, tmp_path / "bad.mkv", "{json-malformado")
    res_bad = db.get_video_validation_metadata(vid_bad)
    assert res_bad is not None
    assert res_bad["has_video_data"] is True
    assert res_bad["has_data"] is False
    assert res_bad["data"] == {}
    assert db.update_video_info(vid_bad, {"width": 1920, "height": 1080, "fps": 60.0}) is False

    # Caso 2: Simular SQLite sem JSON1 (OperationalError na primeira consulta)
    vid_ok = _seed_video_in_db(db, tmp_path / "ok.mkv", dict(BASE, segments=[{"text": "oi"}]))
    real_get_conn = db.get_connection

    class NoJson1Cursor:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, params=()):
            if "json_extract" in sql or "json_set" in sql:
                raise sqlite3.OperationalError("no such function: json_extract")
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
    res_ok = db.get_video_validation_metadata(vid_ok)
    assert res_ok is not None
    assert res_ok["has_data"] is True
    assert res_ok["data"]["main_game"] == "GTA V"
    assert "segments" not in res_ok["data"]

    assert db.update_video_info(vid_ok, {"width": 3840, "height": 2160, "fps": 60.0}) is True
    res_after = db.get_video_validation_metadata(vid_ok)
    assert res_after is not None
    assert res_after["data"]["video_info"] == {"width": 3840, "height": 2160, "fps": 60.0}


@pytest.mark.benchmark
def test_benchmark_latencia_validate_metadata_antes_e_depois(tmp_path, monkeypatch):
    """Mede latência de 10 requisições consecutivas com transcrição grande e video_info ausente."""
    import time
    import types
    from pathlib import Path
    import app.ai.validator as val
    import app.database as db
    from app.routers import ai as ai_router

    val.clear_probe_cache()
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "bench.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    video_file = tmp_path / "long_session.mkv"
    video_file.write_bytes(b"bench-video")

    large_payload = dict(
        BASE,
        raw_transcript_prompt="FALANTE_01: " + ("conversa longa de gameplay em grupo " * 4000),
        segments=[
            {
                "start": float(i),
                "end": float(i + 1.5),
                "speaker": f"Amigo_{i % 5}",
                "text": f"frase numero {i} da partida",
            }
            for i in range(6000)
        ],
        hype_scores=[0.25] * 6000,
    )
    vid = _seed_video_in_db(db, video_file, large_payload)

    # Simula custo realista de um processo ffprobe (~15ms)
    def slow_ffprobe(*args, **kwargs):
        time.sleep(0.015)
        return types.SimpleNamespace(stdout=_fake_ffprobe_stdout(3840, 2160, "60/1"))

    monkeypatch.setattr("subprocess.run", slow_ffprobe)

    # Caminho ANTES: get_video_by_id completo + ffprobe sem cache/persistência a cada requisição
    t0_before = time.perf_counter()
    for i in range(10):
        v_old = db.get_video_by_id(vid)
        assert v_old is not None
        d_old = v_old["data"]
        if not d_old.get("video_info") and v_old.get("file_path"):
            val.clear_probe_cache()
            d_old["video_info"] = val.probe_video_format(Path(v_old["file_path"]))
        validate_youtube_metadata(d_old, title=f"GTA V - Titulo {i}")
    elapsed_before = time.perf_counter() - t0_before

    # Caminho DEPOIS: handler otimizado com projeção SQL + cache + persistência de video_info
    # (chamado diretamente na mesma camada do caminho ANTES, sem o overhead assimétrico do TestClient)
    val.clear_probe_cache()
    t0_after = time.perf_counter()
    for i in range(10):
        res = ai_router.validate_metadata(vid, title=f"GTA V - Titulo {i}")
        assert res["ok"]
    elapsed_after = time.perf_counter() - t0_after

    assert elapsed_after < elapsed_before
