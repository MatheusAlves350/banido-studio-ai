"""
Conferir e ajustar o OBS pela interface, com edição antes de aplicar (item E5 do roadmap).

Esta é uma camada por cima do `obs_fixer.py`, que continua exatamente como está. Ela:
1. LÊ o arquivo de cenas do OBS (somente leitura) e descreve cada fonte de áudio em linguagem simples;
2. monta um PLANO a partir do que a pessoa escolheu (layout de faixas, função de cada fonte, filtros de voz);
3. mostra o que mudaria (diferença entre o estado atual e o plano), sem tocar em nada;
4. só grava quando a pessoa confirma: faz cópia de segurança antes, recusa se o OBS estiver aberto ou se o arquivo
   mudou desde que a tela foi aberta, e oferece "Desfazer" com o último backup.

O plano padrão (layout de 6 faixas, funções detectadas pelo nome, filtros ligados) é o mesmo que o
`obs_fixer.apply_obs_audio_routing()` aplicaria; um teste compara os dois para o roteamento não divergir.
O obs_fixer não aceita parâmetros, por isso a gravação com valores escolhidos é feita aqui, reaproveitando as
funções auxiliares dele (filtros, verificação do OBS aberto, pastas de backup).

Não usa o WebSocket do OBS: lê o arquivo salvo. O OBS grava esse arquivo ao fechar; para ver o estado mais
recente, feche o OBS antes de abrir a tela.
"""

import configparser
import glob
import hashlib
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from app import obs_fixer
from app.windows_probe import is_any_process_running

_OBS_PROCESS_NAMES = ("obs64.exe", "obs32.exe")


def _is_obs_running() -> bool:
    """Verifica via API Win32 Toolhelp32 se o OBS Studio está aberto."""
    return is_any_process_running(_OBS_PROCESS_NAMES)


# Funções que cada fonte de áudio pode ter.
ROLE_MIC, ROLE_DISCORD, ROLE_GAME, ROLE_DESKTOP, ROLE_SOUNDPAD, ROLE_KEEP = (
    "mic",
    "discord",
    "game",
    "desktop",
    "soundpad",
    "keep",
)
ROLES = [
    {"id": ROLE_MIC, "label": "Meu microfone"},
    {"id": ROLE_DISCORD, "label": "Discord (voz dos amigos)"},
    {"id": ROLE_GAME, "label": "Som do jogo"},
    {"id": ROLE_DESKTOP, "label": "Navegador e outros sons do PC"},
    {"id": ROLE_SOUNDPAD, "label": "Soundpad"},
    {"id": ROLE_KEEP, "label": "Não mexer nesta fonte"},
]
ROLE_LABELS = {r["id"]: r["label"] for r in ROLES}

# Faixas (1 a 6) por função em cada layout. A faixa 1 é sempre o mix geral.
LAYOUTS = [
    {
        "id": "6",
        "label": "6 faixas (recomendado)",
        "help": "Mix, seu microfone, Discord, jogo, navegador e Soundpad ficam em faixas separadas. É o que dá a melhor transcrição e o melhor reconhecimento de vozes.",
    },
    {
        "id": "2",
        "label": "2 faixas",
        "help": "Mix geral e seu microfone. Os amigos do Discord ficam só no mix: dá para transcrever, mas fica mais difícil separar quem falou.",
    },
    {
        "id": "1",
        "label": "1 faixa",
        "help": "Só o mix geral. É o mais simples, porém a separação de vozes perde qualidade.",
    },
]
_TRACKS = {
    "6": {ROLE_MIC: [1, 2], ROLE_DISCORD: [1, 3], ROLE_GAME: [1, 4], ROLE_DESKTOP: [1, 5], ROLE_SOUNDPAD: [1, 6]},
    "2": {ROLE_MIC: [1, 2], ROLE_DISCORD: [1], ROLE_GAME: [1], ROLE_DESKTOP: [1], ROLE_SOUNDPAD: [1]},
    "1": {ROLE_MIC: [1], ROLE_DISCORD: [1], ROLE_GAME: [1], ROLE_DESKTOP: [1], ROLE_SOUNDPAD: [1]},
}

_AUDIO_ID_PREFIXES = ("wasapi_",)
_AUDIO_IDS = ("browser_source", "ffmpeg_source", "vlc_source")
_GLOBAL_LABELS = {"AuxAudioDevice1": "Microfone (Mic/Aux)", "DesktopAudioDevice1": "Áudio do desktop"}
_SIMPLE_MODE_WARNING = (
    "O perfil ativo do OBS está no Modo Simples de saída. As faixas de gravação do Modo Avançado "
    "serão preparadas sem mexer no codificador de vídeo, mas só entram em vigor depois que você "
    "abrir o OBS, ir em Configurações > Saída e mudar o Modo de Saída para Avançado."
)


# ---------------------------------------------------------------- utilidades


def tracks_from_mask(mask: Any) -> list[int]:
    try:
        m = int(mask)
    except (TypeError, ValueError):
        return []
    return [i + 1 for i in range(6) if m & (1 << i)]


def mask_from_tracks(tracks: list[int]) -> int:
    return sum(1 << (t - 1) for t in tracks)


def layout_rec_tracks(layout: str) -> list[int]:
    """Retorna todas as faixas (1..6) exigidas pelo layout escolhido."""
    return sorted({t for tracks in _TRACKS[layout].values() for t in tracks})


def layout_rec_tracks_mask(layout: str) -> int:
    """Retorna o bitmask alvo de RecTracks/FFAudioMixes para o layout escolhido."""
    return mask_from_tracks(layout_rec_tracks(layout))


def tracks_text(tracks: list[int]) -> str:
    if not tracks:
        return "nenhuma"
    nomes = [str(t) for t in tracks]
    if len(nomes) == 1:
        return f"faixa {nomes[0]}"
    return "faixas " + ", ".join(nomes[:-1]) + " e " + nomes[-1]


def file_hash(path: Path) -> str:
    return hashlib.sha1(path.read_bytes()).hexdigest()


def combined_hash(scene: Path, profile_ini: Path | None = None) -> str:
    """Combina o hash do JSON da cena com o do basic.ini para detectar alterações externas em qualquer um."""
    if profile_ini is None or not profile_ini.is_file():
        return file_hash(scene)
    h = hashlib.sha1()
    h.update(scene.read_bytes())
    h.update(b"\0")
    h.update(profile_ini.read_bytes())
    return h.hexdigest()


def update_ini_key(text: str, section: str, key: str, value: str) -> str:
    """Atualiza ou insere `key=value` em `[section]` preservando comentários, BOM, CRLF e demais seções."""
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    body = text[len(bom) :]
    eol = "\r\n" if "\r\n" in body else "\n"
    lines = body.splitlines(keepends=True)

    target_section = section.strip().lower()
    target_key = key.strip().lower()
    in_section = False
    section_found = False
    section_insert_idx = len(lines)
    replaced = False

    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            sec_name = stripped[1:-1].strip().lower()
            if sec_name == target_section:
                in_section = True
                section_found = True
                section_insert_idx = i + 1
            else:
                if in_section:
                    in_section = False
            continue

        if in_section and stripped and not stripped.startswith((";", "#")):
            section_insert_idx = i + 1
            if "=" in line:
                line_no_eol = line.rstrip("\r\n")
                line_eol = line[len(line_no_eol) :]
                k_part, _, _ = line_no_eol.partition("=")
                if k_part.strip().lower() == target_key:
                    lines[i] = f"{k_part}={value}{line_eol}"
                    replaced = True
                    break

    if not replaced:
        if section_found:
            if section_insert_idx > 0 and not lines[section_insert_idx - 1].endswith(("\n", "\r")):
                lines[section_insert_idx - 1] += eol
            lines.insert(section_insert_idx, f"{key}={value}{eol}")
        else:
            if lines and not lines[-1].endswith(("\n", "\r")):
                lines[-1] += eol
            if lines and lines[-1].strip():
                lines.append(eol)
            lines.append(f"[{section}]{eol}")
            lines.append(f"{key}={value}{eol}")

    return bom + "".join(lines)


def detect_role(key: str, name: str, source: dict | None = None) -> str:
    """Mesmas regras do obs_fixer: pelo nome da fonte."""
    if key == "AuxAudioDevice1":
        return ROLE_MIC
    if key == "DesktopAudioDevice1":
        return ROLE_DESKTOP
    low = (name or "").lower()
    sid = (source or {}).get("id")
    if low == "discord" or ("discord" in low and sid == "wasapi_process_output_capture"):
        return ROLE_DISCORD
    if any(k in low for k in ["jogo", "game", "overwatch", "forza", "captura de áudio de aplicativo"]):
        return ROLE_GAME
    if "soundpad" in low:
        return ROLE_SOUNDPAD
    if any(k in low for k in ["janela", "navegador", "browser", "monitor"]) and (source or {}).get("mixers", 0) != 0:
        return ROLE_DESKTOP
    return ROLE_KEEP


def _is_audio_source(src: dict) -> bool:
    sid = str(src.get("id", ""))
    return sid.startswith(_AUDIO_ID_PREFIXES) or sid in _AUDIO_IDS


# ---------------------------------------------------------------- leitura


def list_audio_sources(data: dict[str, Any]) -> list[dict[str, Any]]:
    """Fontes de áudio do arquivo de cenas, com a função detectada e as faixas atuais."""
    out: list[dict[str, Any]] = []
    for key in sorted(k for k in data if k.startswith(("AuxAudioDevice", "DesktopAudioDevice"))):
        src = data[key]
        if not isinstance(src, dict):
            continue
        name = src.get("name") or _GLOBAL_LABELS.get(key, key)
        out.append(
            {
                "key": key,
                "name": name,
                "kind": "global",
                "role": detect_role(key, name, src),
                "tracks_now": tracks_from_mask(src.get("mixers", 0)),
                "filters": [f.get("name", "") for f in (src.get("filters") or []) if isinstance(f, dict)],
            }
        )
    for i, src in enumerate(data.get("sources", []) or []):
        if not isinstance(src, dict):
            continue
        name = src.get("name", "")
        role = detect_role(f"s{i}", name, src)
        if not (_is_audio_source(src) or role != ROLE_KEEP):
            continue
        out.append(
            {
                "key": f"s{i}",
                "name": name,
                "kind": "source",
                "role": role,
                "tracks_now": tracks_from_mask(src.get("mixers", 0)),
                "filters": [f.get("name", "") for f in (src.get("filters") or []) if isinstance(f, dict)],
            }
        )
    return out


def _target(data: dict[str, Any], key: str) -> dict | None:
    if key.startswith("s") and key[1:].isdigit():
        idx = int(key[1:])
        srcs = data.get("sources", []) or []
        return srcs[idx] if idx < len(srcs) and isinstance(srcs[idx], dict) else None
    val = data.get(key)
    return val if isinstance(val, dict) else None


def _filters_for(role: str) -> list[dict]:
    """Filtros que o obs_fixer acrescenta (mesmos valores)."""
    mk = obs_fixer._make_obs_filter
    if role == ROLE_MIC:
        return [
            mk(
                "Compressor (Voz)",
                "compressor_filter",
                {
                    "ratio": 3.0,
                    "threshold": -22.0,
                    "attack_time": 6,
                    "release_time": 80,
                    "output_gain": 6.0,
                    "sidechain_source": "none",
                },
            ),
            mk("Limitador (Segurança)", "limiter_filter", {"threshold": -1.5, "release_time": 60}),
        ]
    if role == ROLE_DISCORD:
        return [
            mk("Ganho (Discord)", "gain_filter", {"db": 20.0}),
            mk(
                "Compressor (Discord)",
                "compressor_filter",
                {
                    "ratio": 4.0,
                    "threshold": -24.0,
                    "attack_time": 6,
                    "release_time": 80,
                    "output_gain": 12.0,
                    "sidechain_source": "none",
                },
            ),
            mk("Limitador (Segurança)", "limiter_filter", {"threshold": -1.5, "release_time": 60}),
        ]
    return []


# ---------------------------------------------------------------- plano e diferença


def normalize_choice(layout: Any, roles: dict[str, str] | None) -> tuple:
    layout = str(layout or "6")
    if layout not in _TRACKS:
        raise ValueError("Escolha 6, 2 ou 1 faixa.")
    roles = dict(roles or {})
    for key, role in roles.items():
        if role not in ROLE_LABELS:
            raise ValueError(f"Função desconhecida para a fonte {key}.")
    return layout, roles


def build_plan(
    data: dict[str, Any], layout: Any = "6", roles: dict[str, str] | None = None, add_filters: bool = True
) -> list[dict[str, Any]]:
    """Calcula o que mudaria em cada fonte, sem alterar `data`."""
    layout, roles = normalize_choice(layout, roles)
    plan: list[dict[str, Any]] = []
    for s in list_audio_sources(data):
        role = roles.get(s["key"], s["role"])
        src = _target(data, s["key"])
        if role == ROLE_KEEP or src is None:
            continue
        new_tracks = _TRACKS[layout][role]
        changes: list[str] = []
        if s["tracks_now"] != new_tracks:
            changes.append(f"vai de {tracks_text(s['tracks_now'])} para {tracks_text(new_tracks)}")
        reset_volume = role in (ROLE_MIC, ROLE_DISCORD) and src.get("volume", 1.0) != 1.0
        if reset_volume:
            changes.append(f"o volume volta de {round(float(src.get('volume', 1.0)) * 100)}% para 100%")
        novos = []
        if add_filters:
            have = {str(f.get("name", "")).strip().lower() for f in (src.get("filters") or []) if isinstance(f, dict)}
            novos = [f for f in _filters_for(role) if f["name"].strip().lower() not in have]
            for f in novos:
                changes.append(f"ganha o filtro “{f['name']}”")
        plan.append(
            {
                "key": s["key"],
                "name": s["name"],
                "role": role,
                "role_label": ROLE_LABELS[role],
                "tracks_now": s["tracks_now"],
                "tracks_new": new_tracks,
                "reset_volume": reset_volume,
                "new_filters": [f["name"] for f in novos],
                "changes": changes,
            }
        )
    return plan


def diff_lines(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {"key": p["key"], "name": p["name"], "role_label": p["role_label"], "changes": p["changes"]}
        for p in plan
        if p["changes"]
    ]


# ---------------------------------------------------------------- arquivo de cenas e perfil


def _scene_file() -> Path | None:
    path = obs_fixer.get_active_scene_file()
    return path if path and path.exists() else None


def _profile_file() -> tuple[str | None, Path | None]:
    name, path = obs_fixer.get_active_profile_info()
    if path and path.is_file():
        return name, path
    return None, None


def _parse_int(value: str, default: int) -> int:
    try:
        return int(value.strip())
    except (TypeError, ValueError, AttributeError):
        return default


def _read_profile_state(profile_ini: Path | None, profile_name: str | None, layout: str) -> dict[str, Any] | None:
    if profile_ini is None or not profile_ini.is_file():
        return None
    cfg = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        cfg.read(profile_ini, encoding="utf-8-sig")
    except Exception:
        return None
    output_mode = cfg.get("Output", "Mode", fallback="").strip()
    rec_type = cfg.get("AdvOut", "RecType", fallback="Standard").strip() or "Standard"
    tracks_key = "FFAudioMixes" if rec_type.lower() == "ffmpeg" else "RecTracks"
    rec_tracks_now = _parse_int(cfg.get("AdvOut", tracks_key, fallback="1"), 1)
    tracks_new = layout_rec_tracks(layout)
    rec_tracks_new = mask_from_tracks(tracks_new)
    tracks_now = tracks_from_mask(rec_tracks_now)
    simple_mode_warning = _SIMPLE_MODE_WARNING if output_mode.lower() == "simple" else None
    return {
        "name": profile_name or profile_ini.parent.name,
        "output_mode": output_mode or "Advanced",
        "rec_type": rec_type,
        "tracks_key": tracks_key,
        "rec_tracks_now": rec_tracks_now,
        "rec_tracks_new": rec_tracks_new,
        "tracks_now": tracks_now,
        "tracks_new": tracks_new,
        "changed": rec_tracks_now != rec_tracks_new,
        "simple_mode_warning": simple_mode_warning,
    }


def _profile_diff_lines(profile_state: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not profile_state or not profile_state["changed"]:
        return []
    label_name = f"Gravação do perfil ({profile_state['name']})" if profile_state.get("name") else "Gravação do perfil"
    return [
        {
            "key": "profile_rec_tracks",
            "name": label_name,
            "role_label": "Faixas gravadas no OBS",
            "changes": [
                f"vai de {tracks_text(profile_state['tracks_now'])} para {tracks_text(profile_state['tracks_new'])}"
            ],
        }
    ]


def _profile_payload(profile_state: dict[str, Any] | None) -> dict[str, Any]:
    if not profile_state:
        return {
            "profile_name": None,
            "profile": None,
            "rec_tracks_now": None,
            "rec_tracks_new": None,
            "simple_mode_warning": None,
        }
    return {
        "profile_name": profile_state["name"],
        "profile": {
            "name": profile_state["name"],
            "output_mode": profile_state["output_mode"],
            "rec_type": profile_state["rec_type"],
            "tracks_key": profile_state["tracks_key"],
            "rec_tracks_now": profile_state["rec_tracks_now"],
            "rec_tracks_new": profile_state["rec_tracks_new"],
            "tracks_now": profile_state["tracks_now"],
            "tracks_new": profile_state["tracks_new"],
            "simple_mode_warning": profile_state["simple_mode_warning"],
        },
        "rec_tracks_now": profile_state["rec_tracks_now"],
        "rec_tracks_new": profile_state["rec_tracks_new"],
        "simple_mode_warning": profile_state["simple_mode_warning"],
    }


def infer_current_layout(data: dict[str, Any], profile_ini: Path | None = None) -> str:
    """Identifica se a cena e o perfil ativos já seguem o layout '1', '2' ou '6'. Padrão '6' se misto ou cru."""
    managed = [s for s in list_audio_sources(data) if s["role"] != ROLE_KEEP]
    if not managed:
        return "6"
    profile_state = _read_profile_state(profile_ini, None, "6")
    rec_tracks_now = profile_state["rec_tracks_now"] if profile_state else None
    for layout in ("6", "2", "1"):
        if rec_tracks_now is not None and rec_tracks_now != layout_rec_tracks_mask(layout):
            continue
        if all(s["tracks_now"] == _TRACKS[layout][s["role"]] for s in managed):
            return layout
    return "6"


def read_state() -> dict[str, Any]:
    scene = _scene_file()
    base = {
        "layouts": LAYOUTS,
        "roles": ROLES,
        "obs_running": _is_obs_running(),
        "can_undo": bool(_last_backup(scene)) if scene else False,
    }
    if not scene:
        return {
            **base,
            "found": False,
            "message": "Não achei nenhuma configuração do OBS neste computador. Abra o OBS uma vez, feche e tente de novo.",
        }
    data = json.loads(scene.read_text(encoding="utf-8-sig"))
    profile_name, profile_ini = _profile_file()
    default_layout = infer_current_layout(data, profile_ini)
    plan = build_plan(data, default_layout, None, True)
    profile_state = _read_profile_state(profile_ini, profile_name, default_layout)
    diff = diff_lines(plan) + _profile_diff_lines(profile_state)
    return {
        **base,
        "found": True,
        "scene_name": scene.name,
        "base_hash": combined_hash(scene, profile_ini),
        "sources": list_audio_sources(data),
        "default_layout": default_layout,
        "diff": diff,
        **_profile_payload(profile_state),
    }


def preview(layout: Any, roles: dict[str, str] | None, add_filters: bool) -> dict[str, Any]:
    scene = _scene_file()
    if not scene:
        raise FileNotFoundError("Nenhuma configuração do OBS encontrada.")
    norm_layout, norm_roles = normalize_choice(layout, roles)
    data = json.loads(scene.read_text(encoding="utf-8-sig"))
    plan = build_plan(data, norm_layout, norm_roles, add_filters)
    profile_name, profile_ini = _profile_file()
    profile_state = _read_profile_state(profile_ini, profile_name, norm_layout)
    diff = diff_lines(plan) + _profile_diff_lines(profile_state)
    return {
        "plan": plan,
        "diff": diff,
        "base_hash": combined_hash(scene, profile_ini),
        "obs_running": obs_fixer._is_obs_running(),
        **_profile_payload(profile_state),
    }


def _profile_backup_path(scene_backup: Path) -> Path:
    return scene_backup.with_name(f"{scene_backup.stem}.basic.ini")


def _backups(scene: Path) -> list[Path]:
    if not obs_fixer.OBS_BACKUP_DIR.exists():
        return []
    prefix = f"{scene.stem}_"
    pattern = f"{glob.escape(scene.stem)}_*.json"
    return sorted(
        p
        for p in obs_fixer.OBS_BACKUP_DIR.glob(pattern)
        if p.name.startswith(prefix) and not p.stem.endswith("_desfeito")
    )


def _last_backup(scene: Path | None) -> Path | None:
    if not scene:
        return None
    found = _backups(scene)
    return found[-1] if found else None


def _restore_file_best_effort(target: Path, backup_file: Path) -> None:
    try:
        obs_fixer.atomic_write_bytes(target, backup_file.read_bytes())
    except OSError:
        try:
            shutil.copy2(backup_file, target)
        except OSError:
            pass


class ObsPanelError(Exception):
    """Erro com mensagem pronta para a tela e o código HTTP sugerido."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def apply(
    layout: Any, roles: dict[str, str] | None, add_filters: bool, base_hash: str, confirm: bool
) -> dict[str, Any]:
    """Grava o plano no arquivo de cenas e no basic.ini do perfil ativo. Nada é gravado sem confirm=True."""
    if not confirm:
        raise ObsPanelError("Confirme para aplicar. Nada foi alterado.")
    if _is_obs_running():
        raise ObsPanelError(
            "O OBS está aberto. Feche o OBS e tente de novo: se ele estiver aberto, "
            "as suas alterações são desfeitas quando ele fecha.",
            409,
        )
    scene = _scene_file()
    if not scene:
        raise ObsPanelError("Não achei nenhuma configuração do OBS neste computador.", 404)
    profile_name, profile_ini = _profile_file()
    if base_hash and combined_hash(scene, profile_ini) != base_hash:
        raise ObsPanelError(
            "A configuração do OBS mudou desde que você abriu esta tela. "
            "Feche a tela, abra de novo e confira o que mudou.",
            409,
        )

    norm_layout, norm_roles = normalize_choice(layout, roles)
    data = json.loads(scene.read_text(encoding="utf-8-sig"))
    plan = build_plan(data, norm_layout, norm_roles, add_filters)
    profile_state = _read_profile_state(profile_ini, profile_name, norm_layout)
    scene_changed = any(p["changes"] for p in plan)
    profile_changed = bool(profile_state and profile_state["changed"])
    if not scene_changed and not profile_changed:
        return {"success": True, "changed": False, "message": "Nada a alterar: o OBS já está assim."}

    if scene_changed:
        for item in plan:
            if not item["changes"]:
                continue
            src = _target(data, item["key"])
            if src is None:
                continue
            src["mixers"] = mask_from_tracks(item["tracks_new"])
            if item["reset_volume"]:
                src["volume"] = 1.0
            if item["new_filters"]:
                wanted = [f for f in _filters_for(item["role"]) if f["name"] in item["new_filters"]]
                existing_filters = src.get("filters")
                src["filters"] = obs_fixer._merge_obs_filters(
                    existing_filters if isinstance(existing_filters, list) else [],
                    wanted,
                )

    new_ini_text: str | None = None
    if profile_changed and profile_ini and profile_state:
        new_ini_text = update_ini_key(
            profile_ini.read_bytes().decode("utf-8"),
            "AdvOut",
            profile_state["tracks_key"],
            str(profile_state["rec_tracks_new"]),
        )

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = obs_fixer.OBS_BACKUP_DIR / f"{scene.stem}_{ts}.json"
    profile_backup = _profile_backup_path(backup) if profile_ini else None
    scene_written = False

    try:
        obs_fixer.OBS_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(scene, backup)
        if profile_ini and profile_backup:
            shutil.copy2(profile_ini, profile_backup)
        if scene_changed:
            obs_fixer.atomic_write_text(scene, json.dumps(data, indent=4, ensure_ascii=False))
            scene_written = True
    except PermissionError:
        raise ObsPanelError(
            "Não foi possível gravar a configuração do OBS porque o arquivo está bloqueado por outro programa. "
            "Feche o OBS Studio e outros programas que possam estar travando o arquivo e tente novamente.",
            409,
        )

    if profile_changed and profile_ini and new_ini_text is not None:
        try:
            obs_fixer.atomic_write_text(profile_ini, new_ini_text)
        except (PermissionError, OSError):
            if scene_written:
                _restore_file_best_effort(scene, backup)
            raise ObsPanelError(
                "Não foi possível gravar as faixas de gravação do perfil do OBS porque o arquivo está "
                "bloqueado ou houve erro ao salvar no disco. A cena anterior foi mantida intacta. "
                "Feche o OBS Studio e tente novamente.",
                409,
            )

    total_changes = len([p for p in plan if p["changes"]]) + (1 if profile_changed else 0)
    res: dict[str, Any] = {
        "success": True,
        "changed": True,
        "scene": scene.name,
        "backup": backup.name,
        "changes": total_changes,
        "message": "Pronto. A cópia de segurança foi guardada e dá para desfazer.",
    }
    if profile_backup and profile_backup.is_file():
        res["profile_backup"] = profile_backup.name
    if profile_state and profile_state["simple_mode_warning"]:
        res["simple_mode_warning"] = profile_state["simple_mode_warning"]
    return res


def undo(confirm: bool) -> dict[str, Any]:
    """Restaura a última cópia de segurança (cena e basic.ini conjunto, se existir)."""
    if not confirm:
        raise ObsPanelError("Confirme para desfazer. Nada foi alterado.")
    if _is_obs_running():
        raise ObsPanelError("O OBS está aberto. Feche o OBS e tente de novo.", 409)
    scene = _scene_file()
    if not scene:
        raise ObsPanelError("Não achei nenhuma configuração do OBS neste computador.", 404)
    last = _last_backup(scene)
    if not last:
        raise ObsPanelError("Não há cópia de segurança para restaurar.", 404)

    _profile_name, profile_ini = _profile_file()
    last_profile_backup = _profile_backup_path(last)
    restore_profile = bool(profile_ini and last_profile_backup.is_file())
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    scene_snapshot = obs_fixer.OBS_BACKUP_DIR / f"{scene.stem}_{ts}_desfeito.json"
    profile_snapshot = _profile_backup_path(scene_snapshot)

    try:
        obs_fixer.OBS_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        shutil.copy2(scene, scene_snapshot)
        if restore_profile and profile_ini:
            shutil.copy2(profile_ini, profile_snapshot)
        obs_fixer.atomic_write_bytes(scene, last.read_bytes())
    except PermissionError:
        raise ObsPanelError(
            "Não foi possível restaurar a configuração do OBS porque o arquivo está bloqueado por outro programa. "
            "Feche o OBS Studio e outros programas que possam estar travando o arquivo e tente novamente.",
            409,
        )

    if restore_profile and profile_ini:
        try:
            obs_fixer.atomic_write_bytes(profile_ini, last_profile_backup.read_bytes())
        except (PermissionError, OSError):
            _restore_file_best_effort(scene, scene_snapshot)
            raise ObsPanelError(
                "Não foi possível restaurar o perfil do OBS porque o arquivo está bloqueado ou houve erro "
                "ao salvar no disco. A configuração atual foi mantida intacta. Feche o OBS Studio e tente novamente.",
                409,
            )

    return {"success": True, "restored": last.name, "message": "A configuração anterior do OBS foi restaurada."}
