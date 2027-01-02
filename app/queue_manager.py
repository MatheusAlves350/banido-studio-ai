"""
Fila de vários vídeos e processamento noturno (item E3 do roadmap).

Regras:
- Um vídeo por vez (a placa de vídeo de 8 GB não aguenta dois).
- Se um vídeo falha, a fila segue para o próximo e a falha fica registrada com o motivo em linguagem simples.
- A fila fica no banco. Se o programa fechar, ao abrir de novo os itens que estavam rodando voltam para
  "aguardando" e retomam dos checkpoints que o worker já salva.
- Horário de início opcional (o relógio do PC é a referência).
- Ao final, o usuário pode pedir para suspender ou desligar o PC. Há um aviso de 60 segundos com botão de
  cancelar. Desligar e suspender exigem confirmação explícita na primeira vez e começam desligados.

O "relógio" do agendador é a função tick(), chamada a cada poucos segundos por uma thread (start_scheduler).
Tudo que toca o Windows ou o worker entra por parâmetro, para os testes rodarem sem nada disso.
"""

import ctypes as ctypes
import os as os
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from app import database, notifications
from app.database import (
    get_connection,
    get_job_by_id,
    get_setting,
    get_settings,
    get_video_by_id,
    managed_connection,
    now_str,
    save_setting,
)
from app.friendly_errors import friendly_text
from app.win_power import PowerActionResult, WakeHoldController, execute_power_action

WAITING, RUNNING, DONE, FAILED = "waiting", "running", "done", "failed"
POWER_ACTIONS = ("none", "sleep", "shutdown")
POWER_GRACE_SEC = 60
DEFAULT_START_TIME = "23:00"
TICK_SEC = 5

# Chaves na tabela settings (o painel de Configurações não as expõe).
K_START_AT = "queue_start_at"  # "2026-11-27 23:00" (horário local) ou vazio
K_AFTER = "queue_after"  # none | sleep | shutdown
K_POWER_OK = "queue_power_confirmed"  # "1" depois da primeira confirmação
K_ACTIVE = "queue_batch_active"  # "1" enquanto há uma rodada em andamento
K_POWER_DEADLINE = "queue_power_deadline"  # timestamp (segundos) em que a ação será feita
K_POWER_ACTION = "queue_power_action"
K_POWER_ERROR = "queue_power_error"
K_ROUND_START = "queue_round_started_at"  # quando a rodada atual começou (now_str); separa itens de rodadas antigas
K_PAUSED = "queue_paused"  # "1" quando o avanço entre itens está pausado
TRANSIENT_SETTING_KEYS = (
    K_POWER_ACTION,
    K_POWER_DEADLINE,
    K_AFTER,
    K_ACTIVE,
    K_START_AT,
    K_ROUND_START,
    K_PAUSED,
)

_lock = threading.Lock()
_schema_lock = threading.Lock()
_initialized_db_paths: set[str] = set()
_maintenance_cond = threading.Condition(threading.Lock())
_maintenance_pause_count = 0
_active_ticks = 0


def is_scheduler_paused_for_maintenance() -> bool:
    """Informa se a thread banido-fila está pausada para manutenção (ex.: restauração de backup)."""
    with _maintenance_cond:
        return _maintenance_pause_count > 0


@contextmanager
def pause_scheduler_for_maintenance() -> Iterator[None]:
    """Pausa cooperativamente novos ciclos de tick() e aguarda qualquer tick ativo concluir."""
    global _maintenance_pause_count
    with _maintenance_cond:
        _maintenance_pause_count += 1
        while _active_ticks > 0:
            _maintenance_cond.wait()
    try:
        yield
    finally:
        with _maintenance_cond:
            _maintenance_pause_count = max(0, _maintenance_pause_count - 1)
            _maintenance_cond.notify_all()


_SNAPSHOT_SETTING_KEYS = (
    K_START_AT,
    K_AFTER,
    K_POWER_OK,
    K_POWER_ACTION,
    K_POWER_DEADLINE,
    K_ACTIVE,
    K_POWER_ERROR,
    K_PAUSED,
)
_TICK_SETTING_KEYS = (K_POWER_ACTION, K_POWER_DEADLINE, K_START_AT, K_ACTIVE, K_ROUND_START, K_AFTER, K_PAUSED)


def forget_db_state() -> None:
    """Faz a tabela da fila ser conferida de novo (usar quando o banco é apagado ou recriado)."""
    with _schema_lock:
        _initialized_db_paths.clear()


def ensure_table(conn: sqlite3.Connection | None = None, *, force: bool = False) -> None:
    db_key = str(Path(database.DB_PATH).resolve())
    with _schema_lock:
        if not force and db_key in _initialized_db_paths:
            return
        owns_conn = conn is None
        active_conn = get_connection() if owns_conn else conn
        assert active_conn is not None
        try:
            active_conn.execute("""
                CREATE TABLE IF NOT EXISTS process_queue (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    video_id INTEGER NOT NULL,
                    position INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'waiting',
                    engine TEXT DEFAULT 'gemini',
                    model TEXT DEFAULT '',
                    normalize_audio INTEGER DEFAULT 0,
                    separate_tracks INTEGER,
                    job_id INTEGER,
                    error TEXT DEFAULT '',
                    added_at TEXT,
                    finished_at TEXT
                )
            """)
            active_conn.commit()
            if not force:
                _initialized_db_paths.add(db_key)
        finally:
            if owns_conn:
                active_conn.close()


# ---------------------------------------------------------------- leitura


def _list_items(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    ensure_table(conn=conn)
    rows = conn.execute("""
        SELECT q.*, v.filename AS filename
        FROM process_queue q LEFT JOIN videos v ON v.id = q.video_id
        ORDER BY q.position, q.id
    """).fetchall()
    return [dict(r) for r in rows]


def list_items() -> list[dict[str, Any]]:
    conn = get_connection()
    try:
        return _list_items(conn)
    finally:
        conn.close()


def _settings_snapshot_from_values(vals: Mapping[str, str]) -> dict[str, Any]:
    after = vals.get(K_AFTER, "none")
    return {
        "start_at": vals.get(K_START_AT, ""),
        "after": after if after in POWER_ACTIONS else "none",
        "power_confirmed": vals.get(K_POWER_OK, "") == "1",
        "default_start_time": DEFAULT_START_TIME,
    }


def settings_snapshot() -> dict[str, Any]:
    vals = get_settings((K_START_AT, K_AFTER, K_POWER_OK), defaults={K_AFTER: "none"})
    return _settings_snapshot_from_values(vals)


def _pending_power_from_values(vals: Mapping[str, str], now: float | None = None) -> dict[str, Any] | None:
    action = vals.get(K_POWER_ACTION, "")
    deadline = vals.get(K_POWER_DEADLINE, "")
    if not action or not deadline:
        return None
    try:
        deadline_f = float(deadline)
    except (TypeError, ValueError):
        return None
    now = time.time() if now is None else now
    return {"action": action, "seconds_left": max(0, int(deadline_f - now))}


def pending_power(now: float | None = None) -> dict[str, Any] | None:
    vals = get_settings((K_POWER_ACTION, K_POWER_DEADLINE))
    return _pending_power_from_values(vals, now=now)


def snapshot() -> dict[str, Any]:
    conn = get_connection()
    try:
        items = _list_items(conn)
        vals = get_settings(_SNAPSHOT_SETTING_KEYS, defaults={K_AFTER: "none"}, conn=conn)
    finally:
        conn.close()
    for it in items:
        it["error_friendly"] = friendly_text(it["error"]) if it.get("error") else ""
    return {
        "items": items,
        "settings": _settings_snapshot_from_values(vals),
        "pending_power": _pending_power_from_values(vals),
        "power_error": vals.get(K_POWER_ERROR, ""),
        "active": vals.get(K_ACTIVE, "") == "1",
        "paused": vals.get(K_PAUSED, "") == "1",
    }


# ---------------------------------------------------------------- escrita


def next_start_datetime(hhmm: str, now: datetime | None = None) -> datetime:
    """Próxima vez que o relógio marca hhmm: hoje se ainda não passou, senão amanhã."""
    try:
        hour, minute = (int(x) for x in hhmm.strip().split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except (ValueError, AttributeError):
        raise HTTPException(status_code=400, detail="Horário inválido. Use o formato 23:00.")
    now = now or datetime.now()
    alvo = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if alvo <= now:
        alvo += timedelta(days=1)
    return alvo


def add_to_queue(
    video_ids: list[int],
    engine: str = "gemini",
    model: str = "",
    normalize_audio: bool = False,
    separate_tracks: bool | None = None,
    start_time: str | None = None,
    after: str | None = None,
    confirm_power: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    ensure_table()
    if not video_ids:
        raise HTTPException(status_code=400, detail="Marque pelo menos uma gravação.")
    if after is not None:
        if after not in POWER_ACTIONS:
            raise HTTPException(status_code=400, detail="Escolha nada, suspender ou desligar.")
        if after != "none" and not confirm_power and get_setting(K_POWER_OK, "") != "1":
            raise HTTPException(
                status_code=400, detail="Para suspender ou desligar o PC no fim da fila, confirme que entendeu o aviso."
            )
    parsed_start_at: str | None = None
    if start_time is not None:
        cleaned_start = start_time.strip()
        if cleaned_start:
            parsed_start_at = next_start_datetime(cleaned_start, now).strftime("%Y-%m-%d %H:%M")
        else:
            parsed_start_at = ""

    with _lock, managed_connection() as conn:
        ja_na_fila = {
            r["video_id"]
            for r in conn.execute(
                "SELECT video_id FROM process_queue WHERE status IN (?, ?)", (WAITING, RUNNING)
            ).fetchall()
        }
        had_active_items = bool(ja_na_fila)
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) FROM process_queue").fetchone()[0] or 0
        added, skipped = [], []
        for vid in video_ids:
            video = get_video_by_id(vid, include_data=False)
            if not video:
                skipped.append({"video_id": vid, "reason": "gravação não encontrada"})
            elif vid in ja_na_fila:
                skipped.append({"video_id": vid, "reason": "já está na fila"})
            elif video.get("status") == "processing":
                skipped.append({"video_id": vid, "reason": "já está sendo processada"})
            else:
                pos += 1
                conn.execute(
                    "INSERT INTO process_queue (video_id, position, status, engine, model, normalize_audio,"
                    " separate_tracks, added_at) VALUES (?, ?, 'waiting', ?, ?, ?, ?, ?)",
                    (
                        vid,
                        pos,
                        engine or "gemini",
                        model or "",
                        1 if normalize_audio else 0,
                        None if separate_tracks is None else (1 if separate_tracks else 0),
                        now_str(),
                    ),
                )
                ja_na_fila.add(vid)
                added.append(vid)
        conn.commit()

    effective_start_at = ""
    if added:
        if parsed_start_at is not None:
            effective_start_at = parsed_start_at
        elif had_active_items:
            effective_start_at = get_setting(K_START_AT, "")
        else:
            effective_start_at = ""

        if after is not None:
            effective_after = after
        elif had_active_items:
            existing_after = get_setting(K_AFTER, "none")
            effective_after = existing_after if existing_after in POWER_ACTIONS else "none"
        else:
            effective_after = "none"

        save_setting(K_START_AT, effective_start_at)
        save_setting(K_AFTER, effective_after)
        save_setting(K_POWER_ERROR, "")
        if effective_after != "none":
            save_setting(K_POWER_OK, "1")
        if get_setting(K_ACTIVE, "") != "1":
            save_setting(K_ROUND_START, now_str())
        save_setting(K_ACTIVE, "1")
    return {"success": True, "added": added, "skipped": skipped, "start_at": effective_start_at if added else ""}


def has_future_start_at(start_at: str, now: datetime | None = None) -> bool:
    """Informa se start_at representa um horário agendado ainda no futuro."""
    if not start_at:
        return False
    try:
        return (now or datetime.now()) < datetime.strptime(start_at, "%Y-%m-%d %H:%M")
    except ValueError:
        return False


def update_schedule(
    start_time: str | None = None,
    after: str | None = None,
    confirm_power: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atualiza horário de início e/ou ação final de uma fila ativa sem adicionar vídeos."""
    ensure_table()
    parsed_start_at: str | None = None
    if start_time is not None:
        cleaned_start = start_time.strip()
        if cleaned_start:
            parsed_start_at = next_start_datetime(cleaned_start, now).strftime("%Y-%m-%d %H:%M")
        else:
            parsed_start_at = ""

    if after is not None and after not in POWER_ACTIONS:
        raise HTTPException(status_code=400, detail="Escolha nada, suspender ou desligar.")

    with _lock:
        conn = get_connection()
        try:
            has_active = (
                conn.execute(
                    "SELECT 1 FROM process_queue WHERE status IN (?, ?) LIMIT 1",
                    (WAITING, RUNNING),
                ).fetchone()
                is not None
            )
        finally:
            conn.close()

        if not has_active:
            raise HTTPException(status_code=400, detail="Não há fila ativa para editar o agendamento.")

        if after is not None and after != "none" and not confirm_power and get_setting(K_POWER_OK, "") != "1":
            raise HTTPException(
                status_code=400,
                detail="Para suspender ou desligar o PC no fim da fila, confirme que entendeu o aviso.",
            )

        if parsed_start_at is not None:
            save_setting(K_START_AT, parsed_start_at)

        if after is not None:
            if after == "none":
                cancel_power()
            else:
                save_setting(K_AFTER, after)
                save_setting(K_POWER_ERROR, "")
                save_setting(K_POWER_OK, "1")

    return settings_snapshot()


def remove_item(item_id: int) -> bool:
    ensure_table()
    with _lock, managed_connection() as conn:
        cur = conn.execute("DELETE FROM process_queue WHERE id = ? AND status = ?", (item_id, WAITING))
        conn.commit()
        removed = cur.rowcount > 0
    return removed


def move_item(item_id: int, direction: str) -> bool:
    """Troca a posição de um item aguardando com o vizinho aguardando acima ou abaixo."""
    if direction not in ("up", "down"):
        raise HTTPException(status_code=400, detail="Direção inválida. Use 'up' ou 'down'.")
    ensure_table()
    with _lock:
        conn = get_connection()
        try:
            rows = conn.execute(
                "SELECT id, position FROM process_queue WHERE status = ? ORDER BY position, id",
                (WAITING,),
            ).fetchall()
            idx = next((i for i, r in enumerate(rows) if r["id"] == item_id), None)
            if idx is None:
                return False
            neighbor_idx = idx - 1 if direction == "up" else idx + 1
            if not (0 <= neighbor_idx < len(rows)):
                return True
            cur_row = rows[idx]
            other_row = rows[neighbor_idx]
            if cur_row["position"] != other_row["position"]:
                conn.execute(
                    "UPDATE process_queue SET position = ? WHERE id = ?", (other_row["position"], cur_row["id"])
                )
                conn.execute(
                    "UPDATE process_queue SET position = ? WHERE id = ?", (cur_row["position"], other_row["id"])
                )
            else:
                ordered_ids = [r["id"] for r in rows]
                ordered_ids[idx], ordered_ids[neighbor_idx] = ordered_ids[neighbor_idx], ordered_ids[idx]
                base_pos = min(r["position"] for r in rows)
                for offset, rid in enumerate(ordered_ids):
                    conn.execute("UPDATE process_queue SET position = ? WHERE id = ?", (base_pos + offset, rid))
            conn.commit()
            return True
        finally:
            conn.close()


def pause_queue() -> None:
    """Pausa o avanço entre itens aguardando; o vídeo em andamento conclui normalmente."""
    save_setting(K_PAUSED, "1")


def resume_queue() -> None:
    """Retoma o avanço da fila."""
    save_setting(K_PAUSED, "")


def clear_finished() -> int:
    ensure_table()
    with _lock, managed_connection() as conn:
        cur = conn.execute("DELETE FROM process_queue WHERE status IN (?, ?)", (DONE, FAILED))
        conn.commit()
        deleted = cur.rowcount
    return deleted


def cancel_waiting() -> int:
    """Esvazia o que ainda não começou e desliga o início agendado, a pausa e a ação final."""
    ensure_table()
    with _lock, managed_connection() as conn:
        cur = conn.execute("DELETE FROM process_queue WHERE status = ?", (WAITING,))
        conn.commit()
        deleted = cur.rowcount
    save_setting(K_START_AT, "")
    save_setting(K_PAUSED, "")
    cancel_power()
    return deleted


def start_now() -> None:
    save_setting(K_START_AT, "")


def cancel_power() -> bool:
    had = pending_power() is not None
    save_setting(K_POWER_ACTION, "")
    save_setting(K_POWER_DEADLINE, "")
    save_setting(K_AFTER, "none")
    save_setting(K_POWER_ERROR, "")
    return had


def recover_on_start(conn: sqlite3.Connection | None = None) -> int:
    """Ao abrir o programa: o que estava rodando volta para a fila e retoma dos checkpoints."""
    owns_conn = conn is None
    if owns_conn:
        ensure_table()
    active_conn = get_connection() if owns_conn else conn
    assert active_conn is not None
    try:
        cur = active_conn.execute(
            "UPDATE process_queue SET status = ?, job_id = NULL WHERE status = ?", (WAITING, RUNNING)
        )
        active_conn.commit()
        return cur.rowcount
    finally:
        if owns_conn:
            active_conn.close()


def clear_transient_state(conn: sqlite3.Connection | None = None) -> None:
    """Remove chaves transitórias e de energia da fila na tabela settings."""
    placeholders = ", ".join("?" for _ in TRANSIENT_SETTING_KEYS)
    owns_conn = conn is None
    active_conn = get_connection() if owns_conn else conn
    assert active_conn is not None
    try:
        active_conn.execute(f"DELETE FROM settings WHERE key IN ({placeholders})", TRANSIENT_SETTING_KEYS)
        active_conn.commit()
    finally:
        if owns_conn:
            active_conn.close()


# ---------------------------------------------------------------- ações do Windows


def run_power_action(action: str) -> bool:
    """Suspende ou desliga o PC pelo módulo dedicado do Windows. Fora do Windows retorna False."""
    return execute_power_action(action).ok


def _invoke_power_action(power_fn: Callable[[str], Any], action: str) -> PowerActionResult:
    try:
        res = power_fn(action)
    except Exception as exc:
        return PowerActionResult(
            ok=False,
            action=action,
            reason=f"Erro inesperado ao executar ação de energia: {exc}.",
        )
    if isinstance(res, PowerActionResult):
        return res
    if res is False:
        return PowerActionResult(
            ok=False,
            action=action,
            reason="O Windows recusou a operação.",
        )
    return PowerActionResult(ok=True, action=action)


def _format_power_error(action: str, result: PowerActionResult) -> str:
    nome = "suspender" if action == "sleep" else "desligar"
    base = f"Não foi possível {nome} o computador automaticamente."
    detalhe = (result.reason or "").strip()
    if not detalhe:
        detalhe = "O Windows recusou a operação."
    if result.error_code is not None and str(result.error_code) not in detalhe:
        detalhe = f"{detalhe} (código {result.error_code})"
    return f"{base} {detalhe}"


# ---------------------------------------------------------------- agendador


def _finish_running_items(active_video_ids: Any, conn: sqlite3.Connection | None = None) -> None:
    owns_conn = conn is None
    active_conn = get_connection() if owns_conn else conn
    assert active_conn is not None
    try:
        rows = active_conn.execute("SELECT * FROM process_queue WHERE status = ?", (RUNNING,)).fetchall()
        updated = False
        for r in rows:
            if r["video_id"] in active_video_ids:
                continue
            job = get_job_by_id(r["job_id"]) if r["job_id"] else None
            ok = bool(job and job.get("status") == "completed")
            erro = ""
            if not ok:
                erro = (
                    (job or {}).get("error_detail")
                    or (job or {}).get("last_step")
                    or "O processamento terminou sem concluir."
                )
            active_conn.execute(
                "UPDATE process_queue SET status = ?, error = ?, finished_at = ? WHERE id = ?",
                (DONE if ok else FAILED, erro, now_str(), r["id"]),
            )
            updated = True
        if updated:
            active_conn.commit()
    finally:
        if owns_conn:
            active_conn.close()


def _handle_pending_power(
    cfg: Mapping[str, str],
    ativos: set[Any],
    itens: list[dict[str, Any]],
    power: Callable[[str], Any] | None,
    notifier: Callable[[str, str], Any],
    before_power: Callable[[], Any] | None,
) -> str:
    acao = cfg[K_POWER_ACTION]
    if ativos or any(i["status"] in (WAITING, RUNNING) for i in itens):
        save_setting(K_POWER_ACTION, "")
        save_setting(K_POWER_DEADLINE, "")
        return "busy"
    prazo = cfg[K_POWER_DEADLINE]
    try:
        prazo_vencido = bool(prazo) and time.time() >= float(prazo)
    except (TypeError, ValueError):
        prazo_vencido = False
    if not prazo_vencido:
        return "waiting_power"
    save_setting(K_POWER_ACTION, "")
    save_setting(K_POWER_DEADLINE, "")
    save_setting(K_AFTER, "none")
    if before_power is not None:
        before_power()
    power_fn = power if power is not None else execute_power_action
    result = _invoke_power_action(power_fn, acao)
    if not result.ok:
        msg = _format_power_error(acao, result)
        save_setting(K_POWER_ERROR, msg)
        print(f"[FILA] Falha ao executar ação de energia ({acao}): {msg}", flush=True)
        notifier("Banido Studio: falha na ação de energia", msg)
    else:
        save_setting(K_POWER_ERROR, "")
    return "power"


def _dispatch_next_item(
    conn: sqlite3.Connection,
    item: dict[str, Any],
    cfg: Mapping[str, str],
    now: datetime,
    launcher: Callable[..., Any],
) -> str:
    start_at = cfg[K_START_AT]
    if start_at:
        if has_future_start_at(start_at, now=now):
            return "waiting_time"
        save_setting(K_START_AT, "")
    video = get_video_by_id(item["video_id"], include_data=False) or {}
    try:
        resp = launcher(
            video_id=item["video_id"],
            mode="full",
            manual_game=video.get("game_name") or "",
            engine=item["engine"] or "gemini",
            custom_model=item["model"] or "",
            extra_context=video.get("session_context") or "",
            normalize_audio=bool(item["normalize_audio"]),
            separate_tracks=None if item["separate_tracks"] is None else bool(item["separate_tracks"]),
            notify_end=False,
        )
    except HTTPException as e:
        if e.status_code == 409:
            return "busy"
        resp = {"error": str(e.detail)}
    except Exception as e:
        resp = {"error": str(e)}
    if resp.get("job_id") and not resp.get("already_running"):
        conn.execute(
            "UPDATE process_queue SET status = ?, job_id = ? WHERE id = ?",
            (RUNNING, resp["job_id"], item["id"]),
        )
    else:
        conn.execute(
            "UPDATE process_queue SET status = ?, error = ?, finished_at = ? WHERE id = ?",
            (
                FAILED,
                resp.get("error") or resp.get("message") or "Não foi possível iniciar.",
                now_str(),
                item["id"],
            ),
        )
    conn.commit()
    return "started"


def _finalize_batch(
    itens: list[dict[str, Any]],
    cfg: Mapping[str, str],
    notifier: Callable[[str, str], Any],
) -> str:
    if cfg[K_ACTIVE] != "1":
        return "idle"
    save_setting(K_ACTIVE, "")
    save_setting(K_PAUSED, "")
    inicio = cfg[K_ROUND_START]
    feitos = 0
    falhas = 0
    for item in itens:
        if inicio and (item.get("finished_at") or "") < inicio:
            continue
        if item["status"] == DONE:
            feitos += 1
        elif item["status"] == FAILED:
            falhas += 1
    if feitos + falhas == 0:
        # A fila foi esvaziada à mão (itens removidos antes de começar): nada rodou,
        # então não há o que avisar e o PC NÃO pode suspender nem desligar.
        save_setting(K_AFTER, "none")
        return "idle"
    depois = cfg[K_AFTER]
    texto = f"{feitos} vídeo(s) concluído(s) e {falhas} com falha."
    if depois in ("sleep", "shutdown"):
        nome = "suspender" if depois == "sleep" else "desligar"
        texto += f" O PC vai {nome} em 1 minuto. Para cancelar, abra o Banido Studio e use o botão Cancelar."
        save_setting(K_POWER_ACTION, depois)
        save_setting(K_POWER_DEADLINE, str(time.time() + POWER_GRACE_SEC))
    notifier("Banido Studio: fila concluída", texto)
    return "finished"


def tick(
    now: datetime | None = None,
    launcher: Callable[..., Any] | None = None,
    power: Callable[[str], Any] | None = None,
    notifier: Callable[[str, str], Any] = notifications.notify_async,
    active_video_ids: Callable[[], Any] | None = None,
    before_power: Callable[[], Any] | None = None,
) -> str:
    """Um passo do agendador. Devolve o que fez (útil nos testes): idle, paused, waiting_time, busy, started, finished, waiting_power, power."""
    global _active_ticks
    from app import updater, worker_control

    with _maintenance_cond:
        if _maintenance_pause_count > 0:
            return "busy"
        _active_ticks += 1

    try:
        if updater.is_update_in_progress():
            return "busy"

        now = now or datetime.now()
        launcher = launcher or worker_control.launch_worker_subprocess
        worker_control.reconcile_worker_processes()
        if active_video_ids:
            ativos = set(active_video_ids())
        else:
            with worker_control.PROCESS_LOCK:
                ativos = set(worker_control.ACTIVE_PROCESSES.keys())

        with _lock:
            conn = get_connection()
            try:
                ensure_table(conn=conn)
                _finish_running_items(ativos, conn=conn)

                cfg = get_settings(_TICK_SETTING_KEYS, defaults={K_AFTER: "none"}, conn=conn)
                itens = _list_items(conn)

                if cfg[K_POWER_ACTION]:
                    return _handle_pending_power(
                        cfg=cfg,
                        ativos=ativos,
                        itens=itens,
                        power=power,
                        notifier=notifier,
                        before_power=before_power,
                    )

                if ativos:
                    return "busy"

                aguardando = [i for i in itens if i["status"] == WAITING]
                if aguardando:
                    if cfg[K_PAUSED] == "1":
                        return "paused"
                    return _dispatch_next_item(
                        conn=conn,
                        item=aguardando[0],
                        cfg=cfg,
                        now=now,
                        launcher=launcher,
                    )

                return _finalize_batch(itens=itens, cfg=cfg, notifier=notifier)
            finally:
                conn.close()
    finally:
        with _maintenance_cond:
            _active_ticks -= 1
            if _active_ticks == 0:
                _maintenance_cond.notify_all()


_scheduler_started = False


def _scheduler_step(
    wake_hold: WakeHoldController,
    tick_fn: Callable[..., str] | None = None,
) -> str | None:
    if is_scheduler_paused_for_maintenance():
        return None
    try:
        if tick_fn is None:
            state = tick(before_power=wake_hold.release)
        else:
            state = tick_fn()
    except Exception as e:  # o agendador nunca pode morrer por um erro isolado
        wake_hold.release()
        print(f"[FILA] Erro no agendador: {type(e).__name__}", flush=True)
        return None
    wake_hold.sync(state == "waiting_time")
    return state


def start_scheduler() -> None:
    """Liga a thread que chama tick() a cada poucos segundos. Chamada uma vez no início do servidor."""
    global _scheduler_started
    if _scheduler_started:
        return
    _scheduler_started = True
    recover_on_start()

    def _loop() -> None:
        wake_hold = WakeHoldController()
        try:
            while True:
                _scheduler_step(wake_hold)
                time.sleep(TICK_SEC)
        finally:
            wake_hold.release()

    threading.Thread(target=_loop, name="banido-fila", daemon=True).start()
