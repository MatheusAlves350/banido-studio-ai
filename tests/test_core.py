import os
import re
import time


def test_sanitize_filename_and_unique_path(tmp_path):
    from app.lossless_media import sanitize_filename, _unique_path

    assert sanitize_filename("[GTA V] O Golpe: Parte 1?") == "GTA V - O Golpe Parte 1"
    assert sanitize_filename("Overwatch 2 - [Highlight] Final") == "Overwatch 2 - Highlight Final"

    f1 = tmp_path / "video.mkv"
    assert _unique_path(f1) == f1
    f1.write_bytes(b"a")
    f2 = _unique_path(f1)
    assert f2.name == "video (2).mkv"
    f2.write_bytes(b"b")
    f3 = _unique_path(f1)
    assert f3.name == "video (3).mkv"


def test_timestamp_and_chapter_entries():
    import pytest
    from app.lossless_media import _build_chapter_entries
    from app.timecode import format_seconds_to_hhmmss, parse_timestamp_to_seconds

    assert parse_timestamp_to_seconds("00:01:30") == 90.0
    assert parse_timestamp_to_seconds("02:15") == 135.0
    assert parse_timestamp_to_seconds(45.5) == 45.5
    assert parse_timestamp_to_seconds("invalid") is None
    assert parse_timestamp_to_seconds(float("nan")) is None
    assert parse_timestamp_to_seconds(float("inf")) is None
    assert parse_timestamp_to_seconds(float("-inf")) is None
    assert parse_timestamp_to_seconds("NaN") is None
    assert parse_timestamp_to_seconds("Infinity") is None
    assert parse_timestamp_to_seconds("-Infinity") is None
    assert parse_timestamp_to_seconds("00:nan:00") is None
    assert parse_timestamp_to_seconds(True) is None

    assert format_seconds_to_hhmmss(59.9, mode="truncate") == "00:00:59"
    assert format_seconds_to_hhmmss(59.9, mode="round") == "00:01:00"
    assert format_seconds_to_hhmmss(-10.0, mode="truncate") == "00:00:00"
    assert format_seconds_to_hhmmss(-10.0, mode="round") == "00:00:00"
    assert format_seconds_to_hhmmss(float("nan"), mode="truncate") == "00:00:00"
    with pytest.raises(ValueError):
        format_seconds_to_hhmmss(10.0, mode="invalid")  # type: ignore[arg-type]

    entries = _build_chapter_entries(
        chapters=[{"timestamp": "00:00:00", "title": "Intro"}, {"timestamp": "00:05:00", "title": "Partida"}],
        highlights=[{"start": 120.0, "end": 180.0, "score": 95, "title": "Jogada"}],
        total_duration_sec=600.0,
        mode="both",
    )
    assert len(entries) == 3
    assert entries[0]["start_ms"] == 0
    assert entries[1]["start_ms"] == 120000
    assert entries[1]["end_ms"] == 180000
    assert entries[2]["start_ms"] == 300000

    non_finite_entries = _build_chapter_entries(
        chapters=[
            {"timestamp": float("nan"), "title": "NaN float"},
            {"timestamp": float("inf"), "title": "Inf float"},
            {"timestamp": float("-inf"), "title": "-Inf float"},
            {"timestamp": "NaN", "title": "NaN str"},
            {"timestamp": "Infinity", "title": "Inf str"},
            {"timestamp": "-Infinity", "title": "-Inf str"},
            {"timestamp": "00:01:00", "title": "Válido"},
        ],
        highlights=[
            {"start": float("nan"), "end": 30.0, "title": "Start NaN"},
            {"start": float("inf"), "end": 30.0, "title": "Start Inf"},
            {"start": "-Infinity", "end": 30.0, "title": "Start -Inf"},
            {"start": 10.0, "end": float("inf"), "title": "End Inf"},
            {"start": 20.0, "end": "NaN", "title": "End NaN"},
        ],
        total_duration_sec=300.0,
        mode="both",
    )
    assert [e["start_ms"] for e in non_finite_entries] == [10000, 20000, 60000]
    assert non_finite_entries[0]["end_ms"] == 40000
    assert non_finite_entries[1]["end_ms"] == 50000
    assert non_finite_entries[2]["end_ms"] == 300000


def test_ai_helpers():
    from app.ai.base import _is_non_retryable_ai_error
    from app.ai.parsing import parse_ai_json_response
    from app.ai.youtube import (
        extract_video_participants,
        normalize_youtube_chapters,
    )
    from app.config import HOST_SPEAKER_NAME

    ch = normalize_youtube_chapters([{"timestamp": "00:02:00", "title": "Ação"}])
    assert ch[0]["timestamp"] == "00:00:00"

    raw = '<think>planejando</think>```json\n{"main_game": "CS2", "title_options": ["[CS2] Clutch Épico"], "chapters": [{"timestamp": "00:00:00", "title": "Começo"}], "highlights": [{"start": 10, "end": 40, "score": 90, "title": "Clutch"}]}\n```'
    parsed = parse_ai_json_response(raw, duration_sec=300.0)
    assert parsed["main_game"] == "CS2"
    assert parsed["title_options"][0] == "CS2 - Clutch Épico"

    parts = extract_video_participants({"segments": [{"speaker": "Carlos"}, {"speaker": HOST_SPEAKER_NAME}]})
    assert parts[0] == HOST_SPEAKER_NAME
    assert "Carlos" in parts

    assert _is_non_retryable_ai_error(RuntimeError("401 API_KEY_INVALID")) is True
    assert _is_non_retryable_ai_error(RuntimeError("503 Service Unavailable")) is False


def test_voice_bank_path_traversal_blocked():
    from app.voice_bank import resolve_canonical_friend_name

    assert resolve_canonical_friend_name("..") == ""
    assert resolve_canonical_friend_name(".") == ""
    assert resolve_canonical_friend_name("...") == ""
    assert resolve_canonical_friend_name("../escape") != ".."
    assert resolve_canonical_friend_name("CON") == ""
    assert resolve_canonical_friend_name("NUL") == ""
    assert resolve_canonical_friend_name("COM1") == ""
    assert resolve_canonical_friend_name("joao pedro") == "Joao Pedro"


def test_obs_fixer_merge_filters_preserves_existing():
    from app.obs_fixer import _merge_obs_filters, _make_obs_filter

    existing = [_make_obs_filter("Supressão de Ruído (RNNoise)", "noise_suppress_filter_v2", {})]
    desired = [
        _make_obs_filter("Compressor (Voz)", "compressor_filter", {}),
        _make_obs_filter("Supressão de Ruído (RNNoise)", "noise_suppress_filter_v2", {}),
    ]
    merged = _merge_obs_filters(existing, desired)
    assert len(merged) == 2
    names = [f["name"] for f in merged]
    assert "Supressão de Ruído (RNNoise)" in names
    assert "Compressor (Voz)" in names


def test_sync_obs_videos_soft_delete_reassociate_and_active_skip(tmp_path, monkeypatch):
    import app.database as db

    db_file = tmp_path / "test_studio.db"
    settings_file = tmp_path / "settings.json"
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()

    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings_file)
    db.init_db()

    # 1. Arquivo recém-modificado (simulando OBS gravando) deve ser ignorado quando min_stable_age_sec > 0
    recording = obs_dir / "gravando_agora.mkv"
    recording.write_bytes(b"x" * 1024)
    db.sync_obs_videos(obs_dir, min_stable_age_sec=120.0)
    assert db.get_all_videos() == []

    # 2. Envelhecer arquivo -> deve ser cadastrado
    old_ts = time.time() - 300
    os.utime(recording, (old_ts, old_ts))
    db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)
    vids = db.get_all_videos()
    assert len(vids) == 1
    orig_id = vids[0]["id"]
    db.save_video_result(orig_id, "CS2", 120.0, "", "", {"main_game": "CS2", "segments": []})

    # 3. Renomear fora do app -> soft-delete + reassociação preserva id e análise!
    renamed = obs_dir / "renomeado_no_explorer.mkv"
    recording.rename(renamed)
    os.utime(renamed, (old_ts, old_ts))
    db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)

    vids_after = db.get_all_videos()
    assert len(vids_after) == 1
    assert vids_after[0]["id"] == orig_id
    assert vids_after[0]["filename"] == "renomeado_no_explorer.mkv"
    assert vids_after[0]["game_name"] == "CS2"


def test_sync_obs_videos_sql_budget_zero_writes_and_edge_cases(tmp_path, monkeypatch):
    import app.database as db

    db_file = tmp_path / "sync_budget.db"
    settings_file = tmp_path / "settings.json"
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()

    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings_file)
    db.init_db()

    base_ts = time.time() - 600
    for i in range(110):
        fpath = obs_dir / f"video_{i:03d}.mkv"
        fpath.write_bytes(b"v" * (1024 + i))
        ts = base_ts - i * 10
        os.utime(fpath, (ts, ts))

    # Carga inicial
    db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)
    initial_videos = {v["filename"]: v["id"] for v in db.get_all_videos()}
    assert len(initial_videos) == 110

    orig_get_connection = db.get_connection

    def _run_traced_sync():
        stmts: list[str] = []
        changes: list[int] = []

        def _wrapped_get_connection():
            conn = orig_get_connection()
            conn.set_trace_callback(stmts.append)
            orig_close = conn.close

            class _TrackedConn:
                def __getattr__(self, item):
                    return getattr(conn, item)

                def close(self):
                    changes.append(conn.total_changes)
                    return orig_close()

            return _TrackedConn()

        monkeypatch.setattr(db, "get_connection", _wrapped_get_connection)
        try:
            db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)
        finally:
            monkeypatch.setattr(db, "get_connection", orig_get_connection)
        return stmts, sum(changes)

    # 1. Execução sem mudanças -> zero escritas no banco e poucas instruções SQL
    noop_stmts, noop_changes = _run_traced_sync()
    assert noop_changes == 0
    assert len(noop_stmts) <= 5

    # 2. 100 arquivos inalterados + 10 renomeados -> <= 25 instruções SQL e preservação de IDs
    renamed_expected: dict[str, int] = {}
    for i in range(10):
        old_name = f"video_{i:03d}.mkv"
        new_name = f"renomeado_{i:03d}.mkv"
        src = obs_dir / old_name
        dst = obs_dir / new_name
        src.rename(dst)
        ts = base_ts - i * 10
        os.utime(dst, (ts, ts))
        renamed_expected[new_name] = initial_videos[old_name]

    rename_stmts, rename_changes = _run_traced_sync()
    assert len(rename_stmts) <= 25, f"Esperado <= 25 instruções SQL, obtido {len(rename_stmts)}: {rename_stmts}"
    assert rename_changes == 10

    after_rename = {v["filename"]: v["id"] for v in db.get_all_videos()}
    assert len(after_rename) == 110
    for new_name, expected_id in renamed_expected.items():
        assert after_rename[new_name] == expected_id

    # 3. Casos de borda: desempate pelo menor id entre legado (file_size_bytes=0) e exato (>0),
    # proteção de status='processing' e restauração de is_missing=0 ao retornar à pasta
    edge_db = tmp_path / "sync_edges.db"
    edge_obs = tmp_path / "obs_edges"
    edge_obs.mkdir()
    monkeypatch.setattr(db, "DB_PATH", edge_db)
    db.init_db()

    edge_ts = time.time() - 500
    conn = db.get_connection()
    c = conn.cursor()
    # id=1: legado (file_size_bytes=0), id=2: exato (file_size_bytes=2048), id=3: processing, id=4: ausente que volta
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, srt_path, is_missing)
        VALUES (?, ?, ?, ?, 0.0, ?, 'done', '', 1)
        """,
        ("legado.mkv", str(edge_obs / "legado.mkv"), 0.0, 0, edge_ts),
    )
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, srt_path, is_missing)
        VALUES (?, ?, ?, ?, 0.0, ?, 'done', '', 1)
        """,
        ("exato.mkv", str(edge_obs / "exato.mkv"), 0.0, 2048, edge_ts),
    )
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, srt_path, is_missing)
        VALUES (?, ?, ?, ?, 0.0, ?, 'processing', '', 0)
        """,
        ("processando.mkv", str(edge_obs / "processando.mkv"), 0.0, 4096, edge_ts),
    )
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, srt_path, is_missing)
        VALUES (?, ?, ?, ?, 0.0, ?, 'done', '', 1)
        """,
        ("voltou.mkv", str(edge_obs / "voltou.mkv"), 0.0, 512, edge_ts),
    )
    conn.commit()
    conn.close()

    # Novo arquivo que combina com id=1 (legado) e id=2 (exato) -> deve escolher menor id (1)
    renamed_file = edge_obs / "novo_nome.mkv"
    renamed_file.write_bytes(b"a" * 2048)
    os.utime(renamed_file, (edge_ts, edge_ts))

    # Arquivo ausente que voltou à pasta -> deve restaurar is_missing = 0
    returned_file = edge_obs / "voltou.mkv"
    returned_file.write_bytes(b"b" * 512)
    os.utime(returned_file, (edge_ts, edge_ts))

    db.sync_obs_videos(edge_obs, min_stable_age_sec=60.0)

    conn = db.get_connection()
    rows = {r["id"]: dict(r) for r in conn.execute("SELECT * FROM videos ORDER BY id ASC").fetchall()}
    conn.close()

    assert rows[1]["filename"] == "novo_nome.mkv"
    assert rows[1]["is_missing"] == 0
    assert rows[2]["filename"] == "exato.mkv"
    assert rows[2]["is_missing"] == 1
    assert rows[3]["status"] == "processing"
    assert rows[3]["is_missing"] == 0
    assert rows[4]["filename"] == "voltou.mkv"
    assert rows[4]["is_missing"] == 0


def test_fastapi_csrf_and_masked_settings(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.database as db
    import app.main as m

    db_file = tmp_path / "api_test.db"
    settings_file = tmp_path / "settings.json"
    monkeypatch.setattr(db, "DB_PATH", db_file)
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", settings_file)
    db.init_db()

    client = TestClient(m.app)

    # GET / injeta meta banido-token
    home = client.get("/")
    assert home.status_code == 200
    match = re.search(r'<meta name="banido-token" content="([^"]+)">', home.text)
    assert match is not None
    token = match.group(1)

    # Sem token -> 403 em POST e GET /api/settings
    assert client.get("/api/settings").status_code == 403
    assert client.post("/api/games", json={"name": "Hades"}).status_code == 403

    # Com token -> 200 e chaves mascaradas
    headers = {"X-Banido-Token": token}
    r_save = client.post(
        "/api/settings",
        json={"google_api_key": "fake-demo-secret-1234567890", "ai_provider": "gemini"},
        headers=headers,
    )
    assert r_save.status_code == 200
    body = r_save.json()
    assert body["has_google_api_key"] is True
    assert body["google_api_key_masked"] == "fake...7890"
    assert "google_api_key" not in body
    assert "fake-demo-secret-1234567890" not in str(body)

    # Salvar outra config com chave vazia NÃO apaga chave existente
    r_keep = client.post("/api/settings", json={"ai_provider": "nvidia"}, headers=headers)
    assert r_keep.status_code == 200
    assert r_keep.json()["has_google_api_key"] is True

    # Limpar explicitamente apaga a chave
    r_clear = client.post("/api/settings", json={"clear_google_key": True}, headers=headers)
    assert r_clear.status_code == 200
    assert r_clear.json()["has_google_api_key"] is False


def test_single_pass_filter_graph_and_prep_missing_file(tmp_path):
    from app.audio_pipeline import (
        DISCORD_NORM_FILTER_16K,
        YOUTUBE_GOLD_FILTER_MULTI,
        YOUTUBE_GOLD_FILTER_SINGLE,
        SegmentedAudioExtractor,
        build_youtube_gold_filter_complex,
    )
    from app.lossless_media import prepare_single_pass_norm

    # Arquivo inexistente deve retornar should_run=False sem lançar exceção
    prep = prepare_single_pass_norm(tmp_path / "nao_existe.mkv")
    assert prep["should_run"] is False
    assert prep["already_normalized"] is False
    assert "não encontrado" in prep["error"].lower()

    # Verificar grafo Single-Pass multi-faixa (6 faixas) e faixa única (1 faixa)
    # e paridade exata dos parâmetros calibrados com o fluxo dedicado
    ext_multi = SegmentedAudioExtractor.__new__(SegmentedAudioExtractor)
    ext_multi.stream_count = 6
    fc_multi = ext_multi._build_single_pass_filter_complex()
    assert "[0:a:2]asplit=2[disc_wh_in][disc_yt_in]" in fc_multi
    assert "[disc_wh]" in fc_multi
    assert "[aout]" in fc_multi
    assert fc_multi == build_youtube_gold_filter_complex(6, include_whisper_split=True)
    assert (
        fc_multi.replace(
            f"[0:a:2]asplit=2[disc_wh_in][disc_yt_in];[disc_wh_in]{DISCORD_NORM_FILTER_16K}[disc_wh];[disc_yt_in]",
            "[0:a:2]",
        )
        == YOUTUBE_GOLD_FILTER_MULTI
    )

    ext_single = SegmentedAudioExtractor.__new__(SegmentedAudioExtractor)
    ext_single.stream_count = 1
    fc_single = ext_single._build_single_pass_filter_complex()
    assert "[0:a:0]asplit=2[disc_wh_in][yt_in]" in fc_single
    assert "[disc_wh]" in fc_single
    assert "[aout]" in fc_single
    assert fc_single == build_youtube_gold_filter_complex(1, include_whisper_split=True)
    assert (
        fc_single.replace(
            f"[0:a:0]asplit=2[disc_wh_in][yt_in];[disc_wh_in]{DISCORD_NORM_FILTER_16K}[disc_wh];[yt_in]",
            "[0:a:0]",
        )
        == YOUTUBE_GOLD_FILTER_SINGLE
    )


def test_youtube_gold_mkv_output_args_parity(tmp_path, monkeypatch):
    import app.audio_pipeline as ap
    import app.config as cfg
    import app.lossless_media as lm

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"0" * 64)
    norm_out = tmp_path / "norm_single_pass.mkv"

    class _FakeProc:
        stdout = iter([])

        def wait(self):
            return 0

    for stream_count in (6, 1):
        for keep_backup in (True, False):
            for has_original_backup in (False, True):
                monkeypatch.setattr(cfg, "KEEP_ORIG_AUDIO_BACKUP", keep_backup)

                # 1. Capturar comando da Passada Única (SegmentedAudioExtractor.start)
                sp_cmds: list[list[str]] = []
                monkeypatch.setattr(ap, "get_audio_stream_count_and_duration", lambda _p, sc=stream_count: (sc, 120.0))
                monkeypatch.setattr(
                    ap,
                    "popen_silent",
                    lambda cmd, _cmds=sp_cmds, **kw: (_cmds.append(list(cmd)), _FakeProc())[1],
                )
                seg_dir = tmp_path / f"seg_{stream_count}_{int(keep_backup)}_{int(has_original_backup)}"
                ext = ap.SegmentedAudioExtractor(
                    mkv,
                    seg_dir,
                    norm_output_mkv=norm_out,
                    has_original_backup=has_original_backup,
                )
                ext.start()
                ext.done_event.wait(timeout=5)
                assert len(sp_cmds) == 1
                sp_cmd = sp_cmds[0]

                # 2. Capturar comando da Normalização Dedicada (normalize_mkv_audio_lossless)
                ded_cmds: list[list[str]] = []
                monkeypatch.setattr(
                    lm,
                    "inspect_mkv_audio_norm",
                    lambda _p, sc=stream_count, hb=has_original_backup: {
                        "audio_streams": sc,
                        "video_streams": 1,
                        "duration": 120.0,
                        "is_normalized": False,
                        "norm_tag": "",
                        "has_original_backup": hb,
                        "original_backup_index": sc - 1 if hb else None,
                    },
                )
                monkeypatch.setattr(
                    lm.shutil,
                    "disk_usage",
                    lambda _p: type("Usage", (), {"free": 10 * 1024**3})(),
                )

                def _fake_run_ffmpeg(cmd, stderr_log, on_progress=None, max_err_lines=15, _cmds=ded_cmds):
                    _cmds.append(list(cmd))
                    return 1, "stop-after-capture"

                monkeypatch.setattr(lm, "run_ffmpeg_with_progress", _fake_run_ffmpeg)
                lm.normalize_mkv_audio_lossless(mkv)
                assert len(ded_cmds) == 1
                ded_cmd = ded_cmds[0]

                # Extrair bloco de argumentos de saída MKV lossless de cada comando
                expected_args = ap.build_youtube_gold_mkv_output_args(
                    stream_count,
                    has_original_backup=has_original_backup,
                )
                sp_mkv_start = sp_cmd.index("0:v:0") - 1
                sp_mkv_end = sp_cmd.index(str(norm_out))
                sp_mkv_args = sp_cmd[sp_mkv_start:sp_mkv_end]

                ded_mkv_start = ded_cmd.index("0:v:0") - 1
                ded_progress_idx = ded_cmd.index("-progress")
                ded_mkv_args = ded_cmd[ded_mkv_start:ded_progress_idx]

                # Paridade exata entre passada única, fluxo dedicado e helper compartilhado
                assert sp_mkv_args == ded_mkv_args == expected_args

                # Regra única de inclusão da faixa de backup
                should_append_backup = keep_backup and not has_original_backup
                if should_append_backup:
                    assert ["-map", "0:a:0"] == [
                        sp_mkv_args[sp_mkv_args.index("0:a:0") - 1],
                        sp_mkv_args[sp_mkv_args.index("0:a:0")],
                    ]
                    assert f"-c:a:{stream_count}" in sp_mkv_args
                    assert "title=Track1 (Original Mix Backup)" in sp_mkv_args
                    assert "BANIDO_ORIGINAL_MIX=1" in sp_mkv_args
                else:
                    assert "0:a:0" not in sp_mkv_args
                    assert f"-c:a:{stream_count}" not in sp_mkv_args
                    assert "title=Track1 (Original Mix Backup)" not in sp_mkv_args
                    assert "BANIDO_ORIGINAL_MIX=1" not in sp_mkv_args

                # Preservar ordem de -progress pipe:1 -nostats em cada chamador
                assert sp_cmd[-4:] == [str(norm_out), "-progress", "pipe:1", "-nostats"]
                assert ded_cmd[-4:-1] == ["-progress", "pipe:1", "-nostats"]
                assert ded_cmd[-1].endswith(".audio_norm_tmp.mkv")

    # Validar também que o fluxo do worker propaga orig_info["has_original_backup"]
    import app.worker as worker

    captured_kw: dict[str, object] = {}
    monkeypatch.setattr(worker, "generate_video_mosaic", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        worker,
        "prepare_single_pass_norm",
        lambda _p: {
            "should_run": True,
            "temp_mkv": norm_out,
            "orig_info": {"has_original_backup": True, "audio_streams": 6, "duration": 120.0},
            "orig_size": 64,
        },
    )

    def _fake_transcribe(*_a, **kw):
        captured_kw.update(kw)
        return {
            "segments": [],
            "hype_scores": [],
            "speaker_samples": {},
            "duration": 120.0,
            "single_pass_norm_mkv": str(norm_out),
        }

    monkeypatch.setattr(worker, "run_transcription_pipeline", _fake_transcribe)
    monkeypatch.setattr(worker, "_reapply_manual_subtitle_edits", lambda *_a, **_kw: None)

    worker._prepare_video_inputs(
        mode="full",
        video_id=1,
        video={},
        mkv_path=mkv,
        mosaic_jpg=tmp_path / "mosaic.jpg",
        srt_path=tmp_path / "out.srt",
        temp_job_dir=tmp_path / "job_tmp",
        effective_game="",
        effective_context="",
        normalize_audio=True,
        separate_tracks=None,
        report=lambda _m, _p: None,
    )
    assert captured_kw["norm_output_mkv"] == norm_out
    assert captured_kw["has_original_backup"] is True

    # Validar propagação de run_transcription_pipeline -> _run_parallel_segmented_pipeline -> SegmentedAudioExtractor
    import app.transcription.pipeline as tp

    extractor_kwargs: dict[str, object] = {}

    class _StopAfterInit(RuntimeError):
        pass

    class _CapturingExtractor:
        def __init__(
            self, mkv_path, seg_dir, segment_sec=300, norm_output_mkv=None, has_original_backup=False, **_extra
        ):
            extractor_kwargs["norm_output_mkv"] = norm_output_mkv
            extractor_kwargs["has_original_backup"] = has_original_backup
            raise _StopAfterInit("captured")

    monkeypatch.setattr(tp, "SegmentedAudioExtractor", _CapturingExtractor)
    monkeypatch.setattr(tp, "release_whisper_model", lambda: None)
    try:
        tp.run_transcription_pipeline(
            mkv,
            tmp_path / "pipe_tmp",
            tmp_path / "pipe.srt",
            norm_output_mkv=norm_out,
            has_original_backup=True,
        )
    except _StopAfterInit:
        pass
    assert extractor_kwargs == {"norm_output_mkv": norm_out, "has_original_backup": True}


def _catalog_isolado(tmp_path, monkeypatch):
    import app.model_catalog as mc

    monkeypatch.setattr(mc, "CACHE_FILE", tmp_path / "models_cache.json")
    mc.clear_cache()
    return mc


def test_model_catalog_default_without_key(tmp_path, monkeypatch):
    mc = _catalog_isolado(tmp_path, monkeypatch)
    res = mc.list_models("gemini", "")
    assert res["source"] == "default"
    assert res["models"][0]["value"] == mc.DEFAULT_GOOGLE_MODEL
    assert mc.normalize_provider("xyz") is None


def test_model_catalog_uses_api_and_filters_fallback(tmp_path, monkeypatch):
    mc = _catalog_isolado(tmp_path, monkeypatch)
    chamadas = []

    def fake_get(url, headers):
        chamadas.append(url)
        return {
            "models": [
                {"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-9-novo", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
                {"name": "models/gemini-embedding-001", "supportedGenerationMethods": ["generateContent"]},
            ]
        }

    monkeypatch.setattr(mc, "_http_get_json", fake_get)
    res = mc.list_models("gemini", "chave-x")
    valores = [m["value"] for m in res["models"]]
    assert res["source"] == "api"
    assert valores == ["gemini-2.5-flash", "gemini-9-novo"]  # padrão conhecido primeiro, novos depois
    # segunda chamada vem do cache (24 h)
    mc.list_models("gemini", "chave-x")
    assert len(chamadas) == 1
    # fallback só usa o que a API confirmou
    assert mc.get_fallback_models("gemini") == ["gemini-2.5-flash"]


def test_model_catalog_api_failure_falls_back_to_default(tmp_path, monkeypatch):
    mc = _catalog_isolado(tmp_path, monkeypatch)

    def boom(url, headers):
        raise OSError("sem internet")

    monkeypatch.setattr(mc, "_http_get_json", boom)
    res = mc.list_models("nvidia", "chave-x")
    assert res["source"] == "default"
    assert len(mc.get_fallback_models("nvidia")) >= 3


def test_nvidia_models_filter_non_chat(tmp_path, monkeypatch):
    mc = _catalog_isolado(tmp_path, monkeypatch)
    monkeypatch.setattr(
        mc,
        "_http_get_json",
        lambda u, h: {
            "data": [
                {"id": "z-ai/glm-5.3-flash"},
                {"id": "nvidia/nv-embed-v1"},
                {"id": "nvidia/rerank-x"},
            ]
        },
    )
    ids = [m["value"] for m in mc.list_models("nvidia", "k")["models"]]
    assert ids == ["z-ai/glm-5.3-flash"]


def test_api_models_endpoint_requires_token(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.database as db
    import app.main as m

    _catalog_isolado(tmp_path, monkeypatch)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "s.json")
    db.init_db()
    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    assert client.get("/api/models/gemini").status_code == 403
    r = client.get("/api/models/gemini", headers={"X-Banido-Token": token})
    assert r.status_code == 200 and r.json()["source"] == "default"
    assert client.get("/api/models/outro", headers={"X-Banido-Token": token}).status_code == 404


def test_whisper_hallucination_phrases_and_variants():
    from app.transcription.hallucination import _is_whisper_hallucination as h

    for fantasma in [
        "Inscreva-se no canal, ative o sininho....",
        "Ative o sininho",
        "Deixe seu like",
        "Até o próximo vídeo!",
        "Se inscreva e ative as notificações",
        "Legendas pela comunidade Amara.org",
        "",
    ]:
        assert h(fantasma, 2.0), fantasma


def test_whisper_hallucination_keeps_real_speech():
    from app.transcription.hallucination import _is_whisper_hallucination as h

    assert not h("Sim, bora jogar mais uma partida", 2.0)
    assert not h("Não", 0.6)
    longa = "cara eu falei pra galera que se inscreva no servidor do discord pra ver a partida de hoje e depois a gente vai jogar"
    assert not h(longa, 6.0)


def test_whisper_hallucination_confidence_metrics():
    from app.transcription.hallucination import _is_whisper_hallucination as h

    assert h("hmm tá bom então", 1.5, no_speech_prob=0.9, avg_logprob=-1.4)
    assert not h("hmm tá bom então", 1.5, no_speech_prob=0.9, avg_logprob=-0.3)
    assert h("blá blá", 1.0, compression_ratio=3.1)
    assert h("e aí " * 10, 5.0)


def _fake_seg(start, end, text):
    from types import SimpleNamespace as NS

    return NS(start=start, end=end, text=text, words=[], no_speech_prob=0.0, avg_logprob=-0.2, compression_ratio=1.2)


class _FakeWhisper:
    """Devolve falas diferentes conforme o áudio recebido (mic = 1.0, discord = 2.0)."""

    def __init__(self, by_marker):
        self.by_marker = by_marker
        self.calls = 0

    def transcribe(self, audio, **kw):
        import numpy as np

        self.calls += 1
        marker = float(np.max(audio))
        return iter(self.by_marker.get(marker, [])), None


def _dyn(has_iso, mic_active=True):
    import numpy as np

    n = 100  # 10 s
    mic = np.full(n, -30.0 if mic_active else -90.0)
    disc = np.full(n, -30.0)
    return {"has_isolated_mic": has_iso, "mic_rms": mic, "discord_rms": disc}


def test_separate_tracks_keep_overlapping_speech():
    import numpy as np
    from app.config import HOST_SPEAKER_NAME
    from app.transcription.pipeline import _transcribe_block

    model = _FakeWhisper(
        {
            1.0: [_fake_seg(1.0, 4.0, "eu acho que vai dar certo")],
            2.0: [_fake_seg(3.0, 6.0, "não cara, vamos pelo outro lado")],
        }
    )
    mic = np.full(160000, 1.0, dtype=np.float32)
    disc = np.full(160000, 2.0, dtype=np.float32)
    segs = _transcribe_block(model, disc, mic, disc, 10.0, _dyn(True), "")
    assert model.calls == 2
    assert [s["speaker"] for s in segs] == [HOST_SPEAKER_NAME, "Discord"]
    assert [s["start"] for s in segs] == [11.0, 13.0]  # offset do bloco aplicado
    assert all(s.get("overlap") for s in segs)  # 13.0-14.0 se sobrepõem


def test_separate_tracks_drop_mic_echo_and_silent_mic():
    import numpy as np
    from app.transcription.pipeline import _transcribe_block

    eco = {
        1.0: [_fake_seg(1.0, 4.0, "Vamos pelo outro lado, pessoal!")],
        2.0: [_fake_seg(1.1, 4.0, "vamos pelo outro lado pessoal")],
    }
    mic = np.full(160000, 1.0, dtype=np.float32)
    disc = np.full(160000, 2.0, dtype=np.float32)
    segs = _transcribe_block(_FakeWhisper(eco), disc, mic, disc, 0.0, _dyn(True), "")
    assert [s["speaker"] for s in segs] == ["Discord"]  # eco do Discord no mic removido

    model = _FakeWhisper(eco)
    segs = _transcribe_block(model, disc, mic, disc, 0.0, _dyn(True, mic_active=False), "")
    assert model.calls == 1  # mic mudo: Whisper roda só na faixa Discord
    assert [s["speaker"] for s in segs] == ["Discord"]


def test_single_mix_when_no_isolated_mic():
    import numpy as np
    from app.transcription.pipeline import _transcribe_block

    model = _FakeWhisper({2.0: [_fake_seg(0.0, 2.0, "fala qualquer")]})
    disc = np.full(160000, 2.0, dtype=np.float32)
    segs = _transcribe_block(model, disc, None, disc, 0.0, _dyn(False), "")
    assert model.calls == 1 and len(segs) == 1


def _client_rede(tmp_path, monkeypatch, host="0.0.0.0", password="segredo-forte"):
    from fastapi.testclient import TestClient
    import app.database as db
    import app.main as m
    from app import security

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "net.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "net.json")
    db.init_db()
    monkeypatch.setattr(m, "SERVER_HOST", host)
    monkeypatch.setattr(m, "ACCESS_PASSWORD", password)
    security._FAILURES.clear()
    security._SESSIONS.clear()
    return TestClient(m.app, follow_redirects=False)


def test_network_mode_requires_password_and_login(tmp_path, monkeypatch):
    c = _client_rede(tmp_path, monkeypatch)
    r = c.get("/")
    assert r.status_code == 303 and r.headers["location"] == "/login"
    assert c.get("/api/status").status_code == 401
    assert "banido-token" not in c.get("/login").text  # o token não vaza antes do login

    assert (
        c.post(
            "/login", content="password=errada", headers={"content-type": "application/x-www-form-urlencoded"}
        ).status_code
        == 401
    )
    ok = c.post(
        "/login", content="password=segredo-forte", headers={"content-type": "application/x-www-form-urlencoded"}
    )
    assert ok.status_code == 303
    set_cookie = ok.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=strict" in set_cookie

    import app.main as m

    assert c.get("/").status_code == 200  # cookie guardado pelo cliente
    assert c.get("/api/status").status_code == 403
    assert c.get("/api/status", headers={"X-Banido-Token": m.API_AUTH_TOKEN}).status_code == 200


def test_network_mode_without_password_blocks_everything(tmp_path, monkeypatch):
    c = _client_rede(tmp_path, monkeypatch, password="")
    assert c.get("/").status_code == 403
    assert c.get("/login").status_code == 403
    assert c.get("/api/status").status_code == 403


def test_login_rate_limit(tmp_path, monkeypatch):
    c = _client_rede(tmp_path, monkeypatch)
    h = {"content-type": "application/x-www-form-urlencoded"}
    for _ in range(5):
        assert c.post("/login", content="password=x", headers=h).status_code == 401
    assert c.post("/login", content="password=segredo-forte", headers=h).status_code == 429


def test_login_page_notice_contrast_and_semantic_colors(tmp_path, monkeypatch):
    from pathlib import Path
    from app.security import login_page_html

    html_doc = login_page_html()
    assert ".login-notice{" in html_doc
    assert "color:#a0a6ae" in html_doc
    assert '<p class="login-notice">' in html_doc
    assert "#777" not in html_doc
    assert "/static/" not in html_doc

    c = _client_rede(tmp_path, monkeypatch)
    r_static = c.get("/static/style.css")
    assert r_static.status_code == 303 and r_static.headers["location"] == "/login"

    root = Path(__file__).resolve().parent.parent
    for rel in (
        "app/security.py",
        "app/static/backup.js",
        "app/static/js/status.js",
        "app/static/js/videos.js",
    ):
        text = (root / rel).read_text(encoding="utf-8")
        for forbidden in ("#f87171", "#34d399", "#777"):
            assert forbidden not in text, f"{forbidden} encontrado em {rel}"


def test_local_mode_unchanged_and_preview_gets_need_token(tmp_path, monkeypatch):
    c = _client_rede(tmp_path, monkeypatch, host="127.0.0.1", password="")
    assert c.get("/").status_code == 200  # uso local não pede senha
    assert c.get("/api/audio/preview/1").status_code == 403
    assert c.get("/api/speakers/preview/1/Voz_1").status_code == 403


def test_prune_directory_removes_oldest(tmp_path):
    from app.security import prune_directory

    for i in range(6):
        f = tmp_path / f"p{i}.wav"
        f.write_bytes(b"x" * 1000)
        os.utime(f, (1000 + i, 1000 + i))
    removed = prune_directory(tmp_path, max_bytes=3000, keep_newest=2)
    left = sorted(p.name for p in tmp_path.iterdir())
    assert removed == 3 and left == ["p3.wav", "p4.wav", "p5.wav"]


def test_model_catalog_disk_cache_preserves_other_provider(tmp_path, monkeypatch):
    mc = _catalog_isolado(tmp_path, monkeypatch)
    monkeypatch.setattr(
        mc,
        "_http_get_json",
        lambda u, h: (
            {"models": [{"name": "models/gemini-2.5-flash", "supportedGenerationMethods": ["generateContent"]}]}
            if "googleapis" in u
            else {"data": [{"id": "z-ai/glm-5.3-flash"}]}
        ),
    )
    mc.list_models("gemini", "k-google")
    # Simula reinício do processo (memória limpa, mas disco ainda tem google)
    mc._CACHE.clear()
    mc.list_models("nvidia", "k-nvidia")
    disk = mc._read_disk_cache()
    assert "google" in disk and "nvidia" in disk


def test_network_mode_logout_clears_session(tmp_path, monkeypatch):
    import app.main as m

    c = _client_rede(tmp_path, monkeypatch)
    ok = c.post(
        "/login", content="password=segredo-forte", headers={"content-type": "application/x-www-form-urlencoded"}
    )
    assert ok.status_code == 303
    assert c.get("/").status_code == 200

    # GET /logout não é aceito (405) e não limpa a sessão
    r_get = c.get("/logout")
    assert r_get.status_code == 405
    assert "banido_session=" not in r_get.headers.get("set-cookie", "")
    assert c.get("/").status_code == 200

    # POST /logout sem X-Banido-Token é bloqueado (403) e não limpa a sessão
    r_no_tok = c.post("/logout")
    assert r_no_tok.status_code == 403
    assert "banido_session=" not in r_no_tok.headers.get("set-cookie", "")
    assert c.get("/").status_code == 200

    # POST /logout com X-Banido-Token limpa a sessão e redireciona para /login
    out = c.post("/logout", headers={"X-Banido-Token": m.API_AUTH_TOKEN})
    assert out.status_code == 303 and out.headers["location"] == "/login"
    assert c.get("/").status_code == 303


def test_api_gets_and_logout_csrf_protection(tmp_path, monkeypatch):
    import app.main as m
    import app.routers.videos as videos_router
    import app.ai.validator as ai_validator
    import app.ai.ollama as ai_ollama

    c = _client_rede(tmp_path, monkeypatch, host="127.0.0.1", password="")

    side_effects = []
    monkeypatch.setattr(videos_router, "sync_obs_videos", lambda *a, **k: side_effects.append("sync_obs_videos"))
    monkeypatch.setattr(
        videos_router, "inspect_mkv_audio_norm", lambda *a, **k: side_effects.append("inspect_mkv_audio_norm") or {}
    )
    monkeypatch.setattr(
        ai_validator, "probe_video_format", lambda *a, **k: side_effects.append("probe_video_format") or {}
    )
    monkeypatch.setattr(
        ai_ollama,
        "ollama_status",
        lambda *a, **k: side_effects.append("ollama_status") or {"running": False, "models": []},
    )

    for path in (
        "/api/status",
        "/api/videos?sync=1",
        "/api/video/1",
        "/api/validate-metadata/1",
        "/api/ollama/status",
        "/api/logs/job/1",
        "/api/logs/video/1",
    ):
        assert c.get(path).status_code == 403, f"Esperado 403 sem token em GET {path}"

    assert side_effects == []

    r_logout = c.get("/logout")
    assert r_logout.status_code == 405
    assert "banido_session=" not in r_logout.headers.get("set-cookie", "")

    # Com token válido, as rotas de API respondem normalmente
    headers = {"X-Banido-Token": m.API_AUTH_TOKEN}
    assert c.get("/api/status", headers=headers).status_code == 200
    assert c.get("/api/videos?sync=0", headers=headers).status_code == 200
    assert c.get("/api/logs/video/1", headers=headers).status_code == 200
    assert c.get("/api/ollama/status", headers=headers).status_code == 200
    assert side_effects == ["ollama_status"]


def test_network_mode_distinct_tokens_and_server_side_revocation(tmp_path, monkeypatch):
    from app import security

    c1 = _client_rede(tmp_path, monkeypatch)
    from fastapi.testclient import TestClient
    import app.main as m

    c2 = TestClient(m.app, follow_redirects=False)
    form = {"content-type": "application/x-www-form-urlencoded"}
    tok_hdr = {"X-Banido-Token": m.API_AUTH_TOKEN}

    r1 = c1.post("/login", content="password=segredo-forte", headers=form)
    r2 = c2.post("/login", content="password=segredo-forte", headers=form)
    assert r1.status_code == 303 and r2.status_code == 303
    tok1 = r1.cookies.get(security.SESSION_COOKIE)
    tok2 = r2.cookies.get(security.SESSION_COOKIE)
    assert tok1 and tok2 and tok1 != tok2

    # Logout da sessão 1 revoga o token no servidor; reenviar tok1 falha com 401
    out = c1.post("/logout", headers={**tok_hdr, "Cookie": f"{security.SESSION_COOKIE}={tok1}"})
    assert out.status_code == 303 and out.headers["location"] == "/login"
    replay = c1.get("/api/status", headers={**tok_hdr, "Cookie": f"{security.SESSION_COOKIE}={tok1}"})
    assert replay.status_code == 401

    # Sessão 2 permanece válida
    assert c2.get("/api/status", headers={**tok_hdr, "Cookie": f"{security.SESSION_COOKIE}={tok2}"}).status_code == 200

    # Logout sem cookie ou com cookie desconhecido continua redirecionando para /login
    assert c1.post("/logout", headers=tok_hdr).status_code == 303
    assert (
        c1.post("/logout", headers={**tok_hdr, "Cookie": f"{security.SESSION_COOKIE}=desconhecido"}).status_code == 303
    )


def test_network_mode_session_expiry_and_cap(tmp_path, monkeypatch):
    from app import security
    import app.main as m

    c = _client_rede(tmp_path, monkeypatch)

    t0 = 1_000_000.0
    tok = security.make_session_value(now=t0)
    assert security.is_valid_session(tok, now=t0 + security.SESSION_MAX_AGE_SEC - 1) is True
    assert security.is_valid_session(tok, now=t0 + security.SESSION_MAX_AGE_SEC) is False
    assert tok not in security._SESSIONS

    # Sessão expirada também é rejeitada com 401 na rota protegida
    expired_tok = security.make_session_value(now=1.0)
    assert (
        c.get(
            "/api/status",
            headers={"X-Banido-Token": m.API_AUTH_TOKEN, "Cookie": f"{security.SESSION_COOKIE}={expired_tok}"},
        ).status_code
        == 401
    )

    # Limite máximo de sessões descarta as mais antigas
    monkeypatch.setattr(security, "SESSION_MAX_ACTIVE", 3)
    security._SESSIONS.clear()
    tokens = [security.make_session_value(now=t0 + i) for i in range(5)]
    assert security.is_valid_session(tokens[0], now=t0 + 5) is False
    assert security.is_valid_session(tokens[1], now=t0 + 5) is False
    assert all(security.is_valid_session(t, now=t0 + 5) for t in tokens[2:])


def test_separate_tracks_preserve_short_simultaneous_reactions():
    from app.transcription.audio_tracks import merge_track_segments

    host = [{"start": 10.0, "end": 11.2, "text": "Boa!", "speaker": "Host"}]
    disc = [{"start": 10.1, "end": 11.3, "text": "Boa!", "speaker": "Discord"}]
    merged = merge_track_segments(host, disc)
    assert len(merged) == 2
    assert {s["speaker"] for s in merged} == {"Host", "Discord"}


def test_whisper_hallucination_preserves_high_confidence_laughter():
    from app.transcription.hallucination import _is_whisper_hallucination as h

    assert not h("kkkkk corre corre", 1.8, no_speech_prob=0.05, avg_logprob=-0.2, compression_ratio=2.6)
    assert h("kkkkk corre corre", 1.8, no_speech_prob=0.5, avg_logprob=-0.8, compression_ratio=2.6)


def test_transcribe_block_respects_separate_tracks_override_and_callback():
    import numpy as np
    from app.transcription.pipeline import _transcribe_block

    mic = np.full(160000, 1.0, dtype=np.float32)
    disc = np.full(160000, 2.0, dtype=np.float32)
    model_single = _FakeWhisper({2.0: [_fake_seg(1.0, 2.5, "fala mix")]})
    segs = _transcribe_block(model_single, disc, mic, disc, 0.0, _dyn(True), "", separate_tracks=False)
    assert model_single.calls == 1 and len(segs) == 1

    labels = []
    model_dual = _FakeWhisper(
        {
            1.0: [_fake_seg(1.0, 2.5, "fala host")],
            2.0: [_fake_seg(2.0, 3.5, "fala discord")],
        }
    )
    segs2 = _transcribe_block(
        model_dual,
        disc,
        mic,
        disc,
        0.0,
        _dyn(True),
        "",
        separate_tracks=True,
        track_status_cb=labels.append,
    )
    assert model_dual.calls == 2 and len(segs2) == 2
    assert len(labels) == 2


def test_export_lossless_highlight_exact_cut_uses_reencode_and_accurate_seek(tmp_path, monkeypatch):
    import app.lossless_media as lm

    captured = []
    monkeypatch.setattr(lm, "CLIPS_DIR", tmp_path / "cortes")
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda p: {"audio_streams": 3, "is_normalized": True})
    monkeypatch.setattr(lm.subprocess, "run", lambda cmd, **kw: captured.append(cmd))

    res = lm.export_lossless_highlight(
        tmp_path / "2026-11-20 20-00-00.mkv",
        100.0,
        115.0,
        "Jogada Insana",
        boost_discord=True,
        keep_all_tracks=False,
        exact_cut=True,
    )
    assert res["success"] is True and res["exact_cut"] is True
    cmd = captured[0]
    assert "-c:v" in cmd and "libx264" in cmd
    assert cmd.count("-ss") == 2  # seek rápido + seek preciso após -i


def test_original_mix_backup_detection_and_finalize(tmp_path, monkeypatch):
    import json
    from types import SimpleNamespace
    import app.lossless_media as lm

    fake_probe = {
        "format": {"duration": "120.0", "tags": {"BANIDO_AUDIO_NORM": lm.YOUTUBE_AUDIO_NORM_TAG}},
        "streams": [
            {"codec_type": "video"},
            {"codec_type": "audio", "tags": {"title": "Track1 (YouTube Gold)"}},
            {"codec_type": "audio", "tags": {"title": "Track2 (Mic)"}},
            {"codec_type": "audio", "tags": {"title": "Track3 (Discord)"}},
            {"codec_type": "audio", "tags": {"title": "Track1 (Original Mix Backup)", "BANIDO_ORIGINAL_MIX": "1"}},
        ],
    }
    monkeypatch.setattr(
        lm.subprocess,
        "run",
        lambda *a, **kw: SimpleNamespace(returncode=0, stdout=json.dumps(fake_probe), stderr=""),
    )
    info = lm.inspect_mkv_audio_norm(tmp_path / "video.mkv")
    assert info["is_normalized"] is True
    assert info["has_original_backup"] is True
    assert info["original_backup_index"] == 3

    orig = tmp_path / "orig.mkv"
    temp = tmp_path / ".orig.audio_norm_tmp.mkv"
    orig.write_bytes(b"x" * 1000)
    temp.write_bytes(b"y" * 1050)
    res = lm.finalize_normalized_mkv(
        mkv_path=orig,
        temp_mkv=temp,
        orig_info={"audio_streams": 3, "video_streams": 1, "duration": 120.0, "has_original_backup": False},
    )
    assert res["success"] is True
    assert res["audio_streams"] == 4
    assert res["has_original_backup"] is True


def test_finalize_normalized_mkv_rejeita_temp_truncado_ou_duracao_divergente(tmp_path, monkeypatch):
    import app.lossless_media as lm

    orig_info = {"audio_streams": 3, "video_streams": 1, "duration": 120.0, "has_original_backup": False}

    # 1) Temporário truncado (< 90% do tamanho original) deve ser rejeitado e removido
    orig = tmp_path / "orig.mkv"
    temp_trunc = tmp_path / ".orig.audio_norm_tmp.mkv"
    orig.write_bytes(b"x" * 1000)
    temp_trunc.write_bytes(b"y" * 500)

    res_trunc = lm.finalize_normalized_mkv(mkv_path=orig, temp_mkv=temp_trunc, orig_info=orig_info)
    assert res_trunc["success"] is False
    assert "90%" in res_trunc["error"]
    assert orig.read_bytes() == b"x" * 1000
    assert not temp_trunc.exists()

    # 2) Temporário com duração divergente deve ser rejeitado e removido
    temp_dur = tmp_path / ".orig.audio_norm_tmp.mkv"
    temp_dur.write_bytes(b"y" * 1050)
    monkeypatch.setattr(
        lm,
        "inspect_mkv_audio_norm",
        lambda p: {"audio_streams": 4, "video_streams": 1, "duration": 30.0, "has_original_backup": True},
    )

    res_dur = lm.finalize_normalized_mkv(mkv_path=orig, temp_mkv=temp_dur, orig_info=orig_info)
    assert res_dur["success"] is False
    assert "Duração divergiu" in res_dur["error"]
    assert orig.read_bytes() == b"x" * 1000
    assert not temp_dur.exists()


def test_remove_original_mix_backup_stream_copy(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    import app.lossless_media as lm

    mkv = tmp_path / "sessao.mkv"
    mkv.write_bytes(b"a" * 2_000_000)

    calls = []
    inspect_seq = iter(
        [
            {
                "audio_streams": 4,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": True,
                "has_original_backup": True,
                "original_backup_index": 3,
            },
            {
                "audio_streams": 3,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": True,
                "has_original_backup": False,
                "original_backup_index": None,
            },
        ]
    )
    monkeypatch.setattr(lm, "inspect_mkv_audio_norm", lambda p: next(inspect_seq))

    def fake_run(cmd, **kw):
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"b" * 1_500_000)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(lm.subprocess, "run", fake_run)
    res = lm.remove_original_mix_backup(mkv)
    assert res["success"] is True and res["skipped"] is False
    assert res["audio_streams"] == 3
    assert res["freed_mb"] > 0.4
    assert "-0:a:3" in calls[0] and "-c" in calls[0] and "copy" in calls[0]
