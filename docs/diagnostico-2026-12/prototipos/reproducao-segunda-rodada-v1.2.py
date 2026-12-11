"""
Reprodução dos achados da segunda rodada do diagnóstico (v1.2).

Autor: Matheus Alves de Souza <matheusalvessouza1@gmail.com>
Uso (na raiz do repositório, com o ambiente de desenvolvimento ativo e FFmpeg no PATH):
    python docs/diagnostico-2026-12/prototipos/reproducao-segunda-rodada-v1.2.py

Não altera o código do aplicativo: cria vídeos sintéticos numa pasta temporária,
aponta CLIPS_DIR para ela e imprime o resultado de cada achado.
"""
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(RAIZ))

import app.lossless_media as lm  # noqa: E402
from app.ai import youtube as yt  # noqa: E402


def gerar_mkv(destino: Path, faixas_audio: int = 6, segundos: int = 20) -> None:
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30"]
    for i in range(faixas_audio):
        cmd += ["-f", "lavfi", "-i", f"sine=f={440 + 110 * i}"]
    cmd += ["-t", str(segundos), "-map", "0"]
    for i in range(faixas_audio):
        cmd += ["-map", str(i + 1)]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", str(destino)]
    subprocess.run(cmd, check=True)


def inicio_das_faixas(arquivo: Path) -> str:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,start_time", "-of", "csv=p=0", str(arquivo)],
        capture_output=True, text=True, check=True,
    ).stdout
    return " | ".join(out.split())


def main() -> None:
    base = Path(tempfile.mkdtemp(prefix="banido teste "))
    pasta = base / "Gravações ção"
    pasta.mkdir()
    lm.CLIPS_DIR = base / "Cortes"
    fonte = pasta / "sessão completa 🎮 [ARK] #1.mkv"
    gerar_mkv(fonte)

    print("\n[F19] Corte rápido começa sem som")
    r = lm.export_lossless_highlight(fonte, 3, 8, "Corte rápido")
    print("  faixas (tipo,início):", inicio_das_faixas(Path(r["clip_path"])))
    print("  conferência:", r["verification"]["status"], "-", r["verification"]["message"])

    print("\n[F17] Dois cortes simultâneos com o mesmo título")
    resultados = []
    def cortar(a, b):
        resultados.append(lm.export_lossless_highlight(fonte, a, b, "Mesmo título", boost_discord=False))
    t = [threading.Thread(target=cortar, args=(1, 4)), threading.Thread(target=cortar, args=(10, 18))]
    [x.start() for x in t]
    [x.join() for x in t]
    for res in resultados:
        print("  sucesso:", res["success"], "| arquivo:", res["filename"], "| pedido:", res["duration"], "s")
    print("  arquivos com esse título na pasta:", len(list(lm.CLIPS_DIR.glob("*Mesmo título*"))))

    print("\n[F20] Renomear pareia o MKV com uma legenda antiga")
    ren = base / "renomear"
    ren.mkdir()
    mkv = ren / "2026-12-10 21-00-00.mkv"
    shutil.copy(fonte, mkv)
    (ren / "2026-12-10 21-00-00.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nlegenda certa\n", encoding="utf-8")
    (ren / "2026-12-10 21-00-00 - ARK - Noite.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nlegenda antiga\n", encoding="utf-8")
    r = lm.rename_mkv_and_srt(mkv, "Noite", "ARK")
    par = Path(r["new_path"]).with_suffix(".srt")
    print("  MKV:", r["new_name"], "| legenda gravada no banco:", Path(r["srt_path"]).name)
    print("  legenda com o mesmo nome do MKV diz:", par.read_text(encoding="utf-8").strip().splitlines()[-1])

    print("\n[F23] Tempo 'inf' ou duração 'nan' na gravação de capítulos")
    for rotulo, args in (("capítulo 'inf'", ([{"time": "inf", "title": "x"}], [], 100.0, "chapters")),
                         ("duração nan", ([{"time": "00:00:10", "title": "x"}], [], float("nan"), "chapters"))):
        try:
            lm._build_chapter_entries(*args)
            print(" ", rotulo, "-> sem erro")
        except Exception as e:  # o objetivo é mostrar a exceção
            print(" ", rotulo, "->", type(e).__name__, e)

    print("\n[F24] Segmento nulo na lista de falas")
    try:
        yt.normalize_ai_data({"segments": [None]}, 100.0)
        print("  sem erro")
    except Exception as e:
        print("  ", type(e).__name__, e)

    print("\nPasta temporária:", base)


if __name__ == "__main__":
    main()
