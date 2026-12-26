"""Garante que os submódulos do banco de vozes importam isoladamente e preservam regras de refinamento."""

import subprocess
import sys

import numpy as np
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


def _unit_vec(dim: int, seed_vals: dict[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for k, val in seed_vals.items():
        vec[k] = val
    return (vec / np.linalg.norm(vec)).astype(np.float32)


def test_select_stable_pairs_preserva_exato_ate_teto(capsys):
    from app.voice_bank_refinement import MAX_CLUSTERING_STABLE_SEGMENTS, _select_stable_pairs

    assert MAX_CLUSTERING_STABLE_SEGMENTS == 500
    n = 25
    segments = [
        {"start": float(i * 4), "end": float(i * 4 + 2.5), "text": f"fala {i}", "speaker": "Discord"} for i in range(n)
    ]
    unmatched = list(range(n))
    embs = {i: _unit_vec(16, {0: 1.0}) for i in unmatched}
    min_sub = {i: 0.85 for i in unmatched}

    exact = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=n)
    assert [idx for idx, _ in exact] == unmatched
    assert "Subamostragem estratificada" not in capsys.readouterr().out


def test_select_stable_pairs_subamostra_deterministica_com_cobertura_temporal_e_log(capsys):
    from app.voice_bank_refinement import _select_stable_pairs

    n = 120
    segments = [
        {"start": float(i * 10), "end": float(i * 10 + (2.0 + (i % 4))), "text": f"fala {i}", "speaker": "Discord"}
        for i in range(n)
    ]
    unmatched = list(range(n))
    embs = {i: _unit_vec(16, {i % 4: 1.0}) for i in unmatched}
    min_sub = {i: 0.5 + 0.1 * (i % 5) for i in unmatched}

    first = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=20)
    out = capsys.readouterr().out
    second = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=20)

    assert len(first) == 20
    assert [idx for idx, _ in first] == [idx for idx, _ in second]
    # Ordem original preservada e cobertura do início ao fim da linha do tempo
    idxs = [idx for idx, _ in first]
    assert idxs == sorted(idxs)
    assert idxs[0] < 10
    assert idxs[-1] >= n - 10
    assert "[VOZES] Subamostragem estratificada: 20 de 120" in out


def test_select_stable_pairs_desempate_deterministico_e_mesmo_timestamp():
    from app.voice_bank_refinement import _select_stable_pairs

    segments = [
        {"start": 10.0, "end": 12.0, "text": "a", "speaker": "Discord"},
        {"start": 10.0, "end": 15.0, "text": "b", "speaker": "Discord"},
        {"start": 10.0, "end": 15.0, "text": "c", "speaker": "Discord"},
        {"start": 10.0, "end": 12.0, "text": "d", "speaker": "Discord"},
    ]
    unmatched = [0, 1, 2, 3]
    embs = {i: _unit_vec(8, {0: 1.0}) for i in unmatched}
    min_sub = {0: 0.9, 1: 0.8, 2: 0.8, 3: 0.4}

    picked = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=2)
    # idx 1 e idx 2 empatam em duração (5s) e min_sub_sim (0.8), vencendo os de 2s
    assert [idx for idx, _ in picked] == [1, 2]

    picked_one = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=1)
    # Empate entre idx 1 e idx 2 desempata pelo menor idx (1)
    assert [idx for idx, _ in picked_one] == [1]


def test_cluster_4000_segmentos_detecta_locutor_tardio_classifica_todos_e_limita_recursos():
    import time
    import tracemalloc
    from sklearn.cluster import AgglomerativeClustering  # noqa: F401 - aquece import antes da medição

    from app.voice_bank_refinement import _cluster_unmatched_segments

    dim = 192
    rng = np.random.default_rng(42)
    # 3 locutores base ao longo da sessão + 1 locutor tardio nos últimos 5% (200 falas)
    proto_raw = rng.standard_normal((4, dim)).astype(np.float32)
    protos = [v / np.linalg.norm(v) for v in proto_raw]

    def _build_session(total: int):
        local_rng = np.random.default_rng(123)
        late_start = int(total * 0.95)
        segments = []
        embs = {}
        min_sub = {}
        expected_spk = {}
        for i in range(total):
            spk_id = 3 if i >= late_start else (i % 3)
            expected_spk[i] = spk_id
            start_t = float(i * 4.5)
            dur = (
                2.4 if (i % 10 != 0) else 0.7
            )  # inclui falas curtas que não entram no clustering mas devem ser classificadas
            segments.append(
                {
                    "start": start_t,
                    "end": start_t + dur,
                    "text": f"seg {i}",
                    "speaker": "Discord",
                }
            )
            noise = local_rng.normal(0.0, 0.03, size=dim).astype(np.float32)
            v = protos[spk_id] + noise
            embs[i] = (v / np.linalg.norm(v)).astype(np.float32)
            min_sub[i] = 0.85
        return segments, list(range(total)), embs, min_sub, expected_spk, late_start

    # Medição de referência com 500 segmentos
    segs_500, unm_500, embs_500, msub_500, _, _ = _build_session(500)
    tracemalloc.start()
    t0 = time.perf_counter()
    _cluster_unmatched_segments(segs_500, unm_500, set(), embs_500, msub_500, set(), {}, {}, {})
    dt_500 = time.perf_counter() - t0
    _, peak_500 = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Medição com 4000 segmentos (sessão longa com locutor tardio)
    segs_4k, unm_4k, embs_4k, msub_4k, expected_4k, late_start = _build_session(4000)
    tracemalloc.start()
    t0 = time.perf_counter()
    centroids_4k, _ = _cluster_unmatched_segments(segs_4k, unm_4k, set(), embs_4k, msub_4k, set(), {}, {}, {})
    dt_4k = time.perf_counter() - t0
    _, peak_4k = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # 1. Todos os 4 locutores (incluindo o locutor tardio) foram descobertos
    assert len(centroids_4k) == 4

    # 2. Todos os 4000 unmatched_indices (inclusive falas curtas < 1.4s) foram classificados corretamente
    tag_by_spk: dict[int, set[str]] = {0: set(), 1: set(), 2: set(), 3: set()}
    for idx in unm_4k:
        spk_tag = segs_4k[idx]["speaker"]
        assert spk_tag.startswith("Voz_"), f"seg {idx} não classificado: {segs_4k[idx]}"
        tag_by_spk[expected_4k[idx]].add(spk_tag)

    for spk_id, tags in tag_by_spk.items():
        assert len(tags) == 1, f"locutor {spk_id} fragmentado em {tags}"
    assert len({next(iter(t)) for t in tag_by_spk.values()}) == 4
    # Locutor tardio (últimos 5%) tem tag própria exclusiva
    late_tag = next(iter(tag_by_spk[3]))
    assert all(segs_4k[i]["speaker"] == late_tag for i in range(late_start, 4000))

    # 3. Tempo e pico de memória no patamar de 500 amostras (sem explosão quadrática)
    peak_4k_mib = peak_4k / (1024 * 1024)
    peak_500_mib = peak_500 / (1024 * 1024)
    assert peak_4k_mib < 15.0, f"pico tracemalloc alto demais: {peak_4k_mib:.2f} MiB (500={peak_500_mib:.2f} MiB)"
    assert dt_4k < max(1.0, dt_500 * 15.0), f"tempo 4k alto demais: {dt_4k:.3f}s (500={dt_500:.3f}s)"
