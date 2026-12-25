"""
Sondagem leve de hardware e ambiente Windows/GPU compartilhada entre configuração,
diagnóstico inicial e relatórios de suporte.

Não importa PyTorch, ctranslate2 nem faster_whisper (usa apenas stdlib e
importlib.metadata para manter a inicialização rápida e segura no painel web).
"""

import importlib
import os
import platform
import re
import shutil
from importlib import metadata
from typing import Any

from app.win_subproc import run_silent

# Bibliotecas que carregam CUDA/cuDNN no processo de transcrição (issue #127).
GPU_PACKAGES = ("ctranslate2", "faster-whisper", "torch", "torchaudio", "speechbrain")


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


def detect_gpu_label(nvidia_smi_path: str | None = None) -> str | None:
    """Consulta o nome e memória total da GPU NVIDIA via nvidia-smi com timeout curto."""
    smi = nvidia_smi_path or find_nvidia_smi()
    if not smi:
        return None
    try:
        res = run_silent(
            [smi, "--query-gpu=name,memory.total", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2,
        )
        if res.returncode == 0:
            lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
            if lines:
                return lines[0]
    except Exception:
        pass
    return None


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
    gpu_label = detect_gpu_label(smi) if smi else None
    has_nvidia = bool(gpu_label)

    if smi and not has_nvidia:
        try:
            res = run_silent(
                [smi, "-L"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=2,
            )
            if res.returncode == 0 and "GPU" in (res.stdout or ""):
                has_nvidia = True
                first = (res.stdout or "").strip().splitlines()[0]
                gpu_label = first
        except Exception:
            has_nvidia = False

    versions = gpu_library_versions()
    vmap = dict(versions)
    mismatch = cudnn_mismatch_hint(versions)

    if not has_nvidia:
        return {
            "has_nvidia": False,
            "cuda_ready": False,
            "gpu_label": "",
            "nvidia_smi_path": smi,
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
            "has_nvidia": True,
            "cuda_ready": False,
            "gpu_label": gpu_label or "",
            "nvidia_smi_path": smi,
            "cudnn_mismatch": mismatch,
            "missing_packages": missing,
            "issue": mismatch,
            "fix": "Reinstale ou atualize as dependências de GPU pelo instalador oficial para alinhar as versões de ctranslate2, torch e cuDNN.",
        }

    if missing:
        return {
            "has_nvidia": True,
            "cuda_ready": False,
            "gpu_label": gpu_label or "",
            "nvidia_smi_path": smi,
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
            "has_nvidia": True,
            "cuda_ready": False,
            "gpu_label": gpu_label or "",
            "nvidia_smi_path": smi,
            "cudnn_mismatch": "",
            "missing_packages": [],
            "issue": motivo,
            "fix": fix,
        }

    return {
        "has_nvidia": True,
        "cuda_ready": True,
        "gpu_label": gpu_label or "",
        "nvidia_smi_path": smi,
        "cudnn_mismatch": "",
        "missing_packages": [],
        "issue": "",
        "fix": "",
    }
