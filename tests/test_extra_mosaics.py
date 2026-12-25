"""B8: mosaicos adicionais por hora e em mudanças de cena."""

from pathlib import Path

from PIL import Image

from app import extra_mosaics as em


def test_video_de_ate_uma_hora_nao_ganha_mosaico_por_hora():
    assert em.plan_hourly_windows(3000, 11) == []
    assert em.plan_hourly_windows(3600, 11) == []


def test_janelas_por_hora_e_resto_curto_ignorado():
    assert em.plan_hourly_windows(3 * 3600 + 120, 11) == [(0, 3600), (3600, 7200), (7200, 10800)]
    assert em.plan_hourly_windows(3600 + 900, 11) == [(0, 3600), (3600, 4500)]
    assert len(em.plan_hourly_windows(20 * 3600, 5)) == 5


def test_instantes_ficam_entre_3_e_97_por_cento_da_janela():
    ts = em.window_timestamps(3600, 7200)
    assert len(ts) == 16
    assert abs(ts[0] - (3600 + 3600 * 0.03)) < 1e-6 and abs(ts[-1] - (3600 + 3600 * 0.97)) < 1e-6


def test_escolha_dos_saltos_de_cena_pega_os_maiores_em_ordem():
    amostras = [(300, 0.1), (600, 0.6), (900, 0.3), (1200, 0.9), (1500, 0.2)]
    assert em.pick_scene_times(amostras, 0.25) == [600, 900, 1200]
    assert em.pick_scene_times(amostras, 0.25, limit=2) == [600, 1200]
    assert em.pick_scene_times(amostras, 0.95) == []


def test_limites_por_env(monkeypatch):
    monkeypatch.setenv("BANIDO_MAX_MOSAICS", "5")
    monkeypatch.setenv("BANIDO_SCENE_THRESHOLD", "0,4")
    assert em.get_max_mosaics() == 5 and em.get_scene_threshold() == 0.4
    monkeypatch.setenv("BANIDO_MAX_MOSAICS", "999")
    monkeypatch.setenv("BANIDO_SCENE_THRESHOLD", "x")
    assert em.get_max_mosaics() == 12 and em.get_scene_threshold() == 0.25


def test_ensure_gera_por_hora_respeita_limite_e_reaproveita(tmp_path, monkeypatch):
    chamadas = []

    def fake_mosaic(video, out, num_cols=4, num_rows=4, timestamps=None):
        chamadas.append((out.name, len(timestamps)))
        Image.new("RGB", (8, 8)).save(out)
        return True

    monkeypatch.setattr(em, "generate_video_mosaic", fake_mosaic)
    monkeypatch.setattr(em, "detect_scene_changes", lambda *a, **k: [(300 * i, 0.5) for i in range(1, 8)])
    out = em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 7, duration=2.5 * 3600)
    nomes = [p.name for p in out]
    assert nomes == ["7_mosaic_h01.jpg", "7_mosaic_h02.jpg", "7_mosaic_h03.jpg", "7_mosaic_scenes.jpg"]
    n = len(chamadas)
    em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 7, duration=2.5 * 3600)
    assert len(chamadas) == n  # já existem: não gera de novo

    monkeypatch.setenv("BANIDO_MAX_MOSAICS", "3")
    out2 = em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 8, duration=5 * 3600)
    assert len(out2) <= 2


def test_cena_sem_saltos_suficientes_nao_gera_mosaico(tmp_path, monkeypatch):
    monkeypatch.setattr(
        em, "generate_video_mosaic", lambda *a, **k: (_ for _ in ()).throw(AssertionError("não deveria gerar"))
    )
    monkeypatch.setattr(em, "detect_scene_changes", lambda *a, **k: [(300, 0.5), (600, 0.1)])
    assert em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 1, duration=1800) == []


def test_falha_nunca_levanta(tmp_path, monkeypatch):
    monkeypatch.setattr(em, "get_video_duration", lambda p: (_ for _ in ()).throw(RuntimeError("ffprobe")))
    assert em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 1) == []


def test_diferenca_entre_quadros(tmp_path):
    a, b, c = tmp_path / "a.jpg", tmp_path / "b.jpg", tmp_path / "c.jpg"
    Image.new("RGB", (64, 36), (0, 0, 0)).save(a)
    Image.new("RGB", (64, 36), (255, 255, 255)).save(b)
    Image.new("RGB", (64, 36), (0, 0, 0)).save(c)
    assert em._grayscale_difference(em._load_grayscale(a), em._load_grayscale(b)) > 0.9
    assert em._grayscale_difference(em._load_grayscale(a), em._load_grayscale(c)) < 0.01


def test_get_mosaic_workers_respeita_env_e_valida_faixa(monkeypatch):
    monkeypatch.delenv("BANIDO_MOSAIC_WORKERS", raising=False)
    assert em.get_mosaic_workers() == 2
    monkeypatch.setenv("BANIDO_MOSAIC_WORKERS", "3")
    assert em.get_mosaic_workers() == 3
    for invalido in ("0", "-1", "9", "abc", ""):
        monkeypatch.setenv("BANIDO_MOSAIC_WORKERS", invalido)
        assert em.get_mosaic_workers() == 2


def test_detect_scene_changes_decodifica_cada_quadro_uma_unica_vez_e_mantem_pontuacao(tmp_path, monkeypatch):
    duration = 6 * 3600.0
    step = max(em.SCENE_SAMPLE_STEP, duration / em.SCENE_MAX_SAMPLES)
    times = []
    t = step
    while t < duration:
        times.append(t)
        t += step
    assert len(times) == 47

    src_dir = tmp_path / "src_frames"
    src_dir.mkdir()
    frame_paths = []
    for i in range(len(times)):
        p = src_dir / f"s_{i:02d}.jpg"
        val = (i * 37) % 256
        Image.new("RGB", (64, 36), (val, (val * 2) % 256, (255 - val) % 256)).save(p)
        frame_paths.append(p)

    expected = [
        (times[k], em._grayscale_difference(em._load_grayscale(frame_paths[k - 1]), em._load_grayscale(frame_paths[k])))
        for k in range(1, len(times))
    ]

    cursor = {"idx": 0}

    def fake_extract(video_path, batch_ts, batch_dir, width, height):
        start = cursor["idx"]
        cursor["idx"] += len(batch_ts)
        return frame_paths[start : start + len(batch_ts)], True

    open_calls = []
    orig_open = em.Image.open

    def counting_open(fp, *args, **kwargs):
        open_calls.append(Path(fp))
        return orig_open(fp, *args, **kwargs)

    monkeypatch.setattr(em, "extract_frames", fake_extract)
    monkeypatch.setattr(em.Image, "open", counting_open)

    got = em.detect_scene_changes(Path("v.mkv"), duration, tmp_path / "work")
    assert len(open_calls) == len(times) == 47
    assert got == expected


def test_detect_scene_changes_com_quadro_ausente_no_meio_mantem_pontuacao_exata(tmp_path, monkeypatch):
    duration = 7 * em.SCENE_SAMPLE_STEP + 1.0  # gera 7 instantes
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    raw_frames = []
    for i in range(7):
        if i == 2:
            raw_frames.append(None)
            continue
        p = src_dir / f"f_{i}.jpg"
        v = 250 if i % 2 else 10
        Image.new("RGB", (64, 36), (v, v, v)).save(p)
        raw_frames.append(p)

    times = [em.SCENE_SAMPLE_STEP * (i + 1) for i in range(7)]
    expected = [
        (times[k], em._grayscale_difference(em._load_grayscale(raw_frames[k - 1]), em._load_grayscale(raw_frames[k])))
        for k in range(1, len(times))
        if raw_frames[k] is not None and raw_frames[k - 1] is not None
    ]

    monkeypatch.setattr(em, "extract_frames", lambda vp, ts, bd, w, h: (raw_frames[: len(ts)], True))
    open_calls = []
    orig_open = em.Image.open

    def counting_open(fp, *args, **kwargs):
        open_calls.append(Path(fp))
        return orig_open(fp, *args, **kwargs)

    monkeypatch.setattr(em.Image, "open", counting_open)
    got = em.detect_scene_changes(Path("v.mkv"), duration, tmp_path / "work")
    assert len(open_calls) == 6
    assert got == expected


def test_ensure_extra_mosaics_executa_em_paralelo_com_ordem_deterministica(tmp_path, monkeypatch):
    import threading
    import time

    barrier = threading.Barrier(2, timeout=5)
    overlapped = {"ok": False}

    def fake_mosaic(video, out, num_cols=4, num_rows=4, timestamps=None):
        if out.name in ("10_mosaic_h01.jpg", "10_mosaic_h02.jpg"):
            barrier.wait()
            overlapped["ok"] = True
        if out.name == "10_mosaic_h01.jpg":
            time.sleep(0.05)  # garante que h02 conclua antes de h01
        Image.new("RGB", (8, 8)).save(out)
        return True

    monkeypatch.setenv("BANIDO_MOSAIC_WORKERS", "2")
    monkeypatch.setattr(em, "generate_video_mosaic", fake_mosaic)
    monkeypatch.setattr(em, "detect_scene_changes", lambda *a, **k: [(300 * i, 0.5) for i in range(1, 7)])

    out = em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 10, duration=2.5 * 3600)
    assert overlapped["ok"] is True
    assert [p.name for p in out] == [
        "10_mosaic_h01.jpg",
        "10_mosaic_h02.jpg",
        "10_mosaic_h03.jpg",
        "10_mosaic_scenes.jpg",
    ]
    assert not (tmp_path / "temp_scene_10").exists()


def test_ensure_extra_mosaics_isola_excecao_em_worker_sem_derrubar_demais(tmp_path, monkeypatch, capsys):
    def fake_mosaic(video, out, num_cols=4, num_rows=4, timestamps=None):
        if out.name == "11_mosaic_h02.jpg":
            raise RuntimeError("falha simulada no worker")
        Image.new("RGB", (8, 8)).save(out)
        return True

    monkeypatch.setenv("BANIDO_MOSAIC_WORKERS", "2")
    monkeypatch.setattr(em, "generate_video_mosaic", fake_mosaic)
    monkeypatch.setattr(em, "detect_scene_changes", lambda *a, **k: [(300 * i, 0.5) for i in range(1, 7)])

    out = em.ensure_extra_mosaics(Path("v.mkv"), tmp_path, 11, duration=2.5 * 3600)
    assert [p.name for p in out] == [
        "11_mosaic_h01.jpg",
        "11_mosaic_h03.jpg",
        "11_mosaic_scenes.jpg",
    ]
    stdout = capsys.readouterr().out
    assert "falha ao gerar 11_mosaic_h02.jpg" in stdout
