"""Testes para audição multi-trecho, confirmação em lote reversível e gerenciador de perfis."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import soundfile as sf
from fastapi import HTTPException
from fastapi.testclient import TestClient

import app.config as app_config
import app.main as app_main
import app.routers.voices as voices_router
import app.voice_bank as vb
import app.voice_bank_refinement as vb_ref
import app.voice_bank_samples as vb_samples


def _write_wav(path: Path, seconds: float = 2.0, sr: int = 16000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.full(int(sr * seconds), 0.12, dtype=np.float32)
    sf.write(str(path), data, sr, subtype="PCM_16")


def test_collect_speaker_samples_stores_up_to_five_candidates_and_backwards_compat():
    segments = []
    # 7 segmentos para Voz_1 (2 com multi_speaker, 5 limpos de qualidades distintas)
    for i in range(7):
        segments.append(
            {
                "start": float(i * 10),
                "end": float(i * 10 + (4.5 if i < 5 else 3.0)),
                "text": f"Fala numero {i} da Voz 1",
                "speaker": "Voz_1",
                "cluster_tag": "Voz_1",
                "speaker_confidence": 0.95 - i * 0.05,
                "multi_speaker": i >= 5,
            }
        )
    discord_indices = list(range(len(segments)))
    samples = vb_ref._collect_speaker_samples(
        segments=segments,
        discord_indices=discord_indices,
        min_sub_sim={i: 1.0 for i in discord_indices},
        noisy_windows=set(),
        known_bank={},
        max_sim_by_friend={},
        generic_skip={"discord", "vários", "varios"},
    )

    assert "Voz_1" in samples
    entry = samples["Voz_1"]
    assert "candidates" in entry
    assert len(entry["candidates"]) == 5
    # Top-level mantém retrocompatibilidade com o melhor candidato
    assert entry["start"] == entry["candidates"][0]["start"]
    assert entry["end"] == entry["candidates"][0]["end"]
    assert entry["text"] == entry["candidates"][0]["text"]
    # Todos os 5 candidatos selecionados devem ser os limpos (índices 0..4)
    cand_starts = [c["start"] for c in entry["candidates"]]
    assert all(s < 50.0 for s in cand_starts)


def test_preview_speaker_audio_supports_clip_index_and_legacy_fallback(tmp_path, monkeypatch):
    mkv_file = tmp_path / "rec.mkv"
    mkv_file.write_bytes(b"fake-mkv")
    monkeypatch.setattr(voices_router, "TEMP_DIR", tmp_path / "temp")

    extracted_ranges: list[tuple[float, float]] = []

    def fake_extract(mkv_path, start_sec, end_sec, out_wav, is_host=False):
        extracted_ranges.append((start_sec, end_sec))
        _write_wav(out_wav, seconds=1.5)
        return True

    monkeypatch.setattr(voices_router, "extract_speaker_preview_wav", fake_extract)

    # Caso 1: vídeo novo com `candidates`
    new_video = {
        "id": 10,
        "file_path": str(mkv_file),
        "mtime": 1700000000,
        "data": {
            "speaker_samples": {
                "Voz_1": {
                    "start": 10.0,
                    "end": 14.0,
                    "text": "Primeiro trecho",
                    "candidates": [
                        {"start": 10.0, "end": 14.0, "text": "Primeiro trecho"},
                        {"start": 25.0, "end": 30.0, "text": "Segundo trecho"},
                        {"start": 42.0, "end": 46.5, "text": "Terceiro trecho"},
                    ],
                }
            },
            "segments": [],
        },
    }
    monkeypatch.setattr(
        voices_router,
        "get_video_data_fields",
        lambda vid, fields: {**new_video, "has_data": True} if vid == 10 else None,
    )

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})
    r0 = client.get("/api/speakers/preview/10/Voz_1?clip_index=0")
    assert r0.status_code == 200
    assert r0.headers["content-type"].startswith("audio/wav")

    r2 = client.get("/api/speakers/preview/10/Voz_1?clip_index=2")
    assert r2.status_code == 200
    assert extracted_ranges == [(10.0, 14.0), (42.0, 46.5)]

    assert client.get("/api/speakers/preview/10/Voz_1?clip_index=-1").status_code == 400
    assert client.get("/api/speakers/preview/10/Voz_1?clip_index=3").status_code == 404

    # Caso 2: vídeo legado sem `candidates`, recorrendo aos segmentos ranqueados
    legacy_video = {
        "id": 11,
        "file_path": str(mkv_file),
        "mtime": 1700000001,
        "data": {
            "speaker_samples": {
                "Voz_2": {
                    "start": 5.0,
                    "end": 9.0,
                    "text": "Fala antiga principal",
                }
            },
            "segments": [
                {
                    "start": 5.0,
                    "end": 9.0,
                    "text": "Fala antiga principal",
                    "cluster_tag": "Voz_2",
                    "speaker": "Voz_2",
                    "speaker_confidence": 0.9,
                },
                {
                    "start": 60.0,
                    "end": 65.0,
                    "text": "Fala alternativa 1",
                    "cluster_tag": "Voz_2",
                    "speaker": "Voz_2",
                    "speaker_confidence": 0.85,
                },
                {
                    "start": 120.0,
                    "end": 124.0,
                    "text": "Fala alternativa 2",
                    "cluster_tag": "Voz_2",
                    "speaker": "Voz_2",
                    "speaker_confidence": 0.8,
                },
            ],
        },
    }
    monkeypatch.setattr(
        voices_router,
        "get_video_data_fields",
        lambda vid, fields: {**legacy_video, "has_data": True} if vid == 11 else None,
    )
    extracted_ranges.clear()
    r_leg0 = client.get("/api/speakers/preview/11/Voz_2?clip_index=0")
    r_leg1 = client.get("/api/speakers/preview/11/Voz_2?clip_index=1")
    assert r_leg0.status_code == 200
    assert r_leg1.status_code == 200
    assert extracted_ranges[0] == (5.0, 9.0)
    assert extracted_ranges[1] == (60.0, 65.0)


def test_harvest_friend_samples_includes_video_provenance(tmp_path, monkeypatch):
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    monkeypatch.setattr(vb_samples, "get_audio_stream_count_and_duration", lambda p: (3, 120.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())
    monkeypatch.setattr(
        vb_samples,
        "extract_embedding_for_segment",
        lambda clf, chunk, sr: np.ones(16, dtype=np.float32),
    )

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        out_path = Path(cmd[-1])
        _write_wav(out_path, seconds=2.5)
        return type("Res", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(vb_samples, "run_silent", fake_run_silent)

    mkv_path = tmp_path / "video.mkv"
    mkv_path.write_bytes(b"mkv")
    segs = [
        {"start": 12.0, "end": 15.5, "speaker": "Voz_1", "cluster_tag": "Voz_1", "text": "Oi"},
    ]
    res = vb_samples.harvest_friend_voice_samples_from_mkv(
        mkv_path=mkv_path,
        segments=segs,
        speaker_tag="Voz_1",
        friend_name="Kaio",
        max_samples=3,
        video_id=42,
    )
    assert len(res["samples_saved"]) == 1
    fname = res["samples_saved"][0]
    assert fname.startswith("amostra_v42_")
    assert fname.endswith("_12s.wav")
    assert (vb.VOICE_BANK_DIR / "Kaio" / fname).is_file()


def test_confirm_batch_and_undo_reverts_segments_srt_and_samples(tmp_path, monkeypatch):
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True)
    mkv_file = obs_dir / "sessao.mkv"
    mkv_file.write_bytes(b"mkv")
    srt_file = obs_dir / "sessao.srt"

    bank_dir = tmp_path / "vozes_amigos"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(app_config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)

    # Perfil Kaio já tem 1 amostra antiga para validar rebuild após desfazer
    _write_wav(bank_dir / "Kaio" / "antiga.wav", seconds=2.0)

    state: dict[str, Any] = {
        "id": 7,
        "file_path": str(mkv_file),
        "srt_path": str(srt_file),
        "game_name": "Overwatch",
        "duration_sec": 100.0,
        "mosaic_path": "",
        "session_context": "",
        "data": {
            "segments": [
                {"start": 1.0, "end": 4.0, "text": "Fala A", "speaker": "Voz_1", "cluster_tag": "Voz_1"},
                {"start": 5.0, "end": 8.0, "text": "Fala B", "speaker": "Voz_2", "cluster_tag": "Voz_2"},
            ],
            "speaker_samples": {
                "Voz_1": {
                    "start": 1.0,
                    "end": 4.0,
                    "text": "Fala A",
                    "known": False,
                    "avg_confidence": 0.6,
                    "segment_count": 1,
                },
                "Voz_2": {
                    "start": 5.0,
                    "end": 8.0,
                    "text": "Fala B",
                    "known": False,
                    "avg_confidence": 0.6,
                    "segment_count": 1,
                },
            },
            "speaker_mapping": {},
            "hype_scores": [],
        },
    }

    monkeypatch.setattr(voices_router, "get_video_by_id", lambda vid: state if vid == 7 else None)

    srt_calls = []
    orig_export_srt = voices_router.export_srt_file

    def tracked_export_srt(segs, path):
        srt_calls.append(len(segs))
        return orig_export_srt(segs, path)

    monkeypatch.setattr(voices_router, "export_srt_file", tracked_export_srt)
    monkeypatch.setattr(voices_router, "format_transcript_for_ai", lambda *a, **k: "prompt")
    monkeypatch.setattr(voices_router, "build_youtube_description", lambda *a, **k: "desc")

    def fake_save_video_result(video_id, game_name, duration, mosaic_path, srt_path, ai_data):
        state["data"] = ai_data

    monkeypatch.setattr(voices_router, "save_video_result", fake_save_video_result)

    def fake_harvest(**kwargs):
        friend = kwargs["friend_name"]
        vid = kwargs.get("video_id")
        fname = f"amostra_v{vid}_999_1s.wav"
        _write_wav(bank_dir / friend / fname, seconds=2.0)
        return {"friend": friend, "samples_saved": [fname]}

    rebuilt_calls: list[str | None] = []
    monkeypatch.setattr(voices_router, "_run_voice_harvest_subprocess", fake_harvest)
    monkeypatch.setattr(
        voices_router,
        "_run_voice_rebuild_subprocess",
        lambda friend_name=None: rebuilt_calls.append(friend_name) or {"rebuilt_friends": [friend_name]},
    )

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})

    # Validação de erro 400 em nomes inválidos / traversal / lista vazia
    assert client.post("/api/speakers/confirm-batch", json={"video_id": 7, "assignments": []}).status_code == 400
    assert (
        client.post(
            "/api/speakers/confirm-batch",
            json={"video_id": 7, "assignments": [{"speaker_tag": "Voz_1", "friend_name": "../Outro"}]},
        ).status_code
        == 400
    )

    # Confirmação em lote de 2 falantes em uma única requisição
    res = client.post(
        "/api/speakers/confirm-batch",
        json={
            "video_id": 7,
            "assignments": [
                {"speaker_tag": "Voz_1", "friend_name": "Kaio"},
                {"speaker_tag": "Voz_2", "friend_name": "Rafa"},
            ],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["receipt_id"]
    assert len(body["confirmed"]) == 2
    assert len(srt_calls) == 1  # export_srt_file chamado UMA única vez para todo o lote
    assert [s["speaker"] for s in state["data"]["segments"]] == ["Kaio", "Rafa"]
    assert (bank_dir / "Kaio" / "amostra_v7_999_1s.wav").is_file()
    assert (bank_dir / "Rafa" / "amostra_v7_999_1s.wav").is_file()
    assert "Kaio" in srt_file.read_text(encoding="utf-8")

    # Desfazer o lote via /api/speakers/undo
    undo_res = client.post(
        "/api/speakers/undo",
        json={"video_id": 7, "receipt_id": body["receipt_id"]},
    )
    assert undo_res.status_code == 200
    undo_body = undo_res.json()
    assert undo_body["success"] is True
    assert undo_body["restored_segments"] == 2
    assert [s["speaker"] for s in state["data"]["segments"]] == ["Voz_1", "Voz_2"]
    assert state["data"]["speaker_samples"]["Voz_1"]["known"] is False
    assert not (bank_dir / "Kaio" / "amostra_v7_999_1s.wav").exists()
    assert not (bank_dir / "Rafa" / "amostra_v7_999_1s.wav").exists()
    # Kaio ainda tinha antiga.wav -> rebuild chamado para Kaio
    assert "Kaio" in rebuilt_calls
    assert "Voz_1" in srt_file.read_text(encoding="utf-8")


def test_bank_sample_playback_delete_kept_and_profile_lifecycle(tmp_path, monkeypatch):
    bank_dir = tmp_path / "vozes_amigos"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)

    rebuilt_calls: list[str | None] = []
    monkeypatch.setattr(
        voices_router,
        "_run_voice_rebuild_subprocess",
        lambda friend_name=None: rebuilt_calls.append(friend_name) or {"rebuilt_friends": [friend_name]},
    )

    _write_wav(bank_dir / "Kaio" / "k1.wav", seconds=2.0)
    _write_wav(bank_dir / "Kaio" / "k2.wav", seconds=2.5)
    np.save(str(bank_dir / "Kaio" / "embedding.npy"), np.ones(16, dtype=np.float32))
    (bank_dir / "Kaio" / "profile_meta.json").write_text(json.dumps({"friend": "Kaio"}), encoding="utf-8")

    _write_wav(bank_dir / "Rafa" / "r1.wav", seconds=2.0)
    _write_wav(bank_dir / "Rafa" / "k2.wav", seconds=2.0)  # mesmo nome para testar resolução de colisão no merge

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})

    # 1. Reprodução em linha de amostra .wav + bloqueio de traversal / não-.wav
    play_ok = client.get("/api/speakers/bank/Kaio/sample/k1.wav")
    assert play_ok.status_code == 200
    assert play_ok.headers["content-type"].startswith("audio/wav")
    assert client.get("/api/speakers/bank/Kaio/sample/embedding.npy").status_code == 400
    assert client.get("/api/speakers/bank/Kaio/sample/..%2FRafa%2Fr1.wav").status_code == 400
    assert client.get("/api/speakers/bank/CON/sample/k1.wav").status_code == 400

    # 2. Exclusão de amostra mantida + rebuild automático
    del_res = client.post(
        "/api/speakers/bank/delete-samples",
        json={"friend_name": "Kaio", "filenames": ["k1.wav"]},
    )
    assert del_res.status_code == 200
    assert del_res.json()["deleted"]["deleted_files"] == ["k1.wav"]
    assert not (bank_dir / "Kaio" / "k1.wav").exists()
    assert rebuilt_calls[-1] == "Kaio"

    # Travessia e nome inválido em delete-samples -> 400
    assert (
        client.post(
            "/api/speakers/bank/delete-samples",
            json={"friend_name": "Kaio", "filenames": ["../Rafa/r1.wav"]},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/speakers/bank/delete-samples",
            json={"friend_name": "Kaio", "filenames": ["embedding.npy"]},
        ).status_code
        == 400
    )

    # 3. Renomear perfil
    ren_res = client.post(
        "/api/speakers/profiles/rename",
        json={"old_name": "Kaio", "new_name": "Kaio Silva"},
    )
    assert ren_res.status_code == 200
    assert (bank_dir / "Kaio Silva").is_dir()
    assert not (bank_dir / "Kaio").exists()
    meta = json.loads((bank_dir / "Kaio Silva" / "profile_meta.json").read_text(encoding="utf-8"))
    assert meta["friend"] == "Kaio Silva"

    # Nome inválido / reservado do Windows / traversal -> 400
    assert (
        client.post("/api/speakers/profiles/rename", json={"old_name": "Kaio Silva", "new_name": "CON"}).status_code
        == 400
    )
    assert (
        client.post("/api/speakers/profiles/rename", json={"old_name": "Kaio Silva", "new_name": "../Hack"}).status_code
        == 400
    )

    # 4. Mesclar perfis (com colisão de k2.wav) + rebuild do destino
    merge_res = client.post(
        "/api/speakers/profiles/merge",
        json={"source_name": "Rafa", "target_name": "Kaio Silva"},
    )
    assert merge_res.status_code == 200
    merge_data = merge_res.json()["merge"]
    assert merge_data["moved_count"] == 2
    assert not (bank_dir / "Rafa").exists()
    assert len(list((bank_dir / "Kaio Silva").glob("*.wav"))) == 3
    assert rebuilt_calls[-1] == "Kaio Silva"

    # 5. Excluir perfil
    del_prof = client.delete("/api/speakers/profiles/Kaio%20Silva")
    assert del_prof.status_code == 200
    assert not (bank_dir / "Kaio Silva").exists()
    assert client.delete("/api/speakers/profiles/..%2Fescape").status_code == 400
    assert client.delete("/api/speakers/profiles/NUL").status_code == 400

    # 6. Todos os endpoints de mutação retornam 409 com processamento ativo
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {1: object()})
    assert client.post("/api/speakers/undo", json={"video_id": 1}).status_code == 409
    assert (
        client.post("/api/speakers/bank/delete-samples", json={"friend_name": "A", "filenames": ["x.wav"]}).status_code
        == 409
    )
    assert client.post("/api/speakers/profiles/rename", json={"old_name": "A", "new_name": "B"}).status_code == 409
    assert client.post("/api/speakers/profiles/merge", json={"source_name": "A", "target_name": "B"}).status_code == 409
    assert client.delete("/api/speakers/profiles/A").status_code == 409


def test_static_ui_exposes_multi_clip_batch_undo_and_manager_controls():
    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    speakers_js = (static_dir / "js" / "speakers.js").read_text(encoding="utf-8")
    events_js = (static_dir / "js" / "events.js").read_text(encoding="utf-8")

    assert 'id="btn-confirm-all-speakers"' in html
    assert "Gerenciar banco de vozes" in html
    assert 'id="btn-rename-voice-profile"' in html
    assert 'id="btn-merge-voice-profile"' in html
    assert 'id="btn-delete-voice-profile"' in html

    assert "clip_index=" in speakers_js
    assert "/api/speakers/confirm-batch" in speakers_js
    assert "/api/speakers/undo" in speakers_js
    assert "/api/speakers/bank/delete-samples" in speakers_js
    assert "/api/speakers/profiles/rename" in speakers_js
    assert "/api/speakers/profiles/merge" in speakers_js
    assert "confirmAllSpeakers" in events_js
    assert "renameSelectedVoiceProfile" in events_js
    assert "mergeSelectedVoiceProfile" in events_js
    assert "deleteSelectedVoiceProfile" in events_js
    assert os.linesep in ("\n", "\r\n")


def test_persist_video_speaker_changes_updates_srt_prompt_description_and_saves(tmp_path, monkeypatch):
    srt_path = tmp_path / "sessao.srt"
    call_order: list[str] = []
    saved_payload: dict[str, Any] = {}

    monkeypatch.setattr(
        voices_router,
        "export_srt_file",
        lambda segs, path: call_order.append(f"srt:{len(segs)}:{path}"),
    )
    monkeypatch.setattr(
        voices_router,
        "list_known_voice_names",
        lambda exclude_host=False: ["Kaio", "Rafa"],
    )
    monkeypatch.setattr(
        voices_router,
        "format_transcript_for_ai",
        lambda segs, hypes, manual_game, known_friends, extra_context: (
            call_order.append(f"prompt:{manual_game}:{','.join(known_friends)}:{extra_context}") or "PROMPT_GERADO"
        ),
    )
    monkeypatch.setattr(
        voices_router,
        "build_youtube_description",
        lambda ai_data: call_order.append("desc") or "DESC_GERADA",
    )
    monkeypatch.setattr(
        voices_router,
        "_ensure_not_busy",
        lambda vid, desc: call_order.append(f"busy:{vid}:{desc}"),
    )
    monkeypatch.setattr(
        voices_router,
        "save_video_result",
        lambda **kwargs: call_order.append("save") or saved_payload.update(kwargs),
    )

    video: dict[str, Any] = {
        "game_name": "Valorant",
        "duration_sec": 321.5,
        "mosaic_path": str(tmp_path / "mosaico.jpg"),
        "session_context": "partida ranqueada",
        "data": {
            "segments": [{"start": 0.0, "end": 2.0, "speaker": "Kaio", "text": "Bora"}],
            "hype_scores": [0.8],
            "main_game": "Valorant",
        },
    }

    voices_router._persist_video_speaker_changes(
        video_id=15,
        video=video,
        srt_path=srt_path,
        busy_action_desc="confirmar vozes neste vídeo",
    )

    assert video["data"]["raw_transcript_prompt"] == "PROMPT_GERADO"
    assert video["data"]["youtube_description"] == "DESC_GERADA"
    assert saved_payload["video_id"] == 15
    assert saved_payload["srt_path"] == str(srt_path)
    assert saved_payload["ai_data"] is video["data"]
    assert call_order == [
        f"srt:1:{srt_path}",
        "prompt:Valorant:Kaio,Rafa:partida ranqueada",
        "desc",
        "busy:15:confirmar vozes neste vídeo",
        "save",
    ]

    call_order.clear()
    voices_router._persist_video_speaker_changes(video_id=15, video=video, srt_path=srt_path)
    assert all(not item.startswith("busy:") for item in call_order)
    assert call_order[-1] == "save"


def test_pop_and_restore_confirm_receipt_handles_missing_sentinel_and_errors():
    missing = voices_router._MISSING_SENTINEL
    ai_data: dict[str, Any] = {
        "segments": [
            {"start": 0.0, "end": 3.0, "speaker": "Kaio", "cluster_tag": "Voz_1", "text": "Oi"},
            {"start": 4.0, "end": 6.0, "speaker": "Rafa", "cluster_tag": "Voz_2", "text": "Tudo bem"},
        ],
        "speaker_samples": {
            "Voz_1": {"known": True, "confirmed_name": "Kaio"},
            "Voz_2": {"known": True, "confirmed_name": "Rafa"},
        },
        "speaker_mapping": {
            "Voz_1": "Kaio (Confirmado manualmente)",
            "Voz_2": "Rafa (Confirmado manualmente)",
        },
        "speaker_confirm_history": [
            {
                "id": "rec_antigo",
                "previous_segments": [],
                "previous_speaker_samples": {},
                "previous_speaker_mapping": {},
            },
            {
                "id": "rec_target",
                "previous_segments": [
                    {"index": 0, "speaker": "Voz_1", "cluster_tag": None},
                    {"index": 1, "speaker": None, "cluster_tag": "Voz_2"},
                ],
                "previous_speaker_samples": {
                    "Voz_1": {"known": False, "avg_confidence": 0.5},
                    "Voz_2": missing,
                },
                "previous_speaker_mapping": {
                    "Voz_1": "Voz_1 (anterior)",
                    "Voz_2": missing,
                },
            },
        ],
    }

    receipt, restored = voices_router._pop_and_restore_confirm_receipt(ai_data, "rec_target")
    assert receipt["id"] == "rec_target"
    assert restored == 2
    assert ai_data["segments"][0]["speaker"] == "Voz_1"
    assert "cluster_tag" not in ai_data["segments"][0]
    assert "speaker" not in ai_data["segments"][1]
    assert ai_data["segments"][1]["cluster_tag"] == "Voz_2"
    assert ai_data["speaker_samples"]["Voz_1"] == {"known": False, "avg_confidence": 0.5}
    assert "Voz_2" not in ai_data["speaker_samples"]
    assert ai_data["speaker_mapping"]["Voz_1"] == "Voz_1 (anterior)"
    assert "Voz_2" not in ai_data["speaker_mapping"]
    assert [r["id"] for r in ai_data["speaker_confirm_history"]] == ["rec_antigo"]

    with pytest.raises(HTTPException) as not_found_exc:
        voices_router._pop_and_restore_confirm_receipt(ai_data, "inexistente")
    assert not_found_exc.value.status_code == 404

    receipt_latest, restored_latest = voices_router._pop_and_restore_confirm_receipt(ai_data, None)
    assert receipt_latest["id"] == "rec_antigo"
    assert restored_latest == 0

    with pytest.raises(HTTPException) as empty_exc:
        voices_router._pop_and_restore_confirm_receipt(ai_data, None)
    assert empty_exc.value.status_code == 404


def test_voices_router_confirm_and_undo_stay_within_mccabe_limit():
    voices_path = Path(__file__).resolve().parent.parent / "app" / "routers" / "voices.py"
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--select", "C901", str(voices_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Complexidade McCabe acima de 10 em voices.py:\n{proc.stdout}{proc.stderr}"


def _run_speakers_js_harness(body_js: str) -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parent.parent
    speakers_js = (repo_root / "app" / "static" / "js" / "speakers.js").read_text(encoding="utf-8")
    harness = f"""
const vm = require("vm");
const assert = require("assert");

class FakeClassList {{
    constructor() {{ this._set = new Set(); }}
    add(...cls) {{ for (const c of cls) this._set.add(c); }}
    remove(...cls) {{ for (const c of cls) this._set.delete(c); }}
    contains(c) {{ return this._set.has(c); }}
}}

class FakeElement {{
    constructor(tag) {{
        this.tagName = tag.toUpperCase();
        this.className = "";
        this.classList = new FakeClassList();
        this.textContent = "";
        this.title = "";
        this.style = {{}};
        this.dataset = {{}};
        this.attrs = {{}};
        this.children = [];
        this.listeners = {{}};
        this.disabled = false;
        this.hidden = false;
        this.src = "";
        this.paused = true;
        this.currentTime = 0;
        this.playCalls = 0;
        this.pauseCalls = 0;
    }}
    setAttribute(k, v) {{ this.attrs[k] = String(v); }}
    getAttribute(k) {{ return this.attrs[k] ?? null; }}
    appendChild(n) {{ this.children.push(n); return n; }}
    replaceChildren(...nodes) {{ this.children = [...nodes]; }}
    addEventListener(type, fn) {{ (this.listeners[type] ||= []).push(fn); }}
    dispatch(type, evt = {{}}) {{
        const event = {{
            preventDefault() {{}},
            stopPropagation() {{}},
            target: this,
            ...evt,
        }};
        for (const fn of (this.listeners[type] || [])) fn(event);
        return event;
    }}
    play() {{ this.paused = false; this.playCalls += 1; return Promise.resolve(); }}
    pause() {{ this.paused = true; this.pauseCalls += 1; }}
}}

function findAll(node, pred, out = []) {{
    if (pred(node)) out.push(node);
    for (const c of (node.children || [])) findAll(c, pred, out);
    return out;
}}

const flushMicrotasks = async (n = 8) => {{
    for (let i = 0; i < n; i += 1) await Promise.resolve();
}};

const fetchQueue = [];
const createdBlobUrls = [];
const toasts = [];
const inlineFeedbacks = [];
const closedDialogs = [];
const audioInstances = [];

class FakeAudio {{
    constructor() {{
        this.src = "";
        this.paused = true;
        this.playCalls = 0;
        this.pauseCalls = 0;
        this.onended = null;
        audioInstances.push(this);
    }}
    play() {{ this.paused = false; this.playCalls += 1; return Promise.resolve(); }}
    pause() {{ this.paused = true; this.pauseCalls += 1; }}
}}

const modalEl = new FakeElement("dialog");
const sandbox = {{
    console,
    Math,
    Number,
    String,
    Array,
    Object,
    Map,
    Set,
    Date,
    Promise,
    Error,
    encodeURIComponent,
    activeVideoId: 42,
    activePreviewUrls: [],
    studioConfig: {{ host_name: "Host" }},
    Audio: FakeAudio,
    URL: {{
        createObjectURL(blob) {{
            const u = `blob:${{blob.id}}`;
            createdBlobUrls.push(u);
            return u;
        }},
    }},
    document: {{
        createElement(tag) {{ return new FakeElement(tag); }},
        getElementById(id) {{ return id === "voice-cleanup-modal" ? modalEl : null; }},
    }},
    formatSecondsToHHMMSS(sec) {{
        const s = Math.max(0, Math.floor(Number(sec) || 0));
        const hh = String(Math.floor(s / 3600)).padStart(2, "0");
        const mm = String(Math.floor((s % 3600) / 60)).padStart(2, "0");
        const ss = String(s % 60).padStart(2, "0");
        return `${{hh}}:${{mm}}:${{ss}}`;
    }},
    formatApiError(e) {{ return (e && e.message) ? e.message : String(e); }},
    formatHttpStatus(status) {{ return `HTTP ${{status}}`; }},
    apiErrorFromResponse(res) {{ return Promise.resolve(new Error(`HTTP ${{res.status}}`)); }},
    async apiBlob(url, opts) {{
        const res = await sandbox.fetch(url, opts);
        if (!res.ok) {{
            throw await sandbox.apiErrorFromResponse(res);
        }}
        const blob = await res.blob();
        return {{
            blob,
            response: res,
            headers: res.headers || null,
            contentDisposition: res.headers && typeof res.headers.get === "function"
                ? (res.headers.get("Content-Disposition") || "")
                : "",
        }};
    }},
    registerPreviewBlobUrl(blob) {{
        const u = sandbox.URL.createObjectURL(blob);
        sandbox.activePreviewUrls.push(u);
        return u;
    }},
    showToast(msg, opts) {{ toasts.push({{ msg, opts }}); }},
    showInlineFeedback(id, msg, kind) {{ inlineFeedbacks.push({{ id, msg, kind }}); }},
    closeDialog(el) {{ closedDialogs.push(el); }},
    fetch(url) {{
        return new Promise((resolve, reject) => {{
            fetchQueue.push({{ url, resolve, reject }});
        }});
    }},
}};
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(SPEAKERS_SRC, sandbox, {{ filename: "speakers.js" }});

(async () => {{
{body_js}
    console.log(JSON.stringify({{ ok: true }}));
}})().catch(err => {{
    console.error(err);
    process.exit(1);
}});
"""
    script = f"const SPEAKERS_SRC = {json.dumps(speakers_js)};\n{harness}"
    res = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Node test failed:\nSTDOUT: {res.stdout}\nSTDERR: {res.stderr}"
    return json.loads(res.stdout.strip().splitlines()[-1])


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_speakers_js_preview_control_descarta_resposta_atrasada_e_preserva_cache():
    result = _run_speakers_js_harness(
        """
    const quoteEl = new FakeElement("p");
    const candidates = [
        { start: 10, end: 14, text: "Primeira fala" },
        { start: 40, end: 45, text: "Segunda fala" },
    ];
    const wrap = sandbox.createVoicePreviewControl(42, "Voz_1", candidates, quoteEl);
    const btnPlay = findAll(wrap, n => n.className.includes("voice-play-btn"))[0];
    const [btnPrev, btnNext] = findAll(wrap, n => n.className.includes("voice-clip-btn"));
    const audioEl = findAll(wrap, n => n.tagName === "AUDIO")[0];

    // 1. Inicia download do trecho 0 e troca rapido para o trecho 1 antes de terminar
    btnPlay.dispatch("click");
    assert.strictEqual(fetchQueue.length, 1);
    assert.ok(fetchQueue[0].url.includes("clip_index=0"));
    assert.strictEqual(btnPlay.disabled, true);
    assert.strictEqual(btnPlay.textContent, "Carregando trecho...");

    btnNext.dispatch("click");
    assert.strictEqual(btnPlay.disabled, false);
    assert.strictEqual(btnPlay.textContent, "Ouvir trecho [00:00:40]");
    assert.strictEqual(quoteEl.textContent, "“Segunda fala”");

    // 2. Resposta atrasada do trecho 0 chega e deve ser descartada sem poluir cache
    fetchQueue[0].resolve({ ok: true, blob: async () => ({ id: "clip-0" }) });
    await flushMicrotasks();
    assert.strictEqual(createdBlobUrls.length, 0);
    assert.strictEqual(sandbox.activePreviewUrls.length, 0);
    assert.strictEqual(audioEl.src, "");
    assert.strictEqual(audioEl.playCalls, 0);
    assert.strictEqual(btnPlay.textContent, "Ouvir trecho [00:00:40]");

    // 3. Clique seguinte no trecho 1 deve baixar clip_index=1 (cache intacto) e tocar
    btnPlay.dispatch("click");
    assert.strictEqual(fetchQueue.length, 2);
    assert.ok(fetchQueue[1].url.includes("clip_index=1"));
    fetchQueue[1].resolve({ ok: true, blob: async () => ({ id: "clip-1" }) });
    await flushMicrotasks();
    assert.deepStrictEqual(createdBlobUrls, ["blob:clip-1"]);
    assert.strictEqual(audioEl.src, "blob:clip-1");
    assert.strictEqual(audioEl.playCalls, 1);
    assert.strictEqual(btnPlay.disabled, false);
    assert.strictEqual(btnPlay.textContent, "Ouvir de novo [00:00:40]");

    // 4. Clique repetido no trecho 1 reutiliza o cache intacto
    btnPlay.dispatch("click");
    await flushMicrotasks();
    assert.strictEqual(fetchQueue.length, 2);
    assert.strictEqual(audioEl.src, "blob:clip-1");
    assert.strictEqual(audioEl.playCalls, 2);

    // 5. Erro de rede em trecho abandonado nao exibe toast nem quebra o botao atual
    btnPrev.dispatch("click"); // wasVisible=true -> dispara fetch do trecho 0
    assert.strictEqual(fetchQueue.length, 3);
    assert.ok(fetchQueue[2].url.includes("clip_index=0"));
    btnNext.dispatch("click"); // volta para trecho 1 (ja em cache)
    fetchQueue[2].reject(new Error("falha de rede"));
    await flushMicrotasks();
    assert.strictEqual(toasts.length, 0);
    assert.strictEqual(btnPlay.disabled, false);
    assert.strictEqual(btnPlay.textContent, "Ouvir de novo [00:00:40]");

    // 6. Mudanca de activeVideoId durante download descarta resposta atrasada
    btnPrev.dispatch("click"); // dispara fetch do trecho 0
    assert.strictEqual(fetchQueue.length, 4);
    sandbox.activeVideoId = 999;
    fetchQueue[3].resolve({ ok: true, blob: async () => ({ id: "clip-0-stale-video" }) });
    await flushMicrotasks();
    assert.deepStrictEqual(createdBlobUrls, ["blob:clip-1"]);
    assert.strictEqual(audioEl.src, "blob:clip-1");
"""
    )
    assert result == {"ok": True}


@pytest.mark.skipif(not shutil.which("node"), reason="node ausente")
def test_speakers_js_voice_bank_sample_descarta_atraso_e_respeita_fechamento_modal():
    result = _run_speakers_js_harness(
        """
    const btnA = new FakeElement("button");
    btnA.textContent = "Ouvir";
    const btnB = new FakeElement("button");
    btnB.textContent = "Ouvir";
    const btnC = new FakeElement("button");
    btnC.textContent = "Ouvir";

    // 1. Clique rapido entre duas amostras: A inicia, depois B inicia antes de A responder
    sandbox.playVoiceBankSample("Kaio", "a.wav", btnA);
    assert.strictEqual(fetchQueue.length, 1);
    assert.strictEqual(btnA.disabled, true);
    assert.strictEqual(btnA.textContent, "Carregando...");

    sandbox.playVoiceBankSample("Kaio", "b.wav", btnB);
    assert.strictEqual(fetchQueue.length, 2);
    assert.strictEqual(btnA.disabled, false);
    assert.strictEqual(btnA.textContent, "Ouvir");
    assert.strictEqual(btnA.classList.contains("is-playing"), false);
    assert.strictEqual(btnB.disabled, true);
    assert.strictEqual(btnB.textContent, "Carregando...");

    // B termina primeiro e comeca a tocar
    fetchQueue[1].resolve({ ok: true, blob: async () => ({ id: "sample-b" }) });
    await flushMicrotasks();
    assert.strictEqual(audioInstances.length, 1);
    assert.strictEqual(audioInstances[0].src, "blob:sample-b");
    assert.strictEqual(audioInstances[0].playCalls, 1);
    assert.strictEqual(btnB.disabled, false);
    assert.strictEqual(btnB.textContent, "Parar");
    assert.strictEqual(btnB.classList.contains("is-playing"), true);

    // A termina atrasada e deve ser descartada sem sobrescrever src nem prender botoes
    fetchQueue[0].resolve({ ok: true, blob: async () => ({ id: "sample-a-late" }) });
    await flushMicrotasks();
    assert.deepStrictEqual(createdBlobUrls, ["blob:sample-b"]);
    assert.strictEqual(audioInstances[0].src, "blob:sample-b");
    assert.strictEqual(audioInstances[0].playCalls, 1);
    assert.strictEqual(btnA.textContent, "Ouvir");
    assert.strictEqual(btnA.classList.contains("is-playing"), false);
    assert.strictEqual(btnB.textContent, "Parar");
    assert.strictEqual(btnB.classList.contains("is-playing"), true);

    // 2. Erro atrasado de requisicao abandonada nao interrompe a nova amostra
    sandbox.playVoiceBankSample("Kaio", "a.wav", btnA);
    sandbox.playVoiceBankSample("Kaio", "b.wav", btnB);
    assert.strictEqual(fetchQueue.length, 4);
    fetchQueue[2].reject(new Error("timeout amostra A"));
    await flushMicrotasks();
    assert.strictEqual(inlineFeedbacks.length, 0);
    assert.strictEqual(btnB.disabled, true);
    assert.strictEqual(btnB.textContent, "Carregando...");
    fetchQueue[3].resolve({ ok: true, blob: async () => ({ id: "sample-b-2" }) });
    await flushMicrotasks();
    assert.strictEqual(audioInstances[0].src, "blob:sample-b-2");
    assert.strictEqual(btnB.textContent, "Parar");

    // 3. Fechamento do modal durante carregamento restaura botao e descarta resposta atrasada
    const playCallsBeforeClose = audioInstances[0].playCalls;
    sandbox.playVoiceBankSample("Kaio", "c.wav", btnC);
    assert.strictEqual(fetchQueue.length, 5);
    assert.strictEqual(btnC.disabled, true);
    assert.strictEqual(btnC.textContent, "Carregando...");

    sandbox.closeVoiceCleanupModal();
    assert.strictEqual(closedDialogs.length, 1);
    assert.strictEqual(btnC.disabled, false);
    assert.strictEqual(btnC.textContent, "Ouvir");
    assert.strictEqual(btnC.classList.contains("is-playing"), false);
    assert.strictEqual(audioInstances[0].src, "");

    fetchQueue[4].resolve({ ok: true, blob: async () => ({ id: "sample-c-late" }) });
    await flushMicrotasks();
    assert.deepStrictEqual(createdBlobUrls, ["blob:sample-b", "blob:sample-b-2"]);
    assert.strictEqual(audioInstances[0].src, "");
    assert.strictEqual(audioInstances[0].playCalls, playCallsBeforeClose);
    assert.strictEqual(btnC.textContent, "Ouvir");
    assert.strictEqual(btnC.classList.contains("is-playing"), false);
"""
    )
    assert result == {"ok": True}


def test_confirm_batch_e_undo_cinco_amigos_usam_um_unico_subprocesso_e_gravam_segmentos_uma_vez(tmp_path, monkeypatch):
    import subprocess
    import app.worker_control as wc

    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True)
    mkv_file = obs_dir / "sessao_longa.mkv"
    mkv_file.write_bytes(b"mkv")
    srt_file = obs_dir / "sessao_longa.srt"

    bank_dir = tmp_path / "vozes_amigos"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(app_config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)

    friends = ["Kaio", "Rafa", "Léo", "Bia", "Duda"]
    for friend in friends:
        _write_wav(bank_dir / friend / "antiga.wav", seconds=2.0)

    segments = [
        {
            "start": float(i * 10 + 1),
            "end": float(i * 10 + 5),
            "text": f"Fala {i + 1}",
            "speaker": f"Voz_{i + 1}",
            "cluster_tag": f"Voz_{i + 1}",
        }
        for i in range(len(friends))
    ]
    speaker_samples = {
        f"Voz_{i + 1}": {
            "start": float(i * 10 + 1),
            "end": float(i * 10 + 5),
            "text": f"Fala {i + 1}",
            "known": False,
            "avg_confidence": 0.6,
            "segment_count": 1,
        }
        for i in range(len(friends))
    }

    state: dict[str, Any] = {
        "id": 99,
        "file_path": str(mkv_file),
        "srt_path": str(srt_file),
        "game_name": "Valorant",
        "duration_sec": 7200.0,
        "mosaic_path": "",
        "session_context": "",
        "data": {
            "segments": segments,
            "speaker_samples": speaker_samples,
            "speaker_mapping": {},
            "hype_scores": [],
        },
    }

    monkeypatch.setattr(voices_router, "get_video_by_id", lambda vid: state if vid == 99 else None)
    monkeypatch.setattr(voices_router, "format_transcript_for_ai", lambda *a, **k: "prompt")
    monkeypatch.setattr(voices_router, "build_youtube_description", lambda *a, **k: "desc")
    monkeypatch.setattr(
        voices_router,
        "save_video_result",
        lambda video_id, game_name, duration, mosaic_path, srt_path, ai_data: state.__setitem__("data", ai_data),
    )

    subproc_calls: list[tuple[list[str], dict[str, Any], dict[str, Any] | None]] = []

    def fake_run_silent_tree(cmd, **kwargs):
        mode = cmd[cmd.index("--mode") + 1]
        if mode == "friend-batch":
            in_path = Path(cmd[cmd.index("--input-json") + 1])
            out_path = Path(cmd[cmd.index("--output-json") + 1])
            payload = json.loads(in_path.read_text(encoding="utf-8"))
            subproc_calls.append((list(cmd), dict(kwargs), payload))
            items = []
            for idx, item in enumerate(payload["assignments"]):
                fname = f"amostra_v{payload['video_id']}_999_{idx + 1}s.wav"
                _write_wav(bank_dir / item["friend_name"] / fname, seconds=2.0)
                items.append(
                    {
                        "speaker_tag": item["speaker_tag"],
                        "friend_name": item["friend_name"],
                        "ok": True,
                        "result": {"friend": item["friend_name"], "samples_saved": [fname]},
                        "error": None,
                    }
                )
            out_path.write_text(json.dumps({"items": items}, ensure_ascii=False), encoding="utf-8")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        if mode == "rebuild":
            subproc_calls.append((list(cmd), dict(kwargs), None))
            req_names = [cmd[i + 1] for i, tok in enumerate(cmd) if tok == "--friend-name" and i + 1 < len(cmd)]
            out_payload = {"rebuilt_friends": req_names, "skipped_friends": [], "details": []}
            return subprocess.CompletedProcess(
                cmd, 0, "BANIDO_HARVEST_JSON:" + json.dumps(out_payload, ensure_ascii=False) + "\n", ""
            )

        raise AssertionError(f"Modo inesperado no subprocesso: {mode}")

    monkeypatch.setattr(wc, "run_silent_tree", fake_run_silent_tree)

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})

    res = client.post(
        "/api/speakers/confirm-batch",
        json={
            "video_id": 99,
            "assignments": [{"speaker_tag": f"Voz_{i + 1}", "friend_name": name} for i, name in enumerate(friends)],
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert len(body["confirmed"]) == 5
    assert body["total_samples_saved"] == 5
    assert [s["speaker"] for s in state["data"]["segments"]] == friends

    # Exatamente 1 subprocesso para os 5 amigos e 1 payload contendo os segmentos
    assert len(subproc_calls) == 1
    harvest_cmd, harvest_kwargs, harvest_payload = subproc_calls[0]
    assert "--mode" in harvest_cmd and harvest_cmd[harvest_cmd.index("--mode") + 1] == "friend-batch"
    assert harvest_kwargs["timeout"] == 480
    assert harvest_payload is not None
    assert len(harvest_payload["segments"]) == 5
    assert len(harvest_payload["assignments"]) == 5

    # Desfazer o lote com 5 amigos afetados -> exatamente 1 subprocesso de rebuild
    subproc_calls.clear()
    undo_res = client.post(
        "/api/speakers/undo",
        json={"video_id": 99, "receipt_id": body["receipt_id"]},
    )
    assert undo_res.status_code == 200
    undo_body = undo_res.json()
    assert undo_body["success"] is True
    assert undo_body["restored_segments"] == 5
    assert undo_body["rebuilt_friends"] == friends
    assert [s["speaker"] for s in state["data"]["segments"]] == [f"Voz_{i + 1}" for i in range(5)]

    assert len(subproc_calls) == 1
    rebuild_cmd, rebuild_kwargs, _ = subproc_calls[0]
    assert rebuild_cmd[rebuild_cmd.index("--mode") + 1] == "rebuild"
    assert rebuild_kwargs["timeout"] == 600
    passed_friends = [
        rebuild_cmd[i + 1] for i, tok in enumerate(rebuild_cmd) if tok == "--friend-name" and i + 1 < len(rebuild_cmd)
    ]
    assert passed_friends == friends
    for friend in friends:
        assert (bank_dir / friend / "antiga.wav").is_file()
        assert len(list((bank_dir / friend).glob("amostra_v99_*.wav"))) == 0


def test_harvest_friends_batch_from_mkv_inspeciona_uma_vez_e_isola_falha_parcial(tmp_path, monkeypatch):
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")

    probe_calls = 0
    clf_calls = 0

    def fake_probe(path):
        nonlocal probe_calls
        probe_calls += 1
        return (3, 180.0)

    def fake_clf():
        nonlocal clf_calls
        clf_calls += 1
        return object()

    monkeypatch.setattr(vb_samples, "get_audio_stream_count_and_duration", fake_probe)
    monkeypatch.setattr(vb, "get_classifier", fake_clf)
    monkeypatch.setattr(
        vb_samples,
        "extract_embedding_for_segment",
        lambda clf, chunk, sr: np.ones(16, dtype=np.float32),
    )

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        ss_val = cmd[cmd.index("-ss") + 1]
        if ss_val == "20.00":
            raise RuntimeError("falha simulada no ffmpeg para Voz_2")
        out_path = Path(cmd[-1])
        _write_wav(out_path, seconds=2.5)
        return type("Res", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(vb_samples, "run_silent", fake_run_silent)

    mkv_path = tmp_path / "video.mkv"
    mkv_path.write_bytes(b"mkv")
    segs = [
        {"start": 10.0, "end": 14.0, "speaker": "Voz_1", "cluster_tag": "Voz_1", "text": "Fala 1"},
        {"start": 20.0, "end": 24.0, "speaker": "Voz_2", "cluster_tag": "Voz_2", "text": "Fala 2"},
        {"start": 30.0, "end": 34.0, "speaker": "Voz_3", "cluster_tag": "Voz_3", "text": "Fala 3"},
    ]

    items = vb_samples.harvest_friends_batch_from_mkv(
        mkv_path=mkv_path,
        segments=segs,
        assignments=[("Voz_1", "Kaio"), ("Voz_2", "Rafa"), ("Voz_3", "Léo")],
        max_samples=2,
        video_id=12,
    )

    assert probe_calls == 1
    assert clf_calls == 1
    assert len(items) == 3

    assert items[0]["ok"] is True
    assert items[0]["error"] is None
    assert len(items[0]["result"]["samples_saved"]) == 1

    assert items[1]["ok"] is False
    assert "falha simulada no ffmpeg para Voz_2" in str(items[1]["error"])
    assert items[1]["result"] == {}

    assert items[2]["ok"] is True
    assert items[2]["error"] is None
    assert len(items[2]["result"]["samples_saved"]) == 1


def test_confirm_batch_retorna_erro_explicado_apenas_para_participante_que_falhou(tmp_path, monkeypatch):
    import subprocess
    import app.worker_control as wc

    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True)
    mkv_file = obs_dir / "sessao.mkv"
    mkv_file.write_bytes(b"mkv")
    srt_file = obs_dir / "sessao.srt"

    bank_dir = tmp_path / "vozes_amigos"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(app_config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)

    state: dict[str, Any] = {
        "id": 77,
        "file_path": str(mkv_file),
        "srt_path": str(srt_file),
        "game_name": "CS2",
        "duration_sec": 300.0,
        "mosaic_path": "",
        "session_context": "",
        "data": {
            "segments": [
                {"start": 1.0, "end": 4.0, "text": "Oi", "speaker": "Voz_1", "cluster_tag": "Voz_1"},
                {"start": 6.0, "end": 9.0, "text": "Bora", "speaker": "Voz_2", "cluster_tag": "Voz_2"},
            ],
            "speaker_samples": {},
            "speaker_mapping": {},
            "hype_scores": [],
        },
    }
    monkeypatch.setattr(voices_router, "get_video_by_id", lambda vid: state if vid == 77 else None)
    monkeypatch.setattr(voices_router, "format_transcript_for_ai", lambda *a, **k: "prompt")
    monkeypatch.setattr(voices_router, "build_youtube_description", lambda *a, **k: "desc")
    monkeypatch.setattr(
        voices_router,
        "save_video_result",
        lambda video_id, game_name, duration, mosaic_path, srt_path, ai_data: state.__setitem__("data", ai_data),
    )

    def fake_run_silent_tree(cmd, **kwargs):
        out_path = Path(cmd[cmd.index("--output-json") + 1])
        out_path.write_text(
            json.dumps(
                {
                    "items": [
                        {
                            "speaker_tag": "Voz_1",
                            "friend_name": "Kaio",
                            "ok": True,
                            "result": {"friend": "Kaio", "samples_saved": ["amostra_v77_1.wav"]},
                            "error": None,
                        },
                        {
                            "speaker_tag": "Voz_2",
                            "friend_name": "Rafa",
                            "ok": False,
                            "result": {},
                            "error": "RuntimeError: erro ao decodificar audio",
                        },
                    ]
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(wc, "run_silent_tree", fake_run_silent_tree)

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})
    res = client.post(
        "/api/speakers/confirm-batch",
        json={
            "video_id": 77,
            "assignments": [
                {"speaker_tag": "Voz_1", "friend_name": "Kaio"},
                {"speaker_tag": "Voz_2", "friend_name": "Rafa"},
            ],
        },
    )
    assert res.status_code == 200
    confirmed = res.json()["confirmed"]
    assert confirmed[0]["harvest_ok"] is True
    assert confirmed[0]["harvest_error"] is None
    assert confirmed[1]["harvest_ok"] is False
    assert isinstance(confirmed[1]["harvest_error"], dict)
    assert "erro ao decodificar audio" in confirmed[1]["harvest_error"].get("technical", "")


def test_rebuild_voice_bank_from_folders_aceita_friend_names_e_carrega_classificador_uma_vez(tmp_path, monkeypatch):
    bank_dir = tmp_path / "vozes_amigos"
    for name in ("Kaio", "Rafa", "Outro"):
        _write_wav(bank_dir / name / "a1.wav", seconds=2.0)

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    clf_calls = 0

    def fake_clf():
        nonlocal clf_calls
        clf_calls += 1
        return object()

    monkeypatch.setattr(vb, "get_classifier", fake_clf)
    monkeypatch.setattr(
        vb,
        "extract_embeddings_batch",
        lambda clf, items, sample_rate=16000, batch_size=12, min_sec=1.0: {
            idx: np.ones(16, dtype=np.float32) for idx, _ in items
        },
    )

    res = vb_samples.rebuild_voice_bank_from_folders(friend_names=["Kaio", "Rafa"])
    assert clf_calls == 1
    assert res["rebuilt_friends"] == ["Kaio", "Rafa"]
    assert (bank_dir / "Kaio" / "embedding.npy").is_file()
    assert (bank_dir / "Rafa" / "embedding.npy").is_file()
    assert not (bank_dir / "Outro" / "embedding.npy").exists()

    # Lista vazia explícita não deve reconstruir o banco inteiro
    clf_calls = 0
    empty_res = vb_samples.rebuild_voice_bank_from_folders(friend_names=[])
    assert clf_calls == 0
    assert empty_res["rebuilt_friends"] == []


def test_cli_main_suporta_friend_batch_e_rebuild_multi_amigo(tmp_path, monkeypatch):
    import io
    import sys

    in_batch = tmp_path / "batch_in.json"
    out_batch = tmp_path / "batch_out.json"
    in_batch.write_text(
        json.dumps(
            {
                "mkv_path": str(tmp_path / "video.mkv"),
                "segments": [{"start": 1.0, "end": 4.0, "speaker": "Voz_1"}],
                "assignments": [{"speaker_tag": "Voz_1", "friend_name": "Kaio"}],
                "max_samples": 2,
                "video_id": 5,
            }
        ),
        encoding="utf-8",
    )

    captured_batch: list[dict[str, Any]] = []

    def fake_batch(**kwargs):
        captured_batch.append(kwargs)
        return [
            {"speaker_tag": "Voz_1", "friend_name": "Kaio", "ok": True, "result": {"samples_saved": []}, "error": None}
        ]

    monkeypatch.setattr(vb_samples, "harvest_friends_batch_from_mkv", fake_batch)
    monkeypatch.setattr(
        sys,
        "argv",
        ["voice_bank", "--mode", "friend-batch", "--input-json", str(in_batch), "--output-json", str(out_batch)],
    )
    vb._cli_main()

    assert len(captured_batch) == 1
    assert captured_batch[0]["assignments"] == [("Voz_1", "Kaio")]
    assert captured_batch[0]["max_samples"] == 2
    assert captured_batch[0]["video_id"] == 5
    out_data = json.loads(out_batch.read_text(encoding="utf-8"))
    assert len(out_data["items"]) == 1

    # Modo rebuild com múltiplos --friend-name
    captured_rebuild: list[dict[str, Any]] = []
    monkeypatch.setattr(
        vb_samples,
        "rebuild_voice_bank_from_folders",
        lambda friend_name=None, friend_names=None: (
            captured_rebuild.append({"friend_name": friend_name, "friend_names": friend_names})
            or {"rebuilt_friends": friend_names or [], "skipped_friends": [], "details": []}
        ),
    )
    fake_out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", fake_out)
    monkeypatch.setattr(
        sys,
        "argv",
        ["voice_bank", "--mode", "rebuild", "--friend-name", "Kaio", "--friend-name", "Rafa"],
    )
    vb._cli_main()
    assert captured_rebuild[-1] == {"friend_name": None, "friend_names": ["Kaio", "Rafa"]}

    # Modo rebuild com --input-json contendo friend_names
    rebuild_in = tmp_path / "rebuild_in.json"
    rebuild_in.write_text(json.dumps({"friend_names": ["Bia", "Duda"]}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["voice_bank", "--mode", "rebuild", "--input-json", str(rebuild_in)])
    vb._cli_main()
    assert captured_rebuild[-1] == {"friend_name": None, "friend_names": ["Bia", "Duda"]}


def test_voice_profile_mutations_return_scoped_plan_update_without_global_rescan(tmp_path, monkeypatch):
    import numpy as np
    import soundfile as sf
    from fastapi.testclient import TestClient
    import app.main as app_main
    import app.routers.voices as voices_router
    import app.voice_bank as vb
    import app.voice_bank_cleanup as vb_cleanup

    bank_dir = tmp_path / "vozes_amigos"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(
        voices_router,
        "_run_voice_rebuild_subprocess",
        lambda friend_name=None: {"rebuilt_friends": [friend_name] if friend_name else []},
    )

    sr = 16000
    for friend, files in [
        ("Kaio", ["k1.wav", "k2.wav"]),
        ("Rafa", ["r1.wav"]),
        ("Intocado", ["i1.wav", "i2.wav"]),
    ]:
        fdir = bank_dir / friend
        fdir.mkdir(parents=True, exist_ok=True)
        for fname in files:
            sf.write(str(fdir / fname), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
        np.save(str(fdir / "embedding.npy"), np.ones(16, dtype=np.float32))
        np.save(str(fdir / "embeddings_bank.npy"), np.ones((2, 16), dtype=np.float32))

    sf_calls: list[str] = []
    orig_sf_info = vb_cleanup.sf.info

    def tracked_sf_info(path, *args, **kwargs):
        sf_calls.append(str(path))
        return orig_sf_info(path, *args, **kwargs)

    plan_calls: list[str | None] = []
    orig_plan = vb_cleanup.plan_voice_bank_cleanup

    def tracked_plan(friend_name=None):
        plan_calls.append(friend_name)
        return orig_plan(friend_name=friend_name)

    monkeypatch.setattr(vb_cleanup.sf, "info", tracked_sf_info)
    monkeypatch.setattr(voices_router, "plan_voice_bank_cleanup", tracked_plan)

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})

    # 1. delete-samples parcial em Kaio não abre arquivos de Intocado nem Rafa
    del_one = client.post("/api/speakers/bank/delete-samples", json={"friend_name": "Kaio", "filenames": ["k1.wav"]})
    assert del_one.status_code == 200
    body = del_one.json()
    assert "plan" not in body
    assert plan_calls == ["Kaio"]
    assert all("Intocado" not in c and "Rafa" not in c for c in sf_calls)
    assert body["plan_update"]["removed_friends"] == []
    assert [f["friend"] for f in body["plan_update"]["updated_friends"]] == ["Kaio"]
    assert body["plan_update"]["updated_friends"][0]["total_wavs"] == 1

    # 2. delete-samples apagando o último .wav retorna total_wavs=0 e flags de embedding zeradas
    sf_calls.clear()
    plan_calls.clear()
    del_last = client.post("/api/speakers/bank/delete-samples", json={"friend_name": "Kaio", "filenames": ["k2.wav"]})
    assert del_last.status_code == 200
    body = del_last.json()
    assert plan_calls == ["Kaio"]
    assert sf_calls == []
    assert body["plan_update"]["removed_friends"] == []
    assert len(body["plan_update"]["updated_friends"]) == 1
    kaio_empty = body["plan_update"]["updated_friends"][0]
    assert kaio_empty["friend"] == "Kaio"
    assert kaio_empty["total_wavs"] == 0
    assert kaio_empty["has_embedding"] is False
    assert kaio_empty["has_prototypes_bank"] is False

    # 3. rename escaneia apenas o novo nome e marca o antigo em removed_friends
    sf_calls.clear()
    plan_calls.clear()
    ren_res = client.post("/api/speakers/profiles/rename", json={"old_name": "Rafa", "new_name": "Rafa Novo"})
    assert ren_res.status_code == 200
    body = ren_res.json()
    assert "plan" not in body
    assert plan_calls == ["Rafa Novo"]
    assert all("Intocado" not in c for c in sf_calls)
    assert body["plan_update"]["removed_friends"] == ["Rafa"]
    assert [f["friend"] for f in body["plan_update"]["updated_friends"]] == ["Rafa Novo"]

    # 4. merge escaneia apenas o destino e marca a origem em removed_friends
    sf_calls.clear()
    plan_calls.clear()
    merge_res = client.post("/api/speakers/profiles/merge", json={"source_name": "Rafa Novo", "target_name": "Kaio"})
    assert merge_res.status_code == 200
    body = merge_res.json()
    assert "plan" not in body
    assert plan_calls == ["Kaio"]
    assert all("Intocado" not in c for c in sf_calls)
    assert body["plan_update"]["removed_friends"] == ["Rafa Novo"]
    assert [f["friend"] for f in body["plan_update"]["updated_friends"]] == ["Kaio"]
    assert body["plan_update"]["updated_friends"][0]["total_wavs"] == 1

    # 5. delete de perfil não escaneia o disco nem chama sf.info
    sf_calls.clear()
    plan_calls.clear()
    del_prof = client.delete("/api/speakers/profiles/Kaio")
    assert del_prof.status_code == 200
    body = del_prof.json()
    assert "plan" not in body
    assert plan_calls == []
    assert sf_calls == []
    assert body["plan_update"] == {"updated_friends": [], "removed_friends": ["Kaio"]}


def test_frontend_apply_voice_cleanup_plan_update_merges_and_sorts():
    import subprocess

    speakers_js_path = Path(__file__).resolve().parent.parent / "app" / "static" / "js" / "speakers.js"
    speakers_src = speakers_js_path.read_text(encoding="utf-8")
    assert "_applyVoiceCleanupPlanUpdate" in speakers_src

    node_script = (
        f"const speakersPath = {json.dumps(str(speakers_js_path))};\n"
        """
const fs = require("fs");
const vm = require("vm");
const src = fs.readFileSync(speakersPath, "utf8");
const ctx = {
    voiceCleanupPlan: null,
    voiceCleanupSelectedFriend: null,
    document: { getElementById: () => null },
    window: {},
    console,
};
vm.createContext(ctx);
vm.runInContext(src, ctx);

// 1. Sem voiceCleanupPlan carregado deve retornar false (aciona fallback)
if (vm.runInContext('_applyVoiceCleanupPlanUpdate({ updated_friends: [], removed_friends: ["A"] })', ctx) !== false) {
    throw new Error("Esperava false quando voiceCleanupPlan é null");
}

// 2. Mescla atualização, remove excluído, reordena e recalcula totais
vm.runInContext(`
    voiceCleanupPlan = {
        keep_max: 20,
        total_delete_count: 5,
        total_delete_bytes: 500,
        friends: [
            { friend: "Bruno", delete_count: 3, delete_bytes: 300, total_bytes: 1000 },
            { friend: "Ana", delete_count: 2, delete_bytes: 200, total_bytes: 800 },
            { friend: "Carlos", delete_count: 0, delete_bytes: 0, total_bytes: 800 },
        ],
    };
`, ctx);

const applied = vm.runInContext(`
    _applyVoiceCleanupPlanUpdate({
        removed_friends: ["Bruno"],
        updated_friends: [
            { friend: "Ana", delete_count: 0, delete_bytes: 0, total_bytes: 800 },
            { friend: "Zeca", delete_count: 1, delete_bytes: 150, total_bytes: 400 },
        ],
    });
`, ctx);
if (applied !== true) {
    throw new Error("Esperava true ao aplicar plan_update");
}
const plan = vm.runInContext("voiceCleanupPlan", ctx);
const names = plan.friends.map(f => f.friend);
if (JSON.stringify(names) !== JSON.stringify(["Zeca", "Ana", "Carlos"])) {
    throw new Error("Ordem inesperada: " + JSON.stringify(names));
}
if (plan.total_delete_count !== 1 || plan.total_delete_bytes !== 150) {
    throw new Error("Totais inesperados: " + JSON.stringify(plan));
}
"""
    )
    proc = subprocess.run(
        ["node"],
        input=node_script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Node falhou:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
