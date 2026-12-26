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
