"""Peças comuns aos provedores: acompanhamento de progresso, erros definitivos e interface LLMProvider."""

from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
import re
import time
import threading
from pathlib import Path
from typing import Any, Protocol
from collections.abc import Iterable, Iterator, Callable

from app.ai.parsing import call_with_schema_retry


def _ai_progress_pct(json_chars: int) -> float:
    """Calcula a porcentagem de progresso (0.94 a 0.98) proporcional ao volume de JSON recebido."""
    return min(0.98, 0.94 + min(0.04, json_chars / 20000.0))


def _start_ai_heartbeat(
    tag: str,
    model_name: str,
    t0: float,
    state: dict[str, Any],
    stop_event: threading.Event,
    progress_callback: Callable[[str, float], None] | None = None,
    interval_sec: float = 15.0,
) -> threading.Thread:
    """
    Thread leve de acompanhamento: enquanto a API está processando o prompt (thinking / fila)
    ou se ficar mais de 15s entre pacotes, registra o tempo decorrido nos logs e na barra de progresso
    para que o usuário sempre saiba que o processo está vivo e aguardando resposta.
    """

    def _loop():
        while not stop_event.wait(interval_sec):
            elapsed = time.time() - t0
            mins, secs = int(elapsed // 60), int(elapsed % 60)
            elapsed_str = f"{mins}m {secs:02d}s" if mins > 0 else f"{secs}s"
            json_chars = state.get("json_chars", 0)
            think_chars = state.get("think_chars", 0)
            last_chunk_t = state.get("last_chunk_t", 0.0)

            if json_chars == 0 and think_chars == 0:
                print(
                    f"[{tag}] ⏳ Aguardando primeiro pacote de '{model_name}'... "
                    f"({elapsed_str} decorridos | API processando transcrição/raciocínio)",
                    flush=True,
                )
                if progress_callback:
                    pct = min(0.95, 0.92 + (elapsed / 600.0) * 0.03)
                    progress_callback(f"Aguardando resposta da IA ({model_name})... {elapsed_str}", pct)
            elif (time.time() - last_chunk_t) >= interval_sec:
                extra = f" | {think_chars:,} chars raciocínio" if think_chars > 0 else ""
                print(
                    f"[{tag}] ⏳ Stream ativo em '{model_name}'... ({elapsed_str} | {json_chars:,} chars JSON{extra})",
                    flush=True,
                )
                if progress_callback:
                    progress_callback(
                        f"Recebendo resposta da IA ({model_name}): {json_chars:,} chars ({elapsed_str})",
                        _ai_progress_pct(json_chars),
                    )

    th = threading.Thread(target=_loop, daemon=True)
    th.start()
    return th


@dataclass
class _AIStreamSession:
    """Sessão leve de streaming: rastreia contadores, primeiro pacote e limitação de progresso."""

    tag: str
    model_name: str
    t0: float
    state: dict[str, Any]
    progress_callback: Callable[[str, float], None] | None = None
    progress_interval_sec: float = 5.0
    provider_label: str = "IA"
    first_packet_logged: bool = False
    last_progress_log: float = 0.0

    def record_chunk(self, json_chars: int = 0, think_chars: int = 0, now_t: float | None = None) -> None:
        """Atualiza contadores do stream, registra o primeiro pacote (0.94) e limita atualizações a 5s."""
        if json_chars <= 0 and think_chars <= 0:
            return
        ts = time.time() if now_t is None else now_t
        self.state["json_chars"] += json_chars
        self.state["think_chars"] += think_chars
        self.state["last_chunk_t"] = ts

        if not self.first_packet_logged:
            self.first_packet_logged = True
            phase_lbl = (
                "raciocínio interno"
                if (self.state["think_chars"] > 0 and self.state["json_chars"] == 0)
                else "resposta JSON"
            )
            print(
                f"[{self.tag}] ⚡ Primeiro pacote ({phase_lbl}) recebido de '{self.model_name}' "
                f"em {ts - self.t0:.1f}s! Recebendo em tempo real...",
                flush=True,
            )
            self.last_progress_log = ts
            if self.progress_callback:
                self.progress_callback(f"{self.provider_label} ({self.model_name}) respondendo em tempo real...", 0.94)
        elif (ts - self.last_progress_log) >= self.progress_interval_sec:
            self.last_progress_log = ts
            extra_think = f" + {self.state['think_chars']:,} chars raciocínio" if self.state["think_chars"] > 0 else ""
            print(
                f"[{self.tag}] 📥 Recebendo de '{self.model_name}': "
                f"{self.state['json_chars']:,} chars JSON{extra_think} ({ts - self.t0:.0f}s)",
                flush=True,
            )
            if self.progress_callback:
                self.progress_callback(
                    f"Recebendo JSON da {self.provider_label} ({self.model_name}): {self.state['json_chars']:,} chars...",
                    _ai_progress_pct(self.state["json_chars"]),
                )


@contextmanager
def _ai_heartbeat_session(
    tag: str,
    model_name: str,
    progress_callback: Callable[[str, float], None] | None = None,
    interval_sec: float = 15.0,
    progress_interval_sec: float = 5.0,
    provider_label: str | None = None,
) -> Iterator[_AIStreamSession]:
    """Inicia a thread de heartbeat na entrada e garante seu encerramento limpo em finally."""
    t0 = time.time()
    state: dict[str, Any] = {"json_chars": 0, "think_chars": 0, "last_chunk_t": 0.0}
    stop_event = threading.Event()
    hb_thread = _start_ai_heartbeat(
        tag,
        model_name,
        t0,
        state,
        stop_event,
        progress_callback=progress_callback,
        interval_sec=interval_sec,
    )
    session = _AIStreamSession(
        tag,
        model_name,
        t0,
        state,
        progress_callback,
        progress_interval_sec,
        provider_label or tag,
    )
    try:
        yield session
    finally:
        stop_event.set()
        hb_thread.join(timeout=1.0)


def _log_analysis_summary(tag: str, data: dict[str, Any]) -> None:
    """Imprime o resumo padrão de conclusão com jogo principal, capítulos, assuntos e highlights."""
    print(
        f"[{tag}] ✅ Análise concluída! "
        f"Jogo: {data.get('main_game')} | Capítulos: {len(data.get('chapters', []))} | "
        f"Assuntos: {len(data.get('topics', []))} | Highlights: {len(data.get('highlights', []))}",
        flush=True,
    )


_NON_RETRYABLE_STATUS_RE = re.compile(r"\b40[13]\b")


def _is_non_retryable_ai_error(err: Exception) -> bool:
    """Retorna True para erros definitivos (chave inválida, permissão negada, conta bloqueada)."""
    msg = str(err or "").lower()
    if _NON_RETRYABLE_STATUS_RE.search(msg):
        return True
    fatal_tokens = (
        "api_key_invalid",
        "invalid api key",
        "invalid_api_key",
        "unauthorized",
        "permission_denied",
        "permission denied",
        "authentication",
        "invalid x-api-key",
        "account suspended",
        "billing",
    )
    return any(tok in msg for tok in fatal_tokens)


def _run_with_model_fallbacks(
    tag: str,
    provider_name: str,
    primary_model: str,
    fallback_models: Iterable[str],
    invoke_model: Callable[[str, str | None], dict[str, Any]],
    progress_callback: Callable[[str, float], None] | None = None,
) -> dict[str, Any]:
    """Executa o modelo primário com retentativa de esquema e tenta fallbacks em falhas transitórias."""
    try:
        return call_with_schema_retry(partial(invoke_model, primary_model), tag=tag)
    except Exception as e:
        print(f"[{tag}] ❌ Falha no modelo '{primary_model}': {e}", flush=True)
        if _is_non_retryable_ai_error(e):
            print(
                f"[{tag}] ⛔ Erro definitivo de autenticação/permissão; fallback cancelado imediatamente.", flush=True
            )
            raise e
        for fb in fallback_models:
            if fb == primary_model:
                continue
            print(f"[{tag}] 🔄 Tentando fallback automático para '{fb}'...", flush=True)
            if progress_callback:
                progress_callback(f"Tentando fallback automático {provider_name}: {fb}...", 0.92)
            try:
                return call_with_schema_retry(partial(invoke_model, fb), tag=tag)
            except Exception as fb_err:
                print(f"[{tag}] ❌ Fallback '{fb}' também falhou: {fb_err}", flush=True)
                if _is_non_retryable_ai_error(fb_err):
                    raise fb_err
        raise e


class LLMProvider(Protocol):
    """Contrato comum dos provedores de IA que analisam a transcrição automaticamente."""

    name: str

    def analyze(
        self,
        transcript_text: str,
        mosaic_jpg_path: Path | None = None,
        duration_sec: float | None = None,
        progress_callback: Callable[[str, float], None] | None = None,
        extra_mosaic_paths: list | None = None,
    ) -> dict[str, Any]: ...
