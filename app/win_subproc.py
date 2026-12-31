"""Helpers centralizados para executar subprocessos sem piscar janelas de console no Windows
e isolar árvores de processos com Windows Job Objects (ou grupos de processo em POSIX).

Usa apenas a biblioteca padrão do Python para respeitar as fronteiras de importação
verificadas em ``tests/test_fronteiras_importacao.py``.

Todas as funções delegam internamente para ``subprocess.run`` e ``subprocess.Popen``,
preservando stdout/stderr, códigos de retorno, timeouts e compatibilidade com
``monkeypatch`` nos testes unitários.
"""

import ctypes
import ntpath
import os
import signal
import subprocess
from typing import Any

_WINDOWS_CREATE_NO_WINDOW = 0x08000000

# Constantes Win32 para Job Objects (apenas biblioteca padrão via ctypes)
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
PROCESS_TERMINATE = 0x0001
PROCESS_SET_QUOTA = 0x0100


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _get_kernel32() -> Any | None:
    """Retorna a biblioteca kernel32 configurada no Windows, ou None fora do Windows."""
    if os.name != "nt":
        return None
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is not None:
        k32 = win_dll("kernel32", use_last_error=True)
    else:
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return None
        k32 = windll.kernel32
    _configure_kernel32_signatures(k32)
    return k32


def _configure_kernel32_signatures(k32: Any) -> None:
    """Define argtypes/restype para evitar truncamento de handles 64-bit no Windows."""
    try:
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k32.CreateJobObjectW.restype = ctypes.c_void_p

        k32.SetInformationJobObject.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_uint32,
        ]
        k32.SetInformationJobObject.restype = ctypes.c_int

        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.AssignProcessToJobObject.restype = ctypes.c_int

        k32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        k32.TerminateJobObject.restype = ctypes.c_int

        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        k32.CloseHandle.restype = ctypes.c_int

        k32.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
        k32.OpenProcess.restype = ctypes.c_void_p
    except Exception:
        pass


class WindowsJobObject:
    """Wrapper leve de Windows Job Object configurado com JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE.

    Quando o processo pai encerra (inclusive por queda abrupta) ou quando ``terminate()``/``close()``
    é chamado, o kernel do Windows encerra automaticamente todos os processos e netos associados.
    """

    def __init__(self, handle: int, kernel32: Any) -> None:
        self.handle: int | None = int(handle)
        self._kernel32 = kernel32
        self._closed = False

    @classmethod
    def create_kill_on_close(cls) -> "WindowsJobObject | None":
        if os.name != "nt":
            return None
        k32 = _get_kernel32()
        if k32 is None:
            return None
        try:
            handle = k32.CreateJobObjectW(None, None)
        except Exception:
            return None
        if not handle:
            return None

        info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        try:
            ok = k32.SetInformationJobObject(
                handle,
                JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info),
                ctypes.sizeof(info),
            )
        except Exception:
            ok = 0

        if not ok:
            try:
                k32.CloseHandle(handle)
            except Exception:
                pass
            return None

        return cls(int(handle), k32)

    def assign_process(self, proc_or_handle: Any) -> bool:
        if self._closed or not self.handle:
            return False
        owned_handle: int | None = None
        proc_handle: int | None = None
        if isinstance(proc_or_handle, int):
            proc_handle = int(proc_or_handle)
        else:
            raw_handle = getattr(proc_or_handle, "_handle", None)
            if raw_handle:
                try:
                    proc_handle = int(raw_handle)
                except (TypeError, ValueError):
                    proc_handle = None
            if not proc_handle:
                pid = getattr(proc_or_handle, "pid", None)
                if isinstance(pid, int) and pid > 0:
                    try:
                        opened = self._kernel32.OpenProcess(
                            PROCESS_SET_QUOTA | PROCESS_TERMINATE,
                            False,
                            pid,
                        )
                    except Exception:
                        opened = None
                    if opened:
                        owned_handle = int(opened)
                        proc_handle = owned_handle
        if not proc_handle:
            return False
        try:
            return bool(self._kernel32.AssignProcessToJobObject(self.handle, proc_handle))
        except Exception:
            return False
        finally:
            if owned_handle:
                try:
                    self._kernel32.CloseHandle(owned_handle)
                except Exception:
                    pass

    def terminate(self, exit_code: int = 1) -> bool:
        if self._closed or not self.handle:
            return False
        try:
            return bool(self._kernel32.TerminateJobObject(self.handle, int(exit_code)))
        except Exception:
            return False

    def close(self) -> None:
        if self._closed or not self.handle:
            return
        handle = self.handle
        self._closed = True
        self.handle = None
        try:
            self._kernel32.CloseHandle(handle)
        except Exception:
            pass

    def __enter__(self) -> "WindowsJobObject":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass


def assign_process_to_new_job(proc: Any) -> WindowsJobObject | None:
    """Cria um Job Object com KILL_ON_JOB_CLOSE e associa ``proc`` no Windows.

    Retorna ``None`` fora do Windows ou quando ``AssignProcessToJobObject`` falha
    (ex.: ambiente com Job Objects aninhados restritos), permitindo fallback para ``taskkill``.
    """
    if os.name != "nt" or proc is None:
        return None
    job = WindowsJobObject.create_kill_on_close()
    if job is None:
        return None
    if not job.assign_process(proc):
        job.close()
        return None
    return job


def windows_no_window_kwargs(creationflags: int | None = 0) -> dict[str, int]:
    """Retorna kwargs com ``CREATE_NO_WINDOW`` no Windows ou dict vazio em POSIX.

    Quando ``creationflags`` é informado no Windows, combina as flags com
    ``CREATE_NO_WINDOW`` via OR bit a bit. Em sistemas POSIX retorna ``{}``
    para evitar ``ValueError`` ao passar ``creationflags`` ao ``subprocess``.
    """
    if os.name != "nt":
        return {}
    no_window = int(getattr(subprocess, "CREATE_NO_WINDOW", _WINDOWS_CREATE_NO_WINDOW))
    return {"creationflags": int(creationflags or 0) | no_window}


def _merge_silent_kwargs(kwargs: dict[str, Any]) -> dict[str, Any]:
    merged = dict(kwargs)
    extra_flags = merged.pop("creationflags", 0)
    merged.update(windows_no_window_kwargs(extra_flags))
    return merged


def resolve_powershell_exe() -> str:
    """Retorna o caminho absoluto do Windows PowerShell 5.1 usando SystemRoot."""
    system_root = (
        os.environ.get("SystemRoot") or os.environ.get("SYSTEMROOT") or r"C:\Windows"
    ).strip() or r"C:\Windows"
    return ntpath.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def run_silent(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[Any]:
    """Executa ``subprocess.run`` suprimindo a janela de console no Windows."""
    return subprocess.run(*args, **_merge_silent_kwargs(kwargs))


def popen_silent(*args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
    """Executa ``subprocess.Popen`` suprimindo a janela de console no Windows."""
    return subprocess.Popen(*args, **_merge_silent_kwargs(kwargs))


def _taskkill_tree(pid: int, timeout: float = 10.0) -> None:
    if pid <= 0:
        return
    try:
        run_silent(
            ["taskkill", "/F", "/T", "/PID", str(pid)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except Exception:
        pass


def _posix_kill_tree(pid: int, sig: int) -> None:
    if pid <= 0:
        return
    try:
        os.killpg(pid, sig)
    except ProcessLookupError:
        pass
    except Exception:
        try:
            os.kill(pid, sig)
        except Exception:
            pass


def terminate_process_tree(
    proc: Any = None,
    job_object: WindowsJobObject | None = None,
    *,
    pid: int | None = None,
    wait_timeout: float = 5.0,
    taskkill_timeout: float = 10.0,
    force: bool = False,
) -> None:
    """Encerra toda a árvore de processos usando Job Object (Windows) ou grupo de processo (POSIX).

    Mantém fallback automático para ``taskkill /F /T /PID`` com timeout no Windows caso o
    Job Object não esteja disponível ou falhe, e aguarda ``proc.wait()`` quando ``proc`` é informado.
    """
    resolved_pid = pid if pid is not None else getattr(proc, "pid", None)
    if not isinstance(resolved_pid, int):
        resolved_pid = 0

    terminated_via_job = False
    if job_object is not None:
        try:
            terminated_via_job = bool(job_object.terminate(1))
        except Exception:
            terminated_via_job = False
        finally:
            try:
                job_object.close()
            except Exception:
                pass

    if not terminated_via_job:
        if os.name == "nt":
            if resolved_pid > 0:
                _taskkill_tree(resolved_pid, timeout=taskkill_timeout)
            elif proc is not None:
                try:
                    proc.kill()
                except Exception:
                    pass
        else:
            sig = signal.SIGKILL if force else signal.SIGTERM
            if resolved_pid > 0:
                _posix_kill_tree(resolved_pid, sig)
            elif proc is not None:
                try:
                    proc.kill() if force else proc.terminate()
                except Exception:
                    pass

    if proc is not None and wait_timeout > 0 and hasattr(proc, "wait"):
        try:
            proc.wait(timeout=wait_timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                if resolved_pid > 0:
                    _taskkill_tree(resolved_pid, timeout=taskkill_timeout)
                try:
                    proc.kill()
                except Exception:
                    pass
            else:
                if resolved_pid > 0:
                    _posix_kill_tree(resolved_pid, signal.SIGKILL)
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                proc.wait(timeout=2.0)
            except Exception:
                pass
        except Exception:
            pass


def run_silent_tree(
    cmd: Any,
    *,
    timeout: float | None = None,
    check: bool = False,
    capture_output: bool = False,
    **kwargs: Any,
) -> subprocess.CompletedProcess[Any]:
    """Executa comando sob Job Object (Windows) ou nova sessão (POSIX), matando toda a árvore em timeout/erro."""
    popen_kwargs = dict(kwargs)
    if capture_output:
        popen_kwargs.setdefault("stdout", subprocess.PIPE)
        popen_kwargs.setdefault("stderr", subprocess.PIPE)
    if os.name != "nt":
        popen_kwargs.setdefault("start_new_session", True)

    proc = popen_silent(cmd, **popen_kwargs)
    job_obj = assign_process_to_new_job(proc)
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        terminate_process_tree(proc, job_obj, wait_timeout=5.0, force=True)
        try:
            proc.communicate(timeout=1.0)
        except Exception:
            pass
        raise
    except BaseException:
        terminate_process_tree(proc, job_obj, wait_timeout=5.0, force=True)
        raise
    finally:
        if job_obj is not None:
            job_obj.close()

    returncode = proc.returncode if proc.returncode is not None else 0
    if check and returncode != 0:
        raise subprocess.CalledProcessError(returncode, cmd, output=stdout, stderr=stderr)
    return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)
