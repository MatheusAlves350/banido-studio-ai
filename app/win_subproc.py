"""Helpers centralizados para executar subprocessos sem piscar janelas de console no Windows.

Usa apenas a biblioteca padrão do Python para respeitar as fronteiras de importação
verificadas em ``tests/test_fronteiras_importacao.py``.

Todas as funções delegam internamente para ``subprocess.run`` e ``subprocess.Popen``,
preservando stdout/stderr, códigos de retorno, timeouts e compatibilidade com
``monkeypatch`` nos testes unitários.
"""

import os
import subprocess
from typing import Any, Dict, Optional

_WINDOWS_CREATE_NO_WINDOW = 0x08000000


def windows_no_window_kwargs(creationflags: Optional[int] = 0) -> Dict[str, int]:
    """Retorna kwargs com ``CREATE_NO_WINDOW`` no Windows ou dict vazio em POSIX.

    Quando ``creationflags`` é informado no Windows, combina as flags com
    ``CREATE_NO_WINDOW`` via OR bit a bit. Em sistemas POSIX retorna ``{}``
    para evitar ``ValueError`` ao passar ``creationflags`` ao ``subprocess``.
    """
    if os.name != "nt":
        return {}
    no_window = int(getattr(subprocess, "CREATE_NO_WINDOW", _WINDOWS_CREATE_NO_WINDOW))
    return {"creationflags": int(creationflags or 0) | no_window}


def _merge_silent_kwargs(kwargs: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(kwargs)
    extra_flags = merged.pop("creationflags", 0)
    merged.update(windows_no_window_kwargs(extra_flags))
    return merged


def run_silent(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    """Executa ``subprocess.run`` suprimindo a janela de console no Windows."""
    return subprocess.run(*args, **_merge_silent_kwargs(kwargs))


def popen_silent(*args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
    """Executa ``subprocess.Popen`` suprimindo a janela de console no Windows."""
    return subprocess.Popen(*args, **_merge_silent_kwargs(kwargs))
