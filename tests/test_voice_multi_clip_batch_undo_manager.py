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
