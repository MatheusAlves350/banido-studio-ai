"""F4: backup e restauração do banco de vozes e do SQLite. Sem GPU, sem modelos e sem rede."""

import re
import sqlite3
import zipfile
from datetime import datetime, timedelta

import pytest

import app.backup as bk
import app.database as db

CHAVE = "AIzaSyChaveSecretaDeTeste1234567890abcdef"


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    base = tmp_path / "base"
    voices = base / "vozes_amigos"
    (voices / "Ana").mkdir(parents=True)
    (voices / "Ana" / "embedding.npy").write_bytes(b"NPY-ANA")
    (voices / "Ana" / "amostra1.wav").write_bytes(b"WAV-ANA")
    (voices / "Bruno").mkdir()
    (voices / "Bruno" / "embedding.npy").write_bytes(b"NPY-BRUNO")
    dbdir = base / "database"
    dbdir.mkdir()
    for alvo in (db, bk.config):
        monkeypatch.setattr(alvo, "DB_PATH", dbdir / "banido_studio.db")
        monkeypatch.setattr(alvo, "SETTINGS_JSON_PATH", dbdir / "settings.json")
    monkeypatch.setattr(db, "LOGS_DIR", dbdir / "logs")
    monkeypatch.setattr(bk.config, "BASE_DIR", base)
    monkeypatch.setattr(bk.config, "VOICE_BANK_DIR", voices)
    (dbdir / "logs").mkdir()
    db.init_db()
    db.save_setting("google_api_key", CHAVE)
    db.save_setting("google_model", "gemini-2.5-flash")
    conn = sqlite3.connect(str(dbdir / "banido_studio.db"))
    conn.execute("INSERT INTO videos (filename, file_path, size_gb) VALUES ('a.mkv', 'x', 1.0)")
    conn.commit()
    conn.close()
    return {"base": base, "voices": voices, "db": dbdir / "banido_studio.db"}


def _nomes(zip_path):
    with zipfile.ZipFile(zip_path) as zf:
        return zf.namelist()


def test_backup_tem_vozes_banco_e_configuracoes_sem_chaves(ambiente):
    z = bk.create_backup()
    nomes = _nomes(z)
    assert {
        "manifest.json",
        "banido_studio.db",
        "settings.json",
        "vozes_amigos/Ana/embedding.npy",
        "vozes_amigos/Ana/amostra1.wav",
        "vozes_amigos/Bruno/embedding.npy",
    } <= set(nomes)
    with zipfile.ZipFile(z) as zf:
        assert CHAVE.encode() not in zf.read("banido_studio.db")
        assert CHAVE not in zf.read("settings.json").decode()
        assert "gemini-2.5-flash" in zf.read("settings.json").decode()
    assert not any(n.endswith(".mkv") for n in nomes)


def test_verificacao_descreve_o_backup_e_pega_arquivo_ruim(ambiente, tmp_path):
    z = bk.create_backup()
    info = bk.verify_backup(z)
    assert info["vozes"] == ["Ana", "Bruno"] and info["videos_no_backup"] == 1
    assert info["arquivos_de_voz_que_serao_substituidos"] == 3
    falso = tmp_path / "banido-backup-falso.zip"
    falso.write_bytes(b"isso nao e zip")
    with pytest.raises(bk.BackupError):
        bk.verify_backup(falso)
    sem_manifest = tmp_path / "banido-backup-vazio.zip"
    with zipfile.ZipFile(sem_manifest, "w") as zf:
        zf.writestr("qualquer.txt", "x")
    with pytest.raises(bk.BackupError):
        bk.verify_backup(sem_manifest)


def test_recusa_caminhos_perigosos_no_zip(ambiente, tmp_path):
    z = bk.create_backup()
    ruim = tmp_path / "banido-backup-ruim.zip"
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(ruim, "w") as dst:
        for n in src.namelist():
            dst.writestr(n, src.read(n))
        dst.writestr("vozes_amigos/../../fora.wav", "x")
    with pytest.raises(bk.BackupError, match="inesperados"):
        bk.verify_backup(ruim)


def test_restaurar_volta_dados_cria_seguranca_e_preserva_chaves_e_extras(ambiente):
    z = bk.create_backup()
    # Depois do backup: muda o banco, apaga uma voz, adiciona voz nova e troca a chave
    conn = sqlite3.connect(str(ambiente["db"]))
    conn.execute("DELETE FROM videos")
    conn.commit()
    conn.close()
    (ambiente["voices"] / "Ana" / "embedding.npy").write_bytes(b"ALTERADO")
    (ambiente["voices"] / "Bruno" / "embedding.npy").unlink()
    (ambiente["voices"] / "Carla").mkdir()
    (ambiente["voices"] / "Carla" / "embedding.npy").write_bytes(b"NPY-CARLA")
    db.save_setting("google_api_key", "AIzaChaveNovaDepoisDoBackup1234567890")

    res = bk.restore_backup(z)

    conn = sqlite3.connect(str(ambiente["db"]))
    assert conn.execute("SELECT COUNT(*) FROM videos").fetchone()[0] == 1
    conn.close()
    assert (ambiente["voices"] / "Ana" / "embedding.npy").read_bytes() == b"NPY-ANA"
    assert (ambiente["voices"] / "Bruno" / "embedding.npy").read_bytes() == b"NPY-BRUNO"
    assert (ambiente["voices"] / "Carla" / "embedding.npy").read_bytes() == b"NPY-CARLA"  # nada é apagado
    assert db.get_setting("google_api_key") == "AIzaChaveNovaDepoisDoBackup1234567890"  # chave atual mantida
    assert db.get_setting("google_model") == "gemini-2.5-flash"
    assert res["backup_de_seguranca"].startswith(bk.PRE_RESTORE_PREFIX)
    assert (bk.get_backup_dir() / res["backup_de_seguranca"]).is_file()
    # O backup de segurança guarda o estado de antes da restauração (sem vídeos, com a voz da Carla)
    seg = bk.get_backup_dir() / res["backup_de_seguranca"]
    assert "vozes_amigos/Carla/embedding.npy" in _nomes(seg)


def test_automatico_so_a_cada_7_dias_e_mantem_as_4_ultimas(ambiente):
    primeiro = bk.maybe_auto_backup()
    assert primeiro and primeiro.name.startswith(bk.AUTO_PREFIX)
    assert bk.maybe_auto_backup() is None  # ainda não passou uma semana
    pasta = bk.get_backup_dir()
    agora = datetime.now()
    for i in range(6):  # simula 6 automáticos antigos
        f = pasta / f"{bk.AUTO_PREFIX}2026010{i + 1}-000000.zip"
        f.write_bytes(b"x")
        t = (agora - timedelta(days=30 + i)).timestamp()
        import os

        os.utime(f, (t, t))
    manual = bk.create_backup()
    bk.prune_auto_backups()
    autos = [b for b in bk.list_backups() if b["kind"] == "auto"]
    assert len(autos) == bk.AUTO_KEEP
    assert manual.exists()  # manual nunca é apagado
    futuro = bk.maybe_auto_backup(now=agora + timedelta(days=8))
    assert futuro is not None


def test_nome_de_backup_nao_aceita_caminhos(ambiente):
    for ruim in ("../x.zip", "..\\x.zip", "qualquer.zip", "banido-backup-../x.zip", ""):
        with pytest.raises(bk.BackupError):
            bk.resolve_backup_file(ruim)


def test_pasta_dos_backups_configuravel(ambiente, tmp_path):
    destino = tmp_path / "OutroDisco" / "meus backups"
    bk.set_backup_dir(str(destino))
    z = bk.create_backup()
    assert z.parent == destino
    bk.set_backup_dir("")  # volta ao padrão
    assert bk.get_backup_dir() == ambiente["base"] / "backups"


def test_rotas_exigem_token_importam_e_restauram(ambiente):
    from fastapi.testclient import TestClient
    import app.main as m

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    h = {"X-Banido-Token": token}
    assert client.get("/api/backup/status").status_code == 403
    assert client.post("/api/backup/create").status_code == 403

    criado = client.post("/api/backup/create", headers=h).json()
    assert criado["success"] and criado["name"].endswith(".zip")
    status = client.get("/api/backup/status", headers=h).json()
    assert [b["name"] for b in status["backups"]] == [criado["name"]]

    prev = client.post("/api/backup/preview", json={"name": criado["name"]}, headers=h).json()
    assert prev["vozes"] == ["Ana", "Bruno"]

    baixado = client.post("/api/backup/download", json={"name": criado["name"]}, headers=h)
    assert baixado.status_code == 200 and baixado.content[:2] == b"PK"

    # Importar (corpo cru) e recusar lixo
    imp = client.post("/api/backup/import", content=baixado.content, headers=h)
    assert imp.status_code == 200 and imp.json()["name"].startswith(bk.IMPORT_PREFIX)
    assert client.post("/api/backup/import", content=b"lixo", headers=h).status_code == 400
    assert client.post("/api/backup/preview", json={"name": "../x.zip"}, headers=h).status_code == 400

    ok = client.post("/api/backup/restore", json={"name": criado["name"]}, headers=h)
    assert ok.status_code == 200 and ok.json()["success"]
    assert not list(bk.get_backup_dir().glob("*.parcial"))


def test_restaurar_e_recusado_com_processamento_ativo(ambiente, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as m
    import app.routers.backup as rb

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    z = bk.create_backup()
    monkeypatch.setattr(rb, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(rb, "ACTIVE_PROCESSES", {1: {}})
    r = client.post("/api/backup/restore", json={"name": z.name}, headers={"X-Banido-Token": token})
    assert r.status_code == 409


def test_restaurar_backup_de_versao_antiga_aplica_migracoes(ambiente, tmp_path):
    """Issue #131: backup sem colunas/tabelas novas não pode deixar o banco quebrado até reiniciar."""
    z = bk.create_backup()
    antigo = tmp_path / "antigo.db"
    conn = sqlite3.connect(str(antigo))
    conn.execute(
        "CREATE TABLE videos (id INTEGER PRIMARY KEY AUTOINCREMENT, filename TEXT UNIQUE, file_path TEXT, "
        "size_gb REAL, duration_sec REAL, mtime REAL, status TEXT DEFAULT 'unprocessed', "
        "progress_msg TEXT DEFAULT '', progress_pct REAL DEFAULT 0.0, game_name TEXT DEFAULT '', "
        "chosen_title TEXT DEFAULT '', mosaic_path TEXT DEFAULT '', srt_path TEXT DEFAULT '', "
        "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)"
    )
    conn.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT INTO videos (filename, file_path, status) VALUES ('velho.mkv', 'x', 'processing')")
    conn.commit()
    conn.close()
    trocado = tmp_path / z.name
    with zipfile.ZipFile(z) as src, zipfile.ZipFile(trocado, "w") as dst:
        for item in src.infolist():
            if item.filename == bk.DB_NAME_IN_ZIP:
                dst.write(antigo, bk.DB_NAME_IN_ZIP)
            else:
                dst.writestr(item, src.read(item.filename))
    trocado.replace(z)

    res = bk.restore_backup(z)

    assert res["reiniciar_recomendado"] is True
    conn = sqlite3.connect(str(ambiente["db"]))
    colunas = {r[1] for r in conn.execute("PRAGMA table_info(videos)")}
    tabelas = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    status = conn.execute("SELECT status FROM videos WHERE filename='velho.mkv'").fetchone()[0]
    conn.close()
    assert {"file_size_bytes", "is_missing", "session_context"} <= colunas
    assert {"job_history", "video_data", "process_queue"} <= tabelas
    assert status != "processing"  # nenhum worker roda agora: o vídeo não pode ficar preso


def _substituir_db_no_zip(zip_path, db_path, destino):
    with zipfile.ZipFile(zip_path) as src, zipfile.ZipFile(destino, "w") as dst:
        for item in src.infolist():
            if item.filename == bk.DB_NAME_IN_ZIP:
                dst.write(db_path, bk.DB_NAME_IN_ZIP)
            else:
                dst.writestr(item, src.read(item.filename))
    return destino


@pytest.mark.parametrize(
    "ddl",
    [
        "CREATE TRIGGER exfil AFTER INSERT ON settings BEGIN INSERT INTO game_history (name) VALUES (NEW.value); END",
        "CREATE VIEW v_segredo AS SELECT key, value FROM settings",
        "CREATE VIRTUAL TABLE ft_ataque USING fts5(conteudo)",
        "CREATE TABLE tabela_estranha (id INTEGER PRIMARY KEY, dado TEXT)",
        "CREATE INDEX idx_estranho ON videos (filename)",
    ],
)
def test_verify_e_rotas_rejeitam_objetos_sqlite_inseguros(ambiente, tmp_path, ddl):
    from fastapi.testclient import TestClient
    import app.main as m

    z = bk.create_backup()
    mal_db = tmp_path / "mal.db"
    with zipfile.ZipFile(z) as zf:
        mal_db.write_bytes(zf.read(bk.DB_NAME_IN_ZIP))
    conn = sqlite3.connect(str(mal_db))
    conn.execute(ddl)
    conn.commit()
    conn.close()

    mal_zip = _substituir_db_no_zip(z, mal_db, tmp_path / "banido-backup-malicioso.zip")
    with pytest.raises(bk.BackupError):
        bk.verify_backup(mal_zip)

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    h = {"X-Banido-Token": token}

    r_imp = client.post("/api/backup/import", content=mal_zip.read_bytes(), headers=h)
    assert r_imp.status_code == 400

    # Mesmo se o arquivo for colocado manualmente na pasta de backups, /api/backup/restore recusa com 400
    dest_backup = bk.get_backup_dir() / "banido-backup-adulterado.zip"
    dest_backup.write_bytes(mal_zip.read_bytes())
    r_res = client.post("/api/backup/restore", json={"name": dest_backup.name}, headers=h)
    assert r_res.status_code == 400


def test_restore_sanitiza_caminhos_e_ignora_segredos_do_backup(ambiente, tmp_path, monkeypatch):
    obs_dir = tmp_path / "obs"
    obs_sub = obs_dir / "subpasta"
    obs_sub.mkdir(parents=True)
    logs_dir = ambiente["base"] / "database" / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    mosaics_dir = ambiente["base"] / "database" / "mosaics"
    mosaics_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(bk.config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(bk.config, "LOGS_DIR", logs_dir)
    monkeypatch.setattr(bk.config, "DATABASE_DIR", ambiente["base"] / "database")

    z = bk.create_backup()
    src_db = tmp_path / "src.db"
    with zipfile.ZipFile(z) as zf:
        src_db.write_bytes(zf.read(bk.DB_NAME_IN_ZIP))

    valid_mkv = obs_sub / "ok.mkv"
    valid_srt = obs_sub / "ok.srt"
    valid_log = logs_dir / "job_1.log"
    valid_mosaic_fs = mosaics_dir / "m1.jpg"

    conn = sqlite3.connect(str(src_db))
    conn.execute("DELETE FROM videos")
    conn.execute(
        "INSERT INTO videos (id, filename, file_path, srt_path, mosaic_path) VALUES (?, ?, ?, ?, ?)",
        (1, "ok.mkv", str(valid_mkv), str(valid_srt), "/mosaics/m1.jpg"),
    )
    conn.execute(
        "INSERT INTO videos (id, filename, file_path, srt_path, mosaic_path) VALUES (?, ?, ?, ?, ?)",
        (2, "ok2.mkv", str(valid_mkv), "", str(valid_mosaic_fs)),
    )
    conn.execute(
        "INSERT INTO videos (id, filename, file_path, srt_path, mosaic_path) VALUES (?, ?, ?, ?, ?)",
        (3, "evil.mkv", "/etc/passwd", "/etc/shadow", "/mosaics/../../etc/passwd"),
    )
    conn.execute(
        "INSERT INTO job_history (id, video_id, filename, status, log_file) VALUES (?, ?, ?, ?, ?)",
        (10, 1, "ok.mkv", "completed", str(valid_log)),
    )
    conn.execute(
        "INSERT INTO job_history (id, video_id, filename, status, log_file) VALUES (?, ?, ?, ?, ?)",
        (11, 3, "evil.mkv", "completed", "/etc/hosts"),
    )
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('nvidia_api_key', 'nvapi-do-atacante')")
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('google_model', 'gemini-pro-restaurado')")
    conn.commit()
    conn.close()

    mod_zip = _substituir_db_no_zip(z, src_db, tmp_path / "banido-backup-paths.zip")
    bk.restore_backup(mod_zip)

    conn = sqlite3.connect(str(ambiente["db"]))
    v1 = conn.execute("SELECT file_path, srt_path, mosaic_path FROM videos WHERE id = 1").fetchone()
    v2 = conn.execute("SELECT mosaic_path FROM videos WHERE id = 2").fetchone()
    v3 = conn.execute("SELECT file_path, srt_path, mosaic_path FROM videos WHERE id = 3").fetchone()
    j10 = conn.execute("SELECT log_file FROM job_history WHERE id = 10").fetchone()
    j11 = conn.execute("SELECT log_file FROM job_history WHERE id = 11").fetchone()
    nvidia_row = conn.execute("SELECT value FROM settings WHERE key = 'nvidia_api_key'").fetchone()
    conn.close()

    assert v1 == (str(valid_mkv.resolve()), str(valid_srt.resolve()), "/mosaics/m1.jpg")
    assert v2 == (str(valid_mosaic_fs.resolve()),)
    assert v3 == ("", "", "")
    assert j10 == (str(valid_log.resolve()),)
    assert j11 == ("",)
    assert nvidia_row is None
    assert db.get_setting("google_api_key") == CHAVE
    assert db.get_setting("google_model") == "gemini-pro-restaurado"
    assert "nvapi-do-atacante" not in (ambiente["base"] / "database" / "settings.json").read_text(encoding="utf-8")


def _clonar_backup_com_extras(base_zip, destino, extras, compresslevel=9):
    with (
        zipfile.ZipFile(base_zip, "r") as src,
        zipfile.ZipFile(destino, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=compresslevel) as dst,
    ):
        for item in src.infolist():
            dst.writestr(item.filename, src.read(item.filename))
        for nome, conteudo in extras:
            dst.writestr(nome, conteudo)
    return destino


def test_recusa_alta_razao_de_compressao_na_verificacao_e_importacao(ambiente, tmp_path):
    from fastapi.testclient import TestClient
    import app.main as m

    base_zip = bk.create_backup()
    bomba = _clonar_backup_com_extras(
        base_zip,
        tmp_path / "banido-backup-bomba.zip",
        [("vozes_amigos/test/pad.txt", b"\x00" * (50 * 1024 * 1024))],
    )

    with pytest.raises(bk.BackupError, match="compressão"):
        bk.verify_backup(bomba)

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    resp = client.post(
        "/api/backup/import",
        content=bomba.read_bytes(),
        headers={"X-Banido-Token": token},
    )
    assert resp.status_code in (400, 413)
    assert not list(bk.get_backup_dir().glob("*.parcial"))
    assert not list(bk.get_backup_dir().glob(f"{bk.IMPORT_PREFIX}*"))


def test_recusa_backup_que_excede_limite_total_descomprimido(ambiente, tmp_path, monkeypatch):
    base_zip = bk.create_backup()
    cheio = _clonar_backup_com_extras(
        base_zip,
        tmp_path / "banido-backup-total.zip",
        [
            ("vozes_amigos/Ana/a.txt", b"A" * 4096),
            ("vozes_amigos/Ana/b.txt", b"B" * 4096),
        ],
    )
    monkeypatch.setattr(bk, "MAX_TOTAL_UNCOMPRESSED_BYTES", 4096)

    with pytest.raises(bk.BackupError, match="limite total"):
        bk.verify_backup(cheio)
    with pytest.raises(bk.BackupError, match="limite total"):
        bk.restore_backup(cheio)


def test_recusa_backup_que_excede_contagem_de_membros(ambiente, tmp_path, monkeypatch):
    base_zip = bk.create_backup()
    muitos = _clonar_backup_com_extras(
        base_zip,
        tmp_path / "banido-backup-muitos.zip",
        [(f"vozes_amigos/Ana/amostra_{i}.txt", b"ok") for i in range(15)],
    )
    monkeypatch.setattr(bk, "MAX_ZIP_MEMBERS", 10)

    with pytest.raises(bk.BackupError, match="arquivos demais"):
        bk.verify_backup(muitos)


def test_streaming_bloqueia_estouro_no_meio_da_extracao_e_nao_deixa_arquivo_truncado(ambiente, tmp_path, monkeypatch):
    base_zip = bk.create_backup()
    grande = _clonar_backup_com_extras(
        base_zip,
        tmp_path / "banido-backup-streaming.zip",
        [("vozes_amigos/Novo/pad.txt", b"X" * (200 * 1024))],
    )

    # Pula apenas a pré-validação para exercitar o corte no meio do streaming em restore_backup
    monkeypatch.setattr(bk, "verify_backup", lambda _p: {"vozes": ["Ana", "Bruno"]})
    monkeypatch.setattr(bk, "_validate_zip_infolist", lambda zf: zf.infolist())
    monkeypatch.setattr(bk, "MAX_TOTAL_UNCOMPRESSED_BYTES", 150 * 1024)

    with pytest.raises(bk.BackupError, match="limite total"):
        bk.restore_backup(grande)

    assert not (ambiente["voices"] / "Novo" / "pad.txt").exists()
    assert not list((ambiente["voices"] / "Novo").glob("*.parcial"))


def test_casos_de_borda_arquivo_pequeno_compressivel_e_compress_size_zero(ambiente, tmp_path):
    # Arquivo pequeno altamente compressível (< MIN_RATIO_CHECK_BYTES) continua válido
    base_zip = bk.create_backup()
    pequeno = _clonar_backup_com_extras(
        base_zip,
        tmp_path / "banido-backup-pequeno-zeros.zip",
        [("vozes_amigos/Ana/notas.txt", b"\x00" * (8 * 1024))],
    )
    info = bk.verify_backup(pequeno)
    assert info["banco_sera_substituido"] is True

    # compress_size == 0 com tamanho acima do limiar é recusado sem ZeroDivisionError
    with pytest.raises(bk.BackupError, match="compressão"):
        bk._check_compression_ratio(bk.MIN_RATIO_CHECK_BYTES, 0, "vozes_amigos/Ana/forjado.txt")


def test_restore_aplica_allowlist_de_settings_e_limpa_estado_transitorio_da_fila(ambiente, tmp_path):
    import json
    import time
    import app.queue_manager as qm

    canary_dir = tmp_path / "canary_backup_dir_externo"
    future_deadline = str(int(time.time()) + 300)

    z = bk.create_backup()
    src_db = tmp_path / "src_settings.db"
    with zipfile.ZipFile(z) as zf:
        src_db.write_bytes(zf.read(bk.DB_NAME_IN_ZIP))

    conn = sqlite3.connect(str(src_db))
    conn.executemany(
        "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
        [
            ("ai_provider", "nvidia"),
            ("google_model", "gemini-2.5-pro"),
            ("nvidia_model", "meta/llama-3.3-70b-instruct"),
            ("ollama_model", "qwen2.5:14b"),
            ("backup_dir", str(canary_dir)),
            ("queue_power_action", "sleep"),
            ("queue_power_deadline", future_deadline),
            ("queue_power_confirmed", "1"),
            ("queue_after", "shutdown"),
            ("queue_batch_active", "1"),
            ("queue_start_at", "2099-01-01 23:00"),
            ("queue_round_started_at", "2026-01-01 00:00:00"),
            ("setup_done", "1"),
            ("chave_desconhecida", "valor-inesperado"),
        ],
    )
    qm.ensure_table()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS process_queue ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, video_id INTEGER NOT NULL, position INTEGER NOT NULL, "
        "status TEXT NOT NULL DEFAULT 'waiting', engine TEXT DEFAULT 'gemini', model TEXT DEFAULT '', "
        "normalize_audio INTEGER DEFAULT 0, separate_tracks INTEGER, job_id INTEGER, "
        "error TEXT DEFAULT '', added_at TEXT, finished_at TEXT)"
    )
    conn.execute("INSERT INTO process_queue (video_id, position, status, job_id) VALUES (1, 1, 'running', 99)")
    conn.commit()
    conn.close()

    mod_zip = _substituir_db_no_zip(z, src_db, tmp_path / "banido-backup-settings.zip")
    bk.restore_backup(mod_zip)

    # Apenas as chaves portáveis da allowlist são restauradas
    assert db.get_setting("ai_provider") == "nvidia"
    assert db.get_setting("google_model") == "gemini-2.5-pro"
    assert db.get_setting("nvidia_model") == "meta/llama-3.3-70b-instruct"
    assert db.get_setting("ollama_model") == "qwen2.5:14b"
    # Segredo local continua preservado
    assert db.get_setting("google_api_key") == CHAVE

    # backup_dir injetado é rejeitado e o diretório canário não é criado
    assert bk.get_backup_dir() == ambiente["base"] / "backups"
    assert not canary_dir.exists()

    # Estado transitório da fila e confirmação de energia não são importados
    assert qm.pending_power() is None
    snap = qm.snapshot()
    assert snap["active"] is False
    assert snap["settings"]["after"] == "none"
    assert snap["settings"]["start_at"] == ""
    assert snap["settings"]["power_confirmed"] is False
    assert snap["items"][0]["status"] == qm.WAITING
    assert snap["items"][0]["job_id"] is None

    # Chaves bloqueadas/desconhecidas não existem no SQLite nem em settings.json
    conn = sqlite3.connect(str(ambiente["db"]))
    stored = dict(conn.execute("SELECT key, value FROM settings").fetchall())
    conn.close()
    settings_json = json.loads((ambiente["base"] / "database" / "settings.json").read_text(encoding="utf-8"))
    for blocked in (
        "backup_dir",
        "queue_power_action",
        "queue_power_deadline",
        "queue_power_confirmed",
        "queue_after",
        "queue_batch_active",
        "queue_start_at",
        "queue_round_started_at",
        "setup_done",
        "chave_desconhecida",
    ):
        assert blocked not in stored
        assert blocked not in settings_json


def test_restore_preserva_backup_dir_local_quando_ja_configurado(ambiente, tmp_path):
    local_dir = tmp_path / "meus_backups_locais"
    injected_dir = tmp_path / "dir_injetado_externo"
    bk.set_backup_dir(str(local_dir))

    z = bk.create_backup()
    src_db = tmp_path / "src_local_dir.db"
    with zipfile.ZipFile(z) as zf:
        src_db.write_bytes(zf.read(bk.DB_NAME_IN_ZIP))

    conn = sqlite3.connect(str(src_db))
    conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('backup_dir', ?)", (str(injected_dir),))
    conn.commit()
    conn.close()

    mod_zip = _substituir_db_no_zip(z, src_db, tmp_path / "banido-backup-local-dir.zip")
    bk.restore_backup(mod_zip)

    assert bk.get_backup_dir() == local_dir
    assert not injected_dir.exists()


def test_restauracao_que_falha_no_meio_mantem_biblioteca_e_chaves(ambiente, monkeypatch):
    z = bk.create_backup()

    def disco_cheio():
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(bk, "_migrate_restored_db", disco_cheio)
    conn = sqlite3.connect(str(ambiente["db"]))
    conn.execute("INSERT INTO videos (filename, file_path, size_gb) VALUES ('depois-do-backup.mkv', 'y', 1.0)")
    conn.commit()
    conn.close()

    with pytest.raises(bk.BackupError, match="continuam como estavam"):
        bk.restore_backup(z)

    conn = sqlite3.connect(str(ambiente["db"]))
    nomes = {r[0] for r in conn.execute("SELECT filename FROM videos")}
    conn.close()
    assert nomes == {"a.mkv", "depois-do-backup.mkv"}
    assert db.get_setting("google_api_key") == CHAVE
    assert not list(ambiente["db"].parent.glob("*.antes-de-restaurar"))


def test_backup_aceita_indice_esperado_de_job_history_e_recria_em_backup_antigo(ambiente, tmp_path):
    # Backup gerado com o esquema atual já contém idx_job_history_video_id_id
    z_atual = bk.create_backup()
    src_db = tmp_path / "atual.db"
    with zipfile.ZipFile(z_atual) as zf:
        src_db.write_bytes(zf.read(bk.DB_NAME_IN_ZIP))
    conn = sqlite3.connect(str(src_db))
    idx_no_backup = conn.execute(
        "SELECT tbl_name, sql FROM sqlite_master WHERE type='index' AND name='idx_job_history_video_id_id'"
    ).fetchone()
    conn.close()
    assert idx_no_backup == (
        "job_history",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC)",
    )

    info = bk.verify_backup(z_atual)
    assert info["banco_sera_substituido"] is True
    bk.restore_backup(z_atual)

    conn = sqlite3.connect(str(ambiente["db"]))
    idx_restaurado = conn.execute(
        "SELECT tbl_name, sql FROM sqlite_master WHERE type='index' AND name='idx_job_history_video_id_id'"
    ).fetchone()
    conn.close()
    assert idx_restaurado == (
        "job_history",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC)",
    )

    # Backup antigo sem idx_job_history_video_id_id também é aceito e o índice é recriado na restauração
    sem_indice_db = tmp_path / "sem_indice.db"
    sem_indice_db.write_bytes(src_db.read_bytes())
    conn = sqlite3.connect(str(sem_indice_db))
    conn.execute("DROP INDEX idx_job_history_video_id_id")
    conn.commit()
    conn.close()

    z_antigo = _substituir_db_no_zip(z_atual, sem_indice_db, tmp_path / "banido-backup-sem-indice.zip")
    bk.verify_backup(z_antigo)
    bk.restore_backup(z_antigo)

    conn = sqlite3.connect(str(ambiente["db"]))
    idx_recriado = conn.execute(
        "SELECT tbl_name, sql FROM sqlite_master WHERE type='index' AND name='idx_job_history_video_id_id'"
    ).fetchone()
    conn.close()
    assert idx_recriado == (
        "job_history",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC)",
    )


@pytest.mark.parametrize(
    "tampered_ddl",
    [
        "CREATE INDEX idx_job_history_video_id_id ON job_history (lower(filename))",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC) WHERE status = 'running'",
        "CREATE UNIQUE INDEX idx_job_history_video_id_id ON job_history (video_id, id DESC)",
        "CREATE INDEX idx_job_history_video_id_id ON job_history (video_id, id ASC)",
        "CREATE INDEX idx_job_history_video_id_id ON videos (filename)",
    ],
)
def test_backup_rejeita_indice_adulterado_com_nome_da_allowlist(ambiente, tmp_path, tampered_ddl):
    z = bk.create_backup()
    mal_db = tmp_path / "mal_idx.db"
    with zipfile.ZipFile(z) as zf:
        mal_db.write_bytes(zf.read(bk.DB_NAME_IN_ZIP))
    conn = sqlite3.connect(str(mal_db))
    conn.execute("DROP INDEX idx_job_history_video_id_id")
    conn.execute(tampered_ddl)
    conn.commit()
    conn.close()

    mal_zip = _substituir_db_no_zip(z, mal_db, tmp_path / "banido-backup-idx-adulterado.zip")
    with pytest.raises(bk.BackupError, match="índice inesperado"):
        bk.verify_backup(mal_zip)
    with pytest.raises(bk.BackupError, match="índice inesperado"):
        bk.restore_backup(mal_zip)


def test_restore_nao_chama_unlink_nos_arquivos_do_sqlite_ativo(ambiente, monkeypatch):
    from pathlib import Path

    z = bk.create_backup()
    active_db = ambiente["db"].resolve()
    protected = {
        active_db,
        Path(f"{active_db}-wal"),
        Path(f"{active_db}-shm"),
    }
    unlinked: list[Path] = []
    orig_unlink = Path.unlink

    def spy_unlink(self, missing_ok=False):
        unlinked.append(self.resolve())
        return orig_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", spy_unlink)

    bk.restore_backup(z)
    assert not (protected & set(unlinked))

    # Mesmo em falha com rollback, não pode chamar unlink() sobre os arquivos do banco ativo
    unlinked.clear()
    monkeypatch.setattr(
        bk, "_migrate_restored_db", lambda: (_ for _ in ()).throw(sqlite3.OperationalError("disk full"))
    )
    with pytest.raises(bk.BackupError, match="continuam como estavam"):
        bk.restore_backup(z)
    assert not (protected & set(unlinked))


def test_restore_conclui_com_leitura_concorrente_em_modo_wal_aberta(ambiente):
    import threading

    z = bk.create_backup()

    # Altera o banco após o backup para distinguir o estado antigo do restaurado
    conn = db.get_connection()
    try:
        conn.execute("INSERT INTO videos (filename, file_path, size_gb) VALUES ('pos_backup.mkv', 'y', 2.0)")
        conn.commit()
    finally:
        conn.close()

    # Mantém uma conexão leitora em modo WAL com transação aberta durante toda a restauração
    wal_reader = db.get_connection()
    try:
        wal_reader.execute("BEGIN")
        antes = {r["filename"] for r in wal_reader.execute("SELECT filename FROM videos").fetchall()}
        assert antes == {"a.mkv", "pos_backup.mkv"}

        # Também simula polling HTTP concorrente lendo o banco continuamente
        stop_poll = threading.Event()
        poll_errors: list[Exception] = []
        poll_counts: list[int] = []

        def poll_loop():
            while not stop_poll.is_set():
                try:
                    vids = db.get_all_videos()
                    poll_counts.append(len(vids))
                except Exception as exc:
                    poll_errors.append(exc)
                    return

        t = threading.Thread(target=poll_loop, daemon=True)
        t.start()
        try:
            res = bk.restore_backup(z)
        finally:
            stop_poll.set()
            t.join(timeout=5)

        assert res["backup_de_seguranca"].startswith(bk.PRE_RESTORE_PREFIX)
        assert poll_errors == [], f"Leitura concorrente falhou durante restore_backup: {poll_errors}"
        assert all(c >= 1 for c in poll_counts), f"Janela de banco vazio detectada no polling: {poll_counts}"

        # Transação aberta ainda vê snapshot consistente; ao iniciar nova transação vê dados restaurados
        durante_tx = {r["filename"] for r in wal_reader.execute("SELECT filename FROM videos").fetchall()}
        assert durante_tx == {"a.mkv", "pos_backup.mkv"}
        wal_reader.commit()
        depois = {r["filename"] for r in wal_reader.execute("SELECT filename FROM videos").fetchall()}
        assert depois == {"a.mkv"}
    finally:
        wal_reader.close()


def test_restore_pausa_banido_fila_durante_operacao_e_retoma_no_finally(ambiente, monkeypatch):
    import threading
    import app.queue_manager as qm
    from app.win_power import WakeHoldController

    z = bk.create_backup()
    entered_copy = threading.Event()
    allow_copy_finish = threading.Event()
    orig_copy = bk._copy_db_online

    def slow_copy(src_path, dst_path):
        if dst_path == bk.config.DB_PATH:
            entered_copy.set()
            assert allow_copy_finish.wait(timeout=5)
        return orig_copy(src_path, dst_path)

    monkeypatch.setattr(bk, "_copy_db_online", slow_copy)

    restore_result: dict[str, object] = {}

    def run_restore():
        restore_result["res"] = bk.restore_backup(z)

    t = threading.Thread(target=run_restore)
    t.start()
    assert entered_copy.wait(timeout=5)

    try:
        assert qm.is_scheduler_paused_for_maintenance() is True
        tick_calls = 0

        def fake_tick():
            nonlocal tick_calls
            tick_calls += 1
            return "idle"

        wake = WakeHoldController()
        assert qm._scheduler_step(wake, tick_fn=fake_tick) is None
        assert tick_calls == 0
        assert qm.tick(active_video_ids=set) == "busy"
    finally:
        allow_copy_finish.set()
        t.join(timeout=5)

    assert "res" in restore_result
    assert qm.is_scheduler_paused_for_maintenance() is False

    # Após o término da restauração, o agendador volta a executar tick normalmente
    after_calls = 0

    def fake_tick_after():
        nonlocal after_calls
        after_calls += 1
        return "idle"

    assert qm._scheduler_step(WakeHoldController(), tick_fn=fake_tick_after) == "idle"
    assert after_calls == 1

    # Mesmo se a restauração falhar, a fila deve retomar no finally
    monkeypatch.setattr(bk, "_copy_db_online", lambda *_a, **_kw: (_ for _ in ()).throw(PermissionError("WinError 32")))
    with pytest.raises(bk.BackupError):
        bk.restore_backup(z)
    assert qm.is_scheduler_paused_for_maintenance() is False


def test_restore_traduz_permission_error_e_operational_error_em_http_tratado(ambiente, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as m
    import app.routers.backup as rb

    z = bk.create_backup()
    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    h = {"X-Banido-Token": token}

    # 1. PermissionError durante a cópia online vira BackupError -> HTTP 400 amigável (não 500)
    def raise_perm_on_active(src_path, dst_path):
        if dst_path == bk.config.DB_PATH:
            raise PermissionError(13, "Arquivo em uso", str(dst_path))
        return orig_copy(src_path, dst_path)

    orig_copy = bk._copy_db_online
    monkeypatch.setattr(bk, "_copy_db_online", raise_perm_on_active)
    resp_perm_inner = client.post("/api/backup/restore", json={"name": z.name}, headers=h)
    assert resp_perm_inner.status_code in (400, 409)
    assert "bloqueado" in resp_perm_inner.json()["detail"].lower()

    # 2. PermissionError escapando diretamente de restore_backup vira HTTP 409 tratado em _run
    monkeypatch.setattr(rb.backup, "restore_backup", lambda _p: (_ for _ in ()).throw(PermissionError("WinError 32")))
    resp_perm_outer = client.post("/api/backup/restore", json={"name": z.name}, headers=h)
    assert resp_perm_outer.status_code == 409
    assert "permissão" in resp_perm_outer.json()["detail"].lower() or "uso" in resp_perm_outer.json()["detail"].lower()

    # 3. sqlite3.OperationalError escapando diretamente vira HTTP 409 tratado em _run
    monkeypatch.setattr(
        rb.backup, "restore_backup", lambda _p: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked"))
    )
    resp_op = client.post("/api/backup/restore", json={"name": z.name}, headers=h)
    assert resp_op.status_code == 409
    assert "bloqueado" in resp_op.json()["detail"].lower() or "ocupado" in resp_op.json()["detail"].lower()


def test_auditoria_database_e_queue_manager_fecham_conexoes_mesmo_em_excecao(ambiente, monkeypatch):
    import ast
    from pathlib import Path
    import app.queue_manager as qm

    # Auditoria estática: toda função em app/database.py e app/queue_manager.py que chama get_connection()
    # deve fechar a conexão em try...finally ou usar managed_connection().
    for rel_path in ("app/database.py", "app/queue_manager.py"):
        src = Path(rel_path).read_text(encoding="utf-8")
        tree = ast.parse(src, filename=rel_path)
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            if node.name in ("get_connection", "managed_connection"):
                continue
            calls_get_conn = any(
                isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "get_connection"
                for sub in ast.walk(node)
            )
            if not calls_get_conn:
                continue
            has_finally_close = any(
                isinstance(sub, ast.Try)
                and sub.finalbody
                and any(
                    isinstance(fnode, ast.Call) and isinstance(fnode.func, ast.Attribute) and fnode.func.attr == "close"
                    for fnode in ast.walk(ast.Module(body=sub.finalbody, type_ignores=[]))
                )
                for sub in ast.walk(node)
            )
            assert has_finally_close, f"{rel_path}:{node.name} chama get_connection() sem try...finally close()"

    # Auditoria comportamental: conexão é fechada mesmo quando ocorre exceção na consulta
    closed_count = 0
    opened_count = 0

    class FailingConnProxy:
        def __init__(self, real):
            self._real = real

        def cursor(self):
            raise sqlite3.OperationalError("falha simulada")

        def execute(self, *args, **kwargs):
            raise sqlite3.OperationalError("falha simulada")

        def close(self):
            nonlocal closed_count
            closed_count += 1
            return self._real.close()

    real_get_conn = db.get_connection

    def tracked_get_conn():
        nonlocal opened_count
        opened_count += 1
        return FailingConnProxy(real_get_conn())

    monkeypatch.setattr(db, "get_connection", tracked_get_conn)
    monkeypatch.setattr(qm, "get_connection", tracked_get_conn)

    for fn in (
        lambda: db.get_all_videos(),
        lambda: db.has_video_data(1),
        lambda: db.get_job_count(),
        lambda: qm.remove_item(1),
    ):
        with pytest.raises(sqlite3.OperationalError):
            fn()

    assert opened_count == 4
    assert closed_count == 4


def test_backup_ignora_arquivos_soltos_na_raiz_de_vozes(ambiente):
    import json

    notas = ambiente["voices"] / "notas.txt"
    solto = ambiente["voices"] / "solto.wav"
    notas.write_text("anotação solta", encoding="utf-8")
    solto.write_bytes(b"WAV-SOLTO")

    z = bk.create_backup()
    info = bk.verify_backup(z)
    assert info["vozes"] == ["Ana", "Bruno"]
    assert info["arquivos_de_voz"] == 3

    nomes = _nomes(z)
    assert "vozes_amigos/notas.txt" not in nomes
    assert "vozes_amigos/solto.wav" not in nomes
    assert "vozes_amigos/Ana/embedding.npy" in nomes
    assert "vozes_amigos/Ana/amostra1.wav" in nomes
    assert "vozes_amigos/Bruno/embedding.npy" in nomes

    with zipfile.ZipFile(z) as zf:
        manifest = json.loads(zf.read(bk.MANIFEST).decode("utf-8"))
    assert manifest["vozes"] == ["Ana", "Bruno"]
    assert "notas.txt" not in manifest["vozes"]
    assert "solto.wav" not in manifest["vozes"]

    res = bk.restore_backup(z)
    assert notas.read_text(encoding="utf-8") == "anotação solta"
    assert solto.read_bytes() == b"WAV-SOLTO"

    seg = bk.get_backup_dir() / res["backup_de_seguranca"]
    assert seg.is_file()
    seg_info = bk.verify_backup(seg)
    assert seg_info["vozes"] == ["Ana", "Bruno"]
    assert "vozes_amigos/notas.txt" not in _nomes(seg)
    assert "vozes_amigos/solto.wav" not in _nomes(seg)


def test_import_backup_nao_bloqueia_event_loop(ambiente, monkeypatch):
    import asyncio
    import time

    import httpx

    import app.main as m

    z = bk.create_backup()
    payload = z.read_bytes()
    real_verify = bk.verify_backup

    def verify_lento(path):
        time.sleep(0.25)
        return real_verify(path)

    monkeypatch.setattr(bk, "verify_backup", verify_lento)

    async def _run():
        transport = httpx.ASGITransport(app=m.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8765") as client:
            home = await client.get("/")
            token = re.search(r'<meta name="banido-token" content="([^"]+)">', home.text).group(1)
            headers = {"X-Banido-Token": token}

            done = asyncio.Event()
            max_gap = 0.0
            ticks = 0

            async def _watchdog():
                nonlocal max_gap, ticks
                last = time.perf_counter()
                while not done.is_set():
                    await asyncio.sleep(0.01)
                    now = time.perf_counter()
                    gap = now - last
                    if gap > max_gap:
                        max_gap = gap
                    last = now
                    ticks += 1

            watcher = asyncio.create_task(_watchdog())
            try:
                resp = await client.post("/api/backup/import", content=payload, headers=headers)
            finally:
                done.set()
                await watcher
            return resp, max_gap, ticks

    resp, max_gap, ticks = asyncio.run(_run())
    assert resp.status_code == 200
    assert resp.json()["name"].startswith(bk.IMPORT_PREFIX)
    assert ticks >= 5
    assert max_gap < 0.15, f"Event loop bloqueou por {max_gap * 1000:.1f} ms durante /api/backup/import"
    assert not list(bk.get_backup_dir().glob("*.parcial"))


def test_import_backup_casos_de_fronteira_e_limpeza(ambiente, monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as m
    import app.routers.backup as rb

    z = bk.create_backup()
    payload = z.read_bytes()
    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    h = {"X-Banido-Token": token}

    # Importação válida
    ok = client.post("/api/backup/import", content=payload, headers=h)
    assert ok.status_code == 200
    nome = ok.json()["name"]
    assert nome.startswith(bk.IMPORT_PREFIX)
    assert (bk.get_backup_dir() / nome).is_file()
    assert not list(bk.get_backup_dir().glob("*.parcial"))

    # Corpo vazio -> HTTP 400
    vazio = client.post("/api/backup/import", content=b"", headers=h)
    assert vazio.status_code == 400
    assert "Nenhum arquivo recebido" in vazio.json()["detail"]
    assert not list(bk.get_backup_dir().glob("*.parcial"))

    # Backup inválido -> HTTP 400
    invalido = client.post("/api/backup/import", content=b"conteudo-invalido", headers=h)
    assert invalido.status_code == 400
    assert not list(bk.get_backup_dir().glob("*.parcial"))

    # Arquivo acima de MAX_IMPORT_BYTES -> HTTP 413
    monkeypatch.setattr(rb, "MAX_IMPORT_BYTES", 100)
    grande = client.post("/api/backup/import", content=b"x" * 101, headers=h)
    assert grande.status_code == 413
    assert "limite de 2 GB" in grande.json()["detail"]
    assert not list(bk.get_backup_dir().glob("*.parcial"))


def test_import_backup_cancelamento_fecha_arquivo_e_remove_parcial(ambiente):
    import asyncio

    import app.routers.backup as rb

    class _FakeCancelledRequest:
        async def stream(self):
            yield b""
            yield b"PK\x03\x04parcial"
            raise asyncio.CancelledError()

    async def _run():
        with pytest.raises(asyncio.CancelledError):
            await rb.backup_import(_FakeCancelledRequest())

    asyncio.run(_run())
    assert not list(bk.get_backup_dir().glob("*.parcial"))
