"""Testes do cálculo, persistência, exposição na API e formatação de ETA no progresso."""

import json
import sqlite3
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

import app.database as db
import app.routers.videos as videos_router
import app.worker_control as wc
from app.main import API_AUTH_TOKEN, app
from app.worker import _ETA_MAX_SEC, _EtaEstimator


class _ProcVivo:
    def __init__(self, pid: int = 12345):
        self.pid = pid

    def poll(self):
        return None


def _headers() -> dict[str, str]:
    return {"X-Banido-Token": API_AUTH_TOKEN}


def _usar_banco_temporario(monkeypatch, tmp_path: Path) -> Path:
    db_path = tmp_path / "studio_test.db"
    logs_dir = tmp_path / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(db, "LOGS_DIR", logs_dir)
    with db._wal_lock:
        db._wal_initialized_paths.discard(str(db_path.resolve()))
    return db_path


def test_eta_retorna_none_na_janela_inicial_e_baixo_avanco():
    est = _EtaEstimator()
    assert est.update(0.0, "Iniciando...", now=100.0) is None
    # Menos de 15s, mesmo com avanço acima de 2%
    assert est.update(0.10, "Transcrevendo...", now=110.0) is None
    assert est.update(0.15, "Transcrevendo...", now=114.9) is None

    # Mais de 15s, mas avanço menor que 2%
    est_lento = _EtaEstimator()
    assert est_lento.update(0.10, "Iniciando...", now=200.0) is None
    assert est_lento.update(0.115, "Transcrevendo...", now=220.0) is None


def test_eta_suavizacao_ema_sem_saltos_bruscos():
    est = _EtaEstimator(alpha=0.25)
    # Ritmo constante: 0.01 a cada 10s => 0.001/s (1000s total)
    assert est.update(0.0, "Transcrevendo...", now=0.0) is None
    assert est.update(0.01, "Transcrevendo...", now=10.0) is None
    eta_base = est.update(0.02, "Transcrevendo...", now=20.0)
    assert eta_base is not None
    # Restam 0.98 a 0.001/s => 980s
    assert abs(eta_base - 980.0) < 5.0

    # Pico brusco de velocidade (10x mais rápido em 1 amostra)
    eta_apos_pico = est.update(0.12, "Transcrevendo...", now=30.0)
    assert eta_apos_pico is not None
    # Sem suavização, (1 - 0.12) / 0.01 seria 88s; com EMA alpha=0.25, taxa = 0.25*0.01 + 0.75*0.001 = 0.00325 => ~270.8s
    assert eta_apos_pico > 240.0
    assert eta_apos_pico < 310.0


def test_eta_pausa_limpa_e_reinicia_janela_ao_retomar():
    est = _EtaEstimator()
    assert est.update(0.0, "Transcrevendo...", now=0.0) is None
    assert est.update(0.05, "Transcrevendo...", now=20.0) is not None

    # Pausa deve retornar None e zerar janela
    assert est.update(0.05, "⏸️ Pausado: OBS gravando...", now=25.0) is None

    # Retomada 5 minutos depois não deve usar o tempo parado nem exibir ETA imediato
    assert est.update(0.05, "Transcrevendo bloco 2...", now=325.0) is None
    assert est.update(0.08, "Transcrevendo bloco 2...", now=335.0) is None  # apenas 10s após retomar
    eta_retomado = est.update(0.10, "Transcrevendo bloco 2...", now=345.0)  # 20s e +5% após retomar
    assert eta_retomado is not None
    # Ritmo após retomada: +0.05 em 20s => 0.0025/s => restam 0.90 => ~360s
    assert 300.0 <= eta_retomado <= 420.0


def test_eta_retomada_de_checkpoint_usa_avanco_relativo():
    est = _EtaEstimator()
    # Job retomado já começa em 55%
    assert est.update(0.55, "Retomando checkpoint...", now=0.0) is None
    # Avanço de apenas +1% em 10s (taxa real 0.001/s), ainda abaixo da janela mínima
    assert est.update(0.56, "Transcrevendo...", now=10.0) is None
    # Avanço de +5% (0.55 -> 0.60) em 50s no mesmo ritmo constante 0.001/s => restam 0.40 => ~400s
    # (Se não descontasse base_pct=0.55, estimaria 0.40 / (0.60/50) = ~33s)
    eta = est.update(0.60, "Transcrevendo...", now=50.0)
    assert eta is not None
    assert 350.0 <= eta <= 450.0


def test_eta_limpa_em_estagnacao_teto_24h_e_conclusao():
    est = _EtaEstimator()
    assert est.update(0.0, "Transcrevendo...", now=0.0) is None
    assert est.update(0.05, "Transcrevendo...", now=20.0) is not None

    # Progresso parado por mais de 90s (ex.: chamada de IA externa) limpa o ETA
    assert est.update(0.05, "Analisando com IA...", now=111.0) is None

    # Teto de 24 horas
    est_muito_lento = _EtaEstimator()
    assert est_muito_lento.update(0.0, "Iniciando...", now=0.0) is None
    eta_cap = est_muito_lento.update(0.02, "Lento...", now=5000.0)
    assert eta_cap == _ETA_MAX_SEC

    # Conclusão (100%) retorna None
    assert est_muito_lento.update(1.0, "Concluído!", now=5010.0) is None


def test_migracao_coluna_eta_sec_em_banco_antigo_e_ciclo_de_vida(monkeypatch, tmp_path):
    db_path = _usar_banco_temporario(monkeypatch, tmp_path)

    # Cria tabela job_history antiga SEM coluna eta_sec
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        """
        CREATE TABLE job_history (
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
            error_detail TEXT DEFAULT '',
            log_file TEXT DEFAULT ''
        )
        """
    )
    conn.commit()
    conn.close()

    # init_db deve migrar adicionando eta_sec
    db.init_db()
    conn = sqlite3.connect(str(db_path))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(job_history)").fetchall()}
    conn.close()
    assert "eta_sec" in cols

    # Insere vídeo e cria job
    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO videos (filename, file_path, status) VALUES (?, ?, ?)",
        ("2026-12-20 21-15-00 - Overwatch 2.mkv", str(tmp_path / "ov.mkv"), "processing"),
    )
    video_id = int(cur.lastrowid or 0)
    conn.commit()
    conn.close()

    job_info = db.create_job_record(video_id, "2026-12-20 21-15-00 - Overwatch 2.mkv", "gemini", "gemini-2.5-flash")
    job_id = int(job_info["job_id"])

    db.update_job_step(job_id, "Transcrevendo bloco 5/10...", 0.5, eta_sec=1080.4)
    video = db.get_video_by_id(video_id, include_data=False)
    assert video is not None
    assert video["latest_job"]["eta_sec"] == 1080.4

    # Pausa/limpeza grava NULL
    db.update_job_step(job_id, "⏸️ Pausado: OBS gravando", 0.5, eta_sec=None)
    video_paused = db.get_video_by_id(video_id, include_data=False)
    assert video_paused is not None
    assert video_paused["latest_job"]["eta_sec"] is None

    # Novo ETA e depois finish_job_record deve limpar eta_sec
    db.update_job_step(job_id, "Transcrevendo bloco 8/10...", 0.8, eta_sec=240.0)
    db.finish_job_record(job_id, status="completed", last_step="Concluído!")
    video_done = db.get_video_by_id(video_id, include_data=False)
    assert video_done is not None
    assert video_done["latest_job"]["eta_sec"] is None


def test_api_status_e_video_retornam_eta_sec(monkeypatch, tmp_path):
    _usar_banco_temporario(monkeypatch, tmp_path)
    db.init_db()

    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO videos (filename, file_path, status, progress_pct, progress_msg) VALUES (?, ?, ?, ?, ?)",
        ("2026-12-20 21-15-00 - Overwatch 2.mkv", str(tmp_path / "ov.mkv"), "processing", 0.54, "Transcrevendo..."),
    )
    video_id = int(cur.lastrowid or 0)
    conn.commit()
    conn.close()

    job_video = db.create_job_record(video_id, "2026-12-20 21-15-00 - Overwatch 2.mkv", "gemini", "gemini-2.5-flash")
    job_batch = db.create_job_record(0, "Lote de áudio", "ffmpeg", "")
    db.update_job_step(int(job_video["job_id"]), "Transcrevendo bloco 14/24...", 0.54, eta_sec=1080.0)
    db.update_job_step(int(job_batch["job_id"]), "[2/4] Normalizando...", 0.50, eta_sec=420.0)

    monkeypatch.setattr(
        videos_router,
        "ACTIVE_PROCESSES",
        {
            video_id: {"proc": _ProcVivo(1111), "job_id": int(job_video["job_id"]), "mode": "full"},
            0: {"proc": _ProcVivo(2222), "job_id": int(job_batch["job_id"]), "mode": "normalize_batch"},
        },
    )
    monkeypatch.setattr(wc, "ACTIVE_PROCESSES", videos_router.ACTIVE_PROCESSES)
    monkeypatch.setattr(videos_router, "reconcile_worker_processes", lambda: None)

    client = TestClient(app)
    resp_status = client.get("/api/status", headers=_headers())
    assert resp_status.status_code == 200
    st = resp_status.json()
    assert st["active_count"] == 2
    by_vid = {item["video_id"]: item for item in st["active_jobs"]}
    assert by_vid[video_id]["eta_sec"] == 1080.0
    assert st["batch_job"] is not None
    assert st["batch_job"]["eta_sec"] == 420.0

    resp_video = client.get(f"/api/video/{video_id}?include_data=false", headers=_headers())
    assert resp_video.status_code == 200
    v = resp_video.json()
    assert v["latest_job"]["eta_sec"] == 1080.0


def test_format_eta_js():
    utils_path = Path(__file__).resolve().parents[1] / "app" / "static" / "js" / "utils.js"
    script = f"""
    const fs = require('fs');
    const vm = require('vm');
    const code = fs.readFileSync({json.dumps(str(utils_path))}, 'utf8');
    const ctx = {{ Intl }};
    vm.createContext(ctx);
    vm.runInContext(code, ctx);
    const results = {{
        nullVal: ctx.formatEta(null),
        undefVal: ctx.formatEta(undefined),
        zeroVal: ctx.formatEta(0),
        negVal: ctx.formatEta(-12),
        nanVal: ctx.formatEta(NaN),
        underMin: ctx.formatEta(35),
        justUnderMin: ctx.formatEta(59.9),
        oneMin: ctx.formatEta(60),
        eighteenMin: ctx.formatEta(1080),
        roundToHour: ctx.formatEta(3599),
        oneHour: ctx.formatEta(3600),
        oneHourHalf: ctx.formatEta(5400),
    }};
    console.log(JSON.stringify(results));
    """
    proc = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True)
    res = json.loads(proc.stdout)
    assert res["nullVal"] == ""
    assert res["undefVal"] == ""
    assert res["zeroVal"] == ""
    assert res["negVal"] == ""
    assert res["nanVal"] == ""
    assert res["underMin"] == "menos de 1 min"
    assert res["justUnderMin"] == "menos de 1 min"
    assert res["oneMin"] == "~1m"
    assert res["eighteenMin"] == "~18m"
    assert res["roundToHour"] == "~1h 0m"
    assert res["oneHour"] == "~1h 0m"
    assert res["oneHourHalf"] == "~1h 30m"
