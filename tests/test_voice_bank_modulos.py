"""Garante que a divisão do voice_bank.py (issue #14) não mudou nada para quem usa o módulo."""
import importlib
import subprocess
import sys

import pytest

MOVIDAS = {
    "app.voice_bank_clustering": ["cluster_and_identify_speakers"],
    "app.voice_bank_samples": [
        "harvest_friend_voice_samples", "harvest_friend_voice_samples_from_mkv",
        "harvest_host_voice_samples", "harvest_host_voice_samples_from_mkv",
        "rebuild_voice_bank_from_folders",
    ],
    "app.voice_bank_cleanup": ["plan_voice_bank_cleanup", "execute_voice_bank_cleanup"],
}


@pytest.mark.parametrize("modulo,nomes", MOVIDAS.items())
def test_nomes_antigos_continuam_em_voice_bank(modulo, nomes):
    vb = importlib.import_module("app.voice_bank")
    novo = importlib.import_module(modulo)
    for nome in nomes:
        assert getattr(vb, nome) is getattr(novo, nome)


def test_nome_inexistente_continua_dando_erro():
    vb = importlib.import_module("app.voice_bank")
    with pytest.raises(AttributeError):
        _ = vb.funcao_que_nao_existe


@pytest.mark.parametrize("modulo", list(MOVIDAS) + ["app.voice_bank"])
def test_cada_modulo_importa_sozinho(modulo):
    r = subprocess.run([sys.executable, "-c", f"import {modulo}"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
