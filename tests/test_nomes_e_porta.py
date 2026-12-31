"""Nomes do grupo em todas as janelas do Whisper e porta de silêncio por faixa."""

from types import SimpleNamespace as NS

import numpy as np

from app.transcription.audio_tracks import _track_has_speech
from app.transcription.hallucination import _is_hotwords_echo
from app.transcription.pipeline import _transcribe_block

HOTWORDS = "Ana, Beto, Caio, Valorant, Jett, Sova"


def _rms(frames_com_som: int) -> np.ndarray:
    """Bloco de 300 s (3000 janelas de 100 ms) mudo, exceto pelas primeiras janelas."""
    rms = np.full(3000, -90.0)
    rms[:frames_com_som] = -30.0
    return rms


def test_porta_deixa_passar_fala_curta_e_isolada():
    assert _track_has_speech(_rms(20))  # 2 s em 5 minutos (antes exigia 6 s)
    assert _track_has_speech(_rms(3))


def test_porta_pula_faixa_praticamente_muda():
    assert not _track_has_speech(_rms(0))
    assert not _track_has_speech(_rms(2))
    assert not _track_has_speech(None)
    assert not _track_has_speech(np.array([]))


def test_eco_da_lista_so_quando_longo_e_na_mesma_ordem():
    assert _is_hotwords_echo("Ana, Beto, Caio, Valorant, Jett.", HOTWORDS)
    assert not _is_hotwords_echo("Ana, Beto, Caio", HOTWORDS)
    assert not _is_hotwords_echo("Jett vem comigo que a Sova morreu", HOTWORDS)
    assert not _is_hotwords_echo("qualquer coisa dita agora mesmo aqui", "")


class _Model:
    def __init__(self, textos):
        self.textos = textos
        self.kwargs: list[dict] = []

    def transcribe(self, audio, **kwargs):
        self.kwargs.append(kwargs)
        segs = [
            NS(
                start=float(i),
                end=float(i) + 0.9,
                text=t,
                words=[],
                no_speech_prob=0.0,
                avg_logprob=-0.2,
                compression_ratio=1.2,
            )
            for i, t in enumerate(self.textos)
        ]
        return iter(segs), None


def test_bloco_envia_hotwords_nas_duas_faixas_e_descarta_o_eco(capsys):
    audio = np.ones(160000, dtype=np.float32)
    dyn = {"has_isolated_mic": True, "mic_rms": _rms(20), "discord_rms": _rms(20)}
    model = _Model(["olha atrás de você", "Ana, Beto, Caio, Valorant, Jett"])
    segs = _transcribe_block(model, audio, audio, audio, 0.0, dyn, "frase", separate_tracks=True, hotwords=HOTWORDS)
    assert [k["hotwords"] for k in model.kwargs] == [HOTWORDS, HOTWORDS]
    assert segs and all("Valorant" not in s["text"] for s in segs)
    assert "pulada" not in capsys.readouterr().out


def test_bloco_avisa_quando_pula_faixa_muda(capsys):
    audio = np.ones(160000, dtype=np.float32)
    dyn = {"has_isolated_mic": True, "mic_rms": _rms(0), "discord_rms": _rms(0)}
    model = _Model(["não deve rodar"])
    assert _transcribe_block(model, audio, audio, audio, 0.0, dyn, "", separate_tracks=True) == []
    assert model.kwargs == []
    assert capsys.readouterr().out.count("pulada") == 2
