"""FFmpeg travado não pode deixar o vídeo "processando" para sempre (issue #130)."""

import threading

import pytest

from app import audio_pipeline as ap


class _Relogio:
    def __init__(self):
        self.t = 1000.0

    def time(self):
        return self.t

    def sleep(self, seg):
        self.t += seg


class _ProcTravado:
    def __init__(self):
        self.encerrado = False

    def poll(self):
        return 0 if self.encerrado else None

    def terminate(self):
        self.encerrado = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        self.encerrado = True


def _extrator(tmp_path, monkeypatch, relogio):
    monkeypatch.setattr(ap, "get_audio_stream_count_and_duration", lambda p: (1, 3600.0))
    monkeypatch.setattr(ap, "time", relogio)
    seg_dir = tmp_path / "seg"
    seg_dir.mkdir()
    ext = ap.SegmentedAudioExtractor(tmp_path / "video.mkv", seg_dir)
    ext.proc = _ProcTravado()
    ext.done_event = threading.Event()
    return ext, seg_dir


def test_bloco_que_nunca_fecha_vira_erro_claro(tmp_path, monkeypatch):
    relogio = _Relogio()
    ext, seg_dir = _extrator(tmp_path, monkeypatch, relogio)
    (seg_dir / "disc_0000.wav").write_bytes(b"x" * 100)
    ext.current_sec = 290.0

    with pytest.raises(RuntimeError) as erro:
        ext.wait_for_chunk(0)

    assert "parou de avançar" in str(erro.value)
    assert "00:04:50" in str(erro.value)
    assert ext.proc.encerrado is True
    assert relogio.t - 1000.0 >= ext.STALL_TIMEOUT_SEC


def test_pre_buffer_parado_tambem_para(tmp_path, monkeypatch):
    relogio = _Relogio()
    ext, _ = _extrator(tmp_path, monkeypatch, relogio)

    with pytest.raises(RuntimeError):
        ext.wait_for_prebuffer(min_chunks=3)
    assert ext.proc.encerrado is True


def test_ffmpeg_lento_mas_andando_nao_e_interrompido(tmp_path, monkeypatch):
    relogio = _Relogio()
    ext, seg_dir = _extrator(tmp_path, monkeypatch, relogio)
    bloco = seg_dir / "disc_0000.wav"
    bloco.write_bytes(b"")
    sleep_original = relogio.sleep
    passos = {"n": 0}

    def sleep_que_escreve(seg):
        sleep_original(seg)
        passos["n"] += 1
        # A cada ~4 minutos o FFmpeg grava mais um pouco.
        if passos["n"] % 960 == 0:
            with bloco.open("ab") as fh:
                fh.write(b"x")
        # Depois de ~40 minutos, o bloco seguinte aparece e o bloco 0 fica pronto.
        if relogio.t - 1000.0 > 2400:
            (seg_dir / "disc_0001.wav").write_bytes(b"x")

    monkeypatch.setattr(relogio, "sleep", sleep_que_escreve)

    assert ext.wait_for_chunk(0) is True
    assert ext.proc.encerrado is False


def test_extracao_concluida_nao_dispara_o_vigia(tmp_path, monkeypatch):
    relogio = _Relogio()
    ext, _ = _extrator(tmp_path, monkeypatch, relogio)
    ext.returncode = 0
    ext.done_event.set()
    relogio.t += 10_000
    ext.check_stalled()
    assert ext.wait_for_chunk(0) is False
