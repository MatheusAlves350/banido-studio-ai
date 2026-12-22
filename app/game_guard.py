"""
Proteção de desempenho durante partidas/gravações (D4).

- Reduz a prioridade de CPU do worker (BELOW_NORMAL_PRIORITY_CLASS no Windows / nice +10 no Linux)
  para nunca engasgar o jogo nem o Discord.
- Detecta automaticamente gravações ativas do OBS em OBS_RECORDINGS_DIR (zero configuração —
  não exige WebSocket do OBS) e processos opcionais listados em BANIDO_PAUSE_PROCESSES.
- Pausa o processamento de forma segura ENTRE blocos de 5 minutos (respeitando checkpoints JSON)
  e retoma sozinho ao fim da gravação/jogo — ou imediatamente quando o usuário clica em
  "Continuar mesmo assim" (criando force_resume.flag).
"""
import ctypes
import os
import subprocess
import time
from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
OBS_RECORDING_EXTENSIONS = frozenset({".mkv", ".mp4", ".ts", ".mov", ".flv"})
OBS_SCAN_MAX_DEPTH = 3

TH32CS_SNAPPROCESS = 0x00000002
MAX_PATH = 260
MONITOR_DEFAULTTONEAREST = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
QUNS_RUNNING_D3D_FULL_SCREEN = 3

_FULLSCREEN_IGNORED_PROCESSES = frozenset({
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
})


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


def _configure_win32_fn(
    fn: Any,
    argtypes: Optional[list[Any]] = None,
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
            handle = ctypes.windll.kernel32.GetCurrentProcess()
            return bool(ctypes.windll.kernel32.SetPriorityClass(handle, BELOW_NORMAL_PRIORITY_CLASS))
        if hasattr(os, "nice"):
            os.nice(10)
            return True
    except Exception:
        return False
    return False


def detect_active_obs_recording(
    obs_dir: Path,
    exclude_path: Optional[Path] = None,
    recent_sec: float = 15.0,
    now: Optional[float] = None,
    max_depth: int = OBS_SCAN_MAX_DEPTH,
) -> Optional[str]:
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
        res = subprocess.run(
            ["ps", "-eo", "comm="],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=3,
        )
        if res.returncode != 0:
            return set()
        return {ln.strip().lower() for ln in (res.stdout or "").splitlines() if ln.strip()}
    except Exception:
        return set()


def detect_watched_process(process_names: Iterable[str]) -> Optional[str]:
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


def _get_windows_process_name(pid: int) -> Optional[str]:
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
        proc_name = _get_windows_process_name(int(pid.value))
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
        state = ctypes.c_int(0)
        hr = ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
        if hr == 0 and state.value == QUNS_RUNNING_D3D_FULL_SCREEN:
            return True
    except Exception:
        pass
    return _detect_windows_borderless_fullscreen()


def detect_pause_reason(
    obs_dir: Path,
    exclude_path: Optional[Path] = None,
    watched_processes: Optional[Iterable[str]] = None,
    recent_sec: float = 15.0,
) -> Optional[str]:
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
    exclude_path: Optional[Path] = None,
    watched_processes: Optional[Iterable[str]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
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
