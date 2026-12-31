"""Operações de energia e retenção de vigília do Windows para a fila noturna.

Isola as chamadas Win32 (privilégio ``SE_SHUTDOWN_NAME``, ``SetSuspendState``,
``shutdown.exe`` e ``SetThreadExecutionState``) em um módulo dedicado usando
apenas a biblioteca padrão do Python e ``app.win_subproc``, respeitando as
fronteiras de importação de ``tests/test_fronteiras_importacao.py``.

Fora do Windows (``os.name != "nt"``), todas as operações retornam falha
controlada ou não executam efeito colateral, sem lançar exceções não tratadas.
"""

import ctypes
import ntpath
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from app.win_subproc import run_silent

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001

SE_SHUTDOWN_NAME = "SeShutdownPrivilege"
TOKEN_ADJUST_PRIVILEGES = 0x0020
TOKEN_QUERY = 0x0008
SE_PRIVILEGE_ENABLED = 0x00000002
ERROR_NOT_ALL_ASSIGNED = 1300

SHUTDOWN_TIMEOUT_SEC = 10


class LUID(ctypes.Structure):
    _fields_ = [
        ("LowPart", ctypes.c_uint32),
        ("HighPart", ctypes.c_int32),
    ]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Luid", LUID),
        ("Attributes", ctypes.c_uint32),
    ]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [
        ("PrivilegeCount", ctypes.c_uint32),
        ("Privileges", LUID_AND_ATTRIBUTES * 1),
    ]


@dataclass(frozen=True)
class PowerActionResult:
    """Resultado estruturado de uma ação de energia do Windows."""

    ok: bool
    action: str
    reason: str = ""
    error_code: int | None = None

    def __bool__(self) -> bool:
        return self.ok


def _configure_winapi(fn: Any, argtypes: list[Any] | None = None, restype: Any = None) -> None:
    try:
        if argtypes is not None:
            fn.argtypes = argtypes
        if restype is not None:
            fn.restype = restype
    except (AttributeError, TypeError):
        pass


def _load_win_dll(name: str) -> Any | None:
    """Carrega uma DLL Win32 com ``use_last_error=True`` e fallback para ``ctypes.windll``."""
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is not None:
        try:
            return win_dll(name, use_last_error=True)
        except Exception:
            return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    try:
        return getattr(windll, name, None)
    except Exception:
        return None


def _set_last_error(code: int, kernel32: Any = None) -> None:
    set_last_error = getattr(ctypes, "set_last_error", None)
    if set_last_error is not None:
        try:
            set_last_error(code)
            return
        except Exception:
            pass
    if kernel32 is None:
        return
    k32_set_last_error = getattr(kernel32, "SetLastError", None)
    if k32_set_last_error is None:
        return
    try:
        k32_set_last_error(code)
    except Exception:
        pass


def _get_last_error(kernel32: Any = None) -> int | None:
    get_last_error = getattr(ctypes, "get_last_error", None)
    if get_last_error is not None:
        try:
            return int(get_last_error())
        except Exception:
            return None
    if kernel32 is None:
        return None
    k32_get_last_error = getattr(kernel32, "GetLastError", None)
    if k32_get_last_error is None:
        return None
    try:
        return int(k32_get_last_error())
    except Exception:
        return None


def _enable_shutdown_privilege(kernel32: Any = None) -> tuple[bool, str, int | None]:
    """Habilita o privilégio SE_SHUTDOWN_NAME no token do processo atual."""
    advapi32 = _load_win_dll("advapi32")
    if kernel32 is None:
        kernel32 = _load_win_dll("kernel32")
    if advapi32 is None or kernel32 is None:
        return (
            False,
            "Não foi possível acessar as APIs de privilégio do Windows (advapi32/kernel32).",
            None,
        )

    get_current_process = getattr(kernel32, "GetCurrentProcess", None)
    open_process_token = getattr(advapi32, "OpenProcessToken", None)
    lookup_privilege = getattr(advapi32, "LookupPrivilegeValueW", None)
    adjust_privileges = getattr(advapi32, "AdjustTokenPrivileges", None)
    close_handle = getattr(kernel32, "CloseHandle", None)

    if (
        get_current_process is None
        or open_process_token is None
        or lookup_privilege is None
        or adjust_privileges is None
    ):
        return (
            False,
            "Funções de privilégio do Windows indisponíveis para habilitar SE_SHUTDOWN_NAME.",
            None,
        )

    _configure_winapi(get_current_process, argtypes=[], restype=ctypes.c_void_p)
    _configure_winapi(
        open_process_token,
        argtypes=[ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)],
        restype=ctypes.c_int,
    )
    _configure_winapi(
        lookup_privilege,
        argtypes=[ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.POINTER(LUID)],
        restype=ctypes.c_int,
    )
    _configure_winapi(
        adjust_privileges,
        argtypes=[
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.POINTER(TOKEN_PRIVILEGES),
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ],
        restype=ctypes.c_int,
    )
    if close_handle is not None:
        _configure_winapi(close_handle, argtypes=[ctypes.c_void_p], restype=ctypes.c_int)

    token_handle = ctypes.c_void_p()
    process_handle = get_current_process()
    _set_last_error(0, kernel32)
    opened = open_process_token(
        process_handle,
        TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
        ctypes.byref(token_handle),
    )
    if not opened:
        return (
            False,
            "Não foi possível abrir o token do processo para habilitar SE_SHUTDOWN_NAME.",
            _get_last_error(kernel32),
        )

    try:
        luid = LUID()
        _set_last_error(0, kernel32)
        if not lookup_privilege(None, SE_SHUTDOWN_NAME, ctypes.byref(luid)):
            return (
                False,
                "Não foi possível localizar o privilégio SE_SHUTDOWN_NAME no Windows.",
                _get_last_error(kernel32),
            )

        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED

        _set_last_error(0, kernel32)
        adjusted = adjust_privileges(token_handle, False, ctypes.byref(tp), 0, None, None)
        err = _get_last_error(kernel32)
        if not adjusted:
            return (
                False,
                "Não foi possível habilitar o privilégio SE_SHUTDOWN_NAME no Windows.",
                err,
            )
        if err == ERROR_NOT_ALL_ASSIGNED:
            return (
                False,
                "O Windows não concedeu o privilégio SE_SHUTDOWN_NAME (verifique permissões da conta ou políticas de grupo).",
                err,
            )
        return (True, "", 0)
    finally:
        if close_handle is not None and token_handle.value:
            try:
                close_handle(token_handle)
            except Exception:
                pass


def _shutdown_executable() -> str:
    system_root = (os.environ.get("SystemRoot") or "").strip() or r"C:\Windows"
    return ntpath.join(system_root, "System32", "shutdown.exe")


def _execute_shutdown(timeout: float = SHUTDOWN_TIMEOUT_SEC) -> PowerActionResult:
    # Sem /f: o Windows não fecha à força programas com trabalho não salvo.
    cmd = [_shutdown_executable(), "/s", "/t", "0"]
    try:
        proc = run_silent(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return PowerActionResult(
            ok=False,
            action="shutdown",
            reason=f"O comando shutdown.exe excedeu o tempo limite de {int(timeout)}s.",
            error_code=None,
        )
    except OSError as exc:
        err_code = getattr(exc, "winerror", None)
        if err_code is None:
            err_code = exc.errno
        return PowerActionResult(
            ok=False,
            action="shutdown",
            reason=f"Não foi possível executar o desligamento do Windows: {exc}.",
            error_code=err_code,
        )

    if proc.returncode == 0:
        return PowerActionResult(ok=True, action="shutdown")

    detalhe = ((proc.stderr or "") or (proc.stdout or "")).strip()
    reason = f"O Windows recusou desligar o computador (código {proc.returncode})."
    if detalhe:
        reason = f"{reason} {detalhe}"
    return PowerActionResult(
        ok=False,
        action="shutdown",
        reason=reason,
        error_code=int(proc.returncode),
    )


def _execute_sleep() -> PowerActionResult:
    if getattr(ctypes, "WinDLL", None) is None and getattr(ctypes, "windll", None) is None:
        return PowerActionResult(
            ok=False,
            action="sleep",
            reason="API ctypes.WinDLL/windll indisponível neste ambiente.",
            error_code=None,
        )

    kernel32 = _load_win_dll("kernel32")
    priv_ok, priv_reason, priv_err = _enable_shutdown_privilege(kernel32)

    powrprof = _load_win_dll("powrprof")
    if powrprof is None:
        return PowerActionResult(
            ok=False,
            action="sleep",
            reason="Biblioteca powrprof.dll indisponível no Windows.",
            error_code=priv_err,
        )

    set_suspend = getattr(powrprof, "SetSuspendState", None)
    if set_suspend is None:
        return PowerActionResult(
            ok=False,
            action="sleep",
            reason="Função SetSuspendState indisponível na biblioteca powrprof.dll.",
            error_code=priv_err,
        )
    _configure_winapi(
        set_suspend,
        argtypes=[ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte],
        restype=ctypes.c_ubyte,
    )
    _set_last_error(0, kernel32)
    if bool(set_suspend(False, False, False)):
        return PowerActionResult(ok=True, action="sleep")

    suspend_err = _get_last_error(kernel32)
    if not priv_ok and priv_reason:
        reason = priv_reason
        error_code = priv_err if priv_err is not None else suspend_err
    else:
        reason = (
            "O Windows recusou suspender o computador "
            "(verifique se a suspensão está habilitada no plano de energia ou nas políticas do sistema)."
        )
        error_code = suspend_err
    return PowerActionResult(
        ok=False,
        action="sleep",
        reason=reason,
        error_code=error_code,
    )


def execute_power_action(action: str, *, shutdown_timeout: float = SHUTDOWN_TIMEOUT_SEC) -> PowerActionResult:
    """Executa ``sleep`` ou ``shutdown`` no Windows com diagnóstico estruturado."""
    if os.name != "nt":
        return PowerActionResult(
            ok=False,
            action=action,
            reason="Ações de energia automática só são suportadas no Windows.",
            error_code=None,
        )

    try:
        if action == "shutdown":
            return _execute_shutdown(timeout=shutdown_timeout)
        if action == "sleep":
            return _execute_sleep()
        return PowerActionResult(
            ok=False,
            action=action,
            reason=f"Ação de energia desconhecida: {action}.",
            error_code=None,
        )
    except Exception as exc:
        return PowerActionResult(
            ok=False,
            action=action,
            reason=f"Erro inesperado ao executar ação de energia: {exc}.",
            error_code=None,
        )


def set_thread_execution_state(flags: int) -> int:
    """Invoca ``kernel32.SetThreadExecutionState`` na thread atual (no-op fora do Windows)."""
    if os.name != "nt":
        return 0
    kernel32 = _load_win_dll("kernel32")
    if kernel32 is None:
        return 0
    set_exec_state = getattr(kernel32, "SetThreadExecutionState", None)
    if set_exec_state is None:
        return 0
    _configure_winapi(
        set_exec_state,
        argtypes=[ctypes.c_uint32],
        restype=ctypes.c_uint32,
    )
    return int(set_exec_state(int(flags)))


class WakeHoldController:
    """Controla a retenção de vigília da thread atual via ``SetThreadExecutionState``.

    Deve ser usado apenas na thread persistente do agendador (``banido-fila``) para
    evitar vazamento de estado de energia em threads de requisição HTTP.
    """

    def __init__(self, setter: Callable[[int], int] | None = None) -> None:
        self._setter = setter if setter is not None else set_thread_execution_state
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def acquire(self) -> bool:
        if self._active:
            return True
        try:
            self._active = bool(self._setter(ES_CONTINUOUS | ES_SYSTEM_REQUIRED))
        except Exception:
            self._active = False
        return self._active

    def release(self) -> None:
        if not self._active:
            return
        try:
            self._setter(ES_CONTINUOUS)
        except Exception:
            pass
        finally:
            self._active = False

    def sync(self, keep_awake: bool) -> bool:
        if keep_awake:
            return self.acquire()
        self.release()
        return False
