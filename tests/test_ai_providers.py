"""Garante a interface e a delegação dos provedores de IA em app/ai/."""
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
