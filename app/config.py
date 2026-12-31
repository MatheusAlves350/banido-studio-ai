import os
import re
import sys
import platform
import tempfile
from pathlib import Path
from typing import Any

from app import windows_probe
from app.system_memory import get_system_memory

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _parse_env_value(raw_val: str) -> str:
    val = raw_val.strip()
    if not val:
        return ""
    if val[0] in ('"', "'"):
        quote = val[0]
        end_idx = val.find(quote, 1)
        if end_idx != -1:
            trailing = val[end_idx + 1 :].strip()
            if not trailing or trailing.startswith("#"):
                return val[1:end_idx]
        if len(val) >= 2 and val[-1] == quote:
            return val[1:-1]
    if val.startswith("#"):
        return ""
    return re.sub(r"\s+#.*$", "", val).strip()


def _load_dotenv(env_path: Path) -> None:
    """Carrega variáveis de um arquivo .env local sem sobrescrever variáveis já definidas no ambiente."""
    if not env_path.is_file():
        return
    try:
        for raw_line in env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].strip()
            key, val = line.split("=", 1)
            key = key.strip()
            val = _parse_env_value(val)
            if key and key not in os.environ:
                os.environ[key] = val
    except Exception:
        pass


_load_dotenv(PROJECT_ROOT / ".env")


def _resolve_env_path(env_var: str, default_path: Path) -> Path:
    raw = (os.getenv(env_var) or "").strip()
    if not raw:
        return default_path.resolve()
    p = Path(raw).expanduser()
    if not p.is_absolute():
        p = PROJECT_ROOT / p
    return p.resolve()


# Identidade, rede e Whisper configuráveis por instância
HOST_SPEAKER_NAME = (os.getenv("BANIDO_HOST_NAME") or "Host").strip() or "Host"
GROUP_NAME = (os.getenv("BANIDO_GROUP_NAME") or "Banido Studio").strip() or "Banido Studio"
SERVER_HOST = (os.getenv("BANIDO_HOST") or "127.0.0.1").strip() or "127.0.0.1"
# Senha de acesso: obrigatória quando BANIDO_HOST não é local (ex.: 0.0.0.0, para usar pela rede).
ACCESS_PASSWORD = (os.getenv("BANIDO_ACCESS_PASSWORD") or "").strip()
try:
    SERVER_PORT = int((os.getenv("BANIDO_PORT") or "8765").strip())
except ValueError:
    SERVER_PORT = 8765


_WILDCARD_BIND_HOSTS = {"0.0.0.0", "::"}


def _build_allowed_hosts() -> list[str]:
    extra = [h.strip() for h in (os.getenv("BANIDO_ALLOWED_HOSTS") or "").split(",") if h.strip()]
    if "*" in extra:
        return ["*"]
    if not extra and SERVER_HOST in _WILDCARD_BIND_HOSTS:
        return ["*"]
    hosts = ["localhost", "127.0.0.1", "[::1]"]
    if "PYTEST_CURRENT_TEST" in os.environ:
        hosts.append("testserver")
    if SERVER_HOST not in _WILDCARD_BIND_HOSTS and SERVER_HOST not in hosts:
        hosts.append(SERVER_HOST)
    for h in extra:
        if h not in hosts:
            hosts.append(h)
    return hosts


ALLOWED_HOSTS = _build_allowed_hosts()

WHISPER_MODEL_SIZE = (os.getenv("BANIDO_WHISPER_MODEL") or "large-v3").strip() or "large-v3"
WHISPER_DEVICE = (os.getenv("BANIDO_WHISPER_DEVICE") or "auto").strip().lower() or "auto"
WHISPER_COMPUTE_TYPE = (os.getenv("BANIDO_WHISPER_COMPUTE_TYPE") or "auto").strip().lower() or "auto"
# Transcrição separada por faixa (microfone do anfitrião x Discord) quando há mic isolado.
# Detecta falas sobrepostas, mas roda o Whisper uma vez por faixa. "0" volta ao modo de mix único.
SEPARATE_TRACK_TRANSCRIPTION = (os.getenv("BANIDO_SEPARATE_TRACKS") or "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "nao",
    "não",
)
# Executa o reconhecimento de vozes (SpeechBrain/PyTorch) em um subprocesso separado para evitar
# quedas 0xC0000409 ao carregar PyTorch após o Whisper/ctranslate2 no mesmo processo ("0" volta ao modo in-process).
ISOLATE_VOICE_SUBPROCESS = (os.getenv("BANIDO_ISOLATE_VOICE_SUBPROCESS") or "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "nao",
    "não",
)
# Preserva o mix original (Faixa 1) como faixa extra de backup lossless na normalização de áudio ("0" desativa).
KEEP_ORIG_AUDIO_BACKUP = (os.getenv("BANIDO_KEEP_ORIG_AUDIO_BACKUP") or "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "nao",
    "não",
)
# Pausa automaticamente entre blocos se detectar gravação ativa do OBS (ou processo listado em BANIDO_PAUSE_PROCESSES)
AUTO_PAUSE_ON_RECORDING = (os.getenv("BANIDO_AUTO_PAUSE_ON_RECORDING") or "1").strip().lower() not in (
    "0",
    "false",
    "no",
    "nao",
    "não",
)
PAUSE_PROCESSES = [p.strip() for p in (os.getenv("BANIDO_PAUSE_PROCESSES") or "").split(",") if p.strip()]
_raw_lang = (os.getenv("BANIDO_WHISPER_LANGUAGE") or "pt").strip()
WHISPER_LANGUAGE: str | None = None if _raw_lang.lower() in ("auto", "none", "") else _raw_lang

# Diretórios principais (portáveis por padrão, configuráveis via .env ou variáveis de ambiente)
BASE_DIR = _resolve_env_path("BANIDO_BASE_DIR", PROJECT_ROOT / "data")
OBS_RECORDINGS_DIR = _resolve_env_path("BANIDO_OBS_DIR", BASE_DIR / "obs_recordings")
SUPPORTED_VIDEO_EXTENSIONS: tuple[str, ...] = (".mkv", ".mp4", ".mov", ".ts")
_TEMP_VIDEO_SUFFIX_STEMS: tuple[str, ...] = (".audio_norm_tmp", ".chapters_tmp", ".strip_backup_tmp")


def is_temp_video_filename(filename: str) -> bool:
    """Identifica arquivos de vídeo ocultos ou temporários gerados por remux, capítulos ou normalização."""
    name = filename.lower()
    suffix = Path(name).suffix
    if suffix not in SUPPORTED_VIDEO_EXTENSIONS:
        return False
    stem = name[: -len(suffix)]
    if name.startswith(".") and stem.endswith("_tmp"):
        return True
    return stem.endswith(_TEMP_VIDEO_SUFFIX_STEMS)


def iter_supported_video_files(root_dir: Path) -> list[Path]:
    """Varre recursivamente root_dir por vídeos suportados, ignorando arquivos/pastas ocultas e temporários."""
    if not root_dir.exists():
        return []
    # Cortes e temporários podem ter sido configurados dentro da pasta do OBS: não são gravações.
    excluded = [d for d in (CLIPS_DIR, TEMP_DIR) if d != root_dir.resolve() and d.is_relative_to(root_dir.resolve())]
    found: list[Path] = []
    try:
        candidates = root_dir.rglob("*")
    except OSError:
        return []
    for path in candidates:
        try:
            if not path.is_file():
                continue
            rel = path.relative_to(root_dir)
        except (OSError, ValueError):
            continue
        if any(part.startswith(".") for part in rel.parts):
            continue
        if excluded and any(path.resolve().is_relative_to(d) for d in excluded):
            continue
        if path.suffix.lower() not in SUPPORTED_VIDEO_EXTENSIONS:
            continue
        if is_temp_video_filename(path.name):
            continue
        found.append(path)
    return found


MODELS_DIR = _resolve_env_path("BANIDO_MODELS_DIR", BASE_DIR / "models")
VOICE_BANK_DIR = _resolve_env_path("BANIDO_VOICE_BANK_DIR", BASE_DIR / "vozes_amigos")
CLIPS_DIR = _resolve_env_path("BANIDO_CLIPS_DIR", BASE_DIR / "Cortes")
LEGACY_TEMP_DIR = BASE_DIR / "temp"

_env_temp = (os.getenv("BANIDO_TEMP_DIR") or "").strip()
try:
    _default_temp = (
        Path(_env_temp).expanduser().resolve() if _env_temp else (Path(tempfile.gettempdir()) / "BanidoStudioTemp")
    )
    _default_temp.mkdir(parents=True, exist_ok=True)
    TEMP_DIR = _default_temp
except Exception:
    TEMP_DIR = LEGACY_TEMP_DIR

DATABASE_DIR = BASE_DIR / "database"
LOGS_DIR = DATABASE_DIR / "logs"
DB_PATH = DATABASE_DIR / "banido_studio.db"
SETTINGS_JSON_PATH = DATABASE_DIR / "settings.json"

_env_python = (os.getenv("BANIDO_PYTHON") or "").strip()
VENV_PYTHON = Path(_env_python).expanduser().resolve() if _env_python else Path(sys.executable)

# Garantir que todos os diretórios existem
for d in [
    BASE_DIR,
    OBS_RECORDINGS_DIR,
    MODELS_DIR,
    VOICE_BANK_DIR,
    CLIPS_DIR,
    LEGACY_TEMP_DIR,
    TEMP_DIR,
    DATABASE_DIR,
    LOGS_DIR,
]:
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass


def _detect_gpu_name() -> str:
    env_gpu = (os.getenv("BANIDO_GPU_LABEL") or "").strip()
    if env_gpu:
        return env_gpu
    return windows_probe.detect_gpu_label() or "CPU / GPU Local"


def _detect_ram_label() -> str:
    env_ram = (os.getenv("BANIDO_RAM_LABEL") or "").strip()
    if env_ram:
        return env_ram
    try:
        snapshot = get_system_memory()
        if snapshot is not None and snapshot.total_phys_bytes > 0:
            gb = round(snapshot.total_phys_bytes / (1024**3))
            return f"{gb} GB"
    except Exception:
        pass
    return "Auto-detectado"


def _detect_cpu_label() -> str:
    env_cpu = (os.getenv("BANIDO_CPU_LABEL") or "").strip()
    if env_cpu:
        return env_cpu
    cpu = windows_probe.detect_cpu_name()
    cores = os.cpu_count()
    return f"{cpu} ({cores} Threads)" if cores else cpu


class _DynamicPcSpecs(dict[str, str]):
    """Dicionário de especificações que resolve a GPU sob demanda quando não sobrescrita."""

    def __contains__(self, key: object) -> bool:
        return key == "gpu" or super().__contains__(key)

    def __getitem__(self, key: str) -> str:
        if key == "gpu" and not super().__contains__("gpu"):
            return _detect_gpu_name()
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        if key == "gpu" and not super().__contains__("gpu"):
            if default is not None and not isinstance(default, str):
                return default
            return _detect_gpu_name()
        return super().get(key, default)

    def copy(self) -> dict[str, str]:
        data = super().copy()
        data.setdefault("gpu", _detect_gpu_name())
        return data


# Ficha técnica da instância atual (detectada dinamicamente ou via .env)
PC_SPECS: dict[str, str] = _DynamicPcSpecs(
    {
        "cpu": _detect_cpu_label(),
        "ram": _detect_ram_label(),
        "os": f"{platform.system()} {platform.release()}".strip(),
    }
)

# Configurações de Gravação do OBS
OBS_SPECS = {
    "resolution": os.getenv("BANIDO_OBS_RESOLUTION", "3840x2160 (4K UHD) @ 60 FPS"),
    "encoder": os.getenv("BANIDO_OBS_ENCODER", "NVENC AV1 / HEVC Hardware"),
    "rate_control": os.getenv("BANIDO_OBS_RATE_CONTROL", "CQP (Qualidade Constante)"),
    "preset": os.getenv("BANIDO_OBS_PRESET", "Alta Qualidade | Multipass"),
    "color_format": os.getenv("BANIDO_OBS_COLOR", "Rec. 709 | NV12"),
    "audio": f"Faixas Independentes (Mix Geral, {HOST_SPEAKER_NAME}, Discord, Jogo, Desktop, Soundpad)",
}

# Configurações de IA
AI_SPECS = {
    "whisper": f"OpenAI Whisper {WHISPER_MODEL_SIZE} (Beam Size 5, CUDA float16 / fallback CPU)",
    "diarization": "FFmpeg Multichannel Energy + SpeechBrain ECAPA-TDNN Voice Bank",
    "cutting": "Lossless Stream Copy (ffmpeg -c:v copy) sem re-renderização",
}
