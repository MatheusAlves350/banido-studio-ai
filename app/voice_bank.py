import os
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
import warnings
warnings.filterwarnings("ignore", category=FutureWarning, module="speechbrain")
warnings.filterwarnings("ignore", category=UserWarning, module="speechbrain")
warnings.filterwarnings("ignore", category=UserWarning, module="torchaudio")

import gc
import re
import subprocess
import tempfile
import shutil
import time
import unicodedata
import numpy as np
import soundfile as sf
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any, Callable
from collections import Counter
from app.config import VOICE_BANK_DIR, MODELS_DIR, HOST_SPEAKER_NAME
from app.audio_pipeline import DISCORD_NORM_FILTER, get_audio_stream_count_and_duration

_classifier = None


def _normalize_name_key(name: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(name or "").strip())
    no_accents = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents).strip().lower()


WINDOWS_RESERVED_NAMES = {
    "con", "prn", "aux", "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def list_known_voice_names(exclude_host: bool = False) -> List[str]:
    """
    Retorna os nomes exatos das pastas já existentes em vozes_amigos/
    para manter consistência de grafia (ex: 'João Pedro - JP' em vez de 'Joao').
    """
    if not VOICE_BANK_DIR.exists():
        return []
    names = []
    host_low = HOST_SPEAKER_NAME.strip().lower()
    for d in sorted(VOICE_BANK_DIR.iterdir(), key=lambda p: p.name.lower()):
        if not d.is_dir():
            continue
        if exclude_host and d.name.strip().lower() == host_low:
            continue
        names.append(d.name)
    return names


def resolve_canonical_friend_name(raw_name: str) -> str:
    """
    Resolve o nome do amigo preservando EXATAMENTE a grafia da pasta já existente
    em vozes_amigos/ (comparação sem diferenciar maiúsculas/acentos).
    Bloqueia path traversal (., ..), caracteres inválidos e nomes reservados do Windows.
    """
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "", str(raw_name or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return ""

    base_stem = cleaned.split(".")[0].strip().lower()
    if base_stem in WINDOWS_RESERVED_NAMES:
        return ""

    target_key = _normalize_name_key(cleaned)
    for existing in list_known_voice_names(exclude_host=False):
        if _normalize_name_key(existing) == target_key:
            return existing

    # Se o usuário digitou tudo em minúsculas, capitaliza; caso contrário preserva grafia digitada
    if cleaned == cleaned.lower():
        cleaned = cleaned.title()

    # Validação final contra path traversal
    try:
        base_resolved = VOICE_BANK_DIR.resolve()
        cand_resolved = (VOICE_BANK_DIR / cleaned).resolve()
        if cand_resolved.parent != base_resolved:
            return ""
    except Exception:
        return ""

    return cleaned


def extract_speaker_preview_wav(
    mkv_path: Path,
    start_sec: float,
    end_sec: float,
    out_wav: Path,
    is_host: bool = False
) -> bool:
    """
    Extrai um trecho curto (3s a 12s) direto do MKV com seek instantâneo do FFmpeg
    para o usuário ouvir a voz no navegador antes de confirmar/salvar no Banco de Vozes.
    """
    if not mkv_path.exists():
        return False
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)
    if is_host:
        map_spec = "0:a:1" if stream_count >= 2 else "0:a:0"
    else:
        map_spec = "0:a:2" if stream_count >= 3 else "0:a:0"

    s = max(0.0, float(start_sec) - 0.35)
    raw_dur = max(2.5, float(end_sec) - float(start_sec) + 0.70)
    dur = min(12.0, raw_dur)

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{s:.2f}",
        "-t", f"{dur:.2f}",
        "-i", str(mkv_path),
        "-map", map_spec,
        "-vn",
    ]
    if not is_host:
        cmd.extend(["-af", DISCORD_NORM_FILTER])
    cmd.extend(["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav)])

    res = subprocess.run(cmd, capture_output=True)
    return res.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 1000


def extract_highlight_preview_wav(
    mkv_path: Path,
    start_sec: float,
    end_sec: float,
    out_wav: Path,
    max_duration: float = 30.0
) -> bool:
    """
    Extrai uma prévia de áudio (até 30s) de um Melhor Momento direto do MKV para o usuário
    ouvir no painel antes de exportar o corte 4K Lossless.
    """
    if not mkv_path.exists():
        return False
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)

    s = max(0.0, float(start_sec))
    dur = max(2.0, min(float(max_duration), float(end_sec) - float(start_sec)))

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{s:.2f}",
        "-t", f"{dur:.2f}",
        "-i", str(mkv_path),
    ]
    if stream_count >= 3:
        cmd.extend([
            "-filter_complex",
            f"[0:a:0]volume=1.0[a1];[0:a:2]{DISCORD_NORM_FILTER}[a3];[a1][a3]amix=inputs=2:duration=longest:normalize=0:weights=1.0 0.9,alimiter=limit=0.92[aout]",
            "-map", "[aout]",
        ])
    else:
        cmd.extend(["-map", "0:a:0", "-af", "alimiter=limit=0.92"])

    cmd.extend(["-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(out_wav)])
    res = subprocess.run(cmd, capture_output=True)
    return res.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 1000


def _get_device_str() -> str:
    import torch
    return "cuda:0" if torch.cuda.is_available() else "cpu"


def get_classifier():
    global _classifier
    if _classifier is None:
        from speechbrain.inference.speaker import EncoderClassifier
        from speechbrain.utils.fetching import LocalStrategy
        model_dir = MODELS_DIR / "spkrec"
        model_dir.mkdir(parents=True, exist_ok=True)
        device_str = _get_device_str()
        print(f"[VOZES] Carregando modelo SpeechBrain ECAPA-TDNN ({device_str})...", flush=True)

        local_files_exist = (model_dir / "hyperparams.yaml").exists() and (model_dir / "embedding_model.ckpt").exists()
        source_target = str(model_dir) if local_files_exist else "speechbrain/spkrec-ecapa-voxceleb"

        try:
            _classifier = EncoderClassifier.from_hparams(
                source=source_target,
                savedir=str(model_dir),
                run_opts={"device": device_str},
                local_strategy=LocalStrategy.COPY
            )
            print(f"[VOZES] Modelo SpeechBrain pronto em {device_str}!", flush=True)
        except Exception as e:
            print(f"[VOZES] Aviso ao carregar modelo local ({e}). Tentando fallback online...", flush=True)
            _classifier = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir=str(model_dir),
                run_opts={"device": device_str},
                local_strategy=LocalStrategy.COPY
            )
    return _classifier


MULTI_SPEAKER_LABEL = "Vários"
MIN_RECOGNITION_SEC = 0.45
MIN_TRAINING_SEC = 1.0
MAX_PROTOTYPES_PER_FRIEND = 48


def _normalize_vec(vec: np.ndarray) -> Optional[np.ndarray]:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm <= 0.0 or not np.isfinite(norm):
        return None
    return (arr / norm).astype(np.float32)


def load_known_voice_profiles(exclude_host: bool = False) -> Dict[str, np.ndarray]:
    profiles = {}
    if not VOICE_BANK_DIR.exists():
        return profiles
    host_low = HOST_SPEAKER_NAME.strip().lower()
    for friend_dir in VOICE_BANK_DIR.iterdir():
        if friend_dir.is_dir():
            if exclude_host and friend_dir.name.strip().lower() == host_low:
                continue
            emb_file = friend_dir / "embedding.npy"
            if emb_file.exists():
                try:
                    vec = _normalize_vec(np.load(str(emb_file)))
                    if vec is not None:
                        profiles[friend_dir.name] = vec
                except Exception as e:
                    print(f"[VOZES] Erro ao carregar perfil de {friend_dir.name}: {e}", flush=True)
    return profiles


def _load_friend_prototypes(
    friend_dir: Path,
    base_centroid: np.ndarray,
    classifier: Any = None,
) -> Tuple[np.ndarray, Optional[np.ndarray]]:
    """
    Carrega a matriz de protótipos individuais (embeddings_bank.npy) para lidar melhor com
    variação natural de voz (fala calma vs risada/grito). Se ainda não existir, hidrata a
    partir das amostras .wav já salvas na pasta do amigo, filtrando trechos contaminados.
    """
    centroid = _normalize_vec(base_centroid)
    if centroid is None:
        return base_centroid, None

    bank_file = friend_dir / "embeddings_bank.npy"
    if bank_file.exists():
        try:
            mat = np.load(str(bank_file))
            if mat.ndim == 1:
                mat = mat.reshape(1, -1)
            valid = [v for v in (_normalize_vec(row) for row in mat) if v is not None]
            if valid:
                return centroid, np.stack(valid, axis=0)
        except Exception:
            pass

    if classifier is None or not friend_dir.is_dir():
        return centroid, None

    wav_files = sorted(friend_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime if p.exists() else 0.0, reverse=True)
    if not wav_files:
        return centroid, None

    extracted: List[np.ndarray] = []
    for wav_p in wav_files[:MAX_PROTOTYPES_PER_FRIEND]:
        try:
            audio, sr = sf.read(str(wav_p), dtype="float32")
            if audio.ndim > 1:
                audio = audio.mean(axis=1)
            if len(audio) < int(sr * MIN_TRAINING_SEC):
                continue
            # Em amostras antigas longas (>= 2.4s), descarta trechos com troca/sobreposição de vozes
            if len(audio) >= int(sr * 2.4):
                w_len = int(sr * 1.4)
                e1 = extract_embedding_for_segment(classifier, audio[:w_len], sr, min_sec=1.0)
                e2 = extract_embedding_for_segment(classifier, audio[-w_len:], sr, min_sec=1.0)
                if e1 is not None and e2 is not None and float(np.dot(e1, e2)) < 0.25:
                    continue
            emb = extract_embedding_for_segment(classifier, audio, sr, min_sec=MIN_TRAINING_SEC)
            if emb is not None:
                extracted.append(emb)
        except Exception:
            continue

    if not extracted:
        return centroid, None

    # Filtrar outliers extremos em relação à mediana das próprias amostras
    if len(extracted) >= 3:
        med = _normalize_vec(np.median(np.stack(extracted, axis=0), axis=0))
        if med is not None:
            inliers = [e for e in extracted if float(np.dot(e, med)) >= 0.35]
            if len(inliers) >= 2:
                extracted = inliers

    mat = np.stack(extracted, axis=0).astype(np.float32)
    try:
        np.save(str(bank_file), mat)
        if len(extracted) >= 2:
            clean_mean = _normalize_vec(np.mean(mat, axis=0))
            if clean_mean is not None:
                centroid = clean_mean
                np.save(str(friend_dir / "embedding.npy"), centroid)
    except Exception:
        pass
    return centroid, mat


def _score_against_prototypes(
    emb: np.ndarray,
    centroid: np.ndarray,
    prototypes: Optional[np.ndarray] = None,
) -> float:
    c_sim = float(np.dot(emb, centroid))
    if prototypes is not None and len(prototypes) >= 2:
        sims = prototypes @ emb
        k = min(3, len(sims))
        top_k = float(np.mean(np.sort(sims)[-k:]))
        return 0.50 * c_sim + 0.50 * top_k
    return c_sim


def _trim_silence_for_embedding(
    audio_data: np.ndarray,
    sample_rate: int = 16000,
    min_keep_sec: float = 0.45,
) -> np.ndarray:
    """
    Remove trechos de silêncio e ruído baixo (pausas e padding do Whisper) em janelas
    de 25ms antes de gerar o embedding ECAPA-TDNN, mantendo 1 frame de margem nos cortes.
    Se a fala ativa restante ficar abaixo de `min_keep_sec`, mantém o áudio original.
    """
    frame_len = max(1, int(sample_rate * 0.025))
    n_frames = len(audio_data) // frame_len
    if n_frames < 4:
        return audio_data

    trimmed_len = n_frames * frame_len
    mat = audio_data[:trimmed_len].reshape(n_frames, frame_len)
    rms = np.sqrt(np.mean(mat * mat, axis=1, dtype=np.float32))
    peak_rms = float(np.percentile(rms, 95))
    if peak_rms < 1e-4:
        return audio_data

    thr = max(0.002, peak_rms * 0.10)
    active = rms >= thr
    if np.all(active) or not np.any(active):
        return audio_data

    # Dilatação de 1 frame (25ms) para não cortar consoantes nas bordas da fala
    padded_active = active.copy()
    padded_active[1:] |= active[:-1]
    padded_active[:-1] |= active[1:]

    voiced = mat[padded_active].reshape(-1)
    if len(voiced) < int(sample_rate * min_keep_sec):
        return audio_data
    return voiced


def _select_best_voice_window(audio_data: np.ndarray, sample_rate: int = 16000, max_sec: float = 8.0) -> np.ndarray:
    """
    Para falas muito longas (> 8s), seleciona a janela contígua de 8 segundos com maior
    energia vocal (RMS), reduzindo tempo/VRAM sem perder precisão do ECAPA-TDNN.
    """
    max_samples = int(sample_rate * max_sec)
    if len(audio_data) <= max_samples:
        return audio_data
    step = max(1, sample_rate)  # passo de 1s
    best_start = 0
    best_energy = -1.0
    for s in range(0, len(audio_data) - max_samples + 1, step):
        win = audio_data[s:s + max_samples]
        energy = float(np.mean(win * win))
        if energy > best_energy:
            best_energy = energy
            best_start = s
    return audio_data[best_start:best_start + max_samples]


def _build_sub_windows(audio_data: np.ndarray, sample_rate: int = 16000) -> List[np.ndarray]:
    """
    Divide trechos >= 3.0s em duas metades limpas (1.5s a 4.0s cada) para detectar
    troca de pessoa ou sobreposição real dentro do mesmo segmento do Whisper,
    evitando falsos positivos causados por variação de entonação em janelas curtas.
    """
    n = len(audio_data)
    if n < int(sample_rate * 3.0):
        return []
    half_len = min(int(sample_rate * 4.0), n // 2)
    if half_len < int(sample_rate * 1.5):
        return []
    return [audio_data[:half_len], audio_data[-half_len:]]


def extract_embedding_for_segment(
    classifier,
    audio_data: np.ndarray,
    sample_rate: int = 16000,
    min_sec: float = MIN_TRAINING_SEC,
) -> Optional[np.ndarray]:
    if len(audio_data) < int(sample_rate * min_sec):
        return None
    voiced = _trim_silence_for_embedding(audio_data, sample_rate, min_keep_sec=max(0.45, min_sec))
    trimmed = _select_best_voice_window(voiced, sample_rate, max_sec=8.0)
    try:
        import torch
        device = next(classifier.parameters()).device
        with torch.inference_mode():
            tensor = torch.tensor(trimmed, dtype=torch.float32, device=device).unsqueeze(0)
            emb = classifier.encode_batch(tensor)
            return _normalize_vec(emb.squeeze().cpu().numpy())
    except Exception as e:
        print(f"[VOZES] Erro ao extrair embedding: {e}", flush=True)
    return None


def extract_embeddings_batch(
    classifier,
    items: List[Tuple[int, np.ndarray]],
    sample_rate: int = 16000,
    batch_size: int = 12,
    min_sec: float = MIN_TRAINING_SEC,
) -> Dict[int, np.ndarray]:
    """
    Extrai embeddings em mini-lotes na GPU usando wav_lens relativos do SpeechBrain
    (2x-3x mais rápido em GPU CUDA). Em caso de falha num lote, faz fallback seguro 1 a 1.
    """
    if not items:
        return {}
    import torch
    device = next(classifier.parameters()).device
    results: Dict[int, np.ndarray] = {}
    min_samples = int(sample_rate * min_sec)

    # Ordenar por tamanho dentro do conjunto para minimizar padding entre itens do mesmo lote
    prepared: List[Tuple[int, np.ndarray]] = []
    for idx, arr in items:
        if len(arr) >= min_samples:
            voiced = _trim_silence_for_embedding(arr, sample_rate, min_keep_sec=max(0.45, min_sec))
            prepared.append((idx, _select_best_voice_window(voiced, sample_rate, max_sec=8.0)))
    prepared.sort(key=lambda x: len(x[1]))

    for b_start in range(0, len(prepared), batch_size):
        batch = prepared[b_start:b_start + batch_size]
        if len(batch) == 1:
            idx0, arr0 = batch[0]
            emb0 = extract_embedding_for_segment(classifier, arr0, sample_rate, min_sec=min_sec)
            if emb0 is not None:
                results[idx0] = emb0
            continue

        max_len = max(len(arr) for _, arr in batch)
        padded = np.zeros((len(batch), max_len), dtype=np.float32)
        rel_lens = np.zeros(len(batch), dtype=np.float32)
        for i, (_, arr) in enumerate(batch):
            L = len(arr)
            padded[i, :L] = arr
            rel_lens[i] = float(L) / float(max_len)

        try:
            with torch.inference_mode():
                wavs_t = torch.from_numpy(padded).to(device)
                lens_t = torch.from_numpy(rel_lens).to(device)
                embs = classifier.encode_batch(wavs_t, lens_t)
                embs_np = embs.squeeze(1).cpu().numpy()
                if embs_np.ndim == 1:
                    embs_np = embs_np.reshape(1, -1)
                for i, (seg_idx, _) in enumerate(batch):
                    normed = _normalize_vec(embs_np[i])
                    if normed is not None:
                        results[seg_idx] = normed
        except Exception:
            # Fallback seguro item a item
            for seg_idx, arr in batch:
                emb = extract_embedding_for_segment(classifier, arr, sample_rate, min_sec=min_sec)
                if emb is not None:
                    results[seg_idx] = emb

    return results


def _score_speaker_dict(
    emb: np.ndarray,
    vectors: Dict[str, np.ndarray],
) -> Tuple[Optional[str], float, Optional[str], float]:
    best_name: Optional[str] = None
    best_sim = -1.0
    second_name: Optional[str] = None
    second_sim = -1.0
    for name, ref_vec in vectors.items():
        sim = float(np.dot(emb, ref_vec))
        if sim > best_sim:
            second_sim = best_sim
            second_name = best_name
            best_sim = sim
            best_name = name
        elif sim > second_sim:
            second_sim = sim
            second_name = name
    return best_name, best_sim, second_name, second_sim


def _segment_sample_quality(seg: Dict[str, Any], sub_consistency: float = 1.0) -> float:
    dur = max(0.0, float(seg.get("end", 0.0)) - float(seg.get("start", 0.0)))
    conf = float(seg.get("speaker_confidence") or 0.5)
    # Faixa ideal de amostra limpa: 2.5s a 7.5s (evita trechos gigantes com risco de sobreposição)
    if dur < 1.0:
        dur_score = dur * 0.3
    elif dur <= 7.5:
        dur_score = min(1.0, dur / 5.0)
    else:
        dur_score = max(0.35, 1.0 - (dur - 7.5) * 0.06)
    penalty = 0.0
    if seg.get("multi_speaker") or seg.get("overlap"):
        penalty += 1.0
    return (conf * 1.4) + (sub_consistency * 0.6) + dur_score - penalty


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
    classifier = get_classifier()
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
        friend_dir = VOICE_BANK_DIR / name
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
            batch_res = extract_embeddings_batch(
                classifier, pending_items, sample_rate=sr, batch_size=12, min_sec=MIN_RECOGNITION_SEC
            )
            extracted_embs.update(batch_res)
            pending_items.clear()
        if pending_sub_items:
            sub_res = extract_embeddings_batch(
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

    combined_protos = (existing_protos + filtered_embs)[-MAX_PROTOTYPES_PER_FRIEND:]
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
    friend_dir = VOICE_BANK_DIR / clean_name
    friend_dir.mkdir(parents=True, exist_ok=True)

    selected = _select_candidate_segments(segments, speaker_tag, friend_name, max_samples=max_samples)
    if not selected:
        return {
            "friend": clean_name,
            "samples_saved": [],
            "profile_path": str(friend_dir / "embedding.npy")
        }

    classifier = get_classifier()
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
    friend_dir = VOICE_BANK_DIR / clean_name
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

    classifier = get_classifier()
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
    friend_dir = VOICE_BANK_DIR / clean_name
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

    classifier = get_classifier()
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

    if not VOICE_BANK_DIR.exists():
        return {"rebuilt_friends": [], "skipped_friends": [], "details": []}

    target_key = _normalize_name_key(friend_name) if friend_name else ""
    friend_dirs = [
        d for d in sorted(VOICE_BANK_DIR.iterdir(), key=lambda p: p.name.lower())
        if d.is_dir() and (not target_key or _normalize_name_key(d.name) == target_key)
    ]

    rebuilt_friends: List[str] = []
    skipped_friends: List[str] = []
    details: List[Dict[str, Any]] = []

    if not friend_dirs:
        return {"rebuilt_friends": rebuilt_friends, "skipped_friends": skipped_friends, "details": details}

    classifier = get_classifier()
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

        main_embs = extract_embeddings_batch(
            classifier, candidate_items, sample_rate=sr_target, batch_size=12, min_sec=MIN_TRAINING_SEC
        )
        half_embs = (
            extract_embeddings_batch(classifier, half_items, sample_rate=sr_target, batch_size=12, min_sec=1.0)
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

        proto_mat = all_mat[:MAX_PROTOTYPES_PER_FRIEND]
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


def plan_voice_bank_cleanup(
    friend_name: Optional[str] = None,
    keep_max: int = MAX_PROTOTYPES_PER_FRIEND,
) -> Dict[str, Any]:
    """
    Inspeciona as pastas em vozes_amigos/ e gera um plano transparente por amigo
    mostrando exatamente quais .wav permanecem (até `keep_max` válidos mais recentes)
    e quais serão apagados (inválidos, < 1.0s ou excedentes), sem apagar nada do disco.
    """
    keep_limit = max(1, int(keep_max or MAX_PROTOTYPES_PER_FRIEND))
    if not VOICE_BANK_DIR.exists():
        return {"keep_max": keep_limit, "total_delete_count": 0, "total_delete_bytes": 0, "friends": []}

    target_key = _normalize_name_key(friend_name) if friend_name else ""
    friend_dirs = [
        d for d in sorted(VOICE_BANK_DIR.iterdir(), key=lambda p: p.name.lower())
        if d.is_dir() and (not target_key or _normalize_name_key(d.name) == target_key)
    ]

    friends_out: List[Dict[str, Any]] = []
    total_delete_count = 0
    total_delete_bytes = 0

    for friend_dir in friend_dirs:
        wav_files = sorted(
            friend_dir.glob("*.wav"),
            key=lambda p: (p.stat().st_mtime if p.exists() else 0.0, p.name),
            reverse=True,
        )
        keep_items: List[Dict[str, Any]] = []
        delete_items: List[Dict[str, Any]] = []
        total_bytes = 0
        keep_bytes = 0
        delete_bytes = 0

        for wav_p in wav_files:
            try:
                st = wav_p.stat()
                fsize = int(st.st_size)
                mtime = int(st.st_mtime)
            except Exception:
                fsize = 0
                mtime = 0
            total_bytes += fsize

            dur_sec = 0.0
            valid_audio = False
            invalid_reason = ""
            try:
                info = sf.info(str(wav_p))
                dur_sec = float(info.duration or 0.0)
                if dur_sec >= MIN_TRAINING_SEC:
                    valid_audio = True
                else:
                    invalid_reason = f"Curto ({dur_sec:.2f}s < {MIN_TRAINING_SEC:.1f}s)"
            except Exception:
                invalid_reason = "Arquivo .wav inválido ou corrompido"

            entry = {
                "filename": wav_p.name,
                "size_bytes": fsize,
                "duration_sec": round(dur_sec, 2),
                "mtime": mtime,
            }
            if valid_audio and len(keep_items) < keep_limit:
                entry["reason"] = f"Mantido (entre as {keep_limit} válidas mais recentes)"
                keep_items.append(entry)
                keep_bytes += fsize
            else:
                entry["reason"] = invalid_reason if not valid_audio else f"Excedente (além das {keep_limit} mais recentes)"
                delete_items.append(entry)
                delete_bytes += fsize

        total_delete_count += len(delete_items)
        total_delete_bytes += delete_bytes

        friends_out.append(
            {
                "friend": friend_dir.name,
                "has_embedding": (friend_dir / "embedding.npy").is_file(),
                "has_prototypes_bank": (friend_dir / "embeddings_bank.npy").is_file(),
                "total_wavs": len(wav_files),
                "total_bytes": total_bytes,
                "keep_count": len(keep_items),
                "keep_bytes": keep_bytes,
                "delete_count": len(delete_items),
                "delete_bytes": delete_bytes,
                "keep": keep_items,
                "delete": delete_items,
            }
        )

    # Pastas com arquivos a limpar aparecem primeiro (ordenadas pelo maior espaço liberável)
    friends_out.sort(key=lambda item: (-item["delete_bytes"], -item["total_bytes"], item["friend"].lower()))
    return {
        "keep_max": keep_limit,
        "total_delete_count": total_delete_count,
        "total_delete_bytes": total_delete_bytes,
        "friends": friends_out,
    }


def execute_voice_bank_cleanup(
    friend_name: str,
    filenames: Optional[List[str]] = None,
    keep_max: int = MAX_PROTOTYPES_PER_FRIEND,
) -> Dict[str, Any]:
    """
    Exclui somente os .wav selecionados (e elegíveis à limpeza) dentro da pasta do amigo especificado,
    preservando embedding.npy, embeddings_bank.npy, profile_meta.json e os .wav mantidos.
    """
    target_key = _normalize_name_key(friend_name)
    if not target_key or not VOICE_BANK_DIR.exists():
        raise ValueError("Informe uma pasta de amigo válida para limpeza.")

    matched_dirs = [
        d for d in VOICE_BANK_DIR.iterdir()
        if d.is_dir() and _normalize_name_key(d.name) == target_key
    ]
    if not matched_dirs:
        raise FileNotFoundError(f"Pasta de voz não encontrada para '{friend_name}'.")

    friend_dir = matched_dirs[0]
    friend_dir_resolved = friend_dir.resolve()
    plan = plan_voice_bank_cleanup(friend_name=friend_dir.name, keep_max=keep_max)
    friend_plan = plan["friends"][0] if plan["friends"] else {"delete": [], "keep_count": 0, "keep_bytes": 0}
    allowed_map = {item["filename"]: item for item in friend_plan["delete"]}

    if filenames is None:
        targets = list(allowed_map.keys())
    else:
        targets = []
        seen = set()
        for raw_name in filenames:
            fname = str(raw_name or "").strip()
            if not fname or Path(fname).name != fname:
                continue
            if fname in allowed_map and fname not in seen:
                seen.add(fname)
                targets.append(fname)

    deleted_files: List[str] = []
    deleted_bytes = 0
    for fname in targets:
        candidate = (friend_dir / fname).resolve()
        if candidate.parent != friend_dir_resolved or candidate.suffix.lower() != ".wav" or not candidate.is_file():
            continue
        fsize = allowed_map[fname]["size_bytes"]
        candidate.unlink()
        deleted_files.append(fname)
        deleted_bytes += int(fsize)

    updated = plan_voice_bank_cleanup(friend_name=friend_dir.name, keep_max=keep_max)
    updated_friend = updated["friends"][0] if updated["friends"] else None

    return {
        "friend": friend_dir.name,
        "deleted_files": deleted_files,
        "deleted_count": len(deleted_files),
        "deleted_bytes": deleted_bytes,
        "remaining_plan": updated_friend,
    }


def _cli_main():
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Subprocesso isolado de coleta e recálculo de amostras vocais (SpeechBrain)")
    parser.add_argument("--mode", choices=["friend", "host", "rebuild"], required=True)
    parser.add_argument("--mkv", default="")
    parser.add_argument("--segments-json", default="")
    parser.add_argument("--speaker-tag", default="")
    parser.add_argument("--friend-name", default="")
    parser.add_argument("--max-samples", type=int, default=3)
    args = parser.parse_args()

    if args.mode == "rebuild":
        res = rebuild_voice_bank_from_folders(friend_name=args.friend_name or None)
        print("BANIDO_HARVEST_JSON:" + json.dumps(res, ensure_ascii=False), flush=True)
        return

    if not args.mkv or not args.segments_json:
        parser.error("--mkv e --segments-json são obrigatórios para os modos friend e host.")

    segments = json.loads(Path(args.segments_json).read_text(encoding="utf-8"))
    if args.mode == "host":
        res = harvest_host_voice_samples_from_mkv(
            Path(args.mkv), segments, max_samples=args.max_samples
        )
    else:
        res = harvest_friend_voice_samples_from_mkv(
            Path(args.mkv), segments, args.speaker_tag, args.friend_name, max_samples=args.max_samples
        )
    print("BANIDO_HARVEST_JSON:" + json.dumps(res, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    _cli_main()
