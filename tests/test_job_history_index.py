"""Testes do índice composto em job_history (video_id, id DESC) e planos de consulta."""

import sqlite3

import pytest

import app.database as db


@pytest.fixture
def isolated_db(tmp_path, monkeypatch):
    db_path = tmp_path / "banido_studio.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(db, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir()
    db.forget_db_state()
    db.init_db()
    yield db_path
    db.forget_db_state()


def _seed_videos_and_jobs(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.execute("INSERT INTO videos (id, filename, file_path, size_gb) VALUES (1, 'v1.mkv', '/tmp/v1.mkv', 1.0)")
    conn.execute("INSERT INTO videos (id, filename, file_path, size_gb) VALUES (2, 'v2.mkv', '/tmp/v2.mkv', 2.0)")
    conn.execute("INSERT INTO videos (id, filename, file_path, size_gb) VALUES (3, 'v3.mkv', '/tmp/v3.mkv', 3.0)")
    jobs = [
        (1, "v1.mkv", "gemini", "gemini-2.5-flash", "failed", "etapa 1", 10.0),
        (2, "v2.mkv", "gemini", "gemini-2.5-flash", "completed", "fim", 100.0),
        (1, "v1.mkv", "nvidia", "llama-3.3", "completed", "fim", 100.0),
        (2, "v2.mkv", "gemini", "gemini-2.5-pro", "failed", "erro", 55.0),
        (1, "v1.mkv", "gemini", "gemini-2.5-pro", "completed", "concluido", 100.0),
    ]
    conn.executemany(
        """
        INSERT INTO job_history (video_id, filename, engine, model, status, last_step, progress_pct)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        jobs,
    )
    conn.commit()
    conn.close()


def _explain_details(db_path, sql: str, params: tuple) -> list[str]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", params).fetchall()
        return [str(row[-1]) for row in rows]
    finally:
        conn.close()


@pytest.mark.parametrize(
    ("name", "sql", "params"),
    [
        (
            "get_video_by_id",
            """
            SELECT id, status, engine, model, pid, started_at, started_ts, finished_at, elapsed_sec, last_step, error_detail
            FROM job_history
            WHERE video_id = ?
            ORDER BY id DESC LIMIT 1
            """,
            (1,),
        ),
        (
            "get_job_history",
            "SELECT * FROM job_history WHERE video_id = ? ORDER BY id DESC LIMIT ?",
            (1, 50),
        ),
        (
            "get_latest_job_for_video",
            "SELECT * FROM job_history WHERE video_id = ? ORDER BY id DESC LIMIT 1",
            (1,),
        ),
    ],
)
def test_consultas_job_history_usam_indice_composto(isolated_db, name, sql, params):
    _seed_videos_and_jobs(isolated_db)
    details = _explain_details(isolated_db, sql, params)
    joined = " | ".join(details)

    assert "SEARCH job_history USING INDEX idx_job_history_video_id_id" in joined, (
        f"Consulta {name} não usou idx_job_history_video_id_id: {joined}"
    )
    assert "SCAN job_history" not in joined, f"Consulta {name} executou SCAN job_history: {joined}"


def test_init_db_e_idempotente_em_banco_populado_sem_indice(tmp_path, monkeypatch):
    db_path = tmp_path / "legado.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(db, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir()
    db.forget_db_state()

    # Cria um banco legado sem o índice explícito e já populado com vídeos e jobs
    db.init_db()
    _seed_videos_and_jobs(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.execute("DROP INDEX idx_job_history_video_id_id")
    conn.commit()
    before_index = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_job_history_video_id_id'"
    ).fetchone()
    conn.close()
    assert before_index is None

    # Executar init_db repetidamente recria o índice sem erro e preserva todos os registros
    db.init_db()
    db.init_db()

    conn = sqlite3.connect(str(db_path))
    idx_row = conn.execute(
        "SELECT tbl_name, sql FROM sqlite_master WHERE type='index' AND name='idx_job_history_video_id_id'"
    ).fetchone()
    job_count = conn.execute("SELECT COUNT(*) FROM job_history").fetchone()[0]
    conn.close()
    db.forget_db_state()

    assert idx_row == (
        "job_history",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC)",
    )
    assert job_count == 5


def test_resultados_das_tres_funcoes_de_job_history_com_indice(isolated_db):
    _seed_videos_and_jobs(isolated_db)

    v1 = db.get_video_by_id(1)
    assert v1 is not None
    assert v1["latest_job"] is not None
    assert v1["latest_job"]["id"] == 5
    assert v1["latest_job"]["status"] == "completed"
    assert v1["latest_job"]["model"] == "gemini-2.5-pro"

    v3 = db.get_video_by_id(3)
    assert v3 is not None
    assert v3["latest_job"] is None

    hist_v1 = db.get_job_history(limit=50, video_id=1)
    assert [row["id"] for row in hist_v1] == [5, 3, 1]

    hist_v1_limited = db.get_job_history(limit=2, video_id=1)
    assert [row["id"] for row in hist_v1_limited] == [5, 3]

    hist_v2 = db.get_job_history(limit=50, video_id=2)
    assert [row["id"] for row in hist_v2] == [4, 2]

    hist_v3 = db.get_job_history(limit=50, video_id=3)
    assert hist_v3 == []

    latest_v1 = db.get_latest_job_for_video(1)
    assert latest_v1 is not None
    assert latest_v1["id"] == 5
    assert latest_v1["last_step"] == "concluido"

    latest_v2 = db.get_latest_job_for_video(2)
    assert latest_v2 is not None
    assert latest_v2["id"] == 4
    assert latest_v2["status"] == "failed"

    assert db.get_latest_job_for_video(3) is None
