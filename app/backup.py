"""F4: backup e restauração do banco de vozes e do banco de dados (SQLite).

Analogia: o banco de vozes é o caderno de contatos do grupo. Este módulo tira uma "cópia
do caderno" datada, guarda as últimas, e sabe devolver o caderno ao lugar sem rasgar o atual.

O que entra no .zip: `vozes_amigos/` (amostras .wav e embeddings), o SQLite (copiado pela API
de backup do próprio SQLite, que consolida o WAL) e as configurações, **sem nenhuma chave**.
Não entram: gravações .mkv, cortes e modelos (grandes e baixáveis de novo).

Restaurar nunca apaga nada: antes de trocar, cria um backup do estado atual; os arquivos
de voz do backup são copiados por cima (os que só existem no PC atual continuam lá).
"""

import json
import re
import sqlite3
import tempfile
import zipfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from app import config, friendly_errors, security
from app.database import get_setting, save_setting
from app.win_fs import safe_replace_windows

DB_NAME_IN_ZIP = "banido_studio.db"
SETTINGS_NAME_IN_ZIP = "settings.json"
VOICES_PREFIX = "vozes_amigos/"
MANIFEST = "manifest.json"
FORMAT_VERSION = 1

AUTO_PREFIX = "banido-backup-auto-"
MANUAL_PREFIX = "banido-backup-"
PRE_RESTORE_PREFIX = "banido-backup-antes-de-restaurar-"
IMPORT_PREFIX = "banido-backup-importado-"
AUTO_KEEP = 4
AUTO_EVERY = timedelta(days=7)

SECRET_WORDS = ("key", "token", "password", "secret", "webhook")
ALLOWED_VOICE_SUFFIXES = {".wav", ".npy", ".json", ".txt"}
BACKUP_DIR_SETTING = "backup_dir"
ALLOWED_RESTORE_SETTING_KEYS: frozenset[str] = frozenset(
    {
        "ai_provider",
        "google_model",
        "nvidia_model",
        "ollama_model",
    }
)
_NAME_RE = re.compile(r"^banido-backup[\w\-]*\.zip$")

PRIVACY_NOTICE = (
    "Este arquivo contém as vozes dos seus amigos. Guarde-o com cuidado e não o compartilhe em público. "
    "Chaves de API não são incluídas."
)


class BackupError(Exception):
    """Erro com mensagem pronta para mostrar ao usuário."""

    def __init__(self, message: str, *, error_info: dict[str, Any] | None = None):
        super().__init__(message)
        self.error_info = error_info


def is_secret_key(key: str) -> bool:
    k = (key or "").lower()
    return any(w in k for w in SECRET_WORDS)


# ------------------------------------------------------------------ pasta dos backups


def default_backup_dir() -> Path:
    return config.BASE_DIR / "backups"


def get_backup_dir() -> Path:
    raw = (get_setting(BACKUP_DIR_SETTING, "") or "").strip()
    folder = Path(raw).expanduser() if raw else default_backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def set_backup_dir(folder: str) -> Path:
    folder = (folder or "").strip()
    if not folder:
        save_setting(BACKUP_DIR_SETTING, "")
        return get_backup_dir()
    p = Path(folder).expanduser()
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".banido_teste_escrita"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except Exception as e:
        detail, info = friendly_errors.format_friendly_error(
            e,
            fallback_code="falha_gravacao_arquivo",
        )
        print(f"[BACKUP] Erro ao validar pasta de backup: {info['technical']}", flush=True)
        raise BackupError(detail, error_info=info) from e
    save_setting(BACKUP_DIR_SETTING, str(p))
    return p


def resolve_backup_file(name: str) -> Path:
    """Aceita só nomes simples de backups da pasta configurada (nada de caminhos)."""
    if not name or not _NAME_RE.match(name) or "/" in name or "\\" in name:
        raise BackupError("Nome de backup inválido.")
    p = get_backup_dir() / name
    if not p.is_file():
        raise BackupError("Esse backup não está mais na pasta de backups.")
    return p


# ------------------------------------------------------------------ criar


def _copy_db_without_secrets(dest: Path) -> int:
    """Copia o SQLite pela API de backup (consolida o WAL) e apaga as chaves da cópia."""
    src = sqlite3.connect(str(config.DB_PATH), timeout=30.0)
    dst = sqlite3.connect(str(dest))
    try:
        src.backup(dst)
        rows = dst.execute("SELECT key FROM settings").fetchall()
        for (k,) in rows:
            if is_secret_key(k):
                dst.execute("UPDATE settings SET value = '' WHERE key = ?", (k,))
        dst.commit()
        return int(dst.execute("SELECT COUNT(*) FROM videos").fetchone()[0])
    finally:
        dst.close()
        src.close()


def _settings_without_secrets() -> dict[str, Any]:
    try:
        data = json.loads(config.SETTINGS_JSON_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return {k: v for k, v in data.items() if not is_secret_key(k)}


def _voice_files() -> list[Path]:
    root = config.VOICE_BANK_DIR
    if not root.exists():
        return []
    return sorted(
        p
        for p in root.rglob("*")
        if p.is_file() and _safe_member(VOICES_PREFIX + p.relative_to(root).as_posix()) is not None
    )


def create_backup(prefix: str = MANUAL_PREFIX, folder: Path | None = None) -> Path:
    folder = folder or get_backup_dir()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    final = folder / f"{prefix}{stamp}.zip"
    tmp_zip = final.with_suffix(".zip.parcial")
    voices = _voice_files()
    friends = sorted({p.relative_to(config.VOICE_BANK_DIR).parts[0] for p in voices})
    with tempfile.TemporaryDirectory() as td:
        db_copy = Path(td) / DB_NAME_IN_ZIP
        videos = _copy_db_without_secrets(db_copy)
        manifest = {
            "formato": FORMAT_VERSION,
            "criado_em": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "vozes": friends,
            "arquivos_de_voz": len(voices),
            "videos_no_banco": videos,
            "aviso": PRIVACY_NOTICE,
        }
        try:
            with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=2))
                zf.write(db_copy, DB_NAME_IN_ZIP)
                zf.writestr(SETTINGS_NAME_IN_ZIP, json.dumps(_settings_without_secrets(), ensure_ascii=False, indent=2))
                for p in voices:
                    zf.write(p, VOICES_PREFIX + p.relative_to(config.VOICE_BANK_DIR).as_posix())
            safe_replace_windows(tmp_zip, final)
        finally:
            tmp_zip.unlink(missing_ok=True)
    return final


# ------------------------------------------------------------------ listar e verificar


def list_backups(folder: Path | None = None) -> list[dict[str, Any]]:
    folder = folder or get_backup_dir()
    out: list[dict[str, Any]] = []
    for p in folder.glob("banido-backup*.zip"):
        if not _NAME_RE.match(p.name):
            continue
        st = p.stat()
        kind = (
            "auto"
            if p.name.startswith(AUTO_PREFIX)
            else "antes_de_restaurar"
            if p.name.startswith(PRE_RESTORE_PREFIX)
            else "importado"
            if p.name.startswith(IMPORT_PREFIX)
            else "manual"
        )
        out.append(
            {
                "name": p.name,
                "kind": kind,
                "size_mb": round(st.st_size / (1024 * 1024), 2),
                "modified": datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "_mtime": st.st_mtime,
            }
        )
    out.sort(key=lambda d: d["_mtime"], reverse=True)
    for d in out:
        d.pop("_mtime")
    return out


def _safe_member(name: str) -> str | None:
    """Aceita só os arquivos que o próprio backup cria; recusa qualquer caminho suspeito."""
    if name in (MANIFEST, DB_NAME_IN_ZIP, SETTINGS_NAME_IN_ZIP):
        return name
    if not name.startswith(VOICES_PREFIX):
        return None
    parts = name[len(VOICES_PREFIX) :].split("/")
    if len(parts) < 2 or any(p in ("", ".", "..") or ":" in p or "\\" in p for p in parts):
        return None
    if Path(parts[-1]).suffix.lower() not in ALLOWED_VOICE_SUFFIXES:
        return None
    return name


MAX_ZIP_MEMBERS = 5000
MAX_MANIFEST_BYTES = 1 * 1024 * 1024
MAX_SETTINGS_BYTES = 1 * 1024 * 1024
MAX_DB_BYTES = 512 * 1024 * 1024
MAX_VOICE_FILE_BYTES = 256 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_BYTES = 2 * 1024 * 1024 * 1024
MAX_COMPRESSION_RATIO = 100.0
MIN_RATIO_CHECK_BYTES = 1 * 1024 * 1024
ZIP_READ_CHUNK_BYTES = 64 * 1024

ALLOWED_TABLE_COLUMNS: dict[str, tuple[str, ...]] = {
    "videos": (
        "id",
        "filename",
        "file_path",
        "size_gb",
        "duration_sec",
        "mtime",
        "status",
        "progress_msg",
        "progress_pct",
        "game_name",
        "session_context",
        "chosen_title",
        "mosaic_path",
        "srt_path",
        "audio_normalized",
        "is_missing",
        "file_size_bytes",
        "created_at",
    ),
    "video_data": ("video_id", "data_json"),
    "settings": ("key", "value"),
    "game_history": ("name", "use_count", "last_used_at", "default_context"),
    "job_history": (
        "id",
        "video_id",
        "filename",
        "engine",
        "model",
        "manual_game",
        "pid",
        "status",
        "last_step",
        "progress_pct",
        "started_at",
        "started_ts",
        "finished_at",
        "elapsed_sec",
        "error_detail",
        "log_file",
    ),
    "process_queue": (
        "id",
        "video_id",
        "position",
        "status",
        "engine",
        "model",
        "normalize_audio",
        "separate_tracks",
        "job_id",
        "error",
        "added_at",
        "finished_at",
    ),
}
_ACCEPTED_SCHEMA_TABLES = frozenset(ALLOWED_TABLE_COLUMNS) | {"processing_queue"}
_INTERNAL_SCHEMA_TABLES = frozenset({"sqlite_sequence"})
_ALLOWED_SCHEMA_INDEXES: dict[str, tuple[str, str]] = {
    "idx_job_history_video_id_id": (
        "job_history",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC)",
    ),
}
_VIRTUAL_TABLE_RE = re.compile(r"^\s*CREATE\s+VIRTUAL\s+TABLE\b", re.IGNORECASE)
_CREATE_TABLE_RE = re.compile(r"^\s*CREATE\s+TABLE\b", re.IGNORECASE)


def _normalize_schema_sql(sql_text: str) -> str:
    return " ".join(sql_text.split())


def _open_untrusted_db_readonly(db_path: Path) -> sqlite3.Connection:
    """Abre um SQLite enviado em modo somente leitura e desativa trusted_schema antes de qualquer consulta."""
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.execute("PRAGMA trusted_schema = OFF")
    return conn


def _validate_sqlite_schema(conn: sqlite3.Connection) -> None:
    """Inspeciona sqlite_master e recusa triggers, views, tabelas virtuais ou objetos inesperados."""
    rows = conn.execute("SELECT type, name, tbl_name, sql FROM sqlite_master").fetchall()
    seen_tables = set()
    for obj_type, name, tbl_name, sql in rows:
        kind = str(obj_type or "").lower()
        obj_name = str(name or "")
        table_name = str(tbl_name or "")
        sql_text = str(sql or "").strip()

        if kind in ("trigger", "view"):
            raise BackupError(f"O banco de dados do backup contém objeto não permitido ({kind}: {obj_name}).")
        if kind == "table":
            if obj_name in _INTERNAL_SCHEMA_TABLES:
                if _VIRTUAL_TABLE_RE.match(sql_text):
                    raise BackupError(f"O banco de dados do backup contém tabela virtual não permitida ({obj_name}).")
                continue
            if _VIRTUAL_TABLE_RE.match(sql_text):
                raise BackupError(f"O banco de dados do backup contém tabela virtual não permitida ({obj_name}).")
            if obj_name not in _ACCEPTED_SCHEMA_TABLES:
                raise BackupError(f"O banco de dados do backup contém tabela inesperada ({obj_name}).")
            if not _CREATE_TABLE_RE.match(sql_text):
                raise BackupError(f"O banco de dados do backup contém definição de tabela inválida ({obj_name}).")
            seen_tables.add(obj_name)
        elif kind == "index":
            # Permite índices automáticos criados pelo SQLite para PRIMARY KEY / UNIQUE
            # e índices explícitos presentes na allowlist com tabela e SQL exatos.
            is_autoindex = (
                table_name in _ACCEPTED_SCHEMA_TABLES and sql_text == "" and obj_name.startswith("sqlite_autoindex_")
            )
            allowed_index = _ALLOWED_SCHEMA_INDEXES.get(obj_name)
            is_allowed_explicit = (
                allowed_index is not None
                and table_name == allowed_index[0]
                and _normalize_schema_sql(sql_text) == allowed_index[1]
            )
            if not (is_autoindex or is_allowed_explicit):
                raise BackupError(f"O banco de dados do backup contém índice inesperado ({obj_name}).")
        else:
            raise BackupError(f"O banco de dados do backup contém objeto de esquema inesperado ({kind}: {obj_name}).")

    if "videos" not in seen_tables:
        raise BackupError("O banco de dados dentro do backup está incompleto (tabela videos ausente).")


def _sanitize_mosaic_path(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    val = raw.strip()
    if not val:
        return ""
    mosaics_dir = config.DATABASE_DIR / "mosaics"
    if val.startswith("/mosaics/"):
        rel = val[len("/mosaics/") :]
        if not rel or "\\" in rel:
            return ""
        resolved = security.resolve_contained_path(mosaics_dir / rel, mosaics_dir)
        if resolved is None:
            return ""
        return f"/mosaics/{resolved.relative_to(mosaics_dir.resolve()).as_posix()}"
    resolved = security.resolve_contained_path(val, mosaics_dir)
    return str(resolved) if resolved is not None else ""


def _sanitize_row_value(table: str, col: str, value: Any) -> Any:
    if table == "job_history" and col == "log_file":
        if not isinstance(value, str) or not value.strip():
            return ""
        resolved = security.resolve_contained_path(value, config.LOGS_DIR)
        return str(resolved) if resolved is not None else ""
    if table == "videos" and col in ("file_path", "srt_path"):
        if not isinstance(value, str) or not value.strip():
            return ""
        resolved = security.resolve_contained_path(value, config.OBS_RECORDINGS_DIR)
        return str(resolved) if resolved is not None else ""
    if table == "videos" and col == "mosaic_path":
        return _sanitize_mosaic_path(value)
    return value


def _extract_allowed_rows(src: sqlite3.Connection) -> dict[str, tuple[list[str], list[tuple[Any, ...]]]]:
    """Extrai somente colunas da allowlist das tabelas conhecidas, sem segredos e com caminhos sanitizados."""
    existing_tables = {str(r[0]) for r in src.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    extracted: dict[str, tuple[list[str], list[tuple[Any, ...]]]] = {}
    for table, allowed_cols in ALLOWED_TABLE_COLUMNS.items():
        if table not in existing_tables:
            continue
        src_cols = {str(r[1]) for r in src.execute(f'PRAGMA table_info("{table}")').fetchall()}
        cols = [c for c in allowed_cols if c in src_cols]
        if not cols:
            continue
        col_sql = ", ".join(f'"{c}"' for c in cols)
        raw_rows = src.execute(f'SELECT {col_sql} FROM "{table}"').fetchall()
        clean_rows: list[tuple[Any, ...]] = []
        key_idx = cols.index("key") if table == "settings" and "key" in cols else -1
        for row in raw_rows:
            if key_idx >= 0:
                raw_key = row[key_idx]
                if not isinstance(raw_key, str) or raw_key not in ALLOWED_RESTORE_SETTING_KEYS:
                    continue
            clean_rows.append(tuple(_sanitize_row_value(table, col, val) for col, val in zip(cols, row)))
        extracted[table] = (cols, clean_rows)
    return extracted


class _DecompressionBudget:
    """Rastreia o total de bytes descomprimidos ao longo de um arquivo .zip."""

    def __init__(self, max_total_bytes: int | None = None) -> None:
        self.max_total_bytes = MAX_TOTAL_UNCOMPRESSED_BYTES if max_total_bytes is None else max_total_bytes
        self.total_bytes = 0

    def consume(self, amount: int) -> None:
        self.total_bytes += amount
        if self.total_bytes > self.max_total_bytes:
            raise BackupError("O backup excede o limite total de tamanho descomprimido e foi recusado por segurança.")


def _member_size_limit(name: str) -> int:
    if name == MANIFEST:
        return MAX_MANIFEST_BYTES
    if name == SETTINGS_NAME_IN_ZIP:
        return MAX_SETTINGS_BYTES
    if name == DB_NAME_IN_ZIP:
        return MAX_DB_BYTES
    return MAX_VOICE_FILE_BYTES


def _member_too_large_error(name: str) -> BackupError:
    if name == DB_NAME_IN_ZIP:
        return BackupError("O banco de dados dentro do backup é grande demais (limite de 512 MB).")
    return BackupError(f"O arquivo '{name}' dentro do backup é grande demais e foi recusado por segurança.")


def _check_compression_ratio(uncompressed_bytes: int, compress_size: int, filename: str) -> None:
    if uncompressed_bytes < MIN_RATIO_CHECK_BYTES:
        return
    if compress_size <= 0 or (uncompressed_bytes / compress_size) > MAX_COMPRESSION_RATIO:
        raise BackupError(f"O backup tem taxa de compressão suspeita em '{filename}' e foi recusado por segurança.")


def _validate_zip_infolist(zf: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    """Valida metadados declarados do .zip antes de qualquer leitura ou descompressão."""
    infos = zf.infolist()
    if len(infos) > MAX_ZIP_MEMBERS:
        raise BackupError(
            f"O backup contém arquivos demais (limite de {MAX_ZIP_MEMBERS} entradas) e foi recusado por segurança."
        )
    seen_files: set[str] = set()
    total_declared = 0
    for info in infos:
        if info.is_dir() or info.filename.endswith("/"):
            continue
        if info.filename in seen_files:
            raise BackupError(f"O backup contém entradas duplicadas ('{info.filename}') e foi recusado por segurança.")
        seen_files.add(info.filename)
        if info.file_size < 0 or info.file_size > _member_size_limit(info.filename):
            raise _member_too_large_error(info.filename)
        total_declared += info.file_size
        if total_declared > MAX_TOTAL_UNCOMPRESSED_BYTES:
            raise BackupError("O backup excede o limite total de tamanho descomprimido e foi recusado por segurança.")
        _check_compression_ratio(info.file_size, info.compress_size, info.filename)
    return infos


def _stream_member_checked(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    max_member_bytes: int,
    budget: _DecompressionBudget,
    dest: Path | None = None,
    collect: bool = False,
) -> bytes | None:
    """Lê um membro do .zip em blocos fixos impondo limites reais de bytes e taxa de compressão."""
    if info.file_size < 0 or info.file_size > max_member_bytes:
        raise _member_too_large_error(info.filename)
    _check_compression_ratio(info.file_size, info.compress_size, info.filename)

    written = 0
    collected = bytearray() if collect else None
    dst_fh = open(dest, "wb") if dest is not None else None
    try:
        with zf.open(info, "r") as src:
            while True:
                chunk = src.read(ZIP_READ_CHUNK_BYTES)
                if not chunk:
                    break
                n = len(chunk)
                written += n
                if written > max_member_bytes:
                    raise _member_too_large_error(info.filename)
                budget.consume(n)
                _check_compression_ratio(written, info.compress_size, info.filename)
                if dst_fh is not None:
                    dst_fh.write(chunk)
                if collected is not None:
                    collected.extend(chunk)
    except (zipfile.BadZipFile, zlib.error, EOFError):
        if dst_fh is not None:
            dst_fh.close()
            dst_fh = None
        if dest is not None:
            dest.unlink(missing_ok=True)
        raise BackupError(f"O backup está corrompido (arquivo com defeito: {info.filename}).")
    except BaseException:
        if dst_fh is not None:
            dst_fh.close()
            dst_fh = None
        if dest is not None:
            dest.unlink(missing_ok=True)
        raise
    finally:
        if dst_fh is not None:
            dst_fh.close()

    return bytes(collected) if collected is not None else None


def _extract_db_checked(
    zf: zipfile.ZipFile,
    dest: Path,
    budget: _DecompressionBudget | None = None,
) -> None:
    """Extrai o SQLite do .zip validando tamanho máximo (evita estourar RAM/disco com zip bomb)."""
    db_info = zf.getinfo(DB_NAME_IN_ZIP)
    active_budget = budget if budget is not None else _DecompressionBudget()
    _stream_member_checked(zf, db_info, MAX_DB_BYTES, active_budget, dest=dest)


def verify_backup(zip_path: Path) -> dict[str, Any]:
    """Confere o .zip e o SQLite dentro dele e descreve o que a restauração vai fazer."""
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        raise BackupError("Este arquivo não é um .zip válido.")
    with zf:
        infos = _validate_zip_infolist(zf)
        names = [info.filename for info in infos]
        if MANIFEST not in names or DB_NAME_IN_ZIP not in names:
            raise BackupError("Este .zip não parece ser um backup do Banido Studio.")
        strange = [n for n in names if not n.endswith("/") and _safe_member(n) is None]
        if strange:
            raise BackupError("O backup contém arquivos inesperados e foi recusado por segurança.")

        budget = _DecompressionBudget()
        manifest_bytes: bytes | None = None
        with tempfile.TemporaryDirectory() as td:
            db_tmp = Path(td) / DB_NAME_IN_ZIP
            for info in infos:
                if info.is_dir() or info.filename.endswith("/"):
                    continue
                limit = _member_size_limit(info.filename)
                if info.filename == MANIFEST:
                    manifest_bytes = _stream_member_checked(zf, info, limit, budget, collect=True)
                elif info.filename == DB_NAME_IN_ZIP:
                    _stream_member_checked(zf, info, limit, budget, dest=db_tmp)
                else:
                    _stream_member_checked(zf, info, limit, budget)
            try:
                manifest = json.loads((manifest_bytes or b"").decode("utf-8"))
            except Exception:
                raise BackupError("O backup está sem o registro de conteúdo (manifest) legível.")
            if manifest.get("formato", 0) > FORMAT_VERSION:
                raise BackupError(
                    "Este backup foi feito por uma versão mais nova do programa. Atualize antes de restaurar."
                )
            conn = _open_untrusted_db_readonly(db_tmp)
            try:
                _validate_sqlite_schema(conn)
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise BackupError("O banco de dados dentro do backup está corrompido.")
                videos = int(conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0])
            except sqlite3.DatabaseError:
                raise BackupError("O banco de dados dentro do backup não pôde ser lido.")
            finally:
                conn.close()
        voice_names = [n for n in names if n.startswith(VOICES_PREFIX) and not n.endswith("/")]
    overwritten = [n for n in voice_names if (config.VOICE_BANK_DIR / n[len(VOICES_PREFIX) :]).exists()]
    return {
        "name": zip_path.name,
        "criado_em": manifest.get("criado_em", "desconhecida"),
        "vozes": manifest.get("vozes", []),
        "arquivos_de_voz": len(voice_names),
        "videos_no_backup": videos,
        "arquivos_de_voz_que_serao_substituidos": len(overwritten),
        "banco_sera_substituido": True,
        "aviso": "O banco de dados atual será substituído pelo do backup. Um backup do estado atual é criado antes, "
        "nenhum arquivo é apagado e suas chaves de API continuam como estão.",
    }


# ------------------------------------------------------------------ restaurar


def _copy_db_online(src_path: Path, dst_path: Path) -> None:
    """Copia um banco SQLite para outro via API online backup() sem apagar arquivos em uso."""
    src = sqlite3.connect(str(src_path), timeout=30.0)
    try:
        dst = sqlite3.connect(str(dst_path), timeout=30.0)
        try:
            dst.execute("PRAGMA busy_timeout=30000;")
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()


def _snapshot_db(dest: Path) -> None:
    """Cópia fiel do banco atual (inclui o que ainda está no WAL)."""
    dest.unlink(missing_ok=True)
    _copy_db_online(config.DB_PATH, dest)


def _current_preserved_settings() -> dict[str, str]:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30.0)
    try:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    finally:
        conn.close()
    return {k: v for k, v in rows if is_secret_key(k) or k == BACKUP_DIR_SETTING}


def _rewrite_settings_json() -> None:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30.0)
    try:
        data = dict(conn.execute("SELECT key, value FROM settings").fetchall())
    finally:
        conn.close()
    config.SETTINGS_JSON_PATH.write_text(json.dumps(data, indent=4, ensure_ascii=False), encoding="utf-8")


def _prepare_staging_db(
    staging_path: Path,
    extracted: dict[str, tuple[list[str], list[tuple[Any, ...]]]],
    preserved: dict[str, str],
) -> None:
    """Monta o banco restaurado em um arquivo temporário limpo com esquema oficial e estado pronto."""
    from app import database, queue_manager

    staging_conn = sqlite3.connect(str(staging_path), timeout=30.0)
    staging_conn.row_factory = sqlite3.Row
    try:
        database.init_db(conn=staging_conn)
        queue_manager.ensure_table(conn=staging_conn, force=True)

        for table in ALLOWED_TABLE_COLUMNS:
            if table not in extracted:
                continue
            cols, rows = extracted[table]
            if not rows:
                continue
            col_sql = ", ".join(f'"{c}"' for c in cols)
            placeholders = ", ".join("?" for _ in cols)
            staging_conn.executemany(
                f'INSERT OR REPLACE INTO "{table}" ({col_sql}) VALUES ({placeholders})',
                rows,
            )
        for k, v in preserved.items():
            staging_conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (k, v))
        staging_conn.commit()

        database.reset_interrupted_tasks(conn=staging_conn)
        queue_manager.recover_on_start(conn=staging_conn)
        queue_manager.clear_transient_state(conn=staging_conn)
    finally:
        staging_conn.close()


def _friendly_restore_error(exc: Exception, *, data_preserved: bool) -> str:
    prefix = "Não consegui restaurar o backup."
    preserved_note = " Seus dados continuam como estavam." if data_preserved else ""
    if isinstance(exc, PermissionError):
        return (
            f"{prefix} Um arquivo do banco ou das vozes está bloqueado por outro programa ou sem permissão de escrita."
            f"{preserved_note} Feche outros programas que estejam usando a pasta e tente novamente."
        )
    if isinstance(exc, sqlite3.OperationalError):
        return (
            f"{prefix} O banco de dados está ocupado, bloqueado ou o disco não permitiu a escrita."
            f"{preserved_note} Aguarde alguns instantes e tente novamente."
        )
    if isinstance(exc, OSError):
        return (
            f"{prefix} Não foi possível ler ou gravar os arquivos no disco."
            f"{preserved_note} Verifique o espaço livre e as permissões da pasta e tente novamente."
        )
    return f"{prefix}{preserved_note} Detalhe: {exc}"


def _migrate_restored_db() -> None:
    """Um backup de versão antiga não tem as colunas/tabelas novas: aplica as migrações na hora (#131).

    Também solta vídeos e itens da fila que estavam 'processando'/'running' no momento do backup
    e limpa o estado transitório da fila, já que nenhum worker está rodando agora.
    """
    from app import database, queue_manager

    database.forget_db_state()
    queue_manager.forget_db_state()
    database.init_db()
    queue_manager.ensure_table()
    database.reset_interrupted_tasks()
    queue_manager.recover_on_start()
    queue_manager.clear_transient_state()


def restore_backup(zip_path: Path) -> dict[str, Any]:
    """Verifica, guarda o estado atual e restaura. Devolve o resumo e o nome do backup de segurança."""
    from app import database, queue_manager

    info = verify_backup(zip_path)
    try:
        safety = create_backup(prefix=PRE_RESTORE_PREFIX)
        preserved = _current_preserved_settings()
    except BackupError:
        raise
    except (PermissionError, sqlite3.OperationalError, OSError) as e:
        raise BackupError(_friendly_restore_error(e, data_preserved=True)) from e

    copied = 0
    with queue_manager.pause_scheduler_for_maintenance():
        try:
            zf_ctx = zipfile.ZipFile(zip_path)
        except (PermissionError, OSError) as e:
            raise BackupError(_friendly_restore_error(e, data_preserved=True)) from e

        with zf_ctx as zf, tempfile.TemporaryDirectory() as td:
            infos = _validate_zip_infolist(zf)
            budget = _DecompressionBudget()
            db_tmp = Path(td) / DB_NAME_IN_ZIP
            _extract_db_checked(zf, db_tmp, budget=budget)
            src = _open_untrusted_db_readonly(db_tmp)
            try:
                _validate_sqlite_schema(src)
                extracted = _extract_allowed_rows(src)
            except sqlite3.DatabaseError:
                raise BackupError("O banco de dados dentro do backup não pôde ser lido.")
            finally:
                src.close()

            # Prepara o banco restaurado em staging limpo antes de tocar no banco ativo
            staging_db = Path(td) / "banido_studio_staging.db"
            anterior = Path(td) / "banido_studio.antes-de-restaurar.db"
            try:
                _prepare_staging_db(staging_db, extracted, preserved)
                _snapshot_db(anterior)
            except BackupError:
                raise
            except (PermissionError, sqlite3.OperationalError, OSError) as e:
                raise BackupError(_friendly_restore_error(e, data_preserved=True)) from e

            try:
                # Substitui o banco ativo de forma online e transacional sem apagar arquivos em uso
                _copy_db_online(staging_db, config.DB_PATH)
                _migrate_restored_db()
                _rewrite_settings_json()
            except Exception as e:
                try:
                    _copy_db_online(anterior, config.DB_PATH)
                except Exception:
                    pass
                database.forget_db_state()
                queue_manager.forget_db_state()
                if isinstance(e, BackupError):
                    raise
                raise BackupError(_friendly_restore_error(e, data_preserved=True)) from e

            for member in infos:
                name = member.filename
                if (
                    not name.startswith(VOICES_PREFIX)
                    or member.is_dir()
                    or name.endswith("/")
                    or _safe_member(name) is None
                ):
                    continue
                target = security.resolve_contained_path(
                    config.VOICE_BANK_DIR / name[len(VOICES_PREFIX) :],
                    config.VOICE_BANK_DIR,
                )
                if target is None:
                    continue  # proteção extra contra caminhos fora da pasta de vozes
                tmp_target = target.with_name(f".{target.name}.parcial")
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    _stream_member_checked(zf, member, MAX_VOICE_FILE_BYTES, budget, dest=tmp_target)
                    safe_replace_windows(tmp_target, target)
                except BackupError:
                    tmp_target.unlink(missing_ok=True)
                    raise
                except (PermissionError, sqlite3.OperationalError, OSError) as e:
                    tmp_target.unlink(missing_ok=True)
                    raise BackupError(_friendly_restore_error(e, data_preserved=False)) from e
                except BaseException:
                    tmp_target.unlink(missing_ok=True)
                    raise
                copied += 1
    info["arquivos_de_voz_restaurados"] = copied
    info["backup_de_seguranca"] = safety.name
    info["reiniciar_recomendado"] = True
    return info


# ------------------------------------------------------------------ automático


def prune_auto_backups(folder: Path | None = None, keep: int = AUTO_KEEP) -> list[str]:
    """Mantém só os `keep` backups automáticos mais novos. Manuais e de segurança nunca são apagados."""
    autos = [b for b in list_backups(folder) if b["kind"] == "auto"]
    removed = []
    for b in autos[keep:]:
        try:
            ((folder or get_backup_dir()) / b["name"]).unlink()
            removed.append(b["name"])
        except OSError:
            pass
    return removed


def maybe_auto_backup(now: datetime | None = None) -> Path | None:
    """Cria um backup automático se o último tiver mais de 7 dias. Nunca levanta erro."""
    try:
        now = now or datetime.now()
        folder = get_backup_dir()
        autos = [b for b in list_backups(folder) if b["kind"] == "auto"]
        if autos:
            last = datetime.strptime(autos[0]["modified"], "%Y-%m-%d %H:%M:%S")
            if now - last < AUTO_EVERY:
                return None
        created = create_backup(prefix=AUTO_PREFIX, folder=folder)
        prune_auto_backups(folder)
        return created
    except Exception as e:
        print(f"[BACKUP] Backup automático não foi feito: {e}", flush=True)
        return None
