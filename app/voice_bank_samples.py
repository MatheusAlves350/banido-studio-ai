"""Coleta de amostras de voz e recálculo do banco de vozes.

Separado de app/voice_bank.py (issue #14). O comportamento é o mesmo; os nomes que os testes
trocam (pasta do banco, classificador, extração de embeddings) são lidos sempre por `vb.`.
"""
import subprocess
import tempfile
import shutil
import time
import numpy as np
import soundfile as sf
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any
from app.config import HOST_SPEAKER_NAME
from app.audio_pipeline import DISCORD_NORM_FILTER, get_audio_stream_count_and_duration
from app import voice_bank as vb
from app.voice_bank import MIN_TRAINING_SEC, _normalize_name_key, _normalize_vec, _segment_sample_quality, extract_embedding_for_segment, resolve_canonical_friend_name


def _select_candidate_segments(
    segments: List[Dict],
    speaker_tag: str,
    friend_name: str,
    max_samples: int = 3
) -> List[Dict]:
    clean_name = resolve_canonical_friend_name(friend_name) or friend_name.strip()
    match_targets = {
        speaker_tag.strip().lower(),
        friend_name.strip().lower(),
        clean_name.lower()
    }

    def matches_speaker(seg: Dict) -> bool:
        if seg.get("multi_speaker") or seg.get("overlap"):
            return False
        c_tag = str(seg.get("cluster_tag", "")).strip().lower()
        spk = str(seg.get("speaker", "")).strip().lower()
        return (c_tag in match_targets) or (spk in match_targets)

    # Prioriza trechos limpos entre 2.5s e 7.5s com maior confiança; faz fallback para >= 1.5s
    long_segs = [s for s in segments if matches_speaker(s) and (float(s["end"]) - float(s["start"])) >= 2.5]
    if len(long_segs) >= max_samples:
        candidate_segs = long_segs
    else:
        candidate_segs = [s for s in segments if matches_speaker(s) and (float(s["end"]) - float(s["start"])) >= 1.5]
    if not candidate_segs:
        # Fallback caso só existam trechos com overlap marcado
        candidate_segs = [
            s for s in segments
            if (str(s.get("cluster_tag", "")).strip().lower() in match_targets or str(s.get("speaker", "")).strip().lower() in match_targets)
            and (float(s["end"]) - float(s["start"])) >= 1.5
        ]

    candidate_segs.sort(key=lambda s: _segment_sample_quality(s), reverse=True)
    return candidate_segs[:max_samples]


def _save_embeddings_to_bank(friend_dir: Path, clean_name: str, collected_embs: List[np.ndarray], saved_files: List[str]):
    if not collected_embs:
        return

    emb_file = friend_dir / "embedding.npy"
    bank_file = friend_dir / "embeddings_bank.npy"
    meta_file = friend_dir / "profile_meta.json"

    old_vec = None
    old_count = 0
    if emb_file.exists():
        try:
            old_vec = _normalize_vec(np.load(str(emb_file)))
        except Exception:
            old_vec = None

        # Determinar quantidade real de amostras anteriores (via profile_meta.json ou contagem de .wav antigos)
        if meta_file.exists():
            try:
                import json
                meta = json.loads(meta_file.read_text(encoding="utf-8"))
                old_count = int(meta.get("sample_count", 0))
            except Exception:
                old_count = 0
        if old_count <= 0:
            saved_set = set(saved_files)
            existing_wavs = [p for p in friend_dir.glob("*.wav") if p.name not in saved_set]
            old_count = max(1, len(existing_wavs))

    # Se o perfil já tem >= 3 amostras consolidadas, filtrar outliers extremos (ex: risada muito distorcida)
    filtered_embs = [e for e in (_normalize_vec(x) for x in collected_embs) if e is not None]
    if not filtered_embs:
        return
    if old_vec is not None and old_count >= 3:
        inliers = [e for e in filtered_embs if float(np.dot(e, old_vec)) >= 0.35]
        if inliers:
            if len(inliers) < len(filtered_embs):
                print(
                    f"[VOZES] Filtro de consistência para '{clean_name}': "
                    f"{len(filtered_embs) - len(inliers)} amostra(s) atípica(s) descartada(s) do centróide.",
                    flush=True
                )
            filtered_embs = inliers

    new_count = len(filtered_embs)
    new_mean = _normalize_vec(np.mean(filtered_embs, axis=0))
    if new_mean is None:
        return

    if old_vec is not None and old_count > 0:
        # Média ponderada real pelo número de amostras (limita peso máximo do histórico a 40 para manter adaptabilidade)
        eff_old = min(old_count, 40)
        final_vec = _normalize_vec((old_vec * float(eff_old)) + (new_mean * float(new_count))) or new_mean
        total_count = old_count + new_count
    else:
        final_vec = new_mean
        total_count = new_count

    np.save(str(emb_file), final_vec)

    # Atualizar matriz de protótipos individuais (embeddings_bank.npy)
    existing_protos: List[np.ndarray] = []
    if bank_file.exists():
        try:
            old_mat = np.load(str(bank_file))
            if old_mat.ndim == 1:
                old_mat = old_mat.reshape(1, -1)
            for row in old_mat:
                nv = _normalize_vec(row)
                if nv is not None:
                    existing_protos.append(nv)
        except Exception:
            existing_protos = []
    elif old_vec is not None:
        existing_protos.append(old_vec)

    combined_protos = (existing_protos + filtered_embs)[-vb.MAX_PROTOTYPES_PER_FRIEND:]
    if combined_protos:
        np.save(str(bank_file), np.stack(combined_protos, axis=0).astype(np.float32))

    try:
        import json
        meta_file.write_text(
            json.dumps({"friend": clean_name, "sample_count": total_count, "updated_at": int(time.time())}, ensure_ascii=False, indent=2),
            encoding="utf-8"
        )
    except Exception:
        pass
    print(
        f"[VOZES] Banco de Vozes atualizado para '{clean_name}': "
        f"+{len(saved_files)} amostra(s) salva(s) (total ponderado: {total_count}).",
        flush=True
    )


def harvest_friend_voice_samples(
    discord_wav_path: Path,
    segments: List[Dict],
    speaker_tag: str,
    friend_name: str,
    max_samples: int = 3
) -> Dict[str, Any]:
    """
    Recorta e salva trechos limpos em .wav a partir do track3_discord.wav já extraído
    e gera/atualiza o embedding.npy do amigo!
    """
    clean_name = resolve_canonical_friend_name(friend_name)
    if not clean_name:
        return {"friend": "", "samples_saved": [], "profile_path": ""}
    friend_dir = vb.VOICE_BANK_DIR / clean_name
    friend_dir.mkdir(parents=True, exist_ok=True)

    selected = _select_candidate_segments(segments, speaker_tag, friend_name, max_samples=max_samples)
    if not selected:
        return {
            "friend": clean_name,
            "samples_saved": [],
            "profile_path": str(friend_dir / "embedding.npy")
        }

    classifier = vb.get_classifier()
    audio_data, sr = sf.read(str(discord_wav_path), dtype="float32")

    saved_files = []
    collected_embs = []
    batch_ts = int(time.time())

    for seg in selected:
        s_sample = max(0, int(seg["start"] * sr))
        e_sample = min(len(audio_data), int(seg["end"] * sr))
        chunk = audio_data[s_sample:e_sample]
        if len(chunk) < sr * 1.0:
            continue

        ts_tag = int(seg["start"])
        out_wav = friend_dir / f"amostra_{batch_ts}_{ts_tag}s.wav"
        sf.write(str(out_wav), chunk, sr)
        saved_files.append(str(out_wav.name))

        emb = extract_embedding_for_segment(classifier, chunk, sr)
        if emb is not None:
            collected_embs.append(emb)

    _save_embeddings_to_bank(friend_dir, clean_name, collected_embs, saved_files)

    return {
        "friend": clean_name,
        "samples_saved": saved_files,
        "profile_path": str(friend_dir / "embedding.npy")
    }


def harvest_friend_voice_samples_from_mkv(
    mkv_path: Path,
    segments: List[Dict],
    speaker_tag: str,
    friend_name: str,
    max_samples: int = 3
) -> Dict[str, Any]:
    """
    Versão ultrarrápida para confirmação manual na interface web:
    faz seek direto com FFmpeg apenas nos 3 trechos escolhidos (~0.5s total),
    em vez de extrair horas de áudio de um MKV de 100+ GB.
    """
    clean_name = resolve_canonical_friend_name(friend_name)
    if not clean_name:
        return {"friend": "", "samples_saved": [], "profile_path": ""}
    friend_dir = vb.VOICE_BANK_DIR / clean_name
    friend_dir.mkdir(parents=True, exist_ok=True)

    selected = _select_candidate_segments(segments, speaker_tag, friend_name, max_samples=max_samples)
    if not selected:
        return {
            "friend": clean_name,
            "samples_saved": [],
            "profile_path": str(friend_dir / "embedding.npy")
        }

    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)
    map_spec = "0:a:2" if stream_count >= 3 else "0:a:0"

    classifier = vb.get_classifier()
    saved_files = []
    collected_embs = []
    batch_ts = int(time.time())
    tmp_dir = Path(tempfile.mkdtemp(prefix="banido_harvest_"))

    try:
        for idx, seg in enumerate(selected):
            dur = max(1.0, float(seg["end"]) - float(seg["start"]))
            ts_tag = int(seg["start"])
            out_wav = friend_dir / f"amostra_{batch_ts}_{ts_tag}s.wav"
            tmp_wav = tmp_dir / f"clip_{idx}.wav"

            cmd = [
                "ffmpeg", "-y",
                "-ss", f"{float(seg['start']):.2f}",
                "-t", f"{dur:.2f}",
                "-i", str(mkv_path),
                "-map", map_spec,
                "-vn", "-af", DISCORD_NORM_FILTER,
                "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                str(tmp_wav)
            ]
            res = subprocess.run(cmd, capture_output=True)
            if res.returncode != 0 or not tmp_wav.exists():
                continue

            chunk, sr = sf.read(str(tmp_wav), dtype="float32")
            if len(chunk) < sr * 1.0:
                continue

            shutil.copyfile(str(tmp_wav), str(out_wav))
            saved_files.append(str(out_wav.name))

            emb = extract_embedding_for_segment(classifier, chunk, sr)
            if emb is not None:
                collected_embs.append(emb)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    _save_embeddings_to_bank(friend_dir, clean_name, collected_embs, saved_files)

    return {
        "friend": clean_name,
        "samples_saved": saved_files,
        "profile_path": str(friend_dir / "embedding.npy")
    }


def harvest_host_voice_samples(
    mic_wav_path: Path,
    segments: List[Dict],
    max_samples: int = 3
) -> Dict[str, Any]:
    """
    Salva amostras limpas da voz do anfitrião a partir da Faixa 2 (microfone isolado)
    em vozes_amigos/<Host>/ e atualiza o embedding.npy para uso futuro.
    """
    return harvest_friend_voice_samples(
        discord_wav_path=mic_wav_path,
        segments=segments,
        speaker_tag=HOST_SPEAKER_NAME,
        friend_name=HOST_SPEAKER_NAME,
        max_samples=max_samples
    )


def harvest_host_voice_samples_from_mkv(
    mkv_path: Path,
    segments: List[Dict],
    max_samples: int = 3
) -> Dict[str, Any]:
    """
    Versão ultrarrápida para salvar amostras da voz do anfitrião direto da Faixa 2 do MKV (0:a:1).
    """
    clean_name = resolve_canonical_friend_name(HOST_SPEAKER_NAME) or HOST_SPEAKER_NAME
    friend_dir = vb.VOICE_BANK_DIR / clean_name
    friend_dir.mkdir(parents=True, exist_ok=True)

    selected = _select_candidate_segments(segments, HOST_SPEAKER_NAME, clean_name, max_samples=max_samples)
    if not selected:
        return {
            "friend": clean_name,
            "samples_saved": [],
            "profile_path": str(friend_dir / "embedding.npy")
        }

    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)
    map_spec = "0:a:1" if stream_count >= 2 else "0:a:0"

    classifier = vb.get_classifier()
    saved_files = []
    collected_embs = []
    batch_ts = int(time.time())
    tmp_dir = Path(tempfile.mkdtemp(prefix="banido_harvest_host_"))

    try:
        for idx, seg in enumerate(selected):
            dur = max(1.0, float(seg["end"]) - float(seg["start"]))
            ts_tag = int(seg["start"])
            out_wav = friend_dir / f"amostra_{batch_ts}_{ts_tag}s.wav"
            tmp_wav = tmp_dir / f"clip_{idx}.wav"

            cmd = [
                "ffmpeg", "-y",
                "-ss", f"{float(seg['start']):.2f}",
                "-t", f"{dur:.2f}",
                "-i", str(mkv_path),
                "-map", map_spec,
                "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le",
                str(tmp_wav)
            ]
            res = subprocess.run(cmd, capture_output=True)
            if res.returncode != 0 or not tmp_wav.exists():
                continue

            chunk, sr = sf.read(str(tmp_wav), dtype="float32")
            if len(chunk) < sr * 1.0:
                continue

            shutil.copyfile(str(tmp_wav), str(out_wav))
            saved_files.append(str(out_wav.name))

            emb = extract_embedding_for_segment(classifier, chunk, sr)
            if emb is not None:
                collected_embs.append(emb)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    _save_embeddings_to_bank(friend_dir, clean_name, collected_embs, saved_files)

    return {
        "friend": clean_name,
        "samples_saved": saved_files,
        "profile_path": str(friend_dir / "embedding.npy")
    }


def rebuild_voice_bank_from_folders(friend_name: Optional[str] = None) -> Dict[str, Any]:
    """
    Recalcula embedding.npy, embeddings_bank.npy e profile_meta.json a partir de TODOS
    os arquivos .wav válidos encontrados nas pastas de vozes_amigos/.
    Remove silêncio antes do ECAPA-TDNN e descarta trechos < 1.0s, misturados ou outliers.
    """
    import json

    if not vb.VOICE_BANK_DIR.exists():
        return {"rebuilt_friends": [], "skipped_friends": [], "details": []}

    target_key = _normalize_name_key(friend_name) if friend_name else ""
    friend_dirs = [
        d for d in sorted(vb.VOICE_BANK_DIR.iterdir(), key=lambda p: p.name.lower())
        if d.is_dir() and (not target_key or _normalize_name_key(d.name) == target_key)
    ]

    rebuilt_friends: List[str] = []
    skipped_friends: List[str] = []
    details: List[Dict[str, Any]] = []

    if not friend_dirs:
        return {"rebuilt_friends": rebuilt_friends, "skipped_friends": skipped_friends, "details": details}

    classifier = vb.get_classifier()
    sr_target = 16000
    min_samples = int(sr_target * MIN_TRAINING_SEC)
    split_check_samples = int(sr_target * 2.4)
    split_win_samples = int(sr_target * 1.4)

    for friend_dir in friend_dirs:
        wav_files = sorted(
            friend_dir.glob("*.wav"),
            key=lambda p: p.stat().st_mtime if p.exists() else 0.0,
            reverse=True,
        )
        if not wav_files:
            skipped_friends.append(friend_dir.name)
            continue

        candidate_items: List[Tuple[int, np.ndarray]] = []
        half_items: List[Tuple[int, np.ndarray]] = []

        for idx, wav_p in enumerate(wav_files):
            try:
                audio, sr = sf.read(str(wav_p), dtype="float32")
                if audio.ndim > 1:
                    audio = audio.mean(axis=1)
                if sr and sr != sr_target and len(audio) > 1:
                    new_len = max(1, int(round(len(audio) * float(sr_target) / float(sr))))
                    audio = np.interp(
                        np.linspace(0.0, len(audio) - 1, num=new_len, dtype=np.float32),
                        np.arange(len(audio), dtype=np.float32),
                        audio,
                    ).astype(np.float32)
                else:
                    audio = np.asarray(audio, dtype=np.float32)

                if len(audio) < min_samples:
                    continue

                candidate_items.append((idx, audio))
                if len(audio) >= split_check_samples:
                    half_items.append((idx * 2, audio[:split_win_samples]))
                    half_items.append((idx * 2 + 1, audio[-split_win_samples:]))
            except Exception:
                continue

        if not candidate_items:
            skipped_friends.append(friend_dir.name)
            continue

        main_embs = vb.extract_embeddings_batch(
            classifier, candidate_items, sample_rate=sr_target, batch_size=12, min_sec=MIN_TRAINING_SEC
        )
        half_embs = (
            vb.extract_embeddings_batch(classifier, half_items, sample_rate=sr_target, batch_size=12, min_sec=1.0)
            if half_items else {}
        )

        extracted: List[np.ndarray] = []
        discarded = len(wav_files) - len(candidate_items)

        for idx, _ in candidate_items:
            emb = _normalize_vec(main_embs[idx]) if idx in main_embs else None
            if emb is None:
                discarded += 1
                continue
            e1 = half_embs.get(idx * 2)
            e2 = half_embs.get(idx * 2 + 1)
            if e1 is not None and e2 is not None and float(np.dot(e1, e2)) < 0.25:
                discarded += 1
                continue
            extracted.append(emb)

        if len(extracted) >= 3:
            med = _normalize_vec(np.median(np.stack(extracted, axis=0), axis=0))
            if med is not None:
                inliers = [e for e in extracted if float(np.dot(e, med)) >= 0.35]
                if len(inliers) >= 2:
                    discarded += len(extracted) - len(inliers)
                    extracted = inliers

        if not extracted:
            skipped_friends.append(friend_dir.name)
            continue

        all_mat = np.stack(extracted, axis=0).astype(np.float32)
        centroid = _normalize_vec(np.mean(all_mat, axis=0))
        if centroid is None:
            skipped_friends.append(friend_dir.name)
            continue

        proto_mat = all_mat[:vb.MAX_PROTOTYPES_PER_FRIEND]
        np.save(str(friend_dir / "embedding.npy"), centroid)
        np.save(str(friend_dir / "embeddings_bank.npy"), proto_mat)
        try:
            (friend_dir / "profile_meta.json").write_text(
                json.dumps(
                    {
                        "friend": friend_dir.name,
                        "sample_count": len(extracted),
                        "wav_total": len(wav_files),
                        "prototypes_count": int(len(proto_mat)),
                        "rebuilt_from_wavs": True,
                        "updated_at": int(time.time()),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

        rebuilt_friends.append(friend_dir.name)
        details.append(
            {
                "friend": friend_dir.name,
                "wav_total": len(wav_files),
                "wav_used": len(extracted),
                "wav_discarded": discarded,
                "prototypes_saved": int(len(proto_mat)),
            }
        )
        print(
            f"[VOZES] Recálculo concluído para '{friend_dir.name}': "
            f"{len(extracted)}/{len(wav_files)} .wav válido(s) "
            f"(protótipos={len(proto_mat)}, descartados={discarded}).",
            flush=True,
        )

    return {
        "rebuilt_friends": rebuilt_friends,
        "skipped_friends": skipped_friends,
        "details": details,
    }
