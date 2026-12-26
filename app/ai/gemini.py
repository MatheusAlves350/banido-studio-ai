"""Provedor Google Gemini."""

import time
from pathlib import Path
from typing import Any
from collections.abc import Callable

from app.model_catalog import DEFAULT_GOOGLE_MODEL, get_fallback_models
from app.ai.base import _ai_heartbeat_session, _log_analysis_summary, _run_with_model_fallbacks
from app.ai.parsing import parse_ai_json_response
from app.ai.schema import get_structure_temperature
from app.ai.prompt import SYSTEM_PROMPT

# Tempo máximo de uma chamada ao Gemini (em segundos). Sem isso, se a conexão ficar muda no meio
# da resposta, o processamento (e a fila inteira) fica esperando para sempre.
GEMINI_TIMEOUT_SEC = 15 * 60


def make_gemini_client(api_key: str, timeout_sec: float = GEMINI_TIMEOUT_SEC):
    """Cria o cliente do Gemini com tempo limite. SDKs antigos sem `timeout` caem no cliente simples."""
    from google import genai
    from google.genai import types

    try:
        return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_sec * 1000)))
    except (TypeError, AttributeError, ValueError):
        return genai.Client(api_key=api_key)


def analyze_with_google_gemini_single(
    client,
    contents,
    safety_settings,
    model_name: str,
    duration_sec: float | None = None,
    progress_callback: Callable[[str, float], None] | None = None,
    correction_note: str | None = None,
) -> dict[str, Any]:
    from google.genai import types

    if correction_note:
        contents = list(contents) + [correction_note]
    cfg = types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        response_mime_type="application/json",
        safety_settings=safety_settings,
        temperature=get_structure_temperature(),
    )

    text_parts: list[str] = []
    usage_meta = None

    with _ai_heartbeat_session(
        "IA GEMINI", model_name, progress_callback=progress_callback, provider_label="IA"
    ) as session:
        # Confere ANTES se o SDK tem streaming. Antes, um AttributeError qualquer dentro do laço
        # jogava fora o texto já recebido e repetia a chamada inteira (paga) sem streaming.
        if hasattr(client.models, "generate_content_stream"):
            stream = client.models.generate_content_stream(model=model_name, contents=contents, config=cfg)
            for chunk in stream:
                now_t = time.time()
                if getattr(chunk, "usage_metadata", None) is not None:
                    usage_meta = chunk.usage_metadata

                chunk_json = 0
                chunk_think = 0
                candidates = getattr(chunk, "candidates", None) or []
                if (
                    candidates
                    and getattr(candidates[0], "content", None)
                    and getattr(candidates[0].content, "parts", None)
                ):
                    for part in candidates[0].content.parts:
                        p_txt = getattr(part, "text", None) or ""
                        if not p_txt:
                            continue
                        if getattr(part, "thought", False):
                            chunk_think += len(p_txt)
                        else:
                            text_parts.append(p_txt)
                            chunk_json += len(p_txt)
                else:
                    c_txt = ""
                    try:
                        c_txt = chunk.text or ""
                    except Exception:
                        c_txt = ""
                    if c_txt:
                        text_parts.append(c_txt)
                        chunk_json += len(c_txt)

                session.record_chunk(json_chars=chunk_json, think_chars=chunk_think, now_t=now_t)
            raw_text = "".join(text_parts).strip()
        else:
            # SDK sem generate_content_stream: fallback síncrono mantendo heartbeat ativo
            print(
                f"[IA GEMINI] Streaming indisponível nesta versão do SDK; usando chamada padrão em '{model_name}'...",
                flush=True,
            )
            response = client.models.generate_content(model=model_name, contents=contents, config=cfg)
            usage_meta = getattr(response, "usage_metadata", None)
            raw_text = (response.text or "").strip()

    if not raw_text:
        raise RuntimeError(f"Resposta vazia retornada pelo modelo {model_name}.")

    elapsed = time.time() - session.t0
    token_info = ""
    if usage_meta is not None:
        p_tok = getattr(usage_meta, "prompt_token_count", None)
        c_tok = getattr(usage_meta, "candidates_token_count", None)
        t_tok = getattr(usage_meta, "thoughts_token_count", None)
        parts_tok = []
        if p_tok is not None:
            parts_tok.append(f"in={p_tok:,}")
        if t_tok:
            parts_tok.append(f"think={t_tok:,}")
        if c_tok is not None:
            parts_tok.append(f"out={c_tok:,}")
        if parts_tok:
            token_info = f" | Tokens: {' / '.join(parts_tok)}"

    print(
        f"[IA GEMINI] ✅ Stream finalizado de '{model_name}' em {elapsed:.1f}s ({len(raw_text):,} chars JSON{token_info}). Validando JSON...",
        flush=True,
    )
    data = parse_ai_json_response(raw_text, duration_sec=duration_sec, strict=True)
    _log_analysis_summary("IA GEMINI", data)
    return data


def analyze_with_google_gemini(
    api_key: str,
    transcript_text: str,
    mosaic_jpg_path: Path | None = None,
    model_name: str = DEFAULT_GOOGLE_MODEL,
    duration_sec: float | None = None,
    progress_callback: Callable[[str, float], None] | None = None,
    extra_mosaic_paths: list[Path] | None = None,
) -> dict[str, Any]:
    from google.genai import types
    from PIL import Image

    client = make_gemini_client(api_key)

    safety_settings = [
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT, threshold=types.HarmBlockThreshold.BLOCK_NONE
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH, threshold=types.HarmBlockThreshold.BLOCK_NONE
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT, threshold=types.HarmBlockThreshold.BLOCK_NONE
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT, threshold=types.HarmBlockThreshold.BLOCK_NONE
        ),
    ]

    contents: list[Any] = []
    mosaic_info = "sem mosaico"
    if mosaic_jpg_path and mosaic_jpg_path.exists():
        try:
            mosaic_kb = mosaic_jpg_path.stat().st_size / 1024.0
            with Image.open(mosaic_jpg_path) as img:
                img.load()
                contents.append(img.copy())
            contents.append(
                "Aqui está a folha de contato (mosaico 4x4 com 16 cenas e timestamps HH:MM:SS) para você identificar o jogo principal e eventuais trocas de jogo (other_games):"
            )
            mosaic_info = f"mosaico {mosaic_jpg_path.name} ({mosaic_kb:.0f} KB)"
            print(f"[IA GEMINI] Mosaico visual 4x4 anexado ({mosaic_jpg_path.name}, {mosaic_kb:.0f} KB).", flush=True)
        except Exception as e:
            print(f"[IA GEMINI] Aviso: não foi possível carregar mosaico: {e}", flush=True)

    for extra in extra_mosaic_paths or []:
        try:
            with Image.open(extra) as img:
                img.load()
                contents.append(img.copy())
            contents.append(
                f"Mosaico adicional ({extra.stem.split('_mosaic_')[-1]}): mesma folha de contato, com os timestamps HH:MM:SS de cada cena. Use para conferir trocas de jogo (other_games)."
            )
        except Exception as e:
            print(f"[IA GEMINI] Aviso: mosaico adicional {extra.name} ignorado: {e}", flush=True)

    if extra_mosaic_paths:
        mosaic_info += f" + {len(extra_mosaic_paths)} adicional(is)"

    contents.append(transcript_text)
    est_tokens = max(1, len(transcript_text) // 4)
    print(
        f"[IA GEMINI] Enviando transcrição ({len(transcript_text):,} chars ≈ {est_tokens:,} tokens | {mosaic_info}) "
        f"para o modelo '{model_name}' (streaming + acompanhamento ao vivo)...",
        flush=True,
    )
    if progress_callback:
        progress_callback(f"Enviando transcrição ({est_tokens:,} tokens) para {model_name}...", 0.92)

    return _run_with_model_fallbacks(
        tag="IA GEMINI",
        provider_name="Gemini",
        primary_model=model_name,
        fallback_models=get_fallback_models("google"),
        invoke_model=lambda m, note: analyze_with_google_gemini_single(
            client,
            contents,
            safety_settings,
            m,
            duration_sec=duration_sec,
            progress_callback=progress_callback,
            correction_note=note,
        ),
        progress_callback=progress_callback,
    )


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model_name: str = DEFAULT_GOOGLE_MODEL):
        self.api_key = api_key
        self.model_name = model_name

    def analyze(
        self, transcript_text, mosaic_jpg_path=None, duration_sec=None, progress_callback=None, extra_mosaic_paths=None
    ):
        return analyze_with_google_gemini(
            self.api_key,
            transcript_text,
            mosaic_jpg_path=mosaic_jpg_path,
            model_name=self.model_name,
            duration_sec=duration_sec,
            progress_callback=progress_callback,
            extra_mosaic_paths=extra_mosaic_paths,
        )


def generate_text_gemini(api_key: str, model_name: str, system: str, user: str, temperature: float) -> str:
    """Chamada curta, só texto, sem mosaico (usada para refazer um título). Devolve o texto puro."""
    from google.genai import types

    client = make_gemini_client(api_key)
    cfg = types.GenerateContentConfig(system_instruction=system, temperature=temperature)
    response = client.models.generate_content(model=model_name, contents=user, config=cfg)
    return (response.text or "").strip()
