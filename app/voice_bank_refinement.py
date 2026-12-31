"""Etapas finais de identificação e refinamento dos locutores no Discord.

Separado de app/voice_bank_clustering.py (issue #14) para manter cada módulo pequeno e
fácil de revisar, sem alterar a lógica de agrupamento nem as regras de pontuação:
- pontuação e diagnóstico contra o banco conhecido;
- agrupamento (AgglomerativeClustering) das falas ainda desconhecidas;
- detecção de múltiplas vozes sobrepostas ("Vários");
- resgate de continuidade para interjeições curtas (< 0.90s);
- escolha da melhor amostra limpa por locutor e resumo final nos logs.
"""

from collections import Counter
from typing import Any

import numpy as np

from app.voice_bank import (
    MULTI_SPEAKER_LABEL,
    _normalize_vec,
    _score_against_prototypes,
    _score_speaker_dict,
    _segment_sample_quality,
)

MAX_CLUSTERING_STABLE_SEGMENTS = 500


def _sim_2dp(val: float) -> float:
    return round(float(val), 2)


def _margin_ok_2dp(best_val: float, second_val: float, req_margin: float) -> bool:
    return round(_sim_2dp(best_val) - _sim_2dp(second_val), 2) >= req_margin


def _build_noisy_windows(hype_scores: list[dict[str, Any]] | None) -> set[int]:
    """Mapeia janelas de 5s ruidosas (Soundpad ou caos Anfitrião+Discord)."""
    noisy_windows: set[int] = set()
    if hype_scores:
        for h in hype_scores:
            if h.get("soundpad") or h.get("is_chaos"):
                noisy_windows.add(int(float(h.get("start", 0.0)) // 5))
    return noisy_windows


def _overlaps_noisy_window(seg: dict[str, Any], noisy_windows: set[int]) -> bool:
    if not noisy_windows:
        return False
    w_s = int(float(seg["start"]) // 5)
    w_e = int(float(seg["end"]) // 5)
    return any(w in noisy_windows for w in range(w_s, w_e + 1))


def _rank_known_profiles(
    emb: np.ndarray,
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> list[tuple[str, float]]:
    ranked: list[tuple[str, float]] = []
    for name, info in known_bank.items():
        b_sim = _score_against_prototypes(emb, info["centroid"], info.get("prototypes"))
        if name in session_profiles:
            s_sim = float(np.dot(emb, session_profiles[name]))
            sim = max(b_sim, (0.35 * b_sim) + (0.65 * s_sim))
        else:
            sim = b_sim
        ranked.append((name, sim))
    ranked.sort(key=lambda item: item[1], reverse=True)
    return ranked


def _score_known_profiles(
    emb: np.ndarray,
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> tuple[str | None, float, str | None, float]:
    ranked = _rank_known_profiles(emb, known_bank, session_profiles)
    if not ranked:
        return None, -1.0, None, -1.0
    best_name, best_sim = ranked[0]
    second_name, second_sim = ranked[1] if len(ranked) > 1 else (None, -1.0)
    return best_name, best_sim, second_name, second_sim


def _log_unknown_cluster_diag(
    tag: str,
    vec: np.ndarray,
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
    approx_segs: int = 0,
) -> None:
    if not known_bank:
        return
    ranked = _rank_known_profiles(vec, known_bank, session_profiles)
    if not ranked:
        return
    top1_name, top1_sim = ranked[0]
    s1 = _sim_2dp(top1_sim)
    parts = [f"mais próximo de '{top1_name}' (sim={s1:.2f})"]
    reason = ""
    if len(ranked) >= 2:
        top2_name, top2_sim = ranked[1]
        s2 = _sim_2dp(top2_sim)
        parts.append(f"2º: '{top2_name}' (sim={s2:.2f})")
        margin = round(s1 - s2, 2)
        if s1 < 0.44:
            reason = "abaixo do limiar 0.44"
        elif margin < 0.06:
            reason = f"margem {margin:.2f} < 0.06"
    elif s1 < 0.44:
        reason = "abaixo do limiar 0.44"
    if reason:
        parts.append(reason)
    seg_txt = f" (~{approx_segs} falas)" if approx_segs > 0 else ""
    print(f"[VOZES] Diagnóstico {tag}{seg_txt}: " + " | ".join(parts), flush=True)


def _stable_pair_rank_key(
    idx: int,
    segments: list[dict[str, Any]],
    min_sub_sim: dict[int, float],
) -> tuple[float, float, float, int]:
    """Ordena candidatos estáveis por melhor duração + consistência interna, com idx como desempate determinístico."""
    seg = segments[idx]
    dur = max(0.0, float(seg["end"]) - float(seg["start"]))
    sub_sim = float(min_sub_sim.get(idx, 1.0))
    dur_score = min(dur, 8.0) / 8.0
    combined = dur_score + sub_sim
    return (-combined, -dur, -sub_sim, idx)


def _subsample_stable_pairs(
    stable_pairs: list[tuple[int, np.ndarray]],
    segments: list[dict[str, Any]],
    min_sub_sim: dict[int, float],
    max_samples: int,
) -> list[tuple[int, np.ndarray]]:
    """Subamostra pares estáveis em baldes temporais uniformes preservando cobertura do vídeo e ordem original."""
    if max_samples <= 0 or len(stable_pairs) <= max_samples:
        return stable_pairs

    starts = [float(segments[idx]["start"]) for idx, _ in stable_pairs]
    t_min = min(starts)
    t_max = max(starts)
    span = t_max - t_min

    if span <= 0.0:
        ranked = sorted(
            enumerate(stable_pairs),
            key=lambda item: _stable_pair_rank_key(item[1][0], segments, min_sub_sim),
        )
        chosen = sorted(ranked[:max_samples], key=lambda item: item[0])
        return [pair for _, pair in chosen]

    num_buckets = max_samples
    buckets: list[list[tuple[int, tuple[int, np.ndarray]]]] = [[] for _ in range(num_buckets)]
    for pos, (pair, start_t) in enumerate(zip(stable_pairs, starts)):
        b_idx = int(((start_t - t_min) / span) * num_buckets)
        if b_idx >= num_buckets:
            b_idx = num_buckets - 1
        elif b_idx < 0:
            b_idx = 0
        buckets[b_idx].append((pos, pair))

    non_empty_buckets: list[list[tuple[int, tuple[int, np.ndarray]]]] = []
    for bucket in buckets:
        if bucket:
            bucket.sort(key=lambda item: _stable_pair_rank_key(item[1][0], segments, min_sub_sim))
            non_empty_buckets.append(bucket)

    selected: list[tuple[int, tuple[int, np.ndarray]]] = []
    bucket_offsets = [0] * len(non_empty_buckets)
    active = list(range(len(non_empty_buckets)))

    while len(selected) < max_samples and active:
        remaining = max_samples - len(selected)
        if remaining >= len(active):
            next_active: list[int] = []
            for b_i in active:
                off = bucket_offsets[b_i]
                selected.append(non_empty_buckets[b_i][off])
                off += 1
                bucket_offsets[b_i] = off
                if off < len(non_empty_buckets[b_i]):
                    next_active.append(b_i)
            active = next_active
        else:
            candidates = [non_empty_buckets[b_i][bucket_offsets[b_i]] for b_i in active]
            candidates.sort(key=lambda item: _stable_pair_rank_key(item[1][0], segments, min_sub_sim))
            selected.extend(candidates[:remaining])
            break

    selected.sort(key=lambda item: item[0])
    return [pair for _, pair in selected]


def _select_stable_pairs(
    segments: list[dict[str, Any]],
    unmatched_indices: list[int],
    extracted_embs: dict[int, np.ndarray],
    min_sub_sim: dict[int, float],
    noisy_windows: set[int],
    max_samples: int = MAX_CLUSTERING_STABLE_SEGMENTS,
) -> list[tuple[int, np.ndarray]]:
    all_stable_pairs = [
        (idx, extracted_embs[idx])
        for idx in unmatched_indices
        if (float(segments[idx]["end"]) - float(segments[idx]["start"])) >= 1.4 and min_sub_sim.get(idx, 1.0) >= 0.28
    ]
    clean_stable_pairs = [
        pair for pair in all_stable_pairs if not _overlaps_noisy_window(segments[pair[0]], noisy_windows)
    ]
    if len(clean_stable_pairs) >= 6 or (all_stable_pairs and len(clean_stable_pairs) >= len(all_stable_pairs) * 0.5):
        filtered_out = len(all_stable_pairs) - len(clean_stable_pairs)
        if filtered_out > 0:
            print(
                f"[VOZES] Filtro acústico: {filtered_out} trecho(s) com Soundpad/sobreposição removidos "
                f"do cálculo de centróides ({len(clean_stable_pairs)} trechos limpos mantidos).",
                flush=True,
            )
        stable_pairs = clean_stable_pairs
    else:
        stable_pairs = all_stable_pairs

    if len(stable_pairs) < 2 and len(unmatched_indices) >= 2:
        fallback_pairs = [
            (idx, extracted_embs[idx])
            for idx in unmatched_indices
            if (float(segments[idx]["end"]) - float(segments[idx]["start"])) >= 1.1
        ]
        if len(fallback_pairs) >= 2:
            stable_pairs = fallback_pairs

    if max_samples > 0 and len(stable_pairs) > max_samples:
        total_before = len(stable_pairs)
        stable_pairs = _subsample_stable_pairs(stable_pairs, segments, min_sub_sim, max_samples)
        print(
            f"[VOZES] Subamostragem estratificada: {len(stable_pairs)} de {total_before} "
            f"trechos estáveis selecionados para agrupamento (teto={max_samples}).",
            flush=True,
        )
    return stable_pairs


def _compute_pruned_centroids(
    stable_vecs: list[np.ndarray],
    raw_labels: Any,
    top_clusters: list[Any],
) -> tuple[dict[int, np.ndarray], dict[int, int]]:
    """Calcula centróides por cluster com poda de outliers em 2 passos."""
    raw_centroids: dict[int, np.ndarray] = {}
    raw_sizes: dict[int, int] = {}
    for c in top_clusters:
        c_embs = [stable_vecs[i] for i, lbl in enumerate(raw_labels) if lbl == c]
        c_vec = _normalize_vec(np.mean(c_embs, axis=0))
        if c_vec is None:
            continue
        if len(c_embs) >= 3:
            inliers = [e for e in c_embs if float(np.dot(e, c_vec)) >= 0.45]
            if len(inliers) >= 2:
                c_embs = inliers
                refined = _normalize_vec(np.mean(c_embs, axis=0))
                c_vec = refined if refined is not None else c_vec
        raw_centroids[c] = c_vec
        raw_sizes[c] = len(c_embs)
    return raw_centroids, raw_sizes


def _merge_similar_centroids(
    raw_centroids: dict[int, np.ndarray],
    raw_sizes: dict[int, int],
) -> list[tuple[np.ndarray, int]]:
    """Funde clusters praticamente idênticos (mesma pessoa em tons diferentes: sim >= 0.65)."""
    merged_groups: list[tuple[np.ndarray, int]] = []
    for c, _ in sorted(raw_sizes.items(), key=lambda kv: kv[1], reverse=True):
        c_vec = raw_centroids[c]
        c_sz = raw_sizes[c]
        merged = False
        for g_i, (g_vec, g_sz) in enumerate(merged_groups):
            if float(np.dot(c_vec, g_vec)) < 0.65:
                continue
            comb = _normalize_vec((g_vec * float(g_sz)) + (c_vec * float(c_sz)))
            if comb is not None:
                merged_groups[g_i] = (comb, g_sz + c_sz)
                merged = True
                break
        if not merged:
            merged_groups.append((c_vec, c_sz))
    return merged_groups


def _reconcile_clusters_with_known_bank(
    merged_groups: list[tuple[np.ndarray, int]],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    """Verifica se algum cluster descoberto corresponde a um amigo conhecido no banco."""
    centroid_tags: dict[str, np.ndarray] = {}
    cluster_to_known: dict[str, str] = {}
    next_voz_idx = 1
    for g_vec, g_cnt in sorted(merged_groups, key=lambda x: x[1], reverse=True):
        assigned_known = None
        if known_bank:
            k_best, k_sim, _, k_sec = _score_known_profiles(g_vec, known_bank, session_profiles)
            if k_best and _sim_2dp(k_sim) >= 0.44 and (len(known_bank) == 1 or _margin_ok_2dp(k_sim, k_sec, 0.06)):
                assigned_known = k_best
        if not assigned_known:
            tag = f"Voz_{next_voz_idx}"
            next_voz_idx += 1
            centroid_tags[tag] = g_vec
            _log_unknown_cluster_diag(tag, g_vec, known_bank, session_profiles, g_cnt)
            continue
        if assigned_known in centroid_tags:
            comb = _normalize_vec(centroid_tags[assigned_known] + g_vec)
            centroid_tags[assigned_known] = comb if comb is not None else centroid_tags[assigned_known]
        else:
            centroid_tags[assigned_known] = g_vec
        cluster_to_known[assigned_known] = assigned_known
    return centroid_tags, cluster_to_known


def _score_unmatched_segment(
    vec: np.ndarray,
    centroid_tags: dict[str, np.ndarray],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> tuple[str | None, float, float]:
    """Pontua um segmento contra os centróides descobertos e confere empate/vitória no banco conhecido."""
    best_tag, best_sim, _, second_sim = _score_speaker_dict(vec, centroid_tags)
    if not known_bank:
        return best_tag, best_sim, second_sim
    k_best, k_sim, _, k_sec = _score_known_profiles(vec, known_bank, session_profiles)
    if not (k_best and _sim_2dp(k_sim) >= 0.44 and (len(known_bank) == 1 or _margin_ok_2dp(k_sim, k_sec, 0.05))):
        return best_tag, best_sim, second_sim
    if k_best == best_tag:
        return best_tag, max(best_sim, k_sim), max(second_sim, k_sec)
    if k_sim > best_sim:
        return k_best, k_sim, max(best_sim, k_sec)
    return best_tag, best_sim, second_sim


def _classify_unmatched_by_centroids(
    segments: list[dict[str, Any]],
    unmatched_indices: list[int],
    multi_speaker_indices: set[int],
    extracted_embs: dict[int, np.ndarray],
    centroid_tags: dict[str, np.ndarray],
    cluster_to_known: dict[str, str],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
    matched_by_name: dict[str, list[int]],
) -> None:
    """Classifica todas as falas restantes pelo centróide mais próximo (com verificação de margem)."""
    only_one_speaker = len(centroid_tags) <= 1 and len(matched_by_name) == 0
    for idx in unmatched_indices:
        if idx in multi_speaker_indices:
            continue
        seg = segments[idx]
        dur = float(seg["end"]) - float(seg["start"])
        best_tag, best_sim, second_sim = _score_unmatched_segment(
            extracted_embs[idx],
            centroid_tags,
            known_bank,
            session_profiles,
        )
        if only_one_speaker:
            thr = 0.35
            margin_ok = True
        else:
            thr = 0.46 if dur >= 1.0 else 0.48
            margin_ok = (
                (len(centroid_tags) <= 1) or _margin_ok_2dp(best_sim, second_sim, 0.04) or (_sim_2dp(best_sim) >= 0.56)
            )
        if best_tag and _sim_2dp(best_sim) >= thr and margin_ok:
            resolved_name = cluster_to_known.get(best_tag, best_tag)
            segments[idx]["speaker"] = resolved_name
            segments[idx]["cluster_tag"] = resolved_name
            segments[idx]["speaker_confidence"] = round(best_sim, 2)
            if resolved_name in known_bank:
                matched_by_name.setdefault(resolved_name, []).append(idx)
        else:
            segments[idx]["speaker"] = "Discord"


def _assign_fallback_single_cluster(
    segments: list[dict[str, Any]],
    unmatched_indices: list[int],
    multi_speaker_indices: set[int],
    extracted_embs: dict[int, np.ndarray],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> dict[str, np.ndarray]:
    """Atribui fallback 'Voz_1' quando há menos de 2 trechos estáveis para clusterizar."""
    centroid_tags: dict[str, np.ndarray] = {}
    fallback_vecs = [
        extracted_embs[idx] for idx in unmatched_indices if idx not in multi_speaker_indices and idx in extracted_embs
    ]
    if fallback_vecs:
        fb_centroid = _normalize_vec(np.mean(fallback_vecs, axis=0))
        if fb_centroid is not None:
            centroid_tags["Voz_1"] = fb_centroid
            _log_unknown_cluster_diag("Voz_1", fb_centroid, known_bank, session_profiles, len(fallback_vecs))
    for idx in unmatched_indices:
        if idx not in multi_speaker_indices:
            segments[idx]["speaker"] = "Voz_1"
            segments[idx]["cluster_tag"] = "Voz_1"
            segments[idx]["speaker_confidence"] = 0.75
    return centroid_tags


def _cluster_unmatched_segments(
    segments: list[dict[str, Any]],
    unmatched_indices: list[int],
    multi_speaker_indices: set[int],
    extracted_embs: dict[int, np.ndarray],
    min_sub_sim: dict[int, float],
    noisy_windows: set[int],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
    matched_by_name: dict[str, list[int]],
) -> tuple[dict[str, np.ndarray], dict[str, str]]:
    """Etapa 2: agrupa falas limpas ainda não identificadas e atribui centróides (Voz_X ou conhecido)."""
    centroid_tags: dict[str, np.ndarray] = {}
    cluster_to_known: dict[str, str] = {}

    stable_pairs = _select_stable_pairs(segments, unmatched_indices, extracted_embs, min_sub_sim, noisy_windows)
    if len(stable_pairs) < 2:
        if len(unmatched_indices) > 0:
            centroid_tags = _assign_fallback_single_cluster(
                segments,
                unmatched_indices,
                multi_speaker_indices,
                extracted_embs,
                known_bank,
                session_profiles,
            )
        return centroid_tags, cluster_to_known

    try:
        from sklearn.cluster import AgglomerativeClustering

        stable_vecs = [p[1] for p in stable_pairs]

        # Limiar mais restrito (0.45 => sim >= 0.55) impede fundir duas pessoas diferentes na mesma Voz_X
        clustering = AgglomerativeClustering(
            n_clusters=None,
            metric="cosine",
            linkage="average",
            distance_threshold=0.45,
        )
        raw_labels = clustering.fit_predict(stable_vecs)
        counts = Counter(raw_labels)

        min_cluster_segs = 3 if len(stable_pairs) >= 30 else 2
        top_clusters = [c for c, cnt in counts.most_common(12) if cnt >= min_cluster_segs]
        if not top_clusters:
            top_clusters = [counts.most_common(1)[0][0]]

        raw_centroids, raw_sizes = _compute_pruned_centroids(stable_vecs, raw_labels, top_clusters)
        merged_groups = _merge_similar_centroids(raw_centroids, raw_sizes)
        centroid_tags, cluster_to_known = _reconcile_clusters_with_known_bank(
            merged_groups,
            known_bank,
            session_profiles,
        )
        _classify_unmatched_by_centroids(
            segments,
            unmatched_indices,
            multi_speaker_indices,
            extracted_embs,
            centroid_tags,
            cluster_to_known,
            known_bank,
            session_profiles,
            matched_by_name,
        )
    except Exception as e:
        print(f"[VOZES] Aviso no agrupamento: {e}. Mantendo como 'Discord'.", flush=True)
        for idx in unmatched_indices:
            if idx not in multi_speaker_indices:
                segments[idx]["speaker"] = "Discord"

    return centroid_tags, cluster_to_known


def _build_active_ref_vecs(
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
    matched_by_name: dict[str, list[int]],
    centroid_tags: dict[str, np.ndarray],
    cluster_to_known: dict[str, str],
) -> dict[str, np.ndarray]:
    """Monta os vetores de referência dos locutores ativos neste vídeo."""
    active_ref_vecs: dict[str, np.ndarray] = {}
    for k_name, idx_list in matched_by_name.items():
        if idx_list and k_name in known_bank:
            active_ref_vecs[k_name] = session_profiles.get(k_name, known_bank[k_name]["centroid"])
    for tag, c_vec in centroid_tags.items():
        resolved = cluster_to_known.get(tag, tag)
        active_ref_vecs.setdefault(resolved, c_vec)
    return active_ref_vecs


def _has_multi_speaker_subvectors(
    sub_vecs: list[np.ndarray] | None,
    active_ref_vecs: dict[str, np.ndarray],
) -> bool:
    """Heurística A: metade inicial vs metade final pertencem claramente a 2 pessoas diferentes."""
    if not sub_vecs or len(sub_vecs) < 2:
        return False
    winners: set[str] = set()
    for w_vec in sub_vecs:
        w_best, w_sim, _, w_sec = _score_speaker_dict(w_vec, active_ref_vecs)
        if w_best and w_sim >= 0.46 and (w_sim - w_sec) >= 0.07:
            winners.add(w_best)
    return len(winners) >= 2


def _is_ambiguous_overlap_mixture(
    seg: dict[str, Any],
    emb: np.ndarray,
    seg_min_sub_sim: float,
    noisy_windows: set[int],
    active_ref_vecs: dict[str, np.ndarray],
) -> bool:
    """Heurística B: mistura simultânea ambígua entre >= 2 pessoas ativas (sem vencedor claro)."""
    cur_spk = str(seg.get("speaker") or "")
    _, b_sim, _, s_sim = _score_speaker_dict(emb, active_ref_vecs)
    in_noisy_window = _overlaps_noisy_window(seg, noisy_windows)
    ambiguous = (cur_spk == "Discord") or (in_noisy_window and b_sim < 0.50 and (b_sim - s_sim) < 0.06)
    return ambiguous and s_sim >= 0.30 and ((b_sim - s_sim) < 0.04 or seg_min_sub_sim < 0.22 or in_noisy_window)


def _apply_multi_speaker_labels(
    segments: list[dict[str, Any]],
    multi_speaker_indices: set[int],
) -> None:
    """Aplica o rótulo 'Vários' e metadados de sobreposição nos segmentos marcados."""
    for idx in multi_speaker_indices:
        segments[idx]["speaker"] = MULTI_SPEAKER_LABEL
        segments[idx]["multi_speaker"] = True
        segments[idx]["overlap"] = True
        segments[idx].pop("cluster_tag", None)
        segments[idx].pop("speaker_confidence", None)


def _detect_and_mark_overlaps(
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    extracted_embs: dict[int, np.ndarray],
    seg_sub_embs: dict[int, list[np.ndarray]],
    min_sub_sim: dict[int, float],
    noisy_windows: set[int],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
    matched_by_name: dict[str, list[int]],
    centroid_tags: dict[str, np.ndarray],
    cluster_to_known: dict[str, str],
    multi_speaker_indices: set[int],
) -> None:
    """Etapa 3: marca falas sobrepostas como 'Vários' quando há >= 2 locutores ativos no vídeo."""
    active_ref_vecs = _build_active_ref_vecs(
        known_bank,
        session_profiles,
        matched_by_name,
        centroid_tags,
        cluster_to_known,
    )
    if len(active_ref_vecs) < 2:
        _apply_multi_speaker_labels(segments, multi_speaker_indices)
        return

    for idx in discord_indices:
        if idx in multi_speaker_indices or idx not in extracted_embs:
            continue
        if _has_multi_speaker_subvectors(seg_sub_embs.get(idx), active_ref_vecs) or _is_ambiguous_overlap_mixture(
            segments[idx],
            extracted_embs[idx],
            min_sub_sim.get(idx, 1.0),
            noisy_windows,
            active_ref_vecs,
        ):
            multi_speaker_indices.add(idx)

    _apply_multi_speaker_labels(segments, multi_speaker_indices)


def _find_nearest_identified_neighbor(
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    pos: int,
    direction: int,
    generic_skip: set[str],
) -> tuple[str | None, float]:
    """Busca o vizinho identificado mais próximo na direção (-1 anterior, +1 posterior) até 1.0s."""
    seg = segments[discord_indices[pos]]
    step_range = range(pos - 1, -1, -1) if direction < 0 else range(pos + 1, len(discord_indices))
    for n_pos in step_range:
        n_seg = segments[discord_indices[n_pos]]
        gap = float(seg["start"]) - float(n_seg["end"]) if direction < 0 else float(n_seg["start"]) - float(seg["end"])
        n_name = str(n_seg.get("speaker") or "").strip()
        if n_name.lower() not in generic_skip:
            return n_name, gap
        if gap > 1.0:
            break
    return None, 999.0


def _select_interjection_candidate(
    prev_spk: str | None,
    prev_gap: float,
    next_spk: str | None,
    next_gap: float,
) -> tuple[str | None, float]:
    """Seleciona o locutor candidato ao resgate de interjeição e o limiar de cosseno exigido."""
    if prev_spk and next_spk and prev_spk == next_spk and prev_gap <= 0.80 and next_gap <= 0.80:
        return prev_spk, 0.30
    if prev_spk and prev_gap <= 0.45:
        return prev_spk, 0.35
    if next_spk and next_gap <= 0.45:
        return next_spk, 0.35
    return None, 0.0


def _rescue_short_interjections(
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    extracted_embs: dict[int, np.ndarray],
    noisy_windows: set[int],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
    centroid_tags: dict[str, np.ndarray],
    generic_skip: set[str],
) -> None:
    """Etapa 4: resgate de continuidade para interjeições curtas (< 0.90s) coladas a falas identificadas."""
    speaker_centroids: dict[str, np.ndarray] = {}
    for k_name, k_info in known_bank.items():
        speaker_centroids[k_name] = session_profiles.get(k_name, k_info["centroid"])
    for tag, c_vec in centroid_tags.items():
        speaker_centroids.setdefault(tag, c_vec)

    for pos, idx in enumerate(discord_indices):
        seg = segments[idx]
        if str(seg.get("speaker") or "").strip().lower() != "discord":
            continue
        dur = float(seg["end"]) - float(seg["start"])
        # Sobreposição apenas entre faixas (overlap=True sem multi_speaker) mantém o WAV do Discord limpo;
        # só descartamos mistura intra-Discord (multi_speaker) ou janelas ruidosas (Soundpad/caos).
        if dur >= 0.90 or seg.get("multi_speaker") or _overlaps_noisy_window(seg, noisy_windows):
            continue

        prev_spk, prev_gap = _find_nearest_identified_neighbor(segments, discord_indices, pos, -1, generic_skip)
        next_spk, next_gap = _find_nearest_identified_neighbor(segments, discord_indices, pos, +1, generic_skip)
        candidate_spk, min_cos = _select_interjection_candidate(prev_spk, prev_gap, next_spk, next_gap)
        if not candidate_spk:
            continue

        emb = extracted_embs.get(idx)
        ref = speaker_centroids.get(candidate_spk)
        if emb is None or ref is None or float(np.dot(emb, ref)) >= min_cos:
            seg["speaker"] = candidate_spk
            seg["cluster_tag"] = candidate_spk
            seg.setdefault("speaker_confidence", 0.55)


def _collect_speaker_samples(
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    min_sub_sim: dict[int, float],
    noisy_windows: set[int],
    known_bank: dict[str, dict[str, Any]],
    max_sim_by_friend: dict[str, float],
    generic_skip: set[str],
) -> dict[str, dict[str, Any]]:
    """Etapa 5: escolhe a melhor amostra limpa de cada locutor para o painel 'Quem é quem' e imprime o resumo."""
    speaker_samples: dict[str, dict[str, Any]] = {}
    grouped_indices: dict[str, list[int]] = {}
    for idx in discord_indices:
        spk = str(segments[idx].get("speaker") or "").strip()
        if spk.lower() in generic_skip or not spk:
            continue
        grouped_indices.setdefault(spk, []).append(idx)

    # Ordenar amigos reconhecidos e Voz_X por quantidade de falas
    for spk, idx_list in sorted(grouped_indices.items(), key=lambda kv: len(kv[1]), reverse=True):
        # Sobreposição apenas entre faixas (Host × Discord) mantém o WAV do Discord limpo;
        # filtramos mistura intra-Discord (multi_speaker) e janelas ruidosas (Soundpad/caos).
        clean_idxs = [
            i
            for i in idx_list
            if not segments[i].get("multi_speaker") and not _overlaps_noisy_window(segments[i], noisy_windows)
        ]

        def _quality_score(i: int) -> float:
            seg = segments[i]
            # _segment_sample_quality (voice_bank.py) ainda penaliza overlap=-1.0 mesmo sem multi_speaker.
            if seg.get("overlap") and not seg.get("multi_speaker"):
                seg = {**seg, "overlap": False}
            return _segment_sample_quality(seg, min_sub_sim.get(i, 1.0))

        ranked_clean = sorted(clean_idxs, key=_quality_score, reverse=True)
        if len(ranked_clean) >= 5:
            top_indices = ranked_clean[:5]
        else:
            seen_idxs = set(ranked_clean)
            fallback_rest = sorted(
                [i for i in idx_list if i not in seen_idxs],
                key=_quality_score,
                reverse=True,
            )
            top_indices = (ranked_clean + fallback_rest)[:5]

        best_idx = top_indices[0]
        best_seg = segments[best_idx]
        candidates = [
            {
                "start": segments[i]["start"],
                "end": segments[i]["end"],
                "duration": round(float(segments[i]["end"]) - float(segments[i]["start"]), 2),
                "text": segments[i].get("text", ""),
            }
            for i in top_indices
        ]
        is_known = spk in known_bank
        confs = [
            float(segments[i]["speaker_confidence"])
            for i in idx_list
            if segments[i].get("speaker_confidence") is not None
        ]
        avg_conf = round(sum(confs) / len(confs), 2) if confs else (0.7 if is_known else 0.6)
        speaker_samples[spk] = {
            "start": best_seg["start"],
            "end": best_seg["end"],
            "duration": round(float(best_seg["end"]) - float(best_seg["start"]), 2),
            "text": best_seg["text"],
            "candidates": candidates,
            "known": is_known,
            "avg_confidence": avg_conf,
            "segment_count": len(idx_list),
        }

    detected_tags = list(speaker_samples.keys())
    spk_counts = Counter(str(segments[i].get("speaker") or "Discord") for i in discord_indices)
    summary_str = ", ".join(f"{name}: {cnt}" for name, cnt in spk_counts.most_common(12))
    print(
        f"[VOZES] Agrupamento finalizado: {len(detected_tags)} vozes detectadas no Discord "
        f"({', '.join(detected_tags) or 'Nenhuma'}).",
        flush=True,
    )
    if summary_str:
        print(f"[VOZES] Resumo por locutor: {summary_str}", flush=True)
    if known_bank:
        unmatched_friends = [
            f"{name} (maior sim={max_sim_by_friend[name]:.2f})"
            for name in known_bank
            if spk_counts.get(name, 0) == 0 and max_sim_by_friend.get(name, -1.0) > -0.5
        ]
        if unmatched_friends:
            print(
                f"[VOZES] Perfis do banco sem correspondência neste vídeo: {', '.join(unmatched_friends)}",
                flush=True,
            )

    return speaker_samples
