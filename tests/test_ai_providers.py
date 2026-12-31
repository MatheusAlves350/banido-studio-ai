"""Garante a interface e a delegação dos provedores de IA em app/ai/."""

import pytest

from app.ai import base as ai_base
from app.ai.gemini import GeminiProvider
from app.ai.nvidia import NvidiaProvider


def test_provedores_chamam_as_funcoes_existentes(monkeypatch):
    chamadas = []
    import app.ai.gemini as g
    import app.ai.nvidia as n

    monkeypatch.setattr(g, "analyze_with_google_gemini", lambda *a, **k: chamadas.append(("g", a, k)) or {"ok": 1})
    monkeypatch.setattr(n, "analyze_with_nvidia_nim", lambda *a, **k: chamadas.append(("n", a, k)) or {"ok": 2})
    assert GeminiProvider("chave", "modelo-g").analyze("texto", duration_sec=10.0) == {"ok": 1}
    assert NvidiaProvider("chave", "modelo-n").analyze("texto", duration_sec=10.0) == {"ok": 2}
    assert chamadas[0][1][:2] == ("chave", "texto") and chamadas[0][2]["model_name"] == "modelo-g"
    assert chamadas[1][1][:2] == ("chave", "texto") and chamadas[1][2]["model_name"] == "modelo-n"


def test_ai_progress_pct_formula_e_limites():
    assert ai_base._ai_progress_pct(0) == pytest.approx(0.94)
    assert ai_base._ai_progress_pct(400) == pytest.approx(0.96)
    assert ai_base._ai_progress_pct(800) == pytest.approx(0.98)
    assert ai_base._ai_progress_pct(100000) == pytest.approx(0.98)


def test_ai_heartbeat_session_inicia_e_encerra_em_sucesso_e_erro(monkeypatch):
    eventos = []

    class FakeThread:
        def join(self, timeout=None):
            eventos.append(("join", timeout))

    def fake_start(tag, model_name, t0, state, stop_event, progress_callback=None, interval_sec=15.0):
        eventos.append(("start", tag, model_name, interval_sec, stop_event))
        return FakeThread()

    monkeypatch.setattr(ai_base, "_start_ai_heartbeat", fake_start)

    with ai_base._ai_heartbeat_session("IA TESTE", "modelo-1") as session:
        assert session.state == {"json_chars": 0, "think_chars": 0, "last_chunk_t": 0.0}
        assert session.first_packet_logged is False
        assert session.last_progress_log == 0.0
        assert isinstance(session.t0, float)
        assert eventos[0][1:4] == ("IA TESTE", "modelo-1", 15.0)
        stop_ev_ok = eventos[0][4]
        assert not stop_ev_ok.is_set()

    assert stop_ev_ok.is_set()
    assert eventos[1] == ("join", 1.0)

    eventos.clear()
    with pytest.raises(RuntimeError, match="falha"):
        with ai_base._ai_heartbeat_session("IA TESTE", "modelo-2"):
            stop_ev_err = eventos[0][4]
            raise RuntimeError("falha")

    assert stop_ev_err.is_set()
    assert eventos[1] == ("join", 1.0)


def test_record_chunk_atualiza_contadores_e_limita_progresso_a_5s(monkeypatch, capsys):
    callbacks = []

    class FakeThread:
        def join(self, timeout=None):
            pass

    monkeypatch.setattr(ai_base, "_start_ai_heartbeat", lambda *a, **k: FakeThread())

    with ai_base._ai_heartbeat_session(
        "IA GEMINI",
        "gemini-test",
        progress_callback=lambda msg, pct: callbacks.append((msg, pct)),
        provider_label="IA",
    ) as session:
        t0 = session.t0
        # Chunk vazio não altera estado nem registra progresso
        session.record_chunk(json_chars=0, think_chars=0, now_t=t0 + 0.5)
        assert session.first_packet_logged is False
        assert callbacks == []

        # Primeiro pacote (apenas raciocínio) registra 0.94
        session.record_chunk(json_chars=0, think_chars=250, now_t=t0 + 1.0)
        assert session.first_packet_logged is True
        assert session.state == {"json_chars": 0, "think_chars": 250, "last_chunk_t": t0 + 1.0}
        assert len(callbacks) == 1 and callbacks[0][1] == 0.94

        # Antes de 5.0s: atualiza contadores mas não dispara novo callback
        session.record_chunk(json_chars=4000, think_chars=50, now_t=t0 + 4.5)
        assert session.state == {"json_chars": 4000, "think_chars": 300, "last_chunk_t": t0 + 4.5}
        assert len(callbacks) == 1

        # Após >= 5.0s: dispara callback usando _ai_progress_pct
        session.record_chunk(json_chars=6000, think_chars=0, now_t=t0 + 6.0)
        assert session.state == {"json_chars": 10000, "think_chars": 300, "last_chunk_t": t0 + 6.0}
        assert len(callbacks) == 2
        assert callbacks[1][1] == pytest.approx(ai_base._ai_progress_pct(10000))

    out = capsys.readouterr().out
    assert "Primeiro pacote (raciocínio interno)" in out
    assert "10,000 chars JSON + 300 chars raciocínio" in out


def test_log_analysis_summary_imprime_quatro_campos(capsys):
    ai_base._log_analysis_summary(
        "IA GEMINI",
        {"main_game": "Elden Ring", "chapters": [1, 2], "topics": [1], "highlights": [1, 2, 3]},
    )
    out = capsys.readouterr().out
    assert "[IA GEMINI] ✅ Análise concluída!" in out
    assert "Jogo: Elden Ring" in out
    assert "Capítulos: 2" in out
    assert "Assuntos: 1" in out
    assert "Highlights: 3" in out


def test_run_with_model_fallbacks_sucesso_primario():
    tentativas = []
    progresso = []

    res = ai_base._run_with_model_fallbacks(
        tag="IA GEMINI",
        provider_name="Gemini",
        primary_model="m-primario",
        fallback_models=["m-fb1", "m-fb2"],
        invoke_model=lambda m, note: tentativas.append((m, note)) or {"ok": m},
        progress_callback=lambda msg, pct: progresso.append((msg, pct)),
    )
    assert res == {"ok": "m-primario"}
    assert tentativas == [("m-primario", None)]
    assert progresso == []


def test_run_with_model_fallbacks_fallback_transitorio():
    tentativas = []
    progresso = []

    def invoke(model, note):
        tentativas.append(model)
        if model == "m-primario":
            raise RuntimeError("503 Service Unavailable")
        return {"ok": model}

    res = ai_base._run_with_model_fallbacks(
        tag="IA NVIDIA",
        provider_name="NVIDIA",
        primary_model="m-primario",
        fallback_models=["m-primario", "m-fb1", "m-fb2"],
        invoke_model=invoke,
        progress_callback=lambda msg, pct: progresso.append((msg, pct)),
    )
    assert res == {"ok": "m-fb1"}
    assert tentativas == ["m-primario", "m-fb1"]
    assert progresso == [("Tentando fallback automático NVIDIA: m-fb1...", 0.92)]


def test_run_with_model_fallbacks_curto_circuito_nao_retentavel():
    tentativas = []

    def invoke_primary_fatal(model, note):
        tentativas.append(model)
        raise RuntimeError("401 API_KEY_INVALID")

    with pytest.raises(RuntimeError, match="401"):
        ai_base._run_with_model_fallbacks(
            tag="IA GEMINI",
            provider_name="Gemini",
            primary_model="m-primario",
            fallback_models=["m-fb1", "m-fb2"],
            invoke_model=invoke_primary_fatal,
        )
    assert tentativas == ["m-primario"]

    # Erro não passível de retentativa em um fallback também interrompe imediatamente
    tentativas.clear()

    def invoke_fb_fatal(model, note):
        tentativas.append(model)
        if model == "m-primario":
            raise RuntimeError("503 temporary")
        raise RuntimeError("403 permission_denied")

    with pytest.raises(RuntimeError, match="403"):
        ai_base._run_with_model_fallbacks(
            tag="IA GEMINI",
            provider_name="Gemini",
            primary_model="m-primario",
            fallback_models=["m-fb1", "m-fb2"],
            invoke_model=invoke_fb_fatal,
        )
    assert tentativas == ["m-primario", "m-fb1"]


def test_run_with_model_fallbacks_relanca_erro_primario_quando_todos_falham():
    tentativas = []
    erro_primario = RuntimeError("erro primario 503")

    def invoke(model, note):
        tentativas.append(model)
        if model == "m-primario":
            raise erro_primario
        raise RuntimeError(f"falha em {model}")

    with pytest.raises(RuntimeError) as exc:
        ai_base._run_with_model_fallbacks(
            tag="IA NVIDIA",
            provider_name="NVIDIA",
            primary_model="m-primario",
            fallback_models=["m-fb1", "m-fb2"],
            invoke_model=invoke,
        )
    assert exc.value is erro_primario
    assert tentativas == ["m-primario", "m-fb1", "m-fb2"]
