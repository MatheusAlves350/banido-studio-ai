"""Testes do módulo app/win_fs.py, preservação/retomada de temp_mkv, MAX_PATH,
SegmentedAudioExtractor.terminate e filtro de temporários em sync_obs_videos.
"""

from __future__ import annotations

import ast
import errno
import os
import shutil
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import win_fs


def _make_win_permission_error(winerror: int, msg: str = "locked") -> PermissionError:
    err = PermissionError(errno.EACCES, msg)
    err.winerror = winerror  # type: ignore[attr-defined]
    return err


# ------------------------------------------------------------------ 1. app/win_fs.py


@pytest.mark.parametrize("winerror", [5, 32])
def test_safe_replace_windows_retenta_em_winerror_5_e_32(tmp_path, monkeypatch, winerror):
    src = tmp_path / "novo.tmp"
    dst = tmp_path / "alvo.txt"
    src.write_text("novo", encoding="utf-8")
    dst.write_text("antigo", encoding="utf-8")

    real_replace = os.replace
    calls = {"n": 0}
    sleeps = []

    def flaky_replace(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _make_win_permission_error(winerror, f"WinError {winerror}")
        return real_replace(a, b)

    monkeypatch.setattr(win_fs.os, "replace", flaky_replace)
    monkeypatch.setattr(win_fs.time, "sleep", lambda s: sleeps.append(s))

    result = win_fs.safe_replace_windows(src, dst, max_attempts=5, initial_delay=0.05)
    assert result == dst
    assert dst.read_text(encoding="utf-8") == "novo"
    assert not src.exists()
    assert calls["n"] == 3
    assert sleeps == [0.05, 0.1]


@pytest.mark.parametrize("winerror", [5, 32])
def test_safe_rename_windows_retenta_em_winerror_5_e_32(tmp_path, monkeypatch, winerror):
    src = tmp_path / "origem.mkv"
    dst = tmp_path / "destino.mkv"
    src.write_bytes(b"abc")

    real_rename = os.rename
    calls = {"n": 0}
    sleeps = []

    def flaky_rename(a, b):
        calls["n"] += 1
        if calls["n"] < 2:
            raise _make_win_permission_error(winerror)
        return real_rename(a, b)

    monkeypatch.setattr(win_fs.os, "rename", flaky_rename)
    monkeypatch.setattr(win_fs.time, "sleep", lambda s: sleeps.append(s))

    result = win_fs.safe_rename_windows(src, dst, max_attempts=4, initial_delay=0.02)
    assert result == dst
    assert dst.exists() and not src.exists()
    assert calls["n"] == 2
    assert sleeps == [0.02]


@pytest.mark.parametrize("winerror", [5, 32])
def test_safe_unlink_windows_retenta_em_winerror_5_e_32(tmp_path, monkeypatch, winerror):
    target = tmp_path / "temp.mkv"
    target.write_bytes(b"data")

    real_unlink = os.unlink
    calls = {"n": 0}
    sleeps = []

    def flaky_unlink(p):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _make_win_permission_error(winerror)
        return real_unlink(p)

    monkeypatch.setattr(win_fs.os, "unlink", flaky_unlink)
    monkeypatch.setattr(win_fs.time, "sleep", lambda s: sleeps.append(s))

    removed = win_fs.safe_unlink_windows(target, max_attempts=5, initial_delay=0.01)
    assert removed is True
    assert not target.exists()
    assert calls["n"] == 3
    assert len(sleeps) == 2


@pytest.mark.parametrize("winerror", [5, 32])
def test_safe_rmtree_windows_retenta_em_winerror_5_e_32(tmp_path, monkeypatch, winerror):
    target_dir = tmp_path / "perfil_bloqueado"
    target_dir.mkdir()
    (target_dir / "amostra.wav").write_bytes(b"wav")

    real_rmtree = shutil.rmtree
    calls = {"n": 0}
    sleeps = []

    def flaky_rmtree(p):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _make_win_permission_error(winerror, f"WinError {winerror}")
        return real_rmtree(p)

    monkeypatch.setattr(win_fs.shutil, "rmtree", flaky_rmtree)
    monkeypatch.setattr(win_fs.time, "sleep", lambda s: sleeps.append(s))

    removed = win_fs.safe_rmtree_windows(target_dir, max_attempts=5, initial_delay=0.01)
    assert removed is True
    assert not target_dir.exists()
    assert calls["n"] == 3
    assert sleeps == [0.01, 0.02]


def test_erros_nao_transitorios_propagam_imediatamente(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(win_fs.time, "sleep", lambda s: sleeps.append(s))

    # 1. FileNotFoundError em safe_replace_windows
    with pytest.raises(FileNotFoundError):
        win_fs.safe_replace_windows(tmp_path / "nao_existe.tmp", tmp_path / "dst.txt")
    assert sleeps == []

    # 2. ENOSPC (disco cheio) em safe_replace_windows
    calls = {"n": 0}

    def raise_enospc(a, b):
        calls["n"] += 1
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(win_fs.os, "replace", raise_enospc)
    with pytest.raises(OSError) as exc_info:
        win_fs.safe_replace_windows(tmp_path / "a", tmp_path / "b")
    assert exc_info.value.errno == errno.ENOSPC
    assert calls["n"] == 1
    assert sleeps == []

    # 3. safe_unlink_windows com missing_ok=True vs missing_ok=False
    assert win_fs.safe_unlink_windows(tmp_path / "inexistente.tmp", missing_ok=True) is False
    with pytest.raises(FileNotFoundError):
        win_fs.safe_unlink_windows(tmp_path / "inexistente.tmp", missing_ok=False)
    assert sleeps == []

    # 4. safe_rmtree_windows com missing_ok=True vs missing_ok=False e ENOSPC
    assert win_fs.safe_rmtree_windows(tmp_path / "pasta_inexistente", missing_ok=True) is False
    with pytest.raises(FileNotFoundError):
        win_fs.safe_rmtree_windows(tmp_path / "pasta_inexistente", missing_ok=False)
    assert sleeps == []

    rmtree_calls = {"n": 0}

    def raise_enospc_rmtree(p):
        rmtree_calls["n"] += 1
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(win_fs.shutil, "rmtree", raise_enospc_rmtree)
    with pytest.raises(OSError) as exc_rmtree:
        win_fs.safe_rmtree_windows(tmp_path / "dir_enospc", missing_ok=False)
    assert exc_rmtree.value.errno == errno.ENOSPC
    assert rmtree_calls["n"] == 1
    assert sleeps == []


def test_respeita_orcamento_max_total_wait(tmp_path, monkeypatch):
    sleeps = []
    monkeypatch.setattr(win_fs.time, "sleep", lambda s: sleeps.append(s))

    def always_locked(a, b):
        raise _make_win_permission_error(32, "sharing violation")

    monkeypatch.setattr(win_fs.os, "replace", always_locked)
    with pytest.raises(PermissionError):
        win_fs.safe_replace_windows(
            tmp_path / "a",
            tmp_path / "b",
            max_attempts=10,
            initial_delay=0.2,
            max_delay=0.5,
            max_total_wait=0.5,
        )
    assert sum(sleeps) <= 0.500001


# ------------------------------------------------------------------ 2. Auditoria AST em app/


def test_nenhuma_chamada_direta_os_replace_ou_path_rename_em_app():
    """Garante que todas as substituições e renomeações em app/ passam por app/win_fs.py."""
    app_dir = Path(__file__).resolve().parent.parent / "app"
    violacoes = []

    for py_file in sorted(app_dir.rglob("*.py")):
        rel = py_file.relative_to(app_dir).as_posix()
        if rel == "win_fs.py":
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            attr = node.func.attr
            # os.replace(...) ou os.rename(...)
            if attr in ("replace", "rename") and isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
                violacoes.append(f"app/{rel}:{node.lineno} chama os.{attr}()")
            # qualquer .rename(...) em Path (nenhum outro tipo em app/ usa .rename)
            elif attr == "rename":
                violacoes.append(f"app/{rel}:{node.lineno} chama .{attr}()")
            # Path.replace(dest) tem exatamente 1 argumento posicional (str.replace tem 2 ou 3; datetime.replace usa kwargs)
            elif attr == "replace" and len(node.args) == 1 and not node.keywords:
                violacoes.append(f"app/{rel}:{node.lineno} chama Path.replace() direto")
            # shutil.move(...) direto sem app/win_fs.py
            elif attr == "move" and isinstance(node.func.value, ast.Name) and node.func.value.id == "shutil":
                violacoes.append(f"app/{rel}:{node.lineno} chama shutil.move()")
            # shutil.rmtree(...) sem ignore_errors=True deve usar safe_rmtree_windows
            elif attr == "rmtree" and isinstance(node.func.value, ast.Name) and node.func.value.id == "shutil":
                has_ignore_errors_true = any(
                    kw.arg == "ignore_errors" and isinstance(kw.value, ast.Constant) and kw.value.value is True
                    for kw in node.keywords
                )
                if not has_ignore_errors_true:
                    violacoes.append(f"app/{rel}:{node.lineno} chama shutil.rmtree() sem ignore_errors=True")

    assert not violacoes, "Chamadas diretas sem app/win_fs.py encontradas:\n" + "\n".join(violacoes)


# ------------------------------------------------------------------ 3. Preservação e retomada de temp_mkv


def test_finalize_normalized_mkv_preserva_temp_em_bloqueio_e_apaga_em_validacao_invalida(tmp_path, monkeypatch):
    import app.lossless_media as lm

    orig = tmp_path / "gravacao.mkv"
    temp = tmp_path / ".gravacao.audio_norm_tmp.mkv"
    orig.write_bytes(b"x" * 1000)
    temp.write_bytes(b"y" * 1050)

    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {
            "audio_streams": 4,
            "video_streams": 1,
            "duration": 120.0,
            "is_normalized": True,
            "has_original_backup": True,
        },
    )

    # Caso 1: validação passa, mas troca falha por bloqueio -> preserva temp_mkv
    monkeypatch.setattr(
        lm,
        "safe_replace_windows",
        lambda *a, **kw: (_ for _ in ()).throw(_make_win_permission_error(32, "em uso pelo VLC")),
    )
    res_locked = lm.finalize_normalized_mkv(
        mkv_path=orig,
        temp_mkv=temp,
        orig_info={"audio_streams": 3, "video_streams": 1, "duration": 120.0, "has_original_backup": False},
    )
    assert res_locked["success"] is False
    assert res_locked.get("resumable") is True
    assert res_locked.get("locked") is True
    assert temp.exists(), "temp_mkv validado deve permanecer intacto quando destino está bloqueado"

    # Caso 2: validação falha (arquivo resultante < 90%) -> apaga temp_mkv
    temp_small = tmp_path / ".gravacao_curto.audio_norm_tmp.mkv"
    temp_small.write_bytes(b"z" * 100)
    res_invalid = lm.finalize_normalized_mkv(
        mkv_path=orig,
        temp_mkv=temp_small,
        orig_info={"audio_streams": 3, "video_streams": 1, "duration": 120.0, "has_original_backup": False},
    )
    assert res_invalid["success"] is False
    assert not res_invalid.get("resumable")
    assert not temp_small.exists(), "temp_mkv inválido deve ser removido no finally"


def test_finalize_normalized_mkv_rejeita_temporario_vazio_antes_do_ffprobe(tmp_path, monkeypatch):
    import app.lossless_media as lm

    orig = tmp_path / "vazio.mkv"
    temp = tmp_path / ".vazio.audio_norm_tmp.mkv"
    orig.write_bytes(b"")
    temp.write_bytes(b"")

    inspect_calls = {"n": 0}
    replace_calls = {"n": 0}

    def fake_inspect(p):
        inspect_calls["n"] += 1
        return {
            "audio_streams": 4,
            "video_streams": 1,
            "duration": 120.0,
            "is_normalized": True,
            "has_original_backup": True,
        }

    def fake_replace(*a, **kw):
        replace_calls["n"] += 1

    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", fake_inspect)
    monkeypatch.setattr(lm, "safe_replace_windows", fake_replace)

    res = lm.finalize_normalized_mkv(
        mkv_path=orig,
        temp_mkv=temp,
        orig_info={"audio_streams": 3, "video_streams": 1, "duration": 120.0, "has_original_backup": False},
        orig_size=0,
        orig_atime=orig.stat().st_atime,
        orig_mtime=orig.stat().st_mtime,
    )
    assert res["success"] is False
    assert not res.get("resumable")
    assert inspect_calls["n"] == 0, "Temporário de 0 bytes deve ser rejeitado antes do ffprobe"
    assert replace_calls["n"] == 0, "Original não pode ser substituído quando temp_mkv tem 0 bytes"
    assert not temp.exists(), "Temporário de 0 bytes deve ser removido no finally"
    assert orig.exists() and orig.read_bytes() == b"", "Original deve permanecer preservado"


def test_finalize_normalized_mkv_rejeita_temporario_truncado_por_duracao_e_preserva_original(tmp_path, monkeypatch):
    import app.lossless_media as lm

    orig = tmp_path / "gravacao_60s.mkv"
    temp = tmp_path / ".gravacao_60s.audio_norm_tmp.mkv"
    orig_bytes = b"O" * 2000
    orig.write_bytes(orig_bytes)
    temp.write_bytes(b"T" * 1900)  # >= 90% para isolar a validação de duração (60s -> 5s)

    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {
            "audio_streams": 4,
            "video_streams": 1,
            "duration": 5.0,
            "is_normalized": True,
            "has_original_backup": True,
        },
    )

    res = lm.finalize_normalized_mkv(
        mkv_path=orig,
        temp_mkv=temp,
        orig_info={"audio_streams": 3, "video_streams": 1, "duration": 60.0, "has_original_backup": False},
    )
    assert res["success"] is False
    assert not res.get("resumable")
    assert "Duração divergiu" in res["error"]
    assert not temp.exists(), "Temporário truncado por duração deve ser removido no finally"
    assert orig.read_bytes() == orig_bytes, "Vídeo original deve permanecer intacto"


def test_normalize_mkv_audio_lossless_preserva_e_retoma_sem_ffmpeg(tmp_path, monkeypatch):
    import app.lossless_media as lm

    mkv = tmp_path / "sessao_longa.mkv"
    temp = tmp_path / ".sessao_longa.audio_norm_tmp.mkv"
    mkv.write_bytes(b"a" * 2000)

    def fake_inspect(p):
        if Path(p) == mkv:
            return {
                "audio_streams": 3,
                "video_streams": 1,
                "duration": 300.0,
                "is_normalized": False,
                "has_original_backup": False,
                "norm_tag": "",
            }
        return {
            "audio_streams": 4,
            "video_streams": 1,
            "duration": 300.0,
            "is_normalized": True,
            "has_original_backup": True,
            "norm_tag": lm.YOUTUBE_AUDIO_NORM_TAG,
        }

    ffmpeg_calls = {"n": 0}

    def fake_ffmpeg(cmd, stderr_log, on_progress=None):
        ffmpeg_calls["n"] += 1
        Path(cmd[-1]).write_bytes(b"b" * 2100)
        return 0, ""

    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", fake_inspect)
    monkeypatch.setattr(lm, "run_ffmpeg_with_progress", fake_ffmpeg)
    monkeypatch.setattr(lm.shutil, "disk_usage", lambda p: SimpleNamespace(free=10 * 1024**3))

    # 1ª execução: FFmpeg roda, ffprobe valida, mas troca falha por WinError 5 -> preserva temp_mkv
    monkeypatch.setattr(
        lm,
        "safe_replace_windows",
        lambda *a, **kw: (_ for _ in ()).throw(_make_win_permission_error(5, "acesso negado")),
    )
    res1 = lm.normalize_mkv_audio_lossless(mkv)
    assert res1["success"] is False
    assert res1.get("resumable") is True
    assert ffmpeg_calls["n"] == 1
    assert temp.exists(), "normalize_mkv_audio_lossless não deve apagar temp_mkv validado sob bloqueio"

    # 2ª execução (retomada): destino desbloqueado -> conclui sem chamar FFmpeg novamente
    monkeypatch.setattr(lm, "safe_replace_windows", win_fs.safe_replace_windows)
    res2 = lm.normalize_mkv_audio_lossless(mkv)
    assert res2["success"] is True
    assert res2.get("resumed") is True
    assert ffmpeg_calls["n"] == 1, "Retomada deve reaproveitar temp_mkv validado sem reexecutar FFmpeg"
    assert not temp.exists()
    assert mkv.read_bytes() == b"b" * 2100

    # 3ª execução com validação inválida após FFmpeg -> temp_mkv é descartado
    mkv2 = tmp_path / "sessao_corrompida.mkv"
    temp2 = tmp_path / ".sessao_corrompida.audio_norm_tmp.mkv"
    mkv2.write_bytes(b"a" * 2000)

    def fake_ffmpeg_short(cmd, stderr_log, on_progress=None):
        Path(cmd[-1]).write_bytes(b"b" * 100)  # menor que 90%
        return 0, ""

    monkeypatch.setattr(lm, "run_ffmpeg_with_progress", fake_ffmpeg_short)
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 300.0,
            "is_normalized": False,
            "has_original_backup": False,
            "norm_tag": "",
        },
    )
    res3 = lm.normalize_mkv_audio_lossless(mkv2)
    assert res3["success"] is False
    assert not res3.get("resumable")
    assert not temp2.exists()


def test_remove_original_mix_backup_preserva_retoma_e_descarta_invalido(tmp_path, monkeypatch):
    import app.lossless_media as lm

    mkv = tmp_path / "backup_video.mkv"
    temp = tmp_path / ".backup_video.strip_backup_tmp.mkv"
    mkv.write_bytes(b"a" * 2_000_000)

    def fake_inspect(p):
        if Path(p) == mkv:
            return {
                "audio_streams": 4,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": True,
                "has_original_backup": True,
                "original_backup_index": 3,
            }
        return {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 120.0,
            "is_normalized": True,
            "has_original_backup": False,
            "original_backup_index": None,
        }

    ffmpeg_calls = {"n": 0}

    def fake_run(cmd, **kw):
        ffmpeg_calls["n"] += 1
        Path(cmd[-1]).write_bytes(b"b" * 1_500_000)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", fake_inspect)
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    # 1ª tentativa: troca falha por bloqueio -> preserva temp_mkv
    monkeypatch.setattr(
        lm,
        "safe_replace_windows",
        lambda *a, **kw: (_ for _ in ()).throw(_make_win_permission_error(32)),
    )
    res1 = lm.remove_original_mix_backup(mkv)
    assert res1["success"] is False
    assert res1.get("resumable") is True
    assert ffmpeg_calls["n"] == 1
    assert temp.exists()

    # 2ª tentativa (retomada): desbloqueado -> conclui sem chamar FFmpeg
    monkeypatch.setattr(lm, "safe_replace_windows", win_fs.safe_replace_windows)
    res2 = lm.remove_original_mix_backup(mkv)
    assert res2["success"] is True
    assert res2.get("resumed") is True
    assert ffmpeg_calls["n"] == 1
    assert not temp.exists()
    assert len(mkv.read_bytes()) == 1_500_000

    # 3ª tentativa: validação falha (streams errados) -> temp_mkv é removido
    mkv_bad = tmp_path / "backup_bad.mkv"
    temp_bad = tmp_path / ".backup_bad.strip_backup_tmp.mkv"
    mkv_bad.write_bytes(b"a" * 2_000_000)
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {
            "audio_streams": 4,
            "video_streams": 1,
            "duration": 120.0,
            "is_normalized": True,
            "has_original_backup": True,
            "original_backup_index": 3,
        },
    )
    res_bad = lm.remove_original_mix_backup(mkv_bad)
    assert res_bad["success"] is False
    assert not res_bad.get("resumable")
    assert not temp_bad.exists()


def test_remove_original_mix_backup_rejeita_temporario_truncado_por_duracao_na_retomada(tmp_path, monkeypatch):
    import app.lossless_media as lm

    mkv = tmp_path / "gravacao_60s.mkv"
    temp = tmp_path / ".gravacao_60s.strip_backup_tmp.mkv"
    orig_bytes = b"O" * 2_000_000
    trunc_bytes = b"T" * 1_600_000  # >= 70% para isolar a validação de duração (60s -> 5s)
    mkv.write_bytes(orig_bytes)
    temp.write_bytes(trunc_bytes)

    temp_was_discarded_before_ffmpeg = {"ok": False}
    ffmpeg_calls = {"n": 0}

    def fake_inspect(p):
        path = Path(p)
        if path == mkv:
            return {
                "audio_streams": 4,
                "video_streams": 1,
                "duration": 60.0,
                "is_normalized": True,
                "has_original_backup": True,
                "original_backup_index": 3,
            }
        # Primeiro inspect no temp pré-existente devolve 5s (truncado); após FFmpeg devolve 60s
        dur = 5.0 if ffmpeg_calls["n"] == 0 else 60.0
        return {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": dur,
            "is_normalized": True,
            "has_original_backup": False,
            "original_backup_index": None,
        }

    def fake_run(cmd, **kw):
        temp_was_discarded_before_ffmpeg["ok"] = not temp.exists()
        assert mkv.read_bytes() == orig_bytes, "Original não pode ter sido substituído pelo temporário truncado"
        ffmpeg_calls["n"] += 1
        Path(cmd[-1]).write_bytes(b"V" * 1_800_000)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", fake_inspect)
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    res = lm.remove_original_mix_backup(mkv)
    assert res["success"] is True
    assert not res.get("resumed"), "Temporário truncado (5s vs 60s) não pode ser aceito na retomada"
    assert temp_was_discarded_before_ffmpeg["ok"] is True, "Temporário truncado deve ser descartado antes do FFmpeg"
    assert ffmpeg_calls["n"] == 1
    assert not temp.exists()
    assert mkv.read_bytes() == b"V" * 1_800_000


def test_remove_original_mix_backup_rejeita_temporario_truncado_por_tamanho_e_preserva_original(tmp_path, monkeypatch):
    import app.lossless_media as lm

    mkv = tmp_path / "gravacao_trunc_size.mkv"
    temp = tmp_path / ".gravacao_trunc_size.strip_backup_tmp.mkv"
    orig_bytes = b"O" * 2_000_000
    mkv.write_bytes(orig_bytes)
    temp.write_bytes(b"T" * 160_000)  # ~8% do original (5s de 60s)

    inspect_calls = {"temp": 0}
    ffmpeg_calls = {"n": 0}

    def fake_inspect(p):
        path = Path(p)
        if path == mkv:
            return {
                "audio_streams": 4,
                "video_streams": 1,
                "duration": 60.0,
                "is_normalized": True,
                "has_original_backup": True,
                "original_backup_index": 3,
            }
        inspect_calls["temp"] += 1
        return {
            "audio_streams": 3,
            "video_streams": 1,
            "duration": 60.0,
            "is_normalized": True,
            "has_original_backup": False,
            "original_backup_index": None,
        }

    def fake_run_trunc_output(cmd, **kw):
        # Antes de rodar o FFmpeg, o temporário pequeno pré-existente já deve ter sido descartado
        assert not temp.exists()
        ffmpeg_calls["n"] += 1
        # Simula FFmpeg gerando saída truncada (5s / 160 KB) mesmo com returncode=0
        Path(cmd[-1]).write_bytes(b"X" * 160_000)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", fake_inspect)
    monkeypatch.setattr(lm.subprocess, "run", fake_run_trunc_output)

    res = lm.remove_original_mix_backup(mkv)
    assert res["success"] is False
    assert not res.get("resumable")
    assert ffmpeg_calls["n"] == 1
    assert inspect_calls["temp"] == 0, "Temporário abaixo de 70% do tamanho deve ser rejeitado antes do ffprobe"
    assert not temp.exists(), "Temporário truncado deve ser descartado"
    assert mkv.read_bytes() == orig_bytes, "Vídeo original deve permanecer intacto"


# ------------------------------------------------------------------ 4. MAX_PATH em rename_mkv_and_srt


def test_rename_mkv_and_srt_respeita_max_path_com_pasta_jogo_e_titulo_longos(tmp_path):
    import app.lossless_media as lm

    # Pasta longa (~150 chars no total) + jogo de 120 chars + título de 120 chars
    pad = max(10, 150 - len(str(tmp_path)) - 20)
    deep_dir = tmp_path / ("obs_gravacoes_" + "a" * (pad // 2)) / ("temporada_" + "b" * (pad - pad // 2))
    deep_dir.mkdir(parents=True, exist_ok=True)
    assert 130 <= len(str(deep_dir)) <= 170

    orig_mkv = deep_dir / "2026-04-01 20-30-00.mkv"
    orig_srt = deep_dir / "2026-04-01 20-30-00.srt"
    orig_mkv.write_bytes(b"mkv")
    orig_srt.write_text("1\n00:00:00,000 --> 00:00:01,000\noi\n", encoding="utf-8")

    long_game = "G" * 120
    long_title = "T" * 120

    res = lm.rename_mkv_and_srt(orig_mkv, title=long_title, game_name=long_game)
    assert res["success"] is True

    new_mkv = Path(res["new_path"])
    assert new_mkv.exists()
    assert new_mkv.suffix == ".mkv"
    assert new_mkv.stem.startswith("2026-04-01 20-30-00")
    assert len(str(new_mkv)) < 260

    # Todos os caminhos temporários derivados (e com sufixo de colisão " (99)") devem ser < 260
    for suffix in (".audio_norm_tmp.mkv", ".strip_backup_tmp.mkv", ".chapters_tmp.mkv"):
        derived = new_mkv.with_name(f".{new_mkv.stem}{suffix}")
        derived_collision = new_mkv.with_name(f".{new_mkv.stem} (99){suffix}")
        assert len(str(derived)) < 260, f"Caminho temporário excedeu 260: {len(str(derived))}"
        assert len(str(derived_collision)) < 260, f"Caminho com colisão excedeu 260: {len(str(derived_collision))}"


# ------------------------------------------------------------------ 5. SegmentedAudioExtractor.terminate


def test_segmented_audio_extractor_terminate_aguarda_wait_apos_kill_antes_de_unlink(tmp_path, monkeypatch):
    import app.audio_pipeline as ap

    events = []

    class FakeProc:
        def __init__(self):
            self.wait_calls = 0

        def poll(self):
            return None

        def terminate(self):
            events.append("terminate")

        def kill(self):
            events.append("kill")

        def wait(self, timeout=None):
            self.wait_calls += 1
            events.append(f"wait_{self.wait_calls}:{timeout}")
            if self.wait_calls == 1:
                raise subprocess.TimeoutExpired(cmd="ffmpeg", timeout=timeout)
            return -9

    norm_tmp = tmp_path / ".video.audio_norm_tmp.mkv"
    norm_tmp.write_bytes(b"parcial")

    def fake_safe_unlink(path, missing_ok=True):
        events.append("safe_unlink_windows")
        Path(path).unlink(missing_ok=missing_ok)
        return True

    monkeypatch.setattr(ap, "safe_unlink_windows", fake_safe_unlink)
    monkeypatch.setattr(ap, "get_audio_stream_count_and_duration", lambda p: (2, 60.0))

    extractor = ap.SegmentedAudioExtractor(
        mkv_path=tmp_path / "video.mkv",
        seg_dir=tmp_path / "segs",
        norm_output_mkv=norm_tmp,
    )
    extractor.proc = FakeProc()
    extractor.terminate()

    assert events == ["terminate", "wait_1:5", "kill", "wait_2:5", "safe_unlink_windows"]
    assert not norm_tmp.exists()


# ------------------------------------------------------------------ 6. sync_obs_videos ignora .*_tmp.mkv


def test_sync_obs_videos_ignora_arquivos_temporarios_mkv(tmp_path, monkeypatch):
    import app.database as db

    db_path = tmp_path / "test_obs_sync.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()

    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()

    old_ts = time.time() - 3600
    arquivos = [
        "2026-04-01 20-00-00.mkv",
        ".video.audio_norm_tmp.mkv",
        ".video.chapters_tmp.mkv",
        ".video.strip_backup_tmp.mkv",
        ".outro_tmp.mkv",
    ]
    for nome in arquivos:
        p = obs_dir / nome
        p.write_bytes(b"conteudo" * 100)
        os.utime(p, (old_ts, old_ts))

    db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)

    videos = db.get_all_videos()
    nomes_no_banco = [v["filename"] for v in videos]
    assert nomes_no_banco == ["2026-04-01 20-00-00.mkv"]


# ------------------------------------------------------------------ 7. safe_write_text_windows e retentativa WinError 32


def test_safe_write_text_windows_retenta_winerror_32_e_preserva_original_em_erro(tmp_path, monkeypatch):
    dst = tmp_path / "capitulos.txt"
    dst.write_text("original\n", encoding="utf-8")

    real_replace = os.replace
    calls = {"n": 0}
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    def flaky_replace(a, b):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _make_win_permission_error(32, "sharing violation")
        return real_replace(a, b)

    monkeypatch.setattr(win_fs.os, "replace", flaky_replace)

    result = win_fs.safe_write_text_windows(dst, "00:00:00 - Início\n")
    assert result == dst
    assert dst.read_text(encoding="utf-8") == "00:00:00 - Início\n"
    assert calls["n"] == 3
    assert list(tmp_path.glob("*.tmp")) == []

    # Texto vazio não sobrescreve destino e limpa temporário
    with pytest.raises(OSError, match="vazio ou truncado"):
        win_fs.safe_write_text_windows(dst, "")
    assert dst.read_text(encoding="utf-8") == "00:00:00 - Início\n"
    assert list(tmp_path.glob("*.tmp")) == []


def test_retentativa_winerror_32_em_timeouts_lossless_extractor_e_cleanup_orfaos(tmp_path, monkeypatch):
    import app.audio_pipeline as ap
    import app.lossless_media as lm
    import app.worker_control as wc

    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)
    real_unlink = os.unlink

    def _install_flaky_unlink(fail_once_paths: set[str]):
        counts: dict[str, int] = {}

        def flaky_unlink(p, *args, **kwargs):
            key = str(p)
            counts[key] = counts.get(key, 0) + 1
            if key in fail_once_paths and counts[key] == 1:
                raise _make_win_permission_error(32, "em uso pelo antivírus")
            return real_unlink(p, *args, **kwargs)

        monkeypatch.setattr(win_fs.os, "unlink", flaky_unlink)
        return counts

    # 1) Timeout em export_lossless_highlight
    mkv = tmp_path / "sessao.mkv"
    mkv.write_bytes(b"0" * 4096)
    clips_dir = tmp_path / "clips"
    monkeypatch.setattr(lm, "CLIPS_DIR", clips_dir)
    monkeypatch.setattr(lm, "get_audio_stream_count_and_duration", lambda *a: (1, 120.0))

    created_clip: list[Path] = []
    counts_export_ref: list[dict[str, int]] = []

    def _timeout_export(cmd, **kwargs):
        if Path(cmd[0]).name.lower().startswith("ffprobe"):
            return SimpleNamespace(returncode=0, stdout="{}", stderr="")
        out = Path(cmd[-1])
        out.write_bytes(b"parcial")
        created_clip.append(out)
        counts_export_ref.append(_install_flaky_unlink({str(out)}))
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(lm, "run_silent", _timeout_export)
    res_exp = lm.export_lossless_highlight(mkv, 0.0, 10.0, "corte_win32")
    assert res_exp["success"] is False
    assert len(created_clip) == 1 and not created_clip[0].exists()
    assert counts_export_ref[0][str(created_clip[0])] == 2

    # 2) Timeout em embed_chapters_into_mkv
    monkeypatch.setattr(lm, "find_mkvpropedit", lambda: None)
    created_ch: list[Path] = []
    counts_ch_ref: list[dict[str, int]] = []

    def _timeout_chapters(cmd, **kwargs):
        if Path(cmd[0]).name.lower().startswith("ffprobe"):
            return SimpleNamespace(returncode=0, stdout="{}", stderr="")
        out = Path(cmd[-1])
        out.write_bytes(b"parcial")
        created_ch.append(out)
        counts_ch_ref.append(_install_flaky_unlink({str(out)}))
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(lm, "run_silent", _timeout_chapters)
    res_ch = lm.embed_chapters_into_mkv(mkv, [{"timestamp": "00:00:00", "title": "Intro"}], [])
    assert res_ch["success"] is False
    assert len(created_ch) == 1 and not created_ch[0].exists()
    assert counts_ch_ref[0][str(created_ch[0])] == 2

    # 3) SegmentedAudioExtractor.start() limpando WAV antigo e norm_output_mkv sob WinError 32
    seg_dir = tmp_path / "segs"
    seg_dir.mkdir()
    old_wav = seg_dir / "disc_0000.wav"
    old_wav.write_bytes(b"wav_parcial")
    norm_tmp = tmp_path / ".sessao.audio_norm_tmp.mkv"
    norm_tmp.write_bytes(b"mkv_parcial")

    counts_start = _install_flaky_unlink({str(old_wav), str(norm_tmp)})
    monkeypatch.setattr(ap, "get_audio_stream_count_and_duration", lambda p: (2, 60.0))

    class _FakeProc:
        def __init__(self):
            self.stdout = None
            self.stderr = None

        def poll(self):
            return 0

        def wait(self, timeout=None):
            return 0

    monkeypatch.setattr(ap, "popen_silent", lambda *a, **kw: _FakeProc())
    extractor = ap.SegmentedAudioExtractor(mkv_path=mkv, seg_dir=seg_dir, norm_output_mkv=norm_tmp)
    extractor.start()
    if extractor._reader_thread is not None:
        extractor._reader_thread.join(timeout=2)
    assert not old_wav.exists()
    assert not norm_tmp.exists()
    assert counts_start[str(old_wav)] == 2
    assert counts_start[str(norm_tmp)] == 2

    # 4) _cleanup_orphan_audio_norm_temps() sob WinError 32 (legado + curto)
    orphan_legacy = tmp_path / ".sessao.audio_norm_tmp.mkv"
    orphan_log = tmp_path / ".sessao.audio_norm_err.log"
    orphan_legacy.write_bytes(b"tmp")
    orphan_log.write_text("err", encoding="utf-8")
    counts_clean = _install_flaky_unlink({str(orphan_legacy), str(orphan_log)})
    wc._cleanup_orphan_audio_norm_temps(mkv)
    assert not orphan_legacy.exists()
    assert not orphan_log.exists()
    assert counts_clean[str(orphan_legacy)] == 2
    assert counts_clean[str(orphan_log)] == 2
