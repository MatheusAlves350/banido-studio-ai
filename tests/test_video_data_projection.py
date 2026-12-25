"""Testes de projeção SQLite (`get_video_data_fields`), `include_data=False` e benchmark."""

import json
import sqlite3
import time
import tracemalloc
import types
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient


def _seed_video(
    db,
    file_path: Path,
    data_payload: dict[str, Any] | str | None,
    *,
    duration_sec: float = 3600.0,
    mtime: float = 1700000000.0,
) -> int:
    conn = db.get_connection()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, duration_sec, status, progress_pct, mtime, game_name)
        VALUES (?, ?, ?, ?, 'completed', 1.0, ?, 'GTA V')
        """,
        (file_path.name, str(file_path), 10.5, duration_sec, mtime),
    )
    vid = int(c.lastrowid)
    if data_payload is not None:
        raw = data_payload if isinstance(data_payload, str) else json.dumps(data_payload, ensure_ascii=False)
        c.execute(
            "INSERT INTO video_data (video_id, data_json) VALUES (?, ?)",
            (vid, raw),
        )
    conn.commit()
    conn.close()
    return vid


def _sample_payload() -> dict[str, Any]:
    return {
        "main_game": "GTA V",
        "chapters": [
            {"timestamp": "00:00:00", "title": "Abertura"},
            {"timestamp": "00:05:10", "title": "Assalto ao banco"},
            {"timestamp": "00:12:40", "title": "Fuga final"},
        ],
        "highlights": [
            {"start_sec": 120.0, "end_sec": 150.0, "title": "Explosão"},
        ],
        "thumbnails": {
            "frames": [{"url": "/mosaics/thumb_1.jpg", "time_sec": 125.0}],
            "texts": ["DEU TUDO ERRADO"],
        },
        "raw_transcript_prompt": "[00:00] Host: Salve galera!\n[00:05] Amigo_1: Bora!",
        "speaker_samples": {
            "Amigo_1": {"start": 12.5, "end": 18.0},
            "Amigo_Sem_Tempo": {},
        },
        "segments": [
            {
                "start": 1.0,
                "end": 4.0,
                "speaker": "Banido (Host)",
                "cluster_tag": "Banido (Host)",
                "text": "Fala pessoal",
            },
            {
                "start": 10.0,
                "end": 16.5,
                "speaker": "Banido (Host)",
                "cluster_tag": "Banido (Host)",
                "text": "Trecho maior do host",
            },
            {
                "start": 20.0,
                "end": 27.0,
                "speaker": "Amigo_Sem_Sample",
                "cluster_tag": "SPEAKER_02",
                "text": "Trecho do amigo",
            },
        ],
        "hype_scores": [0.1, 0.9, 0.3],
    }


def test_get_video_data_fields_equivalencia_com_get_video_by_id(tmp_path, monkeypatch):
    import app.database as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "proj.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    payload = _sample_payload()
    vid = _seed_video(db, tmp_path / "sessao.mkv", payload, duration_sec=7200.5, mtime=1712345678.0)

    full = db.get_video_by_id(vid)
    assert full is not None

    all_fields = ("chapters", "highlights", "thumbnails", "raw_transcript_prompt", "speaker_samples", "segments")
    projected = db.get_video_data_fields(vid, all_fields)
    assert projected is not None
    assert projected["id"] == full["id"]
    assert projected["file_path"] == full["file_path"]
    assert projected["duration_sec"] == full["duration_sec"]
    assert projected["mtime"] == full["mtime"]
    assert projected["has_data"] is True
    assert "latest_job" not in projected
    for key in all_fields:
        assert projected["data"][key] == full["data"][key]

    # Campos duplicados e lista vazia funcionam sem erro
    dup = db.get_video_data_fields(vid, ("chapters", "chapters"))
    assert dup is not None and dup["data"] == {"chapters": payload["chapters"]}
    empty_req = db.get_video_data_fields(vid, ())
    assert empty_req is not None and empty_req["has_data"] is True and empty_req["data"] == {}

    # Vídeo sem registro em video_data e vídeo com {} vazio
    vid_none = _seed_video(db, tmp_path / "sem_dados.mkv", None)
    res_none = db.get_video_data_fields(vid_none, ("chapters",))
    assert res_none is not None and res_none["has_data"] is False and res_none["data"] == {}

    vid_empty = _seed_video(db, tmp_path / "vazio.mkv", {})
    res_empty = db.get_video_data_fields(vid_empty, ("chapters",))
    assert res_empty is not None and res_empty["has_data"] is False and res_empty["data"] == {}

    # Campo explicitamente null e campo ausente preservam semântica exata de get_video_by_id
    vid_null = _seed_video(db, tmp_path / "null_field.mkv", {"thumbnails": None, "chapters": []})
    res_null = db.get_video_data_fields(vid_null, ("thumbnails", "chapters", "highlights"))
    full_null = db.get_video_by_id(vid_null)
    assert res_null is not None and full_null is not None
    assert res_null["has_data"] is True
    assert res_null["data"] == {"thumbnails": None, "chapters": []}
    assert "highlights" not in res_null["data"]

    # Vídeo inexistente retorna None
    assert db.get_video_data_fields(999999, ("chapters",)) is None


def test_get_video_data_fields_rejeita_campos_fora_da_lista_branca():
    import app.database as db

    for bad_fields in (
        ("hype_scores",),
        ("chapters') OR 1=1 --",),
        ("$.chapters",),
        ("",),
        ("chapters", "unknown_key"),
        "chapters",
        (123,),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError):
            db.get_video_data_fields(1, bad_fields)  # type: ignore[arg-type]


def test_get_video_data_fields_fallback_operational_error_e_json_malformado(tmp_path, monkeypatch):
    import app.database as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fallback.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    # Caso 1: JSON malformado não levanta exceção
    vid_bad = _seed_video(db, tmp_path / "bad.mkv", "{json-malformado")
    res_bad = db.get_video_data_fields(vid_bad, ("chapters", "highlights"))
    assert res_bad is not None
    assert res_bad["has_data"] is False
    assert res_bad["data"] == {}

    # Caso 2: JSON válido mas não-objeto (lista)
    vid_list = _seed_video(db, tmp_path / "list.mkv", "[1, 2, 3]")
    res_list = db.get_video_data_fields(vid_list, ("chapters",))
    assert res_list is not None
    assert res_list["has_data"] is False
    assert res_list["data"] == {}

    # Caso 3: SQLite sem JSON1 (OperationalError na consulta principal)
    payload = _sample_payload()
    vid_ok = _seed_video(db, tmp_path / "ok.mkv", payload)
    real_get_conn = db.get_connection

    class NoJson1Cursor:
        def __init__(self, inner):
            self._inner = inner

        def execute(self, sql, params=()):
            if "json_extract" in sql or "json_type" in sql:
                raise sqlite3.OperationalError("no such function: json_extract")
            return self._inner.execute(sql, params)

        def fetchone(self):
            return self._inner.fetchone()

    class NoJson1Conn:
        def __init__(self, inner):
            self._inner = inner

        def cursor(self):
            return NoJson1Cursor(self._inner.cursor())

        def close(self):
            return self._inner.close()

    monkeypatch.setattr(db, "get_connection", lambda: NoJson1Conn(real_get_conn()))
    res_ok = db.get_video_data_fields(vid_ok, ("chapters", "raw_transcript_prompt"))
    assert res_ok is not None
    assert res_ok["has_data"] is True
    assert res_ok["data"] == {
        "chapters": payload["chapters"],
        "raw_transcript_prompt": payload["raw_transcript_prompt"],
    }
    assert "segments" not in res_ok["data"]
    assert db.get_video_data_fields(999999, ("chapters",)) is None


def test_chamadores_sem_blob_usam_include_data_false(tmp_path, monkeypatch):
    from app.routers import media, processing
    from app import worker, worker_control

    # 1. cut_highlight (app/routers/media.py)
    cut_calls: list[tuple[int, bool]] = []
    monkeypatch.setattr(media, "_ensure_not_busy", lambda *a, **k: None)

    def fake_media_get(vid: int, include_data: bool = True):
        cut_calls.append((vid, include_data))
        return None

    monkeypatch.setattr(media, "get_video_by_id", fake_media_get)
    with pytest.raises(Exception):
        media.cut_highlight(media.CutRequest(video_id=7, start_sec=0.0, end_sec=5.0, title="Corte"))
    assert cut_calls == [(7, False)]

    # 2. reset_video (app/routers/processing.py)
    reset_calls: list[tuple[int, bool]] = []
    fake_proc = types.SimpleNamespace(pid=99999)
    monkeypatch.setattr(processing, "ACTIVE_PROCESSES", {8: {"proc": fake_proc, "job_id": 10, "mode": "full"}})
    monkeypatch.setattr(processing, "kill_process_tree", lambda pid, **kw: None)
    monkeypatch.setattr(processing, "_cleanup_boot_log", lambda *a, **k: None)
    monkeypatch.setattr(processing, "get_job_by_id", lambda jid: None)
    monkeypatch.setattr(processing, "finish_job_record", lambda *a, **k: None)
    monkeypatch.setattr(processing, "has_video_data", lambda vid: False)
    monkeypatch.setattr(processing, "reset_video_status", lambda *a, **k: None)
    monkeypatch.setattr(processing, "_cleanup_orphan_audio_norm_temps", lambda p: None)

    def fake_proc_get(vid: int, include_data: bool = True):
        reset_calls.append((vid, include_data))
        return {"id": vid, "file_path": str(tmp_path / "v.mkv")}

    monkeypatch.setattr(processing, "get_video_by_id", fake_proc_get)
    res_reset = processing.reset_video(8)
    assert res_reset["success"] is True
    assert reset_calls == [(8, False)]

    # 3. reconcile_worker_processes (app/worker_control.py)
    rec_calls: list[tuple[int, bool]] = []
    finished_proc = types.SimpleNamespace(poll=lambda: 0)
    monkeypatch.setattr(worker_control, "ACTIVE_PROCESSES", {9: {"proc": finished_proc, "job_id": 11, "mode": "full"}})
    monkeypatch.setattr(worker_control, "_cleanup_boot_log", lambda *a, **k: None)
    monkeypatch.setattr(worker_control, "get_job_by_id", lambda jid: {"status": "completed"})

    def fake_wc_get(vid: int, include_data: bool = True):
        rec_calls.append((vid, include_data))
        return {"id": vid, "status": "completed"}

    monkeypatch.setattr(worker_control, "get_video_by_id", fake_wc_get)
    worker_control.reconcile_worker_processes()
    assert rec_calls == [(9, False)]

    # 4 e 5. run_worker nos modos normalize_audio, full e ai_only (app/worker.py)
    worker_calls: list[tuple[str, int, bool]] = []
    monkeypatch.setattr(worker, "TEMP_DIR", tmp_path / "worker_temp")
    monkeypatch.setattr(worker, "DATABASE_DIR", tmp_path / "worker_db")
    monkeypatch.setattr(worker, "get_job_by_id", lambda jid: None)
    monkeypatch.setattr(worker, "update_job_step", lambda *a, **k: None)
    monkeypatch.setattr(worker, "update_video_progress", lambda *a, **k: None)
    monkeypatch.setattr(worker, "finish_job_record", lambda *a, **k: None)
    monkeypatch.setattr(worker, "has_video_data", lambda vid: False)
    monkeypatch.setattr(worker.crash_capture, "start", lambda *a, **k: None)
    monkeypatch.setattr(worker.crash_capture, "stop", lambda *a, **k: None)
    monkeypatch.setattr("app.notifications.notify_job_end", lambda *a, **k: None)

    for mode in ("normalize_audio", "full", "ai_only"):

        def fake_worker_get(vid: int, include_data: bool = True, _mode: str = mode):
            worker_calls.append((_mode, vid, include_data))
            return None

        monkeypatch.setattr(worker, "get_video_by_id", fake_worker_get)
        with pytest.raises(SystemExit):
            worker.run_worker(100, 12, mode, "", "gemini", "")

    assert worker_calls == [
        ("normalize_audio", 12, False),
        ("full", 12, False),
        ("ai_only", 12, True),
    ]


def test_rotas_parciais_usam_get_video_data_fields_sem_desserializar_segments(tmp_path, monkeypatch):
    import app.config as config
    import app.database as db
    import app.main as m
    from app.routers import media

    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()
    mkv_file = obs_dir / "sessao_longa.mkv"
    mkv_file.write_bytes(b"fake-mkv")

    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "routes.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    payload = _sample_payload()
    payload["segments"] = [
        {"start": float(i), "end": float(i + 1), "speaker": "Host", "text": f"SEG_SENTINELA_{i}"} for i in range(500)
    ]
    payload["hype_scores"] = [0.42] * 500
    vid = _seed_video(db, mkv_file, payload)
    vid_empty = _seed_video(db, obs_dir / "vazio.mkv", {})

    monkeypatch.setattr(media, "_ensure_not_busy", lambda *a, **k: None)
    monkeypatch.setattr(
        media,
        "embed_chapters_into_mkv",
        lambda mkv_path, chapters, highlights, mode: {
            "success": True,
            "chapters_count": len(chapters),
            "highlights_count": len(highlights),
            "mode": mode,
        },
    )

    parsed_inputs: list[str] = []
    real_loads = db.json.loads

    def spy_loads(s, *args, **kwargs):
        if isinstance(s, str):
            parsed_inputs.append(s)
        return real_loads(s, *args, **kwargs)

    monkeypatch.setattr(db.json, "loads", spy_loads)

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})

    r_embed = client.post(f"/api/embed-chapters/{vid}", json={"mode": "both"})
    assert r_embed.status_code == 200
    assert r_embed.json()["chapters_count"] == 3
    assert r_embed.json()["highlights_count"] == 1

    r_chap = client.get(f"/api/chapters/text/{vid}")
    assert r_chap.status_code == 200
    assert r_chap.json()["count"] == 3

    r_exp = client.post(f"/api/chapters/export/{vid}")
    assert r_exp.status_code == 200
    assert (obs_dir / "sessao_longa - capitulos.txt").exists()

    r_thumb = client.get(f"/api/thumbnails/{vid}")
    assert r_thumb.status_code == 200
    assert r_thumb.json()["texts"] == ["DEU TUDO ERRADO"]

    r_prompt = client.get(f"/api/claude-prompt/{vid}")
    assert r_prompt.status_code == 200
    assert "Salve galera!" in r_prompt.json()["prompt"]

    # Nenhum payload grande de segments ou hype_scores foi passado para json.loads
    assert all("SEG_SENTINELA" not in s and "hype_scores" not in s for s in parsed_inputs)

    # Vídeo com data_json vazio mantém 404 em todas essas rotas
    assert client.post(f"/api/embed-chapters/{vid_empty}", json={"mode": "both"}).status_code == 404
    assert client.get(f"/api/chapters/text/{vid_empty}").status_code == 404
    assert client.post(f"/api/chapters/export/{vid_empty}").status_code == 404
    assert client.get(f"/api/thumbnails/{vid_empty}").status_code == 404
    assert client.get(f"/api/claude-prompt/{vid_empty}").status_code == 404


def test_preview_speaker_audio_projecao_e_fallback(tmp_path, monkeypatch):
    import app.database as db
    import app.main as m
    from app.routers import voices

    mkv_file = tmp_path / "vozes.mkv"
    mkv_file.write_bytes(b"fake-mkv")

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "voices.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(voices, "TEMP_DIR", tmp_path / "temp")
    db.init_db()

    payload = _sample_payload()
    payload["segments"] = [
        {
            "start": 1.0,
            "end": 4.0,
            "speaker": voices.HOST_SPEAKER_NAME,
            "cluster_tag": voices.HOST_SPEAKER_NAME,
            "text": "Fala pessoal",
        },
        {
            "start": 10.0,
            "end": 16.5,
            "speaker": voices.HOST_SPEAKER_NAME,
            "cluster_tag": voices.HOST_SPEAKER_NAME,
            "text": "Trecho maior do host",
        },
        {
            "start": 20.0,
            "end": 27.0,
            "speaker": "Amigo_Sem_Sample",
            "cluster_tag": "SPEAKER_02",
            "text": "Trecho do amigo",
        },
    ]
    vid = _seed_video(db, mkv_file, payload)

    field_calls: list[tuple[str, ...]] = []
    real_get_fields = db.get_video_data_fields

    def spy_get_fields(video_id: int, fields):
        field_calls.append(tuple(fields))
        return real_get_fields(video_id, fields)

    monkeypatch.setattr(voices, "get_video_data_fields", spy_get_fields)

    extract_calls: list[tuple[float, float, bool]] = []

    def fake_extract(mkv_path: Path, start_sec: float, end_sec: float, out_wav: Path, is_host: bool = False) -> bool:
        extract_calls.append((start_sec, end_sec, is_host))
        out_wav.parent.mkdir(parents=True, exist_ok=True)
        out_wav.write_bytes(b"RIFF" + (b"\x00" * 1200))
        return True

    monkeypatch.setattr(voices, "extract_speaker_preview_wav", fake_extract)

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})

    # 1. Falante presente em speaker_samples: NÃO lê segments
    field_calls.clear()
    extract_calls.clear()
    r_friend = client.get(f"/api/speakers/preview/{vid}/Amigo_1")
    assert r_friend.status_code == 200
    assert r_friend.headers["content-type"].startswith("audio/wav")
    assert field_calls == [("speaker_samples",)]
    assert extract_calls == [(12.5, 18.0, False)]

    # 2. HOST_SPEAKER_NAME: recorre a segments e escolhe o trecho mais longo do host
    field_calls.clear()
    extract_calls.clear()
    r_host = client.get(f"/api/speakers/preview/{vid}/{voices.HOST_SPEAKER_NAME}")
    assert r_host.status_code == 200
    assert r_host.headers["content-type"].startswith("audio/wav")
    assert field_calls == [("segments",)]
    assert extract_calls == [(10.0, 16.5, True)]

    # 3. Falante ausente em speaker_samples: tenta speaker_samples e faz fallback para segments
    field_calls.clear()
    extract_calls.clear()
    r_fallback = client.get(f"/api/speakers/preview/{vid}/SPEAKER_02")
    assert r_fallback.status_code == 200
    assert r_fallback.headers["content-type"].startswith("audio/wav")
    assert field_calls == [("speaker_samples",), ("segments",)]
    assert extract_calls == [(20.0, 27.0, False)]

    # 4. Tag inexistente em speaker_samples e segments -> 404
    r_missing = client.get(f"/api/speakers/preview/{vid}/Falante_Inexistente")
    assert r_missing.status_code == 404


def test_benchmark_projecao_video_data_antes_e_depois(tmp_path, monkeypatch):
    """Compara latência e pico de memória entre get_video_by_id completo, include_data=False e get_video_data_fields."""
    import app.database as db

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "bench_proj.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    db.init_db()

    large_payload = _sample_payload()
    large_payload["raw_transcript_prompt"] = "FALANTE_01: " + ("conversa longa de gameplay em grupo " * 4000)
    large_payload["segments"] = [
        {"start": float(i), "end": float(i + 1.5), "speaker": f"Amigo_{i % 5}", "text": f"frase numero {i} da partida"}
        for i in range(8000)
    ]
    large_payload["hype_scores"] = [0.25] * 8000
    vid = _seed_video(db, tmp_path / "long_8h.mkv", large_payload)

    def _measure(fn, repeats: int = 10) -> tuple[float, int]:
        tracemalloc.start()
        t0 = time.perf_counter()
        for _ in range(repeats):
            res = fn()
            assert res is not None
        elapsed = time.perf_counter() - t0
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return elapsed, peak

    t_full, mem_full = _measure(lambda: db.get_video_by_id(vid, include_data=True))
    t_no_data, mem_no_data = _measure(lambda: db.get_video_by_id(vid, include_data=False))
    t_proj, mem_proj = _measure(lambda: db.get_video_data_fields(vid, ("chapters",)))

    assert t_no_data < t_full
    assert t_proj < t_full
    assert mem_no_data < mem_full * 0.1
    assert mem_proj < mem_full * 0.2
