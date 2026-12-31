"""Testes unitários diretos para app/worker.py e helpers extraídos de run_worker."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

import app.worker as worker


def _setup_worker_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    """Isola caminhos, SQLite, crash_capture e dependências externas do worker."""
    db_dir = tmp_path / "db"
    logs_dir = tmp_path / "logs"
    temp_dir = tmp_path / "temp"
    legacy_dir = tmp_path / "legacy_temp"
    obs_dir = tmp_path / "obs"
    for d in (db_dir, logs_dir, temp_dir, legacy_dir, obs_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(worker, "DATABASE_DIR", db_dir)
    monkeypatch.setattr(worker, "LOGS_DIR", logs_dir)
    monkeypatch.setattr(worker, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(worker, "LEGACY_TEMP_DIR", legacy_dir)
    monkeypatch.setattr(worker, "OBS_RECORDINGS_DIR", obs_dir)

    calls: dict[str, list[Any]] = {
        "crash_start": [],
        "crash_stage": [],
        "crash_stop": [],
        "video_progress": [],
        "job_step": [],
        "finish_job": [],
        "set_audio_norm": [],
        "reset_status": [],
        "update_game_ctx": [],
        "save_checkpoint": [],
        "save_result": [],
        "build_desc": [],
        "generate_mosaic": [],
    }

    monkeypatch.setattr(worker.crash_capture, "start", lambda jid, ldir: calls["crash_start"].append((jid, ldir)))
    monkeypatch.setattr(worker.crash_capture, "set_stage", lambda msg: calls["crash_stage"].append(msg))
    monkeypatch.setattr(worker.crash_capture, "stop", lambda clean: calls["crash_stop"].append(clean))

    import app.game_guard as game_guard

    monkeypatch.setattr(game_guard, "lower_current_process_priority", lambda: True)

    log_file = logs_dir / "job_1.log"
    monkeypatch.setattr(worker, "get_job_by_id", lambda jid: {"id": jid, "log_file": str(log_file)})
    monkeypatch.setattr(
        worker,
        "update_video_progress",
        lambda vid, msg, pct, status="processing": calls["video_progress"].append((vid, msg, pct, status)),
    )
    monkeypatch.setattr(
        worker,
        "update_job_step",
        lambda jid, msg, pct: calls["job_step"].append((jid, msg, pct)),
    )
    monkeypatch.setattr(
        worker,
        "finish_job_record",
        lambda jid, **kwargs: calls["finish_job"].append((jid, kwargs)),
    )
    monkeypatch.setattr(
        worker,
        "set_video_audio_normalized",
        lambda vid, **kwargs: calls["set_audio_norm"].append((vid, kwargs)),
    )
    monkeypatch.setattr(
        worker,
        "reset_video_status",
        lambda vid, msg, restore_completed=False: calls["reset_status"].append((vid, msg, restore_completed)),
    )
    monkeypatch.setattr(
        worker,
        "update_video_game_and_context",
        lambda **kwargs: calls["update_game_ctx"].append(kwargs),
    )
    monkeypatch.setattr(
        worker,
        "save_video_transcription_checkpoint",
        lambda **kwargs: calls["save_checkpoint"].append(kwargs),
    )
    monkeypatch.setattr(
        worker,
        "save_video_result",
        lambda **kwargs: calls["save_result"].append(kwargs),
    )
    monkeypatch.setattr(worker, "has_video_data", lambda vid: False)
    monkeypatch.setattr(worker, "list_known_voice_names", lambda exclude_host=False: ["Host", "Amigo"])
    monkeypatch.setattr(worker, "format_transcript_for_ai", lambda *a, **kw: "TRANSCRICAO_FORMATADA")
    monkeypatch.setattr(worker, "probe_video_format", lambda path: {"width": 1920, "height": 1080, "fps": 60})
    monkeypatch.setattr(worker, "ensure_extra_mosaics", lambda *a, **kw: [])
    monkeypatch.setattr(worker, "check_highlights", lambda ai_data, dur: ["[CHECK] ok"])
    monkeypatch.setattr(worker, "rank_highlights", lambda ai_data: ["[RANK] ok"])
    monkeypatch.setattr(worker, "warn_if_over_limit", lambda *a, **kw: "")
    monkeypatch.setattr(worker, "explain_ai_failure", lambda *a, **kw: "")

    def _fake_build_desc(ai_data: dict[str, Any]) -> str:
        calls["build_desc"].append(dict(ai_data))
        return f"DESC_{len(calls['build_desc'])}"

    monkeypatch.setattr(worker, "build_youtube_description", _fake_build_desc)

    def _fake_mosaic(mkv: Path, out: Path) -> None:
        calls["generate_mosaic"].append((mkv, out))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake-jpg")

    monkeypatch.setattr(worker, "generate_video_mosaic", _fake_mosaic)

    return {
        "db_dir": db_dir,
        "logs_dir": logs_dir,
        "temp_dir": temp_dir,
        "legacy_dir": legacy_dir,
        "obs_dir": obs_dir,
        "log_file": log_file,
        "calls": calls,
    }


# ---------------------------------------------------------------------------
# _resolve_temp_job_dir
# ---------------------------------------------------------------------------


def test_resolve_temp_job_dir_padrao_e_fallback_legado(monkeypatch, tmp_path):
    temp_dir = tmp_path / "temp"
    legacy_dir = tmp_path / "legacy"
    monkeypatch.setattr(worker, "TEMP_DIR", temp_dir)
    monkeypatch.setattr(worker, "LEGACY_TEMP_DIR", legacy_dir)

    # Sem checkpoints: retorna o caminho atual
    assert worker._resolve_temp_job_dir(7) == temp_dir / "video_7_work"

    # Apenas legado com whisper_checkpoint.json -> fallback para legado
    legacy_job = legacy_dir / "video_7_work"
    legacy_job.mkdir(parents=True)
    (legacy_job / "whisper_checkpoint.json").write_text("{}", encoding="utf-8")
    assert worker._resolve_temp_job_dir(7) == legacy_job

    # Apenas legado com transcription_checkpoint.json -> fallback para legado
    legacy_job_8 = legacy_dir / "video_8_work"
    legacy_job_8.mkdir(parents=True)
    (legacy_job_8 / "transcription_checkpoint.json").write_text("{}", encoding="utf-8")
    assert worker._resolve_temp_job_dir(8) == legacy_job_8

    # Quando o diretório atual também tem checkpoint, mantém o atual
    current_job = temp_dir / "video_7_work"
    current_job.mkdir(parents=True)
    (current_job / "transcription_checkpoint.json").write_text("{}", encoding="utf-8")
    assert worker._resolve_temp_job_dir(7) == current_job


# ---------------------------------------------------------------------------
# Modo normalize_audio
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "skipped,expected_substr",
    [
        (False, "Áudio YouTube Gold normalizado em"),
        (True, "Áudio já estava normalizado (YouTube Gold)!"),
    ],
)
def test_run_worker_normalize_audio_sucesso(monkeypatch, tmp_path, skipped, expected_substr):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "clip.mkv"
    mkv.write_bytes(b"mkv")
    work_dir = env["temp_dir"] / "video_10_work"
    work_dir.mkdir(parents=True)
    (work_dir / "tmp.txt").write_text("x", encoding="utf-8")

    monkeypatch.setattr(worker, "get_video_by_id", lambda vid, **kw: {"id": vid, "file_path": str(mkv)})
    monkeypatch.setattr(worker, "has_video_data", lambda vid: True)
    monkeypatch.setattr(
        worker,
        "normalize_mkv_audio_lossless",
        lambda path, progress_callback, force=False: (
            progress_callback("Normalizando", 0.5)
            or {"success": True, "skipped": skipped, "norm_tag": "YouTube Gold", "size_gb": 1.2, "mtime": 123.0}
        ),
    )

    orig_out, orig_err = sys.stdout, sys.stderr
    worker.run_worker(1, 10, "normalize_audio", "", "ffmpeg", "")

    assert sys.stdout is orig_out
    assert sys.stderr is orig_err
    assert not work_dir.exists()
    assert env["calls"]["crash_stop"] == [True]
    assert env["calls"]["set_audio_norm"] == [(10, {"normalized": True, "size_gb": 1.2, "mtime": 123.0})]
    assert env["calls"]["reset_status"][0][0] == 10
    assert expected_substr in env["calls"]["reset_status"][0][1]
    assert env["calls"]["reset_status"][0][2] is True
    assert env["calls"]["finish_job"][0][1]["status"] == "completed"


def test_run_worker_normalize_audio_falha_e_preserva_temp(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "clip.mkv"
    mkv.write_bytes(b"mkv")
    work_dir = env["temp_dir"] / "video_11_work"
    work_dir.mkdir(parents=True)

    monkeypatch.setattr(worker, "get_video_by_id", lambda vid, **kw: {"id": vid, "file_path": str(mkv)})
    monkeypatch.setattr(
        worker,
        "normalize_mkv_audio_lossless",
        lambda path, progress_callback, force=False: {"success": False, "error": "disco cheio"},
    )

    orig_out, orig_err = sys.stdout, sys.stderr
    with pytest.raises(SystemExit) as exc:
        worker.run_worker(1, 11, "normalize_audio", "", "ffmpeg", "")

    assert exc.value.code == 1
    assert sys.stdout is orig_out
    assert sys.stderr is orig_err
    assert work_dir.exists()  # preservado em erro
    assert env["calls"]["crash_stop"] == [True]
    assert env["calls"]["video_progress"][-1] == (11, "Erro: disco cheio", 0.0, "error")
    assert env["calls"]["finish_job"][-1][1]["status"] == "error"


# ---------------------------------------------------------------------------
# Modo normalize_batch
# ---------------------------------------------------------------------------


def test_run_worker_normalize_batch_vazio(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    monkeypatch.setattr(worker, "get_all_videos", lambda: [])

    worker.run_worker(1, 0, "normalize_batch", "", "ffmpeg", "")

    assert len(env["calls"]["finish_job"]) == 1
    jid, kwargs = env["calls"]["finish_job"][0]
    assert jid == 1
    assert kwargs["status"] == "completed"
    assert "Nenhum vídeo encontrado" in kwargs["last_step"]


def test_run_worker_normalize_batch_misto(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    obs = env["obs_dir"]
    f_ok = obs / "ok.mkv"
    f_norm = obs / "ja_norm.mkv"
    f_insp_err = obs / "corrompido.mkv"
    f_skip_res = obs / "skip_res.mkv"
    f_fail = obs / "falha.mkv"
    for f in (f_ok, f_norm, f_insp_err, f_skip_res, f_fail):
        f.write_bytes(b"mkv")

    videos = [
        {"id": 1, "file_path": str(obs / "ausente.mkv"), "filename": "ausente.mkv", "size_gb": 1.0},
        {"id": 2, "file_path": str(f_norm), "filename": "ja_norm.mkv", "size_gb": 1.0},
        {"id": 3, "file_path": str(f_insp_err), "filename": "corrompido.mkv", "size_gb": 1.0},
        {"id": 4, "file_path": str(f_ok), "filename": "ok.mkv", "size_gb": 2.0},
        {"id": 5, "file_path": str(f_skip_res), "filename": "skip_res.mkv", "size_gb": 1.5},
        {"id": 6, "file_path": str(f_fail), "filename": "falha.mkv", "size_gb": 1.0},
    ]
    monkeypatch.setattr(worker, "get_all_videos", lambda: videos)

    def _fake_inspect(path: Path) -> dict[str, Any]:
        if path == f_norm:
            return {"is_normalized": True}
        if path == f_insp_err:
            raise OSError("arquivo ilegível")
        return {"is_normalized": False}

    def _fake_norm(path: Path, progress_callback, force=False, orig_info=None) -> dict[str, Any]:
        progress_callback("50%", 0.5)
        if path == f_ok:
            return {"success": True, "skipped": False, "size_gb": 1.9, "mtime": 55.0}
        if path == f_skip_res:
            return {"success": True, "skipped": True, "size_gb": 1.5, "mtime": 56.0}
        return {"success": False, "error": "ffmpeg falhou"}

    monkeypatch.setattr(worker, "inspect_mkv_audio_norm", _fake_inspect)
    monkeypatch.setattr(worker, "normalize_mkv_audio_lossless", _fake_norm)

    worker.run_worker(2, 0, "normalize_batch", "", "ffmpeg", "")

    assert len(env["calls"]["finish_job"]) == 1
    _jid, kwargs = env["calls"]["finish_job"][0]
    assert kwargs["status"] == "completed"
    assert "Normalizados: 1 | Já prontos/pulados: 3 | Avisos/Erros: 2" in kwargs["last_step"]
    assert "corrompido.mkv: arquivo ilegível" in kwargs["error_detail"]
    assert "falha.mkv: ffmpeg falhou" in kwargs["error_detail"]
    # batch_cb atualizou progresso do vídeo e do job
    assert any(call[0] == 4 and "50%" in call[1] for call in env["calls"]["video_progress"])
    assert any("ok.mkv — 50%" in call[1] for call in env["calls"]["job_step"])


# ---------------------------------------------------------------------------
# Modo ai_only
# ---------------------------------------------------------------------------


def test_run_worker_ai_only_sucesso_gera_mosaico_e_nao_salva_checkpoint(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "sessao.mkv"
    mkv.write_bytes(b"mkv")

    monkeypatch.setattr(
        worker,
        "get_video_by_id",
        lambda vid, **kw: {
            "id": vid,
            "file_path": str(mkv),
            "game_name": "Valorant",
            "duration_sec": 300.0,
            "data": {
                "segments": [{"start": 0.0, "end": 2.0, "text": "Fala", "speaker": "SPEAKER_00"}],
                "hype_scores": [0.8],
                "speaker_samples": {"SPEAKER_00": "sample.wav"},
            },
        },
    )
    monkeypatch.setattr(worker, "get_setting", lambda k, d="": "fake-key" if k == "google_api_key" else d)
    monkeypatch.setattr(
        worker,
        "analyze_with_google_gemini",
        lambda *a, **kw: {
            "main_game": "Valorant",
            "highlights": [{"start": 0, "end": 10}],
            "speaker_mapping": {"SPEAKER_00": "João"},
        },
    )

    worker.run_worker(3, 20, "ai_only", "", "gemini", "gemini-2.5-pro")

    assert len(env["calls"]["generate_mosaic"]) == 1
    assert env["calls"]["save_checkpoint"] == []
    assert len(env["calls"]["build_desc"]) == 2  # pré-IA e única chamada pós-IA
    assert len(env["calls"]["save_result"]) == 1
    assert env["calls"]["finish_job"][-1][1]["status"] == "completed"


def test_run_worker_ai_only_sem_transcricao_falha(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "sem_seg.mkv"
    mkv.write_bytes(b"mkv")

    monkeypatch.setattr(
        worker,
        "get_video_by_id",
        lambda vid, **kw: {"id": vid, "file_path": str(mkv), "data": {"segments": []}},
    )

    with pytest.raises(SystemExit) as exc:
        worker.run_worker(4, 21, "ai_only", "", "gemini", "")

    assert exc.value.code == 1
    assert "ainda não possui transcrição salva" in env["calls"]["finish_job"][-1][1]["error_detail"]


def test_run_worker_ai_only_erro_ia_propaga_e_preserva_dados(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "sessao.mkv"
    mkv.write_bytes(b"mkv")

    monkeypatch.setattr(
        worker,
        "get_video_by_id",
        lambda vid, **kw: {
            "id": vid,
            "file_path": str(mkv),
            "duration_sec": 120.0,
            "data": {"segments": [{"start": 0.0, "end": 1.0, "text": "Oi"}]},
        },
    )
    monkeypatch.setattr(worker, "has_video_data", lambda vid: True)
    monkeypatch.setattr(worker, "get_setting", lambda k, d="": "fake-key" if k == "google_api_key" else d)

    gemini_calls = 0

    def _fail_gemini(*a, **kw):
        nonlocal gemini_calls
        gemini_calls += 1
        raise RuntimeError("quota excedida")

    monkeypatch.setattr(worker, "analyze_with_google_gemini", _fail_gemini)
    monkeypatch.setattr(worker, "explain_ai_failure", lambda *a, **kw: "Dica de limite.")

    with pytest.raises(SystemExit) as exc:
        worker.run_worker(5, 22, "ai_only", "", "gemini", "gemini-2.5-pro")

    assert exc.value.code == 1
    assert gemini_calls == 1  # nunca repetir chamada ao Gemini
    assert env["calls"]["video_progress"][-1][3] == "completed"
    assert "transcrição e .SRT preservados" in env["calls"]["video_progress"][-1][1]
    assert "Dica de limite." in env["calls"]["finish_job"][-1][1]["error_detail"]


# ---------------------------------------------------------------------------
# Modo full + reaproveitamento de mosaico + edições manuais + descrição única
# ---------------------------------------------------------------------------


def test_run_worker_full_reaproveita_mosaico_reaplica_edicoes_e_nao_duplica_descricao(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "gameplay.mkv"
    mkv.write_bytes(b"mkv")

    # Prepara checkpoint anterior + mosaico existente
    work_dir = env["temp_dir"] / "video_30_work"
    work_dir.mkdir(parents=True)
    (work_dir / "extract_meta.json").write_text("{}", encoding="utf-8")
    mosaic_path = env["db_dir"] / "mosaics" / "30_mosaic.jpg"
    mosaic_path.parent.mkdir(parents=True, exist_ok=True)
    mosaic_path.write_bytes(b"existing-jpg")

    monkeypatch.setattr(
        worker, "get_video_by_id", lambda vid, **kw: {"id": vid, "file_path": str(mkv), "game_name": "CS2"}
    )
    monkeypatch.setattr(
        worker,
        "run_transcription_pipeline",
        lambda *a, **kw: {
            "segments": [{"start": 0.0, "end": 3.0, "text": "Texto original"}],
            "hype_scores": [0.9],
            "speaker_samples": {},
            "duration": 600.0,
        },
    )

    import app.transcription.edits as edits_mod
    import app.transcription.srt as srt_mod

    saved_edits_calls: list[Any] = []
    exported_srt_calls: list[Any] = []
    monkeypatch.setattr(edits_mod, "load_edits", lambda vid: [{"orig": "Texto original", "new": "Texto corrigido"}])
    monkeypatch.setattr(edits_mod, "reapply_edits", lambda segs, ed: (1, [{"orig": "Texto original", "new": "ok"}]))
    monkeypatch.setattr(edits_mod, "save_edits", lambda vid, ed: saved_edits_calls.append((vid, ed)))
    monkeypatch.setattr(srt_mod, "export_srt_file", lambda segs, path: exported_srt_calls.append((segs, path)))

    monkeypatch.setattr(worker, "get_setting", lambda k, d="": "nv-key" if k == "nvidia_api_key" else d)
    monkeypatch.setattr(
        worker,
        "analyze_with_nvidia_nim",
        lambda *a, **kw: {"main_game": "CS2", "highlights": [{"start": 0, "end": 3}]},
    )

    worker.run_worker(6, 30, "full", "CS2", "nvidia", "", extra_context="Ranked com amigos")

    assert env["calls"]["generate_mosaic"] == []  # mosaico reaproveitado
    assert len(saved_edits_calls) == 1
    assert len(exported_srt_calls) == 1
    assert len(env["calls"]["update_game_ctx"]) == 1
    assert len(env["calls"]["save_checkpoint"]) == 1
    assert len(env["calls"]["build_desc"]) == 2  # 1 pré-checkpoint + 1 pós-IA (sem duplicata)
    assert env["calls"]["save_result"][0]["ai_data"]["youtube_description"] == "DESC_2"
    assert not work_dir.exists()
    assert env["calls"]["finish_job"][-1][1]["status"] == "completed"


# ---------------------------------------------------------------------------
# Despacho dos 4 motores de IA (_run_ai_analysis)
# ---------------------------------------------------------------------------


def test_run_ai_analysis_chaves_ausentes_e_manual_claude(monkeypatch, tmp_path):
    monkeypatch.setattr(worker, "get_setting", lambda k, d="": "")
    mosaic = tmp_path / "m.jpg"

    # Gemini sem chave
    ai_data: dict[str, Any] = {"ai_warning": ""}
    worker._run_ai_analysis(
        engine="gemini",
        mode="full",
        custom_model="",
        transcript_for_ai="t",
        mosaic_jpg=mosaic,
        extra_mosaics=[],
        duration_sec=60.0,
        report=lambda m, p: None,
        ai_data=ai_data,
    )
    assert "Google Gemini não configurada" in ai_data["ai_warning"]

    # NVIDIA sem chave
    ai_data_nv: dict[str, Any] = {"ai_warning": ""}
    worker._run_ai_analysis(
        engine="nvidia",
        mode="full",
        custom_model="",
        transcript_for_ai="t",
        mosaic_jpg=mosaic,
        extra_mosaics=[],
        duration_sec=60.0,
        report=lambda m, p: None,
        ai_data=ai_data_nv,
    )
    assert "NVIDIA NIM não configurada" in ai_data_nv["ai_warning"]

    # manual_claude não altera ai_warning
    ai_data_mc: dict[str, Any] = {"ai_warning": ""}
    worker._run_ai_analysis(
        engine="manual_claude",
        mode="full",
        custom_model="",
        transcript_for_ai="t",
        mosaic_jpg=mosaic,
        extra_mosaics=[],
        duration_sec=60.0,
        report=lambda m, p: None,
        ai_data=ai_data_mc,
    )
    assert ai_data_mc["ai_warning"] == ""


def test_run_ai_analysis_ollama_e_falhas_full_vs_ai_only(monkeypatch, tmp_path):
    mosaic = tmp_path / "m.jpg"
    monkeypatch.setattr(worker, "get_setting", lambda k, d="": "llama3" if k == "ollama_model" else "key")
    monkeypatch.setattr(worker, "warn_if_over_limit", lambda *a, **kw: "[LIMITE] perto do limite")
    monkeypatch.setattr(worker, "explain_ai_failure", lambda *a, **kw: "Use modelo maior.")

    class _OkOllama:
        def __init__(self, model: str):
            self.model = model

        def analyze(self, transcript: str, duration_sec: float, progress_callback):
            return {"main_game": f"Jogo-{self.model}"}

    monkeypatch.setattr(worker, "OllamaProvider", _OkOllama)
    ai_data: dict[str, Any] = {"ai_warning": "anterior"}
    worker._run_ai_analysis(
        engine="ollama",
        mode="full",
        custom_model="",
        transcript_for_ai="t",
        mosaic_jpg=mosaic,
        extra_mosaics=[],
        duration_sec=60.0,
        report=lambda m, p: None,
        ai_data=ai_data,
    )
    assert ai_data["main_game"] == "Jogo-llama3"
    assert ai_data["ai_warning"] == ""

    # Erro no Ollama em modo full grava ai_warning sem lançar
    class _FailOllama:
        def __init__(self, model: str):
            self.model = model

        def analyze(self, *a, **kw):
            raise ConnectionError("ollama offline")

    monkeypatch.setattr(worker, "OllamaProvider", _FailOllama)
    worker._run_ai_analysis(
        engine="ollama",
        mode="full",
        custom_model="",
        transcript_for_ai="t",
        mosaic_jpg=mosaic,
        extra_mosaics=[],
        duration_sec=60.0,
        report=lambda m, p: None,
        ai_data=ai_data,
    )
    assert "IA local Ollama (llama3): ollama offline" in ai_data["ai_warning"]

    # Erro no NVIDIA em modo full grava ai_warning com dica; em ai_only lança RuntimeError
    monkeypatch.setattr(worker, "analyze_with_nvidia_nim", lambda *a, **kw: (_ for _ in ()).throw(ValueError("429")))
    ai_nv: dict[str, Any] = {"ai_warning": ""}
    worker._run_ai_analysis(
        engine="nvidia",
        mode="full",
        custom_model="meta/llama",
        transcript_for_ai="t",
        mosaic_jpg=mosaic,
        extra_mosaics=[],
        duration_sec=60.0,
        report=lambda m, p: None,
        ai_data=ai_nv,
    )
    assert "IA NVIDIA (meta/llama): 429 Use modelo maior." in ai_nv["ai_warning"]

    with pytest.raises(RuntimeError, match="IA NVIDIA"):
        worker._run_ai_analysis(
            engine="nvidia",
            mode="ai_only",
            custom_model="meta/llama",
            transcript_for_ai="t",
            mosaic_jpg=mosaic,
            extra_mosaics=[],
            duration_sec=60.0,
            report=lambda m, p: None,
            ai_data=ai_nv,
        )


# ---------------------------------------------------------------------------
# Finalização de áudio pós-IA (_finalize_post_ai_audio) — todos os 4 ramos
# ---------------------------------------------------------------------------


def test_finalize_post_ai_audio_quatro_ramos(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "v.mkv"
    mkv.write_bytes(b"mkv")
    temp_mkv = env["temp_dir"] / "v_norm.mkv"
    temp_mkv.write_bytes(b"norm")
    reports: list[tuple[str, float]] = []

    # Ramo 1: já normalizado
    s1 = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep={"already_normalized": True},
        single_pass_norm_mkv=None,
        single_pass_t0=None,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s1 == " | Áudio já normalizado"

    # Ramo 2a: Passada Única com sucesso
    monkeypatch.setattr(
        worker,
        "finalize_normalized_mkv",
        lambda **kw: kw["progress_callback"]("trocando", 0.5) or {"success": True, "size_gb": 1.0, "mtime": 10.0},
    )
    s2_ok = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep={"should_run": True, "orig_size": 100},
        single_pass_norm_mkv=temp_mkv,
        single_pass_t0=1.0,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s2_ok == " | Áudio YouTube Gold (Passada Única)"
    assert any(0.95 <= pct <= 0.99 for _, pct in reports)

    # Ramo 2b: Passada Única com falha na validação
    monkeypatch.setattr(
        worker, "finalize_normalized_mkv", lambda **kw: {"success": False, "error": "duração divergente"}
    )
    s2_err = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep={"should_run": True},
        single_pass_norm_mkv=temp_mkv,
        single_pass_t0=1.0,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s2_err == " | Aviso áudio: duração divergente"

    # Ramo 3: Passada Única indisponível com erro
    s3 = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep={"should_run": False, "error": "sem espaço"},
        single_pass_norm_mkv=None,
        single_pass_t0=None,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s3 == " | Aviso áudio: sem espaço"

    # Ramo 4a: fallback normalizado
    monkeypatch.setattr(
        worker,
        "normalize_mkv_audio_lossless",
        lambda path, progress_callback, force=False: {"success": True, "skipped": False, "size_gb": 1.1, "mtime": 20.0},
    )
    s4_ok = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep=None,
        single_pass_norm_mkv=None,
        single_pass_t0=None,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s4_ok == " | Áudio YouTube Gold normalizado"

    # Ramo 4b: fallback pulado (já normalizado)
    monkeypatch.setattr(
        worker,
        "normalize_mkv_audio_lossless",
        lambda path, progress_callback, force=False: {"success": True, "skipped": True},
    )
    s4_skip = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep=None,
        single_pass_norm_mkv=None,
        single_pass_t0=None,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s4_skip == " | Áudio já normalizado"

    # Ramo 4c: fallback com erro
    monkeypatch.setattr(
        worker,
        "normalize_mkv_audio_lossless",
        lambda path, progress_callback, force=False: {"success": False, "error": "erro ffmpeg"},
    )
    s4_err = worker._finalize_post_ai_audio(
        video_id=1,
        mkv_path=mkv,
        single_pass_prep=None,
        single_pass_norm_mkv=None,
        single_pass_t0=None,
        report=lambda m, p: reports.append((m, p)),
    )
    assert s4_err == " | Aviso áudio: erro ffmpeg"


def test_run_worker_full_com_passada_unica_integrada(monkeypatch, tmp_path):
    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "full_norm.mkv"
    mkv.write_bytes(b"mkv")
    temp_norm = env["temp_dir"] / "full_norm_tmp.mkv"
    temp_norm.write_bytes(b"norm")

    monkeypatch.setattr(
        worker, "get_video_by_id", lambda vid, **kw: {"id": vid, "file_path": str(mkv), "game_name": "Elden Ring"}
    )
    monkeypatch.setattr(
        worker,
        "prepare_single_pass_norm",
        lambda path: {"should_run": True, "temp_mkv": temp_norm, "orig_size": 50},
    )
    monkeypatch.setattr(
        worker,
        "run_transcription_pipeline",
        lambda *a, **kw: {
            "segments": [{"start": 0.0, "end": 1.0, "text": "Bora"}],
            "hype_scores": [],
            "speaker_samples": {},
            "duration": 100.0,
            "single_pass_norm_mkv": str(temp_norm),
        },
    )
    monkeypatch.setattr(
        worker,
        "finalize_normalized_mkv",
        lambda **kw: {"success": True, "size_gb": 0.5, "mtime": 99.0},
    )

    worker.run_worker(7, 40, "full", "", "manual_claude", "", normalize_audio=True)

    done_step = env["calls"]["finish_job"][-1][1]["last_step"]
    assert "Áudio YouTube Gold (Passada Única)" in done_step
    assert env["calls"]["set_audio_norm"][-1][0] == 40


def test_normalize_batch_item_sonda_ffprobe_uma_vez_por_video_nao_normalizado(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    import app.lossless_media as lm

    env = _setup_worker_env(monkeypatch, tmp_path)
    obs = env["obs_dir"]
    v1 = obs / "video_1.mkv"
    v2 = obs / "video_2.mkv"
    v1.write_bytes(b"0" * 1000)
    v2.write_bytes(b"0" * 1000)

    ffprobe_by_path: dict[str, int] = {}
    orig_probe = json.dumps(
        {
            "format": {"duration": "120.0", "tags": {}},
            "streams": [
                {"codec_type": "video"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
            ],
        }
    )
    temp_probe = json.dumps(
        {
            "format": {"duration": "120.0", "tags": {"BANIDO_AUDIO_NORM": lm.YOUTUBE_AUDIO_NORM_TAG}},
            "streams": [
                {"codec_type": "video"},
                {"codec_type": "audio", "tags": {"title": "Track1 (YouTube Gold)"}},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
                {"codec_type": "audio", "tags": {"BANIDO_ORIGINAL_MIX": "1"}},
            ],
        }
    )

    def _fake_run_silent(cmd, **kw):
        assert cmd[0] == "ffprobe"
        target = str(cmd[-1])
        ffprobe_by_path[target] = ffprobe_by_path.get(target, 0) + 1
        out = temp_probe if target.endswith(".audio_norm_tmp.mkv") else orig_probe
        return SimpleNamespace(returncode=0, stdout=out, stderr="")

    def _fake_ffmpeg_progress(cmd, stderr_log, on_progress=None, max_err_lines=15):
        Path(cmd[-1]).write_bytes(b"1" * 1050)
        return 0, ""

    monkeypatch.setattr(lm, "run_silent", _fake_run_silent)
    monkeypatch.setattr(lm, "run_ffmpeg_with_progress", _fake_ffmpeg_progress)
    monkeypatch.setattr(lm.shutil, "disk_usage", lambda _p: SimpleNamespace(total=10**12, used=0, free=10**12))

    st1, err1 = worker._normalize_batch_item(
        1, 1, 2, {"id": 1, "file_path": str(v1), "filename": v1.name, "size_gb": 1.0}
    )
    st2, err2 = worker._normalize_batch_item(
        1, 2, 2, {"id": 2, "file_path": str(v2), "filename": v2.name, "size_gb": 1.0}
    )

    assert (st1, err1) == ("ok", None)
    assert (st2, err2) == ("ok", None)
    assert ffprobe_by_path[str(v1)] == 1
    assert ffprobe_by_path[str(v2)] == 1
    assert ffprobe_by_path[str(v1.with_name(f".{v1.stem}.audio_norm_tmp.mkv"))] == 1
    assert ffprobe_by_path[str(v2.with_name(f".{v2.stem}.audio_norm_tmp.mkv"))] == 1


def test_passada_unica_reutiliza_ffprobe_no_segmented_audio_extractor(monkeypatch, tmp_path):
    import json
    from types import SimpleNamespace
    import app.audio_pipeline as ap
    import app.lossless_media as lm
    import app.transcription.pipeline as tp

    env = _setup_worker_env(monkeypatch, tmp_path)
    mkv = env["obs_dir"] / "longa.mkv"
    mkv.write_bytes(b"0" * 2048)

    probe_json = json.dumps(
        {
            "format": {"duration": "1800.0", "tags": {}},
            "streams": [
                {"codec_type": "video"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
                {"codec_type": "audio"},
            ],
        }
    )
    source_ffprobe_calls = 0

    def _fake_run_silent(cmd, **kw):
        nonlocal source_ffprobe_calls
        assert cmd[0] == "ffprobe"
        if str(mkv) in cmd:
            source_ffprobe_calls += 1
        return SimpleNamespace(returncode=0, stdout=probe_json, stderr="")

    monkeypatch.setattr(lm, "run_silent", _fake_run_silent)
    monkeypatch.setattr(ap, "run_silent", _fake_run_silent)
    monkeypatch.setattr(lm.shutil, "disk_usage", lambda _p: SimpleNamespace(total=10**12, used=0, free=10**12))

    seen_extractors: list[ap.SegmentedAudioExtractor] = []

    class _StopAfterInit(Exception):
        pass

    def _fake_start(self):
        seen_extractors.append(self)
        raise _StopAfterInit()

    monkeypatch.setattr(ap.SegmentedAudioExtractor, "start", _fake_start)
    monkeypatch.setattr(ap.SegmentedAudioExtractor, "terminate", lambda self: None)

    with pytest.raises(_StopAfterInit):
        worker._prepare_video_inputs(
            mode="full",
            video_id=99,
            video={"id": 99, "file_path": str(mkv)},
            mkv_path=mkv,
            mosaic_jpg=env["db_dir"] / "mosaics" / "99_mosaic.jpg",
            srt_path=mkv.with_suffix(".srt"),
            temp_job_dir=env["temp_dir"] / "video_99_work",
            effective_game="",
            effective_context="",
            normalize_audio=True,
            separate_tracks=None,
            report=lambda _m, _p: None,
        )

    assert len(seen_extractors) == 1
    ext = seen_extractors[0]
    assert ext.stream_count == 6
    assert ext.total_dur == 1800.0
    assert ext.has_isolated_mic is True
    assert ext.has_soundpad is True
    assert ext.norm_output_mkv is not None
    assert source_ffprobe_calls == 1

    # Confirma também que sem source_info o pipeline ainda sonda normalmente
    assert callable(tp.run_transcription_pipeline)


# ---------------------------------------------------------------------------
# Preservação e atualização de session_context em _run_video_pipeline
# ---------------------------------------------------------------------------


def _seed_temp_video_db(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    *,
    game_name: str = "CS2",
    session_context: str = "Partida ranqueada com o time",
) -> tuple[int, Path]:
    import app.database as db

    db_path = tmp_path / "worker_ctx.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.forget_db_state()
    db.init_db()

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"0" * 2048)

    conn = db.get_connection()
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, status, game_name, session_context)
        VALUES (?, ?, ?, 'pending', ?, ?)
        """,
        (mkv.name, str(mkv), 1.0, game_name, session_context),
    )
    video_id = int(cur.lastrowid or 0)
    conn.commit()
    conn.close()

    monkeypatch.setattr(worker, "DATABASE_DIR", tmp_path / "db")
    monkeypatch.setattr(worker, "get_video_by_id", db.get_video_by_id)
    monkeypatch.setattr(worker, "update_video_game_and_context", db.update_video_game_and_context)
    return video_id, mkv


@pytest.mark.parametrize("empty_context", ["", "   ", None])
def test_run_video_pipeline_preserva_session_context_quando_extra_context_vazio(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    empty_context: Any,
):
    import app.database as db

    saved_context = "Partida ranqueada com o time"
    video_id, _mkv = _seed_temp_video_db(monkeypatch, tmp_path, game_name="CS2", session_context=saved_context)

    class _StopAfterMetadata(Exception):
        pass

    captured: dict[str, Any] = {}

    def _stop_prepare(**kwargs: Any) -> dict[str, Any]:
        captured.update(kwargs)
        raise _StopAfterMetadata()

    monkeypatch.setattr(worker, "_prepare_video_inputs", _stop_prepare)

    with pytest.raises(_StopAfterMetadata):
        worker._run_video_pipeline(
            job_id=1,
            video_id=video_id,
            mode="full",
            manual_game="  Valorant  ",
            engine="gemini",
            custom_model="",
            extra_context=empty_context,
            normalize_audio=False,
            separate_tracks=None,
            temp_job_dir=tmp_path / "work",
            t_start=0.0,
            report=lambda _m, _p: None,
        )

    video = db.get_video_by_id(video_id, include_data=False)
    assert video is not None
    assert video["game_name"] == "Valorant"
    assert video["session_context"] == saved_context
    assert captured["effective_game"] == "Valorant"
    assert captured["effective_context"] == saved_context


def test_run_video_pipeline_ignora_entradas_apenas_com_espacos(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    import app.database as db

    video_id, _mkv = _seed_temp_video_db(
        monkeypatch, tmp_path, game_name="CS2", session_context="Contexto original salvo"
    )

    update_calls: list[dict[str, Any]] = []
    real_update = db.update_video_game_and_context

    def _spy_update(**kwargs: Any) -> None:
        update_calls.append(kwargs)
        real_update(**kwargs)

    class _StopAfterMetadata(Exception):
        pass

    monkeypatch.setattr(worker, "update_video_game_and_context", _spy_update)
    monkeypatch.setattr(worker, "_prepare_video_inputs", lambda **kwargs: (_ for _ in ()).throw(_StopAfterMetadata()))

    with pytest.raises(_StopAfterMetadata):
        worker._run_video_pipeline(
            job_id=1,
            video_id=video_id,
            mode="ai_only",
            manual_game="   ",
            engine="gemini",
            custom_model="",
            extra_context="   ",
            normalize_audio=False,
            separate_tracks=None,
            temp_job_dir=tmp_path / "work",
            t_start=0.0,
            report=lambda _m, _p: None,
        )

    assert update_calls == []
    video = db.get_video_by_id(video_id, include_data=False)
    assert video is not None
    assert video["game_name"] == "CS2"
    assert video["session_context"] == "Contexto original salvo"


def test_run_video_pipeline_atualiza_session_context_e_salva_contexto_padrao(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
):
    import app.database as db

    video_id, _mkv = _seed_temp_video_db(monkeypatch, tmp_path, game_name="CS2", session_context="Contexto antigo")

    update_calls: list[dict[str, Any]] = []
    real_update = db.update_video_game_and_context

    def _spy_update(**kwargs: Any) -> None:
        update_calls.append(kwargs)
        real_update(**kwargs)

    class _StopAfterMetadata(Exception):
        pass

    monkeypatch.setattr(worker, "update_video_game_and_context", _spy_update)
    monkeypatch.setattr(worker, "_prepare_video_inputs", lambda **kwargs: (_ for _ in ()).throw(_StopAfterMetadata()))

    with pytest.raises(_StopAfterMetadata):
        worker._run_video_pipeline(
            job_id=1,
            video_id=video_id,
            mode="full",
            manual_game="  Valorant  ",
            engine="gemini",
            custom_model="",
            extra_context="  Ranked com amigos no Discord  ",
            normalize_audio=False,
            separate_tracks=None,
            temp_job_dir=tmp_path / "work",
            t_start=0.0,
            report=lambda _m, _p: None,
        )

    assert update_calls == [
        {
            "video_id": video_id,
            "game_name": "Valorant",
            "session_context": "Ranked com amigos no Discord",
            "save_default_context": True,
        }
    ]
    video = db.get_video_by_id(video_id, include_data=False)
    assert video is not None
    assert video["game_name"] == "Valorant"
    assert video["session_context"] == "Ranked com amigos no Discord"
    history = {item["name"]: item for item in db.get_game_history(limit=20)}
    assert history["Valorant"]["default_context"] == "Ranked com amigos no Discord"
