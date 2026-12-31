"""Provedor NVIDIA NIM."""

import time
from typing import Any
from collections.abc import Callable

from app.model_catalog import DEFAULT_NVIDIA_MODEL, get_fallback_models
from app.ai.base import (
    _ai_heartbeat_session,
    _is_non_retryable_ai_error,
    _log_analysis_summary,
    _run_with_model_fallbacks,
)
from app.ai.parsing import parse_ai_json_response
from app.ai.schema import get_structure_temperature, TEMPERATURE_REASONING
from app.ai.prompt import SYSTEM_PROMPT


def _call_nvidia_single(
    client,
    messages,
    model_name: str,
    duration_sec: float | None = None,
    progress_callback: Callable[[str, float], None] | None = None,
    correction_note: str | None = None,
) -> dict[str, Any]:
    if correction_note:
        messages = list(messages) + [{"role": "user", "content": correction_note}]
    low = model_name.lower()
    is_reasoning_model = any(k in low for k in ("reasoning", "deepseek-r1", "kimi", "step-5", "nemotron"))

    def _invoke(use_json_format: bool, use_stream: bool):
        kwargs: dict[str, Any] = {
            "model": model_name,
            "messages": messages,
            "temperature": TEMPERATURE_REASONING if is_reasoning_model else get_structure_temperature(),
            "max_tokens": 8192 if is_reasoning_model else 4096,
            "stream": use_stream,
        }
        if use_json_format:
            kwargs["response_format"] = {"type": "json_object"}
        return client.chat.completions.create(**kwargs)

    text = ""
    with _ai_heartbeat_session(
        "IA NVIDIA", model_name, progress_callback=progress_callback, provider_label="IA NVIDIA"
    ) as session:
        try:
            if is_reasoning_model:
                stream = _invoke(use_json_format=False, use_stream=True)
            else:
                try:
                    stream = _invoke(use_json_format=True, use_stream=True)
                except Exception as fmt_err:
                    print(
                        f"[IA NVIDIA] Aviso com response_format JSON ({fmt_err}); tentando modo padrão...", flush=True
                    )
                    stream = _invoke(use_json_format=False, use_stream=True)

            text_parts: list[str] = []
            for chunk in stream:
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                if not delta:
                    continue
                r_txt = getattr(delta, "reasoning_content", None) or ""
                c_txt = getattr(delta, "content", None) or ""
                if not r_txt and not c_txt:
                    continue
                if c_txt:
                    text_parts.append(c_txt)
                session.record_chunk(json_chars=len(c_txt), think_chars=len(r_txt))

            text = "".join(text_parts).strip()
        except Exception as stream_err:
            if (
                session.state["json_chars"] > 0
                or session.state["think_chars"] > 0
                or _is_non_retryable_ai_error(stream_err)
            ):
                raise stream_err
            print(f"[IA NVIDIA] Aviso ao abrir streaming ({stream_err}); tentando chamada padrão...", flush=True)
            response = _invoke(use_json_format=False, use_stream=False)
            text = (response.choices[0].message.content or "").strip()

    print(
        f"[IA NVIDIA] ✅ Stream finalizado de '{model_name}' em {time.time() - session.t0:.1f}s ({len(text):,} chars). Validando JSON...",
        flush=True,
    )
    data = parse_ai_json_response(text, duration_sec=duration_sec, strict=True)
    _log_analysis_summary("IA NVIDIA", data)
    return data


def analyze_with_nvidia_nim(
    api_key: str,
    transcript_text: str,
    model_name: str = DEFAULT_NVIDIA_MODEL,
    duration_sec: float | None = None,
    progress_callback: Callable[[str, float], None] | None = None,
) -> dict[str, Any]:
    from openai import OpenAI

    est_tokens = max(1, len(transcript_text) // 4)
    print(
        f"[IA NVIDIA] Enviando transcrição ({len(transcript_text):,} chars ≈ {est_tokens:,} tokens) "
        f"para '{model_name}' (streaming + acompanhamento ao vivo)...",
        flush=True,
    )
    if progress_callback:
        progress_callback(f"Enviando transcrição ({est_tokens:,} tokens) para {model_name}...", 0.92)

    client = OpenAI(base_url="https://integrate.api.nvidia.com/v1", api_key=api_key, timeout=300.0)

    messages = [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": transcript_text}]

    return _run_with_model_fallbacks(
        tag="IA NVIDIA",
        provider_name="NVIDIA",
        primary_model=model_name,
        fallback_models=get_fallback_models("nvidia"),
        invoke_model=lambda m, note: _call_nvidia_single(
            client,
            messages,
            m,
            duration_sec=duration_sec,
            progress_callback=progress_callback,
            correction_note=note,
        ),
        progress_callback=progress_callback,
    )


class NvidiaProvider:
    name = "nvidia"

    def __init__(self, api_key: str, model_name: str = DEFAULT_NVIDIA_MODEL):
        self.api_key = api_key
        self.model_name = model_name

    def analyze(
        self, transcript_text, mosaic_jpg_path=None, duration_sec=None, progress_callback=None, extra_mosaic_paths=None
    ):
        # A NVIDIA NIM recebe só texto: a imagem (mosaico) é ignorada, como antes.
        return analyze_with_nvidia_nim(
            self.api_key,
            transcript_text,
            model_name=self.model_name,
            duration_sec=duration_sec,
            progress_callback=progress_callback,
        )


def generate_text_nvidia(api_key: str, model_name: str, system: str, user: str, temperature: float) -> str:
    """Chamada curta, só texto (usada para refazer um título). Devolve o texto puro."""
    from openai import OpenAI

    client = OpenAI(base_url="https://integrate.api.nvidia.com/v1", api_key=api_key, timeout=120.0)
    response = client.chat.completions.create(
        model=model_name,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        temperature=temperature,
        max_tokens=512,
    )
    return (response.choices[0].message.content or "").strip()
