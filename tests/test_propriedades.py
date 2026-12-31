"""Testes de propriedade (Hypothesis).

Em vez de poucos exemplos escritos à mão, o Hypothesis inventa centenas de entradas
(inclusive as estranhas: vídeo de 0 s, capítulos fora de ordem, tempos com casas decimais)
e confere regras que precisam valer SEMPRE. Quando acha um caso que quebra a regra,
ele reduz a entrada até o menor exemplo possível e mostra no relatório do teste.

Analogia: em vez de testar a ponte com três carros escolhidos, um robô passa com milhares
de veículos de pesos e tamanhos variados e avisa qual foi o primeiro que fez a ponte balançar.
"""

import numpy as np
import soundfile as sf
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from app.ai.youtube import normalize_youtube_chapters
from app.lossless_media import _build_chapter_entries, _ms_to_mkv_time
from app.timecode import format_seconds_to_hhmmss, parse_timestamp_to_seconds
from app.transcription.chunking import _find_chunk_boundaries, _find_tail_silence_split
from app.transcription.srt import seconds_to_srt_time

# Poucos exemplos por teste para o CI continuar rápido; sem limite de tempo por exemplo.
RAPIDO = settings(max_examples=150, deadline=None)

segundos = st.floats(min_value=0, max_value=12 * 3600, allow_nan=False, allow_infinity=False)
textos = st.text(max_size=30)


def _hms_para_seg(txt: str) -> float:
    h, m, s = txt.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s.replace(",", "."))


# ---------------------------------------------------------------------------
# Conversão de tempo
# ---------------------------------------------------------------------------


@RAPIDO
@given(segundos)
def test_hhmmss_ida_e_volta(sec):
    """Converter segundos em 00:00:00 e voltar devolve o mesmo valor arredondado."""
    txt = format_seconds_to_hhmmss(sec, mode="round")
    assert parse_timestamp_to_seconds(txt) == round(sec)


@RAPIDO
@given(segundos)
def test_format_hhmmss_nunca_passa_do_valor(sec):
    """O relógio da transcrição corta as frações; nunca adianta o tempo."""
    txt = format_seconds_to_hhmmss(sec, mode="truncate")
    assert 0 <= sec - _hms_para_seg(txt) < 1


@RAPIDO
@given(segundos)
def test_srt_formato_e_precisao(sec):
    """Legenda SRT: formato HH:MM:SS,mmm e erro máximo de 1 ms."""
    txt = seconds_to_srt_time(sec)
    hms, ms = txt.split(",")
    assert len(ms) == 3 and len(hms.split(":")) == 3
    assert abs(_hms_para_seg(txt) - sec) <= 0.0011


@RAPIDO
@given(st.integers(min_value=0, max_value=50 * 3600 * 1000))
def test_tempo_mkv_ida_e_volta(ms):
    """Tempo do capítulo embutido no MKV preserva o valor em milissegundos."""
    txt = _ms_to_mkv_time(ms)
    h, m, rest = txt.split(":")
    s, frac = rest.split(".")
    assert int(h) * 3_600_000 + int(m) * 60_000 + int(s) * 1000 + int(frac[:3]) == ms


# ---------------------------------------------------------------------------
# Capítulos do YouTube (descrição)
# ---------------------------------------------------------------------------

capitulo_bruto = st.fixed_dictionaries(
    {
        "timestamp": st.one_of(
            segundos.map(lambda s: format_seconds_to_hhmmss(s, mode="round")),
            segundos.map(lambda s: f"{s:.1f}"),
            st.sampled_from(["", "abc", "-5", "1:2:3:4", "00:61:00"]),
        ),
        "title": textos,
    }
)


@RAPIDO
@given(st.lists(capitulo_bruto, max_size=30), st.one_of(st.none(), segundos))
def test_capitulos_youtube_sempre_validos(caps, duracao):
    """Regras do YouTube valem para qualquer resposta da IA:
    primeiro em 00:00:00, ordem crescente, 10 s de intervalo mínimo e título nunca vazio."""
    out = normalize_youtube_chapters(caps, duration_sec=duracao)
    assert out, "sempre há pelo menos o capítulo inicial"
    assert out[0]["timestamp"] == "00:00:00"
    tempos = [parse_timestamp_to_seconds(c["timestamp"]) for c in out]
    assert all(b - a >= 10 for a, b in zip(tempos, tempos[1:]))
    assert all(c["title"].strip() for c in out)
    if duracao:
        assert all(t <= duracao + 5 for t in tempos)


# ---------------------------------------------------------------------------
# Capítulos embutidos no MKV
# ---------------------------------------------------------------------------

momento = st.fixed_dictionaries(
    {
        "start": segundos,
        "end": st.one_of(st.none(), segundos),
        "title": textos,
    }
)
capitulo_mkv = st.fixed_dictionaries(
    {
        "timestamp": st.one_of(segundos.map(lambda s: format_seconds_to_hhmmss(s, mode="round")), segundos),
        "title": textos,
    }
)


@RAPIDO
@given(
    st.lists(capitulo_mkv, max_size=20),
    st.lists(momento, max_size=20),
    st.floats(min_value=0, max_value=12 * 3600, allow_nan=False),
    st.sampled_from(["chapters", "highlights", "both"]),
)
# Casos achados por este teste: início a meio milissegundo do fim gerava capítulo de duração zero.
@example([{"timestamp": 0.9996, "title": "x"}], [], 1.0, "chapters")
@example([], [{"start": 10.9996, "end": None, "title": "x"}], 11.0, "highlights")
def test_capitulos_mkv_intervalos_validos(caps, momentos, duracao, modo):
    """Todo capítulo do MKV começa antes de terminar e termina dentro do vídeo."""
    entradas = _build_chapter_entries(caps, momentos, duracao, mode=modo)
    total_ms = max(1000, int(round(duracao * 1000)))
    inicios = [e["start_ms"] for e in entradas]
    assert inicios == sorted(inicios)
    for e in entradas:
        assert 0 <= e["start_ms"] < e["end_ms"] <= total_ms


# ---------------------------------------------------------------------------
# Divisão do áudio em blocos de ~5 minutos
# ---------------------------------------------------------------------------


@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(
    st.integers(min_value=0, max_value=3 * 3600),
    st.integers(min_value=0, max_value=2**32 - 1),
)
def test_blocos_de_audio_cobrem_tudo_sem_buracos(tmp_path_factory, duracao_seg, semente):
    """Os blocos começam em 0, terminam no fim, são contíguos e nenhum tem menos de 30 s
    (exceto quando o áudio inteiro é menor que isso)."""
    sr = 50  # taxa baixa só para o teste ficar leve; a lógica é a mesma
    audio = np.random.default_rng(semente).uniform(-1, 1, duracao_seg * sr).astype("float32")
    wav = tmp_path_factory.mktemp("blocos") / "a.wav"
    sf.write(str(wav), audio, sr, subtype="FLOAT")

    blocos, taxa = _find_chunk_boundaries(wav)
    assert taxa == sr
    total = len(audio)
    assert blocos[0][0] == 0
    assert blocos[-1][1] == total
    for (_a1, b1), (a2, _b2) in zip(blocos, blocos[1:]):
        assert b1 == a2
    for a, b in blocos:
        assert b > a or total == 0
        if len(blocos) > 1:
            assert b - a >= 30 * sr


@RAPIDO
@given(
    st.integers(min_value=0, max_value=6 * 60 * 100),
    st.integers(min_value=0, max_value=2**32 - 1),
)
def test_corte_no_silencio_fica_dentro_do_bloco(n_amostras, semente):
    """O ponto de corte no fim do bloco nunca sai do bloco nem deixa sobra menor que 0,2 s."""
    sr = 100
    audio = np.random.default_rng(semente).uniform(-1, 1, n_amostras).astype("float32")
    corte = _find_tail_silence_split(audio, sample_rate=sr)
    assert 0 < corte <= n_amostras or n_amostras == 0
    assert corte == n_amostras or n_amostras - corte >= int(0.2 * sr)
