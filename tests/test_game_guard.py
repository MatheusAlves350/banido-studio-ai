import ctypes
import os
import re
import time
from types import SimpleNamespace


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
):
    closed_handles: list[int] = []
    iter_state = {"idx": 0}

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
        if pid != fg_pid:
            return 0
        return open_process_handle

    def QueryFullProcessImageNameW(handle, flags, buf, size_ptr):
        if not handle or not fg_image_path:
            return 0
        buf.value = fg_image_path
        size_ptr._obj.value = len(fg_image_path)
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
        pid_ptr._obj.value = fg_pid
        return 1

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
    )
    return SimpleNamespace(kernel32=kernel32, shell32=shell32, user32=user32), closed_handles


def test_list_running_process_names_win32_unicode_without_tasklist(monkeypatch):
    from app import game_guard as gg

    fake_windll, closed = _make_win32_mock([
        (101, "CS2.exe"),
        (202, "Ação_Jogo_Ü.exe"),
        (303, "obs64.exe"),
    ])
    monkeypatch.setattr(gg.os, "name", "nt")
    monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)
    monkeypatch.setattr(
        gg.subprocess,
        "run",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("tasklist não deve ser chamado")),
    )

    names = gg._list_running_process_names()
    assert names == {"cs2.exe", "ação_jogo_ü.exe", "obs64.exe"}
    assert 555 in closed


def test_list_running_process_names_win32_invalid_handle_returns_empty(monkeypatch):
    from app import game_guard as gg

    fake_windll, closed = _make_win32_mock([], snapshot_handle=gg.INVALID_HANDLE_VALUE)
    monkeypatch.setattr(gg.os, "name", "nt")
    monkeypatch.setattr(gg.ctypes, "windll", fake_windll, raising=False)

    assert gg._list_running_process_names() == set()
    assert closed == []


def test_list_running_process_names_posix_uses_ps(monkeypatch):
    from app import game_guard as gg

    called_cmd: list[list[str]] = []

    def fake_run(cmd, **kwargs):
        called_cmd.append(list(cmd))
        return SimpleNamespace(returncode=0, stdout="bash\nobs\nCS2\n")

    monkeypatch.setattr(gg.os, "name", "posix")
    monkeypatch.setattr(gg.subprocess, "run", fake_run)

    assert gg._list_running_process_names() == {"bash", "obs", "cs2"}
    assert called_cmd == [["ps", "-eo", "comm="]]


def test_detect_windows_fullscreen_game_d3d_and_borderless(monkeypatch):
    from app import game_guard as gg

    monkeypatch.setattr(gg.os, "name", "nt")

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

    monkeypatch.setattr(gg.os, "name", "nt")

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

    monkeypatch.setattr(gg.os, "name", "nt")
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
