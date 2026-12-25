"""Mosaicos adicionais para sessões longas (B8): um por hora e um com as mudanças de cena.

Analogia: 16 fotos para um dia inteiro de viagem deixam de fora a troca de cidade. Um álbum por hora,
mais um álbum só com os momentos em que a paisagem mudou, mostra melhor a história.

O mosaico principal ({id}_mosaic.jpg, 16 quadros na sessão inteira) continua igual. Os extras são
{id}_mosaic_h01.jpg, _h02.jpg... (um por hora, só em vídeos com mais de 1 hora) e {id}_mosaic_scenes.jpg.
"""
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from collections.abc import Callable

from PIL import Image, ImageChops, ImageStat

from app.mosaic_generator import extract_frames, generate_video_mosaic, get_video_duration

FRAMES_PER_MOSAIC = 16
HOUR = 3600.0
MIN_WINDOW_SEC = 600.0           # não faz mosaico de uma "hora" com menos de 10 minutos
SCENE_SAMPLE_STEP = 300.0        # uma amostra a cada 5 minutos (mínimo)
SCENE_MAX_SAMPLES = 48
SCENE_MIN_FRAMES = 4             # menos que isso não vale um mosaico
SCENE_DEFAULT_THRESHOLD = 0.25   # diferença média (0 a 1) entre amostras vizinhas; NÃO validado com gravações reais
DEFAULT_MAX_MOSAICS = 12
DEFAULT_MOSAIC_WORKERS = 2
MAX_MOSAIC_WORKERS = 4


def get_mosaic_workers() -> int:
    try:
        value = int(os.getenv("BANIDO_MOSAIC_WORKERS", "").strip())
        if 1 <= value <= MAX_MOSAIC_WORKERS:
            return value
    except ValueError:
        pass
    return DEFAULT_MOSAIC_WORKERS


def get_max_mosaics() -> int:
    try:
        value = int(os.getenv("BANIDO_MAX_MOSAICS", "").strip())
        if 1 <= value <= 30:
            return value
    except ValueError:
        pass
    return DEFAULT_MAX_MOSAICS


def get_scene_threshold() -> float:
    try:
        value = float(os.getenv("BANIDO_SCENE_THRESHOLD", "").strip().replace(",", "."))
        if 0.02 <= value <= 0.9:
            return value
    except ValueError:
        pass
    return SCENE_DEFAULT_THRESHOLD


def plan_hourly_windows(duration: float, max_windows: int) -> list[tuple[float, float]]:
    """Janelas de uma hora (início, fim). Vídeo de até 1 hora não ganha mosaicos por hora."""
    if duration <= HOUR or max_windows <= 0:
        return []
    windows: list[tuple[float, float]] = []
    start = 0.0
    while start < duration and len(windows) < max_windows:
        end = min(start + HOUR, duration)
        if end - start >= MIN_WINDOW_SEC:
            windows.append((start, end))
        start += HOUR
    return windows


def window_timestamps(start: float, end: float, n: int = FRAMES_PER_MOSAIC) -> list[float]:
    """n instantes entre 3% e 97% da janela (mesma regra do mosaico principal)."""
    length = end - start
    return [start + length * (0.03 + 0.94 * (i / max(1, n - 1))) for i in range(n)]


def pick_scene_times(samples: list[tuple[float, float]], threshold: float, limit: int = FRAMES_PER_MOSAIC) -> list[float]:
    """
    `samples` = [(instante, diferença para a amostra anterior)]. Devolve até `limit` instantes cuja
    diferença passa do limiar (os maiores saltos), em ordem cronológica.
    """
    strong = [(t, d) for t, d in samples if d >= threshold]
    strong.sort(key=lambda x: x[1], reverse=True)
    return sorted(t for t, _ in strong[:limit])


def _load_grayscale(path: Path) -> Image.Image:
    with Image.open(path) as img:
        return img.convert("L")


def _grayscale_difference(ga: Image.Image, gb: Image.Image) -> float:
    return ImageStat.Stat(ImageChops.difference(ga, gb)).mean[0] / 255.0


def _frame_difference(a: Path, b: Path) -> float:
    return _grayscale_difference(_load_grayscale(a), _load_grayscale(b))


def detect_scene_changes(video_path: Path, duration: float, work_dir: Path) -> list[tuple[float, float]]:
    """
    Amostra quadros pequenos (64x36) em intervalos regulares, por saltos do FFmpeg (sem decodificar o
    vídeo inteiro), e mede a diferença entre amostras vizinhas. Devolve [(instante, diferença)].
    """
    step = max(SCENE_SAMPLE_STEP, duration / SCENE_MAX_SAMPLES)
    times = []
    t = step
    while t < duration:
        times.append(t)
        t += step
    if len(times) < 2:
        return []

    work_dir.mkdir(parents=True, exist_ok=True)
    frames: list[Path | None] = []
    for i in range(0, len(times), FRAMES_PER_MOSAIC):
        batch_dir = work_dir / f"b{i}"
        batch_dir.mkdir(exist_ok=True)
        got, _ = extract_frames(video_path, times[i:i + FRAMES_PER_MOSAIC], batch_dir, 64, 36)
        frames.extend(got or [None] * len(times[i:i + FRAMES_PER_MOSAIC]))

    samples = []
    prev_gray: Image.Image | None = None
    if frames and frames[0] and frames[0].exists():
        prev_gray = _load_grayscale(frames[0])

    for k in range(1, len(times)):
        curr_path = frames[k]
        if curr_path and curr_path.exists():
            curr_gray = _load_grayscale(curr_path)
            if prev_gray is not None:
                samples.append((times[k], _grayscale_difference(prev_gray, curr_gray)))
            prev_gray = curr_gray
        else:
            prev_gray = None
    return samples


def _run_scene_mosaic(video_path: Path, mosaics_dir: Path, video_id: int, duration: float, scenes_path: Path) -> None:
    work = mosaics_dir / f"temp_scene_{video_id}"
    try:
        samples = detect_scene_changes(video_path, duration, work)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    times = pick_scene_times(samples, get_scene_threshold())
    if len(times) >= SCENE_MIN_FRAMES:
        generate_video_mosaic(video_path, scenes_path, timestamps=times)


def ensure_extra_mosaics(video_path: Path, mosaics_dir: Path, video_id: int, duration: float | None = None) -> list[Path]:
    """
    Gera (ou reaproveita) os mosaicos extras do vídeo e devolve os caminhos existentes, em ordem.
    Nunca levanta erro: se algo falhar, a análise segue só com o mosaico principal.
    """
    try:
        duration = duration or get_video_duration(video_path)
        budget = get_max_mosaics() - 1  # o principal já conta
        if budget <= 0:
            return []

        windows = plan_hourly_windows(duration, budget)
        hourly_specs = [
            (mosaics_dir / f"{video_id}_mosaic_h{n:02d}.jpg", window_timestamps(start, end))
            for n, (start, end) in enumerate(windows, start=1)
        ]
        scenes_path = mosaics_dir / f"{video_id}_mosaic_scenes.jpg"
        can_try_scenes = duration > 2 * SCENE_SAMPLE_STEP
        schedule_scenes_concurrently = can_try_scenes and len(hourly_specs) < budget

        tasks: list[tuple[str, Callable[..., Any], tuple[Any, ...], dict[str, Any]]] = []
        for path, ts in hourly_specs:
            if not path.exists():
                tasks.append((path.name, generate_video_mosaic, (video_path, path), {"timestamps": ts}))
        if schedule_scenes_concurrently and not scenes_path.exists():
            tasks.append((scenes_path.name, _run_scene_mosaic, (video_path, mosaics_dir, video_id, duration, scenes_path), {}))

        if tasks:
            max_workers = min(get_mosaic_workers(), len(tasks))
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = [
                    (label, pool.submit(fn, *args, **kwargs))
                    for label, fn, args, kwargs in tasks
                ]
                for label, future in futures:
                    try:
                        future.result()
                    except Exception as e:
                        print(f"[MOSAICO] Aviso: falha ao gerar {label} ({e}).", flush=True)

        out: list[Path] = [path for path, _ in hourly_specs if path.exists()]

        if len(out) < budget and can_try_scenes:
            if not schedule_scenes_concurrently and not scenes_path.exists():
                try:
                    _run_scene_mosaic(video_path, mosaics_dir, video_id, duration, scenes_path)
                except Exception as e:
                    print(f"[MOSAICO] Aviso: falha ao gerar {scenes_path.name} ({e}).", flush=True)
            if scenes_path.exists():
                out.append(scenes_path)

        return out
    except Exception as e:
        print(f"[MOSAICO] Aviso: mosaicos adicionais não gerados ({e}). Seguindo só com o principal.", flush=True)
        return []
