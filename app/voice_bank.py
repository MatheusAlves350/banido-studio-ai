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
from typing import Any
from app.config import VOICE_BANK_DIR, MODELS_DIR, HOST_SPEAKER_NAME
from app.audio_pipeline import DISCORD_NORM_FILTER, get_audio_stream_count_and_duration
from app.win_fs import safe_rename_windows, safe_replace_windows, safe_rmtree_windows
from app.win_subproc import run_silent

_classifier = None


def _normalize_name_key(name: str) -> str:
    nfkd = unicodedata.normalize("NFKD", str(name or "").strip())
    no_accents = "".join(ch for ch in nfkd if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", no_accents).strip().lower()


WINDOWS_RESERVED_NAMES = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}


def list_known_voice_names(exclude_host: bool = False) -> list[str]:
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


def _sanitize_friend_folder_name(raw_name: str, auto_title: bool = True) -> str:
    """
    Valida e normaliza um nome de pasta para vozes_amigos/.
    Rejeita imediatamente travessia de caminho (.., /, \\), caracteres nulos e nomes reservados do Windows.
    """
    raw_str = str(raw_name or "")
    if not raw_str.strip():
        return ""
    if any(tok in raw_str for tok in ("..", "/", "\\", "\x00")):
        return ""
    cleaned = re.sub(r'[<>:"|?*\x00-\x1f]+', "", raw_str).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    cleaned = cleaned.strip(". ")
    if not cleaned:
        return ""

    base_stem = cleaned.split(".")[0].strip().lower()
    if base_stem in WINDOWS_RESERVED_NAMES:
        return ""

    if auto_title and cleaned == cleaned.lower():
        cleaned = cleaned.title()

    try:
        base_resolved = VOICE_BANK_DIR.resolve()
        cand_resolved = (VOICE_BANK_DIR / cleaned).resolve()
        if cand_resolved.parent != base_resolved:
            return ""
    except Exception:
        return ""

    return cleaned


def resolve_canonical_friend_name(raw_name: str, known_names: list[str] | None = None) -> str:
    """
    Resolve o nome do amigo preservando EXATAMENTE a grafia da pasta já existente
    em vozes_amigos/ (comparação sem diferenciar maiúsculas/acentos).
    Bloqueia path traversal (., ..), caracteres inválidos e nomes reservados do Windows.
    """
    cleaned = _sanitize_friend_folder_name(raw_name, auto_title=True)
    if not cleaned:
        return ""

    target_key = _normalize_name_key(cleaned)
    names = list_known_voice_names(exclude_host=False) if known_names is None else known_names
    for existing in names:
        if _normalize_name_key(existing) == target_key:
            return existing

    return cleaned


def _find_existing_friend_dir(raw_name: str) -> Path:
    """Localiza com segurança uma pasta existente em vozes_amigos/ ou lança ValueError/FileNotFoundError."""
    canonical = resolve_canonical_friend_name(raw_name)
    if not canonical:
        raise ValueError("Nome de perfil de voz inválido.")
    if not VOICE_BANK_DIR.exists():
        raise FileNotFoundError(f"Perfil de voz '{canonical}' não encontrado.")
    base_resolved = VOICE_BANK_DIR.resolve()
    target_key = _normalize_name_key(canonical)
    for d in VOICE_BANK_DIR.iterdir():
        if d.is_dir() and _normalize_name_key(d.name) == target_key:
            if d.resolve().parent != base_resolved:
                raise ValueError("Caminho de perfil inválido.")
            return d
    raise FileNotFoundError(f"Perfil de voz '{canonical}' não encontrado.")


def rename_voice_profile(old_name: str, new_name: str) -> dict[str, Any]:
    """Renomeia uma pasta de perfil em vozes_amigos/ preservando todos os arquivos."""
    import json
    import uuid

    src_dir = _find_existing_friend_dir(old_name)
    sanitized_new = _sanitize_friend_folder_name(new_name, auto_title=False)
    if not sanitized_new:
        raise ValueError("Informe um novo nome válido para o perfil.")
    if sanitized_new == sanitized_new.lower() and _normalize_name_key(sanitized_new) != _normalize_name_key(
        src_dir.name
    ):
        sanitized_new = sanitized_new.title()

    if sanitized_new == src_dir.name:
        raise ValueError("O novo nome é igual ao nome atual do perfil.")

    base_resolved = VOICE_BANK_DIR.resolve()
    dst_dir = VOICE_BANK_DIR / sanitized_new
    if dst_dir.resolve().parent != base_resolved:
        raise ValueError("Caminho de destino inválido.")

    same_key = _normalize_name_key(sanitized_new) == _normalize_name_key(src_dir.name)
    if not same_key:
        for existing in VOICE_BANK_DIR.iterdir():
            if existing.is_dir() and _normalize_name_key(existing.name) == _normalize_name_key(sanitized_new):
                raise FileExistsError(
                    f"Já existe um perfil chamado '{existing.name}'. Use Mesclar para unir as pastas."
                )

    if same_key and src_dir.name.lower() == sanitized_new.lower():
        # Renomeação em duas etapas para sistemas de arquivos case-insensitive (Windows)
        tmp_dir = VOICE_BANK_DIR / f".rename_tmp_{uuid.uuid4().hex[:8]}"
        safe_rename_windows(src_dir, tmp_dir)
        safe_rename_windows(tmp_dir, dst_dir)
    else:
        safe_rename_windows(src_dir, dst_dir)

    meta_file = dst_dir / "profile_meta.json"
    if meta_file.is_file():
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if isinstance(meta, dict):
                meta["friend"] = dst_dir.name
                meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass

    wav_count = len(list(dst_dir.glob("*.wav")))
    return {
        "old_name": src_dir.name,
        "new_name": dst_dir.name,
        "wav_count": wav_count,
    }


def merge_voice_profiles(source_name: str, target_name: str) -> dict[str, Any]:
    """Mescla todas as amostras .wav de `source_name` em `target_name` e remove a pasta de origem."""
    import uuid

    src_dir = _find_existing_friend_dir(source_name)
    dst_dir = _find_existing_friend_dir(target_name)
    if src_dir.resolve() == dst_dir.resolve():
        raise ValueError("Escolha dois perfis diferentes para mesclar.")

    tmp_src_dir = VOICE_BANK_DIR / f".merge_tmp_{uuid.uuid4().hex[:8]}"
    safe_rename_windows(src_dir, tmp_src_dir)

    moved_pairs: list[tuple[Path, Path]] = []
    moved_files: list[str] = []
    try:
        for wav_p in sorted(tmp_src_dir.glob("*.wav"), key=lambda p: p.name.lower()):
            dest_wav = dst_dir / wav_p.name
            if dest_wav.exists():
                stem = wav_p.stem
                suffix = wav_p.suffix
                counter = 1
                while dest_wav.exists():
                    dest_wav = dst_dir / f"{stem}_merged_{counter}{suffix}"
                    counter += 1
            safe_rename_windows(wav_p, dest_wav)
            moved_pairs.append((wav_p, dest_wav))
            moved_files.append(dest_wav.name)

        safe_rmtree_windows(tmp_src_dir, missing_ok=False)
    except Exception:
        for orig_wav, dest_wav in reversed(moved_pairs):
            if dest_wav.exists() and tmp_src_dir.exists():
                try:
                    safe_rename_windows(dest_wav, orig_wav)
                except Exception as rb_err:
                    print(
                        f"[VOZES] Aviso no rollback da mesclagem ao devolver '{dest_wav.name}': {rb_err}",
                        flush=True,
                    )
        if tmp_src_dir.exists() and not src_dir.exists():
            try:
                safe_rename_windows(tmp_src_dir, src_dir)
            except Exception as rb_err:
                print(
                    f"[VOZES] Aviso no rollback da mesclagem ao restaurar '{src_dir.name}': {rb_err}",
                    flush=True,
                )
        raise

    total_target_wavs = len(list(dst_dir.glob("*.wav")))
    return {
        "source_name": src_dir.name,
        "target_name": dst_dir.name,
        "moved_files": moved_files,
        "moved_count": len(moved_files),
        "total_target_wavs": total_target_wavs,
    }


def delete_voice_profile(friend_name: str) -> dict[str, Any]:
    """Remove definitivamente a pasta de um perfil em vozes_amigos/."""
    target_dir = _find_existing_friend_dir(friend_name)
    wav_count = len(list(target_dir.glob("*.wav")))
    safe_rmtree_windows(target_dir, missing_ok=False)
    return {
        "friend": target_dir.name,
        "deleted_wavs": wav_count,
    }


def extract_speaker_preview_wav(
    mkv_path: Path, start_sec: float, end_sec: float, out_wav: Path, is_host: bool = False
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
        "ffmpeg",
        "-y",
        "-ss",
        f"{s:.2f}",
        "-t",
        f"{dur:.2f}",
        "-i",
        str(mkv_path),
        "-map",
        map_spec,
        "-vn",
    ]
    if not is_host:
        cmd.extend(["-af", DISCORD_NORM_FILTER])
    cmd.extend(["-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(out_wav)])

    try:
        res = run_silent(cmd, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        out_wav.unlink(missing_ok=True)
        return False
    return res.returncode == 0 and out_wav.exists() and out_wav.stat().st_size > 1000


def extract_highlight_preview_wav(
    mkv_path: Path, start_sec: float, end_sec: float, out_wav: Path, max_duration: float = 30.0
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
        "ffmpeg",
        "-y",
        "-ss",
        f"{s:.2f}",
        "-t",
        f"{dur:.2f}",
        "-i",
        str(mkv_path),
    ]
    if stream_count >= 3:
        cmd.extend(
            [
                "-filter_complex",
                f"[0:a:0]volume=1.0[a1];[0:a:2]{DISCORD_NORM_FILTER}[a3];[a1][a3]amix=inputs=2:duration=longest:normalize=0:weights=1.0 0.9,alimiter=limit=0.92[aout]",
                "-map",
                "[aout]",
            ]
        )
    else:
        cmd.extend(["-map", "0:a:0", "-af", "alimiter=limit=0.92"])

    cmd.extend(["-vn", "-ac", "1", "-ar", "24000", "-c:a", "pcm_s16le", str(out_wav)])
    try:
        res = run_silent(cmd, capture_output=True, timeout=90)
    except subprocess.TimeoutExpired:
        out_wav.unlink(missing_ok=True)
        return False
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
                local_strategy=LocalStrategy.COPY,
            )
            print(f"[VOZES] Modelo SpeechBrain pronto em {device_str}!", flush=True)
        except Exception as e:
            print(f"[VOZES] Aviso ao carregar modelo local ({e}). Tentando fallback online...", flush=True)
            _classifier = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb",
                savedir=str(model_dir),
                run_opts={"device": device_str},
                local_strategy=LocalStrategy.COPY,
            )
    return _classifier


MULTI_SPEAKER_LABEL = "Vários"
MIN_RECOGNITION_SEC = 0.45
MIN_TRAINING_SEC = 1.0
MAX_PROTOTYPES_PER_FRIEND = 48


def _normalize_vec(vec: np.ndarray) -> np.ndarray | None:
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm <= 0.0 or not np.isfinite(norm):
        return None
    return (arr / norm).astype(np.float32)


def load_known_voice_profiles(exclude_host: bool = False) -> dict[str, np.ndarray]:
    profiles: dict[str, np.ndarray] = {}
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
) -> tuple[np.ndarray, np.ndarray | None]:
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

    sr_target = 16000
    min_samples = int(sr_target * MIN_TRAINING_SEC)
    split_check_samples = int(sr_target * 2.4)
    split_win_samples = int(sr_target * 1.4)

    main_items: list[tuple[int, np.ndarray]] = []
    half_items: list[tuple[int, np.ndarray]] = []

    for idx, wav_p in enumerate(wav_files[:MAX_PROTOTYPES_PER_FRIEND]):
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

            main_items.append((idx, audio))
            # Em amostras antigas longas (>= 2.4s), descarta trechos com troca/sobreposição de vozes
            if len(audio) >= split_check_samples:
                half_items.append((idx * 2, audio[:split_win_samples]))
                half_items.append((idx * 2 + 1, audio[-split_win_samples:]))
        except Exception:
            continue

    if not main_items:
        return centroid, None

    try:
        main_embs = extract_embeddings_batch(
            classifier, main_items, sample_rate=sr_target, batch_size=12, min_sec=MIN_TRAINING_SEC
        )
        half_embs = (
            extract_embeddings_batch(classifier, half_items, sample_rate=sr_target, batch_size=12, min_sec=1.0)
            if half_items
            else {}
        )
    except Exception:
        return centroid, None

    extracted: list[np.ndarray] = []
    for idx, _ in main_items:
        emb = _normalize_vec(main_embs[idx]) if idx in main_embs else None
        if emb is None:
            continue
        e1 = _normalize_vec(half_embs[idx * 2]) if (idx * 2) in half_embs else None
        e2 = _normalize_vec(half_embs[idx * 2 + 1]) if (idx * 2 + 1) in half_embs else None
        if e1 is not None and e2 is not None and float(np.dot(e1, e2)) < 0.25:
            continue
        extracted.append(emb)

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
    prototypes: np.ndarray | None = None,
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
        win = audio_data[s : s + max_samples]
        energy = float(np.mean(win * win))
        if energy > best_energy:
            best_energy = energy
            best_start = s
    return audio_data[best_start : best_start + max_samples]


def _build_sub_windows(audio_data: np.ndarray, sample_rate: int = 16000) -> list[np.ndarray]:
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
) -> np.ndarray | None:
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
    items: list[tuple[int, np.ndarray]],
    sample_rate: int = 16000,
    batch_size: int = 12,
    min_sec: float = MIN_TRAINING_SEC,
) -> dict[int, np.ndarray]:
    """
    Extrai embeddings em mini-lotes na GPU usando wav_lens relativos do SpeechBrain
    (2x-3x mais rápido em GPU CUDA). Em caso de falha num lote, faz fallback seguro 1 a 1.
    """
    if not items:
        return {}
    import torch

    device = next(classifier.parameters()).device
    results: dict[int, np.ndarray] = {}
    min_samples = int(sample_rate * min_sec)

    # Ordenar por tamanho dentro do conjunto para minimizar padding entre itens do mesmo lote
    prepared: list[tuple[int, np.ndarray]] = []
    for idx, arr in items:
        if len(arr) >= min_samples:
            voiced = _trim_silence_for_embedding(arr, sample_rate, min_keep_sec=max(0.45, min_sec))
            prepared.append((idx, _select_best_voice_window(voiced, sample_rate, max_sec=8.0)))
    prepared.sort(key=lambda x: len(x[1]))

    for b_start in range(0, len(prepared), batch_size):
        batch = prepared[b_start : b_start + batch_size]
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
    vectors: dict[str, np.ndarray],
) -> tuple[str | None, float, str | None, float]:
    best_name: str | None = None
    best_sim = -1.0
    second_name: str | None = None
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


def _segment_sample_quality(seg: dict[str, Any], sub_consistency: float = 1.0) -> float:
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


def _cli_main():
    _configure_utf8_stdio()
    _ensure_cuda_dll_dirs()
    import argparse
    import json

    parser = argparse.ArgumentParser(
        description="Subprocesso isolado de coleta e recálculo de amostras vocais (SpeechBrain)"
    )
    parser.add_argument("--mode", choices=["friend", "friend-batch", "host", "rebuild", "cluster"], required=True)
    parser.add_argument("--mkv", default="")
    parser.add_argument("--segments-json", default="")
    parser.add_argument("--speaker-tag", default="")
    parser.add_argument("--friend-name", action="append", default=None)
    parser.add_argument("--max-samples", type=int, default=3)
    parser.add_argument("--video-id", type=int, default=None)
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
        print(
            f"[VOZES] Perfis já conhecidos em vozes_amigos/: {list(known_profiles.keys()) or 'Nenhum ainda'}",
            flush=True,
        )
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
        safe_replace_windows(tmp_path, out_path)
        return

    from app.voice_bank_samples import (
        harvest_friend_voice_samples_from_mkv,
        harvest_friends_batch_from_mkv,
        harvest_host_voice_samples_from_mkv,
        rebuild_voice_bank_from_folders,
    )

    if args.mode == "friend-batch":
        if not args.input_json or not args.output_json:
            parser.error("--input-json e --output-json são obrigatórios para o modo friend-batch.")
        payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
        mkv_path = Path(payload["mkv_path"])
        raw_segments = payload.get("segments") or []
        raw_assignments = payload.get("assignments") or []
        assignments: list[tuple[str, str]] = []
        for item in raw_assignments:
            if isinstance(item, dict):
                assignments.append((str(item.get("speaker_tag", "")), str(item.get("friend_name", ""))))
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                assignments.append((str(item[0]), str(item[1])))
        max_samples = int(payload.get("max_samples", args.max_samples))
        video_id_val = payload.get("video_id", args.video_id)
        video_id = int(video_id_val) if video_id_val is not None else None

        items = harvest_friends_batch_from_mkv(
            mkv_path=mkv_path,
            segments=raw_segments,
            assignments=assignments,
            max_samples=max_samples,
            video_id=video_id,
        )
        out_path = Path(args.output_json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_name(f"{out_path.name}.tmp")
        tmp_path.write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
        safe_replace_windows(tmp_path, out_path)
        return

    if args.mode == "rebuild":
        requested_friends: list[str] = []
        seen_keys: set[str] = set()
        for raw_name in args.friend_name or []:
            cleaned = str(raw_name or "").strip()
            if cleaned and cleaned not in seen_keys:
                seen_keys.add(cleaned)
                requested_friends.append(cleaned)
        if args.input_json:
            payload = json.loads(Path(args.input_json).read_text(encoding="utf-8"))
            raw_list = payload if isinstance(payload, list) else (payload.get("friend_names") or [])
            for raw_name in raw_list:
                cleaned = str(raw_name or "").strip()
                if cleaned and cleaned not in seen_keys:
                    seen_keys.add(cleaned)
                    requested_friends.append(cleaned)

        if len(requested_friends) > 1:
            res = rebuild_voice_bank_from_folders(friend_names=requested_friends)
        else:
            single_friend = requested_friends[0] if requested_friends else None
            res = rebuild_voice_bank_from_folders(friend_name=single_friend)
        print("BANIDO_HARVEST_JSON:" + json.dumps(res, ensure_ascii=False), flush=True)
        return

    if not args.mkv or not args.segments_json:
        parser.error("--mkv e --segments-json são obrigatórios para os modos friend e host.")

    segments = json.loads(Path(args.segments_json).read_text(encoding="utf-8"))
    if args.mode == "host":
        res = harvest_host_voice_samples_from_mkv(
            Path(args.mkv), segments, max_samples=args.max_samples, video_id=args.video_id
        )
    else:
        single_friend = (args.friend_name[-1] if args.friend_name else "") or ""
        res = harvest_friend_voice_samples_from_mkv(
            Path(args.mkv),
            segments,
            args.speaker_tag,
            single_friend,
            max_samples=args.max_samples,
            video_id=args.video_id,
        )
    print("BANIDO_HARVEST_JSON:" + json.dumps(res, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    _cli_main()
