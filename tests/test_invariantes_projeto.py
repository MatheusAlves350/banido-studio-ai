"""Invariantes mecânicas do projeto que substituem instruções em prosa do AGENTS.md.

Cobre:
1. Substituição atômica segura de vídeos .mkv exclusivamente via ``_validate_and_replace_mkv``
   (validando tamanho, contagem de streams e duração) + descarte de temporários truncados.
2. Ausência de ``alert()`` e ``confirm()`` bloqueantes na interface web e validação de sintaxe JS (``node --check``).
3. ``encoding=`` explícito em leituras/escritas de texto em ``app/`` (evita ``cp1252`` no Windows).
4. Exigência de ``X-Banido-Token`` em 100% das rotas ``/api/*`` e ``POST /logout``.
5. Isolamento padrão de vozes em subprocesso, liberação de VRAM do Whisper antes de outros modelos
   e suporte aos 3 layouts de áudio do OBS (6, 2 e 1 faixa).
6. Nomes imutáveis ``BanidoStudio-Setup.exe`` e ``BanidoStudio-Setup.exe.sha256`` sincronizados
   entre código, Inno Setup e workflow de release.
7. Catracas de qualidade (``pyproject.toml``, ``mypy.ini``, skips) e higiene de arquivos rastreados.
"""

from __future__ import annotations

import ast
import configparser
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import audio_pipeline, config, lossless_media, release_updater
from app.main import app

RAIZ = Path(__file__).resolve().parent.parent
APP_DIR = RAIZ / "app"
STATIC_DIR = APP_DIR / "static"
TESTS_DIR = RAIZ / "tests"

# Trocas de arquivo permitidas fora de _validate_and_replace_mkv (não sobrescrevem
# gravações .mkv originais do usuário). app/win_fs.py é a própria implementação.
SUBSTITUICOES_ATOMICAS_NAO_MKV: set[tuple[str, str | None]] = {
    ("app/backup.py", "create_backup"),
    ("app/backup.py", "restore_backup"),
    ("app/clip_preview.py", "_write_waveform_json"),
    ("app/clip_preview.py", "build_preview_proxy"),
    ("app/crash_capture.py", "_atomic_write_text"),
    ("app/cut_batch.py", "_finalize_merged_compilation"),
    ("app/first_run.py", "upsert_env"),
    ("app/lossless_media.py", "rename_mkv_and_srt"),
    ("app/model_catalog.py", "_write_disk_cache"),
    ("app/obs_fixer.py", "atomic_write_bytes"),
    ("app/release_updater.py", "download_installer"),
    ("app/routers/backup.py", "backup_import"),
    ("app/thumbnails.py", "generate_thumbnails"),
    ("app/thumbnails.py", "capture_thumbnail_frame"),
    ("app/transcription/checkpoint.py", "_write_atomic_jsonl"),
    ("app/transcription/checkpoint.py", "save_final_transcription_checkpoint"),
    ("app/transcription/edits.py", "save_edits_state"),
    ("app/transcription/glossary.py", "save_glossary"),
    ("app/transcription/srt.py", "export_srt_file"),
    ("app/voice_bank.py", "_cli_main"),
    ("app/voice_bank.py", "rename_voice_profile"),
    ("app/voice_bank.py", "merge_voice_profiles"),
}

FUNCOES_WIN_FS = ("safe_replace_windows", "safe_rename_windows")

# Testes que contêm propositalmente chaves/caminhos fictícios para validar sanitização.
FIXTURES_TESTE_MASCARAMENTO: set[str] = {
    "tests/test_backup.py",
    "tests/test_problem_report.py",
    "tests/test_diagnostics.py",
}

MYPY_PENDENTES_TETO: set[str] = {
    "app.ai.gemini",
    "app.ai.nvidia",
    "app.crash_capture",
    "app.extra_mosaics",
    "app.lossless_media",
    "app.model_catalog",
    "app.mosaic_generator",
    "app.obs_panel",
    "app.problem_report",
    "app.routers.ai",
    "app.routers.setup",
    "app.routers.transcript",
    "app.transcription.pipeline",
    "app.voice_bank",
    "app.voice_bank_cleanup",
    "app.worker",
    "app.worker_control",
}


# ------------------------------------------------------------------ 1. Substituição segura de vídeo original (.mkv)


def _scan_file_replacements(caminho: Path) -> list[tuple[int, str | None, str]]:
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
    os_aliases: set[str] = set()
    shutil_aliases: set[str] = set()
    direct_funcs: dict[str, str] = {}

    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alias in no.names:
                if alias.name == "os":
                    os_aliases.add(alias.asname or alias.name)
                elif alias.name == "shutil":
                    shutil_aliases.add(alias.asname or alias.name)
        elif isinstance(no, ast.ImportFrom) and no.level == 0:
            if no.module == "os":
                for alias in no.names:
                    if alias.name in ("replace", "rename"):
                        direct_funcs[alias.asname or alias.name] = f"os.{alias.name}"
            elif no.module == "shutil":
                for alias in no.names:
                    if alias.name == "move":
                        direct_funcs[alias.asname or alias.name] = "shutil.move"

    achados: list[tuple[int, str | None, str]] = []

    class _Visitante(ast.NodeVisitor):
        def __init__(self) -> None:
            self._pilha: list[str] = []

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._pilha.append(node.name)
            self.generic_visit(node)
            self._pilha.pop()

        visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

        def visit_Call(self, node: ast.Call) -> None:
            atual = self._pilha[-1] if self._pilha else None
            fn = node.func
            nome = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", None)
            if nome in FUNCOES_WIN_FS:
                achados.append((node.lineno, atual, nome))
            elif isinstance(fn, ast.Name) and fn.id in direct_funcs:
                achados.append((node.lineno, atual, direct_funcs[fn.id]))
            elif isinstance(fn, ast.Attribute):
                if isinstance(fn.value, ast.Name):
                    if fn.value.id in os_aliases and fn.attr in ("replace", "rename"):
                        achados.append((node.lineno, atual, f"os.{fn.attr}"))
                    elif fn.value.id in shutil_aliases and fn.attr == "move":
                        achados.append((node.lineno, atual, "shutil.move"))
                    elif fn.attr in ("replace", "rename") and len(node.args) == 1 and not node.keywords:
                        achados.append((node.lineno, atual, f"Path.{fn.attr}"))
                elif fn.attr in ("replace", "rename") and len(node.args) == 1 and not node.keywords:
                    achados.append((node.lineno, atual, f"Path.{fn.attr}"))
            self.generic_visit(node)

    _Visitante().visit(arvore)
    return achados


def test_ast_substituicoes_atomicas_passam_por_validate_and_replace_mkv() -> None:
    violacoes: list[str] = []
    vistas_no_validador = 0

    for arq in sorted(APP_DIR.rglob("*.py")):
        rel = arq.relative_to(RAIZ).as_posix()
        if rel == "app/win_fs.py":
            continue
        for linha, func, kind in _scan_file_replacements(arq):
            if (rel, func) == ("app/lossless_media.py", "_validate_and_replace_mkv"):
                vistas_no_validador += 1
                continue
            if (rel, func) in SUBSTITUICOES_ATOMICAS_NAO_MKV:
                continue
            violacoes.append(f"{rel}:{linha} ({func or '<módulo>'}): {kind}")

    assert vistas_no_validador == 1, "_validate_and_replace_mkv deve concentrar a única troca de vídeo"
    assert not violacoes, (
        "Substituição de arquivo fora de _validate_and_replace_mkv (ou sem cadastro explícito não-MKV):\n"
        + "\n".join(violacoes)
    )


def test_embed_chapters_descarta_temporario_truncado_por_tamanho_ou_duracao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mkv = tmp_path / "original.mkv"
    conteudo_original = b"O" * 100_000
    mkv.write_bytes(conteudo_original)

    monkeypatch.setattr(lossless_media, "find_mkvpropedit", lambda: None)
    monkeypatch.setattr(lossless_media, "get_audio_stream_count_and_duration", lambda _p: (2, 120.0))

    def _info(audio: int, video: int, dur: float) -> dict[str, object]:
        return {"audio_streams": audio, "video_streams": video, "duration": dur}

    # Caso 1: tamanho ok (98%), mas duração truncada (30s em vez de 120s)
    probes_dur = iter([_info(2, 1, 30.0)])
    monkeypatch.setattr(lossless_media, "inspect_mkv_audio_norm", lambda _p: next(probes_dur))

    def fake_ffmpeg_ok(cmd: list[str], **_kw: object) -> SimpleNamespace:
        Path(cmd[-1]).write_bytes(b"T" * 98_000)
        return SimpleNamespace(returncode=0, stderr=b"")

    monkeypatch.setattr(lossless_media, "run_silent", fake_ffmpeg_ok)
    res_dur = lossless_media.embed_chapters_into_mkv(
        mkv, [{"timestamp": "00:00:00", "title": "Início"}], [], mode="chapters"
    )
    assert res_dur["success"] is False
    assert "Duração divergiu" in res_dur["error"]
    assert mkv.read_bytes() == conteudo_original
    assert not list(tmp_path.glob(".*chapters_tmp.mkv"))

    # Caso 2: tamanho truncado (40%), mesmo que ffprobe retornasse duração igual
    probes_sz = iter([_info(2, 1, 120.0)])
    monkeypatch.setattr(lossless_media, "inspect_mkv_audio_norm", lambda _p: next(probes_sz))
    monkeypatch.setattr(
        lossless_media,
        "run_silent",
        lambda cmd, **_kw: (Path(cmd[-1]).write_bytes(b"S" * 40_000), SimpleNamespace(returncode=0, stderr=b""))[1],
    )
    res_sz = lossless_media.embed_chapters_into_mkv(
        mkv, [{"timestamp": "00:00:00", "title": "Início"}], [], mode="chapters"
    )
    assert res_sz["success"] is False
    assert "menor que o esperado" in res_sz["error"]
    assert mkv.read_bytes() == conteudo_original
    assert not list(tmp_path.glob(".*chapters_tmp.mkv"))

    # Caso 3: stream de vídeo perdido no temporário
    probes_vid = iter([_info(2, 0, 120.0)])
    monkeypatch.setattr(lossless_media, "inspect_mkv_audio_norm", lambda _p: next(probes_vid))
    monkeypatch.setattr(lossless_media, "run_silent", fake_ffmpeg_ok)
    res_vid = lossless_media.embed_chapters_into_mkv(
        mkv, [{"timestamp": "00:00:00", "title": "Início"}], [], mode="chapters"
    )
    assert res_vid["success"] is False
    assert "Contagem de streams divergiu" in res_vid["error"]
    assert mkv.read_bytes() == conteudo_original
    assert not list(tmp_path.glob(".*chapters_tmp.mkv"))

    # Caso 4: ffprobe falha ao validar temp_mkv -> erro retornado e temporário removido
    def probe_fail_second(_p: Path) -> dict[str, object]:
        raise RuntimeError("ffprobe falhou ao ler temporário")

    monkeypatch.setattr(lossless_media, "inspect_mkv_audio_norm", probe_fail_second)
    res_probe_err = lossless_media.embed_chapters_into_mkv(
        mkv, [{"timestamp": "00:00:00", "title": "Início"}], [], mode="chapters"
    )
    assert res_probe_err["success"] is False
    assert "ffprobe falhou" in res_probe_err["error"]
    assert mkv.read_bytes() == conteudo_original
    assert not list(tmp_path.glob(".*chapters_tmp.mkv"))


def test_finalize_normalized_mkv_descarta_temporario_truncado_por_tamanho_ou_duracao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mkv = tmp_path / "gravacao.mkv"
    conteudo_original = b"G" * 100_000
    mkv.write_bytes(conteudo_original)
    orig_info = {"audio_streams": 3, "video_streams": 1, "duration": 300.0, "has_original_backup": False}

    # Caso 1: temporário truncado em bytes
    temp1 = tmp_path / ".gravacao.audio_norm_tmp.mkv"
    temp1.write_bytes(b"X" * 50_000)
    res1 = lossless_media.finalize_normalized_mkv(mkv, temp1, orig_info=orig_info)
    assert res1["success"] is False
    assert not temp1.exists()
    assert mkv.read_bytes() == conteudo_original

    # Caso 2: tamanho válido, mas duração truncada
    temp2 = tmp_path / ".gravacao.audio_norm_tmp.mkv"
    temp2.write_bytes(b"Y" * 98_000)
    monkeypatch.setattr(
        lossless_media,
        "inspect_mkv_audio_norm",
        lambda _p: {"audio_streams": 4, "video_streams": 1, "duration": 45.0, "has_original_backup": True},
    )
    res2 = lossless_media.finalize_normalized_mkv(mkv, temp2, orig_info=orig_info)
    assert res2["success"] is False
    assert "Duração divergiu" in res2["error"]
    assert not temp2.exists()
    assert mkv.read_bytes() == conteudo_original


def test_remove_original_mix_backup_descarta_temporario_truncado_por_tamanho_ou_duracao(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mkv = tmp_path / "sessao.mkv"
    conteudo_original = b"M" * 200_000
    mkv.write_bytes(conteudo_original)

    info_antes = {
        "audio_streams": 4,
        "video_streams": 1,
        "duration": 240.0,
        "is_normalized": True,
        "has_original_backup": True,
        "original_backup_index": 3,
    }

    # Caso 1: tamanho ok, mas duração truncada no meio do remux
    seq_dur = iter(
        [
            info_antes,
            {
                "audio_streams": 3,
                "video_streams": 1,
                "duration": 18.0,
                "is_normalized": True,
                "has_original_backup": False,
            },
        ]
    )
    monkeypatch.setattr(lossless_media, "inspect_mkv_audio_norm", lambda _p: next(seq_dur))
    monkeypatch.setattr(
        lossless_media,
        "run_silent",
        lambda cmd, **_kw: (Path(cmd[-1]).write_bytes(b"B" * 160_000), SimpleNamespace(returncode=0, stderr=b""))[1],
    )
    res_dur = lossless_media.remove_original_mix_backup(mkv)
    assert res_dur["success"] is False
    assert "Duração divergiu" in res_dur["error"]
    assert mkv.read_bytes() == conteudo_original
    assert not list(tmp_path.glob(".*strip_backup_tmp.mkv"))

    # Caso 2: tamanho colapsado (< 70% do original)
    monkeypatch.setattr(lossless_media, "inspect_mkv_audio_norm", lambda _p: info_antes)
    monkeypatch.setattr(
        lossless_media,
        "run_silent",
        lambda cmd, **_kw: (Path(cmd[-1]).write_bytes(b"B" * 20_000), SimpleNamespace(returncode=0, stderr=b""))[1],
    )
    res_sz = lossless_media.remove_original_mix_backup(mkv)
    assert res_sz["success"] is False
    assert "menor que 70%" in res_sz["error"]
    assert mkv.read_bytes() == conteudo_original
    assert not list(tmp_path.glob(".*strip_backup_tmp.mkv"))


# ------------------------------------------------------------------ 2. Interface JS: sem alert/confirm + node --check


def _strip_js_comments_and_strings(src: str) -> str:
    """Remove comentários e literais de string/template em JS preservando expressões ${...}."""
    out: list[str] = []
    i, n = 0, len(src)
    # Pilha de profundidades de chaves dentro de expressões `${...}` de template literals
    template_expr_depths: list[int] = []

    def _consume_template_body(pos: int) -> int:
        while pos < n:
            c = src[pos]
            if c == "\\":
                pos += 2
                continue
            if c == "`":
                out.append(" ")
                return pos + 1
            if c == "$" and pos + 1 < n and src[pos + 1] == "{":
                out.append(" ")
                template_expr_depths.append(0)
                return pos + 2
            if c == "\n":
                out.append("\n")
            pos += 1
        return pos

    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if ch == "/" and nxt == "/":
            i += 2
            while i < n and src[i] != "\n":
                i += 1
        elif ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (src[i] == "*" and src[i + 1] == "/"):
                if src[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
        elif ch in ("'", '"'):
            quote = ch
            out.append(" ")
            i += 1
            while i < n and src[i] != quote:
                if src[i] == "\\":
                    i += 2
                    continue
                if src[i] == "\n":
                    out.append("\n")
                i += 1
            i += 1
        elif ch == "`":
            out.append(" ")
            i = _consume_template_body(i + 1)
        elif ch == "{" and template_expr_depths:
            template_expr_depths[-1] += 1
            out.append(ch)
            i += 1
        elif ch == "}" and template_expr_depths:
            if template_expr_depths[-1] == 0:
                template_expr_depths.pop()
                out.append(" ")
                i = _consume_template_body(i + 1)
            else:
                template_expr_depths[-1] -= 1
                out.append(ch)
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def test_interface_nao_usa_alert_nem_confirm_bloqueantes() -> None:
    padrao = re.compile(r"(?<![.\w$])(?:window\s*\.\s*)?(alert|confirm|prompt)\s*\(")
    violacoes: list[str] = []
    for arq in sorted(STATIC_DIR.rglob("*.js")):
        limpo = _strip_js_comments_and_strings(arq.read_text(encoding="utf-8"))
        for match in padrao.finditer(limpo):
            linha = limpo.count("\n", 0, match.start()) + 1
            violacoes.append(f"{arq.relative_to(RAIZ).as_posix()}:{linha}: {match.group(0).strip()}")

    index_html = STATIC_DIR / "index.html"
    if index_html.is_file():
        html = index_html.read_text(encoding="utf-8")
        for m_script in re.finditer(r"<script\b[^>]*>(.*?)</script>", html, flags=re.IGNORECASE | re.DOTALL):
            corpo = m_script.group(1)
            if not corpo.strip():
                continue
            limpo = _strip_js_comments_and_strings(corpo)
            for match in padrao.finditer(limpo):
                violacoes.append(f"app/static/index.html (inline script): {match.group(0).strip()}")

    assert not violacoes, "Substitua alert()/confirm()/prompt() por showToast()/confirmDialog():\n" + "\n".join(
        violacoes
    )

    # Garante que o scanner detecta interpolação em template literal e ignora texto comum
    amostra = _strip_js_comments_and_strings('const a = "alert(1)"; const b = `oi ${prompt("x")}`;')
    assert [m.group(1) for m in padrao.finditer(amostra)] == ["prompt"]


def test_sintaxe_javascript_valida_com_node_check() -> None:
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js não instalado neste ambiente")
    arquivos = sorted(STATIC_DIR.rglob("*.js"))
    assert arquivos
    for arq in arquivos:
        res = subprocess.run([node, "--check", str(arq)], capture_output=True, text=True, encoding="utf-8")
        assert res.returncode == 0, f"Erro de sintaxe JS em {arq}: {res.stderr}"


# ------------------------------------------------------------------ 3. Encoding explícito em app/ (proteção cp1252/Windows)


def _find_unspecified_text_encodings(caminho: Path) -> list[tuple[int, str]]:
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
    problemas: list[tuple[int, str]] = []

    for no in ast.walk(arvore):
        if not isinstance(no, ast.Call):
            continue
        kw_names = {kw.arg for kw in no.keywords if kw.arg}
        fn = no.func

        # Path.read_text() / Path.write_text() / Path.open()
        if isinstance(fn, ast.Attribute) and fn.attr in ("read_text", "write_text"):
            if "encoding" not in kw_names:
                problemas.append((no.lineno, f".{fn.attr}() sem encoding="))
            continue

        is_open = (isinstance(fn, ast.Name) and fn.id == "open") or (
            isinstance(fn, ast.Attribute)
            and fn.attr == "open"
            and not (isinstance(fn.value, ast.Name) and fn.value.id in {"Image", "_OLLAMA_OPENER", "zf"})
        )
        if not is_open:
            continue

        # Determinar o modo (2º argumento posicional ou keyword mode=)
        mode_node: ast.AST | None = None
        if len(no.args) >= 2:
            mode_node = no.args[1]
        else:
            for kw in no.keywords:
                if kw.arg == "mode":
                    mode_node = kw.value
                    break

        is_binary = isinstance(mode_node, ast.Constant) and isinstance(mode_node.value, str) and "b" in mode_node.value
        if not is_binary and "encoding" not in kw_names:
            problemas.append((no.lineno, "open() em modo texto sem encoding="))

    return problemas


def test_leitura_e_escrita_de_texto_em_app_especificam_encoding(tmp_path: Path) -> None:
    violacoes: list[str] = []
    for arq in sorted(APP_DIR.rglob("*.py")):
        rel = arq.relative_to(RAIZ).as_posix()
        for linha, desc in _find_unspecified_text_encodings(arq):
            violacoes.append(f"{rel}:{linha}: {desc}")
    assert not violacoes, "No Windows o encoding padrão é cp1252. Passe encoding='utf-8' explicitamente:\n" + "\n".join(
        violacoes
    )

    # Garante que o detector pega regressões reais (inclusive Path.open) e aceita modo binário
    amostra = tmp_path / "amostra.py"
    amostra.write_text(
        "from pathlib import Path\n"
        'p = Path("a.txt")\n'
        "p.read_text()\n"
        'p.write_text("oi")\n'
        'p.open("r")\n'
        'open("a.txt", "w")\n'
        'open("a.bin", "rb")\n',
        encoding="utf-8",
    )
    assert len(_find_unspecified_text_encodings(amostra)) == 4


# ------------------------------------------------------------------ 4. Segurança: X-Banido-Token em todas as rotas /api/*


def _fill_route_path(path: str) -> str:
    valores = {
        "video_id": "1",
        "job_id": "1",
        "item_id": "1",
        "provider": "gemini",
        "game_name": "Jogo",
        "speaker_tag": "Voz_1",
    }
    return re.sub(r"\{(\w+)(?::[^}]+)?\}", lambda m: valores.get(m.group(1), "1"), path)


def _achatar_rotas(rotas: object) -> list[APIRoute]:
    out: list[APIRoute] = []
    for r in rotas:  # type: ignore[union-attr]
        if isinstance(r, APIRoute):
            out.append(r)
        elif not hasattr(r, "path"):
            sub = getattr(r, "original_router", None) or getattr(r, "router", None)
            if sub is not None:
                out.extend(_achatar_rotas(sub.routes))
    return out


def test_todas_as_rotas_api_e_logout_exigem_x_banido_token() -> None:
    client = TestClient(app)
    verificadas = 0
    for rota in _achatar_rotas(app.routes):
        if not (rota.path.startswith("/api/") or rota.path == "/logout"):
            continue
        url = _fill_route_path(rota.path)
        for metodo in sorted(rota.methods or ()):
            if metodo in ("HEAD", "OPTIONS"):
                continue
            if rota.path == "/logout" and metodo != "POST":
                continue
            resp = client.request(metodo, url)
            assert resp.status_code == 403, f"{metodo} {url} sem X-Banido-Token retornou {resp.status_code}"
            verificadas += 1
    assert verificadas >= 80


# ------------------------------------------------------------------ 5. Vozes em subprocesso, VRAM do Whisper e faixas OBS


def test_isolate_voice_subprocess_ativo_por_padrao(tmp_path: Path) -> None:
    env = os.environ.copy()
    env.pop("BANIDO_ISOLATE_VOICE_SUBPROCESS", None)
    env["BANIDO_BASE_DIR"] = str(tmp_path / "base")
    env["BANIDO_OBS_DIR"] = str(tmp_path / "obs")
    env["BANIDO_TEMP_DIR"] = str(tmp_path / "tmp")
    res = subprocess.run(
        [sys.executable, "-c", "import app.config as c; assert c.ISOLATE_VOICE_SUBPROCESS is True"],
        cwd=RAIZ,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, res.stderr or res.stdout
    assert config.ISOLATE_VOICE_SUBPROCESS is True


def test_pipeline_libera_vram_do_whisper_antes_de_identificar_vozes() -> None:
    caminho = APP_DIR / "transcription" / "pipeline.py"
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
    todas = {no.name: no for no in arvore.body if isinstance(no, ast.FunctionDef)}
    # A identificação de vozes mora na finalização comum aos dois pipelines.
    assert any(
        isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id == "_identify_discord_speakers"
        for sub in ast.walk(todas["_finalize_transcription_result"])
    )
    funcoes = {n: todas[n] for n in ("run_transcription_pipeline", "_run_parallel_segmented_pipeline")}
    assert len(funcoes) == 2

    for nome, fn in funcoes.items():
        linhas_release: list[int] = []
        linhas_vozes: list[int] = []
        for sub in ast.walk(fn):
            if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                if sub.func.id == "release_whisper_model":
                    linhas_release.append(sub.lineno)
                elif sub.func.id == "_finalize_transcription_result":
                    linhas_vozes.append(sub.lineno)
        assert linhas_release and linhas_vozes, (
            f"{nome} precisa chamar release_whisper_model e _finalize_transcription_result"
        )
        assert max(linhas_release) < min(linhas_vozes), (
            f"{nome} deve liberar a VRAM do Whisper antes de iniciar a identificação de vozes"
        )


@pytest.mark.parametrize(
    ("num_tracks", "espera_mic_isolado", "espera_soundpad", "espera_filtro_multi"),
    [
        (6, True, True, True),
        (2, True, False, False),
        (1, False, False, False),
    ],
)
def test_obs_6_2_e_1_faixas_suportadas(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    num_tracks: int,
    espera_mic_isolado: bool,
    espera_soundpad: bool,
    espera_filtro_multi: bool,
) -> None:
    monkeypatch.setattr(audio_pipeline, "get_audio_stream_count_and_duration", lambda _p: (num_tracks, 60.0))
    mkv = tmp_path / f"obs_{num_tracks}f.mkv"
    mkv.write_bytes(b"0" * 1024)
    ext = audio_pipeline.SegmentedAudioExtractor(mkv, tmp_path / f"seg_{num_tracks}")
    assert ext.has_isolated_mic is espera_mic_isolado
    assert ext.has_soundpad is espera_soundpad

    filtro_escolhido = lossless_media.select_audio_norm_filter(num_tracks)
    assert (filtro_escolhido == lossless_media.YOUTUBE_GOLD_FILTER_MULTI) is espera_filtro_multi


# ------------------------------------------------------------------ 6. Nomes imutáveis do instalador e SHA-256


def test_nomes_do_instalador_e_sha256_sincronizados() -> None:
    assert release_updater.ASSET_NAME == "BanidoStudio-Setup.exe"
    iss = (RAIZ / "installer" / "banido_studio.iss").read_text(encoding="utf-8")
    assert "OutputBaseFilename=BanidoStudio-Setup" in iss

    rel_yml = (RAIZ / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "installer/build/BanidoStudio-Setup.exe" in rel_yml
    assert "installer/build/BanidoStudio-Setup.exe.sha256" in rel_yml
    assert "BanidoStudio-Setup.exe.sha256" in (APP_DIR / "release_updater.py").read_text(encoding="utf-8")


# ------------------------------------------------------------------ 7. Catracas de qualidade, segredos e EOL


def test_catraca_de_qualidade_ruff_mypy_cobertura_e_skips() -> None:
    pyproject = tomllib.loads((RAIZ / "pyproject.toml").read_text(encoding="utf-8"))
    regras_ruff = set(pyproject["tool"]["ruff"]["lint"]["select"])
    assert {"E9", "F", "B", "PLE", "UP006", "UP035", "UP045"} <= regras_ruff
    assert pyproject["tool"]["coverage"]["report"]["fail_under"] >= 55

    cp = configparser.ConfigParser()
    cp.read(RAIZ / "mypy.ini", encoding="utf-8")
    ignorados_atuais: set[str] = set()
    for secao in cp.sections():
        if secao.startswith("mypy-") and cp.getboolean(secao, "ignore_errors", fallback=False):
            ignorados_atuais.update(m.strip() for m in secao.removeprefix("mypy-").split(",") if m.strip())
    novos_ignorados = ignorados_atuais - MYPY_PENDENTES_TETO
    assert not novos_ignorados, f"Não adicione módulos novos a ignore_errors no mypy.ini: {sorted(novos_ignorados)}"

    # Proíbe @pytest.mark.skip incondicional nos testes
    skips_incondicionais: list[str] = []
    for arq in sorted(TESTS_DIR.rglob("*.py")):
        arvore = ast.parse(arq.read_text(encoding="utf-8"), filename=str(arq))
        for no in ast.walk(arvore):
            if not isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                continue
            for dec in no.decorator_list:
                alvo = dec.func if isinstance(dec, ast.Call) else dec
                if (
                    isinstance(alvo, ast.Attribute)
                    and alvo.attr == "skip"
                    and isinstance(alvo.value, ast.Attribute)
                    and alvo.value.attr == "mark"
                ):
                    skips_incondicionais.append(f"{arq.name}:{no.lineno} ({no.name})")
    assert not skips_incondicionais, "Testes pulados incondicionalmente:\n" + "\n".join(skips_incondicionais)


def test_arquivos_rastreados_sem_segredos_midia_ou_eol_faltante() -> None:
    gitattrs = (RAIZ / ".gitattributes").read_text(encoding="utf-8")
    for padrao in ("*.bat text eol=crlf", "*.ps1 text eol=crlf", "*.iss text eol=crlf"):
        assert padrao in gitattrs, f"Falta regra EOL em .gitattributes: {padrao}"

    res = subprocess.run(
        ["git", "ls-files"],
        cwd=RAIZ,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    arquivos = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    assert ".env" not in arquivos, ".env nunca deve ser versionado"
    assert ".env.local" not in arquivos, ".env.local nunca deve ser versionado"
    midia_versionada = [f for f in arquivos if f.lower().endswith((".wav", ".mp3", ".flac", ".mkv", ".mp4", ".npy"))]
    assert not midia_versionada, f"Amostras de mídia/voz versionadas indevidamente: {midia_versionada}"

    padrao_segredo = re.compile(
        r"(AIzaSy[0-9A-Za-z_-]{33}|nvapi-[0-9A-Za-z_-]{24,}|ghp_[0-9A-Za-z]{30,}|sk-[0-9A-Za-z_-]{20,})"
    )
    padrao_caminho_pessoal = re.compile(
        r"([A-Za-z]:\\Users\\(?!\.\.\.)[^\\/:*?\"<>|\s`]+|/home/(?!\.\.\.)[A-Za-z0-9._-]+)"
    )
    vazamentos: list[str] = []
    for rel in arquivos:
        if rel in FIXTURES_TESTE_MASCARAMENTO or rel == "tests/test_invariantes_projeto.py":
            continue
        p = RAIZ / rel
        if not p.is_file() or p.suffix.lower() in (".png", ".jpg", ".jpeg", ".ico", ".gif"):
            continue
        st = p.stat()
        texto = p.read_text(encoding="utf-8", errors="ignore")
        try:
            os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass
        m = padrao_segredo.search(texto)
        if m:
            vazamentos.append(f"{rel}: chave {m.group(0)[:10]}...")
        mp = padrao_caminho_pessoal.search(texto)
        if mp:
            vazamentos.append(f"{rel}: caminho pessoal {mp.group(0)}")
    assert not vazamentos, "Possível chave/segredo ou caminho pessoal no repositório:\n" + "\n".join(vazamentos)
