"""Agrupamento e identificação dos falantes de uma gravação (cluster_and_identify_speakers).

Separado de app/voice_bank.py (issue #14). Os nomes que os testes trocam (pasta do banco,
classificador, extração de embeddings) são lidos sempre por `vb.`.
As etapas de agrupamento de desconhecidos, sobreposição, resgate de falas curtas e seleção
de amostras ficam em `app/voice_bank_refinement.py`.
"""

import gc
import time
from pathlib import Path
from typing import Any
from collections.abc import Callable

import numpy as np
import soundfile as sf

from app import voice_bank as vb
from app.config import HOST_SPEAKER_NAME
from app.voice_bank import (
    MIN_RECOGNITION_SEC,
    MULTI_SPEAKER_LABEL,
    _build_sub_windows,
    _load_friend_prototypes,
    _normalize_vec,
    _score_against_prototypes,
)
from app.voice_bank_refinement import (
    _build_noisy_windows,
    _cluster_unmatched_segments,
    _collect_speaker_samples,
    _detect_and_mark_overlaps,
    _margin_ok_2dp,
    _overlaps_noisy_window,
    _rank_known_profiles,
    _rescue_short_interjections,
    _score_known_profiles,
    _sim_2dp,
)


def _build_known_bank(
    known_profiles: dict[str, np.ndarray],
    classifier: Any,
) -> dict[str, dict[str, Any]]:
    """Enriquece perfis conhecidos com matriz de protótipos individuais (quando existir pasta em vozes_amigos/)."""
    known_bank: dict[str, dict[str, Any]] = {}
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
    return known_bank


def _extract_discord_embeddings(
    discord_wav_path: Path,
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    classifier: Any,
    progress_callback: Callable[[str, float], None] | None = None,
    chunk_timeline: list[tuple[float, float, Path]] | None = None,
) -> tuple[dict[int, np.ndarray], dict[int, list[np.ndarray]], dict[int, float]]:
    """Lê o áudio (único ou segmentado em SSD) e extrai embeddings + consistência de sub-janelas."""
    is_segmented = bool(chunk_timeline) or discord_wav_path.is_dir()

    audio_data: np.ndarray | None = None
    sr = 16000
    timeline: list[tuple[float, float, Path]] = []
    chunk_cache: dict[int, np.ndarray] = {}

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
            assert audio_data is not None
            s_sample = max(0, int(start_sec * sr))
            e_sample = min(len(audio_data), int(end_sec * sr))
            return audio_data[s_sample:e_sample]

        parts: list[np.ndarray] = []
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

    total_discord = len(discord_indices)
    print(
        f"[VOZES] Analisando timbres vocais em {total_discord} falas do Discord (GPU mini-batch, janela ótima 8s)...",
        flush=True,
    )

    extracted_embs: dict[int, np.ndarray] = {}
    sub_embs_raw: dict[int, np.ndarray] = {}
    sub_win_counts: dict[int, int] = {}
    last_log_t = time.time()
    t_start = time.time()

    pending_items: list[tuple[int, np.ndarray]] = []
    pending_sub_items: list[tuple[int, np.ndarray]] = []
    processed_count = 0

    def _flush_pending(force_log: bool = False) -> None:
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
            print(
                f"[VOZES] Processando timbres do Discord: {processed_count}/{total_discord} ({pct * 100:.0f}%) | {len(extracted_embs)} embeddings...",
                flush=True,
            )
            if progress_callback:
                current_pct = 0.80 + (pct * 0.06)
                progress_callback(
                    f"Identificando timbres dos amigos no Discord [{processed_count}/{total_discord}]...", current_pct
                )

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
    seg_sub_embs: dict[int, list[np.ndarray]] = {}
    min_sub_sim: dict[int, float] = {}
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

    return extracted_embs, seg_sub_embs, min_sub_sim


def _calibrate_session_profiles(
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    extracted_embs: dict[int, np.ndarray],
    min_sub_sim: dict[int, float],
    noisy_windows: set[int],
    known_bank: dict[str, dict[str, Any]],
) -> dict[str, np.ndarray]:
    """Passada 1: descobre falas-âncora limpas nesta gravação para calibrar perfis à sessão atual."""
    session_profiles: dict[str, np.ndarray] = {}
    if not known_bank:
        return session_profiles

    seed_embs_by_friend: dict[str, list[np.ndarray]] = {}
    for idx in discord_indices:
        if idx not in extracted_embs:
            continue
        seg = segments[idx]
        dur = float(seg["end"]) - float(seg["start"])
        if dur < 1.2 or _overlaps_noisy_window(seg, noisy_windows) or min_sub_sim.get(idx, 1.0) < 0.30:
            continue
        emb = extracted_embs[idx]
        scores = {
            name: _score_against_prototypes(emb, info["centroid"], info.get("prototypes"))
            for name, info in known_bank.items()
        }
        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best_name, best_sim = ranked[0]
        second_sim = ranked[1][1] if len(ranked) > 1 else -1.0
        if round(float(best_sim), 2) >= 0.50 and (
            len(known_bank) == 1 or round(round(float(best_sim), 2) - round(float(second_sim), 2), 2) >= 0.08
        ):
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
    return session_profiles


def _detect_known_multi_speaker(
    seg_sub_embs: dict[int, list[np.ndarray]],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> set[int]:
    """Detecta troca entre >= 2 amigos conhecidos dentro de um mesmo segmento longo."""
    multi_speaker_indices: set[int] = set()
    if len(known_bank) < 2:
        return multi_speaker_indices
    for idx, sub_vecs in seg_sub_embs.items():
        winners = set()
        for w_vec in sub_vecs:
            w_best, w_sim, _, w_sec = _score_known_profiles(w_vec, known_bank, session_profiles)
            if w_best and _sim_2dp(w_sim) >= 0.48 and _margin_ok_2dp(w_sim, w_sec, 0.08):
                winners.add(w_best)
        if len(winners) >= 2:
            multi_speaker_indices.add(idx)
    return multi_speaker_indices


def _classify_against_known_bank(
    segments: list[dict[str, Any]],
    discord_indices: list[int],
    extracted_embs: dict[int, np.ndarray],
    multi_speaker_indices: set[int],
    noisy_windows: set[int],
    known_bank: dict[str, dict[str, Any]],
    session_profiles: dict[str, np.ndarray],
) -> tuple[list[int], dict[str, list[int]], dict[str, float]]:
    """Passada 2: classifica todas as falas limpas contra o Banco de Vozes calibrado."""
    unmatched_indices: list[int] = []
    matched_by_name: dict[str, list[int]] = {}
    max_sim_by_friend: dict[str, float] = {name: -1.0 for name in known_bank}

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
        ranked_scores = _rank_known_profiles(emb, known_bank, session_profiles)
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

        if _overlaps_noisy_window(seg, noisy_windows):
            thr = max(thr, 0.52)

        req_margin = 0.03 if _sim_2dp(best_sim) >= 0.58 else 0.05
        if _overlaps_noisy_window(seg, noisy_windows):
            req_margin = max(req_margin, 0.06)
        margin_ok = (len(known_bank) == 1) or _margin_ok_2dp(best_sim, second_sim, req_margin)

        if best_match and _sim_2dp(best_sim) >= thr and margin_ok:
            segments[idx]["speaker"] = best_match
            segments[idx]["cluster_tag"] = best_match
            segments[idx]["speaker_confidence"] = round(best_sim, 2)
            matched_by_name.setdefault(best_match, []).append(idx)
        else:
            unmatched_indices.append(idx)

    return unmatched_indices, matched_by_name, max_sim_by_friend


def cluster_and_identify_speakers(
    discord_wav_path: Path,
    segments: list[dict],
    known_profiles: dict[str, np.ndarray],
    progress_callback: Callable[[str, float], None] | None = None,
    chunk_timeline: list[tuple[float, float, Path]] | None = None,
    hype_scores: list[dict[str, Any]] | None = None,
) -> tuple[list[dict], dict[str, dict[str, Any]]]:
    """
    segments: lista de dicts com 'start', 'end', 'text', etc.
    Suporta tanto um único arquivo WAV quanto blocos segmentados em SSD (chunk_timeline / diretório),
    consumindo apenas ~20-40 MB de RAM mesmo em gravações de 10 horas.
    """
    classifier = vb.get_classifier()
    known_bank = _build_known_bank(known_profiles, classifier)

    host_low = HOST_SPEAKER_NAME.strip().lower()
    discord_indices = [idx for idx, s in enumerate(segments) if str(s.get("speaker") or "").strip().lower() != host_low]

    extracted_embs, seg_sub_embs, min_sub_sim = _extract_discord_embeddings(
        discord_wav_path,
        segments,
        discord_indices,
        classifier,
        progress_callback=progress_callback,
        chunk_timeline=chunk_timeline,
    )
    noisy_windows = _build_noisy_windows(hype_scores)

    # 1. Calibração de sessão + classificação contra o Banco de Vozes
    session_profiles = _calibrate_session_profiles(
        segments,
        discord_indices,
        extracted_embs,
        min_sub_sim,
        noisy_windows,
        known_bank,
    )
    multi_speaker_indices = _detect_known_multi_speaker(seg_sub_embs, known_bank, session_profiles)
    unmatched_indices, matched_by_name, max_sim_by_friend = _classify_against_known_bank(
        segments,
        discord_indices,
        extracted_embs,
        multi_speaker_indices,
        noisy_windows,
        known_bank,
        session_profiles,
    )

    # 2. Agrupamento por timbre das falas ainda não identificadas
    centroid_tags, cluster_to_known = _cluster_unmatched_segments(
        segments,
        unmatched_indices,
        multi_speaker_indices,
        extracted_embs,
        min_sub_sim,
        noisy_windows,
        known_bank,
        session_profiles,
        matched_by_name,
    )

    # 3. Detecção real de múltiplas vozes falando juntas ("Vários")
    _detect_and_mark_overlaps(
        segments,
        discord_indices,
        extracted_embs,
        seg_sub_embs,
        min_sub_sim,
        noisy_windows,
        known_bank,
        session_profiles,
        matched_by_name,
        centroid_tags,
        cluster_to_known,
        multi_speaker_indices,
    )

    # 4. Resgate de continuidade para interjeições curtas (< 0.90s)
    generic_skip = {host_low, "discord", MULTI_SPEAKER_LABEL.lower(), "vários", "varios"}
    _rescue_short_interjections(
        segments,
        discord_indices,
        extracted_embs,
        noisy_windows,
        known_bank,
        session_profiles,
        centroid_tags,
        generic_skip,
    )

    # 5. Melhor amostra limpa de cada locutor para o painel "Quem é quem" + resumo
    speaker_samples = _collect_speaker_samples(
        segments,
        discord_indices,
        min_sub_sim,
        noisy_windows,
        known_bank,
        max_sim_by_friend,
        generic_skip,
    )
    return segments, speaker_samples
