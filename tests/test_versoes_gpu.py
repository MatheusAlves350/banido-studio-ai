"""Versões exatas das bibliotecas de GPU no Diagnóstico (issue #127)."""

import sys

from app import diagnostics
from app.diagnostics import cudnn_mismatch_hint, gpu_library_versions


def test_versoes_sem_importar_torch():
    antes = "torch" in sys.modules
    nomes = [n for n, _ in gpu_library_versions()]
    for esperado in ("ctranslate2", "faster-whisper", "torch", "speechbrain"):
        assert esperado in nomes
    if not antes:
        assert "torch" not in sys.modules
        assert "ctranslate2" not in sys.modules


def test_mistura_de_cudnn_gera_aviso():
    aviso = cudnn_mismatch_hint([("ctranslate2", "4.5.0"), ("torch", "2.3.1+cu121")])
    assert "cuDNN 9" in aviso and "cuDNN 8" in aviso and "0xC0000409" in aviso
    aviso2 = cudnn_mismatch_hint([("ctranslate2", "4.4.0"), ("torch", "2.5.1+cu121")])
    assert "cuDNN 8" in aviso2


def test_combinacao_compativel_nao_avisa():
    assert cudnn_mismatch_hint([("ctranslate2", "4.5.0"), ("torch", "2.5.1+cu121")]) == ""
    assert cudnn_mismatch_hint([("ctranslate2", "4.4.0"), ("torch", "2.3.1+cu121")]) == ""
    assert cudnn_mismatch_hint([("ctranslate2", "não instalado"), ("torch", "2.5.1")]) == ""


def test_relatorio_mostra_as_versoes_e_o_aviso(monkeypatch):
    monkeypatch.setattr(
        diagnostics,
        "gpu_library_versions",
        lambda: [("ctranslate2", "4.5.0"), ("torch", "2.3.1+cu121"), ("nvidia-cudnn-cu12", "9.1.0.70")],
    )
    md = diagnostics.build_diagnostic_report()["report_markdown"]
    assert "Bibliotecas de GPU" in md
    assert "ctranslate2 `4.5.0`" in md
    assert "nvidia-cudnn-cu12 `9.1.0.70`" in md
    assert "0xC0000409" in md
