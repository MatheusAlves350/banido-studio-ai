import configparser
import json
import os
import shutil
import tempfile
import uuid
from datetime import datetime
from pathlib import Path
from app.config import BASE_DIR
from app.win_fs import safe_replace_windows, safe_unlink_windows
from app.win_subproc import run_silent


def _resolve_portable_obs_dir(candidate: Path) -> Path:
    """Resolve uma pasta de configuração do OBS, aceitando também raiz portátil com config/obs-studio."""
    if (
        (candidate / "basic" / "scenes").is_dir()
        or (candidate / "user.ini").is_file()
        or (candidate / "global.ini").is_file()
    ):
        return candidate
    portable = candidate / "config" / "obs-studio"
    if portable.is_dir():
        return portable
    return candidate


def _resolve_obs_config_dir() -> Path:
    env_dir = (os.environ.get("BANIDO_OBS_CONFIG_DIR") or "").strip()
    if env_dir:
        return _resolve_portable_obs_dir(Path(env_dir).expanduser())

    base = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    default_dir = base / "obs-studio"
    if (
        (default_dir / "basic" / "scenes").is_dir()
        or (default_dir / "user.ini").is_file()
        or (default_dir / "global.ini").is_file()
    ):
        return default_dir

    # Fallback para instalação portátil do OBS presente no PATH (ex.: <obs_root>/bin/64bit/obs64.exe)
    for exe_name in ("obs64", "obs32", "obs"):
        found = shutil.which(exe_name)
        if not found:
            continue
        resolved = Path(found).resolve()
        for parent in resolved.parents[:3]:
            portable = parent / "config" / "obs-studio"
            if portable.is_dir():
                return portable

    return default_dir


OBS_BASE_DIR = _resolve_obs_config_dir()
OBS_SCENES_DIR = OBS_BASE_DIR / "basic" / "scenes"
OBS_PROFILES_DIR = OBS_BASE_DIR / "basic" / "profiles"
OBS_USER_INI = OBS_BASE_DIR / "user.ini"
OBS_GLOBAL_INI = OBS_BASE_DIR / "global.ini"
OBS_BACKUP_DIR = BASE_DIR / "obs_backups"
_INITIAL_OBS_SCENES_DIR = OBS_SCENES_DIR
_INITIAL_OBS_PROFILES_DIR = OBS_PROFILES_DIR
_INITIAL_OBS_USER_INI = OBS_USER_INI
_INITIAL_OBS_GLOBAL_INI = OBS_GLOBAL_INI


def _effective_obs_layout_paths() -> tuple[Path, Path, Path, Path]:
    """Retorna (user_ini, global_ini, scenes_dir, profiles_dir) respeitando overrides e BANIDO_OBS_CONFIG_DIR."""
    has_override = (
        OBS_SCENES_DIR != _INITIAL_OBS_SCENES_DIR
        or OBS_PROFILES_DIR != _INITIAL_OBS_PROFILES_DIR
        or OBS_USER_INI != _INITIAL_OBS_USER_INI
        or OBS_GLOBAL_INI != _INITIAL_OBS_GLOBAL_INI
    )
    if has_override:
        user_ini = OBS_USER_INI
        global_ini = OBS_GLOBAL_INI if OBS_GLOBAL_INI != _INITIAL_OBS_GLOBAL_INI else user_ini.parent / "global.ini"
        scenes_dir = OBS_SCENES_DIR
        if OBS_PROFILES_DIR != _INITIAL_OBS_PROFILES_DIR:
            profiles_dir = OBS_PROFILES_DIR
        elif (scenes_dir.parent / "profiles").is_dir():
            profiles_dir = scenes_dir.parent / "profiles"
        elif (user_ini.parent / "basic" / "profiles").is_dir():
            profiles_dir = user_ini.parent / "basic" / "profiles"
        else:
            profiles_dir = scenes_dir.parent / "profiles"
        return user_ini, global_ini, scenes_dir, profiles_dir
    if (os.environ.get("BANIDO_OBS_CONFIG_DIR") or "").strip():
        base = _resolve_obs_config_dir()
        return (
            base / "user.ini",
            base / "global.ini",
            base / "basic" / "scenes",
            base / "basic" / "profiles",
        )
    return OBS_USER_INI, OBS_GLOBAL_INI, OBS_SCENES_DIR, OBS_PROFILES_DIR


def _effective_obs_paths() -> tuple[Path, Path]:
    """Retorna (user_ini, scenes_dir) respeitando overrides de módulo e BANIDO_OBS_CONFIG_DIR."""
    user_ini, _global_ini, scenes_dir, _profiles_dir = _effective_obs_layout_paths()
    return user_ini, scenes_dir


def _read_obs_basic_setting(key: str) -> str:
    """Lê uma chave da seção [Basic] tentando user.ini primeiro e global.ini como fallback."""
    user_ini, global_ini, _scenes_dir, _profiles_dir = _effective_obs_layout_paths()
    candidates = [user_ini]
    if global_ini != user_ini:
        candidates.append(global_ini)
    for ini_path in candidates:
        if not ini_path.is_file():
            continue
        cfg = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            cfg.read(ini_path, encoding="utf-8-sig")
            val = cfg.get("Basic", key, fallback="").strip()
            if val:
                return val
        except Exception:
            continue
    return ""


def atomic_write_bytes(target: Path, content: bytes) -> None:
    """Grava bytes em arquivo temporário na pasta do destino e substitui atomicamente com safe_replace_windows."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    closed = False
    try:
        with os.fdopen(fd, "wb") as f:
            closed = True
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        safe_replace_windows(tmp_path, target)
    except BaseException:
        if not closed:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            safe_unlink_windows(tmp_path, missing_ok=True)
        except OSError:
            pass
        raise


def atomic_write_text(target: Path, text: str, encoding: str = "utf-8") -> None:
    """Grava texto de forma atômica no arquivo de destino."""
    atomic_write_bytes(target, text.encode(encoding))


# Bitmasks padrão de 6 faixas do OBS Studio (bits 0..5 -> faixas 1..6)
MIXER_TRACK_1_2 = 1 | 2  # 3  (Mix Geral + Microfone)
MIXER_TRACK_1_3 = 1 | 4  # 5  (Mix Geral + Discord)
MIXER_TRACK_1_4 = 1 | 8  # 9  (Mix Geral + Jogo)
MIXER_TRACK_1_5 = 1 | 16  # 17 (Mix Geral + Desktop/Navegador)
MIXER_TRACK_1_6 = 1 | 32  # 33 (Mix Geral + Soundpad)


def _is_obs_running() -> bool:
    try:
        if os.name == "nt":
            res = run_silent(
                ["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            if "obs64.exe" in (res.stdout or "").lower():
                return True
            res32 = run_silent(
                ["tasklist", "/FI", "IMAGENAME eq obs32.exe", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            return "obs32.exe" in (res32.stdout or "").lower()
        return False
    except Exception:
        return False


def _make_obs_filter(name: str, fid: str, settings: dict) -> dict:
    return {
        "prev_ver": 503447554,
        "name": name,
        "uuid": str(uuid.uuid4()),
        "id": fid,
        "versioned_id": fid,
        "settings": settings,
        "mixers": 63,
        "sync": 0,
        "flags": 0,
        "volume": 1.0,
        "balance": 0.5,
        "enabled": True,
        "muted": False,
        "push-to-mute": False,
        "push-to-mute-delay": 0,
        "push-to-talk": False,
        "push-to-talk-delay": 0,
        "hotkeys": {},
        "deinterlace_mode": 0,
        "deinterlace_field_order": 0,
        "monitoring_type": 0,
        "private_settings": {},
    }


def _merge_obs_filters(existing_filters: list[dict], desired_filters: list[dict]) -> list[dict]:
    """Preserva filtros já configurados pelo usuário (ex: RNNoise, Noise Gate) e adiciona apenas os ausentes."""
    merged = list(existing_filters or [])
    existing_names = {str(f.get("name", "")).strip().lower() for f in merged if isinstance(f, dict)}
    for f in desired_filters:
        if str(f.get("name", "")).strip().lower() not in existing_names:
            merged.append(f)
    return merged


def get_active_scene_file() -> Path | None:
    _user_ini, _global_ini, scenes_dir, _profiles_dir = _effective_obs_layout_paths()
    sc_file = _read_obs_basic_setting("SceneCollectionFile")
    if sc_file:
        candidates = [sc_file]
        if not sc_file.lower().endswith(".json"):
            candidates.append(f"{sc_file}.json")
        for name in candidates:
            cand = scenes_dir / name
            if cand.is_file():
                return cand
    if not scenes_dir.exists():
        return None
    cands = sorted(scenes_dir.glob("Cenas_*.json")) or sorted(scenes_dir.glob("*.json"))
    return cands[0] if cands else None


def get_active_profile_info() -> tuple[str | None, Path | None]:
    """Resolve o perfil ativo do OBS retornando (nome_exibicao, caminho_basic_ini)."""
    _user_ini, _global_ini, _scenes_dir, profiles_dir = _effective_obs_layout_paths()
    if not profiles_dir.is_dir():
        return None, None
    profiles_root = profiles_dir.resolve()
    profile_dir = _read_obs_basic_setting("ProfileDir")
    profile_name = _read_obs_basic_setting("Profile")
    if profile_dir:
        try:
            cand = (profiles_dir / profile_dir / "basic.ini").resolve()
            if cand.is_relative_to(profiles_root) and cand.is_file():
                return profile_name or profile_dir, cand
        except OSError:
            pass
    cands = sorted(profiles_dir.glob("*/basic.ini"))
    if cands:
        cand = cands[0]
        return profile_name or cand.parent.name, cand
    return None, None


def get_active_profile_ini() -> Path | None:
    """Retorna o caminho de basic/profiles/<ProfileDir>/basic.ini do perfil ativo."""
    _name, path = get_active_profile_info()
    return path


def apply_obs_audio_routing():
    if _is_obs_running():
        return {
            "success": False,
            "message": "OBS Studio está aberto. Feche o OBS antes de aplicar o roteamento para evitar que suas alterações sejam sobrescritas ao sair.",
        }

    scene_file = get_active_scene_file()
    if not scene_file or not scene_file.exists():
        return {"success": False, "message": "Nenhum arquivo de cenas ativo do OBS encontrado."}

    try:
        OBS_BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_file = OBS_BACKUP_DIR / f"{scene_file.stem}_{ts}.json"
        shutil.copy2(scene_file, backup_file)

        with open(scene_file, "r", encoding="utf-8-sig") as f:
            data = json.load(f)
    except PermissionError:
        return {
            "success": False,
            "message": (
                "Não foi possível acessar o arquivo de cenas do OBS porque ele está bloqueado por outro programa. "
                "Feche o OBS Studio e outros programas que possam estar travando o arquivo e tente novamente."
            ),
        }

    modified = False

    # 1. Dispositivos globais
    if "AuxAudioDevice1" in data and isinstance(data["AuxAudioDevice1"], dict):
        mic = data["AuxAudioDevice1"]
        mic["mixers"] = MIXER_TRACK_1_2
        mic["volume"] = 1.0
        mic["filters"] = _merge_obs_filters(
            mic.get("filters"),
            [
                _make_obs_filter(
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
                _make_obs_filter("Limitador (Segurança)", "limiter_filter", {"threshold": -1.5, "release_time": 60}),
            ],
        )
        modified = True

    if "DesktopAudioDevice1" in data and isinstance(data["DesktopAudioDevice1"], dict):
        data["DesktopAudioDevice1"]["mixers"] = MIXER_TRACK_1_5
        modified = True

    # 2. Fontes individuais
    for source in data.get("sources", []):
        name = source.get("name", "")
        name_low = name.lower()

        if name_low == "discord" or ("discord" in name_low and source.get("id") == "wasapi_process_output_capture"):
            source["mixers"] = MIXER_TRACK_1_3
            source["volume"] = 1.0
            source["filters"] = _merge_obs_filters(
                source.get("filters"),
                [
                    _make_obs_filter("Ganho (Discord)", "gain_filter", {"db": 20.0}),
                    _make_obs_filter(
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
                    _make_obs_filter(
                        "Limitador (Segurança)", "limiter_filter", {"threshold": -1.5, "release_time": 60}
                    ),
                ],
            )
            modified = True
        elif any(k in name_low for k in ["jogo", "game", "overwatch", "forza", "captura de áudio de aplicativo"]):
            source["mixers"] = MIXER_TRACK_1_4
            modified = True
        elif "soundpad" in name_low:
            source["mixers"] = MIXER_TRACK_1_6
            modified = True
        elif any(k in name_low for k in ["janela", "navegador", "browser", "monitor"]):
            if source.get("mixers", 0) != 0:
                source["mixers"] = MIXER_TRACK_1_5
                modified = True

    if modified:
        try:
            atomic_write_text(scene_file, json.dumps(data, indent=4, ensure_ascii=False))
        except PermissionError:
            return {
                "success": False,
                "message": (
                    "Não foi possível salvar o arquivo de cenas do OBS porque ele está bloqueado por outro programa. "
                    "Feche o OBS Studio e outros programas que possam estar travando o arquivo e tente novamente."
                ),
            }
        return {"success": True, "scene": scene_file.name, "backup": str(backup_file)}

    return {"success": True, "scene": scene_file.name, "message": "Nenhuma alteração necessária."}


if __name__ == "__main__":
    print(apply_obs_audio_routing())
