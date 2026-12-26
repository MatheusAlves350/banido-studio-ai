"""Testes unitários do módulo dedicado de energia do Windows (app/win_power.py)."""

import ctypes
import subprocess
import types

from app import win_power


def _build_fake_windll(
    *,
    open_token_ok: int = 1,
    lookup_ok: int = 1,
    adjust_ok: int = 1,
    last_error: int = 0,
    suspend_ret: int = 1,
):
    """Constrói mocks completos de kernel32, advapi32 e powrprof registrando a ordem das chamadas."""
    events: list[tuple[str, tuple]] = []
    state = {"last_error": last_error}

    class FakeWinFunc:
        def __init__(self, name, handler):
            self._name = name
            self._handler = handler
            self.argtypes = None
            self.restype = None

        def __call__(self, *args):
            events.append((self._name, args))
            return self._handler(*args)

    def _get_current_process():
        return 0x1234

    def _open_process_token(proc_handle, access, token_ptr):
        if open_token_ok:
            # token_ptr é ctypes.byref(c_void_p()) -> ._obj é o c_void_p
            token_ptr._obj.value = 0x5678
        return open_token_ok

    def _lookup_privilege(system_name, name, luid_ptr):
        if lookup_ok:
            luid_ptr._obj.LowPart = 19
            luid_ptr._obj.HighPart = 0
        return lookup_ok

    def _adjust_privileges(token, disable_all, tp_ptr, buf_len, prev, ret_len):
        return adjust_ok

    def _close_handle(handle):
        return 1

    def _set_last_error(code):
        # Mantém o erro configurado para simular o retorno após AdjustTokenPrivileges
        return None

    def _get_last_error():
        return state["last_error"]

    def _set_suspend(hibernate, force, disable_wake):
        return suspend_ret

    kernel32 = types.SimpleNamespace(
        GetCurrentProcess=FakeWinFunc("GetCurrentProcess", _get_current_process),
        CloseHandle=FakeWinFunc("CloseHandle", _close_handle),
        SetLastError=FakeWinFunc("SetLastError", _set_last_error),
        GetLastError=FakeWinFunc("GetLastError", _get_last_error),
    )
    advapi32 = types.SimpleNamespace(
        OpenProcessToken=FakeWinFunc("OpenProcessToken", _open_process_token),
        LookupPrivilegeValueW=FakeWinFunc("LookupPrivilegeValueW", _lookup_privilege),
        AdjustTokenPrivileges=FakeWinFunc("AdjustTokenPrivileges", _adjust_privileges),
    )
    powrprof = types.SimpleNamespace(
        SetSuspendState=FakeWinFunc("SetSuspendState", _set_suspend),
    )
    windll = types.SimpleNamespace(kernel32=kernel32, advapi32=advapi32, powrprof=powrprof)
    return windll, events


def test_sleep_habilita_se_shutdown_name_antes_de_set_suspend_state(monkeypatch):
    windll, events = _build_fake_windll(suspend_ret=1, last_error=0)
    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setattr(win_power.ctypes, "windll", windll, raising=False)

    res = win_power.execute_power_action("sleep")
    assert res.ok is True
    assert bool(res) is True
    assert res.action == "sleep"

    nomes = [nome for nome, _ in events]
    assert nomes.index("GetCurrentProcess") < nomes.index("OpenProcessToken")
    assert nomes.index("OpenProcessToken") < nomes.index("LookupPrivilegeValueW")
    assert nomes.index("LookupPrivilegeValueW") < nomes.index("AdjustTokenPrivileges")
    assert nomes.index("AdjustTokenPrivileges") < nomes.index("CloseHandle")
    assert nomes.index("CloseHandle") < nomes.index("SetSuspendState")

    # Confere parâmetros principais
    open_args = dict(events)["OpenProcessToken"]
    assert open_args[1] == (win_power.TOKEN_ADJUST_PRIVILEGES | win_power.TOKEN_QUERY)
    lookup_args = dict(events)["LookupPrivilegeValueW"]
    assert lookup_args[0] is None and lookup_args[1] == win_power.SE_SHUTDOWN_NAME
    suspend_args = dict(events)["SetSuspendState"]
    assert suspend_args == (False, False, False)
    assert windll.powrprof.SetSuspendState.argtypes == [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
    assert windll.powrprof.SetSuspendState.restype is ctypes.c_ubyte


def test_sleep_retorna_diagnostico_quando_privilegio_nao_concedido(monkeypatch):
    windll, events = _build_fake_windll(
        adjust_ok=1,
        last_error=win_power.ERROR_NOT_ALL_ASSIGNED,
        suspend_ret=0,
    )
    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setattr(win_power.ctypes, "windll", windll, raising=False)

    res = win_power.execute_power_action("sleep")
    assert res.ok is False
    assert res.action == "sleep"
    assert res.error_code == win_power.ERROR_NOT_ALL_ASSIGNED
    assert "SE_SHUTDOWN_NAME" in res.reason
    assert any(nome == "CloseHandle" for nome, _ in events)


def test_sleep_retorna_diagnostico_quando_open_token_ou_lookup_falha(monkeypatch):
    windll_open, _ = _build_fake_windll(open_token_ok=0, last_error=5, suspend_ret=0)
    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setattr(win_power.ctypes, "windll", windll_open, raising=False)

    res_open = win_power.execute_power_action("sleep")
    assert res_open.ok is False
    assert res_open.error_code == 5
    assert "token" in res_open.reason.lower()

    windll_lookup, events_lookup = _build_fake_windll(lookup_ok=0, last_error=1313, suspend_ret=0)
    monkeypatch.setattr(win_power.ctypes, "windll", windll_lookup, raising=False)

    res_lookup = win_power.execute_power_action("sleep")
    assert res_lookup.ok is False
    assert res_lookup.error_code == 1313
    assert "SE_SHUTDOWN_NAME" in res_lookup.reason
    assert any(nome == "CloseHandle" for nome, _ in events_lookup)


def test_sleep_retorna_diagnostico_quando_windows_recusa_suspender(monkeypatch):
    windll, _ = _build_fake_windll(adjust_ok=1, last_error=0, suspend_ret=0)
    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setattr(win_power.ctypes, "windll", windll, raising=False)

    res = win_power.execute_power_action("sleep")
    assert res.ok is False
    assert res.action == "sleep"
    assert "recusou suspender" in res.reason.lower()


def test_shutdown_usa_caminho_absoluto_e_flags_forcadas_via_run_silent(monkeypatch):
    capturado = {}

    def fake_run_silent(cmd, **kwargs):
        capturado["cmd"] = cmd
        capturado["kwargs"] = kwargs
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setenv("SystemRoot", r"D:\WinOS")
    monkeypatch.setattr(win_power, "run_silent", fake_run_silent)

    res = win_power.execute_power_action("shutdown")
    assert res.ok is True
    assert res.action == "shutdown"
    assert capturado["cmd"] == [r"D:\WinOS\System32\shutdown.exe", "/s", "/f", "/t", "0"]
    assert capturado["kwargs"]["timeout"] == win_power.SHUTDOWN_TIMEOUT_SEC
    assert capturado["kwargs"]["capture_output"] is True


def test_shutdown_retorna_falha_quando_returncode_diferente_de_zero_ou_timeout(monkeypatch):
    monkeypatch.setattr(win_power.os, "name", "nt")
    monkeypatch.setenv("SystemRoot", r"C:\Windows")

    monkeypatch.setattr(
        win_power,
        "run_silent",
        lambda cmd, **kw: types.SimpleNamespace(returncode=5, stdout="", stderr="Acesso negado."),
    )
    res_err = win_power.execute_power_action("shutdown")
    assert res_err.ok is False
    assert res_err.action == "shutdown"
    assert res_err.error_code == 5
    assert "Acesso negado." in res_err.reason

    def fake_timeout(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw["timeout"])

    monkeypatch.setattr(win_power, "run_silent", fake_timeout)
    res_to = win_power.execute_power_action("shutdown", shutdown_timeout=3)
    assert res_to.ok is False
    assert res_to.action == "shutdown"
    assert "tempo limite" in res_to.reason.lower()

    def fake_oserror(cmd, **kw):
        raise OSError(2, "Arquivo não encontrado")

    monkeypatch.setattr(win_power, "run_silent", fake_oserror)
    res_os = win_power.execute_power_action("shutdown")
    assert res_os.ok is False
    assert res_os.error_code == 2


def test_fora_do_windows_retorna_falha_controlada_sem_excecao(monkeypatch):
    monkeypatch.setattr(win_power.os, "name", "posix")
    for acao in ("sleep", "shutdown", "invalida"):
        res = win_power.execute_power_action(acao)
        assert res.ok is False
        assert res.action == acao
        assert "Windows" in res.reason
    assert win_power.set_thread_execution_state(win_power.ES_CONTINUOUS) == 0


def test_acao_desconhecida_no_windows_retorna_falha(monkeypatch):
    monkeypatch.setattr(win_power.os, "name", "nt")
    res = win_power.execute_power_action("hibernar")
    assert res.ok is False
    assert "desconhecida" in res.reason.lower()


def test_wake_hold_controller_ativa_mantem_e_libera():
    chamadas: list[int] = []
    ctrl = win_power.WakeHoldController(setter=lambda f: chamadas.append(f) or 1)

    assert ctrl.active is False
    assert ctrl.sync(True) is True
    assert ctrl.active is True
    # Chamadas repetidas em waiting_time não reenviam flags desnecessariamente
    assert ctrl.sync(True) is True
    assert chamadas == [win_power.ES_CONTINUOUS | win_power.ES_SYSTEM_REQUIRED]

    assert ctrl.sync(False) is False
    assert ctrl.active is False
    assert chamadas == [
        win_power.ES_CONTINUOUS | win_power.ES_SYSTEM_REQUIRED,
        win_power.ES_CONTINUOUS,
    ]
    # Liberação extra é no-op
    ctrl.release()
    assert len(chamadas) == 2


def test_wake_hold_controller_tolera_erro_do_windows():
    def quebra(_flags: int) -> int:
        raise OSError("sem permissão")

    ctrl = win_power.WakeHoldController(setter=quebra)
    assert ctrl.acquire() is False
    assert ctrl.active is False
    ctrl.release()
