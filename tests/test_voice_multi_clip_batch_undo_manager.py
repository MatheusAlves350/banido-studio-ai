"""Testes para audição multi-trecho, confirmação em lote reversível e gerenciador de perfis."""

import json
import os
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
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
