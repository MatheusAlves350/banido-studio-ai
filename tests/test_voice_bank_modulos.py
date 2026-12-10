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


@pytest.mark.parametrize("modulo", list(MOVIDAS) + ["app.voice_bank", "app.voice_bank_refinement"])
def test_cada_modulo_importa_sozinho(modulo):
    r = subprocess.run([sys.executable, "-c", f"import {modulo}"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_regras_de_margem_e_janelas_ruidosas():
    from app.voice_bank_refinement import (
        _build_noisy_windows,
        _margin_ok_2dp,
        _overlaps_noisy_window,
        _sim_2dp,
    )

    assert _sim_2dp(0.451) == 0.45
    assert _margin_ok_2dp(0.451, 0.394, 0.06) is True
    assert _margin_ok_2dp(0.451, 0.404, 0.06) is False

    janelas = _build_noisy_windows([
        {"start": 10.0, "soundpad": True},
        {"start": 25.0, "is_chaos": True},
        {"start": 40.0, "soundpad": False, "is_chaos": False},
    ])
    assert janelas == {2, 5}
    assert _overlaps_noisy_window({"start": 9.5, "end": 10.2}, janelas) is True
    assert _overlaps_noisy_window({"start": 30.0, "end": 34.0}, janelas) is False

