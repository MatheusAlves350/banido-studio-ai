"""Testes unitários diretos para as etapas de refinamento em app/voice_bank_refinement.py."""

from __future__ import annotations

import sys
import types

import numpy as np

from app.config import HOST_SPEAKER_NAME
from app.voice_bank import MULTI_SPEAKER_LABEL
from app.voice_bank_refinement import (
    _cluster_unmatched_segments,
    _compute_pruned_centroids,
    _detect_and_mark_overlaps,
    _merge_similar_centroids,
    _rescue_short_interjections,
)


def _unit(*vals: float) -> np.ndarray:
    arr = np.array(vals, dtype=np.float32)
    return arr / float(np.linalg.norm(arr))


def test_cluster_unmatched_segments_reconcilia_known_bank_e_cria_voz_desconhecida():
    v_ana = _unit(1.0, 0.0, 0.0, 0.0)
    v_carlos = _unit(0.0, 0.0, 1.0, 0.0)

    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "Discord", "text": "ana fala 1"},
        {"start": 2.5, "end": 4.5, "speaker": "Discord", "text": "ana fala 2"},
        {"start": 5.0, "end": 7.0, "speaker": "Discord", "text": "desconhecido 1"},
        {"start": 7.5, "end": 9.5, "speaker": "Discord", "text": "desconhecido 2"},
        # Segmento curto que vence via known_bank (Carlos)
        {"start": 10.0, "end": 10.7, "speaker": "Discord", "text": "carlos rapido"},
        # Segmento já marcado como multi_speaker não deve ser sobrescrito
        {"start": 11.0, "end": 13.0, "speaker": "Discord", "text": "mistura"},
        # Segmento ortogonal a todos os centróides permanece Discord
        {"start": 14.0, "end": 15.5, "speaker": "Discord", "text": "ruido estranho"},
    ]
    extracted_embs = {
        0: _unit(0.99, 0.05, 0.0, 0.0),
        1: _unit(0.98, 0.08, 0.0, 0.0),
        2: _unit(0.0, 0.99, 0.05, 0.0),
        3: _unit(0.0, 0.98, 0.08, 0.0),
        4: v_carlos,
        5: v_ana,
        6: _unit(0.0, 0.0, 0.0, 1.0),
    }
    known_bank = {
        "Ana": {"centroid": v_ana},
        "Carlos": {"centroid": v_carlos},
    }
    matched_by_name: dict[str, list[int]] = {}
    multi_speaker_indices = {5}

    centroid_tags, cluster_to_known = _cluster_unmatched_segments(
        segments,
        unmatched_indices=[0, 1, 2, 3, 4, 5, 6],
        multi_speaker_indices=multi_speaker_indices,
        extracted_embs=extracted_embs,
        min_sub_sim={i: 0.9 for i in range(len(segments))},
        noisy_windows=set(),
        known_bank=known_bank,
        session_profiles={},
        matched_by_name=matched_by_name,
    )

    assert "Ana" in centroid_tags
    assert "Voz_1" in centroid_tags
    assert cluster_to_known == {"Ana": "Ana"}
    assert segments[0]["speaker"] == "Ana"
    assert segments[1]["speaker"] == "Ana"
    assert segments[2]["speaker"] == "Voz_1"
    assert segments[3]["speaker"] == "Voz_1"
    assert segments[4]["speaker"] == "Carlos"
    assert segments[5]["speaker"] == "Discord"
    assert segments[6]["speaker"] == "Discord"
    assert set(matched_by_name["Ana"]) == {0, 1}
    assert matched_by_name["Carlos"] == [4]


def test_cluster_unmatched_segments_fallback_voz_1_sem_trechos_estaveis():
    v_unico = _unit(0.0, 0.0, 1.0, 0.0)
    segments = [
        {"start": 0.0, "end": 0.8, "speaker": "Discord", "text": "fala curta"},
        {"start": 1.0, "end": 1.7, "speaker": "Discord", "text": "sobreposta"},
    ]
    extracted_embs = {0: v_unico, 1: v_unico}
    multi_speaker_indices = {1}

    centroid_tags, cluster_to_known = _cluster_unmatched_segments(
        segments,
        unmatched_indices=[0, 1],
        multi_speaker_indices=multi_speaker_indices,
        extracted_embs=extracted_embs,
        min_sub_sim={0: 0.9, 1: 0.9},
        noisy_windows=set(),
        known_bank={},
        session_profiles={},
        matched_by_name={},
    )

    assert "Voz_1" in centroid_tags
    assert cluster_to_known == {}
    assert segments[0]["speaker"] == "Voz_1"
    assert segments[0]["cluster_tag"] == "Voz_1"
    assert segments[0]["speaker_confidence"] == 0.75
    assert segments[1]["speaker"] == "Discord"


def test_cluster_unmatched_segments_fallback_discord_em_erro_de_agrupamento(monkeypatch):
    v1 = _unit(1.0, 0.0, 0.0, 0.0)
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "Lucas", "text": "fala 1"},
        {"start": 2.5, "end": 4.5, "speaker": "Lucas", "text": "fala 2"},
        {"start": 5.0, "end": 7.0, "speaker": "Preservado", "text": "multi"},
    ]

    class _BoomClustering:
        def __init__(self, *args, **kwargs):
            raise RuntimeError("falha simulada no AgglomerativeClustering")

    fake_cluster_mod = types.ModuleType("sklearn.cluster")
    fake_cluster_mod.AgglomerativeClustering = _BoomClustering  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "sklearn.cluster", fake_cluster_mod)

    centroid_tags, cluster_to_known = _cluster_unmatched_segments(
        segments,
        unmatched_indices=[0, 1, 2],
        multi_speaker_indices={2},
        extracted_embs={0: v1, 1: v1, 2: v1},
        min_sub_sim={0: 0.9, 1: 0.9, 2: 0.9},
        noisy_windows=set(),
        known_bank={},
        session_profiles={},
        matched_by_name={},
    )

    assert centroid_tags == {}
    assert cluster_to_known == {}
    assert segments[0]["speaker"] == "Discord"
    assert segments[1]["speaker"] == "Discord"
    assert segments[2]["speaker"] == "Preservado"


def test_compute_pruned_centroids_e_merge_similar_centroids():
    v_base = _unit(1.0, 0.0, 0.0, 0.0)
    v_perto = _unit(0.98, 0.2, 0.0, 0.0)
    v_outlier = _unit(-1.0, 0.0, 0.0, 0.0)
    v_outro = _unit(0.0, 1.0, 0.0, 0.0)

    raw_centroids, raw_sizes = _compute_pruned_centroids(
        stable_vecs=[v_base, v_perto, v_outlier, v_outro, v_outro],
        raw_labels=[0, 0, 0, 1, 1],
        top_clusters=[0, 1],
    )
    assert raw_sizes[0] == 2
    assert raw_sizes[1] == 2
    assert float(np.dot(raw_centroids[0], v_base)) > 0.95

    merged = _merge_similar_centroids(
        raw_centroids={0: v_base, 1: v_perto, 2: v_outro},
        raw_sizes={0: 5, 1: 3, 2: 4},
    )
    assert len(merged) == 2
    sizes = sorted(sz for _, sz in merged)
    assert sizes == [4, 8]


def test_detect_and_mark_overlaps_subvetores_e_mistura_ambigua():
    v_ana = _unit(1.0, 0.0, 0.0, 0.0)
    v_lucas = _unit(0.0, 1.0, 0.0, 0.0)
    v_mix = _unit(0.71, 0.70, 0.0, 0.0)
    v_noisy_mix = _unit(0.49, 0.45, 0.75, 0.0)

    segments = [
        # 0: Heurística A (subvetores claramente de Ana e Lucas)
        {
            "start": 0.0,
            "end": 3.0,
            "speaker": "Ana",
            "cluster_tag": "Ana",
            "speaker_confidence": 0.80,
            "text": "metade ana metade lucas",
        },
        # 1: Heurística B (Discord com mistura ambígua entre Ana e Lucas)
        {"start": 3.5, "end": 5.5, "speaker": "Discord", "text": "mistura simultanea"},
        # 2: Heurística B em janela ruidosa (bucket 2: [10s, 15s)) com b_sim < 0.50 e margem < 0.06
        {
            "start": 10.5,
            "end": 12.0,
            "speaker": "Ana",
            "cluster_tag": "Ana",
            "speaker_confidence": 0.48,
            "text": "mistura no caos",
        },
        # 3: Fala limpa de um único locutor não deve ser marcada
        {"start": 16.0, "end": 18.0, "speaker": "Lucas", "text": "fala limpa"},
    ]
    multi_speaker_indices: set[int] = set()

    _detect_and_mark_overlaps(
        segments=segments,
        discord_indices=[0, 1, 2, 3],
        extracted_embs={0: v_ana, 1: v_mix, 2: v_noisy_mix, 3: v_lucas},
        seg_sub_embs={0: [v_ana, v_lucas], 3: [v_lucas, v_lucas]},
        min_sub_sim={0: 0.9, 1: 0.9, 2: 0.9, 3: 0.9},
        noisy_windows={2},
        known_bank={"Ana": {"centroid": v_ana}, "Lucas": {"centroid": v_lucas}},
        session_profiles={},
        matched_by_name={"Ana": [0], "Lucas": [3]},
        centroid_tags={},
        cluster_to_known={},
        multi_speaker_indices=multi_speaker_indices,
    )

    assert multi_speaker_indices == {0, 1, 2}
    for idx in (0, 1, 2):
        assert segments[idx]["speaker"] == MULTI_SPEAKER_LABEL
        assert segments[idx]["multi_speaker"] is True
        assert segments[idx]["overlap"] is True
        assert "cluster_tag" not in segments[idx]
        assert "speaker_confidence" not in segments[idx]
    assert segments[3]["speaker"] == "Lucas"
    assert not segments[3].get("multi_speaker")


def test_detect_and_mark_overlaps_retorno_antecipado_com_menos_de_dois_locutores():
    v_ana = _unit(1.0, 0.0, 0.0, 0.0)
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "Discord", "cluster_tag": "Ana", "text": "ja marcado"},
        {"start": 2.5, "end": 4.5, "speaker": "Discord", "text": "nao deve marcar com 1 locutor"},
    ]
    multi_speaker_indices = {0}

    _detect_and_mark_overlaps(
        segments=segments,
        discord_indices=[0, 1],
        extracted_embs={0: v_ana, 1: v_ana},
        seg_sub_embs={1: [v_ana, v_ana]},
        min_sub_sim={0: 0.1, 1: 0.1},
        noisy_windows=set(),
        known_bank={"Ana": {"centroid": v_ana}},
        session_profiles={},
        matched_by_name={"Ana": [0]},
        centroid_tags={},
        cluster_to_known={},
        multi_speaker_indices=multi_speaker_indices,
    )

    assert multi_speaker_indices == {0}
    assert segments[0]["speaker"] == MULTI_SPEAKER_LABEL
    assert segments[0]["multi_speaker"] is True
    assert segments[1]["speaker"] == "Discord"


def test_rescue_short_interjections_caminhos_ambos_anterior_e_posterior():
    v_ana = _unit(1.0, 0.0, 0.0, 0.0)
    v_lucas = _unit(0.0, 1.0, 0.0, 0.0)
    v_cos_032_ana = _unit(0.32, 0.0, 0.9474, 0.0)
    v_cos_020_ana = _unit(0.20, 0.0, 0.9798, 0.0)
    v_cos_040_lucas = _unit(0.0, 0.40, 0.9165, 0.0)

    segments = [
        # Caminho 1 (ambos os vizinhos = Ana, gaps 0.60s <= 0.80s): cosseno 0.32 >= 0.30 -> resgata Ana
        {"start": 0.0, "end": 1.0, "speaker": "Ana", "text": "antes"},
        {"start": 1.6, "end": 2.0, "speaker": "Discord", "text": "sim"},
        {"start": 2.6, "end": 3.5, "speaker": "Ana", "text": "depois"},
        # Caminho 1 rejeitado por cosseno < 0.30 mesmo com gap <= 0.45s (não cai no elif!)
        {"start": 3.7, "end": 4.1, "speaker": "Discord", "text": "hmm"},
        {"start": 4.3, "end": 5.5, "speaker": "Ana", "text": "continua"},
        # Caminho 2 (apenas vizinho anterior = Ana, pulando Discord intermediário <= 1.0s, gap 0.40s <= 0.45s)
        {"start": 10.0, "end": 11.0, "speaker": "Ana", "text": "fala anterior"},
        {"start": 11.05, "end": 11.15, "speaker": "Discord", "multi_speaker": True, "text": "pula"},
        {"start": 11.4, "end": 11.8, "speaker": "Discord", "text": "aham"},
        {"start": 14.0, "end": 15.0, "speaker": "Lucas", "text": "longe"},
        # Caminho 3 (apenas vizinho posterior = Lucas, gap 0.30s <= 0.45s, cosseno 0.40 >= 0.35)
        {"start": 20.0, "end": 20.4, "speaker": "Discord", "text": "opa"},
        {"start": 20.7, "end": 22.0, "speaker": "Lucas", "text": "fala posterior"},
        # Caminho posterior sem embedding (emb is None -> resgata por continuidade)
        {"start": 30.0, "end": 30.4, "speaker": "Discord", "text": "ei"},
        {"start": 30.7, "end": 32.0, "speaker": "Lucas", "text": "logo depois"},
        # Rejeição por gap > 0.45s com vizinho único
        {"start": 40.0, "end": 41.0, "speaker": "Ana", "text": "distante"},
        {"start": 41.6, "end": 42.0, "speaker": "Discord", "text": "tarde"},
    ]
    discord_indices = list(range(len(segments)))
    extracted_embs = {
        1: v_cos_032_ana,
        3: v_cos_020_ana,
        7: v_ana,
        9: v_cos_040_lucas,
        14: v_ana,
    }
    known_bank = {
        "Ana": {"centroid": v_ana},
        "Lucas": {"centroid": v_lucas},
    }
    generic_skip = {HOST_SPEAKER_NAME.lower(), "discord", "vários", "varios"}

    _rescue_short_interjections(
        segments=segments,
        discord_indices=discord_indices,
        extracted_embs=extracted_embs,
        noisy_windows=set(),
        known_bank=known_bank,
        session_profiles={},
        centroid_tags={},
        generic_skip=generic_skip,
    )

    assert segments[1]["speaker"] == "Ana"
    assert segments[1]["cluster_tag"] == "Ana"
    assert segments[1]["speaker_confidence"] == 0.55
    assert segments[3]["speaker"] == "Discord"
    assert segments[7]["speaker"] == "Ana"
    assert segments[9]["speaker"] == "Lucas"
    assert segments[11]["speaker"] == "Lucas"
    assert segments[14]["speaker"] == "Discord"
