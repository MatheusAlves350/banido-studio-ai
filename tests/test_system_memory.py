"""Testes unitários do módulo compartilhado app.system_memory e seus chamadores."""
import ctypes
from pathlib import Path
from types import SimpleNamespace

import pytest

import app.config as config
import app.crash_capture as crash_capture
import app.system_memory as sm
import app.transcriber_v3 as transcriber_v3
import app.transcription.runtime as runtime


def test_memorystatusex_possui_campos_oficiais_win32():
    field_names = [name for name, _ in sm._MEMORYSTATUSEX._fields_]
    assert field_names == [
        "dwLength",
        "dwMemoryLoad",
        "ullTotalPhys",
        "ullAvailPhys",
        "ullTotalPageFile",
        "ullAvailPageFile",
        "ullTotalVirtual",
        "ullAvailVirtual",
        "ullAvailExtendedVirtual",
    ]
    assert "sullAvailExtendedVirtual" not in field_names


def test_get_system_memory_linux_meminfo_valido(tmp_path, monkeypatch):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(
        "MemTotal:       16777216 kB\n"
        "MemFree:         2097152 kB\n"
        "MemAvailable:    8388608 kB\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(sm.os, "name", "posix")

    snap = sm.get_system_memory(meminfo_path=meminfo)
    assert snap == sm.SystemMemorySnapshot(
        total_phys_bytes=16 * 1024 ** 3,
        avail_phys_bytes=8 * 1024 ** 3,
        memory_load_pct=None,
        total_pagefile_bytes=None,
        avail_pagefile_bytes=None,
    )


def test_get_system_memory_linux_sem_memavailable(tmp_path, monkeypatch):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal:       33554432 kB\nMemFree: 1024 kB\n", encoding="utf-8")
    monkeypatch.setattr(sm.os, "name", "posix")

    snap = sm.get_system_memory(meminfo_path=meminfo)
    assert snap is not None
    assert snap.total_phys_bytes == 32 * 1024 ** 3
    assert snap.avail_phys_bytes is None


def test_get_system_memory_linux_arquivo_ausente(tmp_path, monkeypatch):
    monkeypatch.setattr(sm.os, "name", "posix")
    assert sm.get_system_memory(meminfo_path=tmp_path / "nao_existe") is None


@pytest.mark.parametrize(
    "conteudo",
    [
        "",
        "MemAvailable: 1024 kB\n",
        "MemTotal: 0 kB\nMemAvailable: 0 kB\n",
        "MemTotal: invalido kB\nMemAvailable: 1024 kB\n",
        "MemTotal: 16777216 kB\nMemAvailable: ruim kB\n",
        "MemTotal:\n",
    ],
)
def test_get_system_memory_linux_malformado_retorna_none(tmp_path, monkeypatch, conteudo):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text(conteudo, encoding="utf-8")
    monkeypatch.setattr(sm.os, "name", "posix")

    assert sm.get_system_memory(meminfo_path=meminfo) is None


def test_get_system_memory_linux_erro_leitura_retorna_none(tmp_path, monkeypatch):
    meminfo = tmp_path / "meminfo"
    meminfo.write_text("MemTotal: 16777216 kB\n", encoding="utf-8")
    monkeypatch.setattr(sm.os, "name", "posix")

    def _raise_oserror(self, *args, **kwargs):
        raise PermissionError("sem permissão")

    monkeypatch.setattr(Path, "read_text", _raise_oserror)
    assert sm.get_system_memory(meminfo_path=meminfo) is None


def test_get_system_memory_windows_sucesso(monkeypatch):
    monkeypatch.setattr(sm.os, "name", "nt")
    g = 1024 ** 3

    def fake_global_memory_status(stat_ptr):
        stat = stat_ptr._obj
        assert stat.dwLength == ctypes.sizeof(sm._MEMORYSTATUSEX)
        stat.dwMemoryLoad = 42
        stat.ullTotalPhys = 32 * g
        stat.ullAvailPhys = 18 * g
        stat.ullTotalPageFile = 40 * g
        stat.ullAvailPageFile = 25 * g
        return 1

    fake_windll = SimpleNamespace(
        kernel32=SimpleNamespace(GlobalMemoryStatusEx=fake_global_memory_status)
    )
    monkeypatch.setattr(sm.ctypes, "windll", fake_windll, raising=False)

    snap = sm.get_system_memory()
    assert snap == sm.SystemMemorySnapshot(
        total_phys_bytes=32 * g,
        avail_phys_bytes=18 * g,
        memory_load_pct=42,
        total_pagefile_bytes=40 * g,
        avail_pagefile_bytes=25 * g,
    )


def test_get_system_memory_windows_falha_retorna_none(monkeypatch):
    monkeypatch.setattr(sm.os, "name", "nt")
    fake_windll = SimpleNamespace(
        kernel32=SimpleNamespace(GlobalMemoryStatusEx=lambda _ptr: 0)
    )
    monkeypatch.setattr(sm.ctypes, "windll", fake_windll, raising=False)

    assert sm.get_system_memory() is None


def test_get_system_memory_windows_sem_windll_retorna_none(monkeypatch):
    monkeypatch.setattr(sm.os, "name", "nt")
    monkeypatch.delattr(sm.ctypes, "windll", raising=False)

    assert sm.get_system_memory() is None


def test_config_detect_ram_label(monkeypatch):
    monkeypatch.delenv("BANIDO_RAM_LABEL", raising=False)
    monkeypatch.setattr(
        config,
        "get_system_memory",
        lambda: sm.SystemMemorySnapshot(
            total_phys_bytes=32 * 1024 ** 3,
            avail_phys_bytes=16 * 1024 ** 3,
        ),
    )
    assert config._detect_ram_label() == "32 GB"

    monkeypatch.setattr(config, "get_system_memory", lambda: None)
    assert config._detect_ram_label() == "Auto-detectado"

    monkeypatch.setenv("BANIDO_RAM_LABEL", "64 GB DDR5")
    assert config._detect_ram_label() == "64 GB DDR5"


def test_crash_capture_ram_mb_usa_snapshot_e_fallback(monkeypatch):
    monkeypatch.setattr(
        crash_capture,
        "get_system_memory",
        lambda: sm.SystemMemorySnapshot(
            total_phys_bytes=16 * 1024 ** 3,
            avail_phys_bytes=4096 * 1024 * 1024,
        ),
    )
    res = crash_capture.ram_mb()
    assert res["free"] == 4096

    monkeypatch.setattr(
        crash_capture,
        "get_system_memory",
        lambda: sm.SystemMemorySnapshot(
            total_phys_bytes=16 * 1024 ** 3,
            avail_phys_bytes=None,
        ),
    )
    res_sem_avail = crash_capture.ram_mb()
    assert res_sem_avail["free"] is None

    monkeypatch.setattr(crash_capture, "get_system_memory", lambda: None)
    res_none = crash_capture.ram_mb()
    assert res_none["free"] is None


def test_runtime_log_memory_status_windows_e_linux_e_falha(monkeypatch, capsys):
    g = 1024 ** 3

    # Windows com sucesso
    monkeypatch.setattr(runtime.os, "name", "nt")
    monkeypatch.setattr(
        runtime,
        "get_system_memory",
        lambda: sm.SystemMemorySnapshot(
            total_phys_bytes=32 * g,
            avail_phys_bytes=16 * g,
            memory_load_pct=50,
            total_pagefile_bytes=48 * g,
            avail_pagefile_bytes=24 * g,
        ),
    )
    runtime._log_memory_status("[TESTE]")
    out = capsys.readouterr().out.strip()
    assert out == "[TESTE] RAM livre: 16.0/32.0 GB (50% uso) | Commit disponível: 24.0/48.0 GB"

    # Windows com falha (GlobalMemoryStatusEx retornando False -> snapshot None): não imprime zeros
    monkeypatch.setattr(runtime, "get_system_memory", lambda: None)
    runtime._log_memory_status("[TESTE]")
    assert capsys.readouterr().out == ""

    # Linux com sucesso
    monkeypatch.setattr(runtime.os, "name", "posix")
    monkeypatch.setattr(
        runtime,
        "get_system_memory",
        lambda: sm.SystemMemorySnapshot(
            total_phys_bytes=16 * g,
            avail_phys_bytes=12 * g,
        ),
    )
    runtime._log_memory_status("[MEMÓRIA]")
    out_linux = capsys.readouterr().out.strip()
    assert out_linux == "[MEMÓRIA] RAM disponível: 12.0/16.0 GB"

    # Reexportação em transcriber_v3 preservada
    assert transcriber_v3._log_memory_status is runtime._log_memory_status
