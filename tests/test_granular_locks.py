"""Testes de concorrência, barreira de restauração e ausência de deadlock para locks granulares."""

from __future__ import annotations

import gc
import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import backup as bk
from app import config
from app import database as db
from app import main as m
from app import worker_control
from app.routers import transcript, voices
from app.transcription import edits as ed
from app.transcription import glossary


def _setup_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, video_names: tuple[str, ...] = ("video_a.mkv", "video_b.mkv")
) -> dict[str, Any]:
    base = tmp_path / "base"
    obs = tmp_path / "obs"
    voices_dir = base / "vozes_amigos"
    dbdir = base / "database"
    logs_dir = dbdir / "logs"
    obs.mkdir(parents=True)
    voices_dir.mkdir(parents=True)
    logs_dir.mkdir(parents=True)

    (voices_dir / "Amigo").mkdir()
    (voices_dir / "Amigo" / "embedding.npy").write_bytes(b"NPY-AMIGO")
    (voices_dir / "Amigo" / "amostra1.wav").write_bytes(b"WAV-AMIGO")

    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs)
    monkeypatch.setattr(config, "BASE_DIR", base)
    monkeypatch.setattr(config, "VOICE_BANK_DIR", voices_dir)
    monkeypatch.setattr(config, "DATABASE_DIR", dbdir)
    monkeypatch.setattr(config, "LOGS_DIR", logs_dir)
    for target in (db, bk.config):
        monkeypatch.setattr(target, "DB_PATH", dbdir / "banido_studio.db")
        monkeypatch.setattr(target, "SETTINGS_JSON_PATH", dbdir / "settings.json")
    monkeypatch.setattr(db, "LOGS_DIR", logs_dir)
    monkeypatch.setattr(ed, "EDITS_DIR", dbdir / "transcript_edits")
    monkeypatch.setattr(glossary, "GLOSSARY_PATH", dbdir / "glossario.txt")
    monkeypatch.setattr(voices, "list_known_voice_names", lambda exclude_host=False: ["Amigo"])
    monkeypatch.setattr(transcript, "list_known_voice_names", lambda exclude_host=False: ["Amigo"])
    monkeypatch.setattr(voices, "resolve_canonical_friend_name", lambda nome: nome.strip())

    worker_control.ACTIVE_PROCESSES.clear()
    db.init_db()

    for name in video_names:
        mkv = obs / name
        mkv.write_bytes(b"x")
        os.utime(mkv, (time.time() - 3600, time.time() - 3600))
    db.sync_obs_videos(obs)

    videos_by_name: dict[str, dict[str, Any]] = {}
    for v in db.get_all_videos():
        mkv = Path(v["file_path"])
        segs = [
            {"start": 0.0, "end": 3.0, "speaker": "SPEAKER_01", "text": "fala inicial um", "cluster_tag": "SPEAKER_01"},
            {
                "start": 3.5,
                "end": 6.0,
                "speaker": "SPEAKER_02",
                "text": "fala inicial dois",
                "cluster_tag": "SPEAKER_02",
            },
        ]
        db.save_video_result(
            v["id"],
            "Valorant",
            6.0,
            "",
            str(mkv.with_suffix(".srt")),
            {
                "segments": segs,
                "hype_scores": [],
                "speaker_samples": {
                    "SPEAKER_01": {"start": 0.0, "end": 3.0, "known": False},
                    "SPEAKER_02": {"start": 3.5, "end": 6.0, "known": False},
                },
            },
        )
        videos_by_name[v["filename"]] = db.get_video_by_id(v["id"])

    return {
        "base": base,
        "obs": obs,
        "voices": voices_dir,
        "videos": videos_by_name,
        "headers": {"X-Banido-Token": m.API_AUTH_TOKEN},
    }


def test_edicao_outro_video_nao_bloqueia_durante_coleta_de_voz(tmp_path, monkeypatch):
    env = _setup_env(tmp_path, monkeypatch)
    vid_a = env["videos"]["video_a.mkv"]["id"]
    vid_b = env["videos"]["video_b.mkv"]["id"]
    headers = env["headers"]

    harvest_started = threading.Event()
    harvest_finished = threading.Event()
    lock_state_in_harvest: dict[str, bool] = {}

    def slow_harvest(**kwargs):
        # Regra de ordenação: durante a coleta, VOICE_BANK_LOCK está ativo e get_video_lock não
        lock_state_in_harvest["voice_bank_locked"] = worker_control.VOICE_BANK_LOCK.locked()
        lock_state_in_harvest["video_a_locked"] = worker_control.get_video_lock(vid_a).locked()
        harvest_started.set()
        time.sleep(1.0)
        harvest_finished.set()
        return {"friend": "Amigo", "samples_saved": []}

    monkeypatch.setattr(voices, "_run_voice_harvest_subprocess", slow_harvest)

    confirm_resp: dict[str, Any] = {}

    def run_confirm():
        c = TestClient(m.app, base_url="http://127.0.0.1")
        r = c.post(
            "/api/speakers/confirm",
            json={"video_id": vid_a, "speaker_tag": "SPEAKER_01", "friend_name": "Amigo"},
            headers=headers,
        )
        confirm_resp["status"] = r.status_code

    t = threading.Thread(target=run_confirm)
    t.start()
    assert harvest_started.wait(timeout=5)

    c_edit = TestClient(m.app, base_url="http://127.0.0.1")
    t0 = time.perf_counter()
    r_edit = c_edit.post(
        f"/api/video/{vid_b}/transcript/edit",
        json={"index": 0, "start": 0.0, "text": "legenda corrigida"},
        headers=headers,
    )
    edit_elapsed = time.perf_counter() - t0
    still_running_after_edit = not harvest_finished.is_set()

    t1 = time.perf_counter()
    r_undo = c_edit.post(
        f"/api/video/{vid_b}/transcript/undo",
        json={"index": 0, "start": 0.0},
        headers=headers,
    )
    undo_elapsed = time.perf_counter() - t1
    still_running_after_undo = not harvest_finished.is_set()

    t.join(timeout=5)

    assert confirm_resp == {"status": 200}
    assert r_edit.status_code == 200
    assert r_undo.status_code == 200
    assert still_running_after_edit, "Edição no vídeo B bloqueou até o fim da coleta do vídeo A"
    assert still_running_after_undo, "Desfazimento no vídeo B bloqueou até o fim da coleta do vídeo A"
    assert edit_elapsed < 0.2, f"Edição demorou {edit_elapsed * 1000:.1f}ms (limite 200ms)"
    assert undo_elapsed < 0.2, f"Desfazimento demorou {undo_elapsed * 1000:.1f}ms (limite 200ms)"
    assert lock_state_in_harvest == {"voice_bank_locked": True, "video_a_locked": False}


def test_edicao_nao_bloqueia_durante_reconstrucao_do_banco(tmp_path, monkeypatch):
    env = _setup_env(tmp_path, monkeypatch)
    vid_b = env["videos"]["video_b.mkv"]["id"]
    headers = env["headers"]

    rebuild_started = threading.Event()
    rebuild_finished = threading.Event()

    def slow_rebuild(friend_name=None):
        rebuild_started.set()
        time.sleep(1.0)
        rebuild_finished.set()
        return {"rebuilt_friends": ["Amigo"], "skipped_friends": [], "details": []}

    monkeypatch.setattr(voices, "_run_voice_rebuild_subprocess", slow_rebuild)

    rebuild_resp: dict[str, Any] = {}

    def run_rebuild():
        c = TestClient(m.app, base_url="http://127.0.0.1")
        r = c.post("/api/speakers/rebuild-bank", json={}, headers=headers)
        rebuild_resp["status"] = r.status_code

    t = threading.Thread(target=run_rebuild)
    t.start()
    assert rebuild_started.wait(timeout=5)

    c_edit = TestClient(m.app, base_url="http://127.0.0.1")
    t0 = time.perf_counter()
    r_edit = c_edit.post(
        f"/api/video/{vid_b}/transcript/edit",
        json={"index": 0, "start": 0.0, "text": "edicao durante rebuild"},
        headers=headers,
    )
    elapsed = time.perf_counter() - t0
    still_running = not rebuild_finished.is_set()

    t.join(timeout=5)

    assert rebuild_resp == {"status": 200}
    assert r_edit.status_code == 200
    assert still_running, "Edição bloqueou até o fim da reconstrução do banco de vozes"
    assert elapsed < 0.2, f"Edição demorou {elapsed * 1000:.1f}ms (limite 200ms)"


def test_confirmar_falante_e_editar_mesmo_video_em_paralelo_preserva_ambas_alteracoes(tmp_path, monkeypatch):
    env = _setup_env(tmp_path, monkeypatch, video_names=("video_a.mkv",))
    vid = env["videos"]["video_a.mkv"]["id"]
    srt_path = Path(env["videos"]["video_a.mkv"]["file_path"]).with_suffix(".srt")
    headers = env["headers"]

    harvest_entered = threading.Event()
    edit_done = threading.Event()

    def harvest_waiting_edit(**kwargs):
        harvest_entered.set()
        assert edit_done.wait(timeout=5), "Edição concorrente não concluiu durante a fase de coleta"
        return {"friend": "Lucas", "samples_saved": []}

    monkeypatch.setattr(voices, "_run_voice_harvest_subprocess", harvest_waiting_edit)

    confirm_resp: dict[str, Any] = {}

    def run_confirm():
        c = TestClient(m.app, base_url="http://127.0.0.1")
        r = c.post(
            "/api/speakers/confirm",
            json={"video_id": vid, "speaker_tag": "SPEAKER_01", "friend_name": "Lucas"},
            headers=headers,
        )
        confirm_resp["status"] = r.status_code
        confirm_resp["body"] = r.json()

    t = threading.Thread(target=run_confirm)
    t.start()
    assert harvest_entered.wait(timeout=5)

    c_edit = TestClient(m.app, base_url="http://127.0.0.1")
    r_edit = c_edit.post(
        f"/api/video/{vid}/transcript/edit",
        json={"index": 0, "start": 0.0, "text": "texto editado durante coleta"},
        headers=headers,
    )
    edit_done.set()
    t.join(timeout=5)

    assert r_edit.status_code == 200
    assert confirm_resp["status"] == 200
    assert confirm_resp["body"]["updated_segments"] == 1

    video_final = db.get_video_by_id(vid)
    seg0 = video_final["data"]["segments"][0]
    assert seg0["speaker"] == "Lucas"
    assert seg0["text"] == "texto editado durante coleta"
    assert video_final["data"]["speaker_mapping"]["SPEAKER_01"] == "Lucas (Confirmado manualmente)"
    assert video_final["data"]["speaker_samples"]["SPEAKER_01"]["confirmed_name"] == "Lucas"

    srt_content = srt_path.read_text(encoding="utf-8")
    assert "Lucas" in srt_content
    assert "texto editado durante coleta" in srt_content
    assert ed.load_edits(vid)["0"]["text"] == "texto editado durante coleta"


def test_backup_restore_barreira_aguarda_operacoes_ativas_e_bloqueia_novas(tmp_path, monkeypatch):
    env = _setup_env(tmp_path, monkeypatch)
    vid_b = env["videos"]["video_b.mkv"]["id"]
    headers = env["headers"]
    backup_zip = bk.create_backup()
    worker_control.AUDIO_NORM_CHECK_CACHE[vid_b] = (123.0, True)

    events: list[str] = []
    voice_entered = threading.Event()
    allow_voice_exit = threading.Event()
    restore_entered = threading.Event()
    allow_restore_exit = threading.Event()

    def controlled_rebuild(friend_name=None):
        events.append("voice_start")
        voice_entered.set()
        assert allow_voice_exit.wait(timeout=5)
        events.append("voice_end")
        return {"rebuilt_friends": [], "skipped_friends": [], "details": []}

    orig_restore = bk.restore_backup

    def controlled_restore(path):
        events.append("restore_start")
        restore_entered.set()
        assert allow_restore_exit.wait(timeout=5)
        res = orig_restore(path)
        events.append("restore_end")
        return res

    monkeypatch.setattr(voices, "_run_voice_rebuild_subprocess", controlled_rebuild)
    monkeypatch.setattr(bk, "restore_backup", controlled_restore)

    results: dict[str, int] = {}

    def run_voice():
        c = TestClient(m.app, base_url="http://127.0.0.1")
        results["voice"] = c.post("/api/speakers/rebuild-bank", json={}, headers=headers).status_code

    def run_restore():
        c = TestClient(m.app, base_url="http://127.0.0.1")
        results["restore"] = c.post("/api/backup/restore", json={"name": backup_zip.name}, headers=headers).status_code

    def run_new_edit():
        c = TestClient(m.app, base_url="http://127.0.0.1")
        r = c.post(
            f"/api/video/{vid_b}/transcript/edit",
            json={"index": 0, "start": 0.0, "text": "edicao apos restore"},
            headers=headers,
        )
        events.append("new_edit_done")
        results["edit"] = r.status_code

    t_voice = threading.Thread(target=run_voice)
    t_voice.start()
    assert voice_entered.wait(timeout=5)

    # Dispara restore enquanto a operação de voz está ativa: deve aguardar
    t_restore = threading.Thread(target=run_restore)
    t_restore.start()
    time.sleep(0.1)
    assert not restore_entered.is_set(), "backup_restore não aguardou a operação de voz ativa terminar"

    # Dispara nova edição enquanto restore está aguardando: deve ficar bloqueada até restore terminar
    t_edit = threading.Thread(target=run_new_edit)
    t_edit.start()
    time.sleep(0.1)
    assert "new_edit_done" not in events, "Nova edição passou na frente da barreira de restore"

    # Libera a operação de voz -> restore deve entrar imediatamente
    allow_voice_exit.set()
    assert restore_entered.wait(timeout=5)
    time.sleep(0.05)
    assert "new_edit_done" not in events, "Nova edição executou enquanto restore estava ativo"

    # Libera restore -> nova edição deve concluir depois
    allow_restore_exit.set()
    t_voice.join(timeout=5)
    t_restore.join(timeout=5)
    t_edit.join(timeout=5)

    assert results == {"voice": 200, "restore": 200, "edit": 200}
    assert events == ["voice_start", "voice_end", "restore_start", "restore_end", "new_edit_done"]
    assert worker_control.AUDIO_NORM_CHECK_CACHE == {}


def test_estresse_concorrencia_sem_deadlocks(tmp_path, monkeypatch):
    env = _setup_env(tmp_path, monkeypatch, video_names=("v1.mkv", "v2.mkv", "v3.mkv"))
    vids = [v["id"] for v in env["videos"].values()]
    headers = env["headers"]
    backup_zip = bk.create_backup()

    monkeypatch.setattr(voices, "_run_voice_harvest_subprocess", lambda **k: (time.sleep(0.01), {"ok": True})[1])
    monkeypatch.setattr(
        voices, "_run_voice_rebuild_subprocess", lambda **k: (time.sleep(0.01), {"rebuilt_friends": []})[1]
    )
    monkeypatch.setattr(voices, "execute_voice_bank_cleanup", lambda **k: {"removed": []})
    monkeypatch.setattr(voices, "plan_voice_bank_cleanup", lambda **k: {"friends": []})

    errors: list[Exception] = []

    def worker_edits(vid: int, rounds: int):
        c = TestClient(m.app, base_url="http://127.0.0.1")
        try:
            for i in range(rounds):
                r = c.post(
                    f"/api/video/{vid}/transcript/edit",
                    json={"index": 0, "start": 0.0, "text": f"texto {vid} {i}"},
                    headers=headers,
                )
                assert r.status_code == 200, r.text
                if i % 2 == 1:
                    u = c.post(
                        f"/api/video/{vid}/transcript/undo",
                        json={"index": 0, "start": 0.0},
                        headers=headers,
                    )
                    assert u.status_code in (200, 404), u.text
        except Exception as exc:
            errors.append(exc)

    def worker_voices(rounds: int):
        c = TestClient(m.app, base_url="http://127.0.0.1")
        try:
            for i in range(rounds):
                vid = vids[i % len(vids)]
                r1 = c.post(
                    "/api/speakers/confirm",
                    json={"video_id": vid, "speaker_tag": "SPEAKER_01", "friend_name": "Amigo"},
                    headers=headers,
                )
                assert r1.status_code == 200, r1.text
                r2 = c.post(f"/api/speakers/harvest-host/{vid}", headers=headers)
                assert r2.status_code == 200, r2.text
                r3 = c.post(
                    "/api/speakers/cleanup",
                    json={"friend_name": "Amigo", "filenames": []},
                    headers=headers,
                )
                assert r3.status_code == 200, r3.text
        except Exception as exc:
            errors.append(exc)

    def worker_restore(rounds: int):
        c = TestClient(m.app, base_url="http://127.0.0.1")
        try:
            for _ in range(rounds):
                time.sleep(0.02)
                r = c.post("/api/backup/restore", json={"name": backup_zip.name}, headers=headers)
                assert r.status_code == 200, r.text
        except Exception as exc:
            errors.append(exc)

    threads = [
        threading.Thread(target=worker_edits, args=(vids[0], 6)),
        threading.Thread(target=worker_edits, args=(vids[1], 6)),
        threading.Thread(target=worker_edits, args=(vids[2], 6)),
        threading.Thread(target=worker_voices, args=(4,)),
        threading.Thread(target=worker_restore, args=(2,)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)
        assert not t.is_alive(), "Deadlock detectado: thread não terminou dentro do timeout"

    assert errors == [], f"Erros durante teste de estresse: {errors}"


def test_registro_video_locks_limpa_locks_nao_utilizados():
    vid_a = 987654
    vid_b = 987655

    lock_a1 = worker_control.get_video_lock(vid_a)
    lock_a2 = worker_control.get_video_lock(vid_a)
    lock_b = worker_control.get_video_lock(vid_b)

    assert lock_a1 is lock_a2
    assert lock_a1 is not lock_b
    assert vid_a in worker_control._VIDEO_LOCKS
    assert vid_b in worker_control._VIDEO_LOCKS

    del lock_a1, lock_a2, lock_b
    gc.collect()

    assert vid_a not in worker_control._VIDEO_LOCKS
    assert vid_b not in worker_control._VIDEO_LOCKS
