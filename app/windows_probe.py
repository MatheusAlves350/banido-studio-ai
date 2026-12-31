"""
Sondagem leve de hardware e ambiente Windows/GPU compartilhada entre configuração,
diagnóstico inicial e relatórios de suporte.

Não importa PyTorch, ctranslate2 nem faster_whisper (usa apenas stdlib e
importlib.metadata para manter a inicialização rápida e segura no painel web).
"""

import ctypes
import importlib
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Iterable
from importlib import metadata
from typing import Any

from app.win_subproc import run_silent

# Bibliotecas que carregam CUDA/cuDNN no processo de transcrição (issue #127).
GPU_PACKAGES = ("ctranslate2", "faster-whisper", "torch", "torchaudio", "speechbrain")

NVIDIA_SMI_TIMEOUT_SEC = 6
_GPU_PROBE_CACHE_OK_TTL_SEC = 30.0
_GPU_PROBE_CACHE_TIMEOUT_TTL_SEC = 5.0

_gpu_probe_cache_lock = threading.Lock()
_gpu_probe_cache: dict[str, tuple[float, str | None, str]] = {}

TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", ctypes.c_uint32),
        ("cntUsage", ctypes.c_uint32),
        ("th32ProcessID", ctypes.c_uint32),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", ctypes.c_uint32),
        ("cntThreads", ctypes.c_uint32),
        ("th32ParentProcessID", ctypes.c_uint32),
        ("pcPriClassBase", ctypes.c_int32),
        ("dwFlags", ctypes.c_uint32),
        ("szExeFile", ctypes.c_wchar * MAX_PATH),
    ]


def _configure_win32_fn(
    fn: Any,
    argtypes: list[Any] | None = None,
    restype: Any = None,
) -> Any:
    """Configura argtypes/restype de funções Win32 sem quebrar mocks em testes."""
    try:
        if argtypes is not None:
            fn.argtypes = argtypes
        if restype is not None:
            fn.restype = restype
    except Exception:
        pass
    return fn


def find_nvidia_smi() -> str | None:
    """
    Localiza o executável nvidia-smi no PATH do sistema e, no Windows,
    nos diretórios padrão do driver NVIDIA (System32 e Program Files\\NVIDIA Corporation\\NVSMI).
    """
    found = shutil.which("nvidia-smi")
    if found:
        return found

    if os.name == "nt":
        candidates: list[str] = []
        for env_var in ("SystemRoot", "WINDIR"):
            sysroot = os.environ.get(env_var)
            if sysroot:
                candidates.append(os.path.join(sysroot, "System32", "nvidia-smi.exe"))
        for env_var in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
            base = os.environ.get(env_var)
            if base:
                candidates.append(os.path.join(base, "NVIDIA Corporation", "NVSMI", "nvidia-smi.exe"))
        candidates.extend(
            [
                r"C:\Windows\System32\nvidia-smi.exe",
                r"C:\Program Files\NVIDIA Corporation\NVSMI\nvidia-smi.exe",
            ]
        )

        seen = set()
        for cand in candidates:
            key = cand.lower()
            if key in seen:
                continue
            seen.add(key)
            if os.path.exists(cand):
                return cand

    return None


def clear_gpu_probe_cache() -> None:
    """Limpa o cache em memória da sondagem de GPU via nvidia-smi (útil em testes)."""
    with _gpu_probe_cache_lock:
        _gpu_probe_cache.clear()


def _get_cached_gpu_probe(smi: str) -> tuple[str | None, str] | None:
    now = time.monotonic()
    with _gpu_probe_cache_lock:
        entry = _gpu_probe_cache.get(smi)
        if entry is None:
            return None
        expires_at, label, status = entry
        if now < expires_at:
            return label, status
        _gpu_probe_cache.pop(smi, None)
        return None


def _store_cached_gpu_probe(smi: str, label: str | None, status: str) -> None:
    if status == "ok":
        ttl = _GPU_PROBE_CACHE_OK_TTL_SEC
    elif status == "timeout":
        ttl = _GPU_PROBE_CACHE_TIMEOUT_TTL_SEC
    else:
        return
    expires_at = time.monotonic() + ttl
    with _gpu_probe_cache_lock:
        _gpu_probe_cache[smi] = (expires_at, label, status)


def _probe_nvidia_smi(smi: str | None, *, allow_fallback: bool) -> tuple[str | None, str]:
    """Consulta nvidia-smi diferenciando ok, timeout, not_found e error, com cache curto."""
    if not smi:
        return None, "not_found"

    cached = _get_cached_gpu_probe(smi)
    if cached is not None:
        return cached

    label: str | None = None
    status = "error"
    try:
        res = run_silent(
            [smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=NVIDIA_SMI_TIMEOUT_SEC,
        )
        if res.returncode == 0:
            lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
            if lines:
                label = lines[0]
                status = "ok"
    except subprocess.TimeoutExpired:
        status = "timeout"
    except FileNotFoundError:
        status = "not_found"
    except Exception:
        status = "error"

    if status == "error" and allow_fallback:
        try:
            res = run_silent(
                [smi, "-L"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=NVIDIA_SMI_TIMEOUT_SEC,
            )
            if res.returncode == 0 and "GPU" in (res.stdout or ""):
                lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
                if lines:
                    label = lines[0]
                    status = "ok"
        except subprocess.TimeoutExpired:
            status = "timeout"
        except FileNotFoundError:
            status = "not_found"
        except Exception:
            status = "error"

    _store_cached_gpu_probe(smi, label, status)
    return label, status


def detect_gpu_label(nvidia_smi_path: str | None = None) -> str | None:
    """Consulta o nome e memória total da GPU NVIDIA via nvidia-smi com timeout e cache curto."""
    smi = nvidia_smi_path or find_nvidia_smi()
    label, _status = _probe_nvidia_smi(smi, allow_fallback=False)
    return label


def detect_cpu_name() -> str:
    """
    Obtém o nome legível da CPU.
    No Windows, lê ProcessorNameString em HKLM\\HARDWARE\\DESCRIPTION\\System\\CentralProcessor\\0
    via winreg, com fallback para platform.processor() e platform.machine().
    """
    if os.name == "nt":
        try:
            winreg: Any = importlib.import_module("winreg")
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                raw_name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                clean = " ".join(str(raw_name or "").split())
                if clean:
                    return clean
        except Exception:
            pass
    return platform.processor() or platform.machine() or "CPU"


def _major_minor(version: str) -> tuple[int, int]:
    m = re.match(r"(\d+)\.(\d+)", version or "")
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


def gpu_library_versions() -> list[tuple[str, str]]:
    """
    Versões exatas das bibliotecas de GPU, lidas só dos metadados instalados
    (sem importar torch nem ctranslate2, que são pesados e podem derrubar o painel).
    Inclui os pacotes nvidia-* (cuDNN, cuBLAS, runtime) quando existirem.
    """
    out: list[tuple[str, str]] = []
    for nome in GPU_PACKAGES:
        try:
            out.append((nome, metadata.version(nome)))
        except Exception:
            out.append((nome, "não instalado"))
    try:
        extras = sorted(
            {
                (str(d.metadata["Name"] or "").lower(), d.version)
                for d in metadata.distributions()
                if str(d.metadata["Name"] or "").lower().startswith("nvidia-")
            }
        )
        out.extend(extras)
    except Exception:
        pass
    return out


def cudnn_mismatch_hint(versions: list[tuple[str, str]]) -> str:
    """
    Aviso quando o Whisper (ctranslate2) e o torch esperam versões diferentes do cuDNN.
    Regras públicas: ctranslate2 4.5+ usa cuDNN 9 (4.0 a 4.4 usam cuDNN 8);
    torch 2.4+ traz cuDNN 9 (até 2.3, cuDNN 8). Combinação diferente é suspeita da queda 0xC0000409.
    """
    v = dict(versions)
    ct2, torch_v = v.get("ctranslate2", ""), v.get("torch", "")
    if not ct2[:1].isdigit() or not torch_v[:1].isdigit():
        return ""
    ct2_mm, torch_mm = _major_minor(ct2), _major_minor(torch_v)
    if ct2_mm[0] < 4:
        return ""
    ct2_cudnn = 9 if ct2_mm >= (4, 5) else 8
    torch_cudnn = 9 if torch_mm >= (2, 4) else 8
    if ct2_cudnn == torch_cudnn:
        return ""
    return (
        f"Atenção: ctranslate2 {ct2} espera cuDNN {ct2_cudnn}, mas torch {torch_v} traz cuDNN {torch_cudnn}. "
        "Essa mistura é a principal suspeita da queda 0xC0000409."
    )


def _is_installed(version: str) -> bool:
    return bool(version and version[:1].isdigit())


def probe_gpu_readiness() -> dict[str, Any]:
    """
    Valida a prontidão da GPU NVIDIA para transcrição combinando detecção do driver
    (nvidia-smi) com checagem de bibliotecas CUDA e cuDNN nos metadados do Python,
    sem importar torch ou ctranslate2 no processo do painel web.
    """
    smi = find_nvidia_smi()
    gpu_label, probe_status = _probe_nvidia_smi(smi, allow_fallback=True)
    has_nvidia = probe_status == "ok" and bool(gpu_label)

    versions = gpu_library_versions()
    vmap = dict(versions)
    mismatch = cudnn_mismatch_hint(versions)

    if not has_nvidia and probe_status != "timeout":
        return {
            "has_nvidia": False,
            "cuda_ready": False,
            "gpu_label": "",
            "nvidia_smi_path": smi,
            "probe_status": probe_status,
            "cudnn_mismatch": mismatch,
            "missing_packages": [],
            "issue": "",
            "fix": "",
        }

    missing = [pkg for pkg in ("ctranslate2", "faster-whisper") if not _is_installed(vmap.get(pkg, ""))]
    torch_v = vmap.get("torch", "")
    torch_installed = _is_installed(torch_v)
    torch_has_cuda = torch_installed and "+cu" in torch_v.lower()
    torch_has_cpu_suffix = torch_installed and "+cpu" in torch_v.lower()
    torch_missing_cuda_win = torch_installed and os.name == "nt" and not torch_has_cuda
    torch_is_cpu_only = torch_has_cpu_suffix or torch_missing_cuda_win
    has_nvidia_cudnn = any(name.startswith("nvidia-cudnn") for name, _ in versions)
    has_nvidia_cublas = any(name.startswith("nvidia-cublas") for name, _ in versions)
    has_cuda_libs = torch_has_cuda or (has_nvidia_cudnn and has_nvidia_cublas)

    if mismatch:
        return {
            "has_nvidia": has_nvidia,
            "cuda_ready": False,
            "gpu_label": gpu_label or "",
            "nvidia_smi_path": smi,
            "probe_status": probe_status,
            "cudnn_mismatch": mismatch,
            "missing_packages": missing,
            "issue": mismatch,
            "fix": "Reinstale ou atualize as dependências de GPU pelo instalador oficial para alinhar as versões de ctranslate2, torch e cuDNN.",
        }

    if missing:
        return {
            "has_nvidia": has_nvidia,
            "cuda_ready": False,
            "gpu_label": gpu_label or "",
            "nvidia_smi_path": smi,
            "probe_status": probe_status,
            "cudnn_mismatch": "",
            "missing_packages": missing,
            "issue": f"Faltam bibliotecas de transcrição no ambiente Python: {', '.join(missing)}.",
            "fix": "Reinstale as dependências Python (requirements.txt) ou use o instalador oficial do Banido Studio.",
        }

    if torch_is_cpu_only or not has_cuda_libs:
        if torch_has_cpu_suffix:
            motivo = f"O PyTorch instalado ({torch_v}) é somente CPU."
            fix = "Reinstale o PyTorch com suporte a CUDA (--index-url https://download.pytorch.org/whl/cu121) ou use o instalador oficial do Banido Studio."
        elif torch_missing_cuda_win:
            motivo = f"O PyTorch instalado ({torch_v}) não possui suporte a CUDA (wheel sem sufixo +cu no Windows)."
            fix = "Reinstale o PyTorch com suporte a CUDA (--index-url https://download.pytorch.org/whl/cu121) ou use o instalador oficial do Banido Studio."
        elif has_nvidia_cudnn and not has_nvidia_cublas:
            motivo = (
                "A pilha CUDA está incompleta no ambiente Python: nvidia-cudnn foi encontrado, mas falta nvidia-cublas."
            )
            fix = "Instale nvidia-cublas (junto com nvidia-cudnn) ou a versão com CUDA do PyTorch, ou use o instalador oficial para ativar a transcrição na GPU."
        elif has_nvidia_cublas and not has_nvidia_cudnn:
            motivo = (
                "A pilha CUDA está incompleta no ambiente Python: nvidia-cublas foi encontrado, mas falta nvidia-cudnn."
            )
            fix = "Instale nvidia-cudnn (junto com nvidia-cublas) ou a versão com CUDA do PyTorch, ou use o instalador oficial para ativar a transcrição na GPU."
        else:
            motivo = "Bibliotecas CUDA/cuDNN (nvidia-cudnn e nvidia-cublas, ou PyTorch com CUDA) não foram detectadas no ambiente Python."
            fix = "Instale a versão com suporte a CUDA do PyTorch e das bibliotecas cuDNN/cuBLAS, ou use o instalador oficial para ativar a transcrição na GPU."
        return {
            "has_nvidia": has_nvidia,
            "cuda_ready": False,
            "gpu_label": gpu_label or "",
            "nvidia_smi_path": smi,
            "probe_status": probe_status,
            "cudnn_mismatch": "",
            "missing_packages": [],
            "issue": motivo,
            "fix": fix,
        }

    return {
        "has_nvidia": has_nvidia,
        "cuda_ready": has_nvidia,
        "gpu_label": gpu_label or "",
        "nvidia_smi_path": smi,
        "probe_status": probe_status,
        "cudnn_mismatch": "",
        "missing_packages": [],
        "issue": "",
        "fix": "",
    }


def enumerate_windows_processes() -> dict[int, str]:
    """Enumera processos ativos no Windows (pid -> nome em minúsculas) via Toolhelp32."""
    try:
        windll: Any = getattr(ctypes, "windll", None)
        if windll is None:
            return {}
        kernel32 = windll.kernel32
        create_snapshot = _configure_win32_fn(
            kernel32.CreateToolhelp32Snapshot,
            argtypes=[ctypes.c_uint32, ctypes.c_uint32],
            restype=ctypes.c_void_p,
        )
        process_first = _configure_win32_fn(
            kernel32.Process32FirstW,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        process_next = _configure_win32_fn(
            kernel32.Process32NextW,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        close_handle = _configure_win32_fn(
            kernel32.CloseHandle,
            argtypes=[ctypes.c_void_p],
            restype=ctypes.c_int,
        )

        snapshot = create_snapshot(TH32CS_SNAPPROCESS, 0)
        if not snapshot or snapshot in (-1, INVALID_HANDLE_VALUE):
            return {}

        processes: dict[int, str] = {}
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            if process_first(snapshot, ctypes.byref(entry)):
                while True:
                    exe = (entry.szExeFile or "").strip().lower()
                    if exe:
                        processes[int(entry.th32ProcessID)] = exe
                    if not process_next(snapshot, ctypes.byref(entry)):
                        break
        finally:
            try:
                close_handle(snapshot)
            except Exception:
                pass
        return processes
    except Exception:
        return {}


def list_running_process_names() -> set[str]:
    """Retorna o conjunto de nomes de processos ativos no Windows (em minúsculas) via Toolhelp32."""
    try:
        if os.name == "nt":
            return set(enumerate_windows_processes().values())
        return set()
    except Exception:
        return set()


def is_any_process_running(names: Iterable[str]) -> bool:
    """Retorna True se algum dos executáveis informados estiver em execução no Windows."""
    targets = [str(n or "").strip().lower() for n in names if str(n or "").strip()]
    if not targets:
        return False
    running = list_running_process_names()
    if not running:
        return False
    for target in targets:
        if (
            target in running
            or (target.endswith(".exe") and len(target) > 4 and target[:-4] in running)
            or (not target.endswith(".exe") and f"{target}.exe" in running)
        ):
            return True
    return False
