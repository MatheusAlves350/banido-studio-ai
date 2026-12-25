import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from app import mosaic_generator as mg


def test_batch_command_abre_o_video_uma_vez_por_quadro_sem_decodificar_tudo(tmp_path):
    ts = [10.0, 20.5, 30.0]
    frames = [tmp_path / f"f{i}.jpg" for i in range(3)]
    cmd = mg.build_batch_command(Path("v.mkv"), ts, frames, 560, 315, use_cuda=True)
    assert cmd[0] == "ffmpeg"
    assert cmd.count("-i") == 3
    assert cmd.count("-ss") == 3
    assert cmd.count("-hwaccel") == 3
    assert cmd.count("-an") == 3
    assert cmd.count("-sn") == 3
    assert cmd.count("-dn") == 3
    assert "-ss" in cmd and cmd.index("-ss") < cmd.index("-i")  # salto rápido
    assert "20.50" in cmd
    assert all(str(f) in cmd for f in frames)
    assert "-hwaccel" not in mg.build_batch_command(Path("v.mkv"), ts, frames, 560, 315, use_cuda=False)


def test_extract_frames_fallback_cuda_para_cpu_loga_motivo(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        if "-hwaccel" in cmd:
            return subprocess.CompletedProcess(cmd, 1, b"", b"CUDA_ERROR_OUT_OF_MEMORY\nCannot load cuvid\n")
        for arg in cmd:
            if arg.endswith(".jpg"):
                Path(arg).write_bytes(b"x" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(mg.subprocess, "run", fake_run)
    frames, used_cuda = mg.extract_frames(Path("v.mkv"), [10.0, 20.0], tmp_path, 560, 315)

    assert used_cuda is False
    assert len(calls) == 2
    assert all(f is not None and f.exists() for f in frames)
    out = capsys.readouterr().out
    assert "lote CUDA incompleto/falhou" in out
    assert "CUDA_ERROR_OUT_OF_MEMORY" in out


def test_extract_frames_preserva_quadros_validos_em_falha_parcial(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        jpgs = [Path(arg) for arg in cmd if arg.endswith(".jpg")]
        if "-hwaccel" in cmd:
            # Simula lote CUDA gerando apenas 2 dos 3 quadros
            jpgs[0].write_bytes(b"a" * 2048)
            jpgs[2].write_bytes(b"c" * 2048)
            return subprocess.CompletedProcess(cmd, 1, b"", b"partial error\n")
        # Lote CPU deve receber apenas o quadro faltante (frame_1.jpg)
        for p in jpgs:
            p.write_bytes(b"b" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(mg.subprocess, "run", fake_run)
    frames, used_cuda = mg.extract_frames(Path("v.mkv"), [10.0, 20.0, 30.0], tmp_path, 560, 315)

    assert used_cuda is False
    assert len(calls) == 2
    assert calls[0].count("-i") == 3
    assert calls[1].count("-i") == 1
    assert "20.00" in calls[1]
    assert frames[0].read_bytes() == b"a" * 2048
    assert frames[1].read_bytes() == b"b" * 2048
    assert frames[2].read_bytes() == b"c" * 2048


def test_extract_frames_fallback_quadro_a_quadro_apenas_para_faltantes(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        jpgs = [Path(arg) for arg in cmd if arg.endswith(".jpg")]
        if len(calls) == 1:
            # Lote CUDA gera só o primeiro quadro
            jpgs[0].write_bytes(b"a" * 2048)
            return subprocess.CompletedProcess(cmd, 1, b"", b"cuda batch failed\n")
        if len(calls) == 2:
            # Lote CPU falha para o quadro restante
            return subprocess.CompletedProcess(cmd, 1, b"", b"cpu batch failed\n")
        if "-hwaccel" in cmd:
            # Fallback individual CUDA falha
            return subprocess.CompletedProcess(cmd, 1, b"", b"single cuda failed\n")
        # Fallback individual CPU extrai o quadro faltante
        jpgs[0].write_bytes(b"b" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(mg.subprocess, "run", fake_run)
    frames, used_cuda = mg.extract_frames(Path("v.mkv"), [10.0, 20.0], tmp_path, 560, 315)

    assert used_cuda is False
    assert len(calls) == 4  # batch CUDA, batch CPU (1 frame), single CUDA (1 frame), single CPU (1 frame)
    assert calls[2].count("-i") == 1 and "20.00" in calls[2]
    assert calls[3].count("-i") == 1 and "20.00" in calls[3]
    assert frames[0].read_bytes() == b"a" * 2048
    assert frames[1].read_bytes() == b"b" * 2048
    out = capsys.readouterr().out
    assert "extração quadro a quadro" in out


def test_extract_frames_divide_lote_cuda_em_sublotes_seguros_para_nvdec(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        for arg in cmd:
            if arg.endswith(".jpg"):
                Path(arg).write_bytes(b"x" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.delenv("BANIDO_MOSAIC_CUDA_BATCH", raising=False)
    monkeypatch.setattr(mg.subprocess, "run", fake_run)

    timestamps_16 = [float(i * 10) for i in range(16)]
    b16 = tmp_path / "b16"
    b16.mkdir()
    frames, used_cuda = mg.extract_frames(Path("v.mkv"), timestamps_16, b16, 560, 315)
    assert used_cuda is True
    assert len(frames) == 16 and all(f is not None and f.exists() for f in frames)
    assert len(calls) == 4
    assert all(c.count("-hwaccel") == 4 and c.count("-i") == 4 for c in calls)

    calls.clear()
    b2 = tmp_path / "b2"
    b2.mkdir()
    mg.extract_frames(Path("v.mkv"), [10.0, 20.0], b2, 560, 315)
    assert len(calls) == 1 and calls[0].count("-hwaccel") == 2

    calls.clear()
    b3 = tmp_path / "b3"
    b3.mkdir()
    mg.extract_frames(Path("v.mkv"), [10.0, 20.0, 30.0], b3, 560, 315)
    assert len(calls) == 1 and calls[0].count("-hwaccel") == 3


def test_get_cuda_batch_size_respeita_env_e_valida_faixa(tmp_path, monkeypatch):
    monkeypatch.delenv("BANIDO_MOSAIC_CUDA_BATCH", raising=False)
    assert mg.get_cuda_batch_size() == 4
    monkeypatch.setenv("BANIDO_MOSAIC_CUDA_BATCH", "2")
    assert mg.get_cuda_batch_size() == 2

    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        for arg in cmd:
            if arg.endswith(".jpg"):
                Path(arg).write_bytes(b"x" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.setattr(mg.subprocess, "run", fake_run)
    mg.extract_frames(Path("v.mkv"), [1.0, 2.0, 3.0, 4.0, 5.0], tmp_path, 560, 315)
    assert [c.count("-hwaccel") for c in calls] == [2, 2, 1]

    for invalido in ("0", "-3", "99", "abc", ""):
        monkeypatch.setenv("BANIDO_MOSAIC_CUDA_BATCH", invalido)
        assert mg.get_cuda_batch_size() == 4


def test_extract_frames_preserva_parciais_entre_sublotes_cuda_e_reprocessa_so_faltantes(tmp_path, monkeypatch, capsys):
    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        jpgs = [Path(arg) for arg in cmd if arg.endswith(".jpg")]
        if "-hwaccel" in cmd:
            if len(calls) == 1:
                for p in jpgs:
                    p.write_bytes(b"1" * 2048)
                return subprocess.CompletedProcess(cmd, 0, b"", b"")
            # Segundo sublote CUDA falha parcialmente: grava apenas 2 de 4
            jpgs[0].write_bytes(b"2" * 2048)
            jpgs[3].write_bytes(b"2" * 2048)
            return subprocess.CompletedProcess(cmd, 1, b"", b"nvdec partial error\n")
        for p in jpgs:
            p.write_bytes(b"c" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.delenv("BANIDO_MOSAIC_CUDA_BATCH", raising=False)
    monkeypatch.setattr(mg.subprocess, "run", fake_run)
    timestamps = [10.0 * (i + 1) for i in range(8)]
    frames, used_cuda = mg.extract_frames(Path("v.mkv"), timestamps, tmp_path, 560, 315)

    assert used_cuda is False
    assert len(calls) == 3  # sublote CUDA 1 (4), sublote CUDA 2 (4), lote CPU (2 faltantes)
    assert calls[0].count("-hwaccel") == 4
    assert calls[1].count("-hwaccel") == 4
    assert "-hwaccel" not in calls[2] and calls[2].count("-i") == 2
    assert "60.00" in calls[2] and "70.00" in calls[2]
    assert all(f is not None and f.exists() for f in frames)
    assert frames[0].read_bytes() == b"1" * 2048
    assert frames[4].read_bytes() == b"2" * 2048
    assert frames[5].read_bytes() == b"c" * 2048
    assert frames[6].read_bytes() == b"c" * 2048
    assert frames[7].read_bytes() == b"2" * 2048
    out = capsys.readouterr().out
    assert "lote CUDA incompleto/falhou" in out
    assert "faltam 2/8" in out


def test_extract_frames_interrompe_sublotes_cuda_apos_falha_total_sem_quadros(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, capture_output=True, check=False, **_kwargs):
        calls.append(cmd)
        if "-hwaccel" in cmd:
            return subprocess.CompletedProcess(cmd, 1, b"", b"CUDA_ERROR_NO_DEVICE\n")
        for arg in cmd:
            if arg.endswith(".jpg"):
                Path(arg).write_bytes(b"x" * 2048)
        return subprocess.CompletedProcess(cmd, 0, b"", b"")

    monkeypatch.delenv("BANIDO_MOSAIC_CUDA_BATCH", raising=False)
    monkeypatch.setattr(mg.subprocess, "run", fake_run)
    frames, used_cuda = mg.extract_frames(Path("v.mkv"), [float(i) for i in range(16)], tmp_path, 560, 315)

    assert used_cuda is False
    assert len(frames) == 16 and all(f is not None and f.exists() for f in frames)
    assert len(calls) == 2
    assert calls[0].count("-hwaccel") == 4
    assert "-hwaccel" not in calls[1] and calls[1].count("-i") == 16


@pytest.mark.skipif(not shutil.which("ffmpeg") or not shutil.which("ffprobe"), reason="ffmpeg ausente")
def test_mosaico_completo_em_video_sintetico(tmp_path):
    video = tmp_path / "teste.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=size=320x180:rate=10:duration=40",
            "-c:v",
            "libx264",
            "-g",
            "10",
            str(video),
        ],
        capture_output=True,
        check=True,
    )
    out = tmp_path / "mosaico.jpg"
    assert mg.generate_video_mosaic(video, out) is True
    with Image.open(out) as img:
        assert img.size == (2240, 1260)
    assert not (tmp_path / "temp_mosaic_mosaico").exists()
