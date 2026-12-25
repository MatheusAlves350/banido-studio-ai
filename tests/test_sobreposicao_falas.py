"""Testes de falas sobrepostas (issue #5): SRT, mesclagem, eco, resgate, amostras e frontend."""

from pathlib import Path

import numpy as np

from app.config import HOST_SPEAKER_NAME
from app.transcription.audio_tracks import _drop_mic_bleed, merge_track_segments
from app.transcription.srt import export_srt_file
from app.voice_bank_refinement import _collect_speaker_samples, _rescue_short_interjections


def test_export_srt_file_marca_sobreposta_sem_duplicar_varios(tmp_path):
    srt_path = tmp_path / "legenda.srt"
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": HOST_SPEAKER_NAME, "text": "fala normal"},
        {
            "start": 2.0,
            "end": 4.0,
            "speaker": "João",
            "overlap": True,
            "multi_speaker": False,
            "text": "fala simultânea com anfitrião",
        },
        {
            "start": 4.0,
            "end": 6.5,
            "speaker": "Vários",
            "overlap": True,
            "multi_speaker": True,
            "text": "todo mundo junto no Discord",
        },
        {
            "start": 7.0,
            "end": 9.0,
            "speaker": "Vários",
            "text": "rótulo sem flag",
        },
        {
            "start": 9.5,
            "end": 11.0,
            "speaker": "Discord",
            "multi_speaker": True,
            "overlap": True,
            "text": "flag multi_speaker com outro nome",
        },
    ]

    export_srt_file(segments, srt_path)
    content = srt_path.read_text(encoding="utf-8")

    assert f"[{HOST_SPEAKER_NAME}]: fala normal" in content
    assert "[João | sobreposta]: fala simultânea com anfitrião" in content
    assert "[Vários]: todo mundo junto no Discord" in content
    assert "[Vários]: rótulo sem flag" in content
    assert "[Vários]: flag multi_speaker com outro nome" in content
    assert "Vários | sobreposta" not in content
    assert "Discord | sobreposta" not in content


def test_merge_track_segments_tres_ou_mais_simultaneos_ordem_cronologica():
    host_segs = [
        {"start": 10.0, "end": 15.0, "speaker": HOST_SPEAKER_NAME, "text": "vou avançar agora pela direita"},
        {"start": 20.0, "end": 22.0, "speaker": HOST_SPEAKER_NAME, "text": "fala isolada"},
    ]
    discord_segs = [
        {"start": 12.0, "end": 14.0, "speaker": "Ana", "text": "cuidado na porta"},
        {"start": 11.0, "end": 13.5, "speaker": "Lucas", "text": "segura o meio"},
    ]

    merged = merge_track_segments(host_segs, discord_segs)
    assert [(s["start"], s["speaker"]) for s in merged] == [
        (10.0, HOST_SPEAKER_NAME),
        (11.0, "Lucas"),
        (12.0, "Ana"),
        (20.0, HOST_SPEAKER_NAME),
    ]
    assert all(s.get("overlap") is True for s in merged[:3])
    assert not merged[3].get("overlap")


def test_drop_mic_bleed_eco_total_reacao_curta_e_eco_parcial():
    discord = [
        {"start": 1.0, "end": 4.0, "speaker": "Discord", "text": "vamos pelo outro lado pessoal"},
    ]
    host = [
        # Eco total (ratio >= 0.8 e sobreposição >= 0.5): deve ser descartado.
        {"start": 1.1, "end": 4.0, "speaker": HOST_SPEAKER_NAME, "text": "Vamos pelo outro lado, pessoal!"},
        # Reação curta (<12 chars e <3 palavras): deve ser preservada.
        {"start": 2.0, "end": 2.6, "speaker": HOST_SPEAKER_NAME, "text": "Boa!"},
        # Eco parcial (ratio < 0.8): comportamento atual preserva como fala separada.
        {
            "start": 1.0,
            "end": 4.2,
            "speaker": HOST_SPEAKER_NAME,
            "text": "eu concordo mano vamos pelo outro lado pessoal",
        },
    ]

    kept = _drop_mic_bleed(host, discord)
    kept_texts = [s["text"] for s in kept]
    assert "Vamos pelo outro lado, pessoal!" not in kept_texts
    assert "Boa!" in kept_texts
    assert "eu concordo mano vamos pelo outro lado pessoal" in kept_texts


def test_rescue_short_interjections_diferencia_overlap_de_multi_speaker_e_ruido():
    ref = np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "Lucas", "text": "vou plantar aqui"},
        # Overlap Host×Discord (multi_speaker=False): WAV do Discord é limpo -> deve resgatar!
        {
            "start": 2.2,
            "end": 2.7,
            "speaker": "Discord",
            "overlap": True,
            "multi_speaker": False,
            "text": "vai",
        },
        {"start": 2.9, "end": 5.0, "speaker": "Lucas", "text": "cobertura"},
        # Mistura intra-Discord (multi_speaker=True): NÃO deve resgatar!
        {
            "start": 5.2,
            "end": 5.7,
            "speaker": "Discord",
            "overlap": True,
            "multi_speaker": True,
            "text": "ei",
        },
        {"start": 5.9, "end": 7.5, "speaker": "Lucas", "text": "pronto"},
        # Janela ruidosa (Soundpad/caos em [10s, 15s) -> bucket 2): NÃO deve resgatar!
        {"start": 10.0, "end": 11.5, "speaker": "Lucas", "text": "olha isso"},
        {
            "start": 11.7,
            "end": 12.2,
            "speaker": "Discord",
            "overlap": True,
            "multi_speaker": False,
            "text": "opa",
        },
        {"start": 12.4, "end": 14.0, "speaker": "Lucas", "text": "corre"},
    ]
    discord_indices = list(range(len(segments)))
    extracted_embs = {1: ref, 3: ref, 6: ref}
    noisy_windows = {2}
    known_bank = {"Lucas": {"centroid": ref}}
    generic_skip = {HOST_SPEAKER_NAME.lower(), "discord", "vários", "varios"}

    _rescue_short_interjections(
        segments,
        discord_indices,
        extracted_embs,
        noisy_windows,
        known_bank,
        {},
        {},
        generic_skip,
    )

    assert segments[1]["speaker"] == "Lucas"
    assert segments[3]["speaker"] == "Discord"
    assert segments[6]["speaker"] == "Discord"


def test_collect_speaker_samples_aceita_overlap_entre_faixas_e_bloqueia_multi_speaker_e_ruido():
    segments = [
        # Mais longa e limpa no Discord, porém overlap=True com Host -> deve ser escolhida!
        {
            "start": 0.0,
            "end": 4.5,
            "speaker": "Lucas",
            "overlap": True,
            "multi_speaker": False,
            "speaker_confidence": 0.90,
            "text": "amostra limpa sobreposta ao anfitrião",
        },
        # Curta, sem overlap -> qualidade menor.
        {
            "start": 6.0,
            "end": 7.0,
            "speaker": "Lucas",
            "overlap": False,
            "multi_speaker": False,
            "speaker_confidence": 0.70,
            "text": "curta",
        },
        # Muito longa, porém multi_speaker=True -> deve ser descartada!
        {
            "start": 20.0,
            "end": 28.0,
            "speaker": "Lucas",
            "overlap": True,
            "multi_speaker": True,
            "speaker_confidence": 0.99,
            "text": "misturada intra discord",
        },
        # Muito longa, porém em janela ruidosa (bucket 6: 30-35s) -> deve ser descartada!
        {
            "start": 30.0,
            "end": 34.5,
            "speaker": "Lucas",
            "overlap": False,
            "multi_speaker": False,
            "speaker_confidence": 0.99,
            "text": "com soundpad",
        },
    ]

    samples = _collect_speaker_samples(
        segments,
        discord_indices=[0, 1, 2, 3],
        min_sub_sim={0: 0.9, 1: 0.9, 2: 0.9, 3: 0.9},
        noisy_windows={6},
        known_bank={},
        max_sim_by_friend={},
        generic_skip={HOST_SPEAKER_NAME.lower(), "discord", "vários", "varios"},
    )

    assert samples["Lucas"]["text"] == "amostra limpa sobreposta ao anfitrião"
    assert samples["Lucas"]["segment_count"] == 4


def test_frontend_sobreposicao_ids_helper_e_textcontent():
    static_dir = Path(__file__).resolve().parent.parent / "app" / "static"
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    js = (static_dir / "js" / "transcript.js").read_text(encoding="utf-8")
    css = (static_dir / "style.css").read_text(encoding="utf-8")

    assert 'id="transcript-overlap-badge"' in html
    assert 'id="transcript-overlap-only"' in html
    assert 'for="transcript-overlap-only"' in html

    assert "function isOverlapSegment(" in js
    assert "transcript-overlap-badge" in js
    assert "transcript-overlap-only" in js
    assert "lastTranscriptVideoId" in js
    assert 'dataset.bound !== "1"' in js
    assert 'document.createElement("span")' in js
    assert "overlapMark.textContent =" in js
    assert '"Várias vozes"' in js
    assert '"Sobreposta"' in js

    assert ".transcript-row.is-overlap" in css
    assert ".tag-overlap" in css
    assert ".transcript-overlap-filter" in css
    assert ".transcript-row-text .tag-badge" in css
    assert '.transcript-search-bar input[type="search"]' in css
