"""Limpeza do banco de vozes (plano e execução).

Separado de app/voice_bank.py (issue #14). O comportamento é o mesmo; os nomes que os testes
trocam (pasta do banco, classificador, extração de embeddings) são lidos sempre por `vb.`.
"""

import os
from pathlib import Path
from typing import Any

import soundfile as sf

from app import voice_bank as vb
from app.voice_bank import MIN_TRAINING_SEC, _normalize_name_key
from app.win_fs import safe_unlink_windows


def plan_voice_bank_cleanup(
    friend_name: str | None = None,
    keep_max: int = vb.MAX_PROTOTYPES_PER_FRIEND,
) -> dict[str, Any]:
    """
    Inspeciona as pastas em vozes_amigos/ e gera um plano transparente por amigo
    mostrando exatamente quais .wav permanecem (até `keep_max` válidos mais recentes)
    e quais serão apagados (inválidos, < 1.0s ou excedentes), sem apagar nada do disco.
    """
    keep_limit = max(1, int(keep_max or vb.MAX_PROTOTYPES_PER_FRIEND))
    if not vb.VOICE_BANK_DIR.exists():
        return {"keep_max": keep_limit, "total_delete_count": 0, "total_delete_bytes": 0, "friends": []}

    target_key = _normalize_name_key(friend_name) if friend_name else ""
    friend_dirs = [
        d
        for d in sorted(vb.VOICE_BANK_DIR.iterdir(), key=lambda p: p.name.lower())
        if d.is_dir() and (not target_key or _normalize_name_key(d.name) == target_key)
    ]

    friends_out: list[dict[str, Any]] = []
    total_delete_count = 0
    total_delete_bytes = 0

    for friend_dir in friend_dirs:
        wav_entries: list[tuple[float, str, str, int, int]] = []
        has_embedding = False
        has_prototypes_bank = False
        with os.scandir(friend_dir) as it:
            for dirent in it:
                name_lower = dirent.name.lower()
                if name_lower == "embedding.npy":
                    try:
                        if dirent.is_file():
                            has_embedding = True
                    except OSError:
                        pass
                    continue
                if name_lower == "embeddings_bank.npy":
                    try:
                        if dirent.is_file():
                            has_prototypes_bank = True
                    except OSError:
                        pass
                    continue
                if not name_lower.endswith(".wav"):
                    continue
                try:
                    if not dirent.is_file():
                        continue
                except OSError:
                    continue
                try:
                    st = dirent.stat()
                    st_mtime = float(st.st_mtime)
                    fsize = int(st.st_size)
                    mtime = int(st_mtime)
                except OSError:
                    st_mtime = 0.0
                    fsize = 0
                    mtime = 0
                wav_entries.append((st_mtime, dirent.name, dirent.path, fsize, mtime))

        wav_entries.sort(key=lambda item: (item[0], item[1]), reverse=True)
        keep_items: list[dict[str, Any]] = []
        delete_items: list[dict[str, Any]] = []
        total_bytes = 0
        keep_bytes = 0
        delete_bytes = 0

        for _st_mtime, fname, fpath, fsize, mtime in wav_entries:
            total_bytes += fsize

            dur_sec = 0.0
            valid_audio = False
            invalid_reason = ""
            try:
                info = sf.info(fpath)
                dur_sec = float(info.duration or 0.0)
                if dur_sec >= MIN_TRAINING_SEC:
                    valid_audio = True
                else:
                    invalid_reason = f"Curto ({dur_sec:.2f}s < {MIN_TRAINING_SEC:.1f}s)"
            except Exception:
                invalid_reason = "Arquivo .wav inválido ou corrompido"

            entry = {
                "filename": fname,
                "size_bytes": fsize,
                "duration_sec": round(dur_sec, 2),
                "mtime": mtime,
            }
            if valid_audio and len(keep_items) < keep_limit:
                entry["reason"] = f"Mantido (entre as {keep_limit} válidas mais recentes)"
                keep_items.append(entry)
                keep_bytes += fsize
            else:
                entry["reason"] = (
                    invalid_reason if not valid_audio else f"Excedente (além das {keep_limit} mais recentes)"
                )
                delete_items.append(entry)
                delete_bytes += fsize

        total_delete_count += len(delete_items)
        total_delete_bytes += delete_bytes

        friends_out.append(
            {
                "friend": friend_dir.name,
                "has_embedding": has_embedding,
                "has_prototypes_bank": has_prototypes_bank,
                "total_wavs": len(wav_entries),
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
    filenames: list[str] | None = None,
    keep_max: int = vb.MAX_PROTOTYPES_PER_FRIEND,
) -> dict[str, Any]:
    """
    Exclui somente os .wav selecionados (e elegíveis à limpeza) dentro da pasta do amigo especificado,
    preservando embedding.npy, embeddings_bank.npy, profile_meta.json e os .wav mantidos.
    """
    target_key = _normalize_name_key(friend_name)
    if not target_key or not vb.VOICE_BANK_DIR.exists():
        raise ValueError("Informe uma pasta de amigo válida para limpeza.")

    matched_dirs = [d for d in vb.VOICE_BANK_DIR.iterdir() if d.is_dir() and _normalize_name_key(d.name) == target_key]
    if not matched_dirs:
        raise FileNotFoundError(f"Pasta de voz não encontrada para '{friend_name}'.")

    friend_dir = matched_dirs[0]
    friend_dir_resolved = friend_dir.resolve()
    plan = plan_voice_bank_cleanup(friend_name=friend_dir.name, keep_max=keep_max)
    has_friend_plan = bool(plan["friends"])
    friend_plan: dict[str, Any] = (
        plan["friends"][0] if has_friend_plan else {"delete": [], "keep": [], "keep_count": 0, "keep_bytes": 0}
    )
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

    deleted_files: list[str] = []
    deleted_bytes = 0
    for fname in targets:
        candidate = (friend_dir / fname).resolve()
        if candidate.parent != friend_dir_resolved or candidate.suffix.lower() != ".wav" or not candidate.is_file():
            continue
        fsize = allowed_map[fname]["size_bytes"]
        safe_unlink_windows(candidate, missing_ok=False)
        deleted_files.append(fname)
        deleted_bytes += int(fsize)

    updated_friend: dict[str, Any] | None = None
    if has_friend_plan:
        deleted_set = set(deleted_files)
        remaining_delete = [item for item in friend_plan["delete"] if item["filename"] not in deleted_set]
        remaining_delete_bytes = sum(int(item["size_bytes"]) for item in remaining_delete)
        keep_items = list(friend_plan["keep"])
        keep_bytes = int(friend_plan["keep_bytes"])
        updated_friend = {
            "friend": friend_plan["friend"],
            "has_embedding": friend_plan["has_embedding"],
            "has_prototypes_bank": friend_plan["has_prototypes_bank"],
            "total_wavs": len(keep_items) + len(remaining_delete),
            "total_bytes": keep_bytes + remaining_delete_bytes,
            "keep_count": len(keep_items),
            "keep_bytes": keep_bytes,
            "delete_count": len(remaining_delete),
            "delete_bytes": remaining_delete_bytes,
            "keep": keep_items,
            "delete": remaining_delete,
        }

    return {
        "friend": friend_dir.name,
        "deleted_files": deleted_files,
        "deleted_count": len(deleted_files),
        "deleted_bytes": deleted_bytes,
        "remaining_plan": updated_friend,
    }


def _validate_wav_filename(raw_name: str) -> str:
    fname = str(raw_name or "").strip()
    if (
        not fname
        or any(tok in fname for tok in ("..", "/", "\\", "\x00"))
        or Path(fname).name != fname
        or Path(fname).suffix.lower() != ".wav"
    ):
        raise ValueError(f"Nome de arquivo .wav inválido: '{raw_name}'.")
    return fname


def delete_voice_bank_samples(
    friend_name: str,
    filenames: list[str],
) -> dict[str, Any]:
    """
    Exclui quaisquer arquivos .wav selecionados (inclusive os da lista mantida) dentro da pasta
    de um amigo em vozes_amigos/, validando estritamente nome e contenção de caminho.
    Se não restar nenhum .wav na pasta, remove embedding.npy, embeddings_bank.npy e profile_meta.json.
    """
    canonical = vb.resolve_canonical_friend_name(friend_name)
    if not canonical or not vb.VOICE_BANK_DIR.exists():
        raise ValueError("Informe uma pasta de amigo válida.")
    if not filenames:
        raise ValueError("Selecione ao menos um arquivo .wav para excluir.")

    target_key = _normalize_name_key(canonical)
    matched_dirs = [d for d in vb.VOICE_BANK_DIR.iterdir() if d.is_dir() and _normalize_name_key(d.name) == target_key]
    if not matched_dirs:
        raise FileNotFoundError(f"Pasta de voz não encontrada para '{canonical}'.")

    friend_dir = matched_dirs[0]
    friend_dir_resolved = friend_dir.resolve()
    if friend_dir_resolved.parent != vb.VOICE_BANK_DIR.resolve():
        raise ValueError("Pasta de amigo fora do banco de vozes.")

    validated_targets: list[str] = []
    seen: set[str] = set()
    for raw_name in filenames:
        fname = _validate_wav_filename(raw_name)
        candidate = (friend_dir / fname).resolve()
        if candidate.parent != friend_dir_resolved:
            raise ValueError(f"Caminho de arquivo inválido: '{raw_name}'.")
        if fname not in seen:
            seen.add(fname)
            validated_targets.append(fname)

    deleted_files: list[str] = []
    deleted_bytes = 0
    for fname in validated_targets:
        candidate = (friend_dir / fname).resolve()
        if candidate.is_file():
            try:
                fsize = int(candidate.stat().st_size)
            except Exception:
                fsize = 0
            safe_unlink_windows(candidate, missing_ok=False)
            deleted_files.append(fname)
            deleted_bytes += fsize

    remaining_wavs = len(list(friend_dir.glob("*.wav")))
    if remaining_wavs == 0:
        for meta_name in ("embedding.npy", "embeddings_bank.npy", "profile_meta.json"):
            p = friend_dir / meta_name
            if p.is_file():
                try:
                    safe_unlink_windows(p, missing_ok=True)
                except Exception:
                    pass

    return {
        "friend": friend_dir.name,
        "deleted_files": deleted_files,
        "deleted_count": len(deleted_files),
        "deleted_bytes": deleted_bytes,
        "remaining_wavs": remaining_wavs,
    }
