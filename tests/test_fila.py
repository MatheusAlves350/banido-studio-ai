"""Item E3: fila de vários vídeos e processamento noturno (sem worker nem Windows de verdade)."""

import time
import uuid
from datetime import datetime

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import queue_manager as qm
from app.database import create_job_record, finish_job_record, get_connection, save_setting
from app.main import app, API_AUTH_TOKEN


def _novo_video(tmp_path, status="unprocessed"):
    nome = f"fila_{uuid.uuid4().hex[:8]}.mkv"
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status) VALUES (?, ?, ?)", (nome, str(tmp_path / nome), status)
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid


@pytest.fixture(autouse=True)
def fila_limpa():
    def _limpar():
        qm.ensure_table()
        conn = get_connection()
        conn.execute("DELETE FROM process_queue")
        conn.commit()
        conn.close()
        for k in (
            qm.K_START_AT,
            qm.K_AFTER,
            qm.K_POWER_OK,
            qm.K_ACTIVE,
            qm.K_POWER_DEADLINE,
            qm.K_POWER_ACTION,
            qm.K_POWER_ERROR,
            qm.K_ROUND_START,
            qm.K_PAUSED,
        ):
            save_setting(k, "")

    _limpar()
    yield
    _limpar()


class Lancador:
    """Substitui launch_worker_subprocess: cada chamada cria um job e fica 'rodando' até o teste terminar."""

    def __init__(self):
        self.chamadas = []

    def __call__(self, **kw):
        self.chamadas.append(kw)
        job = create_job_record(video_id=kw["video_id"], filename="x.mkv", engine="gemini", model="m", manual_game="")
        return {"success": True, "already_running": False, "job_id": job["job_id"]}


def _tick(lanc, ativos=(), **kw):
    avisos = kw.pop("notifier", lambda t, x: None)
    return qm.tick(launcher=lanc, active_video_ids=lambda: set(ativos), notifier=avisos, **kw)


def test_horario_vira_hoje_ou_amanha():
    agora = datetime(2026, 11, 26, 21, 0)
    assert qm.next_start_datetime("23:00", agora) == datetime(2026, 11, 26, 23, 0)
    assert qm.next_start_datetime("08:30", agora) == datetime(2026, 11, 27, 8, 30)
    with pytest.raises(HTTPException):
        qm.next_start_datetime("25:99", agora)
    with pytest.raises(HTTPException):
        qm.next_start_datetime("abc", agora)


def test_um_video_por_vez_e_na_ordem(tmp_path):
    a, b = _novo_video(tmp_path), _novo_video(tmp_path)
    qm.add_to_queue([a, b])
    lanc = Lancador()
    assert _tick(lanc) == "started"
    assert [c["video_id"] for c in lanc.chamadas] == [a]
    assert all(c["notify_end"] is False for c in lanc.chamadas)
    # enquanto o primeiro roda, a fila não começa o segundo
    assert _tick(lanc, ativos={a}) == "busy"
    assert len(lanc.chamadas) == 1


def test_falha_registrada_e_fila_segue_para_o_proximo(tmp_path):
    a, b = _novo_video(tmp_path), _novo_video(tmp_path)
    qm.add_to_queue([a, b])
    lanc = Lancador()
    _tick(lanc)
    job_a = qm.list_items()[0]["job_id"]
    finish_job_record(job_a, status="error", error_detail="CUDA out of memory")
    assert _tick(lanc) == "started"  # a terminou (falhou) -> começa b
    itens = qm.list_items()
    assert itens[0]["status"] == qm.FAILED and "CUDA" in itens[0]["error"]
    assert itens[1]["status"] == qm.RUNNING and lanc.chamadas[-1]["video_id"] == b
    snap = qm.snapshot()
    assert "placa de vídeo ficou sem memória" in snap["items"][0]["error_friendly"]


def test_horario_de_inicio_segura_a_fila(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v], start_time="23:00", now=datetime(2026, 11, 26, 21, 0))
    lanc = Lancador()
    assert _tick(lanc, now=datetime(2026, 11, 26, 22, 59)) == "waiting_time"
    assert lanc.chamadas == []
    assert _tick(lanc, now=datetime(2026, 11, 26, 23, 0)) == "started"


def test_atualizacao_em_andamento_pausa_tick_sem_marcar_falha(tmp_path, monkeypatch):
    from app import updater

    v = _novo_video(tmp_path)
    qm.add_to_queue([v], start_time="23:00", now=datetime(2026, 11, 26, 21, 0))
    monkeypatch.setattr(updater, "is_update_in_progress", lambda: True)
    lanc = Lancador()
    assert _tick(lanc, now=datetime(2026, 11, 26, 23, 5)) == "busy"
    assert lanc.chamadas == []
    itens = qm.list_items()
    assert len(itens) == 1 and itens[0]["status"] == qm.WAITING


def test_nao_duplica_video_na_fila(tmp_path):
    v = _novo_video(tmp_path)
    assert qm.add_to_queue([v])["added"] == [v]
    r = qm.add_to_queue([v])
    assert r["added"] == [] and r["skipped"][0]["reason"] == "já está na fila"
    em_proc = _novo_video(tmp_path, status="processing")
    assert qm.add_to_queue([em_proc])["skipped"][0]["reason"] == "já está sendo processada"


def test_reabrir_o_programa_devolve_o_que_rodava_para_a_fila(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])
    _tick(Lancador())
    assert qm.list_items()[0]["status"] == qm.RUNNING
    assert qm.recover_on_start() == 1
    item = qm.list_items()[0]
    assert item["status"] == qm.WAITING and item["job_id"] is None


def test_fim_da_fila_avisa_uma_vez_e_nao_desliga_por_padrao(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])
    lanc, avisos, poderes = Lancador(), [], []
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    assert _tick(lanc, notifier=lambda t, x: avisos.append(x), power=lambda a: poderes.append(a)) == "finished"
    assert len(avisos) == 1 and "1 vídeo(s) concluído(s)" in avisos[0]
    assert qm.pending_power() is None and poderes == []
    assert _tick(lanc) == "idle"


def test_desligar_exige_confirmacao_na_primeira_vez(tmp_path):
    v = _novo_video(tmp_path)
    with pytest.raises(HTTPException) as e:
        qm.add_to_queue([v], after="shutdown")
    assert e.value.status_code == 400
    qm.add_to_queue([v], after="shutdown", confirm_power=True)
    # depois da primeira confirmação não pergunta de novo
    w = _novo_video(tmp_path)
    assert qm.add_to_queue([w], after="sleep")["added"] == [w]


def test_aviso_de_60_segundos_e_cancelamento(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="shutdown", confirm_power=True)
    lanc, poderes = Lancador(), []
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    assert _tick(lanc, power=lambda a: poderes.append(a)) == "finished"
    pend = qm.pending_power()
    assert pend["action"] == "shutdown" and 55 <= pend["seconds_left"] <= 60
    assert _tick(lanc, power=lambda a: poderes.append(a)) == "waiting_power"
    assert poderes == []  # ainda dentro do prazo
    assert qm.cancel_power() is True
    assert qm.pending_power() is None
    assert _tick(lanc, power=lambda a: poderes.append(a)) == "idle"
    assert poderes == []


def test_passado_o_prazo_executa_a_acao(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="sleep", confirm_power=True)
    lanc, poderes = Lancador(), []
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    _tick(lanc)
    save_setting(qm.K_POWER_DEADLINE, str(time.time() - 1))
    assert _tick(lanc, power=lambda a: poderes.append(a)) == "power"
    assert poderes == ["sleep"]
    assert qm.settings_snapshot()["after"] == "none"  # volta ao padrão: não desliga de novo


def test_trabalho_novo_durante_o_aviso_cancela_a_acao(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="shutdown", confirm_power=True)
    lanc, poderes = Lancador(), []
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    _tick(lanc)
    qm.add_to_queue([_novo_video(tmp_path)])
    save_setting(qm.K_POWER_DEADLINE, str(time.time() - 1))
    assert _tick(lanc, power=lambda a: poderes.append(a)) == "busy"
    assert poderes == [] and qm.pending_power() is None


def test_remover_o_unico_item_nao_desliga_o_pc(tmp_path):
    """Auditoria 09/12: tirar o último vídeo da fila antes de começar agendava o desligamento."""
    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="shutdown", confirm_power=True)
    assert qm.remove_item(qm.list_items()[0]["id"]) is True
    lanc, avisos, poderes = Lancador(), [], []
    assert _tick(lanc, notifier=lambda t, x: avisos.append(x), power=lambda a: poderes.append(a)) == "idle"
    assert qm.pending_power() is None and poderes == [] and avisos == []
    assert qm.settings_snapshot()["after"] == "none"


def test_itens_de_rodadas_antigas_nao_contam_para_desligar(tmp_path):
    """Concluídos de ontem ainda na lista não podem fazer uma rodada vazia de hoje desligar o PC."""
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])
    lanc = Lancador()
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    assert _tick(lanc) == "finished"
    conn = get_connection()
    conn.execute("UPDATE process_queue SET finished_at = '2000-01-01 00:00:00'")
    conn.commit()
    conn.close()
    w = _novo_video(tmp_path)
    qm.add_to_queue([w], after="shutdown", confirm_power=True)
    item_w = [i for i in qm.list_items() if i["video_id"] == w][0]
    qm.remove_item(item_w["id"])
    poderes = []
    assert _tick(lanc, power=lambda a: poderes.append(a)) == "idle"
    assert qm.pending_power() is None and poderes == []


def test_falha_ao_iniciar_marca_o_item_e_segue(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])

    def quebra(**kw):
        raise RuntimeError("sem GPU")

    assert qm.tick(launcher=quebra, active_video_ids=lambda: set(), notifier=lambda t, x: None) == "started"
    assert qm.list_items()[0]["status"] == qm.FAILED


def test_http_409_do_launcher_devolve_busy_e_mantem_item_aguardando(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])

    def ocupado(**kw):
        raise HTTPException(status_code=409, detail="GPU ocupada")

    assert _tick(ocupado) == "busy"
    item = qm.list_items()[0]
    assert item["status"] == qm.WAITING
    assert item["error"] == ""
    assert item["finished_at"] is None


def test_http_diferente_de_409_marca_item_como_falha_com_detalhe(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])

    def erro_http(**kw):
        raise HTTPException(status_code=500, detail="Falha interna ao iniciar worker")

    assert _tick(erro_http) == "started"
    item = qm.list_items()[0]
    assert item["status"] == qm.FAILED
    assert item["error"] == "Falha interna ao iniciar worker"
    assert item["finished_at"]


def test_start_at_malformado_nao_explode_limpa_chave_e_inicia(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])
    save_setting(qm.K_START_AT, "horario-corrompido")
    lanc = Lancador()

    assert _tick(lanc, now=datetime(2026, 11, 26, 22, 0)) == "started"
    assert len(lanc.chamadas) == 1
    assert qm.settings_snapshot()["start_at"] == ""
    assert qm.list_items()[0]["status"] == qm.RUNNING


def test_launcher_already_running_marca_item_como_falha(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])

    def ja_rodando(**kw):
        return {"success": True, "already_running": True, "job_id": 999, "message": "Vídeo já está em andamento."}

    assert _tick(ja_rodando) == "started"
    item = qm.list_items()[0]
    assert item["status"] == qm.FAILED
    assert item["error"] == "Vídeo já está em andamento."
    assert item["finished_at"]


def test_api_da_fila(tmp_path, monkeypatch):
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    monkeypatch.setattr(qm, "tick", lambda *a, **k: "idle")
    v = _novo_video(tmp_path)
    assert client.post("/api/queue/add", json={"video_ids": []}).status_code == 400
    r = client.post("/api/queue/add", json={"video_ids": [v], "start_time": "23:00"}).json()
    assert r["added"] == [v] and r["start_at"]
    assert r["items"][0]["status"] == "waiting" and r["settings"]["start_at"] == r["start_at"]
    item_id = r["items"][0]["id"]
    assert client.post(f"/api/queue/remove/{item_id}").json()["items"] == []
    assert client.post(f"/api/queue/remove/{item_id}").status_code == 404
    assert client.post("/api/queue/add", json={"video_ids": [v], "after": "shutdown"}).status_code == 400
    assert client.post("/api/queue/cancel").json()["items"] == []
    assert client.get("/api/queue").json()["pending_power"] is None


def test_falha_na_acao_de_energia_limpa_estado_registra_erro_e_notifica_uma_vez(tmp_path):
    from app.win_power import PowerActionResult

    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="sleep", confirm_power=True)
    lanc, avisos, chamadas_power = Lancador(), [], []
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    assert _tick(lanc, notifier=lambda t, x: avisos.append((t, x))) == "finished"
    avisos.clear()

    save_setting(qm.K_POWER_DEADLINE, str(time.time() - 1))

    def falha_energia(acao: str) -> PowerActionResult:
        chamadas_power.append(acao)
        return PowerActionResult(
            ok=False,
            action=acao,
            reason="O Windows bloqueou a suspensão por política de grupo.",
            error_code=1300,
        )

    assert _tick(lanc, power=falha_energia, notifier=lambda t, x: avisos.append((t, x))) == "power"
    assert chamadas_power == ["sleep"]
    assert qm.pending_power() is None
    assert qm.settings_snapshot()["after"] == "none"

    snap = qm.snapshot()
    assert "política de grupo" in snap["power_error"]
    assert "1300" in snap["power_error"]
    assert len(avisos) == 1
    assert "energia" in avisos[0][0].lower()
    assert "política de grupo" in avisos[0][1]

    # Próximo tick não tenta novamente nem notifica em loop
    assert _tick(lanc, power=falha_energia, notifier=lambda t, x: avisos.append((t, x))) == "idle"
    assert chamadas_power == ["sleep"]
    assert len(avisos) == 1

    # Cancelar limpa o diagnóstico salvo
    qm.cancel_power()
    assert qm.snapshot()["power_error"] == ""


def test_falha_booleana_de_power_registra_erro_e_nova_fila_limpa_diagnostico(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="shutdown", confirm_power=True)
    lanc, avisos = Lancador(), []
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    _tick(lanc)
    save_setting(qm.K_POWER_DEADLINE, str(time.time() - 1))

    assert _tick(lanc, power=lambda _a: False, notifier=lambda t, x: avisos.append((t, x))) == "power"
    assert len(avisos) == 1
    assert "desligar" in qm.snapshot()["power_error"].lower()

    # Iniciar nova fila limpa o erro anterior
    w = _novo_video(tmp_path)
    qm.add_to_queue([w])
    assert qm.snapshot()["power_error"] == ""


def test_agendador_ativa_retencao_em_waiting_time_e_libera_ao_sair():
    from app import win_power

    chamadas: list[int] = []
    wake_hold = win_power.WakeHoldController(setter=lambda f: chamadas.append(f) or 1)
    estados = iter(["waiting_time", "waiting_time", "started", "busy", "idle", "waiting_time", "power"])

    for esperado in ("waiting_time", "waiting_time", "started", "busy", "idle", "waiting_time", "power"):
        assert qm._scheduler_step(wake_hold, tick_fn=lambda: next(estados)) == esperado

    esperado_flags = [
        win_power.ES_CONTINUOUS | win_power.ES_SYSTEM_REQUIRED,  # entrou em waiting_time
        win_power.ES_CONTINUOUS,  # iniciou a fila (started)
        win_power.ES_CONTINUOUS | win_power.ES_SYSTEM_REQUIRED,  # entrou em waiting_time novamente
        win_power.ES_CONTINUOUS,  # entrou em ação de energia (power)
    ]
    assert chamadas == esperado_flags
    assert wake_hold.active is False


def test_agendador_libera_retencao_antes_de_executar_power(tmp_path):
    from app import win_power

    eventos: list[str] = []
    wake_hold = win_power.WakeHoldController(
        setter=lambda f: eventos.append("acquire" if f & win_power.ES_SYSTEM_REQUIRED else "release") or 1
    )
    wake_hold.acquire()
    assert eventos == ["acquire"]

    v = _novo_video(tmp_path)
    qm.add_to_queue([v], after="sleep", confirm_power=True)
    lanc = Lancador()
    _tick(lanc)
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    _tick(lanc)
    save_setting(qm.K_POWER_DEADLINE, str(time.time() - 1))

    assert (
        _tick(
            lanc,
            power=lambda acao: eventos.append(f"power:{acao}") or True,
            before_power=wake_hold.release,
        )
        == "power"
    )
    assert eventos == ["acquire", "release", "power:sleep"]
    assert wake_hold.active is False


def test_ciclo_ocioso_limita_conexoes_sqlite_e_nao_reabre_settings_json(tmp_path, monkeypatch):
    import builtins
    import json
    import sqlite3
    from pathlib import Path
    from app import database as db

    db_file = tmp_path / "idle_churn.db"
    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"ai_provider": "gemini"}), encoding="utf-8")
    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings_file)
    db.init_db()
    qm.ensure_table()

    # Aquecimento: inicializa WAL, tabela e cache de settings.json
    assert qm.tick(active_video_ids=lambda: set()) == "idle"
    assert qm.snapshot()["items"] == []

    counts = {"connect": 0, "pragma": 0, "create_table": 0, "settings_open": 0}
    orig_connect = sqlite3.connect
    orig_open = builtins.open
    settings_resolved = str(settings_file.resolve())

    class CountingCursor:
        def __init__(self, cur):
            self._cur = cur

        def execute(self, sql, parameters=()):
            s = sql.strip().upper()
            if s.startswith("PRAGMA"):
                counts["pragma"] += 1
            elif s.startswith("CREATE TABLE"):
                counts["create_table"] += 1
            return self._cur.execute(sql, parameters)

        def __getattr__(self, name):
            return getattr(self._cur, name)

    class CountingConn(sqlite3.Connection):
        def execute(self, sql, parameters=()):
            s = sql.strip().upper()
            if s.startswith("PRAGMA"):
                counts["pragma"] += 1
            elif s.startswith("CREATE TABLE"):
                counts["create_table"] += 1
            return super().execute(sql, parameters)

        def cursor(self, *args, **kwargs):
            return CountingCursor(super().cursor(*args, **kwargs))

    def wrapped_connect(*args, **kwargs):
        counts["connect"] += 1
        kwargs.setdefault("factory", CountingConn)
        return orig_connect(*args, **kwargs)

    def wrapped_open(file, *args, **kwargs):
        try:
            if str(Path(file).resolve()) == settings_resolved:
                counts["settings_open"] += 1
        except Exception:
            pass
        return orig_open(file, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", wrapped_connect)
    monkeypatch.setattr(builtins, "open", wrapped_open)

    assert qm.tick(active_video_ids=lambda: set()) == "idle"
    snap = qm.snapshot()
    assert snap["items"] == []
    assert snap["active"] is False
    assert snap["pending_power"] is None

    assert counts["connect"] <= 2
    assert counts["settings_open"] == 0
    assert counts["create_table"] == 0
    assert counts["pragma"] <= 6


def test_invalidacao_cache_settings_e_troca_db_path(tmp_path, monkeypatch):
    import json
    import os
    from app import database as db

    db1 = tmp_path / "db1.db"
    settings1 = tmp_path / "settings1.json"
    settings1.write_text(json.dumps({"ai_provider": "gemini"}), encoding="utf-8")
    monkeypatch.setattr(db, "DB_PATH", db1)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings1)
    db.init_db()

    # 1. Leitura inicial popula cache de settings.json
    assert db.get_setting("ai_provider", "") == "gemini"

    # 2. Gravação externa em settings.json invalida cache automaticamente
    settings1.write_text(json.dumps({"ai_provider": "nvidia", "google_model": "gemini-2.5-pro"}), encoding="utf-8")
    st = settings1.stat()
    os.utime(settings1, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    vals = db.get_settings(
        ("ai_provider", "google_model", "chave_inexistente"), defaults={"chave_inexistente": "padrao"}
    )
    assert vals == {
        "ai_provider": "nvidia",
        "google_model": "gemini-2.5-pro",
        "chave_inexistente": "padrao",
    }

    # 3. save_setting() atualiza imediatamente banco e cache
    db.save_setting("ai_provider", "gemini-salvo")
    assert db.get_setting("ai_provider", "") == "gemini-salvo"

    # 4. Monkeypatch de DB_PATH para um novo arquivo cria process_queue e isola dados
    db2 = tmp_path / "db2.db"
    settings2 = tmp_path / "settings2.json"
    monkeypatch.setattr(db, "DB_PATH", db2)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings2)
    db.init_db()

    assert db.get_setting("ai_provider", "padrao2") == "padrao2"
    assert qm.list_items() == []
    assert qm.snapshot()["settings"]["after"] == "none"

    # 5. get_settings() reutiliza conexão ativa sem fechá-la
    db.save_setting(qm.K_AFTER, "sleep")
    conn = db.get_connection()
    try:
        batched = db.get_settings((qm.K_AFTER, qm.K_START_AT), defaults={qm.K_AFTER: "none"}, conn=conn)
        assert batched == {qm.K_AFTER: "sleep", qm.K_START_AT: ""}
        # Conexão continua aberta e utilizável
        assert conn.execute("SELECT 1").fetchone()[0] == 1
    finally:
        conn.close()


def test_mover_item_troca_posicao_e_tick_inicia_item_promovido(tmp_path):
    a, b, c = _novo_video(tmp_path), _novo_video(tmp_path), _novo_video(tmp_path)
    qm.add_to_queue([a, b, c])
    itens = qm.list_items()
    id_a, id_b, id_c = itens[0]["id"], itens[1]["id"], itens[2]["id"]

    # Subir o terceiro coloca-o em segundo; subir de novo coloca-o em primeiro
    assert qm.move_item(id_c, "up") is True
    assert [i["video_id"] for i in qm.list_items()] == [a, c, b]
    assert qm.move_item(id_c, "up") is True
    assert [i["video_id"] for i in qm.list_items()] == [c, a, b]

    # Extremidades não quebram nem alteram a ordem
    assert qm.move_item(id_c, "up") is True
    assert qm.move_item(id_b, "down") is True
    assert [i["video_id"] for i in qm.list_items()] == [c, a, b]

    # Descer o primeiro devolve-o para segundo
    assert qm.move_item(id_c, "down") is True
    assert [i["video_id"] for i in qm.list_items()] == [a, c, b]

    # Subir c de novo e confirmar que tick() inicia c primeiro
    assert qm.move_item(id_c, "up") is True
    lanc = Lancador()
    assert _tick(lanc) == "started"
    assert [call["video_id"] for call in lanc.chamadas] == [c]

    # Mover item já em andamento ou inexistente retorna False
    assert qm.move_item(id_c, "down") is False
    assert qm.move_item(999999, "up") is False

    # Direção inválida retorna erro 400
    with pytest.raises(HTTPException) as exc:
        qm.move_item(id_a, "sideways")
    assert exc.value.status_code == 400


def test_pausar_e_retomar_fila_segura_proximo_video_e_nao_desliga(tmp_path):
    a, b = _novo_video(tmp_path), _novo_video(tmp_path)
    qm.add_to_queue([a, b], after="shutdown", confirm_power=True)
    lanc, poderes, avisos = Lancador(), [], []

    # Inicia o primeiro vídeo
    assert _tick(lanc) == "started"
    assert [c["video_id"] for c in lanc.chamadas] == [a]

    # Pausa enquanto o primeiro ainda está em andamento
    qm.pause_queue()
    assert qm.snapshot()["paused"] is True
    assert _tick(lanc, ativos={a}, power=lambda ac: poderes.append(ac)) == "busy"

    # Primeiro termina: fila entra em pausa, não inicia b nem agenda desligamento
    finish_job_record(qm.list_items()[0]["job_id"], status="completed")
    assert _tick(lanc, power=lambda ac: poderes.append(ac), notifier=lambda t, x: avisos.append((t, x))) == "paused"
    assert [c["video_id"] for c in lanc.chamadas] == [a]
    assert qm.pending_power() is None
    assert poderes == []
    assert avisos == []

    # Ao retomar, o próximo vídeo inicia normalmente
    qm.resume_queue()
    assert qm.snapshot()["paused"] is False
    assert _tick(lanc) == "started"
    assert [c["video_id"] for c in lanc.chamadas] == [a, b]


def test_cancel_waiting_limpa_estado_de_pausa(tmp_path):
    v = _novo_video(tmp_path)
    qm.add_to_queue([v])
    qm.pause_queue()
    assert qm.snapshot()["paused"] is True
    assert qm.cancel_waiting() == 1
    assert qm.snapshot()["paused"] is False


def test_agendador_libera_wake_hold_quando_fila_pausada():
    from app import win_power

    chamadas: list[int] = []
    wake_hold = win_power.WakeHoldController(setter=lambda f: chamadas.append(f) or 1)
    estados = iter(["waiting_time", "paused", "paused", "waiting_time"])

    assert qm._scheduler_step(wake_hold, tick_fn=lambda: next(estados)) == "waiting_time"
    assert wake_hold.active is True
    assert qm._scheduler_step(wake_hold, tick_fn=lambda: next(estados)) == "paused"
    assert wake_hold.active is False
    assert qm._scheduler_step(wake_hold, tick_fn=lambda: next(estados)) == "paused"
    assert wake_hold.active is False
    assert qm._scheduler_step(wake_hold, tick_fn=lambda: next(estados)) == "waiting_time"
    assert wake_hold.active is True

    assert chamadas == [
        win_power.ES_CONTINUOUS | win_power.ES_SYSTEM_REQUIRED,
        win_power.ES_CONTINUOUS,
        win_power.ES_CONTINUOUS | win_power.ES_SYSTEM_REQUIRED,
    ]


def test_api_mover_pausar_e_retomar_fila(tmp_path, monkeypatch):
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    ticks: list[int] = []
    monkeypatch.setattr(qm, "tick", lambda *a, **k: ticks.append(1) or "idle")

    a, b = _novo_video(tmp_path), _novo_video(tmp_path)
    added = client.post("/api/queue/add", json={"video_ids": [a, b], "start_time": "23:00"}).json()
    item_a, item_b = added["items"][0]["id"], added["items"][1]["id"]
    assert added["paused"] is False

    # Mover b para cima via API
    moved = client.post(f"/api/queue/move/{item_b}", json={"direction": "up"})
    assert moved.status_code == 200
    assert [i["video_id"] for i in moved.json()["items"]] == [b, a]

    # Direção inválida retorna 400 e item inexistente retorna 404
    assert client.post(f"/api/queue/move/{item_a}", json={"direction": "left"}).status_code == 400
    assert client.post("/api/queue/move/999999", json={"direction": "up"}).status_code == 404

    # Pausar via API
    paused_resp = client.post("/api/queue/pause")
    assert paused_resp.status_code == 200
    assert paused_resp.json()["paused"] is True

    # Retomar com start_at no futuro limpa pausa sem chamar tick()
    ticks.clear()
    save_setting(qm.K_START_AT, "2099-01-01 23:00")
    resumed_future = client.post("/api/queue/resume")
    assert resumed_future.status_code == 200
    assert resumed_future.json()["paused"] is False
    assert ticks == []

    # Retomar sem start_at futuro chama tick() imediatamente
    client.post("/api/queue/pause")
    save_setting(qm.K_START_AT, "")
    resumed_now = client.post("/api/queue/resume")
    assert resumed_now.status_code == 200
    assert resumed_now.json()["paused"] is False
    assert len(ticks) == 1


def test_adicionar_video_em_fila_ativa_preserva_agendamento_e_energia(tmp_path):
    from app.database import get_setting

    v1, v2 = _novo_video(tmp_path), _novo_video(tmp_path)
    agora = datetime(2026, 11, 26, 21, 0)
    r1 = qm.add_to_queue([v1], start_time="23:00", after="shutdown", confirm_power=True, now=agora)
    assert r1["start_at"] == "2026-11-26 23:00"

    r2 = qm.add_to_queue([v2], now=agora)
    assert r2["added"] == [v2]
    assert r2["start_at"] == "2026-11-26 23:00"
    assert get_setting(qm.K_START_AT, "") == "2026-11-26 23:00"
    assert get_setting(qm.K_AFTER, "") == "shutdown"

    lanc = Lancador()
    assert _tick(lanc, now=datetime(2026, 11, 26, 22, 59)) == "waiting_time"
    assert lanc.chamadas == []


def test_sobrescrita_explicita_de_horario_e_inicio_imediato_em_fila_ativa(tmp_path):
    from app.database import get_setting

    v1, v2, v3 = _novo_video(tmp_path), _novo_video(tmp_path), _novo_video(tmp_path)
    agora = datetime(2026, 11, 26, 21, 0)
    qm.add_to_queue([v1], start_time="23:00", after="shutdown", confirm_power=True, now=agora)

    r2 = qm.add_to_queue([v2], start_time="01:00", now=agora)
    assert r2["start_at"] == "2026-11-27 01:00"
    assert get_setting(qm.K_START_AT, "") == "2026-11-27 01:00"
    assert get_setting(qm.K_AFTER, "") == "shutdown"

    r3 = qm.add_to_queue([v3], start_time="", now=agora)
    assert r3["start_at"] == ""
    assert get_setting(qm.K_START_AT, "") == ""
    assert get_setting(qm.K_AFTER, "") == "shutdown"


def test_api_multi_add_preserva_agendamento_e_adia_tick(tmp_path, monkeypatch):
    from app.database import get_setting

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    tick_calls = []
    monkeypatch.setattr(qm, "tick", lambda *a, **k: tick_calls.append(1) or "idle")

    v1, v2, v3, v4 = (_novo_video(tmp_path) for _ in range(4))

    r1 = client.post(
        "/api/queue/add",
        json={"video_ids": [v1], "start_time": "23:00", "after": "shutdown", "confirm_power": True},
    )
    assert r1.status_code == 200
    start_at_1 = r1.json()["start_at"]
    assert start_at_1.endswith("23:00")
    assert tick_calls == []

    # Segunda adição omitindo start_time e after preserva K_START_AT e K_AFTER e não chama tick()
    r2 = client.post("/api/queue/add", json={"video_ids": [v2]})
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["added"] == [v2]
    assert d2["start_at"] == start_at_1
    assert d2["settings"]["start_at"] == start_at_1
    assert d2["settings"]["after"] == "shutdown"
    assert get_setting(qm.K_START_AT, "") == start_at_1
    assert get_setting(qm.K_AFTER, "") == "shutdown"
    assert tick_calls == []

    # Terceira adição alterando apenas start_time atualiza o horário e mantém after
    r3 = client.post("/api/queue/add", json={"video_ids": [v3], "start_time": "01:00"})
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["settings"]["start_at"].endswith("01:00")
    assert d3["settings"]["after"] == "shutdown"
    assert tick_calls == []

    # Quarta adição alternando explicitamente para início imediato limpa K_START_AT e chama tick()
    r4 = client.post("/api/queue/add", json={"video_ids": [v4], "start_time": ""})
    assert r4.status_code == 200
    d4 = r4.json()
    assert d4["start_at"] == ""
    assert d4["settings"]["start_at"] == ""
    assert d4["settings"]["after"] == "shutdown"
    assert get_setting(qm.K_START_AT, "") == ""
    assert len(tick_calls) == 1


def test_api_guarda_k_start_at_persistido_antes_do_tick(tmp_path, monkeypatch):
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    v1 = _novo_video(tmp_path)
    save_setting(qm.K_START_AT, "2026-12-16 23:00")
    tick_calls = []
    monkeypatch.setattr(qm, "tick", lambda *a, **k: tick_calls.append(1) or "idle")
    monkeypatch.setattr(
        qm,
        "add_to_queue",
        lambda **kw: {"success": True, "added": [v1], "skipped": [], "start_at": ""},
    )

    resp = client.post("/api/queue/add", json={"video_ids": [v1]})
    assert resp.status_code == 200
    assert tick_calls == []


def test_frontend_modal_hidrata_preserva_dirty_e_nao_duplica_banner():
    import json
    import subprocess
    from pathlib import Path

    fila_js = (Path(__file__).resolve().parent.parent / "app" / "static" / "fila.js").read_text(encoding="utf-8")

    script = (
        r"""
function makeEl(tag, id = "") {
    const listeners = {};
    const el = {
        tagName: tag.toUpperCase(),
        id,
        className: "",
        value: "",
        checked: false,
        hidden: false,
        disabled: false,
        open: false,
        textContent: "",
        children: [],
        dataset: {},
        style: {},
        parentNode: null,
        setAttribute() {},
        classList: { add() {}, remove() {}, toggle() {}, contains() { return false; } },
        appendChild(child) {
            child.parentNode = el;
            el.children.push(child);
            if (child.id) elementsById.set(child.id, child);
            return child;
        },
        replaceWith(node) {
            if (node.id) elementsById.set(node.id, node);
            return node;
        },
        insertBefore(node) {
            if (node.id) elementsById.set(node.id, node);
            return node;
        },
        addEventListener(type, fn) {
            if (!listeners[type]) listeners[type] = [];
            listeners[type].push(fn);
        },
        dispatchEvent(ev) {
            for (const fn of listeners[ev.type] || []) fn(ev);
        },
        close() {
            el.open = false;
            el.dispatchEvent({ type: "close" });
        },
        querySelector(sel) {
            return el.querySelectorAll(sel)[0] || null;
        },
        querySelectorAll(sel) {
            if (sel === 'input[name="fila-start"]') return [radioNow, radioAt];
            if (sel === 'input[name="fila-start"][value="now"]') return [radioNow];
            if (sel === 'input[name="fila-start"][value="at"]') return [radioAt];
            if (sel === 'input[name="fila-start"]:checked') {
                return [radioNow, radioAt].filter(r => r.checked);
            }
            if (sel === "#fila-time-slot") return [timeSlot];
            if (sel === "#fila-after-slot") return [afterSlot];
            if (sel === "#fila-videos input:checked" || sel === "input:checked") {
                return videoCheckboxes.filter(c => c.checked);
            }
            if (sel === "#fila-videos input[type=checkbox]") return videoCheckboxes;
            return [];
        },
    };
    if (id) elementsById.set(id, el);
    return el;
}

const elementsById = new Map();
const radioNow = makeEl("input");
radioNow.value = "now";
radioNow.checked = true;
const radioAt = makeEl("input");
radioAt.value = "at";
radioAt.checked = false;
const timeSlot = makeEl("div", "fila-time-slot");
const afterSlot = makeEl("div", "fila-after-slot");
const videoCheckboxes = [];

// Pré-registra elementos que buildModal criaria via innerHTML
const prebuiltIds = [
    "fila-close", "fila-add", "fila-clear", "fila-cancel", "fila-start-now", "fila-toggle-pause",
    "fila-pick-pending", "fila-pick-none", "fila-items", "fila-power-banner",
    "fila-videos", "fila-start-info", "fila-feedback", "fila-sync-indicator",
    "fila-sync-text", "btn-open-history",
];
for (const id of prebuiltIds) makeEl("div", id);
elementsById.get("fila-sync-indicator").hidden = true;
elementsById.get("fila-start-info").hidden = true;
elementsById.get("fila-start-now").hidden = true;

const docListeners = {};
const bodyEl = makeEl("body");
bodyEl.appendChild(elementsById.get("btn-open-history"));
global.document = {
    hidden: false,
    body: bodyEl,
    getElementById(id) { return elementsById.get(id) || null; },
    createElement(tag) {
        const el = makeEl(tag);
        Object.defineProperty(el, "id", {
            get() { return el._id || ""; },
            set(v) { el._id = v; if (v) elementsById.set(v, el); },
        });
        return el;
    },
    querySelector(sel) { return global.document.querySelectorAll(sel)[0] || null; },
    querySelectorAll(sel) {
        const modal = elementsById.get("fila-modal");
        return modal ? modal.querySelectorAll(sel) : [];
    },
    addEventListener(type, fn) {
        if (!docListeners[type]) docListeners[type] = [];
        docListeners[type].push(fn);
    },
    dispatchEvent(ev) {
        for (const fn of docListeners[ev.type] || []) fn(ev);
    },
};

let timers = [];
let nextTid = 1;
global.setTimeout = (fn, delay) => {
    const id = nextTid++;
    timers.push({ id, fn, delay });
    return id;
};
global.clearTimeout = (id) => {
    timers = timers.filter(t => t.id !== id);
};

global.allVideos = [
    { id: 10, filename: "clip10.mkv", status: "unprocessed" },
    { id: 11, filename: "clip11.mkv", status: "unprocessed" },
];
global.escapeHtml = s => String(s ?? "");
global.showInlineFeedback = () => {};
global.confirmDialog = async () => true;
global.openDialogModal = (m) => { m.open = true; };
global.closeDialog = (m) => { m.close(); };
global.createLabeledField = ({ control }) => ({ wrapper: control });

let serverSnap = {
    items: [{ id: 1, video_id: 9, filename: "clip9.mkv", status: "waiting" }],
    settings: { start_at: "2026-12-16 23:00", after: "shutdown", power_confirmed: true, default_start_time: "23:00" },
    pending_power: null,
};
const postedBodies = [];

global.apiJson = async (url, method = "GET", body = null) => {
    if (url === "/api/queue/add" && method === "POST") {
        postedBodies.push(body);
        if (Object.prototype.hasOwnProperty.call(body, "start_time")) {
            serverSnap = {
                ...serverSnap,
                settings: {
                    ...serverSnap.settings,
                    start_at: body.start_time ? `2026-12-17 ${body.start_time}` : "",
                },
            };
        }
        return { success: true, added: body.video_ids, skipped: [], ...serverSnap };
    }
    return JSON.parse(JSON.stringify(serverSnap));
};
"""
        + "\n"
        + fila_js
        + r"""
(async () => {
    document.dispatchEvent({ type: "DOMContentLoaded" });
    await Promise.resolve();
    await Promise.resolve();

    // Abre o modal: deve hidratar rádio agendado, horário 23:00, desligamento e mostrar indicador
    elementsById.get("btn-open-fila").dispatchEvent({ type: "click" });
    for (let i = 0; i < 6; i++) await Promise.resolve();

    const afterOpen = {
        radioAt: radioAt.checked,
        radioNow: radioNow.checked,
        time: elementsById.get("fila-time").value,
        after: elementsById.get("fila-after").value,
        syncHidden: elementsById.get("fila-sync-indicator").hidden,
        syncText: elementsById.get("fila-sync-text").textContent,
        banner: elementsById.get("fila-start-info").textContent,
    };

    // Seleciona vídeo 10 e envia sem editar agendamento -> start_time e after omitidos
    const cb10 = makeEl("input");
    cb10.value = "10";
    cb10.checked = true;
    videoCheckboxes.push(cb10);
    elementsById.get("fila-add").dispatchEvent({ type: "click" });
    for (let i = 0; i < 6; i++) await Promise.resolve();

    // Edita horário para 01:00 -> marca dirty, esconde indicador e poll de 3s não sobrescreve
    const timeEl = elementsById.get("fila-time");
    timeEl.value = "01:00";
    timeEl.dispatchEvent({ type: "input" });
    const syncHiddenWhenDirty = elementsById.get("fila-sync-indicator").hidden;

    // Simula poll de 3 segundos
    const pendingTimer = timers.shift();
    if (pendingTimer) pendingTimer.fn();
    for (let i = 0; i < 6; i++) await Promise.resolve();
    const timeAfterPollWhileDirty = timeEl.value;

    // Envia com horário editado -> deve enviar start_time: "01:00" e omitir after
    elementsById.get("fila-add").dispatchEvent({ type: "click" });
    for (let i = 0; i < 6; i++) await Promise.resolve();

    // Alterna explicitamente para "Agora" e envia -> deve enviar start_time: ""
    radioNow.checked = true;
    radioAt.checked = false;
    radioNow.dispatchEvent({ type: "change" });
    elementsById.get("fila-add").dispatchEvent({ type: "click" });
    for (let i = 0; i < 6; i++) await Promise.resolve();

    // Com start_at vazio e after = "shutdown", simula 10 polls (30s) -> frase de energia exatamente 1 vez
    for (let p = 0; p < 10; p++) {
        const t = timers.shift();
        if (t) t.fn();
        for (let i = 0; i < 6; i++) await Promise.resolve();
    }
    const bannerAfter30s = elementsById.get("fila-start-info").textContent;

    console.log(JSON.stringify({
        afterOpen,
        syncHiddenWhenDirty,
        timeAfterPollWhileDirty,
        postedBodies,
        bannerAfter30s,
    }));
})();
"""
    )

    proc = subprocess.run(
        ["node"],
        input=script,
        text=True,
        encoding="utf-8",
        capture_output=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])

    assert out["afterOpen"]["radioAt"] is True
    assert out["afterOpen"]["radioNow"] is False
    assert out["afterOpen"]["time"] == "23:00"
    assert out["afterOpen"]["after"] == "shutdown"
    assert out["afterOpen"]["syncHidden"] is False
    assert "sincronizado" in out["afterOpen"]["syncText"].lower()
    assert out["afterOpen"]["banner"] == (
        "Começa em 16/12/2026 às 23:00 (hora do PC). Quando terminar, o PC vai desligar."
    )

    assert out["syncHiddenWhenDirty"] is True
    assert out["timeAfterPollWhileDirty"] == "01:00"

    assert len(out["postedBodies"]) == 3
    assert "start_time" not in out["postedBodies"][0]
    assert "after" not in out["postedBodies"][0]
    assert out["postedBodies"][1]["start_time"] == "01:00"
    assert "after" not in out["postedBodies"][1]
    assert out["postedBodies"][2]["start_time"] == ""
    assert "after" not in out["postedBodies"][2]

    assert out["bannerAfter30s"] == "Quando terminar, o PC vai desligar."
