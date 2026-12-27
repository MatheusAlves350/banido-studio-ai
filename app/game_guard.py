"""
Proteção de desempenho durante partidas/gravações (D4).

- Reduz a prioridade de CPU do worker (BELOW_NORMAL_PRIORITY_CLASS no Windows)
  para nunca engasgar o jogo nem o Discord.
- Detecta automaticamente gravações ativas do OBS em OBS_RECORDINGS_DIR (zero configuração —
  não exige WebSocket do OBS) e processos opcionais listados em BANIDO_PAUSE_PROCESSES.
- Pausa o processamento de forma segura ENTRE blocos de 5 minutos (respeitando checkpoints JSON)
  e retoma sozinho ao fim da gravação/jogo — ou imediatamente quando o usuário clica em
  "Continuar mesmo assim" (criando force_resume.flag).
"""

import ctypes
import os
import time
from collections import deque
from pathlib import Path
from typing import Any
from collections.abc import Callable, Iterable


BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
OBS_RECORDING_EXTENSIONS = frozenset({".mkv", ".mp4", ".ts", ".mov", ".flv"})
OBS_SCAN_MAX_DEPTH = 3

TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260
MONITOR_DEFAULTTONEAREST = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
QUNS_RUNNING_D3D_FULL_SCREEN = 3

FILE_READ_ATTRIBUTES = 0x00000080
FILE_SHARE_READ = 0x00000001
OPEN_EXISTING = 3
FILE_ATTRIBUTE_NORMAL = 0x00000080
ERROR_SHARING_VIOLATION = 32
_WINDOWS_TICK = 10_000_000
_SEC_TO_UNIX_EPOCH = 11_644_473_600
_UWP_HOST_PROCESS = "applicationframehost.exe"
_UWP_CORE_WINDOW_CLASS = "Windows.UI.Core.CoreWindow"
_ENUM_WINDOWS_PROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    ctypes.c_int,
    ctypes.c_void_p,
    ctypes.c_void_p,
)

_FULLSCREEN_IGNORED_PROCESSES = frozenset(
    {
        # Shell e sistema do Windows
        "explorer.exe",
        "shellexperiencehost.exe",
        "searchhost.exe",
        "searchapp.exe",
        "searchui.exe",
        "startmenuexperiencehost.exe",
        "lockapp.exe",
        "logonui.exe",
        "dwm.exe",
        "applicationframehost.exe",
        "systemsettings.exe",
        "taskmgr.exe",
        "screensketch.exe",
        "snippingtool.exe",
        "mstsc.exe",
        # Navegadores
        "chrome.exe",
        "msedge.exe",
        "firefox.exe",
        "brave.exe",
        "opera.exe",
        "opera_gx.exe",
        "vivaldi.exe",
        "arc.exe",
        "waterfox.exe",
        "librewolf.exe",
        "zen.exe",
        "iexplore.exe",
        # Reprodutores de mídia e apps comuns em tela cheia
        "vlc.exe",
        "mpv.exe",
        "mpc-hc.exe",
        "mpc-hc64.exe",
        "mpc-be.exe",
        "mpc-be64.exe",
        "potplayermini.exe",
        "potplayermini64.exe",
        "wmplayer.exe",
        "video.ui.exe",
        "microsoft.media.player.exe",
        "spotify.exe",
        "discord.exe",
        "obs64.exe",
        "obs32.exe",
        "powerpnt.exe",
        "code.exe",
        "windowsterminal.exe",
    }
)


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


class _RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("rcMonitor", _RECT),
        ("rcWork", _RECT),
        ("dwFlags", ctypes.c_uint32),
    ]


class _FILETIME(ctypes.Structure):
    _fields_ = [
        ("dwLowDateTime", ctypes.c_uint32),
        ("dwHighDateTime", ctypes.c_uint32),
    ]


class _BY_HANDLE_FILE_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("dwFileAttributes", ctypes.c_uint32),
        ("ftCreationTime", _FILETIME),
        ("ftLastAccessTime", _FILETIME),
        ("ftLastWriteTime", _FILETIME),
        ("dwVolumeSerialNumber", ctypes.c_uint32),
        ("nFileSizeHigh", ctypes.c_uint32),
        ("nFileSizeLow", ctypes.c_uint32),
        ("nNumberOfLinks", ctypes.c_uint32),
        ("nFileIndexHigh", ctypes.c_uint32),
        ("nFileIndexLow", ctypes.c_uint32),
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


def lower_current_process_priority() -> bool:
    """Coloca o processo atual em prioridade abaixo do normal para priorizar o jogo/sistema."""
    try:
        if os.name == "nt":
            kernel32 = ctypes.windll.kernel32
            get_current_process = _configure_win32_fn(
                kernel32.GetCurrentProcess,
                argtypes=[],
                restype=ctypes.c_void_p,
            )
            set_priority_class = _configure_win32_fn(
                kernel32.SetPriorityClass,
                argtypes=[ctypes.c_void_p, ctypes.c_uint32],
                restype=ctypes.c_int,
            )
            handle = get_current_process()
            return bool(set_priority_class(handle, BELOW_NORMAL_PRIORITY_CLASS))
    except Exception:
        return False
    return False


def _filetime_to_unix_timestamp(ft: _FILETIME) -> float | None:
    """Converte FILETIME (intervalos de 100ns desde 1601-01-01 UTC) para timestamp Unix."""
    ticks = (int(ft.dwHighDateTime) << 32) | int(ft.dwLowDateTime)
    if ticks <= 0:
        return None
    return (ticks / _WINDOWS_TICK) - _SEC_TO_UNIX_EPOCH


def _load_kernel32_with_last_error() -> Any | None:
    """Carrega ``kernel32`` via ``ctypes.WinDLL(..., use_last_error=True)`` com fallback para ``ctypes.windll``."""
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is not None:
        try:
            return win_dll("kernel32", use_last_error=True)
        except Exception:
            return None
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    return getattr(windll, "kernel32", None)


def _probe_windows_active_obs_file(file_path: Path, *, now: float, recent_sec: float) -> bool:
    """
    Sonda um arquivo candidato de vídeo no Windows via CreateFileW sem leitura de conteúdo
    e sem FILE_SHARE_WRITE:
    - ERROR_SHARING_VIOLATION indica handle de escrita ativo (ex.: OBS gravando em NTFS).
    - Se abrir com sucesso, consulta metadados ativos via GetFileInformationByHandle
      (ignorando o cache de diretório do NTFS) e fecha o handle em `finally`.
    """
    try:
        kernel32 = _load_kernel32_with_last_error()
        if kernel32 is None:
            return False
        create_file = _configure_win32_fn(
            kernel32.CreateFileW,
            argtypes=[
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
            ],
            restype=ctypes.c_void_p,
        )
        get_file_info = _configure_win32_fn(
            kernel32.GetFileInformationByHandle,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        close_handle = _configure_win32_fn(
            kernel32.CloseHandle,
            argtypes=[ctypes.c_void_p],
            restype=ctypes.c_int,
        )

        set_last_error = getattr(ctypes, "set_last_error", None)
        if set_last_error is not None:
            try:
                set_last_error(0)
            except Exception:
                pass

        handle = create_file(
            str(file_path),
            FILE_READ_ATTRIBUTES,
            FILE_SHARE_READ,
            None,
            OPEN_EXISTING,
            FILE_ATTRIBUTE_NORMAL,
            None,
        )
        if not handle or handle in (-1, INVALID_HANDLE_VALUE):
            get_last_error_fn = getattr(ctypes, "get_last_error", None)
            if get_last_error_fn is not None:
                err_code = int(get_last_error_fn())
            else:
                k32_get_last_error = _configure_win32_fn(
                    kernel32.GetLastError,
                    argtypes=[],
                    restype=ctypes.c_uint32,
                )
                err_code = int(k32_get_last_error())
            return err_code == ERROR_SHARING_VIOLATION

        try:
            file_info = _BY_HANDLE_FILE_INFORMATION()
            if get_file_info(handle, ctypes.byref(file_info)):
                live_mtime = _filetime_to_unix_timestamp(file_info.ftLastWriteTime)
                if live_mtime is not None:
                    live_age = now - live_mtime
                    if -2.0 <= live_age <= recent_sec:
                        return True
        finally:
            try:
                close_handle(handle)
            except Exception:
                pass
        return False
    except Exception:
        return False


def detect_active_obs_recording(
    obs_dir: Path,
    exclude_path: Path | None = None,
    recent_sec: float = 15.0,
    now: float | None = None,
    max_depth: int = OBS_SCAN_MAX_DEPTH,
) -> str | None:
    """
    Detecta se há um arquivo de gravação do OBS (.mkv, .mp4, .ts, .mov, .flv) sendo gravado
    neste momento em `obs_dir` ou subpastas (até `max_depth`), modificado nos últimos
    `recent_sec` segundos, ignorando arquivos/diretórios ocultos e o próprio vídeo em processamento.
    """
    if not obs_dir or not obs_dir.exists() or max_depth < 0:
        return None
    cur_now = time.time() if now is None else now
    excluded_resolved = None
    if exclude_path is not None:
        try:
            excluded_resolved = exclude_path.resolve()
        except Exception:
            excluded_resolved = exclude_path

    queue: deque[tuple[Path, int]] = deque([(obs_dir, 0)])
    while queue:
        current_dir, depth = queue.popleft()
        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    if entry.name.startswith("."):
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if depth < max_depth:
                                queue.append((Path(entry.path), depth + 1))
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                    except OSError:
                        continue

                    if Path(entry.name).suffix.lower() not in OBS_RECORDING_EXTENSIONS:
                        continue

                    entry_path = Path(entry.path)
                    if excluded_resolved is not None:
                        try:
                            if entry_path.resolve() == excluded_resolved:
                                continue
                        except Exception:
                            if entry_path == excluded_resolved:
                                continue

                    if os.name == "nt" and _probe_windows_active_obs_file(
                        entry_path, now=cur_now, recent_sec=recent_sec
                    ):
                        return entry.name

                    try:
                        age = cur_now - entry.stat(follow_symlinks=False).st_mtime
                    except OSError:
                        continue
                    if -2.0 <= age <= recent_sec:
                        return entry.name
        except OSError:
            continue
    return None


def _enumerate_windows_processes() -> dict[int, str]:
    """Enumera processos ativos no Windows (pid -> nome em minúsculas) via Toolhelp32."""
    try:
        kernel32 = ctypes.windll.kernel32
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


def _list_running_process_names() -> set[str]:
    try:
        if os.name == "nt":
            return set(_enumerate_windows_processes().values())
        return set()
    except Exception:
        return set()


def detect_watched_process(process_names: Iterable[str]) -> str | None:
    targets = [str(n or "").strip() for n in process_names if str(n or "").strip()]
    if not targets:
        return None
    running = _list_running_process_names()
    if not running:
        return None
    for t in targets:
        tl = t.lower()
        if (
            tl in running
            or (tl.endswith(".exe") and len(tl) > 4 and tl[:-4] in running)
            or (not tl.endswith(".exe") and f"{tl}.exe" in running)
        ):
            return t
    return None


def _get_windows_process_name(pid: int) -> str | None:
    """Obtém o nome do executável (em minúsculas) para o PID informado no Windows."""
    if pid <= 0:
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        open_process = _configure_win32_fn(
            kernel32.OpenProcess,
            argtypes=[ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32],
            restype=ctypes.c_void_p,
        )
        query_image = _configure_win32_fn(
            kernel32.QueryFullProcessImageNameW,
            argtypes=[ctypes.c_void_p, ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        close_handle = _configure_win32_fn(
            kernel32.CloseHandle,
            argtypes=[ctypes.c_void_p],
            restype=ctypes.c_int,
        )

        handle = open_process(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
        if handle and handle not in (-1, INVALID_HANDLE_VALUE):
            try:
                buf_len = ctypes.c_uint32(1024)
                buf = ctypes.create_unicode_buffer(buf_len.value)
                if query_image(handle, 0, buf, ctypes.byref(buf_len)) and buf.value:
                    name = os.path.basename(buf.value.replace("\\", "/")).strip().lower()
                    if name:
                        return name
            finally:
                try:
                    close_handle(handle)
                except Exception:
                    pass
    except Exception:
        pass

    return _enumerate_windows_processes().get(pid)


def _resolve_uwp_child_process_name(hwnd: Any, host_pid: int) -> str | None:
    """
    Para janelas hospedadas por `applicationframehost.exe`, enumera janelas filhas
    procurando `Windows.UI.Core.CoreWindow` com PID diferente do host e retorna
    o nome real do executável filho (em minúsculas), ou None.
    """
    try:
        user32 = ctypes.windll.user32
        enum_child_windows = _configure_win32_fn(
            user32.EnumChildWindows,
            argtypes=[ctypes.c_void_p, _ENUM_WINDOWS_PROC, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        get_class_name = _configure_win32_fn(
            user32.GetClassNameW,
            argtypes=[ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int],
            restype=ctypes.c_int,
        )
        get_window_pid = _configure_win32_fn(
            user32.GetWindowThreadProcessId,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_uint32,
        )

        found_pid: int | None = None

        def _on_child(child_hwnd: Any, _lparam: Any) -> int:
            nonlocal found_pid
            try:
                class_buf = ctypes.create_unicode_buffer(256)
                class_len = get_class_name(child_hwnd, class_buf, len(class_buf))
                if not class_len or class_buf.value != _UWP_CORE_WINDOW_CLASS:
                    return 1
                child_pid = ctypes.c_uint32(0)
                get_window_pid(child_hwnd, ctypes.byref(child_pid))
                pid_val = int(child_pid.value)
                if pid_val > 0 and pid_val != host_pid:
                    found_pid = pid_val
                    return 0
            except Exception:
                return 1
            return 1

        callback = _ENUM_WINDOWS_PROC(_on_child)
        enum_child_windows(hwnd, callback, 0)
        if found_pid is None:
            return None
        return _get_windows_process_name(found_pid)
    except Exception:
        return None


def _detect_windows_borderless_fullscreen() -> bool:
    """
    Verifica se a janela em primeiro plano cobre integralmente o monitor e pertence
    a um processo não excluído (ignorando shell do Windows, navegadores e reprodutores).
    """
    try:
        user32 = ctypes.windll.user32
        get_foreground = _configure_win32_fn(user32.GetForegroundWindow, argtypes=[], restype=ctypes.c_void_p)
        get_window_rect = _configure_win32_fn(
            user32.GetWindowRect,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        monitor_from_window = _configure_win32_fn(
            user32.MonitorFromWindow,
            argtypes=[ctypes.c_void_p, ctypes.c_uint32],
            restype=ctypes.c_void_p,
        )
        get_monitor_info = _configure_win32_fn(
            user32.GetMonitorInfoW,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_int,
        )
        get_window_pid = _configure_win32_fn(
            user32.GetWindowThreadProcessId,
            argtypes=[ctypes.c_void_p, ctypes.c_void_p],
            restype=ctypes.c_uint32,
        )

        hwnd = get_foreground()
        if not hwnd:
            return False

        win_rect = _RECT()
        if not get_window_rect(hwnd, ctypes.byref(win_rect)):
            return False

        monitor = monitor_from_window(hwnd, MONITOR_DEFAULTTONEAREST)
        if not monitor:
            return False

        mon_info = _MONITORINFO()
        mon_info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not get_monitor_info(monitor, ctypes.byref(mon_info)):
            return False

        mon = mon_info.rcMonitor
        if mon.right <= mon.left or mon.bottom <= mon.top:
            return False
        if not (
            win_rect.left <= mon.left
            and win_rect.top <= mon.top
            and win_rect.right >= mon.right
            and win_rect.bottom >= mon.bottom
        ):
            return False

        pid = ctypes.c_uint32(0)
        get_window_pid(hwnd, ctypes.byref(pid))
        top_pid = int(pid.value)
        proc_name = _get_windows_process_name(top_pid)
        if not proc_name:
            return False
        if proc_name == _UWP_HOST_PROCESS:
            proc_name = _resolve_uwp_child_process_name(hwnd, top_pid)
            if not proc_name:
                return False
        if proc_name in _FULLSCREEN_IGNORED_PROCESSES or f"{proc_name}.exe" in _FULLSCREEN_IGNORED_PROCESSES:
            return False
        return True
    except Exception:
        return False


def detect_windows_fullscreen_game() -> bool:
    """
    Usa APIs nativas do Windows para detectar jogos em tela cheia exclusiva
    (shell32.SHQueryUserNotificationState == QUNS_RUNNING_D3D_FULL_SCREEN) e jogos
    em janela sem bordas em primeiro plano (geometria da janela vs monitor),
    filtrando processos do sistema, navegadores e reprodutores comuns.
    """
    if os.name != "nt":
        return False
    try:
        query_notification_state = _configure_win32_fn(
            ctypes.windll.shell32.SHQueryUserNotificationState,
            argtypes=[ctypes.c_void_p],
            restype=ctypes.c_int32,
        )
        state = ctypes.c_int(0)
        hr = query_notification_state(ctypes.byref(state))
        if hr == 0 and state.value == QUNS_RUNNING_D3D_FULL_SCREEN:
            return True
    except Exception:
        pass
    return _detect_windows_borderless_fullscreen()


def detect_pause_reason(
    obs_dir: Path,
    exclude_path: Path | None = None,
    watched_processes: Iterable[str] | None = None,
    recent_sec: float = 15.0,
) -> str | None:
    """Retorna motivo legível para pausar (OBS gravando, jogo D3D tela cheia ou processo vigiado), ou None."""
    rec_name = detect_active_obs_recording(obs_dir, exclude_path=exclude_path, recent_sec=recent_sec)
    if rec_name:
        return f"gravação ativa do OBS ({rec_name})"
    if detect_windows_fullscreen_game():
        return "jogo em tela cheia detectado pelo Windows (Modo Jogo/D3D)"
    if watched_processes:
        proc = detect_watched_process(watched_processes)
        if proc:
            return f"jogo/processo aberto ({proc})"
    return None


def wait_while_paused(
    obs_dir: Path,
    resume_flag_path: Path,
    exclude_path: Path | None = None,
    watched_processes: Iterable[str] | None = None,
    progress_cb: Callable[[str], None] | None = None,
    poll_sec: float = 5.0,
    recent_sec: float = 15.0,
) -> bool:
    """
    Chamado entre blocos de 5 minutos. Se houver gravação ativa do OBS ou processo vigiado
    e `resume_flag_path` não existir, aguarda até o fim da gravação/jogo ou override manual.
    Retorna True se chegou a pausar, False se seguiu direto.
    """
    if resume_flag_path.exists():
        return False

    reason = detect_pause_reason(
        obs_dir, exclude_path=exclude_path, watched_processes=watched_processes, recent_sec=recent_sec
    )
    if not reason:
        return False

    msg = f"⏸️ Pausado: {reason}. Retoma automaticamente ao encerrar (ou clique em Continuar mesmo assim)."
    print(f"[GAME GUARD] {msg}", flush=True)
    if progress_cb:
        progress_cb(msg)

    while True:
        time.sleep(poll_sec)
        if resume_flag_path.exists():
            print("[GAME GUARD] ▶️ Override manual recebido — retomando processamento imediatamente!", flush=True)
            return True
        cur_reason = detect_pause_reason(
            obs_dir, exclude_path=exclude_path, watched_processes=watched_processes, recent_sec=recent_sec
        )
        if not cur_reason:
            print("[GAME GUARD] ▶️ Gravação/jogo encerrado — retomando processamento automaticamente!", flush=True)
            return True
