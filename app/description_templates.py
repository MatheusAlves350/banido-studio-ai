"""Persistência e CRUD dos perfis de modelos de descrição do YouTube na tabela settings."""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from typing import Any

from app.ai.youtube import (
    DEFAULT_DESCRIPTION_PROFILE_ID,
    DEFAULT_DESCRIPTION_PROFILE_NAME,
    DEFAULT_DESCRIPTION_TEMPLATE_BODY,
    DESCRIPTION_PROFILES_SETTING_KEY,
    MAX_DESCRIPTION_PROFILES,
    MAX_DESCRIPTION_TEMPLATE_CHARS,
    find_unknown_description_placeholders,
)
from app.database import get_setting, save_setting

MAX_PROFILE_NAME_CHARS = 80


def _make_default_store() -> dict[str, Any]:
    return {
        "default_template_id": DEFAULT_DESCRIPTION_PROFILE_ID,
        "profiles": [
            {
                "id": DEFAULT_DESCRIPTION_PROFILE_ID,
                "name": DEFAULT_DESCRIPTION_PROFILE_NAME,
                "body": DEFAULT_DESCRIPTION_TEMPLATE_BODY,
            }
        ],
    }


def _slugify_id(name: str, existing_ids: set[str]) -> str:
    norm = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii").lower()
    base = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")[:36] or "modelo"
    candidate = base
    idx = 2
    while candidate in existing_ids:
        candidate = f"{base}-{idx}"
        idx += 1
        if idx > 1000:
            candidate = f"modelo-{uuid.uuid4().hex[:8]}"
            break
    return candidate


def _normalize_store(raw_data: Any) -> tuple[dict[str, Any], bool]:
    """Valida e normaliza a estrutura salva; retorna `(store, changed)`."""
    if not isinstance(raw_data, dict):
        return _make_default_store(), True

    raw_profiles = raw_data.get("profiles")
    if not isinstance(raw_profiles, list) or not raw_profiles:
        return _make_default_store(), True

    profiles: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    changed = False

    for item in raw_profiles[:MAX_DESCRIPTION_PROFILES]:
        if not isinstance(item, dict):
            changed = True
            continue
        name = " ".join(str(item.get("name") or "").strip().split())[:MAX_PROFILE_NAME_CHARS]
        body = str(item.get("body") or "").replace("\r\n", "\n").replace("\r", "\n")
        if not name or not body.strip():
            changed = True
            continue
        if len(body) > MAX_DESCRIPTION_TEMPLATE_CHARS:
            body = body[:MAX_DESCRIPTION_TEMPLATE_CHARS]
            changed = True
        pid = str(item.get("id") or "").strip()
        if not pid or pid in seen_ids:
            pid = _slugify_id(name, seen_ids)
            changed = True
        seen_ids.add(pid)
        profiles.append({"id": pid, "name": name, "body": body})

    if not profiles:
        return _make_default_store(), True

    default_id = str(raw_data.get("default_template_id") or "").strip()
    if default_id not in seen_ids:
        default_id = profiles[0]["id"]
        changed = True

    return {"default_template_id": default_id, "profiles": profiles}, changed


def _persist_store(store: dict[str, Any]) -> None:
    save_setting(DESCRIPTION_PROFILES_SETTING_KEY, json.dumps(store, ensure_ascii=False))


def load_description_profiles(*, ensure_persisted: bool = False) -> dict[str, Any]:
    """Carrega os perfis de descrição da tabela `settings`, inicializando o padrão se ausente."""
    raw_str = get_setting(DESCRIPTION_PROFILES_SETTING_KEY, "")
    if not raw_str:
        store = _make_default_store()
        if ensure_persisted:
            _persist_store(store)
        return store

    try:
        parsed = json.loads(raw_str)
    except (ValueError, TypeError):
        store = _make_default_store()
        if ensure_persisted:
            _persist_store(store)
        return store

    store, changed = _normalize_store(parsed)
    if changed and ensure_persisted:
        _persist_store(store)
    return store


def get_default_description_template_body() -> str:
    """Retorna o corpo do perfil marcado como padrão."""
    store = load_description_profiles(ensure_persisted=False)
    default_id = store["default_template_id"]
    for prof in store["profiles"]:
        if prof["id"] == default_id:
            return prof["body"]
    return store["profiles"][0]["body"]


def get_description_profile(template_id: str | None = None) -> dict[str, str] | None:
    """Busca um perfil por ID (ou retorna o perfil padrão quando `template_id` é None)."""
    store = load_description_profiles(ensure_persisted=False)
    target_id = store["default_template_id"] if not template_id else str(template_id).strip()
    for prof in store["profiles"]:
        if prof["id"] == target_id:
            return dict(prof)
    return None


def _validate_name_and_body(name: str, body: str) -> tuple[str, str]:
    clean_name = " ".join(str(name or "").strip().split())
    if not clean_name:
        raise ValueError("Informe um nome para o modelo de descrição.")
    if len(clean_name) > MAX_PROFILE_NAME_CHARS:
        raise ValueError(f"O nome do modelo deve ter no máximo {MAX_PROFILE_NAME_CHARS} caracteres.")

    clean_body = str(body or "").replace("\r\n", "\n").replace("\r", "\n")
    if not clean_body.strip():
        raise ValueError("O texto do modelo de descrição não pode ficar vazio.")
    if len(clean_body) > MAX_DESCRIPTION_TEMPLATE_CHARS:
        raise ValueError(
            f"O texto do modelo excede o limite de {MAX_DESCRIPTION_TEMPLATE_CHARS:,} caracteres.".replace(",", ".")
        )
    return clean_name, clean_body


def _build_warnings(body: str) -> tuple[list[str], list[str]]:
    unknown = find_unknown_description_placeholders(body)
    warnings: list[str] = []
    if unknown:
        joined = ", ".join(unknown)
        warnings.append(f"Marcadores desconhecidos encontrados ({joined}): eles serão removidos ao gerar a descrição.")
    return unknown, warnings


def create_description_profile(name: str, body: str, set_as_default: bool = False) -> dict[str, Any]:
    """Cria um novo perfil de descrição e salva em `settings`."""
    store = load_description_profiles(ensure_persisted=False)
    if len(store["profiles"]) >= MAX_DESCRIPTION_PROFILES:
        raise ValueError(f"Limite máximo de {MAX_DESCRIPTION_PROFILES} modelos atingido.")

    clean_name, clean_body = _validate_name_and_body(name, body)
    existing_ids = {p["id"] for p in store["profiles"]}
    new_id = _slugify_id(clean_name, existing_ids)
    profile = {"id": new_id, "name": clean_name, "body": clean_body}
    store["profiles"].append(profile)
    if set_as_default:
        store["default_template_id"] = new_id

    _persist_store(store)
    unknown, warnings = _build_warnings(clean_body)
    return {
        "profile": profile,
        "store": store,
        "unknown_placeholders": unknown,
        "warnings": warnings,
    }


def update_description_profile(
    template_id: str,
    *,
    name: str | None = None,
    body: str | None = None,
    set_as_default: bool | None = None,
) -> dict[str, Any]:
    """Atualiza nome, corpo e/ou status padrão de um perfil existente."""
    store = load_description_profiles(ensure_persisted=False)
    tid = str(template_id or "").strip()
    target: dict[str, str] | None = None
    for prof in store["profiles"]:
        if prof["id"] == tid:
            target = prof
            break

    if target is None:
        raise KeyError("Modelo de descrição não encontrado.")

    next_name = target["name"] if name is None else name
    next_body = target["body"] if body is None else body
    clean_name, clean_body = _validate_name_and_body(next_name, next_body)
    target["name"] = clean_name
    target["body"] = clean_body

    if set_as_default:
        store["default_template_id"] = target["id"]

    _persist_store(store)
    unknown, warnings = _build_warnings(clean_body)
    return {
        "profile": dict(target),
        "store": store,
        "unknown_placeholders": unknown,
        "warnings": warnings,
    }


def delete_description_profile(template_id: str) -> dict[str, Any]:
    """Remove um perfil de descrição, impedindo excluir o último restante."""
    store = load_description_profiles(ensure_persisted=False)
    tid = str(template_id or "").strip()
    remaining = [p for p in store["profiles"] if p["id"] != tid]
    if len(remaining) == len(store["profiles"]):
        raise KeyError("Modelo de descrição não encontrado.")
    if not remaining:
        raise ValueError("Não é possível excluir o último modelo restante.")

    store["profiles"] = remaining
    if store["default_template_id"] == tid:
        store["default_template_id"] = remaining[0]["id"]

    _persist_store(store)
    return {"store": store}
