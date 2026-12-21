"""Testes unitários para os helpers compartilhados de progresso do FFmpeg."""
import subprocess
from typing import List, Tuple

import pytest

from app import audio_pipeline as ap
from app import lossless_media as lm


class _FakeProc:
    def __init__(self, stdout_lines=None, returncode=0, stderr_file=None, stderr_lines=None):
        self.stdout = iter(stdout_lines) if stdout_lines is not None else None
        self.returncode = returncode
        self._stderr_file = stderr_file
        self._stderr_lines = stderr_lines or []

    def wait(self):
        if self._stderr_file is not None and self._stderr_lines:
            self._stderr_file.write("\n".join(self._stderr_lines) + "\n")
            self._stderr_file.flush()
        return self.returncode


def test_read_stderr_tail_casos_de_borda(tmp_path):
    ausente = tmp_path / "nao_existe.err"
    assert ap.read_stderr_tail(ausente) == ""

    vazio = tmp_path / "vazio.err"
    vazio.write_text("", encoding="utf-8")
    assert ap.read_stderr_tail(vazio) == ""

    curto = tmp_path / "curto.err"
    curto.write_text("linha 1\nlinha 2\nlinha 3\n", encoding="utf-8")
    assert ap.read_stderr_tail(curto) == "linha 1\nlinha 2\nlinha 3"
    assert ap.read_stderr_tail(curto, max_lines=2) == "linha 2\nlinha 3"
    assert ap.read_stderr_tail(curto, max_lines=0) == ""

    longo = tmp_path / "longo.err"
    todas = [f"erro linha {i}" for i in range(1, 26)]
    longo.write_text("\n".join(todas) + "\n", encoding="utf-8")
    assert ap.read_stderr_tail(longo) == "\n".join(todas[-15:])

    bytes_invalidos = tmp_path / "invalid_utf8.err"
    bytes_invalidos.write_bytes(b"ok\n\xff\xfe linha quebrada\n")
    cauda = ap.read_stderr_tail(bytes_invalidos)
    assert "ok" in cauda
    assert "linha quebrada" in cauda

    # Diretório não pode ser lido como arquivo de texto -> deve retornar ""
    assert ap.read_stderr_tail(tmp_path) == ""


def test_consume_ffmpeg_progress_normal_e_malformado():
    eventos: List[Tuple[str, float, str]] = []
    linhas = [
        "  out_time=00:00:05.123456  \n",
        "  speed= 2.50x \n",
        "out_time=00:01:30.999999\n",
        "out_time=N/A\n",
        "out_time=invalido\n",
        "out_time=\n",
        "speed=4.1x\n",
        "out_time=01:02:03.456789\n",
        "progress=end\n",
    ]

    ap.consume_ffmpeg_progress(linhas, lambda s, sec, spd: eventos.append((s, sec, spd)))

    assert eventos == [
        ("00:00:05", 5.0, ""),
        ("00:01:30", 90.0, "2.50x"),
        ("N/A", 0.0, "2.50x"),
        ("invalido", 0.0, "2.50x"),
        ("", 0.0, "2.50x"),
        ("01:02:03", 3723.0, "4.1x"),
    ]


def test_consume_ffmpeg_progress_stdout_nulo_e_sem_callback():
    ap.consume_ffmpeg_progress(None, lambda s, sec, spd: pytest.fail("não deveria chamar"))

    consumidas = []

    def _gerador():
        for linha in ["speed=1.0x\n", "out_time=00:00:01.000000\n"]:
            consumidas.append(linha)
            yield linha

    ap.consume_ffmpeg_progress(_gerador(), None)
    assert len(consumidas) == 2


def test_run_ffmpeg_with_progress_sucesso_e_falha(tmp_path, monkeypatch):
    popen_calls = []

    def _fake_popen_ok(cmd, **kwargs):
        popen_calls.append((cmd, kwargs))
        return _FakeProc(
            stdout_lines=["speed=3.2x\n", "out_time=00:00:10.500000\n"],
            returncode=0,
            stderr_file=kwargs["stderr"],
            stderr_lines=["aviso qualquer"],
        )

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen_ok)
    stderr_ok = tmp_path / "ok.err"
    eventos: List[Tuple[str, float, str]] = []
    rc, tail = ap.run_ffmpeg_with_progress(
        ["ffmpeg", "-i", "in.mkv"],
        stderr_ok,
        on_progress=lambda s, sec, spd: eventos.append((s, sec, spd)),
    )

    assert rc == 0
    assert tail == ""
    assert eventos == [("00:00:10", 10.0, "3.2x")]
    assert len(popen_calls) == 1
    _, kw = popen_calls[0]
    assert kw["stdout"] == subprocess.PIPE
    assert kw["text"] is True
    assert kw["encoding"] == "utf-8"
    assert kw["errors"] == "replace"
    assert kw["bufsize"] == 1

    linhas_erro = [f"stderr linha {i}" for i in range(1, 21)]

    def _fake_popen_fail(cmd, **kwargs):
        return _FakeProc(
            stdout_lines=["out_time=00:00:02.000000\n"],
            returncode=1,
            stderr_file=kwargs["stderr"],
            stderr_lines=linhas_erro,
        )

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen_fail)
    stderr_fail = tmp_path / "fail.err"
    rc_fail, tail_fail = ap.run_ffmpeg_with_progress(["ffmpeg"], stderr_fail)
    assert rc_fail == 1
    assert tail_fail == "\n".join(linhas_erro[-15:])

    rc_custom, tail_custom = ap.run_ffmpeg_with_progress(["ffmpeg"], stderr_fail, max_err_lines=4)
    assert rc_custom == 1
    assert tail_custom == "\n".join(linhas_erro[-4:])


def test_extract_audio_tracks_preserva_throttling_e_erro(tmp_path, monkeypatch, capsys):
    mkv = tmp_path / "video.mkv"
    mkv.write_bytes(b"fake")
    temp_dir = tmp_path / "temp"

    monkeypatch.setattr(ap, "get_audio_stream_count_and_duration", lambda p: (1, 100.0))

    linhas = [
        "speed=2.0x\n",
        "out_time=00:00:01.000000\n",  # 1 - (-5) >= 3 -> callback; 1 - (-15) = 16 < 20 -> sem log
        "out_time=00:00:02.500000\n",  # 2.5 - 1 = 1.5 < 3 -> sem callback
        "out_time=00:00:05.000000\n",  # 5 - 1 = 4 >= 3 -> callback; 5 - (-15) = 20 >= 20 -> log
        "out_time=00:00:25.000000\n",  # 25 - 5 = 20 >= 3 -> callback e log
    ]

    def _fake_popen(cmd, **kwargs):
        (temp_dir / "track3_discord.wav").write_bytes(b"wav")
        return _FakeProc(stdout_lines=linhas, returncode=0, stderr_file=kwargs["stderr"])

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen)

    callbacks: List[Tuple[str, float]] = []
    res = ap.extract_audio_tracks(mkv, temp_dir, progress_callback=lambda msg, pct: callbacks.append((msg, pct)))
    out = capsys.readouterr().out

    assert res["has_isolated_mic"] is False
    assert (temp_dir / "track2_mic.wav").exists()
    # Callback inicial + 3 atualizações (1s, 5s, 25s)
    assert len(callbacks) == 4
    assert "00:00:01 / 00:01:40" in callbacks[1][0]
    assert "(2.0x)" in callbacks[1][0]
    assert callbacks[1][1] == pytest.approx(0.06 + (1.0 / 100.0) * 0.19)
    assert "00:00:05 / 00:01:40" in callbacks[2][0]
    assert "00:00:25 / 00:01:40" in callbacks[3][0]
    assert out.count("[FFMPEG] Progresso de áudio:") == 2
    assert "00:00:05 / 00:01:40 (5%) | Velocidade: 2.0x" in out
    assert "00:00:25 / 00:01:40 (25%) | Velocidade: 2.0x" in out

    # Caso de falha
    linhas_erro = [f"falha {i}" for i in range(1, 20)]

    def _fake_popen_fail(cmd, **kwargs):
        return _FakeProc(stdout_lines=[], returncode=2, stderr_file=kwargs["stderr"], stderr_lines=linhas_erro)

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen_fail)
    with pytest.raises(RuntimeError) as exc:
        ap.extract_audio_tracks(mkv, tmp_path / "temp_fail")

    assert "FFmpeg falhou ao extrair faixas (código 2):" in str(exc.value)
    assert "falha 19" in str(exc.value)


def test_segmented_audio_extractor_start_delega_progresso_e_erro(tmp_path, monkeypatch, capsys):
    relogio = {"t": 100.0}

    def _fake_time():
        relogio["t"] += 10.0
        return relogio["t"]

    monkeypatch.setattr(ap, "get_audio_stream_count_and_duration", lambda p: (1, 100.0))
    monkeypatch.setattr(ap.time, "time", _fake_time)

    linhas_erro = [f"seg erro {i}" for i in range(1, 20)]

    def _fake_popen(cmd, **kwargs):
        return _FakeProc(
            stdout_lines=[
                "speed=5.0x\n",
                "out_time=00:00:10.000000\n",
                "out_time=00:00:20.000000\n",
                "out_time=00:00:30.000000\n",
            ],
            returncode=1,
            stderr_file=kwargs["stderr"],
            stderr_lines=linhas_erro,
        )

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen)

    ext = ap.SegmentedAudioExtractor(tmp_path / "video.mkv", tmp_path / "seg")
    ext.start()
    assert ext.done_event.wait(timeout=5.0)
    out = capsys.readouterr().out

    assert ext.current_sec == 30.0
    assert ext.current_speed == "5.0x"
    assert ext.returncode == 1
    assert ext.error_tail == "\n".join(linhas_erro[-15:])
    assert "[FFMPEG] Progresso de áudio (SSD): 00:00:10 / 00:01:40 (10%) | Velocidade: 5.0x" in out
    assert "[FFMPEG] Progresso de áudio (SSD): 00:00:30 / 00:01:40 (30%) | Velocidade: 5.0x" in out


def test_normalize_mkv_audio_lossless_throttling_e_falhas(tmp_path, monkeypatch, capsys):
    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"x" * 1024)

    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {
            "audio_streams": 1,
            "video_streams": 1,
            "duration": 100.0,
            "is_normalized": False,
            "has_original_backup": False,
        },
    )

    tempos = iter([100.0, 100.0, 101.0, 102.5, 115.0, 120.0])
    monkeypatch.setattr(lm.time, "time", lambda: next(tempos, 120.0))

    linhas_erro = [f"norm err {i}" for i in range(1, 20)]

    def _fake_popen_fail(cmd, **kwargs):
        return _FakeProc(
            stdout_lines=[
                "speed=3.5x\n",
                "out_time=00:00:10.000000\n",  # now=100.0 -> cb e log (last=0.0)
                "out_time=00:00:20.000000\n",  # now=101.0 -> throttled
                "out_time=00:00:30.000000\n",  # now=102.5 -> cb (>=2s), sem log (<12s)
                "out_time=00:00:40.000000\n",  # now=115.0 -> cb e log (>=12s)
            ],
            returncode=1,
            stderr_file=kwargs["stderr"],
            stderr_lines=linhas_erro,
        )

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen_fail)

    callbacks: List[Tuple[str, float]] = []
    res_fail = lm.normalize_mkv_audio_lossless(mkv, progress_callback=lambda msg, pct: callbacks.append((msg, pct)))
    out = capsys.readouterr().out

    assert res_fail["success"] is False
    assert "FFmpeg falhou (código 1):" in res_fail["error"]
    assert "norm err 19" in res_fail["error"]
    # Callback inicial + 3 atualizações (10s, 30s, 40s)
    assert len(callbacks) == 4
    assert "00:00:10 / 00:01:40" in callbacks[1][0]
    assert "(3.5x)" in callbacks[1][0]
    assert "00:00:30 / 00:01:40" in callbacks[2][0]
    assert "00:00:40 / 00:01:40" in callbacks[3][0]
    assert out.count("[AUDIO NORM] Progresso:") == 2

    # Caso returncode == 0 mas arquivo temporário não foi criado: deve ler stderr_log via read_stderr_tail
    def _fake_popen_no_output(cmd, **kwargs):
        return _FakeProc(
            stdout_lines=[],
            returncode=0,
            stderr_file=kwargs["stderr"],
            stderr_lines=["sem arquivo de saida"],
        )

    monkeypatch.setattr(ap.subprocess, "Popen", _fake_popen_no_output)
    res_missing = lm.normalize_mkv_audio_lossless(mkv)
    assert res_missing["success"] is False
    assert "FFmpeg falhou (código 0): sem arquivo de saida" in res_missing["error"]
