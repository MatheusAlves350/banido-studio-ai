"""Garante que os submódulos do banco de vozes importam isoladamente e preservam regras de refinamento."""

import subprocess
import sys

import numpy as np
import pytest

MODULOS_BANCO_VOZES = [
    "app.voice_bank",
    "app.voice_bank_clustering",
    "app.voice_bank_samples",
    "app.voice_bank_cleanup",
    "app.voice_bank_refinement",
]


@pytest.mark.parametrize("modulo", MODULOS_BANCO_VOZES)
def test_cada_modulo_importa_sozinho(modulo):
    r = subprocess.run([sys.executable, "-c", f"import {modulo}"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr


def test_regras_de_margem_e_janelas_ruidosas():
    from app.voice_bank_refinement import (
        _build_noisy_windows,
        _margin_ok_2dp,
        _overlaps_noisy_window,
        _sim_2dp,
    )

    assert _sim_2dp(0.451) == 0.45
    assert _margin_ok_2dp(0.451, 0.394, 0.06) is True
    assert _margin_ok_2dp(0.451, 0.404, 0.06) is False

    janelas = _build_noisy_windows(
        [
            {"start": 10.0, "soundpad": True},
            {"start": 25.0, "is_chaos": True},
            {"start": 40.0, "soundpad": False, "is_chaos": False},
        ]
    )
    assert janelas == {2, 5}
    assert _overlaps_noisy_window({"start": 9.5, "end": 10.2}, janelas) is True
    assert _overlaps_noisy_window({"start": 30.0, "end": 34.0}, janelas) is False


def _unit_vec(dim: int, seed_vals: dict[int, float]) -> np.ndarray:
    vec = np.zeros(dim, dtype=np.float32)
    for k, val in seed_vals.items():
        vec[k] = val
    return (vec / np.linalg.norm(vec)).astype(np.float32)


def test_select_stable_pairs_preserva_exato_ate_teto(capsys):
    from app.voice_bank_refinement import MAX_CLUSTERING_STABLE_SEGMENTS, _select_stable_pairs

    assert MAX_CLUSTERING_STABLE_SEGMENTS == 500
    n = 25
    segments = [
        {"start": float(i * 4), "end": float(i * 4 + 2.5), "text": f"fala {i}", "speaker": "Discord"} for i in range(n)
    ]
    unmatched = list(range(n))
    embs = {i: _unit_vec(16, {0: 1.0}) for i in unmatched}
    min_sub = {i: 0.85 for i in unmatched}

    exact = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=n)
    assert [idx for idx, _ in exact] == unmatched
    assert "Subamostragem estratificada" not in capsys.readouterr().out


def test_select_stable_pairs_subamostra_deterministica_com_cobertura_temporal_e_log(capsys):
    from app.voice_bank_refinement import _select_stable_pairs

    n = 120
    segments = [
        {"start": float(i * 10), "end": float(i * 10 + (2.0 + (i % 4))), "text": f"fala {i}", "speaker": "Discord"}
        for i in range(n)
    ]
    unmatched = list(range(n))
    embs = {i: _unit_vec(16, {i % 4: 1.0}) for i in unmatched}
    min_sub = {i: 0.5 + 0.1 * (i % 5) for i in unmatched}

    first = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=20)
    out = capsys.readouterr().out
    second = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=20)

    assert len(first) == 20
    assert [idx for idx, _ in first] == [idx for idx, _ in second]
    # Ordem original preservada e cobertura do início ao fim da linha do tempo
    idxs = [idx for idx, _ in first]
    assert idxs == sorted(idxs)
    assert idxs[0] < 10
    assert idxs[-1] >= n - 10
    assert "[VOZES] Subamostragem estratificada: 20 de 120" in out


def test_select_stable_pairs_desempate_deterministico_e_mesmo_timestamp():
    from app.voice_bank_refinement import _select_stable_pairs

    segments = [
        {"start": 10.0, "end": 12.0, "text": "a", "speaker": "Discord"},
        {"start": 10.0, "end": 15.0, "text": "b", "speaker": "Discord"},
        {"start": 10.0, "end": 15.0, "text": "c", "speaker": "Discord"},
        {"start": 10.0, "end": 12.0, "text": "d", "speaker": "Discord"},
    ]
    unmatched = [0, 1, 2, 3]
    embs = {i: _unit_vec(8, {0: 1.0}) for i in unmatched}
    min_sub = {0: 0.9, 1: 0.8, 2: 0.8, 3: 0.4}

    picked = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=2)
    # idx 1 e idx 2 empatam em duração (5s) e min_sub_sim (0.8), vencendo os de 2s
    assert [idx for idx, _ in picked] == [1, 2]

    picked_one = _select_stable_pairs(segments, unmatched, embs, min_sub, set(), max_samples=1)
    # Empate entre idx 1 e idx 2 desempata pelo menor idx (1)
    assert [idx for idx, _ in picked_one] == [1]


def test_cluster_4000_segmentos_detecta_locutor_tardio_classifica_todos_e_limita_recursos():
    import time
    import tracemalloc
    from sklearn.cluster import AgglomerativeClustering  # noqa: F401 - aquece import antes da medição

    from app.voice_bank_refinement import _cluster_unmatched_segments

    dim = 192
    rng = np.random.default_rng(42)
    # 3 locutores base ao longo da sessão + 1 locutor tardio nos últimos 5% (200 falas)
    proto_raw = rng.standard_normal((4, dim)).astype(np.float32)
    protos = [v / np.linalg.norm(v) for v in proto_raw]

    def _build_session(total: int):
        local_rng = np.random.default_rng(123)
        late_start = int(total * 0.95)
        segments = []
        embs = {}
        min_sub = {}
        expected_spk = {}
        for i in range(total):
            spk_id = 3 if i >= late_start else (i % 3)
            expected_spk[i] = spk_id
            start_t = float(i * 4.5)
            dur = (
                2.4 if (i % 10 != 0) else 0.7
            )  # inclui falas curtas que não entram no clustering mas devem ser classificadas
            segments.append(
                {
                    "start": start_t,
                    "end": start_t + dur,
                    "text": f"seg {i}",
                    "speaker": "Discord",
                }
            )
            noise = local_rng.normal(0.0, 0.03, size=dim).astype(np.float32)
            v = protos[spk_id] + noise
            embs[i] = (v / np.linalg.norm(v)).astype(np.float32)
            min_sub[i] = 0.85
        return segments, list(range(total)), embs, min_sub, expected_spk, late_start

    # Medição de referência com 500 segmentos
    segs_500, unm_500, embs_500, msub_500, _, _ = _build_session(500)
    tracemalloc.start()
    t0 = time.perf_counter()
    _cluster_unmatched_segments(segs_500, unm_500, set(), embs_500, msub_500, set(), {}, {}, {})
    dt_500 = time.perf_counter() - t0
    _, peak_500 = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # Medição com 4000 segmentos (sessão longa com locutor tardio)
    segs_4k, unm_4k, embs_4k, msub_4k, expected_4k, late_start = _build_session(4000)
    tracemalloc.start()
    t0 = time.perf_counter()
    centroids_4k, _ = _cluster_unmatched_segments(segs_4k, unm_4k, set(), embs_4k, msub_4k, set(), {}, {}, {})
    dt_4k = time.perf_counter() - t0
    _, peak_4k = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    # 1. Todos os 4 locutores (incluindo o locutor tardio) foram descobertos
    assert len(centroids_4k) == 4

    # 2. Todos os 4000 unmatched_indices (inclusive falas curtas < 1.4s) foram classificados corretamente
    tag_by_spk: dict[int, set[str]] = {0: set(), 1: set(), 2: set(), 3: set()}
    for idx in unm_4k:
        spk_tag = segs_4k[idx]["speaker"]
        assert spk_tag.startswith("Voz_"), f"seg {idx} não classificado: {segs_4k[idx]}"
        tag_by_spk[expected_4k[idx]].add(spk_tag)

    for spk_id, tags in tag_by_spk.items():
        assert len(tags) == 1, f"locutor {spk_id} fragmentado em {tags}"
    assert len({next(iter(t)) for t in tag_by_spk.values()}) == 4
    # Locutor tardio (últimos 5%) tem tag própria exclusiva
    late_tag = next(iter(tag_by_spk[3]))
    assert all(segs_4k[i]["speaker"] == late_tag for i in range(late_start, 4000))

    # 3. Tempo e pico de memória no patamar de 500 amostras (sem explosão quadrática)
    peak_4k_mib = peak_4k / (1024 * 1024)
    peak_500_mib = peak_500 / (1024 * 1024)
    assert peak_4k_mib < 15.0, f"pico tracemalloc alto demais: {peak_4k_mib:.2f} MiB (500={peak_500_mib:.2f} MiB)"
    assert dt_4k < max(1.0, dt_500 * 15.0), f"tempo 4k alto demais: {dt_4k:.3f}s (500={dt_500:.3f}s)"


def test_harvest_friend_mkv_usa_faixa_discord_filtro_e_limpa_temporario(tmp_path, monkeypatch):
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(vbs, "get_audio_stream_count_and_duration", lambda p: (3, 120.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())
    monkeypatch.setattr(
        vbs,
        "extract_embedding_for_segment",
        lambda clf, chunk, sr: _unit_vec(16, {0: 1.0}),
    )

    cmds: list[list[str]] = []
    tmp_dirs: list[Path] = []

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        cmds.append(list(cmd))
        out_wav = Path(cmd[-1])
        tmp_dirs.append(out_wav.parent)
        out_wav.write_bytes(b"RIFF-fake-wav")
        return type("Res", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    monkeypatch.setattr(vbs, "run_silent", fake_run_silent)
    monkeypatch.setattr(vbs.sf, "read", lambda path, dtype="float32": (np.ones(32000, dtype=np.float32), 16000))

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"mkv")
    segs = [{"start": 10.0, "end": 13.5, "speaker": "Voz_1", "cluster_tag": "Voz_1", "text": "fala do amigo"}]

    res = vbs.harvest_friend_voice_samples_from_mkv(mkv, segs, "Voz_1", "Kaio", max_samples=2, video_id=7)

    assert res["friend"] == "Kaio"
    assert len(res["samples_saved"]) == 1
    assert res["samples_saved"][0].startswith("amostra_v7_")
    assert (vb.VOICE_BANK_DIR / "Kaio" / res["samples_saved"][0]).is_file()
    assert (vb.VOICE_BANK_DIR / "Kaio" / "embedding.npy").is_file()
    assert (vb.VOICE_BANK_DIR / "Kaio" / "embeddings_bank.npy").is_file()
    assert (vb.VOICE_BANK_DIR / "Kaio" / "profile_meta.json").is_file()

    assert len(cmds) == 1
    cmd = cmds[0]
    assert cmd[cmd.index("-map") + 1] == "0:a:2"
    assert "-af" in cmd
    assert cmd[cmd.index("-af") + 1] == vbs.DISCORD_NORM_FILTER
    assert tmp_dirs[0].name.startswith("banido_harvest_")
    assert not tmp_dirs[0].exists()


def test_harvest_host_mkv_usa_faixa_host_sem_filtro_e_limpa_temporario(tmp_path, monkeypatch):
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(vbs, "get_audio_stream_count_and_duration", lambda p: (2, 90.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())
    monkeypatch.setattr(
        vbs,
        "extract_embedding_for_segment",
        lambda clf, chunk, sr: _unit_vec(16, {1: 1.0}),
    )

    cmds: list[list[str]] = []
    tmp_dirs: list[Path] = []

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        cmds.append(list(cmd))
        out_wav = Path(cmd[-1])
        tmp_dirs.append(out_wav.parent)
        out_wav.write_bytes(b"RIFF-fake-host-wav")
        return type("Res", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    monkeypatch.setattr(vbs, "run_silent", fake_run_silent)
    monkeypatch.setattr(vbs.sf, "read", lambda path, dtype="float32": (np.ones(32000, dtype=np.float32), 16000))

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"mkv")
    segs = [{"start": 5.0, "end": 8.5, "speaker": vbs.HOST_SPEAKER_NAME, "text": "fala do host"}]

    res = vbs.harvest_host_voice_samples_from_mkv(mkv, segs, max_samples=2)

    assert res["friend"] == vbs.HOST_SPEAKER_NAME
    assert len(res["samples_saved"]) == 1
    assert (vb.VOICE_BANK_DIR / res["friend"] / res["samples_saved"][0]).is_file()
    assert (vb.VOICE_BANK_DIR / res["friend"] / "embedding.npy").is_file()

    assert len(cmds) == 1
    cmd = cmds[0]
    assert cmd[cmd.index("-map") + 1] == "0:a:1"
    assert "-af" not in cmd
    assert tmp_dirs[0].name.startswith("banido_harvest_host_")
    assert not tmp_dirs[0].exists()


@pytest.mark.parametrize(
    ("mode", "stream_count", "expected_map"),
    [
        ("friend", 2, "0:a:0"),
        ("host", 1, "0:a:0"),
    ],
)
def test_harvest_mkv_fallback_de_stream_para_0_a_0(tmp_path, monkeypatch, mode, stream_count, expected_map):
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(vbs, "get_audio_stream_count_and_duration", lambda p: (stream_count, 60.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())
    monkeypatch.setattr(vbs, "extract_embedding_for_segment", lambda clf, chunk, sr: _unit_vec(16, {0: 1.0}))

    captured_maps: list[str] = []

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        captured_maps.append(cmd[cmd.index("-map") + 1])
        Path(cmd[-1]).write_bytes(b"RIFF")
        return type("Res", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    monkeypatch.setattr(vbs, "run_silent", fake_run_silent)
    monkeypatch.setattr(vbs.sf, "read", lambda path, dtype="float32": (np.ones(24000, dtype=np.float32), 16000))

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"mkv")
    if mode == "friend":
        segs = [{"start": 1.0, "end": 4.0, "speaker": "Voz_1", "text": "fala"}]
        res = vbs.harvest_friend_voice_samples_from_mkv(mkv, segs, "Voz_1", "Kaio", max_samples=1)
    else:
        segs = [{"start": 1.0, "end": 4.0, "speaker": vbs.HOST_SPEAKER_NAME, "text": "fala"}]
        res = vbs.harvest_host_voice_samples_from_mkv(mkv, segs, max_samples=1)

    assert captured_maps == [expected_map]
    assert len(res["samples_saved"]) == 1


def test_harvest_mkv_pula_clipes_curtos_e_falhas_ffmpeg(tmp_path, monkeypatch):
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(vbs, "get_audio_stream_count_and_duration", lambda p: (3, 120.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    emb_calls = []
    monkeypatch.setattr(
        vbs,
        "extract_embedding_for_segment",
        lambda clf, chunk, sr: emb_calls.append(len(chunk)) or _unit_vec(16, {2: 1.0}),
    )

    call_idx = {"n": 0}

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        idx = call_idx["n"]
        call_idx["n"] += 1
        if idx == 0:
            # Simula falha do ffmpeg
            return type("Res", (), {"returncode": 1, "stdout": b"", "stderr": b"err"})()
        Path(cmd[-1]).write_bytes(b"RIFF")
        return type("Res", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    read_idx = {"n": 0}

    def fake_sf_read(path, dtype="float32"):
        idx = read_idx["n"]
        read_idx["n"] += 1
        if idx == 0:
            # Clipe curto (< 1.0s)
            return np.ones(8000, dtype=np.float32), 16000
        # Clipe válido (2.0s)
        return np.ones(32000, dtype=np.float32), 16000

    monkeypatch.setattr(vbs, "run_silent", fake_run_silent)
    monkeypatch.setattr(vbs.sf, "read", fake_sf_read)

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"mkv")
    segs = [
        {"start": 1.0, "end": 5.0, "speaker": "Voz_1", "text": "a"},
        {"start": 10.0, "end": 14.0, "speaker": "Voz_1", "text": "b"},
        {"start": 20.0, "end": 24.0, "speaker": "Voz_1", "text": "c"},
    ]

    res = vbs.harvest_friend_voice_samples_from_mkv(mkv, segs, "Voz_1", "Kaio", max_samples=3)
    assert len(res["samples_saved"]) == 1
    assert emb_calls == [32000]


def test_harvest_mkv_nome_vazio_e_sem_segmentos_retornam_antecipadamente(tmp_path, monkeypatch):
    from app import voice_bank as vb
    from app import voice_bank_samples as vbs

    bank_dir = tmp_path / "vozes"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)

    def _boom(*args, **kwargs):
        raise AssertionError("Não deve consultar stream nem classificador quando retorna antecipadamente")

    monkeypatch.setattr(vbs, "get_audio_stream_count_and_duration", _boom)
    monkeypatch.setattr(vb, "get_classifier", _boom)

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"mkv")

    res_empty = vbs.harvest_friend_voice_samples_from_mkv(mkv, [], "Voz_1", "   ")
    assert res_empty == {"friend": "", "samples_saved": [], "profile_path": ""}
    assert not bank_dir.exists()

    res_no_seg_friend = vbs.harvest_friend_voice_samples_from_mkv(mkv, [], "Voz_1", "Kaio")
    assert res_no_seg_friend["friend"] == "Kaio"
    assert res_no_seg_friend["samples_saved"] == []
    assert (bank_dir / "Kaio").is_dir()

    res_no_seg_host = vbs.harvest_host_voice_samples_from_mkv(mkv, [])
    assert res_no_seg_host["friend"] == vbs.HOST_SPEAKER_NAME
    assert res_no_seg_host["samples_saved"] == []
    assert (bank_dir / vbs.HOST_SPEAKER_NAME).is_dir()


def test_harvest_mkv_limpa_temporario_mesmo_quando_leitura_lanca_excecao(tmp_path, monkeypatch):
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes")
    monkeypatch.setattr(vbs, "get_audio_stream_count_and_duration", lambda p: (2, 60.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    created_tmp_dirs: list[Path] = []

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        out_wav = Path(cmd[-1])
        created_tmp_dirs.append(out_wav.parent)
        out_wav.write_bytes(b"RIFF")
        return type("Res", (), {"returncode": 0, "stdout": b"", "stderr": b""})()

    def fake_sf_read(path, dtype="float32"):
        raise RuntimeError("falha simulada na leitura do wav")

    monkeypatch.setattr(vbs, "run_silent", fake_run_silent)
    monkeypatch.setattr(vbs.sf, "read", fake_sf_read)

    mkv = tmp_path / "gravacao.mkv"
    mkv.write_bytes(b"mkv")
    segs = [{"start": 2.0, "end": 6.0, "speaker": vbs.HOST_SPEAKER_NAME, "text": "fala do host"}]

    with pytest.raises(RuntimeError, match="falha simulada"):
        vbs.harvest_host_voice_samples_from_mkv(mkv, segs, max_samples=1)

    assert len(created_tmp_dirs) == 1
    assert not created_tmp_dirs[0].exists()


# ------------------------------------------------------------------ Retry Windows, rollback e HTTP 409


def _make_win_lock_error(winerror: int, msg: str = "arquivo em uso") -> PermissionError:
    import errno

    err = PermissionError(errno.EACCES, msg)
    err.winerror = winerror  # type: ignore[attr-defined]
    return err


@pytest.mark.parametrize("winerror", [5, 32])
def test_merge_voice_profiles_retenta_em_bloqueio_transitorio(tmp_path, monkeypatch, winerror):
    import os
    import shutil

    from app import voice_bank as vb
    from app import win_fs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    src_dir = tmp_path / "Joao"
    dst_dir = tmp_path / "Pedro"
    src_dir.mkdir()
    dst_dir.mkdir()
    (src_dir / "a.wav").write_bytes(b"wav_a")
    (src_dir / "b.wav").write_bytes(b"wav_b")
    (dst_dir / "a.wav").write_bytes(b"wav_dst")

    real_rename = os.rename
    real_rmtree = shutil.rmtree
    rename_calls = {"n": 0}
    rmtree_calls = {"n": 0}

    def flaky_rename(a, b):
        rename_calls["n"] += 1
        if rename_calls["n"] == 1:
            raise _make_win_lock_error(winerror)
        return real_rename(a, b)

    def flaky_rmtree(p):
        rmtree_calls["n"] += 1
        if rmtree_calls["n"] == 1:
            raise _make_win_lock_error(winerror)
        return real_rmtree(p)

    monkeypatch.setattr(win_fs.os, "rename", flaky_rename)
    monkeypatch.setattr(win_fs.shutil, "rmtree", flaky_rmtree)

    res = vb.merge_voice_profiles("Joao", "Pedro")
    assert res["source_name"] == "Joao"
    assert res["target_name"] == "Pedro"
    assert res["moved_count"] == 2
    assert not src_dir.exists()
    assert sorted(p.name for p in dst_dir.glob("*.wav")) == ["a.wav", "a_merged_1.wav", "b.wav"]
    assert rename_calls["n"] >= 4  # 1 falha + 1 staging + 2 wavs
    assert rmtree_calls["n"] == 2


@pytest.mark.parametrize("winerror", [5, 32])
def test_merge_voice_profiles_faz_rollback_quando_falha_no_meio_do_loop(tmp_path, monkeypatch, winerror):
    from pathlib import Path

    from app import voice_bank as vb
    from app import win_fs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    src_dir = tmp_path / "Origem"
    dst_dir = tmp_path / "Destino"
    src_dir.mkdir()
    dst_dir.mkdir()
    (src_dir / "01.wav").write_bytes(b"wav1")
    (src_dir / "02.wav").write_bytes(b"wav2")
    (dst_dir / "existente.wav").write_bytes(b"dst0")

    real_safe_rename = win_fs.safe_rename_windows

    def fail_on_second_wav(src, dst, **kwargs):
        if Path(src).name == "02.wav":
            raise _make_win_lock_error(winerror, "02.wav em uso")
        return real_safe_rename(src, dst, **kwargs)

    monkeypatch.setattr(vb, "safe_rename_windows", fail_on_second_wav)

    with pytest.raises(PermissionError):
        vb.merge_voice_profiles("Origem", "Destino")

    assert src_dir.is_dir()
    assert sorted(p.name for p in src_dir.glob("*.wav")) == ["01.wav", "02.wav"]
    assert sorted(p.name for p in dst_dir.glob("*.wav")) == ["existente.wav"]
    assert not list(tmp_path.glob(".merge_tmp_*"))


def test_merge_voice_profiles_faz_rollback_quando_rmtree_final_bloqueia(tmp_path, monkeypatch):
    from app import voice_bank as vb
    from app import win_fs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    src_dir = tmp_path / "Origem"
    dst_dir = tmp_path / "Destino"
    src_dir.mkdir()
    dst_dir.mkdir()
    (src_dir / "01.wav").write_bytes(b"wav1")
    (src_dir / "profile_meta.json").write_text("{}", encoding="utf-8")

    def always_locked_rmtree(path, **kwargs):
        raise _make_win_lock_error(32, "pasta bloqueada no rmtree")

    monkeypatch.setattr(vb, "safe_rmtree_windows", always_locked_rmtree)

    with pytest.raises(PermissionError):
        vb.merge_voice_profiles("Origem", "Destino")

    assert src_dir.is_dir()
    assert sorted(p.name for p in src_dir.glob("*.wav")) == ["01.wav"]
    assert (src_dir / "profile_meta.json").is_file()
    assert list(dst_dir.glob("*.wav")) == []


def test_merge_voice_profiles_propaga_erro_original_mesmo_se_rollback_falhar(tmp_path, monkeypatch, capsys):
    from pathlib import Path

    from app import voice_bank as vb
    from app import win_fs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    src_dir = tmp_path / "Origem"
    dst_dir = tmp_path / "Destino"
    src_dir.mkdir()
    dst_dir.mkdir()
    (src_dir / "01.wav").write_bytes(b"wav1")
    (src_dir / "02.wav").write_bytes(b"wav2")

    real_safe_rename = win_fs.safe_rename_windows

    def flaky_rename_and_rollback(src, dst, **kwargs):
        src_p = Path(src)
        if src_p.name == "02.wav":
            raise _make_win_lock_error(32, "erro original 02.wav")
        if src_p.parent == dst_dir and src_p.name == "01.wav":
            raise _make_win_lock_error(5, "erro no rollback 01.wav")
        return real_safe_rename(src, dst, **kwargs)

    monkeypatch.setattr(vb, "safe_rename_windows", flaky_rename_and_rollback)

    with pytest.raises(PermissionError, match="erro original 02.wav"):
        vb.merge_voice_profiles("Origem", "Destino")

    out = capsys.readouterr().out
    assert "Aviso no rollback da mesclagem" in out


@pytest.mark.parametrize("winerror", [5, 32])
def test_delete_voice_profile_retenta_e_propaga_em_bloqueio(tmp_path, monkeypatch, winerror):
    import shutil

    from app import voice_bank as vb
    from app import win_fs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    # Caso 1: bloqueio transitório -> retenta e conclui
    target_ok = tmp_path / "AmigoOk"
    target_ok.mkdir()
    (target_ok / "a.wav").write_bytes(b"wav")

    real_rmtree = shutil.rmtree
    calls = {"n": 0}

    def flaky_rmtree(p):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _make_win_lock_error(winerror)
        return real_rmtree(p)

    monkeypatch.setattr(win_fs.shutil, "rmtree", flaky_rmtree)

    res = vb.delete_voice_profile("AmigoOk")
    assert res == {"friend": "AmigoOk", "deleted_wavs": 1}
    assert not target_ok.exists()
    assert calls["n"] == 3

    # Caso 2: bloqueio persistente -> propaga PermissionError
    target_locked = tmp_path / "AmigoPreso"
    target_locked.mkdir()
    (target_locked / "a.wav").write_bytes(b"wav")
    monkeypatch.setattr(
        win_fs.shutil,
        "rmtree",
        lambda _p: (_ for _ in ()).throw(_make_win_lock_error(winerror)),
    )
    with pytest.raises(PermissionError):
        vb.delete_voice_profile("AmigoPreso")
    assert target_locked.exists()


def test_voice_bank_cleanup_usa_safe_unlink_windows(tmp_path, monkeypatch):
    import os

    from app import voice_bank as vb
    from app import voice_bank_cleanup as vbc
    from app import win_fs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    monkeypatch.setattr(win_fs.time, "sleep", lambda _s: None)

    friend_dir = tmp_path / "Lucas"
    friend_dir.mkdir()
    bad_wav = friend_dir / "corrompido.wav"
    bad_wav.write_bytes(b"nao-e-wav")
    other_wav = friend_dir / "outra.wav"
    other_wav.write_bytes(b"nao-e-wav-2")

    real_unlink = os.unlink
    calls = {"n": 0}

    def flaky_unlink(p):
        calls["n"] += 1
        if calls["n"] in (1, 3):
            raise _make_win_lock_error(32)
        return real_unlink(p)

    monkeypatch.setattr(win_fs.os, "unlink", flaky_unlink)

    res_cleanup = vbc.execute_voice_bank_cleanup("Lucas", filenames=["corrompido.wav"])
    assert res_cleanup["deleted_files"] == ["corrompido.wav"]
    assert not bad_wav.exists()

    res_del = vbc.delete_voice_bank_samples("Lucas", filenames=["outra.wav"])
    assert res_del["deleted_files"] == ["outra.wav"]
    assert not other_wav.exists()
    assert calls["n"] == 4


@pytest.mark.parametrize("winerror", [5, 32])
def test_rotas_banco_de_vozes_retornam_409_em_bloqueio_windows(tmp_path, monkeypatch, winerror):
    from fastapi.testclient import TestClient

    from app import main as m
    from app import voice_bank as vb
    from app.routers import voices as voices_router

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    (tmp_path / "Joao").mkdir()
    (tmp_path / "Pedro").mkdir()

    def _raise_lock(*_args, **_kwargs):
        raise _make_win_lock_error(winerror, f"WinError {winerror}")

    monkeypatch.setattr(voices_router, "execute_voice_bank_cleanup", _raise_lock)
    monkeypatch.setattr(voices_router, "delete_voice_bank_samples", _raise_lock)
    monkeypatch.setattr(voices_router, "rename_voice_profile", _raise_lock)
    monkeypatch.setattr(voices_router, "merge_voice_profiles", _raise_lock)
    monkeypatch.setattr(voices_router, "delete_voice_profile", _raise_lock)

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN})

    responses = [
        client.post("/api/speakers/cleanup", json={"friend_name": "Joao", "filenames": ["a.wav"]}),
        client.post("/api/speakers/bank/delete-samples", json={"friend_name": "Joao", "filenames": ["a.wav"]}),
        client.post("/api/speakers/profiles/rename", json={"old_name": "Joao", "new_name": "Joao2"}),
        client.post("/api/speakers/profiles/merge", json={"source_name": "Joao", "target_name": "Pedro"}),
        client.delete("/api/speakers/profiles/Joao"),
    ]

    for resp in responses:
        assert resp.status_code == 409, f"Esperado 409, veio {resp.status_code}: {resp.text}"
        detail = resp.json()["detail"].lower()
        assert "windows" in detail
        assert "em uso" in detail
        assert "tente novamente" in detail


def test_rota_banco_de_vozes_nao_converte_enospc_em_409(tmp_path, monkeypatch):
    import errno

    from fastapi.testclient import TestClient

    from app import main as m
    from app import voice_bank as vb
    from app.routers import voices as voices_router

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path)
    (tmp_path / "Joao").mkdir()

    def _raise_enospc(*_args, **_kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(voices_router, "delete_voice_profile", _raise_enospc)

    client = TestClient(m.app, headers={"X-Banido-Token": m.API_AUTH_TOKEN}, raise_server_exceptions=False)
    resp = client.delete("/api/speakers/profiles/Joao")
    assert resp.status_code == 500


# ------------------------------------------------------------------ Pool paralelo de FFmpeg e inferência em lote


def _write_test_wav(path, seconds: float = 2.0, sr: int = 16000) -> None:
    import soundfile as sf

    t = np.linspace(0.0, seconds, int(sr * seconds), endpoint=False, dtype=np.float32)
    audio = (0.15 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32)
    sf.write(str(path), audio, sr, subtype="PCM_16")


def test_harvest_friends_batch_paraleliza_ffmpeg_em_pool_limitado_usa_batch_e_varre_uma_vez(tmp_path, monkeypatch):
    import threading
    import time
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vb_samples

    bank_dir = tmp_path / "vozes_amigos"
    (bank_dir / "Kaio").mkdir(parents=True)
    (bank_dir / "Rafa").mkdir(parents=True)
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(vb_samples.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(vb_samples, "get_audio_stream_count_and_duration", lambda _p: (3, 300.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    iterdir_calls = 0
    path_cls = type(bank_dir)
    orig_iterdir = path_cls.iterdir

    def tracked_iterdir(self):
        nonlocal iterdir_calls
        if self == bank_dir:
            iterdir_calls += 1
        return orig_iterdir(self)

    monkeypatch.setattr(path_cls, "iterdir", tracked_iterdir)

    lock = threading.Lock()
    active = 0
    peak_active = 0
    cmds_seen: list[list[str]] = []

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        nonlocal active, peak_active
        assert timeout == 60
        with lock:
            active += 1
            if active > peak_active:
                peak_active = active
            cmds_seen.append(list(cmd))
        try:
            time.sleep(0.04)
            _write_test_wav(Path(cmd[-1]), seconds=2.2)
        finally:
            with lock:
                active -= 1
        return type("Res", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(vb_samples, "run_silent", fake_run_silent)

    unit_calls = 0

    def forbid_unit_extract(*_args, **_kwargs):
        nonlocal unit_calls
        unit_calls += 1
        raise AssertionError(
            "extract_embedding_for_segment não deve ser chamado quando extract_embeddings_batch está ativo"
        )

    monkeypatch.setattr(vb, "extract_embedding_for_segment", forbid_unit_extract)
    monkeypatch.setattr(vb_samples, "extract_embedding_for_segment", forbid_unit_extract)

    batch_calls: list[dict] = []

    def fake_batch(classifier, items, sample_rate=16000, batch_size=12, min_sec=vb.MIN_TRAINING_SEC):
        batch_calls.append(
            {
                "count": len(items),
                "sample_rate": sample_rate,
                "batch_size": batch_size,
                "min_sec": min_sec,
            }
        )
        return {item_id: _unit_vec(16, {item_id % 8: 1.0}) for item_id, _arr in items}

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_batch)

    mkv_path = tmp_path / "sessao.mkv"
    mkv_path.write_bytes(b"mkv")

    assignments = [
        ("Voz_1", "kaio"),
        ("Voz_2", "rafa"),
        ("Voz_3", "Léo"),
        ("Voz_4", "Bia"),
        ("Voz_5", "Gui"),
    ]
    segs = []
    for i, (tag, _name) in enumerate(assignments):
        base_t = float(10 + i * 20)
        segs.append({"start": base_t, "end": base_t + 3.5, "speaker": tag, "cluster_tag": tag, "text": f"fala {i}a"})
        segs.append(
            {"start": base_t + 5.0, "end": base_t + 8.5, "speaker": tag, "cluster_tag": tag, "text": f"fala {i}b"}
        )

    items = vb_samples.harvest_friends_batch_from_mkv(
        mkv_path=mkv_path,
        segments=segs,
        assignments=assignments,
        max_samples=2,
        video_id=7,
    )

    assert iterdir_calls == 1, f"esperado 1 varredura de VOICE_BANK_DIR.iterdir(), ocorreu {iterdir_calls}"
    assert len(cmds_seen) == 10
    assert all(vb_samples.DISCORD_NORM_FILTER in cmd for cmd in cmds_seen)
    assert 2 <= peak_active <= 4, f"esperado paralelismo limitado entre 2 e 4, pico observado={peak_active}"
    assert unit_calls == 0
    assert len(batch_calls) == 1
    assert batch_calls[0]["count"] == 10
    assert batch_calls[0]["batch_size"] == 12
    assert batch_calls[0]["min_sec"] == vb.MIN_TRAINING_SEC

    assert len(items) == 5
    assert [it["friend_name"] for it in items] == ["Kaio", "Rafa", "Léo", "Bia", "Gui"]
    for it in items:
        assert it["ok"] is True
        assert it["error"] is None
        assert len(it["result"]["samples_saved"]) == 2
        fdir = bank_dir / it["friend_name"]
        assert (fdir / "embedding.npy").is_file()
        assert (fdir / "embeddings_bank.npy").is_file()


def test_harvest_friend_e_host_usam_pool_e_batch_com_filtro_correto(tmp_path, monkeypatch):
    from pathlib import Path

    from app import voice_bank as vb
    from app import voice_bank_samples as vb_samples

    bank_dir = tmp_path / "vozes_amigos"
    monkeypatch.setattr(vb, "VOICE_BANK_DIR", bank_dir)
    monkeypatch.setattr(vb_samples, "get_audio_stream_count_and_duration", lambda _p: (3, 180.0))
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    cmds_seen: list[list[str]] = []

    def fake_run_silent(cmd, capture_output=True, timeout=None):
        assert timeout == 60
        cmds_seen.append(list(cmd))
        _write_test_wav(Path(cmd[-1]), seconds=2.0)
        return type("Res", (), {"returncode": 0, "stdout": "", "stderr": ""})()

    monkeypatch.setattr(vb_samples, "run_silent", fake_run_silent)

    def forbid_unit(*_args, **_kwargs):
        raise AssertionError("não deve chamar extract_embedding_for_segment")

    monkeypatch.setattr(vb, "extract_embedding_for_segment", forbid_unit)
    monkeypatch.setattr(vb_samples, "extract_embedding_for_segment", forbid_unit)

    batch_calls: list[tuple[int, int, float]] = []

    def fake_batch(classifier, items, sample_rate=16000, batch_size=12, min_sec=vb.MIN_TRAINING_SEC):
        batch_calls.append((len(items), batch_size, min_sec))
        return {item_id: _unit_vec(16, {0: 1.0}) for item_id, _arr in items}

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_batch)

    mkv_path = tmp_path / "video.mkv"
    mkv_path.write_bytes(b"mkv")

    friend_segs = [
        {"start": 5.0, "end": 8.0, "speaker": "Voz_1", "cluster_tag": "Voz_1", "text": "fala 1"},
        {"start": 12.0, "end": 15.0, "speaker": "Voz_1", "cluster_tag": "Voz_1", "text": "fala 2"},
    ]
    res_friend = vb_samples.harvest_friend_voice_samples_from_mkv(
        mkv_path=mkv_path,
        segments=friend_segs,
        speaker_tag="Voz_1",
        friend_name="Danilo",
        max_samples=2,
        video_id=3,
    )
    assert len(res_friend["samples_saved"]) == 2
    assert len(cmds_seen) == 2
    assert all(vb_samples.DISCORD_NORM_FILTER in c for c in cmds_seen)
    assert all(c[c.index("-map") + 1] == "0:a:2" for c in cmds_seen)

    cmds_seen.clear()
    host_name = vb_samples.HOST_SPEAKER_NAME
    host_segs = [
        {"start": 20.0, "end": 23.0, "speaker": host_name, "cluster_tag": host_name, "text": "host 1"},
        {"start": 30.0, "end": 33.0, "speaker": host_name, "cluster_tag": host_name, "text": "host 2"},
    ]
    res_host = vb_samples.harvest_host_voice_samples_from_mkv(
        mkv_path=mkv_path,
        segments=host_segs,
        max_samples=2,
        video_id=3,
    )
    assert len(res_host["samples_saved"]) == 2
    assert len(cmds_seen) == 2
    assert all("-af" not in c for c in cmds_seen)
    assert all(c[c.index("-map") + 1] == "0:a:1" for c in cmds_seen)
    assert batch_calls == [(2, 12, vb.MIN_TRAINING_SEC), (2, 12, vb.MIN_TRAINING_SEC)]


def test_load_friend_prototypes_usa_extract_embeddings_batch_e_preserva_filtros(tmp_path, monkeypatch):
    import os

    from app import voice_bank as vb

    friend_dir = tmp_path / "Kaio"
    friend_dir.mkdir(parents=True)

    # 1 curto (< 1.0s) -> ignorado antes da inferência
    # 3 limpos longos (>= 2.4s) -> sub-janelas consistentes -> mantidos
    # 1 contaminado longo (>= 2.4s) -> sub-janelas divergentes (dot < 0.25) -> descartado
    # 1 outlier (1.5s, < 2.4s) -> dot com mediana < 0.35 -> descartado
    files_spec = [
        ("01_curto.wav", 0.5),
        ("02_limpo_a.wav", 2.8),
        ("03_limpo_b.wav", 2.8),
        ("04_limpo_c.wav", 2.8),
        ("05_misturado.wav", 2.8),
        ("06_outlier.wav", 1.5),
    ]
    base_mtime = 1_700_000_000
    for offset, (fname, secs) in enumerate(files_spec):
        p = friend_dir / fname
        _write_test_wav(p, seconds=secs)
        # mtime decrescente para ordem determinística exatamente igual a files_spec
        ts = base_mtime - offset * 10
        os.utime(p, (ts, ts))

    def forbid_unit(*_args, **_kwargs):
        raise AssertionError("_load_friend_prototypes não deve chamar extract_embedding_for_segment")

    monkeypatch.setattr(vb, "extract_embedding_for_segment", forbid_unit)

    v_clean = _unit_vec(16, {0: 1.0})
    v_other = _unit_vec(16, {1: 1.0})
    v_outlier = _unit_vec(16, {2: 1.0})

    batch_calls: list[dict] = []

    def fake_batch(classifier, items, sample_rate=16000, batch_size=12, min_sec=vb.MIN_TRAINING_SEC):
        batch_calls.append({"count": len(items), "batch_size": batch_size, "min_sec": min_sec, "sr": sample_rate})
        out = {}
        if len(batch_calls) == 1:
            # main_items: idx 1,2,3 (limpos), 4 (misturado), 5 (outlier)
            for idx, _arr in items:
                out[idx] = v_outlier if idx == 5 else v_clean
        else:
            # half_items: idx 1,2,3 consistentes; idx 4 divergente (dot = 0.0 < 0.25)
            for key, _arr in items:
                orig_idx = key // 2
                if orig_idx == 4 and (key % 2) == 1:
                    out[key] = v_other
                else:
                    out[key] = v_clean
        return out

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_batch)

    base_centroid = _unit_vec(16, {0: 1.0})
    centroid, mat = vb._load_friend_prototypes(friend_dir, base_centroid, classifier=object())

    assert len(batch_calls) == 2
    assert batch_calls[0] == {"count": 5, "batch_size": 12, "min_sec": vb.MIN_TRAINING_SEC, "sr": 16000}
    assert batch_calls[1] == {"count": 8, "batch_size": 12, "min_sec": 1.0, "sr": 16000}
    assert mat is not None
    assert mat.shape == (3, 16)
    assert np.allclose(centroid, v_clean, atol=1e-5)
    assert (friend_dir / "embeddings_bank.npy").is_file()
    assert (friend_dir / "embedding.npy").is_file()

    # Garante respeito ao teto MAX_PROTOTYPES_PER_FRIEND = 48
    big_dir = tmp_path / "MuitasAmostras"
    big_dir.mkdir(parents=True)
    for i in range(vb.MAX_PROTOTYPES_PER_FRIEND + 4):
        _write_test_wav(big_dir / f"s_{i:02d}.wav", seconds=1.2)

    batch_calls.clear()

    def fake_batch_cap(classifier, items, sample_rate=16000, batch_size=12, min_sec=vb.MIN_TRAINING_SEC):
        batch_calls.append({"count": len(items), "batch_size": batch_size, "min_sec": min_sec})
        return {idx: v_clean for idx, _arr in items}

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_batch_cap)
    _c2, mat2 = vb._load_friend_prototypes(big_dir, base_centroid, classifier=object())
    assert len(batch_calls) == 1
    assert batch_calls[0]["count"] == vb.MAX_PROTOTYPES_PER_FRIEND
    assert mat2 is not None
    assert mat2.shape == (vb.MAX_PROTOTYPES_PER_FRIEND, 16)
