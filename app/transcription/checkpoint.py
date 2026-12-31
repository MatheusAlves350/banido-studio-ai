"""Checkpoints append-only em JSONL para retomada de blocos do Whisper.

Substitui reescritas completas O(C^2) em whisper_checkpoint.json por gravações
append-only O(S) em whisper_checkpoint.jsonl, mantendo compatibilidade de
migração com o formato legado e recuperação segura contra linha final truncada.
"""

import json
import os
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app.win_fs import safe_replace_windows

WHISPER_CHECKPOINT_JSONL = "whisper_checkpoint.jsonl"
WHISPER_CHECKPOINT_LEGACY_JSON = "whisper_checkpoint.json"
FINAL_TRANSCRIPTION_CHECKPOINT = "transcription_checkpoint.json"


def _normalize_chunk_bounds(
    chunk_bounds: Sequence[Sequence[int]] | None,
) -> list[list[int]] | None:
    if chunk_bounds is None:
        return None
    return [[int(pair[0]), int(pair[1])] for pair in chunk_bounds]


def _make_header_record(
    *,
    mkv_sig: str,
    mode: str,
    chunk_bounds: Sequence[Sequence[int]] | None = None,
) -> dict[str, Any]:
    header: dict[str, Any] = {
        "type": "header",
        "mkv_sig": mkv_sig,
        "mode": mode,
    }
    if mode == "legacy" and chunk_bounds is not None:
        header["chunk_bounds"] = _normalize_chunk_bounds(chunk_bounds)
    return header


def _make_chunk_record(
    *,
    mode: str,
    chunk_index: int,
    segments: list[dict[str, Any]],
    host_count: int,
    discord_count: int,
    carryover_sec: float = 0.0,
) -> dict[str, Any]:
    if mode == "segmented":
        return {
            "type": "chunk",
            "completed_chunks": int(chunk_index),
            "carryover_sec": round(float(carryover_sec), 4),
            "host_count": int(host_count),
            "discord_count": int(discord_count),
            "segments": segments,
        }
    return {
        "type": "chunk",
        "last_completed_chunk": int(chunk_index),
        "host_count": int(host_count),
        "discord_count": int(discord_count),
        "segments": segments,
    }


def _header_matches(
    header: Any,
    *,
    mkv_sig: str,
    mode: str,
    normalized_bounds: list[list[int]] | None,
) -> bool:
    if not isinstance(header, dict):
        return False
    if header.get("type") != "header":
        return False
    if header.get("mkv_sig") != mkv_sig:
        return False
    if header.get("mode") != mode:
        return False
    if mode == "legacy" and normalized_bounds is not None:
        if header.get("chunk_bounds") != normalized_bounds:
            return False
    return True


def _write_atomic_jsonl(jsonl_path: Path, records: list[dict[str, Any]]) -> None:
    tmp_path = jsonl_path.with_name(jsonl_path.name + ".tmp")
    with open(tmp_path, "w", encoding="utf-8", newline="\n") as fh:
        for rec in records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
    safe_replace_windows(tmp_path, jsonl_path)


def _safe_unlink(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def _truncate_file(path: Path, size: int) -> None:
    try:
        with open(path, "r+b") as fh:
            fh.truncate(size)
            fh.flush()
    except OSError:
        pass


def _first_line_header_matches(
    jsonl_path: Path,
    *,
    mkv_sig: str,
    mode: str,
    normalized_bounds: list[list[int]] | None,
) -> bool:
    try:
        with open(jsonl_path, "rb") as fh:
            first_line = fh.readline()
        if not first_line:
            return False
        header = json.loads(first_line.decode("utf-8"))
        return _header_matches(
            header,
            mkv_sig=mkv_sig,
            mode=mode,
            normalized_bounds=normalized_bounds,
        )
    except Exception:
        return False


def _file_ends_with_newline(path: Path) -> bool:
    try:
        size = path.stat().st_size
        if size == 0:
            return True
        with open(path, "rb") as fh:
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) == b"\n"
    except OSError:
        return True


def _extract_chunk_index(record: dict[str, Any], mode: str) -> int | None:
    raw_val: Any
    if mode == "segmented":
        raw_val = record.get("completed_chunks")
        if raw_val is None:
            raw_val = record.get("last_completed_chunk")
    else:
        raw_val = record.get("last_completed_chunk")
        if raw_val is None:
            raw_val = record.get("completed_chunks")
    if isinstance(raw_val, bool) or not isinstance(raw_val, int):
        return None
    return raw_val


def _load_from_jsonl(
    jsonl_path: Path,
    *,
    mkv_sig: str,
    mode: str,
    normalized_bounds: list[list[int]] | None,
    max_chunks: int | None,
) -> dict[str, Any] | None:
    try:
        file_size = jsonl_path.stat().st_size
    except OSError:
        return None

    if file_size == 0:
        _safe_unlink(jsonl_path)
        return None

    raw_segments: list[dict[str, Any]] = []
    host_count = 0
    discord_count = 0
    completed_chunks = 0
    carryover_sec = 0.0
    valid_end_offset = 0
    needs_truncate = False
    corrupted_reset = False

    try:
        with open(jsonl_path, "rb") as fh:
            header_line = fh.readline()
            if not header_line:
                corrupted_reset = True
            else:
                try:
                    header = json.loads(header_line.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError):
                    header = None

                if not _header_matches(
                    header,
                    mkv_sig=mkv_sig,
                    mode=mode,
                    normalized_bounds=normalized_bounds,
                ):
                    corrupted_reset = True
                else:
                    valid_end_offset = fh.tell()

                    while True:
                        raw_line = fh.readline()
                        if not raw_line:
                            break
                        line_end_offset = fh.tell()

                        # Linha ilegível (ex.: disco cheio no meio da gravação): aproveita os blocos anteriores
                        try:
                            rec = json.loads(raw_line.decode("utf-8"))
                        except (UnicodeDecodeError, json.JSONDecodeError):
                            needs_truncate = True
                            break

                        if not isinstance(rec, dict) or rec.get("type") != "chunk":
                            needs_truncate = True
                            break

                        segs = rec.get("segments")
                        chunk_idx = _extract_chunk_index(rec, mode)
                        if (
                            not isinstance(segs, list)
                            or chunk_idx is None
                            or chunk_idx <= 0
                            or (max_chunks is not None and chunk_idx > max_chunks)
                        ):
                            needs_truncate = True
                            break

                        # Um bloco que falhou ao gravar deixa um buraco: descarta dali em diante para retranscrever
                        if chunk_idx > completed_chunks + 1 and not (completed_chunks == 0 and rec.get("migrated")):
                            needs_truncate = True
                            break

                        # Ignorar índices duplicados ou não monotônicos no carregamento
                        if chunk_idx > completed_chunks:
                            raw_segments.extend(segs)
                            completed_chunks = chunk_idx
                            host_count = int(rec.get("host_count", host_count))
                            discord_count = int(rec.get("discord_count", discord_count))
                            carryover_sec = float(rec.get("carryover_sec", 0.0) or 0.0)

                        valid_end_offset = line_end_offset
    except OSError:
        return None

    if corrupted_reset or (needs_truncate and completed_chunks <= 0):
        _safe_unlink(jsonl_path)
        return None

    if needs_truncate:
        _truncate_file(jsonl_path, valid_end_offset)

    if completed_chunks <= 0:
        return None

    return {
        "raw_segments": raw_segments,
        "host_count": host_count,
        "discord_count": discord_count,
        "completed_chunks": completed_chunks,
        "last_completed_chunk": completed_chunks,
        "carryover_sec": carryover_sec,
        "migrated_from_legacy": False,
    }


def _load_and_migrate_legacy_json(
    legacy_path: Path,
    jsonl_path: Path,
    *,
    mkv_sig: str,
    mode: str,
    chunk_bounds: Sequence[Sequence[int]] | None,
    normalized_bounds: list[list[int]] | None,
    max_chunks: int | None,
) -> dict[str, Any] | None:
    try:
        ck = json.loads(legacy_path.read_text(encoding="utf-8"))
    except Exception:
        return None

    if not isinstance(ck, dict) or ck.get("mkv_sig") != mkv_sig:
        return None

    if mode == "segmented":
        if ck.get("mode") != "segmented":
            return None
        last_done_raw = ck.get("completed_chunks", 0)
    else:
        if normalized_bounds is not None and ck.get("chunk_bounds") != normalized_bounds:
            return None
        last_done_raw = ck.get("last_completed_chunk", 0)

    try:
        last_done = int(last_done_raw)
    except (TypeError, ValueError):
        return None

    if last_done <= 0 or (max_chunks is not None and last_done > max_chunks):
        return None

    raw_segments = ck.get("raw_segments", [])
    if not isinstance(raw_segments, list):
        return None

    host_count = int(ck.get("host_count", 0))
    discord_count = int(ck.get("discord_count", 0))
    carryover_sec = float(ck.get("carryover_sec", 0.0) or 0.0) if mode == "segmented" else 0.0

    # Inicializar whisper_checkpoint.jsonl atomicamente preservando segmentos legados
    # antes de remover whisper_checkpoint.json no próximo append.
    header_rec = _make_header_record(mkv_sig=mkv_sig, mode=mode, chunk_bounds=chunk_bounds)
    chunk_rec = _make_chunk_record(
        mode=mode,
        chunk_index=last_done,
        segments=raw_segments,
        host_count=host_count,
        discord_count=discord_count,
        carryover_sec=carryover_sec,
    )
    chunk_rec["migrated"] = True  # um único registro que já reúne os blocos 1..N
    try:
        _write_atomic_jsonl(jsonl_path, [header_rec, chunk_rec])
    except OSError:
        pass

    return {
        "raw_segments": raw_segments,
        "host_count": host_count,
        "discord_count": discord_count,
        "completed_chunks": last_done,
        "last_completed_chunk": last_done,
        "carryover_sec": carryover_sec,
        "migrated_from_legacy": True,
    }


def load_whisper_checkpoint(
    temp_dir: Path,
    *,
    mkv_sig: str,
    mode: str,
    chunk_bounds: Sequence[Sequence[int]] | None = None,
    max_chunks: int | None = None,
) -> dict[str, Any] | None:
    """Carrega checkpoint de chunks do Whisper com recuperação segura e fallback legado."""
    jsonl_path = temp_dir / WHISPER_CHECKPOINT_JSONL
    legacy_path = temp_dir / WHISPER_CHECKPOINT_LEGACY_JSON
    normalized_bounds = _normalize_chunk_bounds(chunk_bounds)

    if jsonl_path.exists():
        return _load_from_jsonl(
            jsonl_path,
            mkv_sig=mkv_sig,
            mode=mode,
            normalized_bounds=normalized_bounds,
            max_chunks=max_chunks,
        )

    if legacy_path.exists():
        return _load_and_migrate_legacy_json(
            legacy_path,
            jsonl_path,
            mkv_sig=mkv_sig,
            mode=mode,
            chunk_bounds=chunk_bounds,
            normalized_bounds=normalized_bounds,
            max_chunks=max_chunks,
        )

    return None


def append_whisper_chunk(
    temp_dir: Path,
    *,
    mkv_sig: str,
    mode: str,
    chunk_index: int,
    segments: list[dict[str, Any]],
    host_count: int,
    discord_count: int,
    carryover_sec: float = 0.0,
    chunk_bounds: Sequence[Sequence[int]] | None = None,
) -> Path:
    """Anexa um bloco concluído do Whisper ao arquivo whisper_checkpoint.jsonl."""
    temp_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = temp_dir / WHISPER_CHECKPOINT_JSONL
    legacy_path = temp_dir / WHISPER_CHECKPOINT_LEGACY_JSON
    normalized_bounds = _normalize_chunk_bounds(chunk_bounds)

    chunk_rec = _make_chunk_record(
        mode=mode,
        chunk_index=chunk_index,
        segments=segments,
        host_count=host_count,
        discord_count=discord_count,
        carryover_sec=carryover_sec,
    )

    should_init = (
        int(chunk_index) <= 1
        or not jsonl_path.exists()
        or not _first_line_header_matches(
            jsonl_path,
            mkv_sig=mkv_sig,
            mode=mode,
            normalized_bounds=normalized_bounds,
        )
    )

    if should_init:
        header_rec = _make_header_record(mkv_sig=mkv_sig, mode=mode, chunk_bounds=chunk_bounds)
        _write_atomic_jsonl(jsonl_path, [header_rec, chunk_rec])
    else:
        prefix = "" if _file_ends_with_newline(jsonl_path) else "\n"
        with open(jsonl_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(prefix + json.dumps(chunk_rec, ensure_ascii=False) + "\n")
            fh.flush()

    if legacy_path.exists():
        _safe_unlink(legacy_path)

    return jsonl_path


def cleanup_whisper_checkpoints(temp_dir: Path) -> None:
    """Remove checkpoints intermediários do Whisper e arquivos .tmp obsoletos."""
    for name in (
        WHISPER_CHECKPOINT_JSONL,
        WHISPER_CHECKPOINT_JSONL + ".tmp",
        WHISPER_CHECKPOINT_LEGACY_JSON,
        "whisper_checkpoint.tmp",
    ):
        _safe_unlink(temp_dir / name)


def load_final_transcription_checkpoint(
    temp_dir: Path,
    *,
    mkv_sig: str,
) -> dict[str, Any] | None:
    """Carrega transcription_checkpoint.json se corresponder ao vídeo atual e tiver falas."""
    final_ckpt_path = temp_dir / FINAL_TRANSCRIPTION_CHECKPOINT
    if not final_ckpt_path.exists():
        return None
    fck = json.loads(final_ckpt_path.read_text(encoding="utf-8"))
    if not isinstance(fck, dict):
        return None
    if fck.get("mkv_sig") == mkv_sig and fck.get("segments"):
        return fck
    return None


def save_final_transcription_checkpoint(
    temp_dir: Path,
    *,
    mkv_sig: str,
    duration: float,
    segments: list[dict[str, Any]],
    hype_scores: list[dict[str, Any]],
    speaker_samples: dict[str, dict[str, Any]],
    has_isolated_mic: bool,
) -> Path:
    """Grava atomicamente transcription_checkpoint.json e remove checkpoints intermediários."""
    temp_dir.mkdir(parents=True, exist_ok=True)
    final_ckpt_path = temp_dir / FINAL_TRANSCRIPTION_CHECKPOINT
    fck_tmp = final_ckpt_path.with_suffix(".tmp")
    fck_tmp.write_text(
        json.dumps(
            {
                "mkv_sig": mkv_sig,
                "duration": duration,
                "segments": segments,
                "hype_scores": hype_scores,
                "speaker_samples": speaker_samples,
                "has_isolated_mic": has_isolated_mic,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    safe_replace_windows(fck_tmp, final_ckpt_path)
    cleanup_whisper_checkpoints(temp_dir)
    return final_ckpt_path
