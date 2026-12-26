import ctypes
import os
import re
import time
from types import SimpleNamespace


class _OsNT:
    """os com name="nt" só para o módulo testado; mudar os.name global quebra o pathlib no Linux."""

    name = "nt"

    def __getattr__(self, attr):
        return getattr(os, attr)


def test_detect_active_obs_recording_ignores_old_hidden_and_excluded(tmp_path):
    from app.game_guard import detect_active_obs_recording

    now = time.time()
    current = tmp_path / "atual.mkv"
    current.write_bytes(b"0")
    os.utime(current, (now, now))

    hidden = tmp_path / ".temp.mkv"
    hidden.write_bytes(b"0")
    os.utime(hidden, (now, now))

    old = tmp_path / "antiga.mkv"
    old.write_bytes(b"0")
    os.utime(old, (now - 120, now - 120))

    assert detect_active_obs_recording(tmp_path, exclude_path=current, recent_sec=15.0, now=now) is None

    active = tmp_path / "gravando_agora.mkv"
    active.write_bytes(b"0")
    os.utime(active, (now - 2, now - 2))
    assert detect_active_obs_recording(tmp_path, exclude_path=current, recent_sec=15.0, now=now) == "gravando_agora.mkv"


def test_detect_active_obs_recording_supports_formats_subfolders_and_depth_limit(tmp_path):
    from app.game_guard import detect_active_obs_recording

    now = time.time()

    # Ignora extensões não suportadas e pastas ocultas
    ignored_txt = tmp_path / "notas.txt"
    ignored_txt.write_bytes(b"0")
    os.utime(ignored_txt, (now, now))

    hidden_dir = tmp_path / ".oculto"
    hidden_dir.mkdir()
    hidden_mp4 = hidden_dir / "rec.mp4"
    hidden_mp4.write_bytes(b"0")
    os.utime(hidden_mp4, (now, now))

    # Pasta além do limite de profundidade (profundidade 4 > padrão 3)
    too_deep = tmp_path / "n1" / "n2" / "n3" / "n4"
    too_deep.mkdir(parents=True)
    deep_file = too_deep / "profundo.mp4"
    deep_file.write_bytes(b"0")
    os.utime(deep_file, (now, now))

    assert detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) is None

    # Arquivo .mp4 em subpasta dentro do limite (profundidade 2)
    sub_dir = tmp_path / "Valorant" / "2026-12"
    sub_dir.mkdir(parents=True)
    mp4_rec = sub_dir / "hybrid_rec.mp4"
    mp4_rec.write_bytes(b"0")
    os.utime(mp4_rec, (now - 1, now - 1))

    assert detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) == "hybrid_rec.mp4"
    # Respeita exclude_path mesmo em subpasta
    assert detect_active_obs_recording(tmp_path, exclude_path=mp4_rec, recent_sec=15.0, now=now) is None

    # Detecta também .ts, .mov e .flv
    for ext in (".ts", ".mov", ".flv"):
        rec = sub_dir / f"captura{ext}"
        rec.write_bytes(b"0")
        os.utime(rec, (now - 1, now - 1))
        assert detect_active_obs_recording(tmp_path, exclude_path=mp4_rec, recent_sec=15.0, now=now) == rec.name
        rec.unlink()


def test_detect_watched_process(monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg, "_list_running_process_names", lambda: {"obs64.exe", "cs2.exe", "eldenring"})
    assert gg.detect_watched_process(["valorant.exe"]) is None
    assert gg.detect_watched_process(["valorant.exe", "CS2.exe"]) == "CS2.exe"
    assert gg.detect_watched_process(["cs2"]) == "cs2"
    assert gg.detect_watched_process(["eldenring.exe"]) == "eldenring.exe"


def _make_win32_mock(
    processes: list[tuple[int, str]],
    *,
    quns_state: int = 5,
    quns_hr: int = 0,
    hwnd: int = 1001,
    win_rect: tuple[int, int, int, int] = (0, 0, 1920, 1080),
    mon_rect: tuple[int, int, int, int] = (0, 0, 1920, 1080),
    fg_pid: int = 4242,
    fg_image_path: str | None = r"C:\Games\cs2.exe",
    open_process_handle: int = 777,
    snapshot_handle: int = 555,
    pid_image_paths: dict[int, str] | None = None,
    child_windows: list[tuple[int, str, int]] | None = None,
):
    closed_handles: list[int] = []
    iter_state = {"idx": 0}
    handle_to_pid: dict[int, int] = {}
    next_proc_handle = {"val": open_process_handle}
    child_map = {ch_hwnd: (cls_name, ch_pid) for ch_hwnd, cls_name, ch_pid in (child_windows or [])}

    def CreateToolhelp32Snapshot(flags, pid):
        iter_state["idx"] = 0
        return snapshot_handle

    def Process32FirstW(handle, entry_ptr):
        if handle != snapshot_handle or not processes:
            return 0
        entry = entry_ptr._obj
        assert entry.dwSize == ctypes.sizeof(entry)
        entry.th32ProcessID, entry.szExeFile = processes[0]
        iter_state["idx"] = 1
        return 1

    def Process32NextW(handle, entry_ptr):
        idx = iter_state["idx"]
        if handle != snapshot_handle or idx >= len(processes):
            return 0
        entry = entry_ptr._obj
        entry.th32ProcessID, entry.szExeFile = processes[idx]
        iter_state["idx"] = idx + 1
        return 1

    def OpenProcess(access, inherit, pid):
        if pid_image_paths is not None:
            if pid not in pid_image_paths:
                return 0
            h = next_proc_handle["val"]
            next_proc_handle["val"] += 1
            handle_to_pid[h] = pid
            return h
        if pid != fg_pid:
            return 0
        return open_process_handle

    def QueryFullProcessImageNameW(handle, flags, buf, size_ptr):
        if not handle:
            return 0
        if pid_image_paths is not None:
            pid = handle_to_pid.get(handle)
            img = pid_image_paths.get(pid) if pid is not None else None
        else:
            img = fg_image_path
        if not img:
            return 0
        buf.value = img
        size_ptr._obj.value = len(img)
        return 1

    def CloseHandle(handle):
        closed_handles.append(handle)
        return 1

    def SHQueryUserNotificationState(state_ptr):
        state_ptr._obj.value = quns_state
        return quns_hr

    def GetForegroundWindow():
        return hwnd

    def GetWindowRect(h, rect_ptr):
        if not h:
            return 0
        r = rect_ptr._obj
        r.left, r.top, r.right, r.bottom = win_rect
        return 1

    def MonitorFromWindow(h, flags):
        return 2002 if h else 0

    def GetMonitorInfoW(mon, info_ptr):
        if not mon:
            return 0
        info = info_ptr._obj
        assert info.cbSize == ctypes.sizeof(info)
        info.rcMonitor.left, info.rcMonitor.top, info.rcMonitor.right, info.rcMonitor.bottom = mon_rect
        return 1

    def GetWindowThreadProcessId(h, pid_ptr):
        if h in child_map:
            pid_ptr._obj.value = child_map[h][1]
        else:
            pid_ptr._obj.value = fg_pid
        return 1

    def EnumChildWindows(parent_hwnd, callback, lparam):
        if parent_hwnd != hwnd:
            return 1
        for ch_hwnd, _cls_name, _ch_pid in child_windows or []:
            if not callback(ch_hwnd, lparam):
                break
        return 1

    def GetClassNameW(h, buf, max_count):
        if h not in child_map:
            return 0
        cls_name = child_map[h][0]
        buf.value = cls_name[: max_count - 1]
        return len(buf.value)

    kernel32 = SimpleNamespace(
        CreateToolhelp32Snapshot=CreateToolhelp32Snapshot,
        Process32FirstW=Process32FirstW,
        Process32NextW=Process32NextW,
        OpenProcess=OpenProcess,
        QueryFullProcessImageNameW=QueryFullProcessImageNameW,
        CloseHandle=CloseHandle,
    )
    shell32 = SimpleNamespace(SHQueryUserNotificationState=SHQueryUserNotificationState)
    user32 = SimpleNamespace(
        GetForegroundWindow=GetForegroundWindow,
        GetWindowRect=GetWindowRect,
        MonitorFromWindow=MonitorFromWindow,
        GetMonitorInfoW=GetMonitorInfoW,
        GetWindowThreadProcessId=GetWindowThreadProcessId,
        EnumChildWindows=EnumChildWindows,
        GetClassNameW=GetClassNameW,
    )
    return SimpleNamespace(kernel32=kernel32, shell32=shell32, user32=user32), closed_handles


def test_list_running_process_names_win32_unicode_without_tasklist(monkeypatch):
    from app import game_guard as gg

    fake_windll, closed = _make_win32_mock(
        [
            (101, "CS2.exe"),
            (202, "Ação_Jogo_Ü.exe"),
            (303, "obs64.exe"),
        ]
    )
    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)
    monkeypatch.setattr(
        "subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("tasklist não deve ser chamado")),
    )

    names = gg._list_running_process_names()
    assert names == {"cs2.exe", "ação_jogo_ü.exe", "obs64.exe"}
    assert 555 in closed


def test_list_running_process_names_win32_invalid_handle_returns_empty(monkeypatch):
    from app import game_guard as gg

    fake_windll, closed = _make_win32_mock([], snapshot_handle=gg.INVALID_HANDLE_VALUE)
    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)

    assert gg._list_running_process_names() == set()
    assert closed == []


def test_detect_windows_fullscreen_game_d3d_and_borderless(monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg, "os", _OsNT())

    # 1. D3D exclusivo (QUNS_RUNNING_D3D_FULL_SCREEN = 3)
    fake_d3d, _ = _make_win32_mock([], quns_state=3, hwnd=0)
    monkeypatch.setattr(gg.ctypes, "windll", fake_d3d, raising=False)
    assert gg.detect_windows_fullscreen_game() is True

    # 2. Jogo DX12/Vulkan em janela sem bordas cobrindo o monitor inteiro
    fake_borderless, closed = _make_win32_mock(
        [(4242, "cs2.exe")],
        quns_state=5,
        win_rect=(0, 0, 1920, 1080),
        mon_rect=(0, 0, 1920, 1080),
        fg_pid=4242,
        fg_image_path=r"C:\Program Files\Steam\cs2.exe",
    )
    monkeypatch.setattr(gg.ctypes, "windll", fake_borderless, raising=False)
    assert gg.detect_windows_fullscreen_game() is True
    assert 777 in closed

    # 3. Fallback para Toolhelp32 quando OpenProcess falha por permissão (ex.: anti-cheat)
    fake_fallback, closed_fb = _make_win32_mock(
        [(4242, "VALORANT-Win64-Shipping.exe")],
        quns_state=5,
        open_process_handle=0,
        fg_pid=4242,
    )
    monkeypatch.setattr(gg.ctypes, "windll", fake_fallback, raising=False)
    assert gg.detect_windows_fullscreen_game() is True
    assert 555 in closed_fb

    # 4. Janela menor que o monitor (modo janela / maximizada com barra de tarefas) -> False
    fake_windowed, _ = _make_win32_mock(
        [(4242, "cs2.exe")],
        quns_state=5,
        win_rect=(0, 0, 1920, 1040),
        mon_rect=(0, 0, 1920, 1080),
    )
    monkeypatch.setattr(gg.ctypes, "windll", fake_windowed, raising=False)
    assert gg.detect_windows_fullscreen_game() is False


def test_detect_windows_fullscreen_game_ignores_shell_browsers_and_players(monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg, "os", _OsNT())

    for ignored in (
        r"C:\Windows\explorer.exe",
        r"C:\Windows\SystemApps\ShellExperienceHost.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\VideoLAN\VLC\vlc.exe",
    ):
        fake_windll, _ = _make_win32_mock([], quns_state=5, fg_image_path=ignored)
        monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)
        assert gg.detect_windows_fullscreen_game() is False, f"Deveria ignorar {ignored}"


def test_detect_windows_fullscreen_game_handles_win32_errors_safely(monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.setattr(gg.ctypes, "windll", SimpleNamespace(), raising=False)
    assert gg.detect_windows_fullscreen_game() is False


def test_detect_pause_reason_windows_fullscreen_game(tmp_path, monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg, "detect_windows_fullscreen_game", lambda: True)
    reason = gg.detect_pause_reason(tmp_path)
    assert reason and "Windows" in reason


def test_wait_while_paused_resumes_on_flag_and_when_recording_stops(tmp_path, monkeypatch):
    from app import game_guard as gg

    flag = tmp_path / "force_resume.flag"
    msgs = []
    ticks = {"n": 0}

    monkeypatch.setattr(gg, "detect_pause_reason", lambda *a, **kw: "gravação ativa do OBS (rec.mkv)")

    def fake_sleep(_sec):
        ticks["n"] += 1
        if ticks["n"] == 2:
            flag.write_text("1", encoding="utf-8")

    monkeypatch.setattr(gg.time, "sleep", fake_sleep)
    paused = gg.wait_while_paused(tmp_path, flag, progress_cb=msgs.append, poll_sec=0.01)
    assert paused is True
    assert ticks["n"] == 2
    assert msgs and "Pausado" in msgs[0]
    # Com a flag já presente, não pausa de novo
    assert gg.wait_while_paused(tmp_path, flag, poll_sec=0.01) is False


def test_resume_override_endpoint_requires_token_and_creates_flag(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as m
    from app.routers import processing

    monkeypatch.setattr(processing, "TEMP_DIR", tmp_path)
    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)

    assert client.post("/api/process/42/resume-override").status_code == 403
    r = client.post("/api/process/42/resume-override", headers={"X-Banido-Token": token})
    assert r.status_code == 200 and r.json()["success"] is True
    assert (tmp_path / "video_42_work" / "force_resume.flag").exists()


def _unix_ts_to_filetime_parts(ts: float) -> tuple[int, int]:
    from app import game_guard as gg

    ticks = int((ts + gg._SEC_TO_UNIX_EPOCH) * gg._WINDOWS_TICK)
    return ticks & 0xFFFFFFFF, (ticks >> 32) & 0xFFFFFFFF


def test_detect_active_obs_recording_ntfs_sharing_violation_and_release(tmp_path, monkeypatch):
    from app import game_guard as gg

    now = time.time()
    rec = tmp_path / "sessao_longa.mkv"
    rec.write_bytes(b"0")
    # Simula st_mtime congelado no cache de diretório NTFS há 10 minutos (> 15s)
    os.utime(rec, (now - 600, now - 600))

    calls: list[tuple] = []
    closed_handles: list[int] = []
    state = {"locked": True}

    def CreateFileW(path, access, share_mode, sec_attrs, disp, flags, template):
        calls.append((path, access, share_mode, sec_attrs, disp, flags, template))
        if state["locked"]:
            return gg.INVALID_HANDLE_VALUE
        return 901

    def GetLastError():
        return gg.ERROR_SHARING_VIOLATION if state["locked"] else 0

    def GetFileInformationByHandle(handle, info_ptr):
        assert handle == 901
        low, high = _unix_ts_to_filetime_parts(now - 600)
        info = info_ptr._obj
        info.ftLastWriteTime.dwLowDateTime = low
        info.ftLastWriteTime.dwHighDateTime = high
        return 1

    def CloseHandle(handle):
        closed_handles.append(handle)
        return 1

    fake_windll = SimpleNamespace(
        kernel32=SimpleNamespace(
            CreateFileW=CreateFileW,
            GetLastError=GetLastError,
            GetFileInformationByHandle=GetFileInformationByHandle,
            CloseHandle=CloseHandle,
        )
    )
    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.delattr(gg.ctypes, "WinDLL", raising=False)
    monkeypatch.delattr(gg.ctypes, "get_last_error", raising=False)
    monkeypatch.delattr(gg.ctypes, "set_last_error", raising=False)
    monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)

    # 1. Enquanto o OBS mantém o handle de escrita aberto -> ERROR_SHARING_VIOLATION detecta gravação ativa
    assert gg.detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) == "sessao_longa.mkv"
    assert len(calls) == 1
    _path, access, share_mode, _sec, disp, _flags, _tpl = calls[0]
    assert access == gg.FILE_READ_ATTRIBUTES
    assert share_mode == gg.FILE_SHARE_READ
    assert disp == gg.OPEN_EXISTING
    assert closed_handles == []

    # Verifica argtypes/restype configurados nas funções NTFS (no fallback sem ctypes.get_last_error)
    assert CreateFileW.restype is ctypes.c_void_p
    assert len(CreateFileW.argtypes) == 7
    assert GetLastError.argtypes == []
    assert GetLastError.restype is ctypes.c_uint32
    assert GetFileInformationByHandle.argtypes == [ctypes.c_void_p, ctypes.c_void_p]
    assert GetFileInformationByHandle.restype is ctypes.c_int
    assert CloseHandle.argtypes == [ctypes.c_void_p]
    assert CloseHandle.restype is ctypes.c_int

    # 2. Após o OBS fechar o arquivo -> handle abre, metadado é antigo, fecha handle e retorna None
    state["locked"] = False
    assert gg.detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) is None
    assert closed_handles == [901]


def test_detect_active_obs_recording_usa_windll_use_last_error_e_ctypes_get_last_error(tmp_path, monkeypatch):
    from app import game_guard as gg

    now = time.time()
    rec = tmp_path / "gravacao_windll.mkv"
    rec.write_bytes(b"0")
    os.utime(rec, (now - 600, now - 600))

    events: list[str] = []
    loaded_dlls: list[tuple[str, bool]] = []
    k32_get_last_error_called = {"called": False}

    def CreateFileW(path, access, share_mode, sec_attrs, disp, flags, template):
        events.append("CreateFileW")
        return gg.INVALID_HANDLE_VALUE

    def GetLastError():
        # Simula erro da thread sobrescrito pelo runtime (retorna 0 em vez de 32)
        k32_get_last_error_called["called"] = True
        return 0

    def GetFileInformationByHandle(handle, info_ptr):
        return 0

    def CloseHandle(handle):
        return 1

    fake_kernel32 = SimpleNamespace(
        CreateFileW=CreateFileW,
        GetLastError=GetLastError,
        GetFileInformationByHandle=GetFileInformationByHandle,
        CloseHandle=CloseHandle,
    )

    def fake_win_dll(name: str, use_last_error: bool = False):
        loaded_dlls.append((name, use_last_error))
        return fake_kernel32

    def fake_set_last_error(code: int) -> None:
        events.append(f"set_last_error:{code}")

    def fake_get_last_error() -> int:
        events.append("get_last_error")
        return gg.ERROR_SHARING_VIOLATION

    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.setattr(gg.ctypes, "WinDLL", fake_win_dll, raising=False)
    monkeypatch.setattr(gg.ctypes, "set_last_error", fake_set_last_error, raising=False)
    monkeypatch.setattr(gg.ctypes, "get_last_error", fake_get_last_error, raising=False)
    monkeypatch.setattr(gg.ctypes, "windll", None, raising=False)

    assert gg.detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) == "gravacao_windll.mkv"
    assert loaded_dlls == [("kernel32", True)]
    assert events == ["set_last_error:0", "CreateFileW", "get_last_error"]
    assert k32_get_last_error_called["called"] is False


def test_detect_active_obs_recording_ntfs_live_file_info_and_finally_close(tmp_path, monkeypatch):
    from app import game_guard as gg

    now = time.time()
    rec = tmp_path / "gravacao_live_info.mp4"
    rec.write_bytes(b"0")
    os.utime(rec, (now - 300, now - 300))

    closed_handles: list[int] = []
    mode = {"raise_on_info": False}

    def CreateFileW(path, access, share_mode, sec_attrs, disp, flags, template):
        return 902

    def GetLastError():
        return 0

    def GetFileInformationByHandle(handle, info_ptr):
        if mode["raise_on_info"]:
            raise RuntimeError("falha simulada em GetFileInformationByHandle")
        low, high = _unix_ts_to_filetime_parts(now - 2.0)
        info = info_ptr._obj
        info.ftLastWriteTime.dwLowDateTime = low
        info.ftLastWriteTime.dwHighDateTime = high
        return 1

    def CloseHandle(handle):
        closed_handles.append(handle)
        return 1

    fake_kernel32 = SimpleNamespace(
        CreateFileW=CreateFileW,
        GetLastError=GetLastError,
        GetFileInformationByHandle=GetFileInformationByHandle,
        CloseHandle=CloseHandle,
    )
    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.setattr(gg.ctypes, "WinDLL", lambda name, use_last_error=False: fake_kernel32, raising=False)
    monkeypatch.setattr(gg.ctypes, "set_last_error", lambda _code: None, raising=False)
    monkeypatch.setattr(gg.ctypes, "get_last_error", lambda: 0, raising=False)
    monkeypatch.setattr(gg.ctypes, "windll", None, raising=False)

    # Metadados ativos via GetFileInformationByHandle detectam escrita recente mesmo com st_mtime antigo
    assert gg.detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) == "gravacao_live_info.mp4"
    assert closed_handles == [902]

    # Mesmo em erro na consulta de metadados, handle é fechado em finally e não lança exceção
    mode["raise_on_info"] = True
    assert gg.detect_active_obs_recording(tmp_path, recent_sec=15.0, now=now) is None
    assert closed_handles == [902, 902]


def test_detect_windows_fullscreen_game_uwp_corewindow_game_and_ignored_apps(monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg, "os", _OsNT())

    # 1. Jogo UWP / Xbox Game Pass sob ApplicationFrameHost.exe -> pausa (True)
    fake_uwp_game, closed_game = _make_win32_mock(
        [],
        quns_state=5,
        hwnd=1001,
        fg_pid=1000,
        pid_image_paths={
            1000: r"C:\Windows\System32\ApplicationFrameHost.exe",
            5001: r"C:\XboxGames\Forza Horizon 5\Content\ForzaHorizon5.exe",
        },
        child_windows=[
            (2001, "ApplicationFrameInputSinkWindow", 1000),
            (2002, "Windows.UI.Core.CoreWindow", 1000),  # mesmo PID do host -> ignorar
            (2003, "Windows.UI.Core.CoreWindow", 5001),  # PID real do jogo
        ],
    )
    monkeypatch.setattr(gg.ctypes, "windll", fake_uwp_game, raising=False)
    assert gg.detect_windows_fullscreen_game() is True
    assert len(closed_game) == 2

    # Verifica argtypes/restype das funções UWP
    assert fake_uwp_game.user32.EnumChildWindows.argtypes == [
        ctypes.c_void_p,
        gg._ENUM_WINDOWS_PROC,
        ctypes.c_void_p,
    ]
    assert fake_uwp_game.user32.EnumChildWindows.restype is ctypes.c_int
    assert fake_uwp_game.user32.GetClassNameW.argtypes == [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    assert fake_uwp_game.user32.GetClassNameW.restype is ctypes.c_int

    # 2. Apps UWP do sistema / reprodutores em _FULLSCREEN_IGNORED_PROCESSES -> não pausa (False)
    for ignored_uwp in (
        r"C:\Windows\ImmersiveControlPanel\SystemSettings.exe",
        r"C:\Program Files\WindowsApps\Microsoft.ZuneVideo\Video.UI.exe",
        r"C:\Program Files\WindowsApps\Microsoft.ZuneMusic\Microsoft.Media.Player.exe",
    ):
        fake_uwp_ignored, closed_ign = _make_win32_mock(
            [],
            quns_state=5,
            hwnd=1001,
            fg_pid=1000,
            pid_image_paths={
                1000: r"C:\Windows\System32\ApplicationFrameHost.exe",
                5002: ignored_uwp,
            },
            child_windows=[
                (2004, "Windows.UI.Core.CoreWindow", 5002),
            ],
        )
        monkeypatch.setattr(gg.ctypes, "windll", fake_uwp_ignored, raising=False)
        assert gg.detect_windows_fullscreen_game() is False, f"Deveria ignorar UWP {ignored_uwp}"
        assert len(closed_ign) == 2

    # 3. ApplicationFrameHost sem janela filha CoreWindow válida -> False
    fake_uwp_empty, closed_empty = _make_win32_mock(
        [],
        quns_state=5,
        hwnd=1001,
        fg_pid=1000,
        pid_image_paths={1000: r"C:\Windows\System32\ApplicationFrameHost.exe"},
        child_windows=[(2005, "ApplicationFrameInputSinkWindow", 1000)],
    )
    monkeypatch.setattr(gg.ctypes, "windll", fake_uwp_empty, raising=False)
    assert gg.detect_windows_fullscreen_game() is False
    assert len(closed_empty) == 1


def test_win32_x64_argtypes_and_restype_for_priority_and_notification_state(monkeypatch):
    from app import game_guard as gg

    pseudo_handle_64 = ctypes.c_void_p(-1).value
    received: dict[str, object] = {}

    def GetCurrentProcess():
        return pseudo_handle_64

    def SetPriorityClass(handle, priority_class):
        received["handle"] = handle
        received["priority_class"] = priority_class
        return 1

    fake_windll, _ = _make_win32_mock([], quns_state=gg.QUNS_RUNNING_D3D_FULL_SCREEN, hwnd=0)
    fake_windll.kernel32.GetCurrentProcess = GetCurrentProcess
    fake_windll.kernel32.SetPriorityClass = SetPriorityClass

    monkeypatch.setattr(gg, "os", _OsNT())
    monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)

    assert gg.lower_current_process_priority() is True
    assert GetCurrentProcess.argtypes == []
    assert GetCurrentProcess.restype is ctypes.c_void_p
    assert SetPriorityClass.argtypes == [ctypes.c_void_p, ctypes.c_uint32]
    assert SetPriorityClass.restype is ctypes.c_int
    assert received["handle"] == pseudo_handle_64
    assert received["priority_class"] == gg.BELOW_NORMAL_PRIORITY_CLASS

    assert gg.detect_windows_fullscreen_game() is True
    sh_query = fake_windll.shell32.SHQueryUserNotificationState
    assert sh_query.argtypes == [ctypes.c_void_p]
    assert sh_query.restype is ctypes.c_int32
