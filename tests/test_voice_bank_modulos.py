"""Garante que os submódulos do banco de vozes importam isoladamente e preservam regras de refinamento."""

import subprocess
import sys

import pytest

MODULOS_BANCO_VOZES = [
    "app.voice_bank",
    "app.voice_bank_clustering",
    "app.voice_bank_samples",
    "app.voice_bank_cleanup",
    "app.voice_bank_refinement",
]


@pytest.mark.parametrize("modulo", MODULOS_BANCO_VOZES)
def test_cada_modulo_importa_sozinho(modulo):
    r = subprocess.run([sys.executable, "-c", f"import {modulo}"], capture_output=True, text=True, encoding="utf-8")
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

    janelas = _build_noisy_windows(
        [
            {"start": 10.0, "soundpad": True},
            {"start": 25.0, "is_chaos": True},
            {"start": 40.0, "soundpad": False, "is_chaos": False},
        ]
    )
    assert janelas == {2, 5}
    assert _overlaps_noisy_window({"start": 9.5, "end": 10.2}, janelas) is True
    assert _overlaps_noisy_window({"start": 30.0, "end": 34.0}, janelas) is False
