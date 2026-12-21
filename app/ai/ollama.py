"""IA local opcional via Ollama (B11). Roda no PC, sem chave e sem enviar a transcrição para a nuvem.

Analogia: cozinhar em casa é mais privado e não tem custo por refeição, mas o chef do restaurante
(Gemini/NVIDIA) costuma cozinhar melhor. A nuvem continua sendo o padrão; esta é uma opção.

Pontos de cuidado (GPU de 8 GB):
- Whisper e SpeechBrain já foram liberados da VRAM antes desta etapa; ainda assim chamamos uma limpeza extra.
- O Ollama descarrega o modelo ao terminar (`keep_alive: 0`), para a VRAM voltar ao próximo vídeo.
- O contexto padrão do Ollama (2.048 tokens) cortaria a transcrição; calculamos `num_ctx` pelo tamanho dela.
"""
import gc
import ipaddress
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from app.ai.base import _start_ai_heartbeat
from app.ai.parsing import call_with_schema_retry, parse_ai_json_response
from app.ai.prompt import SYSTEM_PROMPT
from app.ai.schema import get_structure_temperature
from app.ai.tokens import estimate_tokens

DEFAULT_URL = "http://127.0.0.1:11434"
OUTPUT_RESERVE = 4096
MIN_CTX = 8192
DEFAULT_CTX_MAX = 32768
CHAT_TIMEOUT_SEC = 3600.0   # modelo local em GPU de 8 GB pode levar muitos minutos

_RFC1918_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
)


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Bloqueia qualquer redirecionamento HTTP 3xx para evitar SSRF via redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            "Redirecionamento HTTP não permitido para o Ollama",
            headers,
            fp,
        )


_OLLAMA_OPENER = urllib.request.build_opener(_NoRedirectHandler())


def validate_ollama_url(raw: str) -> Tuple[Optional[str], Optional[str]]:
    """Valida e normaliza a origem base do Ollama.

    Aceita apenas http:// ou https:// apontando para localhost, loopback ou IP privado
    de LAN (RFC 1918), com porta opcional (1-65535), sem credenciais, caminho não vazio,
    query string ou fragmento. Devolve (url_normalizada, mensagem_de_erro).
    """
    text = (raw or "").strip()
    if not text:
        return None, "informe um endereço começando com http:// ou https://."
    if any(ch.isspace() or ord(ch) < 32 for ch in text):
        return None, "o endereço não pode conter espaços ou caracteres de controle."

    try:
        parsed = urllib.parse.urlparse(text)
    except ValueError:
        return None, "endereço inválido."

    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None, "comece com http:// ou https://."

    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        return None, "não use usuário ou senha no endereço do Ollama."

    if parsed.params or parsed.query or parsed.fragment or any(ch in text for ch in ("?", "#", ";")):
        return None, "use apenas o endereço base (sem parâmetros de consulta ou fragmento)."

    if parsed.path not in ("", "/"):
        return None, "use apenas o endereço base, sem caminho extra (exemplo: http://127.0.0.1:11434)."

    if parsed.netloc.endswith(":"):
        return None, "porta inválida (use um número de 1 a 65535)."

    try:
        port = parsed.port
    except ValueError:
        return None, "porta inválida (use um número de 1 a 65535)."
    if port is not None and not (1 <= port <= 65535):
        return None, "porta inválida (use um número de 1 a 65535)."

    host = (parsed.hostname or "").strip().lower()
    if not host:
        return None, "informe o host do Ollama (exemplo: http://127.0.0.1:11434)."

    if host == "localhost":
        host_out = "localhost"
    else:
        if "%" in host:
            return None, "use localhost ou um endereço IP local (loopback ou rede local privada)."
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            return None, "use apenas localhost ou um IP local (loopback ou rede local privada)."

        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped

        if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
            return None, "endereço IP não permitido (link-local, multicast ou não especificado)."

        is_rfc1918 = isinstance(ip, ipaddress.IPv4Address) and any(ip in net for net in _RFC1918_NETWORKS)
        if not (ip.is_loopback or is_rfc1918):
            return None, "use apenas localhost, loopback ou IP privado de rede local (10.x, 172.16-31.x, 192.168.x)."

        host_out = f"[{ip.compressed}]" if ip.version == 6 else ip.compressed

    origin = f"{scheme}://{host_out}"
    if port is not None:
        origin = f"{origin}:{port}"
    return origin, None


def get_base_url() -> str:
    raw = os.getenv("BANIDO_OLLAMA_URL", "")
    normalized, err = validate_ollama_url(raw)
    return normalized if not err and normalized else DEFAULT_URL


def get_ctx_max() -> int:
    try:
        value = int(os.getenv("BANIDO_OLLAMA_CTX_MAX", "").strip())
        if 4096 <= value <= 262144:
            return value
    except ValueError:
        pass
    return DEFAULT_CTX_MAX


def free_gpu_memory() -> None:
    """Limpeza extra antes de pedir VRAM ao Ollama. Sem PyTorch ou GPU, não faz nada."""
    gc.collect()
    try:
        import torch
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def ollama_status(timeout: float = 2.0) -> Dict[str, Any]:
    """Ollama está aberto? Quais modelos já foram baixados? Nunca levanta erro."""
    base = get_base_url()
    try:
        with _OLLAMA_OPENER.open(f"{base}/api/tags", timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("models", []), list):
            return {"running": False, "url": base, "models": [], "error": "Resposta inválida do Ollama."}
        names = sorted(
            str(m.get("name"))
            for m in data.get("models", [])
            if isinstance(m, dict) and m.get("name")
        )
        return {"running": True, "url": base, "models": [{"value": n, "label": n} for n in names]}
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            return {"running": False, "url": base, "models": [], "error": f"Redirecionamento HTTP ({e.code}) bloqueado."}
        return {"running": False, "url": base, "models": [], "error": f"Ollama respondeu HTTP {e.code}."}
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        return {"running": False, "url": base, "models": [], "error": "Não foi possível conectar ao Ollama."}
    except (ValueError, TypeError, KeyError):
        return {"running": False, "url": base, "models": [], "error": "Resposta inválida do Ollama."}
    except Exception:
        return {"running": False, "url": base, "models": [], "error": "Falha ao consultar o Ollama."}


def compute_num_ctx(transcript_text: str) -> int:
    """Tamanho de contexto pedido ao Ollama: transcrição + instruções + espaço da resposta, em múltiplos de 1024."""
    needed = estimate_tokens(SYSTEM_PROMPT) + estimate_tokens(transcript_text) + OUTPUT_RESERVE
    ctx = max(MIN_CTX, -(-needed // 1024) * 1024)
    limit = get_ctx_max()
    if ctx > limit:
        raise RuntimeError(
            f"A transcrição (cerca de {needed:,} tokens) é grande demais para a IA local (limite configurado: {limit:,}). "
            "Use Gemini ou NVIDIA para esta sessão."
        )
    return ctx


def _chat(base: str, payload: Dict[str, Any]) -> str:
    normalized, err = validate_ollama_url(base)
    if err or not normalized:
        raise RuntimeError(f"Endereço do Ollama inválido: {err}")
    req = urllib.request.Request(
        f"{normalized}/api/chat", data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with _OLLAMA_OPENER.open(req, timeout=CHAT_TIMEOUT_SEC) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if 300 <= e.code < 400:
            raise RuntimeError(f"O servidor Ollama em {normalized} tentou redirecionar (HTTP {e.code}), o que não é permitido.")
        if e.code == 404:
            raise RuntimeError(f"O modelo '{payload['model']}' não está baixado no Ollama. Baixe com: ollama pull {payload['model']}")
        raise RuntimeError(f"Ollama respondeu erro HTTP {e.code}.")
    except (urllib.error.URLError, ConnectionError, TimeoutError):
        raise RuntimeError(f"Não consegui falar com o Ollama em {normalized}. Confira se ele está instalado e aberto.")
    except (ValueError, TypeError):
        raise RuntimeError(f"Resposta inválida do Ollama em {normalized}.")
    if not isinstance(data, dict):
        raise RuntimeError(f"Resposta inválida do Ollama em {normalized}.")
    return str((data.get("message") or {}).get("content") or "").strip()


def analyze_with_ollama(
    transcript_text: str,
    model_name: str,
    duration_sec: Optional[float] = None,
    progress_callback: Optional[Callable[[str, float], None]] = None,
) -> Dict[str, Any]:
    if not model_name:
        raise RuntimeError("Escolha um modelo do Ollama nas opções avançadas.")
    free_gpu_memory()
    base = get_base_url()
    num_ctx = compute_num_ctx(transcript_text)
    base_messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": transcript_text},
    ]
    print(f"[IA OLLAMA] Enviando ≈ {estimate_tokens(transcript_text):,} tokens para '{model_name}' (contexto {num_ctx:,}) em {base}...", flush=True)
    if progress_callback:
        progress_callback(f"Enviando transcrição para a IA local ({model_name})...", 0.92)

    def _single(correction_note: Optional[str]) -> Dict[str, Any]:
        messages = list(base_messages)
        if correction_note:
            messages.append({"role": "user", "content": correction_note})
        payload = {
            "model": model_name, "messages": messages, "stream": False, "format": "json",
            "keep_alive": 0,  # descarrega o modelo ao terminar, devolvendo a VRAM
            "options": {"temperature": get_structure_temperature(), "num_ctx": num_ctx},
        }
        t0 = time.time()
        state: Dict[str, Any] = {"json_chars": 0, "think_chars": 0, "last_chunk_t": 0.0}
        stop = threading.Event()
        hb = _start_ai_heartbeat("IA OLLAMA", model_name, t0, state, stop, progress_callback=progress_callback, interval_sec=15.0)
        try:
            text = _chat(base, payload)
        finally:
            stop.set()
            hb.join(timeout=1.0)
        print(f"[IA OLLAMA] Resposta de '{model_name}' em {time.time() - t0:.1f}s ({len(text):,} chars). Validando JSON...", flush=True)
        return parse_ai_json_response(text, duration_sec=duration_sec, strict=True)

    return call_with_schema_retry(_single, tag="IA OLLAMA")


class OllamaProvider:
    name = "ollama"

    def __init__(self, model_name: str):
        self.model_name = model_name

    def analyze(self, transcript_text, mosaic_jpg_path: Optional[Path] = None, duration_sec=None,
                progress_callback=None, extra_mosaic_paths=None):
        # Modelo local recebe só texto: o mosaico é ignorado, como na NVIDIA.
        return analyze_with_ollama(
            transcript_text, self.model_name, duration_sec=duration_sec, progress_callback=progress_callback,
        )
