import math
import os
import sqlite3
import json
import threading
import time
from collections.abc import Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from app.config import DB_PATH, SETTINGS_JSON_PATH, LOGS_DIR


_wal_lock = threading.Lock()
_wal_initialized_paths: set[str] = set()

_settings_json_lock = threading.Lock()
_settings_json_cache: dict[str, tuple[int, int, dict[str, Any]]] = {}

_SETTING_ENV_MAP: dict[str, str] = {
    "google_api_key": "GOOGLE_API_KEY",
    "nvidia_api_key": "NVIDIA_API_KEY",
    "google_model": "BANIDO_GOOGLE_MODEL",
    "nvidia_model": "BANIDO_NVIDIA_MODEL",
    "ai_provider": "BANIDO_AI_PROVIDER",
}


def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def get_connection() -> sqlite3.Connection:
    db_resolved = str(Path(DB_PATH).resolve())
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    try:
        with _wal_lock:
            need_wal = db_resolved not in _wal_initialized_paths
        if need_wal:
            conn.execute("PRAGMA journal_mode=WAL;")
            with _wal_lock:
                _wal_initialized_paths.add(db_resolved)
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=30000;")
    except Exception:
        conn.close()
        raise
    return conn


@contextmanager
def managed_connection() -> Iterator[sqlite3.Connection]:
    """Abre uma conexão SQLite e garante o fechamento mesmo em caso de exceção."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


def forget_db_state() -> None:
    """Esquece o que já foi preparado no banco (usar quando o arquivo é apagado ou recriado)."""
    with _wal_lock:
        _wal_initialized_paths.clear()


DEFAULT_GAMES_HISTORY = ["Overwatch 2", "Forza Horizon 5", "Counter-Strike"]


def init_db(conn: sqlite3.Connection | None = None):
    owns_conn = conn is None
    active_conn = get_connection() if owns_conn else conn
    assert active_conn is not None
    try:
        c = active_conn.cursor()
        c.execute("""
    CREATE TABLE IF NOT EXISTS videos (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        filename TEXT UNIQUE,
        file_path TEXT,
        size_gb REAL,
        duration_sec REAL,
        mtime REAL,
        status TEXT DEFAULT 'unprocessed',
        progress_msg TEXT DEFAULT '',
        progress_pct REAL DEFAULT 0.0,
        game_name TEXT DEFAULT '',
        session_context TEXT DEFAULT '',
        chosen_title TEXT DEFAULT '',
        mosaic_path TEXT DEFAULT '',
        srt_path TEXT DEFAULT '',
        audio_normalized INTEGER DEFAULT 0,
        is_missing INTEGER DEFAULT 0,
        file_size_bytes INTEGER DEFAULT 0,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
    )
    """)
        # Migração automática para bancos existentes sem colunas mais novas
        c.execute("PRAGMA table_info(videos)")
        existing_cols = {row["name"] for row in c.fetchall()}
        if "audio_normalized" not in existing_cols:
            c.execute("ALTER TABLE videos ADD COLUMN audio_normalized INTEGER DEFAULT 0")
        if "session_context" not in existing_cols:
            c.execute("ALTER TABLE videos ADD COLUMN session_context TEXT DEFAULT ''")
        if "is_missing" not in existing_cols:
            c.execute("ALTER TABLE videos ADD COLUMN is_missing INTEGER DEFAULT 0")
        if "file_size_bytes" not in existing_cols:
            c.execute("ALTER TABLE videos ADD COLUMN file_size_bytes INTEGER DEFAULT 0")
        c.execute("""
    CREATE TABLE IF NOT EXISTS video_data (
        video_id INTEGER PRIMARY KEY,
        data_json TEXT,
        FOREIGN KEY(video_id) REFERENCES videos(id)
    )
    """)
        c.execute("""
    CREATE TABLE IF NOT EXISTS settings (
        key TEXT PRIMARY KEY,
        value TEXT
    )
    """)
        c.execute("""
    CREATE TABLE IF NOT EXISTS game_history (
        name TEXT PRIMARY KEY,
        use_count INTEGER DEFAULT 1,
        last_used_at TEXT DEFAULT '',
        default_context TEXT DEFAULT ''
    )
    """)
        c.execute("""
    CREATE TABLE IF NOT EXISTS job_history (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        video_id INTEGER,
        filename TEXT,
        engine TEXT DEFAULT 'gemini',
        model TEXT DEFAULT '',
        manual_game TEXT DEFAULT '',
        pid INTEGER DEFAULT 0,
        status TEXT DEFAULT 'running',
        last_step TEXT DEFAULT '',
        progress_pct REAL DEFAULT 0.0,
        started_at TEXT,
        started_ts REAL DEFAULT 0.0,
        finished_at TEXT DEFAULT '',
        elapsed_sec REAL DEFAULT 0.0,
        eta_sec REAL DEFAULT NULL,
        error_detail TEXT DEFAULT '',
        log_file TEXT DEFAULT ''
    )
    """)
        c.execute("PRAGMA table_info(job_history)")
        existing_job_cols = {row["name"] for row in c.fetchall()}
        if "eta_sec" not in existing_job_cols:
            c.execute("ALTER TABLE job_history ADD COLUMN eta_sec REAL DEFAULT NULL")
        c.execute("CREATE INDEX IF NOT EXISTS idx_job_history_video_id_id ON job_history (video_id, id DESC)")

        # Popular histórico de jogos com padrões + jogos já presentes na tabela videos
        now = now_str()
        for g in DEFAULT_GAMES_HISTORY:
            c.execute(
                "INSERT OR IGNORE INTO game_history (name, use_count, last_used_at, default_context) VALUES (?, 1, ?, '')",
                (g, now),
            )
        c.execute("SELECT DISTINCT game_name FROM videos WHERE game_name IS NOT NULL AND TRIM(game_name) != ''")
        for r in c.fetchall():
            gn = str(r["game_name"]).strip()
            if gn and gn.lower() not in ("gameplay", "videogame"):
                c.execute(
                    "INSERT OR IGNORE INTO game_history (name, use_count, last_used_at, default_context) VALUES (?, 1, ?, '')",
                    (gn, now),
                )

        active_conn.commit()
    finally:
        if owns_conn:
            active_conn.close()


def startup_maintenance():
    """
    Executado APENAS UMA VEZ quando o servidor inicia (startup).
    Inicializa tabelas, sincroniza settings.json e limpa status órfãos
    de sessões anteriores em que a janela foi fechada.
    """
    init_db()
    sync_settings_from_file()
    reset_interrupted_tasks()


def _invalidate_settings_json_cache(path: Path | str | None = None) -> None:
    target = Path(SETTINGS_JSON_PATH if path is None else path)
    resolved = str(target.resolve())
    with _settings_json_lock:
        _settings_json_cache.pop(resolved, None)


def _update_settings_json_cache(path: Path | str, data: dict[str, Any]) -> None:
    target = Path(path)
    resolved = str(target.resolve())
    try:
        st = target.stat()
    except OSError:
        with _settings_json_lock:
            _settings_json_cache.pop(resolved, None)
        return
    with _settings_json_lock:
        _settings_json_cache[resolved] = (st.st_mtime_ns, st.st_size, dict(data))


def _load_settings_json_cached() -> dict[str, Any]:
    path = Path(SETTINGS_JSON_PATH)
    resolved = str(path.resolve())
    try:
        st = path.stat()
    except OSError:
        with _settings_json_lock:
            _settings_json_cache.pop(resolved, None)
        return {}

    with _settings_json_lock:
        cached = _settings_json_cache.get(resolved)
        if cached is not None and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
            return cached[2]

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            try:
                st_after = os.fstat(f.fileno())
                mtime_ns, size = st_after.st_mtime_ns, st_after.st_size
            except (OSError, AttributeError, ValueError):
                mtime_ns, size = st.st_mtime_ns, st.st_size
    except Exception:
        with _settings_json_lock:
            _settings_json_cache.pop(resolved, None)
        return {}

    if not isinstance(data, dict):
        with _settings_json_lock:
            _settings_json_cache.pop(resolved, None)
        return {}

    with _settings_json_lock:
        _settings_json_cache[resolved] = (mtime_ns, size, data)
    return data


def sync_settings_from_file():
    if SETTINGS_JSON_PATH.exists():
        try:
            with open(SETTINGS_JSON_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                _update_settings_json_cache(SETTINGS_JSON_PATH, data)
            else:
                _invalidate_settings_json_cache(SETTINGS_JSON_PATH)
            with managed_connection() as conn:
                c = conn.cursor()
                for k, v in data.items():
                    if v is not None and str(v) != "":
                        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, str(v)))
                conn.commit()
        except Exception as e:
            _invalidate_settings_json_cache(SETTINGS_JSON_PATH)
            print(f"Erro ao ler settings.json: {e}")


def save_setting(key: str, value: str):
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, value))
        conn.commit()

        c.execute("SELECT key, value FROM settings")
        rows = c.fetchall()
        all_settings = {r["key"]: r["value"] for r in rows}

    try:
        with open(SETTINGS_JSON_PATH, "w", encoding="utf-8") as f:
            json.dump(all_settings, f, indent=4, ensure_ascii=False)
        _update_settings_json_cache(SETTINGS_JSON_PATH, all_settings)
    except Exception as e:
        _invalidate_settings_json_cache(SETTINGS_JSON_PATH)
        print(f"Erro ao salvar settings.json: {e}")


def get_settings(
    keys: Iterable[str],
    defaults: Mapping[str, str] | None = None,
    conn: sqlite3.Connection | None = None,
) -> dict[str, str]:
    unique_keys = list(dict.fromkeys(keys))
    if not unique_keys:
        return {}

    owns_conn = conn is None
    active_conn = get_connection() if owns_conn else conn
    assert active_conn is not None
    try:
        placeholders = ",".join("?" for _ in unique_keys)
        rows = active_conn.execute(
            f"SELECT key, value FROM settings WHERE key IN ({placeholders})",
            unique_keys,
        ).fetchall()
    finally:
        if owns_conn:
            active_conn.close()

    db_values = {r["key"]: r["value"] for r in rows}
    json_data: dict[str, Any] | None = None
    result: dict[str, str] = {}

    for key in unique_keys:
        db_val = db_values.get(key)
        if db_val:
            result[key] = db_val
            continue

        if json_data is None:
            json_data = _load_settings_json_cached()
        if key in json_data and json_data[key]:
            result[key] = json_data[key]
            continue

        env_name = _SETTING_ENV_MAP.get(key)
        if env_name:
            env_val = (os.getenv(env_name) or "").strip()
            if env_val:
                result[key] = env_val
                continue

        result[key] = defaults.get(key, "") if defaults is not None else ""

    return result


def get_setting(key: str, default: str = "") -> str:
    return get_settings((key,), defaults={key: default})[key]


def reset_interrupted_tasks(conn: sqlite3.Connection | None = None):
    """
    Chamado SOMENTE no boot do servidor para limpar jobs que ficaram órfãos
    quando o terminal foi fechado.
    Se o vídeo já tiver transcrição salva em video_data (checkpoint pré-IA),
    restaura como 'completed' para nunca perder o trabalho do Whisper/SpeechBrain!
    """
    owns_conn = conn is None
    active_conn = get_connection() if owns_conn else conn
    assert active_conn is not None
    try:
        c = active_conn.cursor()

        c.execute("SELECT id FROM videos WHERE status = 'processing'")
        proc_rows = c.fetchall()
        for pr in proc_rows:
            vid = pr["id"]
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (vid,))
            d_row = c.fetchone()
            has_segments = False
            if d_row and d_row["data_json"]:
                try:
                    parsed = json.loads(d_row["data_json"])
                    has_segments = bool(parsed.get("segments"))
                except Exception:
                    has_segments = False

            if has_segments:
                c.execute(
                    """
            UPDATE videos
            SET status = 'completed',
                progress_msg = 'Análise da IA interrompida (transcrição, vozes e .SRT preservados! Clique em Re-analisar só com IA).',
                progress_pct = 1.0
            WHERE id = ?
            """,
                    (vid,),
                )
            else:
                c.execute(
                    """
            UPDATE videos
            SET status = 'unprocessed',
                progress_msg = 'Processamento anterior interrompido (checkpoint em disco preservado). Clique em Processar para retomar.',
                progress_pct = 0.0
            WHERE id = ?
            """,
                    (vid,),
                )

        now = now_str()
        now_epoch = time.time()
        c.execute("SELECT id, started_ts, log_file FROM job_history WHERE status = 'running'")
        orphan_jobs = c.fetchall()
        for j in orphan_jobs:
            elapsed = round(max(0.0, now_epoch - (j["started_ts"] or now_epoch)), 1)
            c.execute(
                """
        UPDATE job_history
        SET status = 'interrupted',
            finished_at = ?,
            elapsed_sec = ?,
            error_detail = 'Servidor foi fechado durante a execução.'
        WHERE id = ?
        """,
                (now, elapsed, j["id"]),
            )
            if j["log_file"]:
                try:
                    with open(j["log_file"], "a", encoding="utf-8") as lf:
                        lf.write(f"\n[{now}] [SISTEMA] ⚠️ Execução interrompida porque o servidor foi fechado.\n")
                except Exception:
                    pass

        active_conn.commit()
    finally:
        if owns_conn:
            active_conn.close()


def has_video_data(video_id: int) -> bool:
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            "SELECT 1 FROM video_data WHERE video_id = ? AND data_json IS NOT NULL AND data_json != ''",
            (video_id,),
        )
        row = c.fetchone()
    return row is not None


def reset_video_status(video_id: int, msg: str = "", restore_completed: bool = False):
    with managed_connection() as conn:
        c = conn.cursor()
        if restore_completed:
            c.execute(
                """
        UPDATE videos
        SET status = 'completed',
            progress_msg = ?,
            progress_pct = 1.0
        WHERE id = ?
        """,
                (msg or "Concluído!", video_id),
            )
        else:
            c.execute(
                """
        UPDATE videos
        SET status = 'unprocessed',
            progress_msg = ?,
            progress_pct = 0.0
        WHERE id = ?
        """,
                (msg, video_id),
            )
        conn.commit()


def _is_temp_mkv_file(filename: str) -> bool:
    """Identifica arquivos de vídeo temporários (.*_tmp.<ext>) gerados por remux ou normalização."""
    from app.config import is_temp_video_filename

    return is_temp_video_filename(filename)


def sync_obs_videos(obs_dir: Path, min_stable_age_sec: float = 60.0) -> list[dict[str, Any]]:
    """
    Sincroniza a pasta de gravações OBS configurada sem NUNCA resetar vídeos em processamento:
    - Varre recursivamente subpastas em busca de arquivos suportados (SUPPORTED_VIDEO_EXTENSIONS).
    - Armazena caminhos POSIX relativos normalizados em `filename` (compatível com linhas na raiz).
    - Marca arquivos ausentes como is_missing=1 (remoção suave, preservando análises/transcrições).
    - Reassocia arquivos renomeados fora do app pelo par (tamanho + mtime).
    - Ignora arquivos recém-modificados (< min_stable_age_sec) para evitar processar gravações ativas do OBS,
      retornando-os na lista `stabilizing` com os segundos restantes até estabilizar.
    - Ignora arquivos/pastas ocultas e temporários gerados por normalização/remux.
    - Atualiza size_gb, file_size_bytes e mtime de arquivos já cadastrados.
    """
    if not obs_dir.exists():
        print(f"[AVISO] Diretório OBS indisponível ({obs_dir}); sincronização ignorada para proteger o banco.")
        return []

    import math
    from app.config import iter_supported_video_files

    with managed_connection() as conn:
        c = conn.cursor()

        current_files = iter_supported_video_files(obs_dir)
        current_filenames: dict[str, Path] = {}
        for f in current_files:
            try:
                rel_key = f.relative_to(obs_dir).as_posix()
            except ValueError:
                continue
            current_filenames[rel_key] = f
        now_epoch = time.time()
        stabilizing: list[dict[str, Any]] = []

        # 1. Carga única das colunas necessárias para diff e reassociação em memória
        c.execute("""
        SELECT id,
               filename,
               file_path,
               size_gb,
               COALESCE(file_size_bytes, 0) AS file_size_bytes,
               mtime,
               status,
               COALESCE(srt_path, '') AS srt_path,
               COALESCE(is_missing, 0) AS is_missing
        FROM videos
        ORDER BY id ASC
        """)
        existing_rows = c.fetchall()

        by_filename: dict[str, sqlite3.Row] = {}
        newly_missing_ids: set[int] = set()
        missing_by_bytes: dict[int, list[sqlite3.Row]] = {}
        missing_legacy: list[sqlite3.Row] = []

        for row in existing_rows:
            filename = row["filename"]
            by_filename[filename] = row
            if filename not in current_filenames:
                is_missing = int(row["is_missing"] or 0)
                is_processing = row["status"] == "processing"
                if not is_processing and not is_missing:
                    newly_missing_ids.add(int(row["id"]))
                if is_missing or not is_processing:
                    cand_bytes = int(row["file_size_bytes"] or 0)
                    if cand_bytes > 0:
                        missing_by_bytes.setdefault(cand_bytes, []).append(row)
                    else:
                        missing_legacy.append(row)

        updates_existing: list[tuple[str, float, int, float, str, int]] = []
        updates_renamed: list[tuple[str, str, float, int, float, str, str, int]] = []
        renamed_logs: list[tuple[int, str]] = []
        inserts_new: list[tuple[str, str, float, int, float, str]] = []

        # 2. Comparar existentes, reassociar renomeados em memória ou enfileirar novos arquivos estáveis
        for name, fpath in current_filenames.items():
            try:
                stat = fpath.stat()
                size_bytes = int(stat.st_size)
                size_gb = round(size_bytes / (1024**3), 2)
                mtime = float(stat.st_mtime)
            except OSError:
                continue

            fpath_str = str(fpath)
            srt_candidate = fpath.with_suffix(".srt")
            srt_str = str(srt_candidate) if srt_candidate.exists() else ""

            exists = by_filename.get(name)
            if exists is not None:
                existing_srt = str(exists["srt_path"] or "")
                eff_srt = existing_srt or srt_str
                if (
                    exists["file_path"] != fpath_str
                    or exists["size_gb"] != size_gb
                    or int(exists["file_size_bytes"] or 0) != size_bytes
                    or exists["mtime"] != mtime
                    or int(exists["is_missing"] or 0) != 0
                    or existing_srt != eff_srt
                ):
                    updates_existing.append((fpath_str, size_gb, size_bytes, mtime, eff_srt, int(exists["id"])))
                continue

            # Ignorar arquivos modificados recentemente (ex.: OBS ainda gravando ou cópia em andamento)
            if min_stable_age_sec > 0 and (now_epoch - mtime) < min_stable_age_sec:
                age_sec = max(0.0, now_epoch - mtime)
                remaining_sec = max(1, int(math.ceil(min_stable_age_sec - age_sec)))
                stabilizing.append(
                    {"filename": name, "size_gb": size_gb, "remaining_sec": remaining_sec, "mtime": mtime}
                )
                continue

            # Tentar reassociar com um candidato ausente em memória (menor id vence em caso de empate)
            exact_pool = missing_by_bytes.get(size_bytes) if size_bytes > 0 else None
            exact_match: tuple[int, int] | None = None
            if exact_pool:
                for idx, cand in enumerate(exact_pool):
                    cand_mtime = float(cand["mtime"] or 0.0)
                    if abs(cand_mtime - mtime) <= 2.0:
                        exact_match = (int(cand["id"]), idx)
                        break

            legacy_match: tuple[int, int] | None = None
            for idx, cand in enumerate(missing_legacy):
                cand_mtime = float(cand["mtime"] or 0.0)
                if abs(cand_mtime - mtime) <= 2.0 and abs(float(cand["size_gb"] or 0.0) - size_gb) <= 0.01:
                    legacy_match = (int(cand["id"]), idx)
                    break

            matched_id: int | None = None
            if exact_match is not None and (legacy_match is None or exact_match[0] < legacy_match[0]):
                matched_id, exact_idx = exact_match
                assert exact_pool is not None
                exact_pool.pop(exact_idx)
                if not exact_pool:
                    del missing_by_bytes[size_bytes]
            elif legacy_match is not None:
                matched_id, legacy_idx = legacy_match
                missing_legacy.pop(legacy_idx)

            if matched_id is not None:
                newly_missing_ids.discard(matched_id)
                updates_renamed.append((name, fpath_str, size_gb, size_bytes, mtime, srt_str, srt_str, matched_id))
                renamed_logs.append((matched_id, name))
            else:
                inserts_new.append((name, fpath_str, size_gb, size_bytes, mtime, srt_str))

        # 3. Executar gravações em lote na transação única
        if newly_missing_ids:
            missing_id_list = sorted(newly_missing_ids)
            chunk_size = 500
            for start in range(0, len(missing_id_list), chunk_size):
                chunk = missing_id_list[start : start + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                c.execute(f"UPDATE videos SET is_missing = 1 WHERE id IN ({placeholders})", chunk)

        if updates_existing:
            c.executemany(
                """
                UPDATE videos
                SET file_path = ?,
                    size_gb = ?,
                    file_size_bytes = ?,
                    mtime = ?,
                    is_missing = 0,
                    srt_path = ?
                WHERE id = ?
                """,
                updates_existing,
            )

        if updates_renamed:
            c.executemany(
                """
                UPDATE videos
                SET filename = ?,
                    file_path = ?,
                    size_gb = ?,
                    file_size_bytes = ?,
                    mtime = ?,
                    is_missing = 0,
                    srt_path = CASE WHEN ? != '' THEN ? ELSE srt_path END
                WHERE id = ?
                """,
                updates_renamed,
            )
            for matched_id, renamed_name in renamed_logs:
                print(f"[SYNC] Arquivo renomeado externamente reassociado ao Vídeo #{matched_id}: {renamed_name}")

        if inserts_new:
            c.executemany(
                """
                INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, srt_path, is_missing)
                VALUES (?, ?, ?, ?, 0.0, ?, 'unprocessed', ?, 0)
                """,
                inserts_new,
            )

        conn.commit()

    stabilizing.sort(key=lambda item: (item["remaining_sec"], item["filename"]))
    return stabilizing


def record_game_history(game_name: str, default_context: str | None = None, increment: bool = True):
    clean = " ".join(str(game_name or "").strip().split())
    if not clean or clean.lower() in ("gameplay", "videogame", "desconhecido"):
        return
    with managed_connection() as conn:
        c = conn.cursor()
        # Verificar existência sem diferenciar maiúsculas/minúsculas para evitar duplicatas ("far cry 4" vs "Far Cry 4")
        c.execute("SELECT name, use_count, default_context FROM game_history WHERE LOWER(name) = LOWER(?)", (clean,))
        row = c.fetchone()
        now = now_str()
        if row:
            canonical = row["name"]
            new_count = int(row["use_count"] or 0) + (1 if increment else 0)
            new_ctx = default_context.strip() if default_context is not None else (row["default_context"] or "")
            c.execute(
                "UPDATE game_history SET use_count = ?, last_used_at = ?, default_context = ? WHERE name = ?",
                (new_count, now, new_ctx, canonical),
            )
        else:
            ctx_val = (default_context or "").strip()
            c.execute(
                "INSERT INTO game_history (name, use_count, last_used_at, default_context) VALUES (?, 1, ?, ?)",
                (clean, now, ctx_val),
            )
        conn.commit()


def get_game_history(limit: int = 30) -> list[dict[str, Any]]:
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            """
    SELECT name, use_count, last_used_at, default_context
    FROM game_history
    ORDER BY last_used_at DESC, use_count DESC, LOWER(name) ASC
    LIMIT ?
    """,
            (limit,),
        )
        rows = [dict(r) for r in c.fetchall()]
    return rows


def delete_game_from_history(game_name: str) -> bool:
    clean = str(game_name or "").strip()
    if not clean:
        return False
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("DELETE FROM game_history WHERE LOWER(name) = LOWER(?)", (clean,))
        deleted = c.rowcount > 0
        conn.commit()
    return deleted


def update_video_game_and_context(
    video_id: int, game_name: str | None = None, session_context: str | None = None, save_default_context: bool = False
):
    clean_game = " ".join(str(game_name or "").strip().split()) if game_name is not None else None
    clean_ctx = str(session_context or "").strip() if session_context is not None else None

    with managed_connection() as conn:
        c = conn.cursor()
        if clean_game is not None and clean_ctx is not None:
            c.execute(
                "UPDATE videos SET game_name = ?, session_context = ? WHERE id = ?", (clean_game, clean_ctx, video_id)
            )
        elif clean_game is not None:
            c.execute("UPDATE videos SET game_name = ? WHERE id = ?", (clean_game, video_id))
        elif clean_ctx is not None:
            c.execute("UPDATE videos SET session_context = ? WHERE id = ?", (clean_ctx, video_id))
        conn.commit()

    if clean_game:
        record_game_history(
            clean_game,
            default_context=clean_ctx if (save_default_context and clean_ctx is not None) else None,
            increment=True,
        )


def update_video_paths_after_rename(
    video_id: int,
    new_filename: str,
    new_file_path: str,
    new_srt_path: str | None,
    chosen_title: str = "",
    game_name: str | None = None,
):
    clean_game = " ".join(str(game_name or "").strip().split()) if game_name else ""
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            """
    UPDATE videos
    SET filename = ?,
        file_path = ?,
        srt_path = COALESCE(?, srt_path),
        chosen_title = ?,
        game_name = COALESCE(NULLIF(?, ''), game_name)
    WHERE id = ?
    """,
            (new_filename, new_file_path, new_srt_path, chosen_title, clean_game, video_id),
        )
        conn.commit()
    if clean_game:
        record_game_history(clean_game, increment=True)


def get_all_videos(include_missing: bool = False) -> list[dict[str, Any]]:
    with managed_connection() as conn:
        c = conn.cursor()
        if include_missing:
            c.execute("SELECT * FROM videos ORDER BY mtime DESC")
        else:
            c.execute("SELECT * FROM videos WHERE COALESCE(is_missing, 0) = 0 ORDER BY mtime DESC")
        rows = [dict(r) for r in c.fetchall()]
    return rows


def get_video_by_id(video_id: int, include_data: bool = True) -> dict[str, Any] | None:
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM videos WHERE id = ?", (video_id,))
        row = c.fetchone()
        if not row:
            return None
        res = dict(row)

        if include_data:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            d_row = c.fetchone()
            res["data"] = json.loads(d_row["data_json"]) if d_row and d_row["data_json"] else {}
        else:
            res["data"] = None

        # Incluir resumo do último job desse vídeo
        c.execute(
            """
    SELECT id, status, engine, model, pid, started_at, started_ts, finished_at, elapsed_sec, eta_sec, last_step, error_detail
    FROM job_history
    WHERE video_id = ?
    ORDER BY id DESC LIMIT 1
    """,
            (video_id,),
        )
        j_row = c.fetchone()
        if j_row:
            jd = dict(j_row)
            if jd["status"] == "running" and jd.get("started_ts"):
                jd["elapsed_sec"] = round(max(0.0, time.time() - jd["started_ts"]), 1)
            res["latest_job"] = jd
        else:
            res["latest_job"] = None

    return res


_ALLOWED_VIDEO_DATA_FIELDS = frozenset(
    {
        "chapters",
        "highlights",
        "thumbnails",
        "raw_transcript_prompt",
        "speaker_samples",
        "segments",
        "youtube_overrides",
    }
)


def get_video_data_fields(video_id: int, fields: Sequence[str]) -> dict[str, Any] | None:
    """Consulta metadados básicos do vídeo e apenas os subcampos pedidos de `video_data.data_json`.

    Usa `json_extract` e `json_type` no SQLite para evitar desserializar arrays grandes
    (como `segments` e `hype_scores`) e omite a consulta desnecessária a `job_history`.
    Recorre ao `json.loads` completo se o SQLite levantar `sqlite3.OperationalError`
    (ex.: ambiente sem extensão JSON1 ou JSON malformado).
    """
    if isinstance(fields, str):
        raise ValueError("`fields` deve ser uma sequência de nomes de campos, não uma string.")

    requested: list[str] = []
    seen: set[str] = set()
    for field in fields:
        if not isinstance(field, str) or field not in _ALLOWED_VIDEO_DATA_FIELDS:
            raise ValueError(f"Campo não permitido em video_data: {field!r}")
        if field not in seen:
            seen.add(field)
            requested.append(field)

    select_parts = [
        "v.id",
        "v.filename",
        "v.file_path",
        "v.srt_path",
        "v.duration_sec",
        "v.mtime",
        """CASE
                    WHEN vd.data_json IS NOT NULL
                         AND TRIM(vd.data_json) != ''
                         AND json_type(vd.data_json) = 'object'
                    THEN EXISTS (SELECT 1 FROM json_each(vd.data_json))
                    ELSE 0
                END AS has_data""",
    ]
    for field in requested:
        select_parts.append(f"json_type(vd.data_json, '$.{field}') AS {field}__type")
        select_parts.append(f"json_extract(vd.data_json, '$.{field}') AS {field}__val")

    sql = f"""
            SELECT
                {", ".join(select_parts)}
            FROM videos v
            LEFT JOIN video_data vd ON vd.video_id = v.id
            WHERE v.id = ?
            """

    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(sql, (video_id,))
            row = c.fetchone()
            if not row:
                return None

            data: dict[str, Any] = {}
            for field in requested:
                field_type = row[f"{field}__type"]
                if field_type is None:
                    continue
                raw_val = row[f"{field}__val"]
                if field_type == "null":
                    data[field] = None
                elif field_type == "true":
                    data[field] = True
                elif field_type == "false":
                    data[field] = False
                elif field_type in ("array", "object"):
                    if isinstance(raw_val, str):
                        data[field] = json.loads(raw_val)
                    else:
                        data[field] = raw_val
                else:
                    data[field] = raw_val

            return {
                "id": row["id"],
                "filename": row["filename"],
                "file_path": row["file_path"],
                "srt_path": row["srt_path"],
                "duration_sec": row["duration_sec"],
                "mtime": row["mtime"],
                "has_data": bool(row["has_data"]),
                "data": data,
            }
        except sqlite3.OperationalError:
            c.execute(
                """
            SELECT v.id, v.filename, v.file_path, v.srt_path, v.duration_sec, v.mtime, vd.data_json
            FROM videos v
            LEFT JOIN video_data vd ON vd.video_id = v.id
            WHERE v.id = ?
            """,
                (video_id,),
            )
            row = c.fetchone()
            if not row:
                return None

            full_data: dict[str, Any] = {}
            raw_json = row["data_json"]
            if raw_json:
                try:
                    loaded = json.loads(raw_json)
                    if isinstance(loaded, dict):
                        full_data = loaded
                except (ValueError, TypeError):
                    full_data = {}

            data = {field: full_data[field] for field in requested if field in full_data}
            return {
                "id": row["id"],
                "filename": row["filename"],
                "file_path": row["file_path"],
                "srt_path": row["srt_path"],
                "duration_sec": row["duration_sec"],
                "mtime": row["mtime"],
                "has_data": bool(full_data),
                "data": data,
            }
    finally:
        conn.close()


_VALIDATION_METADATA_KEYS = (
    "video_info",
    "main_game",
    "youtube_description",
    "session_summary",
    "youtube_tags_csv",
    "chapters",
    "youtube_overrides",
)


def get_video_validation_metadata(video_id: int) -> dict[str, Any] | None:
    """Consulta apenas os metadados necessários para validação do YouTube.

    Usa `json_extract` no SQLite para evitar desserializar arrays grandes de transcrição
    e omite a consulta a `job_history`. Recorre ao `json.loads` completo se `json_extract`
    levantar `sqlite3.OperationalError` (ex.: SQLite sem JSON1 ou JSON malformado).
    """
    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            SELECT
                v.id,
                v.file_path,
                vd.video_id IS NOT NULL AS has_video_data,
                CASE
                    WHEN vd.data_json IS NOT NULL
                         AND TRIM(vd.data_json) != ''
                         AND json_type(vd.data_json) = 'object'
                    THEN EXISTS (SELECT 1 FROM json_each(vd.data_json))
                    ELSE 0
                END AS has_data,
                json_extract(vd.data_json, '$.video_info') AS video_info_json,
                json_extract(vd.data_json, '$.main_game') AS main_game,
                json_extract(vd.data_json, '$.youtube_description') AS youtube_description,
                json_extract(vd.data_json, '$.session_summary') AS session_summary,
                json_extract(vd.data_json, '$.youtube_tags_csv') AS youtube_tags_csv,
                json_extract(vd.data_json, '$.chapters') AS chapters_json,
                json_extract(vd.data_json, '$.youtube_overrides') AS youtube_overrides_json
            FROM videos v
            LEFT JOIN video_data vd ON vd.video_id = v.id
            WHERE v.id = ?
            """,
                (video_id,),
            )
            row = c.fetchone()
            if not row:
                return None

            ai_data: dict[str, Any] = {}
            if row["video_info_json"] is not None:
                try:
                    parsed_info = (
                        json.loads(row["video_info_json"])
                        if isinstance(row["video_info_json"], str)
                        else row["video_info_json"]
                    )
                    if isinstance(parsed_info, dict):
                        ai_data["video_info"] = parsed_info
                except (ValueError, TypeError):
                    pass

            for key in ("main_game", "youtube_description", "session_summary", "youtube_tags_csv"):
                if row[key] is not None:
                    ai_data[key] = row[key]

            if row["chapters_json"] is not None:
                try:
                    parsed_chapters = (
                        json.loads(row["chapters_json"])
                        if isinstance(row["chapters_json"], str)
                        else row["chapters_json"]
                    )
                    if isinstance(parsed_chapters, list):
                        ai_data["chapters"] = parsed_chapters
                except (ValueError, TypeError):
                    pass

            if row["youtube_overrides_json"] is not None:
                try:
                    parsed_overrides = (
                        json.loads(row["youtube_overrides_json"])
                        if isinstance(row["youtube_overrides_json"], str)
                        else row["youtube_overrides_json"]
                    )
                    if isinstance(parsed_overrides, dict):
                        ai_data["youtube_overrides"] = parsed_overrides
                except (ValueError, TypeError):
                    pass

            return {
                "id": row["id"],
                "file_path": row["file_path"],
                "has_video_data": bool(row["has_video_data"]),
                "has_data": bool(row["has_data"]),
                "data": ai_data,
            }
        except sqlite3.OperationalError:
            c.execute(
                """
            SELECT v.id, v.file_path, vd.video_id IS NOT NULL AS has_video_data, vd.data_json
            FROM videos v
            LEFT JOIN video_data vd ON vd.video_id = v.id
            WHERE v.id = ?
            """,
                (video_id,),
            )
            row = c.fetchone()
            if not row:
                return None

            full_data: dict[str, Any] = {}
            raw_json = row["data_json"]
            if raw_json:
                try:
                    loaded = json.loads(raw_json)
                    if isinstance(loaded, dict):
                        full_data = loaded
                except (ValueError, TypeError):
                    full_data = {}

            ai_data = {
                k: full_data[k] for k in _VALIDATION_METADATA_KEYS if k in full_data and full_data[k] is not None
            }
            return {
                "id": row["id"],
                "file_path": row["file_path"],
                "has_video_data": bool(row["has_video_data"]),
                "has_data": bool(full_data),
                "data": ai_data,
            }
    finally:
        conn.close()


def update_video_info(video_id: int, video_info: dict[str, Any]) -> bool:
    """Persiste `video_info` em `video_data.data_json` via `json_set` sem reescrever transcrições em Python."""
    if not video_info:
        return False

    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            UPDATE video_data
            SET data_json = json_set(data_json, '$.video_info', json(?))
            WHERE video_id = ?
              AND data_json IS NOT NULL
              AND TRIM(data_json) != ''
            """,
                (json.dumps(video_info, ensure_ascii=False), video_id),
            )
            updated = c.rowcount > 0
            if updated:
                conn.commit()
            return updated
        except sqlite3.OperationalError:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            row = c.fetchone()
            if not row or not row["data_json"]:
                return False
            try:
                loaded = json.loads(row["data_json"])
            except (ValueError, TypeError):
                return False
            if not isinstance(loaded, dict):
                return False
            loaded["video_info"] = dict(video_info)
            c.execute(
                "UPDATE video_data SET data_json = ? WHERE video_id = ?",
                (json.dumps(loaded, ensure_ascii=False), video_id),
            )
            conn.commit()
            return c.rowcount > 0
    finally:
        conn.close()


def update_video_youtube_overrides(video_id: int, overrides: dict[str, Any]) -> bool:
    """Persiste `youtube_overrides` em `video_data.data_json` preservando os campos originais da IA."""
    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            UPDATE video_data
            SET data_json = json_set(data_json, '$.youtube_overrides', json(?))
            WHERE video_id = ?
              AND data_json IS NOT NULL
              AND TRIM(data_json) != ''
            """,
                (json.dumps(overrides, ensure_ascii=False), video_id),
            )
            updated = c.rowcount > 0
            if updated:
                conn.commit()
            return updated
        except sqlite3.OperationalError:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            row = c.fetchone()
            if not row or not row["data_json"]:
                return False
            try:
                loaded = json.loads(row["data_json"])
            except (ValueError, TypeError):
                return False
            if not isinstance(loaded, dict):
                return False
            loaded["youtube_overrides"] = dict(overrides)
            c.execute(
                "UPDATE video_data SET data_json = ? WHERE video_id = ?",
                (json.dumps(loaded, ensure_ascii=False), video_id),
            )
            conn.commit()
            return c.rowcount > 0
    finally:
        conn.close()


def clear_video_youtube_overrides(video_id: int) -> bool:
    """Remove a chave `youtube_overrides` de `video_data.data_json`, restaurando os dados originais da IA."""
    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            UPDATE video_data
            SET data_json = json_remove(data_json, '$.youtube_overrides')
            WHERE video_id = ?
              AND data_json IS NOT NULL
              AND TRIM(data_json) != ''
            """,
                (video_id,),
            )
            updated = c.rowcount > 0
            if updated:
                conn.commit()
            return updated
        except sqlite3.OperationalError:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            row = c.fetchone()
            if not row or not row["data_json"]:
                return False
            try:
                loaded = json.loads(row["data_json"])
            except (ValueError, TypeError):
                return False
            if not isinstance(loaded, dict):
                return False
            loaded.pop("youtube_overrides", None)
            c.execute(
                "UPDATE video_data SET data_json = ? WHERE video_id = ?",
                (json.dumps(loaded, ensure_ascii=False), video_id),
            )
            conn.commit()
            return c.rowcount > 0
    finally:
        conn.close()


_DESCRIPTION_METADATA_KEYS = (
    "main_game",
    "other_games",
    "session_summary",
    "chapters",
    "topics",
    "highlights",
    "speaker_mapping",
    "video_info",
)


def get_video_transcript_edit_data(video_id: int) -> dict[str, Any] | None:
    """Consulta leve para edição/desfazer de fala sem `job_history`, `raw_transcript_prompt` ou `hype_scores`."""
    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            SELECT
                v.id,
                v.filename,
                v.file_path,
                v.srt_path,
                v.game_name,
                CASE
                    WHEN vd.data_json IS NOT NULL
                         AND TRIM(vd.data_json) != ''
                         AND json_type(vd.data_json) = 'object'
                    THEN EXISTS (SELECT 1 FROM json_each(vd.data_json))
                    ELSE 0
                END AS has_data,
                json_extract(vd.data_json, '$.segments') AS segments_json,
                json_extract(vd.data_json, '$.youtube_description') AS youtube_description
            FROM videos v
            LEFT JOIN video_data vd ON vd.video_id = v.id
            WHERE v.id = ?
            """,
                (video_id,),
            )
            row = c.fetchone()
            if not row:
                return None

            data: dict[str, Any] = {}
            if row["segments_json"] is not None:
                try:
                    parsed_segments = (
                        json.loads(row["segments_json"])
                        if isinstance(row["segments_json"], str)
                        else row["segments_json"]
                    )
                    if isinstance(parsed_segments, list):
                        data["segments"] = parsed_segments
                except (ValueError, TypeError):
                    pass
            if row["youtube_description"] is not None:
                data["youtube_description"] = row["youtube_description"]

            return {
                "id": row["id"],
                "filename": row["filename"],
                "file_path": row["file_path"],
                "srt_path": row["srt_path"],
                "game_name": row["game_name"],
                "has_data": bool(row["has_data"]),
                "data": data,
            }
        except sqlite3.OperationalError:
            c.execute(
                """
            SELECT v.id, v.filename, v.file_path, v.srt_path, v.game_name, vd.data_json
            FROM videos v
            LEFT JOIN video_data vd ON vd.video_id = v.id
            WHERE v.id = ?
            """,
                (video_id,),
            )
            row = c.fetchone()
            if not row:
                return None

            full_data: dict[str, Any] = {}
            raw_json = row["data_json"]
            if raw_json:
                try:
                    loaded = json.loads(raw_json)
                    if isinstance(loaded, dict):
                        full_data = loaded
                except (ValueError, TypeError):
                    full_data = {}

            data = {}
            if "segments" in full_data:
                data["segments"] = full_data["segments"]
            if "youtube_description" in full_data:
                data["youtube_description"] = full_data["youtube_description"]
            return {
                "id": row["id"],
                "filename": row["filename"],
                "file_path": row["file_path"],
                "srt_path": row["srt_path"],
                "game_name": row["game_name"],
                "has_data": bool(full_data),
                "data": data,
            }
    finally:
        conn.close()


def get_video_description_metadata(video_id: int) -> dict[str, Any] | None:
    """Extrai apenas os campos necessários para montar `youtube_description` sem `segments` ou `raw_transcript_prompt`."""
    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            SELECT
                json_extract(vd.data_json, '$.main_game') AS main_game,
                json_extract(vd.data_json, '$.other_games') AS other_games_json,
                json_extract(vd.data_json, '$.session_summary') AS session_summary,
                json_extract(vd.data_json, '$.chapters') AS chapters_json,
                json_extract(vd.data_json, '$.topics') AS topics_json,
                json_extract(vd.data_json, '$.highlights') AS highlights_json,
                json_extract(vd.data_json, '$.speaker_mapping') AS speaker_mapping_json,
                json_extract(vd.data_json, '$.video_info') AS video_info_json
            FROM video_data vd
            WHERE vd.video_id = ?
            """,
                (video_id,),
            )
            row = c.fetchone()
            if not row:
                return None

            meta: dict[str, Any] = {}
            for key in ("main_game", "session_summary"):
                if row[key] is not None:
                    meta[key] = row[key]
            for key, col in (
                ("other_games", "other_games_json"),
                ("chapters", "chapters_json"),
                ("topics", "topics_json"),
                ("highlights", "highlights_json"),
                ("speaker_mapping", "speaker_mapping_json"),
                ("video_info", "video_info_json"),
            ):
                raw_val = row[col]
                if raw_val is not None:
                    try:
                        meta[key] = json.loads(raw_val) if isinstance(raw_val, str) else raw_val
                    except (ValueError, TypeError):
                        pass
            return meta
        except sqlite3.OperationalError:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            row = c.fetchone()
            if not row or not row["data_json"]:
                return None
            try:
                loaded = json.loads(row["data_json"])
            except (ValueError, TypeError):
                return None
            if not isinstance(loaded, dict):
                return None
            return {k: loaded[k] for k in _DESCRIPTION_METADATA_KEYS if k in loaded and loaded[k] is not None}
    finally:
        conn.close()


def update_transcript_segment(
    video_id: int,
    index: int,
    segment: dict[str, Any],
    youtube_description: str | None = None,
    srt_path: str | None = None,
) -> bool:
    """Atualiza apenas `$.segments[index]`, invalida `$.raw_transcript_prompt` e opcionalmente grava `youtube_description`."""
    if not isinstance(index, int) or isinstance(index, bool) or index < 0:
        raise ValueError(f"Índice de segmento inválido: {index!r}")

    seg_path = f"$.segments[{index}]"
    seg_json = json.dumps(segment, ensure_ascii=False)

    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            if youtube_description is not None:
                c.execute(
                    """
                UPDATE video_data
                SET data_json = json_set(
                    json_remove(data_json, '$.raw_transcript_prompt'),
                    ?,
                    json(?),
                    '$.youtube_description',
                    ?
                )
                WHERE video_id = ?
                  AND data_json IS NOT NULL
                  AND TRIM(data_json) != ''
                  AND json_type(data_json, '$.segments') = 'array'
                  AND json_array_length(data_json, '$.segments') > ?
                """,
                    (seg_path, seg_json, youtube_description, video_id, index),
                )
            else:
                c.execute(
                    """
                UPDATE video_data
                SET data_json = json_set(
                    json_remove(data_json, '$.raw_transcript_prompt'),
                    ?,
                    json(?)
                )
                WHERE video_id = ?
                  AND data_json IS NOT NULL
                  AND TRIM(data_json) != ''
                  AND json_type(data_json, '$.segments') = 'array'
                  AND json_array_length(data_json, '$.segments') > ?
                """,
                    (seg_path, seg_json, video_id, index),
                )
            updated = c.rowcount > 0
            if updated and srt_path is not None:
                c.execute("UPDATE videos SET srt_path = ? WHERE id = ?", (srt_path, video_id))
            if updated:
                conn.commit()
            return updated
        except sqlite3.OperationalError:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            row = c.fetchone()
            if not row or not row["data_json"]:
                return False
            try:
                loaded = json.loads(row["data_json"])
            except (ValueError, TypeError):
                return False
            if not isinstance(loaded, dict):
                return False
            segments = loaded.get("segments")
            if not isinstance(segments, list) or index >= len(segments):
                return False
            segments[index] = dict(segment)
            loaded.pop("raw_transcript_prompt", None)
            if youtube_description is not None:
                loaded["youtube_description"] = youtube_description
            c.execute(
                "UPDATE video_data SET data_json = ? WHERE video_id = ?",
                (json.dumps(loaded, ensure_ascii=False), video_id),
            )
            updated = c.rowcount > 0
            if updated and srt_path is not None:
                c.execute("UPDATE videos SET srt_path = ? WHERE id = ?", (srt_path, video_id))
            if updated:
                conn.commit()
            return updated
    finally:
        conn.close()


def update_transcript_segments(
    video_id: int,
    changes: dict[int, dict[str, Any]],
    youtube_description: str | None = None,
    srt_path: str | None = None,
) -> bool:
    """Grava várias falas numa única transação (substituir/desfazer em lote) e invalida `raw_transcript_prompt`."""
    conn = get_connection()
    c = conn.cursor()
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
        row = c.fetchone()
        try:
            loaded = json.loads(row["data_json"]) if row and row["data_json"] else None
        except (ValueError, TypeError):
            loaded = None
        segments = loaded.get("segments") if isinstance(loaded, dict) else None
        if (
            not isinstance(loaded, dict)
            or not isinstance(segments, list)
            or any(i < 0 or i >= len(segments) for i in changes)
        ):
            conn.rollback()
            return False
        for index, segment in changes.items():
            segments[index] = dict(segment)
        loaded.pop("raw_transcript_prompt", None)
        if youtube_description is not None:
            loaded["youtube_description"] = youtube_description
        c.execute(
            "UPDATE video_data SET data_json = ? WHERE video_id = ?",
            (json.dumps(loaded, ensure_ascii=False), video_id),
        )
        if srt_path is not None:
            c.execute("UPDATE videos SET srt_path = ? WHERE id = ?", (srt_path, video_id))
        conn.commit()
        return True
    finally:
        conn.close()


def update_raw_transcript_prompt(video_id: int, raw_prompt: str) -> bool:
    """Persiste `raw_transcript_prompt` em `video_data.data_json` via `json_set`."""
    conn = get_connection()
    c = conn.cursor()
    try:
        try:
            c.execute(
                """
            UPDATE video_data
            SET data_json = json_set(data_json, '$.raw_transcript_prompt', ?)
            WHERE video_id = ?
              AND data_json IS NOT NULL
              AND TRIM(data_json) != ''
            """,
                (raw_prompt, video_id),
            )
            updated = c.rowcount > 0
            if updated:
                conn.commit()
            return updated
        except sqlite3.OperationalError:
            c.execute("SELECT data_json FROM video_data WHERE video_id = ?", (video_id,))
            row = c.fetchone()
            if not row or not row["data_json"]:
                return False
            try:
                loaded = json.loads(row["data_json"])
            except (ValueError, TypeError):
                return False
            if not isinstance(loaded, dict):
                return False
            loaded["raw_transcript_prompt"] = raw_prompt
            c.execute(
                "UPDATE video_data SET data_json = ? WHERE video_id = ?",
                (json.dumps(loaded, ensure_ascii=False), video_id),
            )
            updated = c.rowcount > 0
            if updated:
                conn.commit()
            return updated
    finally:
        conn.close()


def update_video_progress(video_id: int, msg: str, pct: float, status: str = "processing"):
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            "UPDATE videos SET progress_msg = ?, progress_pct = ?, status = ? WHERE id = ?",
            (msg, pct, status, video_id),
        )
        conn.commit()


def set_video_audio_normalized(
    video_id: int, normalized: bool = True, size_gb: float | None = None, mtime: float | None = None
):
    val = 1 if normalized else 0
    with managed_connection() as conn:
        c = conn.cursor()
        if size_gb is not None and mtime is not None:
            c.execute(
                "UPDATE videos SET audio_normalized = ?, size_gb = ?, mtime = ? WHERE id = ?",
                (val, size_gb, mtime, video_id),
            )
        elif size_gb is not None:
            c.execute("UPDATE videos SET audio_normalized = ?, size_gb = ? WHERE id = ?", (val, size_gb, video_id))
        else:
            c.execute("UPDATE videos SET audio_normalized = ? WHERE id = ?", (val, video_id))
        conn.commit()


def save_video_transcription_checkpoint(
    video_id: int,
    game_name: str,
    duration: float,
    mosaic_path: str,
    srt_path: str,
    ai_data: dict[str, Any],
    progress_msg: str = "Transcrição e vozes salvas! Consultando IA...",
    progress_pct: float = 0.90,
):
    """
    Persiste imediatamente a transcrição, telemetria, amostras de vozes, mosaico e .SRT
    no SQLite ANTES de chamar a API da IA (mantendo status='processing').
    Assim, mesmo se a API falhar, der timeout ou o PC reiniciar, NADA se perde.
    """
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            """
    UPDATE videos SET
        progress_msg = ?,
        progress_pct = ?,
        game_name = ?,
        duration_sec = ?,
        mosaic_path = ?,
        srt_path = ?
    WHERE id = ?
    """,
            (progress_msg, progress_pct, game_name, duration, mosaic_path, srt_path, video_id),
        )

        data_str = json.dumps(ai_data, ensure_ascii=False)
        c.execute("INSERT OR REPLACE INTO video_data (video_id, data_json) VALUES (?, ?)", (video_id, data_str))
        conn.commit()

    if game_name:
        record_game_history(game_name, increment=True)
    for og in ai_data.get("other_games") or []:
        if isinstance(og, str) and og.strip():
            record_game_history(og.strip(), increment=False)


def save_video_result(
    video_id: int,
    game_name: str,
    duration: float,
    mosaic_path: str,
    srt_path: str,
    ai_data: dict[str, Any],
    status_msg: str = "Concluído!",
):
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            """
    UPDATE videos SET
        status = 'completed',
        progress_msg = ?,
        progress_pct = 1.0,
        game_name = ?,
        duration_sec = ?,
        mosaic_path = ?,
        srt_path = ?
    WHERE id = ?
    """,
            (status_msg, game_name, duration, mosaic_path, srt_path, video_id),
        )

        data_str = json.dumps(ai_data, ensure_ascii=False)
        c.execute("INSERT OR REPLACE INTO video_data (video_id, data_json) VALUES (?, ?)", (video_id, data_str))
        conn.commit()

    if game_name:
        record_game_history(game_name, increment=True)
    for og in ai_data.get("other_games") or []:
        if isinstance(og, str) and og.strip():
            record_game_history(og.strip(), increment=False)


# ==============================================================================
# HISTÓRICO DE EXECUÇÕES E LOGS (job_history)
# ==============================================================================


def create_job_record(video_id: int, filename: str, engine: str, model: str, manual_game: str = "") -> dict[str, Any]:
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    started_at = now_str()
    started_ts = time.time()

    with managed_connection() as conn:
        c = conn.cursor()
        c.execute(
            """
    INSERT INTO job_history (
        video_id, filename, engine, model, manual_game,
        status, last_step, progress_pct, started_at, started_ts
    ) VALUES (?, ?, ?, ?, ?, 'running', 'Inicializando worker...', 0.01, ?, ?)
    """,
            (video_id, filename, engine, model, manual_game, started_at, started_ts),
        )
        job_id = c.lastrowid
        log_path = LOGS_DIR / f"job_{job_id}.log"
        c.execute("UPDATE job_history SET log_file = ? WHERE id = ?", (str(log_path), job_id))
        conn.commit()

    with open(log_path, "w", encoding="utf-8") as f:
        f.write("========================================================================\n")
        f.write(f"🎬 BANIDO STUDIO AI - LOG DE EXECUÇÃO (JOB #{job_id})\n")
        f.write(f"Arquivo : {filename} (Vídeo ID #{video_id})\n")
        f.write(f"Início  : {started_at}\n")
        f.write(f"Motor IA: {engine} | Modelo: {model or 'padrão'}\n")
        if manual_game:
            f.write(f"Jogo inf: {manual_game}\n")
        f.write("========================================================================\n")

    return {"job_id": job_id, "log_file": str(log_path), "started_at": started_at}


def set_job_pid(job_id: int, pid: int):
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("UPDATE job_history SET pid = ? WHERE id = ?", (pid, job_id))
        conn.commit()


def update_job_step(job_id: int, msg: str, pct: float, eta_sec: float | None = None):
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT started_ts FROM job_history WHERE id = ?", (job_id,))
        row = c.fetchone()
        elapsed = round(max(0.0, time.time() - (row["started_ts"] if row and row["started_ts"] else time.time())), 1)
        eta_val: float | None = None
        if eta_sec is not None and math.isfinite(eta_sec) and eta_sec > 0:
            eta_val = round(float(eta_sec), 1)
        c.execute(
            """
    UPDATE job_history
    SET last_step = ?, progress_pct = ?, elapsed_sec = ?, eta_sec = ?
    WHERE id = ?
    """,
            (msg, pct, elapsed, eta_val, job_id),
        )
        conn.commit()


def finish_job_record(job_id: int, status: str, last_step: str = "", error_detail: str = ""):
    finished_at = now_str()
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT started_ts FROM job_history WHERE id = ?", (job_id,))
        row = c.fetchone()
        elapsed = round(max(0.0, time.time() - (row["started_ts"] if row and row["started_ts"] else time.time())), 1)
        c.execute(
            """
    UPDATE job_history
    SET status = ?,
        last_step = COALESCE(NULLIF(?, ''), last_step),
        progress_pct = CASE WHEN ? = 'completed' THEN 1.0 ELSE progress_pct END,
        finished_at = ?,
        elapsed_sec = ?,
        eta_sec = NULL,
        error_detail = ?
    WHERE id = ?
    """,
            (status, last_step, status, finished_at, elapsed, error_detail, job_id),
        )
        conn.commit()


def get_job_count() -> int:
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT COUNT(*) AS cnt FROM job_history")
        row = c.fetchone()
    return int(row["cnt"]) if row else 0


def get_job_history(limit: int = 50, video_id: int | None = None) -> list[dict[str, Any]]:
    with managed_connection() as conn:
        c = conn.cursor()
        if video_id is not None:
            c.execute("SELECT * FROM job_history WHERE video_id = ? ORDER BY id DESC LIMIT ?", (video_id, limit))
        else:
            c.execute("SELECT * FROM job_history ORDER BY id DESC LIMIT ?", (limit,))
        rows = [dict(r) for r in c.fetchall()]

    now_epoch = time.time()
    for r in rows:
        if r["status"] == "running" and r.get("started_ts"):
            r["elapsed_sec"] = round(max(0.0, now_epoch - r["started_ts"]), 1)
    return rows


def get_job_by_id(job_id: int) -> dict[str, Any] | None:
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM job_history WHERE id = ?", (job_id,))
        row = c.fetchone()
    if not row:
        return None
    res = dict(row)
    if res["status"] == "running" and res.get("started_ts"):
        res["elapsed_sec"] = round(max(0.0, time.time() - res["started_ts"]), 1)
    return res


def get_latest_job_for_video(video_id: int) -> dict[str, Any] | None:
    with managed_connection() as conn:
        c = conn.cursor()
        c.execute("SELECT * FROM job_history WHERE video_id = ? ORDER BY id DESC LIMIT 1", (video_id,))
        row = c.fetchone()
    if not row:
        return None
    res = dict(row)
    if res["status"] == "running" and res.get("started_ts"):
        res["elapsed_sec"] = round(max(0.0, time.time() - res["started_ts"]), 1)
    return res
