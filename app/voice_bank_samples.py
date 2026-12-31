"""Coleta de amostras de voz e recálculo do banco de vozes.

Separado de app/voice_bank.py (issue #14). O comportamento é o mesmo; os nomes que os testes
trocam (pasta do banco, classificador, extração de embeddings) são lidos sempre por `vb.`.
"""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
import subprocess
import tempfile
import shutil
import time
import numpy as np
import soundfile as sf
from pathlib import Path
from typing import Any
from app.config import HOST_SPEAKER_NAME
from app.audio_pipeline import DISCORD_NORM_FILTER, get_audio_stream_count_and_duration
from app import voice_bank as vb
from app.voice_bank import (
    MIN_TRAINING_SEC,
    _normalize_name_key,
    _normalize_vec,
    _segment_sample_quality,
    extract_embedding_for_segment,
    resolve_canonical_friend_name,
)
from app.win_subproc import run_silent

_ORIG_EXTRACT_EMBEDDING_FOR_SEGMENT = extract_embedding_for_segment
_ORIG_EXTRACT_EMBEDDINGS_BATCH = vb.extract_embeddings_batch


@dataclass(frozen=True)
class _ExtractJob:
    job_id: int
    group_idx: int
    seg_idx: int
    ts_tag: int
    tmp_wav: Path
    cmd: list[str]


def _select_candidate_segments(
    segments: list[dict],
    speaker_tag: str,
    friend_name: str,
    max_samples: int = 3,
    canonical_name: str | None = None,
) -> list[dict]:
    clean_name = (
        canonical_name.strip()
        if canonical_name is not None
        else (resolve_canonical_friend_name(friend_name) or friend_name.strip())
    )
    if not clean_name:
        clean_name = friend_name.strip()
    match_targets = {speaker_tag.strip().lower(), friend_name.strip().lower(), clean_name.lower()}

    def matches_speaker(seg: dict) -> bool:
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
            s
            for s in segments
            if (
                str(s.get("cluster_tag", "")).strip().lower() in match_targets
                or str(s.get("speaker", "")).strip().lower() in match_targets
            )
            and (float(s["end"]) - float(s["start"])) >= 1.5
        ]

    candidate_segs.sort(key=lambda s: _segment_sample_quality(s), reverse=True)
    return candidate_segs[:max_samples]


def _save_embeddings_to_bank(
    friend_dir: Path, clean_name: str, collected_embs: list[np.ndarray], saved_files: list[str]
):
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
                    flush=True,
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
    existing_protos: list[np.ndarray] = []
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

    combined_protos = (existing_protos + filtered_embs)[-vb.MAX_PROTOTYPES_PER_FRIEND :]
    if combined_protos:
        np.save(str(bank_file), np.stack(combined_protos, axis=0).astype(np.float32))

    try:
        import json

        meta_file.write_text(
            json.dumps(
                {"friend": clean_name, "sample_count": total_count, "updated_at": int(time.time())},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    except Exception:
        pass
    print(
        f"[VOZES] Banco de Vozes atualizado para '{clean_name}': "
        f"+{len(saved_files)} amostra(s) salva(s) (total ponderado: {total_count}).",
        flush=True,
    )


def _build_sample_wav_path(friend_dir: Path, batch_ts: int, ts_tag: int, video_id: int | None, idx: int) -> Path:
    prefix = f"amostra_v{int(video_id)}_" if video_id is not None else "amostra_"
    candidate = friend_dir / f"{prefix}{batch_ts}_{ts_tag}s.wav"
    if not candidate.exists():
        return candidate
    return friend_dir / f"{prefix}{batch_ts}_{ts_tag}s_{idx}.wav"


def _build_ffmpeg_extract_cmd(
    mkv_path: Path,
    start_sec: float,
    dur_sec: float,
    map_spec: str,
    tmp_wav: Path,
    *,
    use_discord_norm: bool,
) -> list[str]:
    cmd = [
        "ffmpeg",
        "-y",
        "-ss",
        f"{start_sec:.2f}",
        "-t",
        f"{dur_sec:.2f}",
        "-i",
        str(mkv_path),
        "-map",
        map_spec,
        "-vn",
    ]
    if use_discord_norm:
        cmd.extend(["-af", DISCORD_NORM_FILTER])
    cmd.extend(
        [
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(tmp_wav),
        ]
    )
    return cmd


def _run_single_ffmpeg_job(job: _ExtractJob) -> tuple[np.ndarray, int] | None:
    try:
        res = run_silent(job.cmd, capture_output=True, timeout=60)
    except subprocess.TimeoutExpired:
        job.tmp_wav.unlink(missing_ok=True)
        return None
    if res.returncode != 0 or not job.tmp_wav.exists():
        return None
    chunk, sr = sf.read(str(job.tmp_wav), dtype="float32")
    if len(chunk) < sr * 1.0:
        return None
    return chunk, int(sr)


def _run_ffmpeg_extract_jobs(
    jobs: list[_ExtractJob],
) -> tuple[list[tuple[_ExtractJob, np.ndarray, int]], dict[int, Exception]]:
    if not jobs:
        return [], {}
    max_workers = min(4, max(1, os.cpu_count() or 2), len(jobs))
    extracted_clips: list[tuple[_ExtractJob, np.ndarray, int]] = []
    group_errors: dict[int, Exception] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = [(job, pool.submit(_run_single_ffmpeg_job, job)) for job in jobs]
        for job, future in future_map:
            try:
                extracted = future.result()
            except Exception as exc:
                group_errors.setdefault(job.group_idx, exc)
                continue
            if extracted is not None:
                chunk, sr = extracted
                extracted_clips.append((job, chunk, sr))
    return extracted_clips, group_errors


def _extract_sample_embeddings(
    classifier: Any,
    items: list[tuple[int, np.ndarray, int]],
) -> dict[int, np.ndarray]:
    if not items:
        return {}
    if (
        extract_embedding_for_segment is not _ORIG_EXTRACT_EMBEDDING_FOR_SEGMENT
        and vb.extract_embeddings_batch is _ORIG_EXTRACT_EMBEDDINGS_BATCH
    ):
        embs: dict[int, np.ndarray] = {}
        for item_id, chunk, sr in items:
            emb = extract_embedding_for_segment(classifier, chunk, sr)
            if emb is not None:
                embs[item_id] = emb
        return embs

    by_sr: dict[int, list[tuple[int, np.ndarray]]] = {}
    for item_id, chunk, sr in items:
        by_sr.setdefault(int(sr), []).append((item_id, chunk))

    embs = {}
    for sr, sr_items in by_sr.items():
        embs.update(
            vb.extract_embeddings_batch(
                classifier,
                sr_items,
                sample_rate=sr,
                batch_size=12,
                min_sec=MIN_TRAINING_SEC,
            )
        )
    return embs


def _extract_samples_with_context(
    mkv_path: Path,
    selected: list[dict[str, Any]],
    friend_dir: Path,
    clean_name: str,
    map_spec: str,
    classifier: Any,
    video_id: int | None = None,
    *,
    use_discord_norm: bool = True,
    tmp_prefix: str = "banido_harvest_",
) -> dict[str, Any]:
    saved_files: list[str] = []
    collected_embs: list[np.ndarray] = []
    batch_ts = int(time.time())
    tmp_dir = Path(tempfile.mkdtemp(prefix=tmp_prefix))

    try:
        jobs: list[_ExtractJob] = []
        for idx, seg in enumerate(selected):
            dur = max(1.0, float(seg["end"]) - float(seg["start"]))
            ts_tag = int(seg["start"])
            tmp_wav = tmp_dir / f"clip_{idx}.wav"
            cmd = _build_ffmpeg_extract_cmd(
                mkv_path=mkv_path,
                start_sec=float(seg["start"]),
                dur_sec=dur,
                map_spec=map_spec,
                tmp_wav=tmp_wav,
                use_discord_norm=use_discord_norm,
            )
            jobs.append(
                _ExtractJob(
                    job_id=idx,
                    group_idx=0,
                    seg_idx=idx,
                    ts_tag=ts_tag,
                    tmp_wav=tmp_wav,
                    cmd=cmd,
                )
            )

        extracted_clips, group_errors = _run_ffmpeg_extract_jobs(jobs)
        if 0 in group_errors:
            raise group_errors[0]

        emb_inputs = [(job.job_id, chunk, sr) for job, chunk, sr in extracted_clips]
        embs_by_id = _extract_sample_embeddings(classifier, emb_inputs)

        for job, _chunk, _sr in extracted_clips:
            out_wav = _build_sample_wav_path(friend_dir, batch_ts, job.ts_tag, video_id, job.seg_idx)
            shutil.copyfile(str(job.tmp_wav), str(out_wav))
            saved_files.append(str(out_wav.name))
            emb = embs_by_id.get(job.job_id)
            if emb is not None:
                collected_embs.append(emb)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    _save_embeddings_to_bank(friend_dir, clean_name, collected_embs, saved_files)

    return {"friend": clean_name, "samples_saved": saved_files, "profile_path": str(friend_dir / "embedding.npy")}


def _extract_friend_samples_with_context(
    mkv_path: Path,
    selected: list[dict[str, Any]],
    friend_dir: Path,
    clean_name: str,
    map_spec: str,
    classifier: Any,
    video_id: int | None = None,
) -> dict[str, Any]:
    return _extract_samples_with_context(
        mkv_path=mkv_path,
        selected=selected,
        friend_dir=friend_dir,
        clean_name=clean_name,
        map_spec=map_spec,
        classifier=classifier,
        video_id=video_id,
        use_discord_norm=True,
        tmp_prefix="banido_harvest_",
    )


def harvest_friend_voice_samples_from_mkv(
    mkv_path: Path,
    segments: list[dict],
    speaker_tag: str,
    friend_name: str,
    max_samples: int = 3,
    video_id: int | None = None,
) -> dict[str, Any]:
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

    selected = _select_candidate_segments(
        segments, speaker_tag, friend_name, max_samples=max_samples, canonical_name=clean_name
    )
    if not selected:
        return {"friend": clean_name, "samples_saved": [], "profile_path": str(friend_dir / "embedding.npy")}

    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)
    map_spec = "0:a:2" if stream_count >= 3 else "0:a:0"

    classifier = vb.get_classifier()
    return _extract_friend_samples_with_context(
        mkv_path=mkv_path,
        selected=selected,
        friend_dir=friend_dir,
        clean_name=clean_name,
        map_spec=map_spec,
        classifier=classifier,
        video_id=video_id,
    )


def harvest_friends_batch_from_mkv(
    mkv_path: Path,
    segments: list[dict[str, Any]],
    assignments: list[tuple[str, str]],
    max_samples: int = 3,
    video_id: int | None = None,
) -> list[dict[str, Any]]:
    """
    Coleta amostras de múltiplos amigos em uma única passagem:
    varre vozes_amigos/ uma vez, inspeciona o MKV uma vez, carrega vb.get_classifier() uma vez,
    executa ffmpeg em paralelo limitado, agrupa a inferência em lote e isola exceções por item.
    """
    if not assignments:
        return []

    results: list[dict[str, Any] | None] = [None] * len(assignments)
    known_names = vb.list_known_voice_names(exclude_host=False)
    known_keys = {_normalize_name_key(n) for n in known_names}

    map_spec: str | None = None
    classifier: Any = None
    mkv_probe_err: Exception | None = None
    classifier_err: Exception | None = None

    # Fase de preparação: resolver nomes canônicos, selecionar trechos e preparar jobs
    prepared_items: list[tuple[int, str, str, Path, list[dict[str, Any]]]] = []
    for idx, (speaker_tag, friend_name) in enumerate(assignments):
        clean_name = ""
        try:
            clean_name = resolve_canonical_friend_name(friend_name, known_names=known_names)
            if not clean_name:
                res: dict[str, Any] = {"friend": "", "samples_saved": [], "profile_path": ""}
                results[idx] = {
                    "speaker_tag": speaker_tag,
                    "friend_name": "",
                    "ok": True,
                    "result": res,
                    "error": None,
                }
                continue

            clean_key = _normalize_name_key(clean_name)
            if clean_key and clean_key not in known_keys:
                known_keys.add(clean_key)
                known_names.append(clean_name)

            friend_dir = vb.VOICE_BANK_DIR / clean_name
            friend_dir.mkdir(parents=True, exist_ok=True)
            selected = _select_candidate_segments(
                segments, speaker_tag, friend_name, max_samples=max_samples, canonical_name=clean_name
            )
            if not selected:
                res = {
                    "friend": clean_name,
                    "samples_saved": [],
                    "profile_path": str(friend_dir / "embedding.npy"),
                }
                results[idx] = {
                    "speaker_tag": speaker_tag,
                    "friend_name": clean_name,
                    "ok": True,
                    "result": res,
                    "error": None,
                }
                continue

            if map_spec is None:
                if mkv_probe_err is not None:
                    raise mkv_probe_err
                try:
                    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)
                    map_spec = "0:a:2" if stream_count >= 3 else "0:a:0"
                except Exception as probe_exc:
                    mkv_probe_err = probe_exc
                    raise
            if classifier is None:
                if classifier_err is not None:
                    raise classifier_err
                try:
                    classifier = vb.get_classifier()
                except Exception as clf_exc:
                    classifier_err = clf_exc
                    raise

            prepared_items.append((idx, speaker_tag, clean_name, friend_dir, selected))
        except Exception as e:
            raw_err = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
            print(f"[VOZES] Erro ao coletar amostras de '{clean_name or friend_name}': {raw_err}", flush=True)
            results[idx] = {
                "speaker_tag": speaker_tag,
                "friend_name": clean_name or friend_name,
                "ok": False,
                "result": {},
                "error": raw_err,
            }

    if prepared_items and map_spec is not None:
        batch_ts = int(time.time())
        tmp_dir = Path(tempfile.mkdtemp(prefix="banido_harvest_"))
        try:
            jobs: list[_ExtractJob] = []
            next_job_id = 0
            for idx, _speaker_tag, _clean_name, _friend_dir, selected in prepared_items:
                for seg_idx, seg in enumerate(selected):
                    dur = max(1.0, float(seg["end"]) - float(seg["start"]))
                    ts_tag = int(seg["start"])
                    tmp_wav = tmp_dir / f"clip_{next_job_id}.wav"
                    cmd = _build_ffmpeg_extract_cmd(
                        mkv_path=mkv_path,
                        start_sec=float(seg["start"]),
                        dur_sec=dur,
                        map_spec=map_spec,
                        tmp_wav=tmp_wav,
                        use_discord_norm=True,
                    )
                    jobs.append(
                        _ExtractJob(
                            job_id=next_job_id,
                            group_idx=idx,
                            seg_idx=seg_idx,
                            ts_tag=ts_tag,
                            tmp_wav=tmp_wav,
                            cmd=cmd,
                        )
                    )
                    next_job_id += 1

            # Fase 1: extração FFmpeg paralela com pool limitado
            extracted_clips, group_errors = _run_ffmpeg_extract_jobs(jobs)

            # Fase 2: inferência de embeddings em lote para todos os trechos válidos de itens sem erro
            clips_by_group: dict[int, list[tuple[_ExtractJob, np.ndarray, int]]] = {}
            emb_inputs: list[tuple[int, np.ndarray, int]] = []
            for job, chunk, sr in extracted_clips:
                if job.group_idx in group_errors:
                    continue
                clips_by_group.setdefault(job.group_idx, []).append((job, chunk, sr))
                emb_inputs.append((job.job_id, chunk, sr))

            embs_by_id: dict[int, np.ndarray] = {}
            batch_emb_err: Exception | None = None
            if emb_inputs:
                try:
                    embs_by_id = _extract_sample_embeddings(classifier, emb_inputs)
                except Exception as emb_exc:
                    batch_emb_err = emb_exc

            # Finalização isolada por amigo
            for idx, speaker_tag, clean_name, friend_dir, _selected in prepared_items:
                err = group_errors.get(idx) or batch_emb_err
                if err is not None:
                    raw_err = f"{type(err).__name__}: {err}" if str(err) else type(err).__name__
                    print(f"[VOZES] Erro ao coletar amostras de '{clean_name}': {raw_err}", flush=True)
                    results[idx] = {
                        "speaker_tag": speaker_tag,
                        "friend_name": clean_name,
                        "ok": False,
                        "result": {},
                        "error": raw_err,
                    }
                    continue

                try:
                    saved_files: list[str] = []
                    collected_embs: list[np.ndarray] = []
                    for job, _chunk, _sr in clips_by_group.get(idx, []):
                        out_wav = _build_sample_wav_path(friend_dir, batch_ts, job.ts_tag, video_id, job.seg_idx)
                        shutil.copyfile(str(job.tmp_wav), str(out_wav))
                        saved_files.append(str(out_wav.name))
                        emb = embs_by_id.get(job.job_id)
                        if emb is not None:
                            collected_embs.append(emb)

                    _save_embeddings_to_bank(friend_dir, clean_name, collected_embs, saved_files)
                    res = {
                        "friend": clean_name,
                        "samples_saved": saved_files,
                        "profile_path": str(friend_dir / "embedding.npy"),
                    }
                    results[idx] = {
                        "speaker_tag": speaker_tag,
                        "friend_name": clean_name,
                        "ok": True,
                        "result": res,
                        "error": None,
                    }
                except Exception as e:
                    raw_err = f"{type(e).__name__}: {e}" if str(e) else type(e).__name__
                    print(f"[VOZES] Erro ao coletar amostras de '{clean_name}': {raw_err}", flush=True)
                    results[idx] = {
                        "speaker_tag": speaker_tag,
                        "friend_name": clean_name,
                        "ok": False,
                        "result": {},
                        "error": raw_err,
                    }
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    return [item for item in results if item is not None]


def harvest_host_voice_samples_from_mkv(
    mkv_path: Path,
    segments: list[dict],
    max_samples: int = 3,
    video_id: int | None = None,
) -> dict[str, Any]:
    """
    Versão ultrarrápida para salvar amostras da voz do anfitrião direto da Faixa 2 do MKV (0:a:1).
    """
    clean_name = resolve_canonical_friend_name(HOST_SPEAKER_NAME) or HOST_SPEAKER_NAME
    friend_dir = vb.VOICE_BANK_DIR / clean_name
    friend_dir.mkdir(parents=True, exist_ok=True)

    selected = _select_candidate_segments(
        segments, HOST_SPEAKER_NAME, clean_name, max_samples=max_samples, canonical_name=clean_name
    )
    if not selected:
        return {"friend": clean_name, "samples_saved": [], "profile_path": str(friend_dir / "embedding.npy")}

    stream_count, _ = get_audio_stream_count_and_duration(mkv_path)
    map_spec = "0:a:1" if stream_count >= 2 else "0:a:0"

    classifier = vb.get_classifier()
    return _extract_samples_with_context(
        mkv_path=mkv_path,
        selected=selected,
        friend_dir=friend_dir,
        clean_name=clean_name,
        map_spec=map_spec,
        classifier=classifier,
        video_id=video_id,
        use_discord_norm=False,
        tmp_prefix="banido_harvest_host_",
    )


def rebuild_voice_bank_from_folders(
    friend_name: str | None = None,
    friend_names: list[str] | None = None,
) -> dict[str, Any]:
    """
    Recalcula embedding.npy, embeddings_bank.npy e profile_meta.json a partir de TODOS
    os arquivos .wav válidos encontrados nas pastas de vozes_amigos/.
    Remove silêncio antes do ECAPA-TDNN e descarta trechos < 1.0s, misturados ou outliers.
    """
    import json

    if not vb.VOICE_BANK_DIR.exists():
        return {"rebuilt_friends": [], "skipped_friends": [], "details": []}

    target_keys: set[str] = set()
    if friend_name:
        key = _normalize_name_key(friend_name)
        if key:
            target_keys.add(key)
    if friend_names is not None:
        for fn in friend_names:
            key = _normalize_name_key(fn)
            if key:
                target_keys.add(key)
        if not target_keys:
            return {"rebuilt_friends": [], "skipped_friends": [], "details": []}

    friend_dirs = [
        d
        for d in sorted(vb.VOICE_BANK_DIR.iterdir(), key=lambda p: p.name.lower())
        if d.is_dir() and (not target_keys or _normalize_name_key(d.name) in target_keys)
    ]

    rebuilt_friends: list[str] = []
    skipped_friends: list[str] = []
    details: list[dict[str, Any]] = []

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

        candidate_items: list[tuple[int, np.ndarray]] = []
        half_items: list[tuple[int, np.ndarray]] = []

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
            if half_items
            else {}
        )

        extracted: list[np.ndarray] = []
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

        proto_mat = all_mat[: vb.MAX_PROTOTYPES_PER_FRIEND]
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
