"""Fronteiras entre as partes do programa (regras de importação).

Analogia: placas de "acesso restrito" entre os setores de uma fábrica. O painel (recepção)
não pode carregar as máquinas pesadas da produção (GPU), e as máquinas não podem depender
da recepção. Os testes leem o código sem executá-lo e falham se alguém (pessoa ou agente)
criar um atalho proibido.

Regras:
1. O painel web (app.main e tudo que ele importa ao abrir) não carrega bibliotecas pesadas
   de GPU/IA no topo dos arquivos. Elas só podem ser importadas dentro de funções, no worker.
   Motivo: o painel precisa abrir rápido e continuar respondendo durante a transcrição.
2. Só app.main importa as rotas (app.routers); nenhum outro módulo importa app.main ou rotas.
3. As bibliotecas internas de IA (app.ai) e de transcrição (app.transcription) não dependem
   do servidor web (fastapi/starlette): podem ser usadas pelo worker sem servidor.
"""
import ast
from pathlib import Path
from typing import Dict, Set

RAIZ = Path(__file__).resolve().parent.parent
APP = RAIZ / "app"

BIBLIOTECAS_PESADAS = {
    "torch", "torchaudio", "faster_whisper", "whisper", "ctranslate2",
    "speechbrain", "transformers", "onnxruntime",
}
SERVIDOR_WEB = {"fastapi", "starlette", "uvicorn"}
SUBMODULOS_TRANSCRICAO_WORKER = {
    "app.transcription.audio_tracks",
    "app.transcription.chunking",
    "app.transcription.hallucination",
    "app.transcription.pipeline",
    "app.transcription.prompt",
    "app.transcription.runtime",
}


def _nome_modulo(caminho: Path) -> str:
    partes = list(caminho.with_suffix("").relative_to(RAIZ).parts)
    if partes[-1] == "__init__":
        partes = partes[:-1]
    return ".".join(partes)


MODULOS: Dict[str, Path] = {_nome_modulo(p): p for p in APP.rglob("*.py")}


def _imports(caminho: Path, so_topo: bool) -> Set[str]:
    """Nomes importados. Com so_topo=True ignora imports dentro de funções e classes
    (esses só rodam quando a função é chamada), mas inclui os de if/try no topo."""
    arvore = ast.parse(caminho.read_text(encoding="utf-8"), filename=str(caminho))
    achados: Set[str] = set()

    def registrar(no: ast.AST) -> None:
        if isinstance(no, ast.Import):
            achados.update(a.name for a in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module and no.level == 0:
            achados.add(no.module)
            achados.update(f"{no.module}.{a.name}" for a in no.names)

    if not so_topo:
        for no in ast.walk(arvore):
            registrar(no)
        return achados

    pendentes = list(arvore.body)
    while pendentes:
        no = pendentes.pop()
        registrar(no)
        if isinstance(no, (ast.If, ast.Try, ast.With)):
            pendentes.extend(ast.iter_child_nodes(no))
        elif isinstance(no, ast.ExceptHandler):
            pendentes.extend(no.body)
    return achados


def _carregados_ao_abrir(inicio: str) -> Dict[str, Set[str]]:
    """Módulos internos alcançados a partir de `inicio` só por imports de topo,
    com as bibliotecas externas que cada um importa."""
    vistos: Dict[str, Set[str]] = {}
    pilha = [inicio]
    while pilha:
        mod = pilha.pop()
        if mod in vistos or mod not in MODULOS:
            continue
        externos: Set[str] = set()
        for nome in _imports(MODULOS[mod], so_topo=True):
            prefixo = nome
            interno = False
            while prefixo:
                if prefixo in MODULOS:
                    pilha.append(prefixo)
                    interno = True
                prefixo = prefixo.rpartition(".")[0]
            if not interno:
                externos.add(nome.split(".")[0])
        vistos[mod] = externos
    return vistos


def test_painel_nao_carrega_bibliotecas_pesadas_ao_abrir():
    problemas = [
        f"{mod} importa {sorted(externos & BIBLIOTECAS_PESADAS)} no topo do arquivo"
        for mod, externos in _carregados_ao_abrir("app.main").items()
        if externos & BIBLIOTECAS_PESADAS
    ]
    assert not problemas, (
        "O painel passaria a carregar bibliotecas de GPU ao abrir. "
        "Mova o import para dentro da função que usa:\n" + "\n".join(problemas)
    )


def test_painel_nao_carrega_o_worker_ao_abrir():
    assert "app.worker" not in _carregados_ao_abrir("app.main"), (
        "app.worker roda em subprocesso separado; o painel não deve importá-lo."
    )


def test_painel_nao_carrega_submodulos_de_transcricao_do_worker():
    carregados = set(_carregados_ao_abrir("app.main"))
    indevidos = sorted(carregados & SUBMODULOS_TRANSCRICAO_WORKER)
    assert not indevidos, (
        "O painel não deve carregar submódulos de transcrição exclusivos do worker ao abrir:\n"
        + "\n".join(indevidos)
    )


def test_so_main_importa_as_rotas():
    problemas = []
    for mod, caminho in MODULOS.items():
        if mod == "app.main" or mod.startswith("app.routers"):
            continue
        for nome in _imports(caminho, so_topo=False):
            if nome == "app.main" or nome.startswith(("app.main.", "app.routers")):
                problemas.append(f"{mod} importa {nome}")
    assert not problemas, "\n".join(problemas)


def test_bibliotecas_internas_nao_dependem_do_servidor_web():
    problemas = []
    for mod, caminho in MODULOS.items():
        if not mod.startswith(("app.ai", "app.transcription")):
            continue
        for nome in _imports(caminho, so_topo=False):
            if nome.split(".")[0] in SERVIDOR_WEB:
                problemas.append(f"{mod} importa {nome}")
    assert not problemas, "\n".join(problemas)


def test_regras_conseguem_detectar_violacao(tmp_path):
    """Confere que o leitor de imports enxerga imports de topo e ignora os de dentro de funções."""
    arquivo = tmp_path / "exemplo.py"
    arquivo.write_text(
        "import torch\n"
        "try:\n    import speechbrain\nexcept ImportError:\n    pass\n"
        "def f():\n    import faster_whisper\n",
        encoding="utf-8",
    )
    assert _imports(arquivo, so_topo=True) >= {"torch", "speechbrain"}
    assert "faster_whisper" not in _imports(arquivo, so_topo=True)
    assert "faster_whisper" in _imports(arquivo, so_topo=False)
