"""Ambiente de execução: DLLs CUDA, memória e carregamento e liberação do modelo Whisper."""
import os
import time
from pathlib import Path
from typing import List, Any, Set
from app.config import (
    MODELS_DIR, WHISPER_MODEL_SIZE,
    WHISPER_DEVICE, WHISPER_COMPUTE_TYPE
)
from app.system_memory import get_system_memory


_whisper_model = None


_DLL_DIR_HANDLES: List[Any] = []
_REGISTERED_DLL_DIRS: Set[str] = set()


def _register_cuda_dll_dirs():
    """
    Registra os diretórios de DLLs CUDA (ex: torch/lib, nvidia/*/bin) no processo Windows
    e pré-carrega torch/lib/cudnn64_9.dll (0.4 MB) ANTES do ctranslate2.
    Isso evita que o ctranslate2 carregue sua versão reduzida de cudnn64_9.dll (sem o símbolo
    cudnnGetLibConfig), que causava falha ao carregar o PyTorch/SpeechBrain depois do Whisper.
    """
    if os.name != "nt":
        return
    import sys
    import ctypes
    sp = Path(sys.prefix) / "Lib" / "site-packages"
    torch_lib = sp / "torch" / "lib"
    candidate_dirs = [torch_lib]
    nvidia_dir = sp / "nvidia"
    if nvidia_dir.exists():
        candidate_dirs.extend(sorted(nvidia_dir.glob("*/bin")))

    cur_path = os.environ.get("PATH", "")
    added_paths = []
    for d in candidate_dirs:
        if d.exists():
            d_str = str(d)
            d_key = os.path.normcase(os.path.abspath(d_str))
            try:
                if hasattr(os, "add_dll_directory") and d_key not in _REGISTERED_DLL_DIRS:
                    _DLL_DIR_HANDLES.append(os.add_dll_directory(d_str))
                    _REGISTERED_DLL_DIRS.add(d_key)
            except Exception:
                pass
            if d_str.lower() not in cur_path.lower():
                added_paths.append(d_str)
    if added_paths:
        os.environ["PATH"] = ";".join(added_paths) + ";" + cur_path

    # Pré-carregar cudnn64_9.dll completo do torch/lib (~400 KB) sem importar o módulo torch!
    torch_cudnn = torch_lib / "cudnn64_9.dll"
    if torch_cudnn.exists():
        try:
            ctypes.CDLL(str(torch_cudnn))
        except Exception:
            pass


def format_hhmmss(seconds: float) -> str:
    hrs = int(seconds // 3600)
    mins = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    return f"{hrs:02d}:{mins:02d}:{secs:02d}"


def _log_memory_status(prefix: str = "[MEMÓRIA]"):
    try:
        snapshot = get_system_memory()
        if snapshot is None or snapshot.total_phys_bytes <= 0:
            return
        g = 1024 ** 3
        if (
            os.name == "nt"
            and snapshot.avail_phys_bytes is not None
            and snapshot.memory_load_pct is not None
            and snapshot.total_pagefile_bytes is not None
            and snapshot.avail_pagefile_bytes is not None
        ):
            print(
                f"{prefix} RAM livre: {snapshot.avail_phys_bytes / g:.1f}/{snapshot.total_phys_bytes / g:.1f} GB "
                f"({snapshot.memory_load_pct}% uso) | "
                f"Commit disponível: {snapshot.avail_pagefile_bytes / g:.1f}/{snapshot.total_pagefile_bytes / g:.1f} GB",
                flush=True,
            )
        elif snapshot.avail_phys_bytes is not None:
            print(
                f"{prefix} RAM disponível: {snapshot.avail_phys_bytes / g:.1f}/{snapshot.total_phys_bytes / g:.1f} GB",
                flush=True,
            )
    except Exception:
        pass


def get_whisper_model():
    global _whisper_model
    if _whisper_model is None:
        _register_cuda_dll_dirs()
        import ctranslate2
        from faster_whisper import WhisperModel
        model_dir = MODELS_DIR / "whisper"
        model_dir.mkdir(parents=True, exist_ok=True)

        # Usar ctranslate2 em vez de importar PyTorch aqui economiza ~1.5-2 GB de RAM/commit durante o Whisper!
        has_cuda = False
        try:
            has_cuda = ctranslate2.get_cuda_device_count() > 0
        except Exception:
            has_cuda = False

        if WHISPER_DEVICE in ("cuda", "cpu"):
            device = WHISPER_DEVICE
        else:
            device = "cuda" if has_cuda else "cpu"

        if WHISPER_COMPUTE_TYPE != "auto":
            compute_type = WHISPER_COMPUTE_TYPE
        else:
            compute_type = "float16" if device == "cuda" else "int8"

        print(f"[WHISPER] Carregando modelo '{WHISPER_MODEL_SIZE}' em {device.upper()} ({compute_type})...", flush=True)

        t0 = time.time()
        _whisper_model = WhisperModel(
            WHISPER_MODEL_SIZE,
            device=device,
            compute_type=compute_type,
            download_root=str(model_dir)
        )
        print(f"[WHISPER] Modelo '{WHISPER_MODEL_SIZE}' pronto em {time.time() - t0:.1f}s!", flush=True)
    return _whisper_model


def release_whisper_model():
    """Libera o modelo Whisper carregado (VRAM/RAM) antes de carregar outros modelos."""
    global _whisper_model
    _whisper_model = None
