"""Aviso claro quando a transcrição passa do limite do modelo escolhido (issue #128)."""

from app.ai.tokens import explain_ai_failure, warn_if_over_limit

GRANDE = "fala " * 140_000  # ~700 mil caracteres, ~175 mil tokens
PEQUENA = "fala " * 1_000


def test_transcricao_grande_na_nvidia_explica_a_causa():
    msg = explain_ai_failure("HTTP 400 Bad Request", GRANDE, "nvidia", "meta/llama-3.1-70b-instruct")
    assert "grande demais" in msg
    assert "Reanalisar IA" in msg
    assert "128.000" in msg


def test_erro_comum_com_transcricao_pequena_nao_ganha_explicacao():
    assert explain_ai_failure("HTTP 503 Service Unavailable", PEQUENA, "nvidia") == ""


def test_texto_do_erro_de_contexto_tambem_dispara_a_explicacao():
    erro = "This model's maximum context length is 8192 tokens"
    assert "grande demais" in explain_ai_failure(erro, PEQUENA, "nvidia")


def test_gemini_aguenta_sessao_longa():
    assert explain_ai_failure("timeout", GRANDE, "gemini", "gemini-2.5-pro") == ""
    assert warn_if_over_limit(GRANDE, "gemini", "gemini-2.5-pro") == ""


def test_aviso_no_log_antes_de_enviar():
    linha = warn_if_over_limit(GRANDE, "nvidia")
    assert linha.startswith("[AVISO IA]")
    assert warn_if_over_limit(PEQUENA, "nvidia") == ""
