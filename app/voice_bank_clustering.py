"""Agrupamento e identificação dos falantes de uma gravação (cluster_and_identify_speakers).

Separado de app/voice_bank.py (issue #14). O comportamento é o mesmo; os nomes que os testes
trocam (pasta do banco, classificador, extração de embeddings) são lidos sempre por `vb.`.
"""
import gc
import time
import numpy as np
import soundfile as sf
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any, Callable
from collections import Counter
from app.config import HOST_SPEAKER_NAME
from app import voice_bank as vb
from app.voice_bank import MIN_RECOGNITION_SEC, MULTI_SPEAKER_LABEL, _build_sub_windows, _load_friend_prototypes, _normalize_vec, _score_against_prototypes, _score_speaker_dict, _segment_sample_quality


def cluster_and_identify_speakers(
    discord_wav_path: Path,
    segments: List[Dict],
    known_profiles: Dict[str, np.ndarray],
    progress_callback: Optional[Callable[[str, float], None]] = None,
    chunk_timeline: Optional[List[Tuple[float, float, Path]]] = None,
    hype_scores: Optional[List[Dict[str, Any]]] = None
) -> Tuple[List[Dict], Dict[str, Dict[str, Any]]]:
    """
    segments: lista de dicts com 'start', 'end', 'text', etc.
    Suporta tanto um único arquivo WAV quanto blocos segmentados em SSD (chunk_timeline / diretório),
    consumindo apenas ~20-40 MB de RAM mesmo em gravações de 10 horas.
    """
    classifier = vb.get_classifier()
    is_segmented = bool(chunk_timeline) or discord_wav_path.is_dir()

    audio_data = None
    sr = 16000
    timeline: List[Tuple[float, float, Path]] = []
    chunk_cache: Dict[int, np.ndarray] = {}

    if is_segmented:
        if chunk_timeline:
            timeline = chunk_timeline
        else:
            offset = 0.0
            for p in sorted(discord_wav_path.glob("disc_*.wav")):
                info = sf.info(str(p))
                sr = info.samplerate
                dur = info.frames / float(sr)
                timeline.append((offset, offset + dur, p))
                offset += dur
        print(f"[VOZES] Modo segmentado (SSD): lendo {len(timeline)} bloco(s) sob demanda (~20 MB RAM)...", flush=True)
    else:
        print(f"[VOZES] Carregando áudio do Discord: {discord_wav_path.name}...", flush=True)
        audio_data, sr = sf.read(str(discord_wav_path), dtype="float32")

    def _get_block(b_idx: int) -> np.ndarray:
        if b_idx not in chunk_cache:
            # Mantém no máximo 2 blocos em RAM (~38 MB) para tratar falas que cruzam fronteiras
            if len(chunk_cache) >= 2:
                oldest = next(iter(chunk_cache))
                del chunk_cache[oldest]
            arr, _ = sf.read(str(timeline[b_idx][2]), dtype="float32")
            if arr.ndim > 1:
                arr = arr.mean(axis=1)
            chunk_cache[b_idx] = arr
        return chunk_cache[b_idx]

    def _slice_audio(start_sec: float, end_sec: float) -> np.ndarray:
        if not is_segmented:
            s_sample = max(0, int(start_sec * sr))
            e_sample = min(len(audio_data), int(end_sec * sr))
            return audio_data[s_sample:e_sample]

        parts = []
        for b_idx, (b_start, b_end, _) in enumerate(timeline):
            if b_end <= start_sec:
                continue
            if b_start >= end_sec:
                break
            arr = _get_block(b_idx)
            loc_s = max(0, int((max(start_sec, b_start) - b_start) * sr))
            loc_e = min(len(arr), int((min(end_sec, b_end) - b_start) * sr))
            if loc_e > loc_s:
                parts.append(arr[loc_s:loc_e])
        if not parts:
            return np.zeros(0, dtype=np.float32)
        return parts[0] if len(parts) == 1 else np.concatenate(parts)

    # Enriquecer perfis conhecidos com matriz de protótipos individuais (quando existir pasta em vozes_amigos/)
    known_bank: Dict[str, Dict[str, Any]] = {}
    for name, ref_vec in (known_profiles or {}).items():
        normed = _normalize_vec(ref_vec)
        if normed is None:
            continue
        friend_dir = vb.VOICE_BANK_DIR / name
        if friend_dir.is_dir():
            c_vec, proto_mat = _load_friend_prototypes(friend_dir, normed, classifier=classifier)
        else:
            c_vec, proto_mat = normed, None
        known_bank[name] = {"centroid": c_vec, "prototypes": proto_mat}

    host_low = HOST_SPEAKER_NAME.strip().lower()
    discord_indices = [
        idx for idx, s in enumerate(segments)
        if str(s.get("speaker") or "").strip().lower() != host_low
    ]
    total_discord = len(discord_indices)
    print(f"[VOZES] Analisando timbres vocais em {total_discord} falas do Discord (GPU mini-batch, janela ótima 8s)...", flush=True)

    extracted_embs: Dict[int, np.ndarray] = {}
    sub_embs_raw: Dict[int, np.ndarray] = {}
    sub_win_counts: Dict[int, int] = {}
    last_log_t = time.time()
    t_start = time.time()

    pending_items: List[Tuple[int, np.ndarray]] = []
    pending_sub_items: List[Tuple[int, np.ndarray]] = []
    processed_count = 0

    def _flush_pending(force_log: bool = False):
        nonlocal last_log_t
        if pending_items:
            batch_res = vb.extract_embeddings_batch(
                classifier, pending_items, sample_rate=sr, batch_size=12, min_sec=MIN_RECOGNITION_SEC
            )
            extracted_embs.update(batch_res)
            pending_items.clear()
        if pending_sub_items:
            sub_res = vb.extract_embeddings_batch(
                classifier, pending_sub_items, sample_rate=sr, batch_size=12, min_sec=1.0
            )
            sub_embs_raw.update(sub_res)
            pending_sub_items.clear()
        now_t = time.time()
        if force_log or (now_t - last_log_t) >= 2.5:
            last_log_t = now_t
            pct = processed_count / max(1, total_discord)
            print(f"[VOZES] Processando timbres do Discord: {processed_count}/{total_discord} ({pct*100:.0f}%) | {len(extracted_embs)} embeddings...", flush=True)
            if progress_callback:
                current_pct = 0.80 + (pct * 0.06)
                progress_callback(f"Identificando timbres dos amigos no Discord [{processed_count}/{total_discord}]...", current_pct)

    min_rec_samples = int(sr * MIN_RECOGNITION_SEC)
    for idx in discord_indices:
        processed_count += 1
        seg = segments[idx]
        dur = float(seg["end"]) - float(seg["start"])
        if dur >= MIN_RECOGNITION_SEC:
            chunk = _slice_audio(seg["start"], seg["end"])
            if len(chunk) >= min_rec_samples:
                pending_items.append((idx, chunk))
                sub_wins = _build_sub_windows(chunk, sample_rate=sr)
                if len(sub_wins) >= 2:
                    sub_win_counts[idx] = len(sub_wins)
                    for w_i, w_arr in enumerate(sub_wins):
                        pending_sub_items.append((idx * 8 + w_i, w_arr))
        if len(pending_items) >= 48:
            _flush_pending(force_log=False)

    _flush_pending(force_log=True)

    chunk_cache.clear()
    if audio_data is not None:
        del audio_data
    gc.collect()

    elapsed_extract = time.time() - t_start
    print(f"[VOZES] Extração concluída: {len(extracted_embs)} amostras de voz em {elapsed_extract:.1f}s.", flush=True)

    # Mapear sub-janelas e consistência interna de cada trecho >= 2.2s
    seg_sub_embs: Dict[int, List[np.ndarray]] = {}
    min_sub_sim: Dict[int, float] = {}
    for idx, cnt in sub_win_counts.items():
        vecs = [sub_embs_raw[idx * 8 + w_i] for w_i in range(cnt) if (idx * 8 + w_i) in sub_embs_raw]
        if len(vecs) >= 2:
            seg_sub_embs[idx] = vecs
            pair_min = 1.0
            for a_i in range(len(vecs)):
                for b_i in range(a_i + 1, len(vecs)):
                    s_val = float(np.dot(vecs[a_i], vecs[b_i]))
                    if s_val < pair_min:
                        pair_min = s_val
            min_sub_sim[idx] = pair_min

    # Janelas ruidosas globais (Soundpad ou Caos Anfitrião+Discord)
    noisy_windows = set()
    if hype_scores:
        for h in hype_scores:
            if h.get("soundpad") or h.get("is_chaos"):
                noisy_windows.add(int(float(h.get("start", 0.0)) // 5))

    def _overlaps_noisy_window(seg: Dict[str, Any]) -> bool:
        if not noisy_windows:
            return False
        w_s = int(float(seg["start"]) // 5)
        w_e = int(float(seg["end"]) // 5)
        return any(w in noisy_windows for w in range(w_s, w_e + 1))

    multi_speaker_indices = set()

    # 1A. Passada 1: descobrir falas-âncora limpas nesta gravação para calibrar perfis à sessão atual
    session_profiles: Dict[str, np.ndarray] = {}
    if known_bank:
        seed_embs_by_friend: Dict[str, List[np.ndarray]] = {}
        for idx in discord_indices:
            if idx not in extracted_embs:
                continue
            seg = segments[idx]
            dur = float(seg["end"]) - float(seg["start"])
            if dur < 1.2 or _overlaps_noisy_window(seg) or min_sub_sim.get(idx, 1.0) < 0.30:
                continue
            emb = extracted_embs[idx]
            scores = {
                name: _score_against_prototypes(emb, info["centroid"], info.get("prototypes"))
                for name, info in known_bank.items()
            }
            ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
            best_name, best_sim = ranked[0]
            second_sim = ranked[1][1] if len(ranked) > 1 else -1.0
            if round(float(best_sim), 2) >= 0.50 and (len(known_bank) == 1 or round(round(float(best_sim), 2) - round(float(second_sim), 2), 2) >= 0.08):
                seed_embs_by_friend.setdefault(best_name, []).append(emb)

        for name, seed_list in seed_embs_by_friend.items():
            if len(seed_list) >= 2:
                seed_mean = _normalize_vec(np.mean(seed_list, axis=0))
                if seed_mean is not None:
                    blended = _normalize_vec((0.45 * known_bank[name]["centroid"]) + (0.55 * seed_mean))
                    if blended is not None:
                        session_profiles[name] = blended
                        print(
                            f"[VOZES] Calibração de sessão para '{name}': {len(seed_list)} falas-âncora limpas.",
                            flush=True,
                        )

    def _sim_2dp(val: float) -> float:
        return round(float(val), 2)

    def _margin_ok_2dp(best_val: float, second_val: float, req_margin: float) -> bool:
        return round(_sim_2dp(best_val) - _sim_2dp(second_val), 2) >= req_margin

    def _rank_known_profiles(emb: np.ndarray) -> List[Tuple[str, float]]:
        ranked: List[Tuple[str, float]] = []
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

    def _score_known_profiles(emb: np.ndarray) -> Tuple[Optional[str], float, Optional[str], float]:
        ranked = _rank_known_profiles(emb)
        if not ranked:
            return None, -1.0, None, -1.0
        best_name, best_sim = ranked[0]
        second_name, second_sim = ranked[1] if len(ranked) > 1 else (None, -1.0)
        return best_name, best_sim, second_name, second_sim

    def _log_unknown_cluster_diag(tag: str, vec: np.ndarray, approx_segs: int = 0) -> None:
        if not known_bank:
            return
        ranked = _rank_known_profiles(vec)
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

    # Detectar troca entre >= 2 amigos conhecidos dentro de um mesmo segmento longo
    if len(known_bank) >= 2:
        for idx, sub_vecs in seg_sub_embs.items():
            winners = set()
            for w_vec in sub_vecs:
                w_best, w_sim, _, w_sec = _score_known_profiles(w_vec)
                if w_best and _sim_2dp(w_sim) >= 0.48 and _margin_ok_2dp(w_sim, w_sec, 0.08):
                    winners.add(w_best)
            if len(winners) >= 2:
                multi_speaker_indices.add(idx)

    # 1B. Passada 2: classificar todas as falas limpas contra o Banco de Vozes calibrado
    unmatched_indices: List[int] = []
    matched_by_name: Dict[str, List[int]] = {}
    max_sim_by_friend: Dict[str, float] = {name: -1.0 for name in known_bank}

    for idx in discord_indices:
        if idx in multi_speaker_indices:
            continue
        if idx not in extracted_embs:
            segments[idx]["speaker"] = "Discord"
            continue
        if not known_bank:
            unmatched_indices.append(idx)
            continue

        seg = segments[idx]
        dur = float(seg["end"]) - float(seg["start"])
        emb = extracted_embs[idx]
        ranked_scores = _rank_known_profiles(emb)
        for k_name, k_val in ranked_scores:
            if k_val > max_sim_by_friend.get(k_name, -1.0):
                max_sim_by_friend[k_name] = k_val
        best_match = ranked_scores[0][0] if ranked_scores else None
        best_sim = ranked_scores[0][1] if ranked_scores else -1.0
        second_sim = ranked_scores[1][1] if len(ranked_scores) > 1 else -1.0

        in_session = bool(best_match and best_match in session_profiles)
        if in_session:
            thr = 0.42 if dur >= 1.0 else 0.45
        elif len(known_bank) > 1:
            thr = 0.47 if dur >= 1.0 else 0.50
        else:
            thr = 0.50 if dur >= 1.0 else 0.53

        if _overlaps_noisy_window(seg):
            thr = max(thr, 0.52)

        req_margin = 0.03 if _sim_2dp(best_sim) >= 0.58 else 0.05
        if _overlaps_noisy_window(seg):
            req_margin = max(req_margin, 0.06)
        margin_ok = (len(known_bank) == 1) or _margin_ok_2dp(best_sim, second_sim, req_margin)

        if best_match and _sim_2dp(best_sim) >= thr and margin_ok:
            segments[idx]["speaker"] = best_match
            segments[idx]["cluster_tag"] = best_match
            segments[idx]["speaker_confidence"] = round(best_sim, 2)
            matched_by_name.setdefault(best_match, []).append(idx)
        else:
            unmatched_indices.append(idx)

    # 2. Agrupamento por timbre das falas limpas ainda não identificadas
    speaker_samples: Dict[str, Dict[str, Any]] = {}
    centroid_tags: Dict[str, np.ndarray] = {}
    cluster_to_known: Dict[str, str] = {}

    all_stable_pairs = [
        (idx, extracted_embs[idx]) for idx in unmatched_indices
        if (float(segments[idx]["end"]) - float(segments[idx]["start"])) >= 1.4
        and min_sub_sim.get(idx, 1.0) >= 0.28
    ]
    clean_stable_pairs = [
        pair for pair in all_stable_pairs
        if not _overlaps_noisy_window(segments[pair[0]])
    ]
    if len(clean_stable_pairs) >= 6 or (all_stable_pairs and len(clean_stable_pairs) >= len(all_stable_pairs) * 0.5):
        filtered_out = len(all_stable_pairs) - len(clean_stable_pairs)
        if filtered_out > 0:
            print(
                f"[VOZES] Filtro acústico: {filtered_out} trecho(s) com Soundpad/sobreposição removidos "
                f"do cálculo de centróides ({len(clean_stable_pairs)} trechos limpos mantidos).",
                flush=True
            )
        stable_pairs = clean_stable_pairs
    else:
        stable_pairs = all_stable_pairs

    if len(stable_pairs) < 2 and len(unmatched_indices) >= 2:
        fallback_pairs = [
            (idx, extracted_embs[idx]) for idx in unmatched_indices
            if (float(segments[idx]["end"]) - float(segments[idx]["start"])) >= 1.1
        ]
        if len(fallback_pairs) >= 2:
            stable_pairs = fallback_pairs

    if len(stable_pairs) >= 2:
        try:
            from sklearn.cluster import AgglomerativeClustering
            stable_vecs = [p[1] for p in stable_pairs]

            # Limiar mais restrito (0.45 => sim >= 0.55) impede fundir duas pessoas diferentes na mesma Voz_X
            clustering = AgglomerativeClustering(
                n_clusters=None,
                metric="cosine",
                linkage="average",
                distance_threshold=0.45
            )
            raw_labels = clustering.fit_predict(stable_vecs)
            counts = Counter(raw_labels)

            min_cluster_segs = 3 if len(stable_pairs) >= 30 else 2
            top_clusters = [c for c, cnt in counts.most_common(12) if cnt >= min_cluster_segs]
            if not top_clusters:
                top_clusters = [counts.most_common(1)[0][0]]

            # Centróide com poda de outliers (2 passos)
            raw_centroids: Dict[int, np.ndarray] = {}
            raw_sizes: Dict[int, int] = {}
            for c in top_clusters:
                c_embs = [stable_vecs[i] for i, l in enumerate(raw_labels) if l == c]
                c_vec = _normalize_vec(np.mean(c_embs, axis=0))
                if c_vec is None:
                    continue
                if len(c_embs) >= 3:
                    inliers = [e for e in c_embs if float(np.dot(e, c_vec)) >= 0.45]
                    if len(inliers) >= 2:
                        c_embs = inliers
                        refined = _normalize_vec(np.mean(c_embs, axis=0))
                        if refined is not None:
                            c_vec = refined
                raw_centroids[c] = c_vec
                raw_sizes[c] = len(c_embs)

            # Fundir apenas clusters praticamente idênticos (mesma pessoa em tons diferentes: sim >= 0.65)
            merged_groups: List[Tuple[np.ndarray, int]] = []
            for c, _ in sorted(raw_sizes.items(), key=lambda kv: kv[1], reverse=True):
                c_vec = raw_centroids[c]
                c_sz = raw_sizes[c]
                merged = False
                for g_i, (g_vec, g_sz) in enumerate(merged_groups):
                    if float(np.dot(c_vec, g_vec)) >= 0.65:
                        comb = _normalize_vec((g_vec * float(g_sz)) + (c_vec * float(c_sz)))
                        if comb is not None:
                            merged_groups[g_i] = (comb, g_sz + c_sz)
                            merged = True
                            break
                if not merged:
                    merged_groups.append((c_vec, c_sz))

            # Verificar se algum cluster descoberto corresponde a um amigo conhecido no banco
            next_voz_idx = 1
            for g_vec, g_cnt in sorted(merged_groups, key=lambda x: x[1], reverse=True):
                assigned_known = None
                if known_bank:
                    k_best, k_sim, _, k_sec = _score_known_profiles(g_vec)
                    if k_best and _sim_2dp(k_sim) >= 0.44 and (len(known_bank) == 1 or _margin_ok_2dp(k_sim, k_sec, 0.06)):
                        assigned_known = k_best
                if assigned_known:
                    if assigned_known in centroid_tags:
                        comb = _normalize_vec(centroid_tags[assigned_known] + g_vec)
                        if comb is not None:
                            centroid_tags[assigned_known] = comb
                    else:
                        centroid_tags[assigned_known] = g_vec
                    cluster_to_known[assigned_known] = assigned_known
                else:
                    tag = f"Voz_{next_voz_idx}"
                    next_voz_idx += 1
                    centroid_tags[tag] = g_vec
                    _log_unknown_cluster_diag(tag, g_vec, g_cnt)

            # Classificar todas as falas restantes pelo centróide mais próximo (com verificação de margem)
            only_one_speaker = (len(centroid_tags) <= 1 and len(matched_by_name) == 0)
            for idx in unmatched_indices:
                if idx in multi_speaker_indices:
                    continue
                seg = segments[idx]
                dur = float(seg["end"]) - float(seg["start"])
                vec = extracted_embs[idx]
                best_tag, best_sim, _, second_sim = _score_speaker_dict(vec, centroid_tags)

                # Conferir também contra known_bank caso um amigo já conhecido vença os clusters desconhecidos
                if known_bank:
                    k_best, k_sim, _, k_sec = _score_known_profiles(vec)
                    if k_best and _sim_2dp(k_sim) >= 0.44 and (len(known_bank) == 1 or _margin_ok_2dp(k_sim, k_sec, 0.05)):
                        if k_best == best_tag:
                            best_sim = max(best_sim, k_sim)
                            second_sim = max(second_sim, k_sec)
                        elif k_sim > best_sim:
                            second_sim = max(best_sim, k_sec)
                            best_tag = k_best
                            best_sim = k_sim

                if only_one_speaker:
                    thr = 0.35
                    margin_ok = True
                else:
                    thr = 0.46 if dur >= 1.0 else 0.48
                    margin_ok = (len(centroid_tags) <= 1) or _margin_ok_2dp(best_sim, second_sim, 0.04) or (_sim_2dp(best_sim) >= 0.56)

                if best_tag and _sim_2dp(best_sim) >= thr and margin_ok:
                    resolved_name = cluster_to_known.get(best_tag, best_tag)
                    segments[idx]["speaker"] = resolved_name
                    segments[idx]["cluster_tag"] = resolved_name
                    segments[idx]["speaker_confidence"] = round(best_sim, 2)
                    if resolved_name in known_bank:
                        matched_by_name.setdefault(resolved_name, []).append(idx)
                else:
                    segments[idx]["speaker"] = "Discord"

        except Exception as e:
            print(f"[VOZES] Aviso no agrupamento: {e}. Mantendo como 'Discord'.", flush=True)
            for idx in unmatched_indices:
                if idx not in multi_speaker_indices:
                    segments[idx]["speaker"] = "Discord"

    elif len(unmatched_indices) > 0:
        fallback_vecs = [extracted_embs[idx] for idx in unmatched_indices if idx not in multi_speaker_indices and idx in extracted_embs]
        if fallback_vecs:
            fb_centroid = _normalize_vec(np.mean(fallback_vecs, axis=0))
            if fb_centroid is not None:
                centroid_tags["Voz_1"] = fb_centroid
                _log_unknown_cluster_diag("Voz_1", fb_centroid, len(fallback_vecs))
        for idx in unmatched_indices:
            if idx not in multi_speaker_indices:
                segments[idx]["speaker"] = "Voz_1"
                segments[idx]["cluster_tag"] = "Voz_1"
                segments[idx]["speaker_confidence"] = 0.75

    # 3. Detecção real de múltiplas vozes falando juntas (SOMENTE se há >= 2 locutores ativos no vídeo)
    active_ref_vecs: Dict[str, np.ndarray] = {}
    for k_name, idx_list in matched_by_name.items():
        if idx_list and k_name in known_bank:
            active_ref_vecs[k_name] = session_profiles.get(k_name, known_bank[k_name]["centroid"])
    for tag, c_vec in centroid_tags.items():
        resolved = cluster_to_known.get(tag, tag)
        active_ref_vecs.setdefault(resolved, c_vec)

    if len(active_ref_vecs) >= 2:
        for idx in discord_indices:
            if idx in multi_speaker_indices or idx not in extracted_embs:
                continue
            seg = segments[idx]
            sub_vecs = seg_sub_embs.get(idx)
            # A) Metade inicial vs metade final pertencem claramente a 2 pessoas diferentes deste vídeo
            if sub_vecs and len(sub_vecs) >= 2:
                winners = set()
                for w_vec in sub_vecs:
                    w_best, w_sim, _, w_sec = _score_speaker_dict(w_vec, active_ref_vecs)
                    if w_best and w_sim >= 0.46 and (w_sim - w_sec) >= 0.07:
                        winners.add(w_best)
                if len(winners) >= 2:
                    multi_speaker_indices.add(idx)
                    continue

            # B) Mistura simultânea ambígua entre >= 2 pessoas ativas (sem vencedor claro)
            cur_spk = str(seg.get("speaker") or "")
            b_spk, b_sim, _, s_sim = _score_speaker_dict(extracted_embs[idx], active_ref_vecs)
            ambiguous = (cur_spk == "Discord") or (_overlaps_noisy_window(seg) and b_sim < 0.50 and (b_sim - s_sim) < 0.06)
            if ambiguous and s_sim >= 0.30 and ((b_sim - s_sim) < 0.04 or min_sub_sim.get(idx, 1.0) < 0.22 or _overlaps_noisy_window(seg)):
                multi_speaker_indices.add(idx)

    for idx in multi_speaker_indices:
        segments[idx]["speaker"] = MULTI_SPEAKER_LABEL
        segments[idx]["multi_speaker"] = True
        segments[idx]["overlap"] = True
        segments[idx].pop("cluster_tag", None)
        segments[idx].pop("speaker_confidence", None)

    # 4. Resgate de continuidade para interjeições curtas (< 0.90s) coladas a falas identificadas
    speaker_centroids: Dict[str, np.ndarray] = {}
    for k_name, k_info in known_bank.items():
        speaker_centroids[k_name] = session_profiles.get(k_name, k_info["centroid"])
    for tag, c_vec in centroid_tags.items():
        speaker_centroids.setdefault(tag, c_vec)

    generic_skip = {host_low, "discord", MULTI_SPEAKER_LABEL.lower(), "vários", "varios"}
    for pos, idx in enumerate(discord_indices):
        seg = segments[idx]
        if str(seg.get("speaker") or "").strip().lower() != "discord":
            continue
        dur = float(seg["end"]) - float(seg["start"])
        if dur >= 0.90 or seg.get("multi_speaker") or seg.get("overlap") or _overlaps_noisy_window(seg):
            continue

        prev_spk = None
        prev_gap = 999.0
        for p_pos in range(pos - 1, -1, -1):
            p_idx = discord_indices[p_pos]
            p_seg = segments[p_idx]
            p_name = str(p_seg.get("speaker") or "").strip()
            if p_name.lower() not in generic_skip:
                prev_spk = p_name
                prev_gap = float(seg["start"]) - float(p_seg["end"])
                break
            if float(seg["start"]) - float(p_seg["end"]) > 1.0:
                break

        next_spk = None
        next_gap = 999.0
        for n_pos in range(pos + 1, len(discord_indices)):
            n_idx = discord_indices[n_pos]
            n_seg = segments[n_idx]
            n_name = str(n_seg.get("speaker") or "").strip()
            if n_name.lower() not in generic_skip:
                next_spk = n_name
                next_gap = float(n_seg["start"]) - float(seg["end"])
                break
            if float(n_seg["start"]) - float(seg["end"]) > 1.0:
                break

        rescued_spk = None
        if prev_spk and next_spk and prev_spk == next_spk and prev_gap <= 0.80 and next_gap <= 0.80:
            emb = extracted_embs.get(idx)
            ref = speaker_centroids.get(prev_spk)
            if emb is None or ref is None or float(np.dot(emb, ref)) >= 0.30:
                rescued_spk = prev_spk
        elif prev_spk and prev_gap <= 0.45:
            emb = extracted_embs.get(idx)
            ref = speaker_centroids.get(prev_spk)
            if emb is None or ref is None or float(np.dot(emb, ref)) >= 0.35:
                rescued_spk = prev_spk
        elif next_spk and next_gap <= 0.45:
            emb = extracted_embs.get(idx)
            ref = speaker_centroids.get(next_spk)
            if emb is None or ref is None or float(np.dot(emb, ref)) >= 0.35:
                rescued_spk = next_spk

        if rescued_spk:
            seg["speaker"] = rescued_spk
            seg["cluster_tag"] = rescued_spk
            seg.setdefault("speaker_confidence", 0.55)

    # 5. Coletar a melhor amostra LIMPA de cada locutor para o painel "Quem é quem"
    grouped_indices: Dict[str, List[int]] = {}
    for idx in discord_indices:
        spk = str(segments[idx].get("speaker") or "").strip()
        if spk.lower() in generic_skip or not spk:
            continue
        grouped_indices.setdefault(spk, []).append(idx)

    # Ordenar amigos reconhecidos e Voz_X por quantidade de falas
    for spk, idx_list in sorted(grouped_indices.items(), key=lambda kv: len(kv[1]), reverse=True):
        clean_idxs = [
            i for i in idx_list
            if not segments[i].get("multi_speaker")
            and not segments[i].get("overlap")
            and not _overlaps_noisy_window(segments[i])
        ]
        pool = clean_idxs if clean_idxs else idx_list
        best_idx = max(pool, key=lambda i: _segment_sample_quality(segments[i], min_sub_sim.get(i, 1.0)))
        best_seg = segments[best_idx]
        is_known = spk in known_bank
        confs = [float(segments[i]["speaker_confidence"]) for i in idx_list if segments[i].get("speaker_confidence") is not None]
        avg_conf = round(sum(confs) / len(confs), 2) if confs else (0.7 if is_known else 0.6)
        speaker_samples[spk] = {
            "start": best_seg["start"],
            "end": best_seg["end"],
            "duration": round(float(best_seg["end"]) - float(best_seg["start"]), 2),
            "text": best_seg["text"],
            "known": is_known,
            "avg_confidence": avg_conf,
            "segment_count": len(idx_list),
        }

    detected_tags = list(speaker_samples.keys())
    spk_counts = Counter(str(segments[i].get("speaker") or "Discord") for i in discord_indices)
    summary_str = ", ".join(f"{name}: {cnt}" for name, cnt in spk_counts.most_common(12))
    print(f"[VOZES] Agrupamento finalizado: {len(detected_tags)} vozes detectadas no Discord ({', '.join(detected_tags) or 'Nenhuma'}).", flush=True)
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
                flush=True
            )

    return segments, speaker_samples
