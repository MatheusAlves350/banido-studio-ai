import os
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
import warnings
warnings.filterwarnings("ignore", category=FutureWarning, module="speechbrain")
warnings.filterwarnings("ignore", category=UserWarning, module="speechbrain")
warnings.filterwarnings("ignore", category=UserWarning, module="torchaudio")

import re
import subprocess
import unicodedata
import numpy as np
import soundfile as sf
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any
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


def _ensure_cuda_dll_dirs() -> None:
    from app.transcription.runtime import _register_cuda_dll_dirs
    _register_cuda_dll_dirs()


def _configure_utf8_stdio() -> None:
    import sys
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _get_device_str() -> str:
    _ensure_cuda_dll_dirs()
    import torch
    return "cuda:0" if torch.cuda.is_available() else "cpu"


def get_classifier():
    global _classifier
    if _classifier is None:
        _ensure_cuda_dll_dirs()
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


# Estas funções foram separadas em módulos próprios (issue #14). Continuam acessíveis por aqui,
# para que quem importa `app.voice_bank` (rotas, testes, `python -m app.voice_bank`) não mude nada.
# A carga é preguiçosa (PEP 562): os módulos novos importam este e este não precisa importá-los no topo.
_MOVIDAS = {
    "app.voice_bank_clustering": ("cluster_and_identify_speakers",),
    "app.voice_bank_samples": (
        "_save_embeddings_to_bank", "_select_candidate_segments",
        "harvest_friend_voice_samples_from_mkv",
        "harvest_host_voice_samples_from_mkv",
        "rebuild_voice_bank_from_folders",
    ),
    "app.voice_bank_cleanup": ("execute_voice_bank_cleanup", "plan_voice_bank_cleanup"),
}
_ONDE_ESTA = {nome: modulo for modulo, nomes in _MOVIDAS.items() for nome in nomes}


def __getattr__(name: str) -> Any:
    modulo = _ONDE_ESTA.get(name)
    if modulo is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    import importlib
    valor = getattr(importlib.import_module(modulo), name)
    globals()[name] = valor
    return valor


def _cli_main():
    _configure_utf8_stdio()
    _ensure_cuda_dll_dirs()
    import argparse
    import json

    parser = argparse.ArgumentParser(description="Subprocesso isolado de coleta e recálculo de amostras vocais (SpeechBrain)")
    parser.add_argument("--mode", choices=["friend", "host", "rebuild", "cluster"], required=True)
    parser.add_argument("--mkv", default="")
    parser.add_argument("--segments-json", default="")
    parser.add_argument("--speaker-tag", default="")
    parser.add_argument("--friend-name", default="")
    parser.add_argument("--max-samples", type=int, default=3)
    parser.add_argument("--input-json", default="")
    parser.add_argument("--output-json", default="")
    args = parser.parse_args()

    if args.mode == "cluster":
        if not args.input_json or not args.output_json:
            parser.error("--input-json e --output-json são obrigatórios para o modo cluster.")
        from app.voice_bank_clustering import cluster_and_identify_speakers

        payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        audio_path = Path(payload["audio_path"])
        raw_segments = payload.get("segments") or []
        exclude_host = bool(payload.get("exclude_host", False))
        raw_timeline = payload.get("chunk_timeline")
        chunk_timeline = (
            [(float(item[0]), float(item[1]), Path(item[2])) for item in raw_timeline]
            if raw_timeline is not None
            else None
        )
        hype_scores = payload.get("hype_scores")

        def _emit_progress(msg: str, pct: float) -> None:
            print(
                "BANIDO_PROGRESS:" + json.dumps({"msg": str(msg), "pct": float(pct)}, ensure_ascii=False),
                flush=True,
            )

        known_profiles = load_known_voice_profiles(exclude_host=exclude_host)
        print(f"[VOZES] Perfis já conhecidos em vozes_amigos/: {list(known_profiles.keys()) or 'Nenhum ainda'}", flush=True)
        enriched_segments, speaker_samples = cluster_and_identify_speakers(
            audio_path,
            raw_segments,
            known_profiles,
            progress_callback=_emit_progress,
            chunk_timeline=chunk_timeline,
            hype_scores=hype_scores,
        )

        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_name(f"{out_path.name}.tmp")
        tmp_path.write_text(
            json.dumps(
                {"segments": enriched_segments, "speaker_samples": speaker_samples},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        os.replace(str(tmp_path), str(out_path))
        return

    from app.voice_bank_samples import (
        harvest_friend_voice_samples_from_mkv,
        harvest_host_voice_samples_from_mkv,
        rebuild_voice_bank_from_folders,
    )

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
