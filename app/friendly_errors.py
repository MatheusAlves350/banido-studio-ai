"""
Erros em linguagem simples (item E6 do roadmap).

Cada erro conhecido vira três partes: o que aconteceu, o que fazer agora e se vale pedir ajuda.
O texto original nunca é escondido: ele volta em "technical" e a tela mostra em "Detalhes técnicos".

Para ensinar um erro novo ao programa, acrescente uma linha em REGRAS (a ordem importa: vale a primeira
que combinar). Erro que nenhuma regra reconhece cai na mensagem genérica, que sempre sugere o relatório.
"""

import re
import shutil
from pathlib import Path
from typing import Any

from app.config import CLIPS_DIR, OBS_RECORDINGS_DIR, SERVER_PORT, TEMP_DIR

# Prefixos que o programa põe antes da mensagem original; saem na hora de procurar o erro.
_PREFIXOS = (
    "Aviso (transcrição e .SRT preservados!):",
    "Erro:",
    "Aviso:",
)

# (código, padrões em regex, o que aconteceu, o que fazer agora, sugerir relatório?)
# Nos textos, {pasta}, {livre} e {porta} são preenchidos na hora.
REGRAS: list[tuple[str, list[str], str, str, bool]] = [
    (
        "sem_memoria_gpu",
        [
            r"CUDA out of memory",
            r"CUBLAS_STATUS_ALLOC_FAILED",
            r"cudaErrorMemoryAllocation",
            r"CUDA failed with error out of memory",
            r"OutOfMemoryError",
            r"CUDNN_STATUS_(ALLOC|INTERNAL)",
        ],
        "A placa de vídeo ficou sem memória.",
        "Feche jogos e outros programas pesados e clique em Processar de novo (o trabalho já feito é aproveitado). "
        "Se repetir, escolha um modelo de transcrição mais leve em Configurações avançadas.",
        False,
    ),
    (
        "sem_espaco_disco",
        [
            r"No space left on device",
            r"\[Errno 28\]",
            r"\[WinError 112\]",
            r"espaço insuficiente",
            r"not enough space on the disk",
        ],
        "Acabou o espaço no disco.",
        "Libere espaço na pasta de trabalho ({pasta}; livre agora: {livre}). "
        "Apague gravações antigas já publicadas ou esvazie a lixeira e tente de novo.",
        False,
    ),
    (
        "ffmpeg_ausente",
        [
            r"ffmpeg não encontrado",
            r"ffmpeg not found",
            r"ffprobe não encontrado",
            r"ffprobe not found",
            r"No such file or directory: 'ff(?:mpeg|probe)'",
            r"\[WinError 2\][^\n]*ff(?:mpeg|probe)",
            r"'ff(?:mpeg|probe)' is not recognized",
        ],
        "Falta um componente de vídeo (FFmpeg).",
        "Reinstale o programa pelo instalador oficial (BanidoStudio-Setup.exe), que traz o FFmpeg.",
        True,
    ),
    (
        "mkvtoolnix_ausente",
        [
            r"mkvpropedit[^\n]*(não encontrado|not found|não foi encontrado)",
            r"No such file or directory: 'mkvpropedit'",
        ],
        "Falta o MKVToolNix, usado para gravar os capítulos dentro do vídeo.",
        "Instale o MKVToolNix (mkvtoolnix.download) ou reinstale o programa pelo instalador oficial.",
        False,
    ),
    (
        "porta_ocupada",
        [r"address already in use", r"\[WinError 10048\]", r"\[Errno 98\]", r"Only one usage of each socket address"],
        "Outro programa está usando a porta {porta}.",
        "Feche a janela anterior do Banido Studio (se estiver aberta) e abra o programa de novo.",
        False,
    ),
    (
        "arquivo_em_uso",
        [
            r"PermissionError",
            r"\[WinError 32\]",
            r"Sem permissão ou arquivo em uso",
            r"being used by another process",
            r"Permission denied",
        ],
        "O Windows não deixou o programa mexer em um arquivo, porque ele está em uso.",
        "Feche o OBS, o player de vídeo e qualquer programa que esteja com a gravação aberta e tente de novo.",
        False,
    ),
    (
        "video_ausente",
        [r"Arquivo MKV não encontrado", r"Arquivo não encontrado", r"MKV not found"],
        "A gravação não está mais na pasta.",
        "Confira se o arquivo foi movido, renomeado ou apagado. Se foi movido, coloque-o de volta na pasta de gravações.",
        False,
    ),
    (
        "video_fora_do_banco",
        [r"não encontrado no banco de dados"],
        "O programa não achou esta gravação na lista dele.",
        "Feche e abra o programa de novo para ele reler a pasta de gravações.",
        True,
    ),
    (
        "sem_audio",
        [r"não possui nenhuma faixa de áudio", r"não possui faixa de áudio"],
        "O vídeo não tem nenhuma faixa de áudio.",
        "Confira no OBS se as faixas de áudio estavam ativas na gravação. Sem áudio não há o que transcrever.",
        False,
    ),
    (
        "sem_transcricao",
        [r"ainda não possui transcrição salva"],
        "Este vídeo ainda não foi transcrito.",
        "Clique em Processar para fazer o processamento completo primeiro.",
        False,
    ),
    (
        "chave_ia_invalida",
        [
            r"API key not valid",
            r"API_KEY_INVALID",
            r"Incorrect API key",
            r"Invalid API key",
            r"Unauthorized",
            r"PERMISSION_DENIED",
            r"(HTTP|status|code|código|error)\D{0,5}40[13]\b",
        ],
        "A IA recusou a chave de acesso.",
        "Abra Configurações, cole a chave de novo (sem espaços) e use o botão de testar. Confira se a chave é do serviço escolhido.",
        False,
    ),
    (
        "chave_ia_ausente",
        [r"[Cc]have[^\n]*não configurada", r"Nenhuma chave"],
        "Falta a chave de acesso da IA.",
        "A transcrição ficou pronta. Abra Configurações, informe a chave e use Re-analisar só com IA.",
        False,
    ),
    (
        "limite_ia",
        [
            r"RESOURCE_EXHAUSTED",
            r"(HTTP|status|code|código|error)\D{0,5}429\b",
            r"[Qq]uota",
            r"[Rr]ate limit",
            r"Too Many Requests",
        ],
        "A IA recusou o pedido por limite de uso (muitos pedidos ou cota do dia esgotada).",
        "Espere alguns minutos e use Re-analisar só com IA. Se repetir, troque de modelo ou de serviço em Configurações.",
        False,
    ),
    (
        "rede",
        [
            r"getaddrinfo failed",
            r"Name or service not known",
            r"Temporary failure in name resolution",
            r"ConnectionError",
            r"Connection (reset|refused|aborted)",
            r"timed out",
            r"TimeoutError",
            r"(HTTP|status|code|código|error)\D{0,5}50[0234]\b",
            r"UNAVAILABLE",
            r"Max retries exceeded",
        ],
        "Não deu para falar com a internet ou com o serviço da IA.",
        "Confira a conexão e tente de novo. Se a internet está normal, o serviço pode estar fora do ar: espere um pouco.",
        False,
    ),
    (
        "modelo_nao_baixou",
        [r"huggingface", r"snapshot_download", r"cached snapshot", r"Unable to open file 'model\.bin'"],
        "Não deu para baixar ou abrir o modelo de transcrição.",
        "Confira a internet e o espaço livre no disco dos modelos. Na dúvida, apague a pasta do modelo e deixe o programa baixar de novo.",
        True,
    ),
    (
        "erro_resposta_claude",
        [r"Erro ao interpretar resposta do Claude", r"resposta do Claude", r"parse_claude_web_response"],
        "Não foi possível ler a resposta colada do Claude.",
        "Copie a resposta completa do Claude e cole novamente.",
        False,
    ),
    (
        "erro_obs",
        [r"configuração do OBS", r"arquivo de cenas do OBS", r"OBS está aberto", r"OBS Studio"],
        "Não foi possível ler ou alterar a configuração do OBS.",
        "Feche o OBS Studio, confira se ele já foi aberto pelo menos uma vez neste computador e tente de novo.",
        False,
    ),
    (
        "erro_banco_vozes",
        [
            r"recalcular banco de vozes",
            r"banco de vozes",
            r"harvest",
            r"salvar amostras de",
            r"amostras de voz",
            r"amostras vocais",
            r"embeddings_bank\.npy",
            r"embedding\.npy",
            r"Subprocesso de voz falhou",
            r"Subprocesso de recálculo falhou",
            r"speechbrain",
        ],
        "Não foi possível atualizar as amostras ou o banco de vozes.",
        "Confira se a gravação ainda está na pasta e tente de novo ou use “Recalcular banco de vozes”.",
        True,
    ),
    (
        "resposta_ia_invalida",
        [
            r"Resposta vazia",
            r"JSONDecodeError",
            r"Expecting value",
            r"JSON retornado pela IA",
            r"resposta JSON da IA",
            r"Unterminated string",
        ],
        "A IA respondeu fora do formato esperado.",
        "Isso costuma passar sozinho: use Re-analisar só com IA. A transcrição não é perdida.",
        False,
    ),
    (
        "falha_mkvpropedit",
        [
            r"mkvpropedit falhou",
            r"mkvpropedit[^\n]*(?:exited|code \d+|código \d+|error)",
        ],
        "O MKVToolNix não conseguiu gravar os capítulos dentro do vídeo.",
        "Feche players ou programas que estejam usando o arquivo e tente de novo. Se repetir, o vídeo pode estar danificado.",
        True,
    ),
    (
        "falha_ffmpeg",
        [
            r"FFmpeg falhou",
            r"ffprobe falhou",
            r"Falha ao inspecionar[^\n]*ffprobe",
            r"ff(?:mpeg|probe)[^\n]*(exited|code \d+|código \d+)",
            r"Erro ao criar mix para Whisper",
            r"FFmpeg excedeu o tempo limite",
            r"Invalid data found when processing input",
            r"Conversion failed!",
            r"Error muxing a packet",
            r"Error opening (?:input|output)",
            r"moov atom not found",
            r"Could not write header",
            r"does not contain any stream",
            r"Stream map [^\n]* matches no streams",
            r"Error initializing complex filters",
            r"\[(?:matroska|mov,mp4|h264|hevc|aac|opus)[^\]]*\]",
        ],
        "O FFmpeg (componente de vídeo) não conseguiu terminar a tarefa.",
        "Tente de novo. Se repetir com o mesmo vídeo, ele pode estar danificado: abra-o em um player para conferir.",
        True,
    ),
    (
        "seletor_pastas",
        [
            r"Seletor de pastas retornou código",
            r"win_folder_picker",
            r"Não consegui abrir a janela de pastas",
            r"FolderBrowserDialog",
            r"IFileDialog",
        ],
        "Não foi possível abrir a janela para escolher a pasta no Windows.",
        "Tente de novo ou digite o caminho da pasta diretamente no campo de texto.",
        True,
    ),
    (
        "falha_gravacao_arquivo",
        [
            r"Não consegui gravar o arquivo \.env",
            r"Não foi possível salvar o glossário",
            r"Não foi possível salvar o arquivo de capítulos",
            r"Não consegui usar essa pasta",
            r"Erro ao renomear MKV",
            r"Read-only file system",
            r"\[Errno 30\]",
        ],
        "Não foi possível salvar o arquivo ou gravar na pasta escolhida.",
        "Confira se você tem permissão na pasta, feche programas que possam estar usando o arquivo ou tente escolher outra pasta.",
        False,
    ),
    (
        "worker_caiu",
        [
            r"Processo worker encerrou abruptamente",
            r"encerrou abruptamente",
            r"0xC0000409",
            r"3221226505",
            r"-1073740791",
            r"Lote encerrou",
        ],
        "O processamento fechou de repente, sem aviso.",
        "Clique em Processar de novo: ele continua de onde parou. Se cair outra vez, clique em “Relatar um problema” e envie ao Matheus.",
        True,
    ),
    (
        "interrompido",
        [r"Processamento anterior interrompido"],
        "O programa foi fechado antes de terminar a tarefa.",
        "Clique em “Tentar de novo”. Se você fechou a janela ou o computador desligou, isso é esperado.",
        False,
    ),
    (
        "cancelado",
        [r"Cancelado pelo usuário", r"cancelado pelo usuário"],
        "O processamento foi cancelado por você.",
        "Nada a fazer. Clique em Processar quando quiser recomeçar.",
        False,
    ),
]

_COMPILADAS = [
    (cod, [re.compile(p, re.IGNORECASE) for p in pads], o_que, fazer, ajuda)
    for cod, pads, o_que, fazer, ajuda in REGRAS
]

_REGRAS_POR_CODIGO: dict[str, tuple[str, str, bool]] = {
    cod: (o_que, fazer, ajuda) for cod, _pads, o_que, fazer, ajuda in REGRAS
}

RAW_EXCEPTION_DETAIL_RE = re.compile(
    r"(?:Traceback|JSONDecodeError|Expecting value|Unterminated string|"
    r"\b(?:ValueError|TypeError|KeyError|AttributeError|RuntimeError|OSError|"
    r"PermissionError|FileNotFoundError|FileExistsError|TimeoutError|"
    r"ConnectionError|CalledProcessError|UnicodeDecodeError)\s*:|"
    r"\[(?:Errno|WinError)\s+\d+\]|"
    r"Erro ao interpretar resposta do Claude:|"
    r"CUDA out of memory|No space left on device|"
    r"RESOURCE_EXHAUSTED|API_KEY_INVALID|API key not valid|PERMISSION_DENIED|"
    r"Invalid data found when processing input|Conversion failed!|"
    r"mkvpropedit falhou|FFmpeg falhou|"
    r"Subprocesso de (?:voz|recálculo) falhou|Seletor de pastas retornou código|"
    r"Permission denied|Read-only file system|being used by another process)",
    re.IGNORECASE,
)

GENERICA_O_QUE = "Algo deu errado e o programa não reconheceu o motivo."
GENERICA_FAZER = "Tente de novo. Se o erro voltar, clique em “Relatar um problema” e envie ao Matheus."


def _limpar(raw: str) -> str:
    texto = str(raw or "").strip()
    mudou = True
    while mudou:
        mudou = False
        for pref in _PREFIXOS:
            if texto.startswith(pref):
                texto = texto[len(pref) :].strip()
                mudou = True
    return texto


def _formatar_gb(bytes_livres: int) -> str:
    gb = bytes_livres / (1024**3)
    return f"{gb:.1f} GB".replace(".", ",")


_WIN_DRIVE_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]):(?:\\|/)")


def _norm_path_text(texto: str) -> str:
    return texto.replace("\\\\", "/").replace("\\", "/").rstrip("/").lower()


def _drive_prefix(path: Path | str) -> str:
    s = str(path)
    if len(s) >= 2 and s[1] == ":" and s[0].isalpha():
        return f"{s[0].upper()}:"
    return ""


def _garantir_path(valor: Any) -> Path | str:
    if isinstance(valor, Path):
        return valor
    try:
        return Path(valor)
    except NotImplementedError:
        return str(valor)


def _identificar_pasta_disco(tecnico: str) -> Path | str:
    """
    Identifica qual pasta de trabalho (OBS_RECORDINGS_DIR, CLIPS_DIR ou TEMP_DIR)
    corresponde ao erro de espaço em disco, mantendo TEMP_DIR como fallback padrão.
    """
    temp_dir = _garantir_path(TEMP_DIR)
    candidatos = [_garantir_path(OBS_RECORDINGS_DIR), _garantir_path(CLIPS_DIR), temp_dir]
    if not tecnico:
        return temp_dir

    tecnico_norm = _norm_path_text(tecnico)
    ordenados = sorted(candidatos, key=lambda p: len(_norm_path_text(str(p))), reverse=True)
    for cand in ordenados:
        cand_norm = _norm_path_text(str(cand))
        if not cand_norm:
            continue
        idx = tecnico_norm.find(cand_norm)
        while idx != -1:
            end = idx + len(cand_norm)
            if end == len(tecnico_norm) or tecnico_norm[end] in "/ \t\r\n\"'.,;:)]}":
                return cand
            idx = tecnico_norm.find(cand_norm, idx + 1)

    for match in _WIN_DRIVE_RE.finditer(tecnico):
        drive = f"{match.group(1).upper()}:"
        for cand in candidatos:
            if _drive_prefix(cand) == drive:
                return cand

    return temp_dir


def _dados_disco(tecnico: str = "") -> dict[str, str]:
    alvo = _identificar_pasta_disco(tecnico)
    pasta = str(alvo)
    try:
        livre = _formatar_gb(shutil.disk_usage(alvo).free)
    except Exception:
        livre = "não consegui medir"
    return {"pasta": pasta, "livre": livre, "porta": str(SERVER_PORT)}


def _build_rule_info(cod: str, o_que: str, fazer: str, ajuda: bool, tecnico: str) -> dict[str, Any]:
    precisa_disco = "{pasta}" in o_que or "{livre}" in o_que or "{pasta}" in fazer or "{livre}" in fazer
    dados = _dados_disco(tecnico) if precisa_disco else {"porta": str(SERVER_PORT)}
    return {
        "known": True,
        "code": cod,
        "what": o_que.format(**dados),
        "todo": fazer.format(**dados),
        "report": ajuda,
        "technical": tecnico,
    }


def explain(raw: str | None) -> dict[str, Any]:
    """Traduz o texto de um erro. Sempre devolve o texto original em "technical"."""
    tecnico = _limpar(raw or "")
    for cod, pads, o_que, fazer, ajuda in _COMPILADAS:
        if any(p.search(tecnico) for p in pads):
            return _build_rule_info(cod, o_que, fazer, ajuda, tecnico)
    return {
        "known": False,
        "code": "desconhecido",
        "what": GENERICA_O_QUE,
        "todo": GENERICA_FAZER,
        "report": True,
        "technical": tecnico,
    }


def explain_with_fallback(
    raw: str | None,
    *,
    fallback_code: str | None = None,
    context_hint: str | None = None,
) -> dict[str, Any]:
    """Traduz o erro e, se não casar com nenhuma regra específica, aplica `context_hint` ou `fallback_code`."""
    tecnico = _limpar(raw or "")
    if context_hint:
        combined = f"{context_hint}: {tecnico}" if tecnico else context_hint
        info = explain(combined)
        info["technical"] = tecnico
        if info["known"]:
            return info
    info = explain(tecnico)
    if not info["known"] and fallback_code and fallback_code in _REGRAS_POR_CODIGO:
        o_que, fazer, ajuda = _REGRAS_POR_CODIGO[fallback_code]
        return _build_rule_info(fallback_code, o_que, fazer, ajuda, tecnico)
    return info


def extract_raw_error_text(exc_or_msg: BaseException | str | None) -> str:
    """Extrai o texto técnico original preservando o nome da exceção quando útil para diagnóstico."""
    if isinstance(exc_or_msg, BaseException):
        msg = str(exc_or_msg).strip()
        exc_name = type(exc_or_msg).__name__
        if not msg:
            return exc_name
        if exc_name in msg:
            return msg
        return f"{exc_name}: {msg}"
    return str(exc_or_msg or "").strip()


def format_friendly_error(
    exc_or_msg: BaseException | str | None,
    *,
    fallback_code: str | None = None,
    prefix: str | None = None,
    context_hint: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Traduz exceção ou mensagem crua em `(detail_amigavel, error_info)` preservando `technical`."""
    raw_text = extract_raw_error_text(exc_or_msg)
    info = explain_with_fallback(raw_text, fallback_code=fallback_code, context_hint=context_hint)
    base_detail = f"{info['what']} {info['todo']}".strip()
    clean_prefix = (prefix or "").strip()
    if clean_prefix:
        detail = f"{clean_prefix} {base_detail}".strip()
        info = {**info, "what": f"{clean_prefix} {info['what']}".strip()}
    else:
        detail = base_detail
    return detail, info


def friendly_text(raw: str | None) -> str:
    """Versão em uma linha (o que aconteceu + o que fazer), para listas e histórico."""
    info = explain(raw)
    return f"{info['what']} {info['todo']}"
