"""Gemini: tempo limite no cliente e streaming sem repetir a chamada paga quando algo falha no meio."""

import sys
import types as pytypes

import pytest

import app.ai.gemini as g


def _instalar_sdk_falso(monkeypatch, client_cls, http_options_cls=None):
    """Coloca um `google.genai` de mentira no lugar do SDK real (os testes rodam sem internet)."""
    google_mod = pytypes.ModuleType("google")
    genai_mod = pytypes.ModuleType("google.genai")
    types_mod = pytypes.ModuleType("google.genai.types")

    class HttpOptions:
        def __init__(self, timeout=None):
            self.timeout = timeout

    class GenerateContentConfig:
        def __init__(self, **kw):
            self.kw = kw

    types_mod.HttpOptions = http_options_cls or HttpOptions
    types_mod.GenerateContentConfig = GenerateContentConfig
    genai_mod.Client = client_cls
    genai_mod.types = types_mod
    google_mod.genai = genai_mod
    monkeypatch.setitem(sys.modules, "google", google_mod)
    monkeypatch.setitem(sys.modules, "google.genai", genai_mod)
    monkeypatch.setitem(sys.modules, "google.genai.types", types_mod)


def test_cliente_do_gemini_tem_tempo_limite(monkeypatch):
    criados = []

    class Client:
        def __init__(self, api_key, http_options=None):
            criados.append(http_options)

    _instalar_sdk_falso(monkeypatch, Client)
    g.make_gemini_client("chave")
    assert criados[0] is not None
    assert criados[0].timeout == g.GEMINI_TIMEOUT_SEC * 1000


def test_sdk_antigo_sem_timeout_continua_funcionando(monkeypatch):
    criados = []

    class Client:
        def __init__(self, api_key, **kw):
            criados.append(kw)

    class HttpOptionsAntigo:
        def __init__(self, **kw):
            raise TypeError("timeout desconhecido")

    _instalar_sdk_falso(monkeypatch, Client, HttpOptionsAntigo)
    g.make_gemini_client("chave")
    assert criados == [{}]


def test_erro_no_meio_do_stream_nao_repete_a_chamada_sem_streaming(monkeypatch):
    chamadas = {"stream": 0, "sem_stream": 0}

    class Models:
        def generate_content_stream(self, **kw):
            chamadas["stream"] += 1

            def _gerador():
                raise AttributeError("campo novo do SDK")
                yield  # pragma: no cover

            return _gerador()

        def generate_content(self, **kw):
            chamadas["sem_stream"] += 1
            raise AssertionError("não deveria refazer a chamada inteira")

    class Client:
        models = Models()

    _instalar_sdk_falso(monkeypatch, object)
    with pytest.raises(AttributeError):
        g.analyze_with_google_gemini_single(Client(), ["texto"], [], "modelo-x")
    assert chamadas == {"stream": 1, "sem_stream": 0}


def test_sdk_sem_streaming_usa_a_chamada_simples(monkeypatch):
    class Resposta:
        text = '{"main_game": "Jogo", "title_options": ["Titulo"], "chapters": [], "topics": [], "highlights": []}'
        usage_metadata = None

    class Models:
        def generate_content(self, **kw):
            return Resposta()

    class Client:
        models = Models()

    _instalar_sdk_falso(monkeypatch, object)
    monkeypatch.setattr(g, "parse_ai_json_response", lambda raw, **kw: {"raw": raw})
    out = g.analyze_with_google_gemini_single(Client(), ["texto"], [], "modelo-x")
    assert out["raw"].startswith('{"main_game"')
