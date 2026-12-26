"""Testes unitários diretos para `_refine_whisper_segment` e auxiliares em `app.transcription.chunking`."""

from types import SimpleNamespace

import numpy as np

from app.config import HOST_SPEAKER_NAME
from app.transcription.chunking import _refine_whisper_segment


def _make_word(start: float, end: float, text: str) -> SimpleNamespace:
    return SimpleNamespace(start=start, end=end, word=text)


def _make_seg(
    start: float,
    end: float,
    text: str,
    words: list[SimpleNamespace] | None = None,
    no_speech_prob: float | None = None,
    avg_logprob: float | None = None,
    compression_ratio: float | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        start=start,
        end=end,
        text=text,
        words=words,
        no_speech_prob=no_speech_prob,
        avg_logprob=avg_logprob,
        compression_ratio=compression_ratio,
    )


def _dynamics(
    has_iso: bool = True,
    host_windows: list[tuple[float, float]] | None = None,
    total_sec: float = 30.0,
) -> dict[str, object]:
    """Cria `dynamics` sintético (resolução de 100 ms por amostra) com janelas do anfitrião."""
    n = int(total_sec * 10)
    mic = np.full(n, -90.0)
    disc = np.full(n, -30.0)
    for start_s, end_s in host_windows or []:
        s_idx = max(0, int(start_s * 10))
        e_idx = min(n, int(end_s * 10))
        mic[s_idx:e_idx] = -25.0
        disc[s_idx:e_idx] = -90.0
    return {"has_isolated_mic": has_iso, "mic_rms": mic, "discord_rms": disc}


def test_descarta_alucinacao_do_segmento_completo():
    seg = _make_seg(0.0, 2.5, "Obrigado por assistir!", words=[])
    assert _refine_whisper_segment(seg, 0.0, _dynamics(has_iso=False)) == []


def test_descarta_alucinacao_por_metricas_de_confianca():
    seg = _make_seg(
        0.0,
        2.0,
        "fala qualquer normal",
        words=[],
        no_speech_prob=0.85,
        avg_logprob=-1.5,
    )
    assert _refine_whisper_segment(seg, 0.0, _dynamics(has_iso=False)) == []


def test_saida_antecipada_menos_de_tres_palavras():
    words = [_make_word(1.0, 1.4, "ola"), _make_word(1.5, 2.0, " mundo")]
    seg = _make_seg(1.0, 2.0, "ola mundo", words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 5.0)])
    out = _refine_whisper_segment(seg, 10.256, dyn)
    assert out == [
        {
            "start": 11.26,
            "end": 12.26,
            "text": "ola mundo",
            "speaker": HOST_SPEAKER_NAME,
        }
    ]


def test_saida_antecipada_segmento_curto_sem_mic_isolado():
    words = [
        _make_word(0.0, 0.4, "isso"),
        _make_word(0.5, 0.9, " aqui"),
        _make_word(1.0, 1.4, " funciona"),
    ]
    seg = _make_seg(0.0, 1.4, "isso aqui funciona", words=words)
    out = _refine_whisper_segment(seg, 5.0, _dynamics(has_iso=False))
    assert out == [
        {
            "start": 5.0,
            "end": 6.4,
            "text": "isso aqui funciona",
            "speaker": "Discord",
        }
    ]


def test_saida_antecipada_menos_de_duas_palavras_nao_vazias():
    words = [
        _make_word(0.0, 0.3, "   "),
        _make_word(0.3, 0.8, "unico"),
        _make_word(0.8, 1.0, ""),
    ]
    seg = _make_seg(0.0, 1.0, "unico", words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 2.0)])
    out = _refine_whisper_segment(seg, 2.0, dyn)
    assert out == [
        {
            "start": 2.0,
            "end": 3.0,
            "text": "unico",
            "speaker": HOST_SPEAKER_NAME,
        }
    ]


def test_saida_antecipada_conciso_sem_troca_de_locutor():
    words = [
        _make_word(0.0, 0.4, "tudo"),
        _make_word(0.4, 0.8, " bem"),
        _make_word(0.8, 1.2, " por"),
        _make_word(1.2, 1.6, " aqui"),
    ]
    seg = _make_seg(0.0, 1.6, "tudo bem por aqui", words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 5.0)])
    out = _refine_whisper_segment(seg, 0.0, dyn)
    assert len(out) == 1
    assert out[0]["text"] == "tudo bem por aqui"
    assert out[0]["speaker"] == HOST_SPEAKER_NAME


def test_forced_speaker_sobrescreve_dinamica_acustica():
    words = [
        _make_word(0.0, 0.5, "fala"),
        _make_word(0.5, 1.0, " da"),
        _make_word(1.0, 1.5, " faixa"),
    ]
    seg = _make_seg(0.0, 1.5, "fala da faixa", words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 5.0)])
    out = _refine_whisper_segment(seg, 0.0, dyn, forced_speaker="Discord")
    assert len(out) == 1
    assert out[0]["speaker"] == "Discord"


def test_use_local_dynamics_false_aplica_offset_na_consulta():
    words = [_make_word(0.5, 1.5, "teste")]
    seg = _make_seg(0.5, 1.5, "teste", words=words)
    # Anfitrião fala apenas entre 10.0s e 13.0s na linha do tempo global
    dyn = _dynamics(has_iso=True, host_windows=[(10.0, 13.0)], total_sec=20.0)

    out_local = _refine_whisper_segment(seg, 10.0, dyn, use_local_dynamics=True)
    out_global = _refine_whisper_segment(seg, 10.0, dyn, use_local_dynamics=False)

    assert out_local[0]["speaker"] == "Discord"
    assert out_global[0]["speaker"] == HOST_SPEAKER_NAME
    assert out_local[0]["start"] == 10.5
    assert out_global[0]["start"] == 10.5


def test_corte_por_limite_de_caracteres_e_duracao():
    # Regra 2: cur_chars >= max_chars ou group_dur >= max_dur_sec com >= 2 palavras
    words = [
        _make_word(0.0, 1.0, "primeira"),
        _make_word(1.0, 2.0, " palavra"),
        _make_word(2.0, 3.0, " terceira"),
        _make_word(3.0, 4.0, " quarta"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 4.0, full_text, words=words)
    out = _refine_whisper_segment(
        seg,
        0.0,
        _dynamics(has_iso=False),
        max_chars=15,
        max_dur_sec=10.0,
    )
    assert [s["text"] for s in out] == ["primeira palavra", "terceira quarta"]


def test_corte_por_fim_de_frase():
    # Regra 3: ends_sentence e (cur_chars >= 42 ou group_dur >= 4.0)
    words = [
        _make_word(0.0, 1.5, "essa"),
        _make_word(1.5, 3.0, " frase"),
        _make_word(3.0, 4.2, " terminou."),
        _make_word(4.2, 5.5, " agora"),
        _make_word(5.5, 6.8, " comeca"),
        _make_word(6.8, 9.0, " outra"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 9.0, full_text, words=words)
    out = _refine_whisper_segment(seg, 0.0, _dynamics(has_iso=False))
    assert [s["text"] for s in out] == [
        "essa frase terminou.",
        "agora comeca outra",
    ]


def test_corte_por_fim_de_oracao():
    # Regra 4: ends_clause e (cur_chars >= 64 ou group_dur >= 6.0)
    words = [
        _make_word(0.0, 2.0, "quando"),
        _make_word(2.0, 4.0, " chegamos"),
        _make_word(4.0, 6.1, " ontem,"),
        _make_word(6.1, 7.5, " tudo"),
        _make_word(7.5, 9.0, " mudou"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 9.0, full_text, words=words)
    out = _refine_whisper_segment(seg, 0.0, _dynamics(has_iso=False))
    assert [s["text"] for s in out] == [
        "quando chegamos ontem,",
        "tudo mudou",
    ]


def test_corte_por_pausa_longa():
    # Regra 5: gap >= 0.55 e (cur_chars >= 32 ou group_dur >= 3.0)
    words = [
        _make_word(0.0, 1.2, "primeira"),
        _make_word(1.2, 2.5, " parte"),
        _make_word(3.2, 4.0, " segunda"),
        _make_word(4.0, 9.0, " parte"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 9.0, full_text, words=words)
    out = _refine_whisper_segment(seg, 0.0, _dynamics(has_iso=False))
    assert [s["text"] for s in out] == [
        "primeira parte",
        "segunda parte",
    ]


def test_corte_por_troca_consistente_de_locutor():
    # Anfitrião de 0.0 a 2.0s, Discord de 2.0 a 4.0s
    words = [
        _make_word(0.0, 0.9, "eu"),
        _make_word(0.9, 1.8, " vou"),
        _make_word(2.1, 2.9, " beleza"),
        _make_word(2.9, 3.8, " combinado"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 3.8, full_text, words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 2.0)])
    out = _refine_whisper_segment(seg, 0.0, dyn)
    assert [(s["text"], s["speaker"]) for s in out] == [
        ("eu vou", HOST_SPEAKER_NAME),
        ("beleza combinado", "Discord"),
    ]


def test_protecao_contra_flicker_de_uma_palavra():
    # Uma única palavra classificada como Discord no meio do anfitrião, com gap < 0.20s e retorno imediato:
    # não deve abrir corte antes da palavra isolada "que" nem criar segmento de Discord.
    words = [
        _make_word(0.0, 0.9, "eu"),
        _make_word(0.9, 1.8, " acho"),
        _make_word(1.85, 2.4, " que"),  # Discord (gap 0.05 < 0.20, next_spk volta para anfitrião)
        _make_word(2.45, 3.3, " vai"),
        _make_word(3.3, 4.2, " dar"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 4.2, full_text, words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 1.8), (2.4, 5.0)])
    out = _refine_whisper_segment(seg, 0.0, dyn)
    assert out[0]["text"] == "eu acho que"
    assert all(s["speaker"] == HOST_SPEAKER_NAME for s in out)


def test_troca_de_locutor_aceita_uma_palavra_quando_gap_maior_igual_020():
    # Mesmo com retorno ao anfitrião depois, gap >= 0.20s confirma a troca de locutor
    words = [
        _make_word(0.0, 0.9, "eu"),
        _make_word(0.9, 1.8, " acho"),
        _make_word(2.05, 2.6, " sim"),  # gap = 0.25s >= 0.20s -> corta
        _make_word(2.9, 3.6, " concordo"),
        _make_word(3.6, 4.4, " totalmente"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 4.4, full_text, words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 1.8), (2.8, 5.0)])
    out = _refine_whisper_segment(seg, 0.0, dyn)
    assert len(out) >= 2
    assert out[0]["text"] == "eu acho"
    assert out[0]["speaker"] == HOST_SPEAKER_NAME


def test_palavra_muito_curta_nao_gera_troca_de_locutor():
    # Palavra com duração < 0.12s não recebe locutor individual (w_spk = None)
    words = [
        _make_word(0.0, 0.9, "fala"),
        _make_word(0.9, 1.8, " longa"),
        _make_word(2.1, 2.2, " a"),  # 0.10s < 0.12s -> ignorada na detecção de locutor
        _make_word(2.5, 3.4, " continua"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 3.4, full_text, words=words)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 2.0), (2.4, 4.0)])
    out = _refine_whisper_segment(seg, 0.0, dyn)
    assert len(out) == 1
    assert out[0]["text"] == "fala longa a continua"


def test_fusao_de_palavra_final_orfa_curta_mesmo_locutor():
    # Corte ocorre antes da última palavra curta ("fim", 3 chars <= 10), mas ela se funde ao anterior
    words = [
        _make_word(0.0, 2.0, "comeco"),
        _make_word(2.0, 4.2, " terminou."),
        _make_word(4.2, 4.8, " fim"),
    ]
    full_text = "".join(w.word for w in words).strip()
    seg = _make_seg(0.0, 4.8, full_text, words=words)
    out = _refine_whisper_segment(
        seg,
        0.0,
        _dynamics(has_iso=False),
        max_chars=10,
        max_dur_sec=8.5,
    )
    assert len(out) == 1
    assert out[0]["text"] == "comeco terminou. fim"


def test_nao_funde_palavra_final_orfa_quando_longa_ou_locutor_diferente():
    # Caso 1: palavra órfã > 10 caracteres não é fundida
    words_long = [
        _make_word(0.0, 2.0, "comeco"),
        _make_word(2.0, 4.2, " terminou."),
        _make_word(4.2, 5.0, " extraordinario"),
    ]
    seg_long = _make_seg(0.0, 5.0, "".join(w.word for w in words_long).strip(), words=words_long)
    out_long = _refine_whisper_segment(
        seg_long,
        0.0,
        _dynamics(has_iso=False),
        max_chars=10,
        max_dur_sec=8.5,
    )
    assert [s["text"] for s in out_long] == ["comeco terminou.", "extraordinario"]

    # Caso 2: palavra órfã curta mas de outro locutor não é fundida
    words_spk = [
        _make_word(0.0, 1.0, "eu"),
        _make_word(1.0, 2.0, " vou"),
        _make_word(2.3, 2.8, " vai"),
    ]
    seg_spk = _make_seg(0.0, 2.8, "".join(w.word for w in words_spk).strip(), words=words_spk)
    dyn = _dynamics(has_iso=True, host_windows=[(0.0, 2.0)])
    out_spk = _refine_whisper_segment(seg_spk, 0.0, dyn)
    assert [(s["text"], s["speaker"]) for s in out_spk] == [
        ("eu vou", HOST_SPEAKER_NAME),
        ("vai", "Discord"),
    ]


def test_reconstrucao_final_aplica_piso_duracao_e_filtra_subsegmento_alucinado():
    # Frase de fim de vídeo em trecho longo (> 10 palavras) passa no filtro inicial,
    # mas o sub-segmento isolado após o corte é descartado por `_is_whisper_hallucination`
    words_long = [
        _make_word(0.0, 0.8, "hoje"),
        _make_word(0.8, 1.6, " nos"),
        _make_word(1.6, 2.4, " vamos"),
        _make_word(2.4, 3.2, " testar"),
        _make_word(3.2, 4.2, " tudo"),
        _make_word(4.2, 5.0, " direitinho."),
        _make_word(5.6, 6.2, " deixe"),
        _make_word(6.2, 6.8, " o"),
        _make_word(6.8, 7.4, " like"),
        _make_word(7.4, 8.2, " e"),
        _make_word(8.2, 9.0, " ativa"),
    ]
    seg = _make_seg(0.0, 9.0, "".join(w.word for w in words_long).strip(), words=words_long)
    out = _refine_whisper_segment(seg, 1.0, _dynamics(has_iso=False))
    assert out == [
        {
            "start": 1.0,
            "end": 6.0,
            "text": "hoje nos vamos testar tudo direitinho.",
            "speaker": "Discord",
        }
    ]


def test_piso_duracao_005_em_subsegmento_com_timestamp_zerado():
    # Sub-segmento com start == end e texto > 40 chars (não cai no filtro seg_dur <= 0.05 & len <= 40)
    long_word = "supercalifragilisticexpialidociouspalavrao"
    words = [
        _make_word(0.0, 2.0, "primeira"),
        _make_word(2.0, 4.5, " frase."),
        _make_word(5.0, 5.0, f" {long_word}"),
    ]
    seg = _make_seg(0.0, 9.0, f"primeira frase. {long_word}", words=words)
    out = _refine_whisper_segment(seg, 0.0, _dynamics(has_iso=False))
    assert len(out) == 2
    assert out[1]["start"] == 5.0
    assert out[1]["end"] == 5.05
    assert out[1]["text"] == long_word
