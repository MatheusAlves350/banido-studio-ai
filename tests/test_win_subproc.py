"""Testes unitários de app/win_subproc.py e teste AST contra chamadas diretas de subprocesso em app/.

Garante que nenhuma chamada ``subprocess.run`` ou ``subprocess.Popen`` em ``app/``
seja executada fora de ``app/win_subproc.py`` sem justificativa explícita, evitando
janelas pretas de console piscando no Windows.
"""

import ast
import subprocess
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from app import win_subproc

RAIZ = Path(__file__).resolve().parent.parent
APP = RAIZ / "app"

FUNCOES_BLOQUEADAS = {"run", "Popen"}

# Exceções explícitas e justificadas: (caminho_relativo_posix, nome_da_funcao) -> motivo
EXCECOES_SUBPROCESSO_DIRETO: Dict[Tuple[str, Optional[str]], str] = {
    (
        "app/release_updater.py",
        "launch_installer",
    ): (
        "O instalador de atualização precisa rodar desanexado "
        "(DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP) para sobreviver "
        "ao encerramento do servidor e exibir o progresso da instalação."
    ),
}


def _encontrar_chamadas_subprocesso_diretas(caminho: Path) -> List[Tuple[int, Optional[str], str]]:
    """Analisa o AST de um arquivo Python e retorna chamadas diretas a subprocess.run/Popen.

    Cada item retornado é ``(linha, funcao_enclosing, descricao_chamada)``.
    """
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))

    aliases_modulo: Set[str] = set()
    aliases_funcao: Dict[str, str] = {}

    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alias in no.names:
                if alias.name == "subprocess":
                    aliases_modulo.add(alias.asname or alias.name)
        elif isinstance(no, ast.ImportFrom) and no.module == "subprocess" and no.level == 0:
            for alias in no.names:
                if alias.name in FUNCOES_BLOQUEADAS:
                    aliases_funcao[alias.asname or alias.name] = f"subprocess.{alias.name}"

    achados: List[Tuple[int, Optional[str], str]] = []

    class _Visitante(ast.NodeVisitor):
        def __init__(self) -> None:
            self._pilha_funcoes: List[str] = []

        def _visitar_funcao(self, node: ast.AST, nome: str) -> None:
            self._pilha_funcoes.append(nome)
            self.generic_visit(node)
            self._pilha_funcoes.pop()

        def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
            self._visitar_funcao(node, node.name)

        def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
            self._visitar_funcao(node, node.name)

        def visit_Call(self, node: ast.Call) -> None:
            fn = node.func
            atual = self._pilha_funcoes[-1] if self._pilha_funcoes else None
            if (
                isinstance(fn, ast.Attribute)
                and isinstance(fn.value, ast.Name)
                and fn.value.id in aliases_modulo
                and fn.attr in FUNCOES_BLOQUEADAS
            ):
                achados.append((node.lineno, atual, f"{fn.value.id}.{fn.attr}"))
            elif isinstance(fn, ast.Name) and fn.id in aliases_funcao:
                achados.append((node.lineno, atual, aliases_funcao[fn.id]))
            self.generic_visit(node)

    _Visitante().visit(arvore)
    return achados


# ------------------------------------------------------------------ testes unitários de app/win_subproc.py


def test_win_subproc_importa_apenas_biblioteca_padrao():
    caminho = APP / "win_subproc.py"
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
    importados: Set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            importados.update(a.name.split(".")[0] for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            importados.add(no.module.split(".")[0])
    fora_stdlib = importados - set(sys.stdlib_module_names)
    assert not fora_stdlib, f"app/win_subproc.py deve usar apenas stdlib, mas importou: {sorted(fora_stdlib)}"


def test_windows_no_window_kwargs_em_windows_e_combinacao_de_flags(monkeypatch):
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)

    assert win_subproc.windows_no_window_kwargs() == {"creationflags": 0x08000000}
    assert win_subproc.windows_no_window_kwargs(None) == {"creationflags": 0x08000000}
    assert win_subproc.windows_no_window_kwargs(0) == {"creationflags": 0x08000000}
    assert win_subproc.windows_no_window_kwargs(0x00000200) == {"creationflags": 0x08000200}


def test_windows_no_window_kwargs_fallback_quando_constante_ausente(monkeypatch):
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.delattr(win_subproc.subprocess, "CREATE_NO_WINDOW", raising=False)

    assert win_subproc.windows_no_window_kwargs() == {"creationflags": 0x08000000}


def test_windows_no_window_kwargs_em_posix_omite_creationflags(monkeypatch):
    monkeypatch.setattr(win_subproc.os, "name", "posix")

    assert win_subproc.windows_no_window_kwargs() == {}
    assert win_subproc.windows_no_window_kwargs(0x00000200) == {}


def test_run_silent_delega_para_subprocess_run_no_windows(monkeypatch):
    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)

    capturado: Dict[str, object] = {}
    esperado = subprocess.CompletedProcess(["echo", "ok"], 0, "ok", "")

    def fake_run(*args, **kwargs):
        capturado["args"] = args
        capturado["kwargs"] = kwargs
        return esperado

    monkeypatch.setattr(subprocess, "run", fake_run)

    res = win_subproc.run_silent(["echo", "ok"], capture_output=True, timeout=5, creationflags=0x00000200)
    assert res is esperado
    assert capturado["args"] == (["echo", "ok"],)
    assert capturado["kwargs"] == {
        "capture_output": True,
        "timeout": 5,
        "creationflags": 0x08000200,
    }


def test_run_silent_delega_para_subprocess_run_em_posix_sem_creationflags(monkeypatch):
    monkeypatch.setattr(win_subproc.os, "name", "posix")

    capturado: Dict[str, object] = {}
    esperado = subprocess.CompletedProcess(["echo", "ok"], 0, "ok", "")

    def fake_run(*args, **kwargs):
        capturado["args"] = args
        capturado["kwargs"] = kwargs
        return esperado

    monkeypatch.setattr(subprocess, "run", fake_run)

    res = win_subproc.run_silent(["echo", "ok"], capture_output=True, creationflags=0x00000200)
    assert res is esperado
    assert capturado["args"] == (["echo", "ok"],)
    assert capturado["kwargs"] == {"capture_output": True}
    assert "creationflags" not in capturado["kwargs"]


def test_popen_silent_delega_para_subprocess_popen_em_windows_e_posix(monkeypatch):
    chamadas: List[Tuple[tuple, dict]] = []
    sentinela = object()

    def fake_popen(*args, **kwargs):
        chamadas.append((args, kwargs))
        return sentinela

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    monkeypatch.setattr(win_subproc.os, "name", "nt")
    monkeypatch.setattr(win_subproc.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    assert win_subproc.popen_silent(["ffmpeg"], stdout=subprocess.PIPE, creationflags=0x10) is sentinela

    monkeypatch.setattr(win_subproc.os, "name", "posix")
    assert win_subproc.popen_silent(["ffmpeg"], stdout=subprocess.PIPE, creationflags=0x10) is sentinela

    assert chamadas[0] == ((["ffmpeg"],), {"stdout": subprocess.PIPE, "creationflags": 0x08000010})
    assert chamadas[1] == ((["ffmpeg"],), {"stdout": subprocess.PIPE})


# ------------------------------------------------------------------ teste AST sobre app/


def test_nenhum_modulo_em_app_chama_subprocess_diretamente():
    """Falha se qualquer módulo em app/ invocar subprocess.run ou subprocess.Popen fora de app/win_subproc.py."""
    violacoes: List[str] = []
    excecoes_vistas: Set[Tuple[str, Optional[str]]] = set()

    for caminho in sorted(APP.rglob("*.py")):
        rel = caminho.relative_to(RAIZ).as_posix()
        if rel == "app/win_subproc.py":
            continue
        for linha, func_name, chamada in _encontrar_chamadas_subprocesso_diretas(caminho):
            chave = (rel, func_name)
            if chave in EXCECOES_SUBPROCESSO_DIRETO:
                excecoes_vistas.add(chave)
                continue
            violacoes.append(f"{rel}:{linha} ({func_name or '<módulo>'}): {chamada}")

    assert not violacoes, (
        "Chamadas diretas a subprocess.run/Popen encontradas fora de app/win_subproc.py. "
        "Use run_silent() ou popen_silent() de app.win_subproc (ou documente a exceção em "
        "EXCECOES_SUBPROCESSO_DIRETO se o processo precisar ser desanexado):\n"
        + "\n".join(violacoes)
    )

    excecoes_obsoletas = set(EXCECOES_SUBPROCESSO_DIRETO) - excecoes_vistas
    assert not excecoes_obsoletas, (
        f"Exceções em EXCECOES_SUBPROCESSO_DIRETO sem chamada correspondente: {sorted(excecoes_obsoletas)}"
    )


def test_detector_ast_identifica_chamadas_diretas_e_aliases(tmp_path):
    """Confere que o scanner AST detecta subprocess.run/Popen direto, com alias e via from-import."""
    exemplo = tmp_path / "violacao.py"
    exemplo.write_text(
        "import subprocess\n"
        "import subprocess as sp\n"
        "from subprocess import Popen, run as executar\n"
        "def f():\n"
        "    subprocess.run(['a'])\n"
        "    sp.Popen(['b'])\n"
        "    Popen(['c'])\n"
        "    executar(['d'])\n",
        encoding="utf-8",
    )
    achados = _encontrar_chamadas_subprocesso_diretas(exemplo)
    assert [(func, call) for _, func, call in achados] == [
        ("f", "subprocess.run"),
        ("f", "sp.Popen"),
        ("f", "subprocess.Popen"),
        ("f", "subprocess.run"),
    ]
