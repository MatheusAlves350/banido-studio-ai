"""Sugestão de miniatura (B6): 3 a 5 quadros nítidos nos picos de hype, em 1280x720.

Analogia: a capa do livro é o que faz a pessoa parar na prateleira. Aqui o programa folheia os
melhores momentos e separa as capas mais nítidas, sem tela de carregamento, menu ou imagem escura.
"""

import re
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

from PIL import Image, ImageFilter, ImageStat

from app.mosaic_generator import extract_frames
from app.timecode import format_seconds_to_hhmmss
from app.win_fs import safe_replace_windows, safe_rmtree_windows, safe_unlink_windows
from app.win_subproc import run_silent

THUMB_W, THUMB_H = 1280, 720
CANDIDATES = 10
MIN_PICK, MAX_PICK = 3, 5
MIN_GAP_SEC = 90.0
HYPE_PEAK = 75
MIN_BRIGHTNESS, MAX_BRIGHTNESS = 28.0, 232.0  # abaixo/acima disso: escuro demais ou estourado
MIN_CONTRAST = 22.0  # desvio padrão da luminosidade; tela lisa (carregamento/menu)
MIN_SHARPNESS = 8.0  # variância das bordas; abaixo disso o quadro está borrado

MAX_WORDS_TEXT = 4
THUMBNAIL_URL_RE = re.compile(r"^/mosaics/\d+_thumb_(?:\d+|manual_[A-Za-z0-9_-]+)\.jpg$")
MIN_THUMBNAIL_BYTES = 1000


def is_safe_thumbnail_url(url: Any) -> bool:
    """Confere se a URL aponta para um arquivo de miniatura gerado sob /mosaics/."""
    return isinstance(url, str) and bool(THUMBNAIL_URL_RE.fullmatch(url))


def sanitize_thumbnails(raw: Any) -> dict[str, Any]:
    """Filtra entradas inválidas de thumbnails.frames antes de expor os dados ao cliente."""
    if not isinstance(raw, dict):
        return {"frames": [], "texts": []}
    raw_frames = raw.get("frames")
    frames = [
        frame
        for frame in (raw_frames if isinstance(raw_frames, list) else [])
        if isinstance(frame, dict) and is_safe_thumbnail_url(frame.get("url"))
    ]
    raw_texts = raw.get("texts")
    texts = [t for t in (raw_texts if isinstance(raw_texts, list) else []) if isinstance(t, str)]
    return {"frames": frames, "texts": texts}


def candidate_times(ai_data: dict[str, Any], duration: float, limit: int = CANDIDATES) -> list[float]:
    """Instantes dos maiores picos de hype (afastados entre si); sem telemetria, usa os melhores momentos."""
    picks: list[float] = []
    gap = min(MIN_GAP_SEC, max(5.0, duration / 12.0))  # vídeos curtos aceitam candidatos mais próximos

    def _add(t: float) -> None:
        if 0 < t < duration and all(abs(t - p) >= gap for p in picks):
            picks.append(t)

    peaks = sorted(
        (h for h in (ai_data.get("hype_scores") or []) if h.get("score", 0) >= HYPE_PEAK),
        key=lambda h: h["score"],
        reverse=True,
    )
    for h in peaks:
        if len(picks) >= limit:
            break
        _add((float(h["start"]) + float(h["end"])) / 2)

    if len(picks) < MIN_PICK + 2:
        for hl in sorted(ai_data.get("highlights") or [], key=lambda x: x.get("score", 0), reverse=True):
            if len(picks) >= limit:
                break
            _add((float(hl["start"]) + float(hl["end"])) / 2)

    if len(picks) < MIN_PICK + 2 and duration > 0:
        for frac in (0.2, 0.35, 0.5, 0.65, 0.8):
            _add(duration * frac)
    return sorted(picks)


def frame_quality(img: Image.Image) -> dict[str, float]:
    """Luminosidade média, contraste e nitidez simples (variância das bordas) de um quadro."""
    gray = img.convert("L").resize((320, 180))
    stat = ImageStat.Stat(gray)
    edges = ImageStat.Stat(gray.filter(ImageFilter.FIND_EDGES))
    return {"brightness": stat.mean[0], "contrast": stat.stddev[0], "sharpness": edges.var[0]}


def is_usable(q: dict[str, float]) -> bool:
    return (
        MIN_BRIGHTNESS <= q["brightness"] <= MAX_BRIGHTNESS
        and q["contrast"] >= MIN_CONTRAST
        and q["sharpness"] >= MIN_SHARPNESS
    )


def pick_best(scored: list[tuple[float, dict[str, float]]], n: int = MAX_PICK) -> list[int]:
    """Índices dos até `n` melhores quadros utilizáveis (mais nítidos primeiro). Se poucos servirem, completa
    com os mais nítidos entre os demais, até no mínimo MIN_PICK, para nunca devolver lista vazia."""
    order = sorted(range(len(scored)), key=lambda i: scored[i][1]["sharpness"], reverse=True)
    good = [i for i in order if is_usable(scored[i][1])]
    chosen = good[:n]
    if len(chosen) < MIN_PICK:
        chosen += [i for i in order if i not in chosen][: MIN_PICK - len(chosen)]
    return chosen


def clean_thumbnail_text(raw: str) -> str:
    """Até 4 palavras, sem colchetes, aspas ou ponto final."""
    txt = (raw or "").strip().splitlines()[0] if (raw or "").strip() else ""
    txt = txt.replace("[", "").replace("]", "").strip().strip("\"'“”-•*0123456789. ").strip()
    words = txt.split()
    return " ".join(words[:MAX_WORDS_TEXT]).rstrip(".!,;:")


def suggest_thumbnail_texts(ai_data: dict[str, Any], generate) -> list[str]:
    """Dois textos curtos de chamada. `generate(system, user, temperatura)` faz a chamada à IA."""
    from app.ai.schema import TEMPERATURE_CREATIVE

    game = str(ai_data.get("main_game") or "").strip()
    summary = str(ai_data.get("session_summary") or "").strip()
    system = (
        "Você cria textos curtos para miniaturas de YouTube de um canal de gameplay entre amigos, em português do Brasil. "
        f"Cada texto tem NO MÁXIMO {MAX_WORDS_TEXT} palavras, sem colchetes e sem emojis."
    )
    user = (
        f"Jogo: {game}\nResumo: {summary}\n"
        "Escreva 2 textos de chamada diferentes, um por linha, sem numeração e sem explicação."
    )
    lines = [ln for ln in (generate(system, user, TEMPERATURE_CREATIVE) or "").splitlines() if ln.strip()]
    texts: list[str] = []
    for ln in lines:
        t = clean_thumbnail_text(ln)
        if t and t.lower() not in [x.lower() for x in texts]:
            texts.append(t)
    return texts[:2]


def _is_valid_thumbnail_file(path: Path) -> bool:
    """Confirma que o arquivo temporário de miniatura existe e não está vazio."""
    try:
        return path.is_file() and path.stat().st_size > 0
    except OSError:
        return False


def generate_thumbnails(
    video_path: Path, out_dir: Path, video_id: int, ai_data: dict[str, Any], duration: float
) -> list[dict[str, Any]]:
    """Extrai candidatos em 1280x720, descarta os ruins e salva os melhores como {id}_thumb_N.jpg."""
    times = candidate_times(ai_data, duration)
    if not times:
        return []

    out_dir.mkdir(parents=True, exist_ok=True)
    work = out_dir / f"temp_thumb_{video_id}"
    try:
        if work.exists():
            safe_rmtree_windows(work, missing_ok=True)
        work.mkdir(parents=True, exist_ok=True)
        frames, _ = extract_frames(video_path, times, work, THUMB_W, THUMB_H)
        valid: list[tuple[float, Path, dict[str, float]]] = []
        for t, f in zip(times, frames or []):
            if f is not None and Path(f).exists():
                with Image.open(f) as im:
                    valid.append((t, Path(f), frame_quality(im)))
        if not valid:
            return []

        chosen = pick_best([(t, q) for t, _, q in valid])
        staged: list[tuple[Path, Path, dict[str, Any]]] = []
        for n, idx in enumerate(sorted(chosen, key=lambda i: valid[i][0]), start=1):
            t, path, q = valid[idx]
            thumb_name = f"{video_id}_thumb_{n}.jpg"
            staged_path = work / thumb_name
            dest = out_dir / thumb_name
            with Image.open(path) as im:
                im.convert("RGB").save(staged_path, quality=92)
            if not _is_valid_thumbnail_file(staged_path):
                return []
            staged.append(
                (
                    staged_path,
                    dest,
                    {
                        "name": dest.name,
                        "url": f"/mosaics/{dest.name}",
                        "time": round(t, 1),
                        "time_label": format_seconds_to_hhmmss(t, mode="round"),
                        "sharpness": round(q["sharpness"], 1),
                    },
                )
            )
        if not staged:
            return []

        new_names: set[str] = set()
        results: list[dict[str, Any]] = []
        for staged_path, dest, meta in staged:
            safe_replace_windows(staged_path, dest)
            new_names.add(dest.name)
            results.append(meta)

        for old in out_dir.glob(f"{video_id}_thumb_*.jpg"):
            if old.name not in new_names and "_thumb_manual_" not in old.name:
                safe_unlink_windows(old, missing_ok=True)
        return results
    finally:
        try:
            safe_rmtree_windows(work, missing_ok=True)
        except OSError:
            pass


def _extract_thumbnail_ffmpeg(video_path: Path, ts_str: str, temp_frame: Path, use_cuda: bool = True) -> bool:
    cmd = ["ffmpeg", "-y"]
    if use_cuda:
        cmd.extend(["-hwaccel", "cuda"])
    cmd.extend(
        [
            "-an",
            "-sn",
            "-dn",
            "-ss",
            ts_str,
            "-i",
            str(video_path),
            "-frames:v",
            "1",
            "-vf",
            f"scale={THUMB_W}:{THUMB_H}",
            "-q:v",
            "2",
            str(temp_frame),
        ]
    )
    try:
        res = run_silent(cmd, capture_output=True, check=False, timeout=30)
    except subprocess.TimeoutExpired:
        temp_frame.unlink(missing_ok=True)
        return False
    return res.returncode == 0 and temp_frame.exists() and temp_frame.stat().st_size > MIN_THUMBNAIL_BYTES


def capture_thumbnail_frame(video_path: Path, out_dir: Path, video_id: int, time_sec: float) -> dict[str, Any]:
    """Extrai um único quadro em 1280x720 no instante pedido e salva como {video_id}_thumb_manual_{stamp}.jpg."""
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_time = max(0.0, float(time_sec))
    ts_str = f"{safe_time:.3f}"

    with tempfile.NamedTemporaryFile(
        dir=out_dir,
        prefix=f".{video_id}_thumb_manual_",
        suffix=".tmp.jpg",
        delete=False,
    ) as tf:
        tmp_path = Path(tf.name)

    try:
        extracted = _extract_thumbnail_ffmpeg(video_path, ts_str, tmp_path, use_cuda=True)
        if not extracted:
            tmp_path.unlink(missing_ok=True)
            extracted = _extract_thumbnail_ffmpeg(video_path, ts_str, tmp_path, use_cuda=False)
        if not extracted or not tmp_path.exists() or tmp_path.stat().st_size <= MIN_THUMBNAIL_BYTES:
            raise RuntimeError("Não foi possível extrair um quadro válido deste instante do vídeo.")

        try:
            with Image.open(tmp_path) as im:
                im.load()
                quality = frame_quality(im)
        except Exception as exc:
            raise RuntimeError("O quadro capturado ficou corrompido ou incompleto.") from exc

        stamp = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"
        dest = out_dir / f"{video_id}_thumb_manual_{stamp}.jpg"
        safe_replace_windows(tmp_path, dest)
        return {
            "name": dest.name,
            "url": f"/mosaics/{dest.name}",
            "time": round(safe_time, 2),
            "time_label": format_seconds_to_hhmmss(safe_time, mode="round"),
            "sharpness": round(quality["sharpness"], 1),
            "source": "manual",
        }
    finally:
        tmp_path.unlink(missing_ok=True)
