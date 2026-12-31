import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import soundfile as sf


def _make_unit(dim: int, seed_vals: dict) -> np.ndarray:
    v = np.zeros(dim, dtype=np.float32)
    for k, val in seed_vals.items():
        v[k] = val
    return (v / np.linalg.norm(v)).astype(np.float32)


def test_ffprobe_helpers_force_utf8_encoding(tmp_path, monkeypatch):
    import app.audio_pipeline as ap
    import app.lossless_media as lm

    seen_kwargs = []

    def fake_run(cmd, **kw):
        seen_kwargs.append(kw)
        return SimpleNamespace(
            returncode=0,
            stdout=json.dumps(
                {
                    "format": {"duration": "42.5", "tags": {"title": "Título com çãõ e byte 0x81"}},
                    "streams": [
                        {"codec_type": "video"},
                        {"codec_type": "audio"},
                        {"codec_type": "audio"},
                        {"codec_type": "audio"},
                    ],
                }
            ),
            stderr="",
        )

    monkeypatch.setattr(ap.subprocess, "run", fake_run)
    monkeypatch.setattr(lm.subprocess, "run", fake_run)

    cnt, dur = ap.get_audio_stream_count_and_duration(tmp_path / "video.mkv")
    assert cnt == 3 and dur == 42.5

    info = lm.inspect_mkv_audio_norm(tmp_path / "video.mkv")
    assert info["audio_streams"] == 3 and info["duration"] == 42.5

    assert len(seen_kwargs) == 2
    for kw in seen_kwargs:
        assert kw.get("text") is True
        assert kw.get("encoding") == "utf-8"
        assert kw.get("errors") == "replace"


def test_voice_recognition_session_calibration_overlap_guard_and_separation(tmp_path, monkeypatch):
    import app.voice_bank as vb
    import app.voice_bank_clustering as vbc

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    vb.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    dim = 16
    luq_bank = _make_unit(dim, {0: 1.0})
    luq_sess = _make_unit(dim, {0: 0.72, 1: 0.69})  # ~0.72 sim com bank (antes abaixo ou no limite 0.65)
    luq_var = _make_unit(dim, {0: 0.50, 1: 0.866})  # ~0.50 sim com bank, ~0.95 com luq_sess!
    kaio_vec = _make_unit(dim, {2: 1.0})  # outra pessoa desconhecida
    renan_vec = _make_unit(dim, {2: 0.35, 3: 0.937})  # sim 0.35 com Kaio (antes distance=0.65 < 0.68 fundia na Voz_7!)

    # Montar áudio WAV sintético de 30s a 16kHz onde cada intervalo tem um valor identificador
    sr = 16000
    audio = np.zeros(sr * 30, dtype=np.float32)

    def _fill(start_s, end_s, code):
        audio[int(start_s * sr) : int(end_s * sr)] = float(code)

    # 1. Falas de Luquinhas (âncoras >= 1.5s e falas moderadas + curta 0.6s + micro-fala 0.3s)
    _fill(0.0, 1.8, 0.1)  # luq_sess
    _fill(2.0, 3.8, 0.1)  # luq_sess
    _fill(4.0, 5.6, 0.2)  # luq_var (similaridade 0.50 ao bank, 0.95 à sessão!)
    _fill(5.8, 6.4, 0.2)  # 0.6s curta de Luquinhas (antes < 1.0s virava 'Discord'!)
    _fill(6.6, 6.9, 0.2)  # 0.3s interjeição colada entre falas de Luquinhas
    _fill(7.1, 8.8, 0.2)  # luq_var

    # 2. Trecho em que TODO MUNDO fala junto (0..1.5s = Luquinhas, 1.5..3.0s = Kaio)
    _fill(10.0, 11.5, 0.1)
    _fill(11.5, 13.0, 0.3)

    # 3. Duas pessoas desconhecidas diferentes (Kaio e Renan, sim=0.35)
    _fill(14.0, 16.0, 0.3)  # Kaio
    _fill(16.5, 18.5, 0.3)  # Kaio
    _fill(19.0, 21.0, 0.4)  # Renan
    _fill(21.5, 23.5, 0.4)  # Renan

    wav_path = tmp_path / "discord.wav"
    sf.write(str(wav_path), audio, sr, subtype="FLOAT")

    code_map = {
        1: luq_sess,
        2: luq_var,
        3: kaio_vec,
        4: renan_vec,
    }

    def fake_extract(classifier, items, sample_rate=16000, batch_size=12, min_sec=1.0):
        out = {}
        min_samples = int(sample_rate * min_sec)
        for idx, arr in items:
            if len(arr) < min_samples:
                continue
            vals = np.round(arr * 10.0).astype(int)
            # Se tiver mistura forte de códigos diferentes dentro da janela, simula embedding misto
            uniq = set(vals.tolist()) - {0}
            if len(uniq) >= 2:
                vecs = [code_map[u] for u in uniq if u in code_map]
                mix = np.mean(vecs, axis=0)
                out[idx] = (mix / np.linalg.norm(mix)).astype(np.float32)
            elif len(uniq) == 1:
                u = next(iter(uniq))
                if u in code_map:
                    out[idx] = code_map[u]
        return out

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_extract)

    segments = [
        {"start": 0.0, "end": 1.8, "text": "Fala ancora 1", "speaker": "Discord"},
        {"start": 2.0, "end": 3.8, "text": "Fala ancora 2", "speaker": "Discord"},
        {"start": 4.0, "end": 5.6, "text": "Fala variaçao luquinhas", "speaker": "Discord"},
        {"start": 5.8, "end": 6.4, "text": "Boa!", "speaker": "Discord"},
        {"start": 6.6, "end": 6.9, "text": "Sim", "speaker": "Discord"},
        {"start": 7.1, "end": 8.8, "text": "Continua luquinhas", "speaker": "Discord"},
        {"start": 10.0, "end": 13.0, "text": "Todo mundo gritando junto", "speaker": "Discord"},
        {"start": 14.0, "end": 16.0, "text": "Kaio fala 1", "speaker": "Discord"},
        {"start": 16.5, "end": 18.5, "text": "Kaio fala 2", "speaker": "Discord"},
        {"start": 19.0, "end": 21.0, "text": "Renan fala 1", "speaker": "Discord"},
        {"start": 21.5, "end": 23.5, "text": "Renan fala 2", "speaker": "Discord"},
    ]

    enriched, samples = vbc.cluster_and_identify_speakers(
        wav_path,
        segments,
        known_profiles={"Luquinhas": luq_bank},
    )

    # Todas as 6 falas de Luquinhas (inclusive 0.50 sim, 0.6s curta e 0.3s interjeição) devem dar Luquinhas!
    for i in range(6):
        assert enriched[i]["speaker"] == "Luquinhas", f"seg {i}: {enriched[i]}"

    # O trecho em que todo mundo falou junto NÃO pode ser atribuído a um único amigo!
    assert enriched[6]["speaker"] == vb.MULTI_SPEAKER_LABEL
    assert enriched[6]["multi_speaker"] is True

    # Kaio e Renan (sim 0.35) NÃO podem ser fundidos na mesma Voz_X!
    kaio_spk = enriched[7]["speaker"]
    assert enriched[8]["speaker"] == kaio_spk
    renan_spk = enriched[9]["speaker"]
    assert enriched[10]["speaker"] == renan_spk
    assert kaio_spk != renan_spk
    assert kaio_spk.startswith("Voz_") and renan_spk.startswith("Voz_")

    # Vários não pode virar card de treinamento em speaker_samples
    assert vb.MULTI_SPEAKER_LABEL == "Vários"
    assert vb.MULTI_SPEAKER_LABEL not in samples
    assert "Luquinhas" in samples and samples["Luquinhas"]["segment_count"] == 6


def test_single_expressive_speaker_never_marked_varios(tmp_path, monkeypatch):
    """Regressão: vídeo com 1 única pessoa falando expressivamente (variação de tom) não deve virar 'Vários'."""
    import app.voice_bank as vb
    import app.voice_bank_clustering as vbc

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    vb.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    dim = 16
    unrelated_known = _make_unit(dim, {0: 1.0})  # amigo no banco que NÃO fala neste vídeo
    solo_base = _make_unit(dim, {5: 1.0})
    solo_half_calm = _make_unit(dim, {5: 0.78, 6: 0.62})
    solo_half_hype = _make_unit(dim, {5: 0.40, 6: -0.50, 7: 0.76})  # sim entre metades ~ 0.00!

    sr = 16000
    audio = np.zeros(sr * 25, dtype=np.float32)
    # 4 falas de 3s-6s da mesma pessoa, com metades expressivas diferentes (0.1 vs 0.2)
    for s_sec, m_sec, e_sec in [(4.0, 7.0, 10.0), (10.0, 12.0, 14.0), (14.0, 17.0, 20.0), (20.0, 21.5, 23.0)]:
        audio[int(s_sec * sr) : int(m_sec * sr)] = 0.1
        audio[int(m_sec * sr) : int(e_sec * sr)] = 0.2

    wav_path = tmp_path / "solo.wav"
    sf.write(str(wav_path), audio, sr, subtype="FLOAT")

    def fake_extract(classifier, items, sample_rate=16000, batch_size=12, min_sec=1.0):
        out = {}
        min_samples = int(sample_rate * min_sec)
        for idx, arr in items:
            if len(arr) < min_samples:
                continue
            vals = set(np.round(arr * 10.0).astype(int).tolist()) - {0}
            if vals == {1, 2}:
                out[idx] = solo_base
            elif vals == {1}:
                out[idx] = solo_half_calm
            elif vals == {2}:
                out[idx] = solo_half_hype
        return out

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_extract)

    segments = [
        {"start": 4.0, "end": 10.0, "text": "Fala 1", "speaker": "Discord"},
        {"start": 10.0, "end": 14.0, "text": "Fala 2", "speaker": "Discord"},
        {"start": 14.0, "end": 20.0, "text": "Fala 3", "speaker": "Discord"},
        {"start": 20.0, "end": 23.0, "text": "Fala 4", "speaker": "Discord"},
    ]

    enriched, samples = vbc.cluster_and_identify_speakers(
        wav_path,
        segments,
        known_profiles={"Luquinhas": unrelated_known},
    )

    assert all(s["speaker"] == "Voz_1" for s in enriched), enriched
    assert list(samples.keys()) == ["Voz_1"]


def test_select_candidate_segments_skips_overlaps_and_saves_prototypes(tmp_path, monkeypatch):
    import app.voice_bank as vb
    import app.voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    vb.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)

    segs = [
        {
            "start": 0.0,
            "end": 9.0,
            "speaker": "Voz_1",
            "cluster_tag": "Voz_1",
            "multi_speaker": True,
            "overlap": True,
            "text": "caos",
        },
        {
            "start": 10.0,
            "end": 14.5,
            "speaker": "Voz_1",
            "cluster_tag": "Voz_1",
            "speaker_confidence": 0.85,
            "text": "limpo 1",
        },
        {
            "start": 20.0,
            "end": 23.0,
            "speaker": "Voz_1",
            "cluster_tag": "Voz_1",
            "speaker_confidence": 0.78,
            "text": "limpo 2",
        },
    ]
    picked = vbs._select_candidate_segments(segs, "Voz_1", "Luquinhas", max_samples=2)
    assert len(picked) == 2
    assert all(not s.get("multi_speaker") for s in picked)

    friend_dir = vb.VOICE_BANK_DIR / "Luquinhas"
    friend_dir.mkdir(parents=True, exist_ok=True)
    e1 = _make_unit(16, {0: 1.0})
    e2 = _make_unit(16, {0: 0.9, 1: 0.436})
    vbs._save_embeddings_to_bank(friend_dir, "Luquinhas", [e1, e2], ["a1.wav", "a2.wav"])

    assert (friend_dir / "embedding.npy").exists()
    assert (friend_dir / "embeddings_bank.npy").exists()
    bank = np.load(str(friend_dir / "embeddings_bank.npy"))
    assert bank.shape == (2, 16)


def test_extract_video_participants_ignores_varios_discord():
    from app.ai.youtube import extract_video_participants
    from app.config import HOST_SPEAKER_NAME

    parts = extract_video_participants(
        {
            "segments": [
                {"speaker": HOST_SPEAKER_NAME},
                {"speaker": "Luquinhas"},
                {"speaker": "Vários"},
                {"speaker": "Vários (Discord)"},
                {"speaker": "Discord"},
            ]
        }
    )
    assert parts == [HOST_SPEAKER_NAME, "Luquinhas"]


def test_ui_filename_before_rename_sidebar_toggle_and_history_scroll():
    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    css = (static_dir / "style.css").read_text(encoding="utf-8")
    utils_js = (static_dir / "js" / "utils.js").read_text(encoding="utf-8")
    events_js = (static_dir / "js" / "events.js").read_text(encoding="utf-8")

    # 1. Toggle do menu lateral presente no HTML, CSS e JS
    assert 'id="app-layout"' in html
    assert 'id="app-sidebar"' in html
    assert 'id="btn-toggle-sidebar"' in html
    assert ".app-layout.sidebar-collapsed .sidebar" in css
    assert "banido_sidebar_collapsed" in events_js

    # 2. Histórico com min-height: 0 e overflow para não cortar o log embaixo
    assert "grid-template-rows: minmax(0, 1fr)" in css
    assert (
        ".history-log-pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden;"
        in css
    )
    assert ".history-console { flex: 1; min-height: 0; max-height: none; overflow: auto;" in css

    # 3. describeRecording devolve o nome real do arquivo antes de renomear (via node)
    node_code = (
        utils_js
        + "\nconsole.log(JSON.stringify({"
        + "raw: describeRecording('2026-09-13 18-13-46.mkv'),"
        + "renamed: describeRecording('2026-09-13 18-13-46 - CS2 - Jogada.mkv')"
        + "}));"
    )
    res = subprocess.run(["node"], input=node_code, capture_output=True, text=True, encoding="utf-8", check=True)
    parsed = json.loads(res.stdout)
    assert parsed["raw"]["title"] == "2026-09-13 18-13-46.mkv"
    assert parsed["renamed"]["title"] == "CS2 - Jogada"


def test_trim_silence_for_embedding_removes_padding_and_keeps_fallback():
    import app.voice_bank as vb

    sr = 16000
    t_voice = np.linspace(0.0, 1.0, sr, endpoint=False, dtype=np.float32)
    voice = (0.15 * np.sin(2 * np.pi * 220.0 * t_voice)).astype(np.float32)
    low_noise = np.full(sr * 2, 0.0005, dtype=np.float32)
    padded = np.concatenate([low_noise, voice, low_noise])

    trimmed = vb._trim_silence_for_embedding(padded, sample_rate=sr, min_keep_sec=0.45)
    # Remove maior parte dos 4s de silêncio/ruído baixo, preservando o trecho de fala com margem
    assert len(trimmed) < int(sr * 1.25)
    assert len(trimmed) >= int(sr * 0.95)

    # Fallback seguro: se sobrar menos que min_keep_sec, mantém áudio original
    short_burst = np.concatenate(
        [
            np.zeros(sr, dtype=np.float32),
            (0.15 * np.sin(2 * np.pi * 220.0 * t_voice[: int(sr * 0.2)])).astype(np.float32),
            np.zeros(sr, dtype=np.float32),
        ]
    )
    assert len(vb._trim_silence_for_embedding(short_burst, sample_rate=sr, min_keep_sec=0.45)) == len(short_burst)

    # Silêncio puro ou sinal constante retorna sem alterações
    zeros = np.zeros(sr, dtype=np.float32)
    const = np.full(sr, 0.1, dtype=np.float32)
    assert len(vb._trim_silence_for_embedding(zeros, sample_rate=sr)) == len(zeros)
    assert len(vb._trim_silence_for_embedding(const, sample_rate=sr)) == len(const)


def test_cluster_logs_similarity_diagnostics_for_unmatched_voices(tmp_path, monkeypatch, capsys):
    import app.voice_bank as vb
    import app.voice_bank_clustering as vbc

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    vb.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    dim = 16
    prof_luq = _make_unit(dim, {0: 1.0})
    prof_kaio = _make_unit(dim, {1: 1.0})
    # Cosseno com prof_luq = 0.30, com prof_kaio = 0.10 (abaixo do limiar 0.44)
    unknown_vec = _make_unit(dim, {0: 0.30, 1: 0.10, 2: np.sqrt(1.0 - 0.30**2 - 0.10**2)})

    sr = 16000
    audio = np.zeros(sr * 16, dtype=np.float32)
    segs = []
    for i in range(5):
        s_sec = 1.0 + i * 2.5
        e_sec = s_sec + 2.0
        audio[int(s_sec * sr) : int(e_sec * sr)] = 0.1
        segs.append({"start": s_sec, "end": e_sec, "text": f"Fala {i + 1}", "speaker": "Discord"})

    wav_path = tmp_path / "diag.wav"
    sf.write(str(wav_path), audio, sr, subtype="FLOAT")

    monkeypatch.setattr(
        vb,
        "extract_embeddings_batch",
        lambda classifier, items, sample_rate=16000, batch_size=12, min_sec=1.0: {
            idx: unknown_vec for idx, arr in items if len(arr) >= int(sample_rate * min_sec)
        },
    )

    enriched, _ = vbc.cluster_and_identify_speakers(
        wav_path,
        segs,
        known_profiles={"Luquinhas": prof_luq, "Kaio": prof_kaio},
    )

    assert all(s["speaker"] == "Voz_1" for s in enriched)
    out = capsys.readouterr().out
    assert "[VOZES] Diagnóstico Voz_1" in out
    assert "mais próximo de 'Luquinhas' (sim=0.30)" in out
    assert "2º: 'Kaio' (sim=0.10)" in out
    assert "abaixo do limiar 0.44" in out
    assert "[VOZES] Perfis do banco sem correspondência neste vídeo:" in out
    assert "Luquinhas (maior sim=0.30)" in out
    assert "Kaio (maior sim=0.10)" in out


def test_min_cluster_size_2_prevents_singleton_voz_explosion(tmp_path, monkeypatch):
    """Falas isoladas/ruidosas em vídeo curto não devem gerar vários clusters unitários Voz_2..Voz_N."""
    import app.voice_bank as vb
    import app.voice_bank_clustering as vbc

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    vb.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    dim = 16
    main_a = _make_unit(dim, {0: 1.0})
    main_b = _make_unit(dim, {2: 1.0})
    outlier_1 = _make_unit(dim, {4: 1.0})
    outlier_2 = _make_unit(dim, {6: 1.0})

    sr = 16000
    audio = np.zeros(sr * 20, dtype=np.float32)
    spans = [
        (0.5, 2.5, 0.1, main_a),
        (3.0, 5.0, 0.2, main_a),
        (5.5, 7.5, 0.3, main_b),
        (8.0, 10.0, 0.4, main_b),
        (10.5, 12.5, 0.5, outlier_1),
        (13.0, 15.0, 0.6, outlier_2),
    ]
    segs = []
    vec_by_code = {}
    for idx, (s_sec, e_sec, code, vec) in enumerate(spans):
        audio[int(s_sec * sr) : int(e_sec * sr)] = code
        vec_by_code[int(round(code * 10))] = vec
        segs.append({"start": s_sec, "end": e_sec, "text": f"Fala {idx + 1}", "speaker": "Discord"})

    wav_path = tmp_path / "singletons.wav"
    sf.write(str(wav_path), audio, sr, subtype="FLOAT")

    def fake_extract(classifier, items, sample_rate=16000, batch_size=12, min_sec=1.0):
        out = {}
        min_samples = int(sample_rate * min_sec)
        for idx, arr in items:
            if len(arr) < min_samples:
                continue
            codes = sorted(set(np.round(arr * 10.0).astype(int).tolist()) - {0})
            if len(codes) == 1 and codes[0] in vec_by_code:
                out[idx] = vec_by_code[codes[0]]
        return out

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_extract)

    enriched, samples = vbc.cluster_and_identify_speakers(wav_path, segs, known_profiles={})

    voz_tags = sorted({s["speaker"] for s in enriched if str(s["speaker"]).startswith("Voz_")})
    assert voz_tags == ["Voz_1", "Voz_2"], enriched
    assert set(samples.keys()) == {"Voz_1", "Voz_2"}


def test_margin_check_uses_2_decimal_places(tmp_path, monkeypatch):
    """Com 2 casas decimais (0.451->0.45 vs 0.394->0.39), margem 0.06 deve aprovar o cluster."""
    import app.voice_bank as vb
    import app.voice_bank_clustering as vbc

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    vb.VOICE_BANK_DIR.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    dim = 16
    prof_joao = _make_unit(dim, {0: 1.0})
    prof_gustavo = _make_unit(dim, {1: 1.0})
    # Raw diff = 0.451 - 0.394 = 0.057 (< 0.06 em float bruto, mas 0.45 - 0.39 = 0.06 em 2 casas!)
    cluster_vec = _make_unit(
        dim,
        {
            0: 0.451,
            1: 0.394,
            2: float(np.sqrt(1.0 - 0.451**2 - 0.394**2)),
        },
    )

    sr = 16000
    audio = np.zeros(sr * 10, dtype=np.float32)
    segs = []
    for i in range(3):
        s_sec = 0.5 + i * 2.5
        e_sec = s_sec + 2.0
        audio[int(s_sec * sr) : int(e_sec * sr)] = 0.1
        segs.append({"start": s_sec, "end": e_sec, "text": f"Fala {i + 1}", "speaker": "Discord"})

    wav_path = tmp_path / "rounding.wav"
    sf.write(str(wav_path), audio, sr, subtype="FLOAT")

    monkeypatch.setattr(
        vb,
        "extract_embeddings_batch",
        lambda classifier, items, sample_rate=16000, batch_size=12, min_sec=1.0: {
            idx: cluster_vec for idx, arr in items if len(arr) >= int(sample_rate * min_sec)
        },
    )

    enriched, _ = vbc.cluster_and_identify_speakers(
        wav_path,
        segs,
        known_profiles={"João": prof_joao, "Gustavo": prof_gustavo},
    )

    assert all(s["speaker"] == "João" for s in enriched), enriched


def test_rebuild_voice_bank_from_folders_processes_all_valid_wavs_and_skips_mixed_or_outliers(tmp_path, monkeypatch):
    import app.voice_bank as vb
    import app.voice_bank_samples as vbs

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    monkeypatch.setattr(vb, "get_classifier", lambda: object())

    dim = 16
    luq_vec = _make_unit(dim, {0: 1.0})
    kaio_vec = _make_unit(dim, {5: 1.0})
    outlier_vec = _make_unit(dim, {9: 1.0})

    luq_dir = vb.VOICE_BANK_DIR / "Luquinhas"
    luq_dir.mkdir(parents=True, exist_ok=True)
    empty_dir = vb.VOICE_BANK_DIR / "Vazio"
    empty_dir.mkdir(parents=True, exist_ok=True)

    sr = 16000
    # 3 limpos (incluindo 1 em 44.1kHz para testar reamostragem)
    sf.write(str(luq_dir / "c1.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
    sf.write(str(luq_dir / "c2.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
    sf.write(str(luq_dir / "c3_44k.wav"), np.full(44100 * 2, 0.1, dtype=np.float32), 44100, subtype="FLOAT")
    # 1 curto (< 1.0s)
    sf.write(str(luq_dir / "short.wav"), np.full(int(sr * 0.4), 0.1, dtype=np.float32), sr, subtype="FLOAT")
    # 1 misturado (>= 2.4s com primeira metade Luquinhas e segunda metade Kaio)
    mixed = np.concatenate(
        [np.full(int(sr * 1.5), 0.1, dtype=np.float32), np.full(int(sr * 1.5), 0.2, dtype=np.float32)]
    )
    sf.write(str(luq_dir / "mixed.wav"), mixed, sr, subtype="FLOAT")
    # 1 outlier extremo
    sf.write(str(luq_dir / "outlier.wav"), np.full(sr * 2, 0.3, dtype=np.float32), sr, subtype="FLOAT")

    # Pasta sem amostra >= 1.0s
    sf.write(str(empty_dir / "tiny.wav"), np.full(int(sr * 0.4), 0.1, dtype=np.float32), sr, subtype="FLOAT")

    def fake_extract(classifier, items, sample_rate=16000, batch_size=12, min_sec=1.0):
        out = {}
        min_samples = int(sample_rate * min_sec)
        for idx, arr in items:
            if len(arr) < min_samples:
                continue
            codes = sorted(set(np.round(arr * 10.0).astype(int).tolist()) - {0})
            if codes == [1]:
                out[idx] = luq_vec
            elif codes == [2]:
                out[idx] = kaio_vec
            elif codes == [3]:
                out[idx] = outlier_vec
            elif codes == [1, 2]:
                mix = (luq_vec + kaio_vec) / np.linalg.norm(luq_vec + kaio_vec)
                out[idx] = mix.astype(np.float32)
        return out

    monkeypatch.setattr(vb, "extract_embeddings_batch", fake_extract)

    res = vbs.rebuild_voice_bank_from_folders()

    assert res["rebuilt_friends"] == ["Luquinhas"]
    assert res["skipped_friends"] == ["Vazio"]
    assert len(res["details"]) == 1
    det = res["details"][0]
    assert det["wav_total"] == 6
    assert det["wav_used"] == 3
    assert det["wav_discarded"] == 3
    assert det["prototypes_saved"] == 3

    assert (luq_dir / "embedding.npy").exists()
    assert (luq_dir / "embeddings_bank.npy").exists()
    meta = json.loads((luq_dir / "profile_meta.json").read_text(encoding="utf-8"))
    assert meta["sample_count"] == 3
    assert meta["rebuilt_from_wavs"] is True
    assert "Luquinhas" in vb.load_known_voice_profiles()


def test_api_rebuild_voice_bank_and_ui_buttons(monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as app_main
    import app.routers.voices as voices_router

    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    speakers_js = (static_dir / "js" / "speakers.js").read_text(encoding="utf-8")
    events_js = (static_dir / "js" / "events.js").read_text(encoding="utf-8")

    assert 'id="btn-rebuild-voice-bank"' in html
    assert 'id="btn-rebuild-voice-bank-sidebar"' not in html
    assert "async function rebuildVoiceBank()" in speakers_js
    assert '"/api/speakers/rebuild-bank"' in speakers_js
    assert "btn-rebuild-voice-bank" in events_js
    assert "btn-rebuild-voice-bank-sidebar" not in events_js

    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(
        voices_router,
        "_run_voice_rebuild_subprocess",
        lambda friend_name=None: {
            "rebuilt_friends": ["Luquinhas"],
            "skipped_friends": [],
            "details": [
                {"friend": "Luquinhas", "wav_total": 5, "wav_used": 4, "wav_discarded": 1, "prototypes_saved": 4}
            ],
        },
    )
    monkeypatch.setattr(voices_router, "list_known_voice_names", lambda exclude_host=False: ["Luquinhas"])

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})
    resp = client.post("/api/speakers/rebuild-bank", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["rebuild"]["rebuilt_friends"] == ["Luquinhas"]
    assert body["known_friends"] == ["Luquinhas"]

    # Bloqueia com 409 se houver processamento ativo
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {1: object()})
    busy_resp = client.post("/api/speakers/rebuild-bank", json={})
    assert busy_resp.status_code == 409


def test_plan_and_execute_voice_bank_cleanup_per_friend(tmp_path, monkeypatch):
    import os
    import app.voice_bank as vb
    import app.voice_bank_cleanup as vb_cleanup

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    luq_dir = vb.VOICE_BANK_DIR / "Luquinhas"
    gus_dir = vb.VOICE_BANK_DIR / "Gustavo"
    luq_dir.mkdir(parents=True, exist_ok=True)
    gus_dir.mkdir(parents=True, exist_ok=True)

    sr = 16000
    sf.write(str(luq_dir / "oldest.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
    sf.write(str(luq_dir / "middle.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
    sf.write(str(luq_dir / "newest.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
    sf.write(str(luq_dir / "short.wav"), np.full(int(sr * 0.4), 0.1, dtype=np.float32), sr, subtype="FLOAT")
    (luq_dir / "corrupt.wav").write_bytes(b"not-a-wav")

    # Definir timestamps explícitos para ordenação determinística
    for idx, fname in enumerate(["oldest.wav", "middle.wav", "newest.wav", "short.wav", "corrupt.wav"], start=1):
        ts = 1700000000 + idx * 100
        os.utime(luq_dir / fname, (ts, ts))

    np.save(str(luq_dir / "embedding.npy"), np.ones(16, dtype=np.float32))
    np.save(str(luq_dir / "embeddings_bank.npy"), np.ones((2, 16), dtype=np.float32))
    (luq_dir / "profile_meta.json").write_text('{"sample_count": 3}', encoding="utf-8")

    # Outra pasta que não pode ser tocada na limpeza de Luquinhas
    sf.write(str(gus_dir / "g1.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
    sf.write(str(gus_dir / "g2.wav"), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")

    plan = vb_cleanup.plan_voice_bank_cleanup(keep_max=2)
    assert plan["keep_max"] == 2
    luq_plan = next(f for f in plan["friends"] if f["friend"] == "Luquinhas")
    assert [x["filename"] for x in luq_plan["keep"]] == ["newest.wav", "middle.wav"]
    del_reasons = {x["filename"]: x["reason"] for x in luq_plan["delete"]}
    assert set(del_reasons.keys()) == {"oldest.wav", "short.wav", "corrupt.wav"}
    assert "Excedente" in del_reasons["oldest.wav"]
    assert "Curto" in del_reasons["short.wav"]
    assert "inválido" in del_reasons["corrupt.wav"]

    # Tentar passar traversal, .npy e arquivo mantido: só deve excluir os elegíveis solicitados de Luquinhas
    res = vb_cleanup.execute_voice_bank_cleanup(
        friend_name="Luquinhas",
        filenames=["../Gustavo/g1.wav", "embedding.npy", "newest.wav", "short.wav", "oldest.wav"],
        keep_max=2,
    )
    assert res["friend"] == "Luquinhas"
    assert set(res["deleted_files"]) == {"short.wav", "oldest.wav"}
    assert (luq_dir / "newest.wav").exists()
    assert (luq_dir / "middle.wav").exists()
    assert (luq_dir / "corrupt.wav").exists()  # não foi marcado na lista
    assert (luq_dir / "embedding.npy").exists()
    assert (luq_dir / "embeddings_bank.npy").exists()
    assert (luq_dir / "profile_meta.json").exists()
    assert (gus_dir / "g1.wav").exists() and (gus_dir / "g2.wav").exists()


def test_api_voice_bank_cleanup_preview_and_per_friend_execution(tmp_path, monkeypatch):
    import os
    from fastapi.testclient import TestClient
    import app.main as app_main
    import app.routers.voices as voices_router
    import app.voice_bank as vb
    import app.voice_bank_cleanup as vb_cleanup

    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    css = (static_dir / "style.css").read_text(encoding="utf-8")
    speakers_js = (static_dir / "js" / "speakers.js").read_text(encoding="utf-8")
    events_js = (static_dir / "js" / "events.js").read_text(encoding="utf-8")

    assert 'id="voice-cleanup-modal"' in html
    assert 'id="btn-open-voice-cleanup"' in html
    assert 'id="btn-open-voice-cleanup-sidebar"' not in html
    assert 'id="btn-execute-voice-cleanup"' in html
    assert ".cleanup-lists-grid" in css
    assert "/api/speakers/cleanup-preview" in speakers_js
    assert '"/api/speakers/cleanup"' in speakers_js
    assert "openVoiceCleanupModal" in events_js

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    monkeypatch.setattr(vb, "MAX_PROTOTYPES_PER_FRIEND", 2)
    luq_dir = vb.VOICE_BANK_DIR / "Luquinhas"
    luq_dir.mkdir(parents=True, exist_ok=True)
    sr = 16000
    for i, name in enumerate(["a1.wav", "a2.wav", "a3.wav"], start=1):
        p = luq_dir / name
        sf.write(str(p), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
        os.utime(p, (1700000000 + i * 10, 1700000000 + i * 10))
    np.save(str(luq_dir / "embedding.npy"), np.ones(16, dtype=np.float32))

    # Sem token -> 403 no GET cleanup-preview
    anon_client = TestClient(app_main.app)
    assert anon_client.get("/api/speakers/cleanup-preview").status_code == 403

    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(
        voices_router,
        "plan_voice_bank_cleanup",
        lambda friend_name=None: vb_cleanup.plan_voice_bank_cleanup(friend_name=friend_name, keep_max=2),
    )
    monkeypatch.setattr(
        voices_router,
        "execute_voice_bank_cleanup",
        lambda friend_name, filenames=None: vb_cleanup.execute_voice_bank_cleanup(
            friend_name=friend_name, filenames=filenames, keep_max=2
        ),
    )

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})
    prev_res = client.get("/api/speakers/cleanup-preview")
    assert prev_res.status_code == 200
    prev_json = prev_res.json()
    assert prev_json["total_delete_count"] == 1
    assert prev_json["friends"][0]["delete"][0]["filename"] == "a1.wav"

    clean_res = client.post("/api/speakers/cleanup", json={"friend_name": "Luquinhas", "filenames": ["a1.wav"]})
    assert clean_res.status_code == 200
    assert clean_res.json()["cleanup"]["deleted_files"] == ["a1.wav"]
    assert not (luq_dir / "a1.wav").exists()
    assert (luq_dir / "a2.wav").exists() and (luq_dir / "a3.wav").exists()

    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {1: object()})
    assert client.post("/api/speakers/cleanup", json={"friend_name": "Luquinhas"}).status_code == 409


def test_execute_voice_bank_cleanup_single_scan_and_scoped_api_update(tmp_path, monkeypatch):
    import os
    from fastapi.testclient import TestClient
    import app.main as app_main
    import app.routers.voices as voices_router
    import app.voice_bank as vb
    import app.voice_bank_cleanup as vb_cleanup

    monkeypatch.setattr(vb, "VOICE_BANK_DIR", tmp_path / "vozes_amigos")
    monkeypatch.setattr(vb, "MAX_PROTOTYPES_PER_FRIEND", 2)
    luq_dir = vb.VOICE_BANK_DIR / "Luquinhas"
    gus_dir = vb.VOICE_BANK_DIR / "Gustavo"
    luq_dir.mkdir(parents=True, exist_ok=True)
    gus_dir.mkdir(parents=True, exist_ok=True)

    sr = 16000
    for idx, (fname, secs) in enumerate(
        [("old.wav", 2.0), ("mid.wav", 2.0), ("new.wav", 2.0), ("short.wav", 0.4)],
        start=1,
    ):
        p = luq_dir / fname
        sf.write(str(p), np.full(int(sr * secs), 0.1, dtype=np.float32), sr, subtype="FLOAT")
        os.utime(p, (1700000000 + idx * 100, 1700000000 + idx * 100))
    np.save(str(luq_dir / "embedding.npy"), np.ones(16, dtype=np.float32))

    for idx, fname in enumerate(["g1.wav", "g2.wav", "g3.wav"], start=1):
        p = gus_dir / fname
        sf.write(str(p), np.full(sr * 2, 0.1, dtype=np.float32), sr, subtype="FLOAT")
        os.utime(p, (1700000000 + idx * 100, 1700000000 + idx * 100))
    np.save(str(gus_dir / "embedding.npy"), np.ones(16, dtype=np.float32))

    sf_calls: list[str] = []
    orig_sf_info = vb_cleanup.sf.info

    def tracked_sf_info(path, *args, **kwargs):
        sf_calls.append(str(path))
        return orig_sf_info(path, *args, **kwargs)

    plan_calls: list[str | None] = []
    orig_plan = vb_cleanup.plan_voice_bank_cleanup

    def tracked_plan(friend_name=None, keep_max=2):
        plan_calls.append(friend_name)
        return orig_plan(friend_name=friend_name, keep_max=keep_max)

    monkeypatch.setattr(vb_cleanup.sf, "info", tracked_sf_info)
    monkeypatch.setattr(vb_cleanup, "plan_voice_bank_cleanup", tracked_plan)

    # 1. execute_voice_bank_cleanup deve varrer o perfil apenas uma vez e nunca ler Gustavo
    res = vb_cleanup.execute_voice_bank_cleanup(friend_name="Luquinhas", filenames=["old.wav"], keep_max=2)
    assert res["deleted_files"] == ["old.wav"]
    assert plan_calls == ["Luquinhas"]
    assert len(sf_calls) == 4
    assert all("Gustavo" not in call for call in sf_calls)

    expected_remaining = orig_plan(friend_name="Luquinhas", keep_max=2)["friends"][0]
    assert res["remaining_plan"] == expected_remaining

    # 2. POST /api/speakers/cleanup reutiliza remaining_plan sem novo scan global na rota
    sf_calls.clear()
    plan_calls.clear()
    router_plan_calls: list[str | None] = []

    def tracked_router_plan(friend_name=None):
        router_plan_calls.append(friend_name)
        return orig_plan(friend_name=friend_name, keep_max=2)

    monkeypatch.setattr(voices_router, "reconcile_worker_processes", lambda: None)
    monkeypatch.setattr(voices_router, "ACTIVE_PROCESSES", {})
    monkeypatch.setattr(voices_router, "plan_voice_bank_cleanup", tracked_router_plan)
    monkeypatch.setattr(
        voices_router,
        "execute_voice_bank_cleanup",
        lambda friend_name, filenames=None: vb_cleanup.execute_voice_bank_cleanup(
            friend_name=friend_name, filenames=filenames, keep_max=2
        ),
    )

    client = TestClient(app_main.app, headers={"X-Banido-Token": app_main.API_AUTH_TOKEN})
    resp = client.post("/api/speakers/cleanup", json={"friend_name": "Luquinhas", "filenames": ["short.wav"]})
    assert resp.status_code == 200
    body = resp.json()
    assert "plan" not in body
    assert body["cleanup"]["deleted_files"] == ["short.wav"]
    assert router_plan_calls == []
    assert plan_calls == ["Luquinhas"]
    assert all("Gustavo" not in call for call in sf_calls)
    assert body["plan_update"]["removed_friends"] == []
    assert len(body["plan_update"]["updated_friends"]) == 1
    assert body["plan_update"]["updated_friends"][0]["friend"] == "Luquinhas"
    assert body["plan_update"]["updated_friends"][0]["delete_count"] == 0
    assert body["plan_update"]["updated_friends"][0]["total_wavs"] == 2

    # 3. Mock sem remaining_plan não quebra a rota e devolve updated_friends vazio
    monkeypatch.setattr(voices_router, "execute_voice_bank_cleanup", lambda **k: {"removed": []})
    fallback_resp = client.post("/api/speakers/cleanup", json={"friend_name": "Luquinhas", "filenames": []})
    assert fallback_resp.status_code == 200
    assert fallback_resp.json()["plan_update"] == {"updated_friends": [], "removed_friends": []}
