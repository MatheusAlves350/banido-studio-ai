"""
Edição das configurações do arquivo .env pelo painel (item D2 do roadmap).

Este módulo guarda o catálogo das opções que o usuário pode mudar, lê os valores atuais do .env e valida o
que for enviado. A gravação usa first_run.upsert_env, que preserva comentários e as demais linhas.
Chaves de API e senha de acesso ficam de fora de propósito: as chaves têm campo próprio em Configurações
(guardadas fora do .env) e a senha de rede não deve ser mostrada nem editada pela interface.
"""

import re
from pathlib import Path
from typing import Any

from app import first_run
from app.ai.ollama import validate_ollama_url

TEXT, CHOICE, BOOL, FOLDER, NUMBER = "text", "choice", "bool", "folder", "number"
MAX_TEXT_LEN = 200

_TRUE = ("1", "true", "yes", "sim", "on")
_FALSE = ("0", "false", "no", "nao", "não", "off")

LANGUAGES = [
    ("pt", "Português"),
    ("en", "Inglês"),
    ("es", "Espanhol"),
    ("fr", "Francês"),
    ("de", "Alemão"),
    ("it", "Italiano"),
    ("ja", "Japonês"),
    ("auto", "Detectar sozinho"),
]


def _field(
    key,
    label,
    kind,
    group,
    help_text,
    default="",
    options=None,
    optional=False,
    advanced=False,
    minimum=None,
    maximum=None,
    integer=False,
    autocomplete="off",
):
    return {
        "key": key,
        "label": label,
        "kind": kind,
        "group": group,
        "help": help_text,
        "default": default,
        "options": options or [],
        "optional": optional,
        "advanced": advanced,
        "minimum": minimum,
        "maximum": maximum,
        "integer": integer,
        "autocomplete": autocomplete,
    }


FIELDS: list[dict[str, Any]] = [
    _field(
        "BANIDO_HOST_NAME",
        "Seu nome nas falas",
        TEXT,
        "Identidade",
        "Nome do dono do microfone (Faixa 2). Aparece nas transcrições e nos títulos.",
        "Host",
        autocomplete="name",
    ),
    _field("BANIDO_GROUP_NAME", "Nome do canal ou do grupo", TEXT, "Identidade", "", "Banido Studio"),
    _field(
        "BANIDO_OBS_DIR",
        "Gravações do OBS",
        FOLDER,
        "Pastas",
        "Pasta onde o OBS salva os vídeos (.mkv). O programa lista e processa o que estiver nela.",
    ),
    _field("BANIDO_CLIPS_DIR", "Cortes prontos", FOLDER, "Pastas", "Pasta onde os cortes exportados são salvos."),
    _field(
        "BANIDO_VOICE_BANK_DIR",
        "Vozes dos amigos",
        FOLDER,
        "Pastas",
        "Amostras de voz usadas para reconhecer quem está falando.",
    ),
    _field(
        "BANIDO_MODELS_DIR",
        "Modelos de IA baixados",
        FOLDER,
        "Pastas",
        "Os modelos são grandes (vários GB). Escolha um disco com espaço livre.",
    ),
    _field(
        "BANIDO_TEMP_DIR",
        "Arquivos temporários",
        FOLDER,
        "Pastas",
        "Opcional. Um SSD rápido deixa o processamento mais ágil. Vazio usa a pasta temporária do Windows.",
        optional=True,
    ),
    _field(
        "BANIDO_OBS_CONFIG_DIR",
        "Configuração do OBS Studio",
        FOLDER,
        "Pastas",
        "Opcional. Só preencha se usar OBS portátil ou pasta personalizada de configuração (aceita a raiz portátil com config/obs-studio).",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_WHISPER_MODEL",
        "Modelo de transcrição",
        CHOICE,
        "Transcrição",
        "O large-v3 é o mais preciso e usa mais memória da placa de vídeo. Em computadores mais fracos, use medium.",
        "large-v3",
        [
            ("large-v3", "large-v3 (melhor qualidade)"),
            ("large-v2", "large-v2"),
            ("medium", "medium (mais leve)"),
            ("small", "small"),
            ("base", "base"),
            ("tiny", "tiny (só para testes)"),
        ],
    ),
    _field(
        "BANIDO_WHISPER_DEVICE",
        "Onde transcrever",
        CHOICE,
        "Transcrição",
        "Automático usa a placa de vídeo NVIDIA quando existe. Processador (CPU) funciona, porém bem mais devagar.",
        "auto",
        [("auto", "Automático"), ("cuda", "Placa de vídeo (GPU)"), ("cpu", "Processador (CPU)")],
    ),
    _field(
        "BANIDO_WHISPER_COMPUTE_TYPE",
        "Precisão da transcrição",
        CHOICE,
        "Transcrição",
        "Se faltar memória da placa de vídeo, escolha int8_float16: usa menos memória e perde muito pouca qualidade.",
        "auto",
        [
            ("auto", "Automática"),
            ("float16", "float16 (melhor qualidade)"),
            ("int8_float16", "int8_float16 (usa menos memória)"),
            ("int8", "int8 (mais leve)"),
            ("float32", "float32 (só para CPU)"),
        ],
    ),
    _field(
        "BANIDO_WHISPER_LANGUAGE",
        "Idioma das falas",
        CHOICE,
        "Transcrição",
        "Idioma falado nos vídeos. Detectar sozinho é mais lento e pode errar em trechos curtos.",
        "pt",
        LANGUAGES,
    ),
    _field(
        "BANIDO_SEPARATE_TRACKS",
        "Transcrever o microfone e o Discord separados",
        BOOL,
        "Transcrição",
        "Detecta falas sobrepostas, mas transcreve uma vez por faixa (mais lento). Desligado usa o mix único.",
        "1",
    ),
    _field(
        "BANIDO_ISOLATE_VOICE_SUBPROCESS",
        "Isolar o reconhecimento de vozes em processo separado",
        BOOL,
        "Transcrição",
        "Roda o reconhecimento de vozes (SpeechBrain) em um processo separado para evitar quedas 0xC0000409 "
        "depois da transcrição. Se falhar, mantém a legenda separada entre você e o Discord.",
        "1",
        advanced=True,
    ),
    _field(
        "BANIDO_KEEP_ORIG_AUDIO_BACKUP",
        "Guardar o áudio original ao normalizar o volume",
        BOOL,
        "Transcrição",
        "Mantém uma cópia do mix original dentro do vídeo. Desligar economiza espaço, mas não há como desfazer.",
        "1",
    ),
    _field(
        "BANIDO_AUTO_PAUSE_ON_RECORDING",
        "Pausar enquanto o OBS grava",
        BOOL,
        "Pausa automática",
        "Evita que o processamento atrapalhe a gravação ou o jogo.",
        "1",
    ),
    _field(
        "BANIDO_PAUSE_PROCESSES",
        "Jogos que também pausam o processamento",
        TEXT,
        "Pausa automática",
        "Opcional. Nomes dos programas separados por vírgula, por exemplo: cs2.exe, valorant.exe",
        optional=True,
    ),
    _field(
        "BANIDO_OBS_RESOLUTION",
        "Resolução e FPS",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "Estas informações entram na descrição gerada para o YouTube.",
        "3840x2160 (4K UHD) @ 60 FPS",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_OBS_ENCODER",
        "Codificador do OBS",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "",
        "NVENC AV1 / HEVC Hardware",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_OBS_RATE_CONTROL",
        "Controle de taxa",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "",
        "CQP (Qualidade Constante)",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_OBS_PRESET",
        "Predefinição do codificador",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "",
        "Alta Qualidade | Multipass",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_OBS_COLOR",
        "Formato de cor",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "",
        "Rec. 709 | NV12",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_GPU_LABEL",
        "Placa de vídeo",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "Vazio: o programa detecta sozinho.",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_CPU_LABEL",
        "Processador",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "Vazio: o programa detecta sozinho.",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_RAM_LABEL",
        "Memória RAM",
        TEXT,
        "Ficha técnica na descrição do vídeo",
        "Vazio: o programa detecta sozinho.",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_FIXED_TAGS",
        "Tags fixas do canal",
        TEXT,
        "Inteligência artificial e títulos",
        "Opcional. Entram em todo vídeo, separadas por vírgula. Deixe vazio para não usar tags fixas.",
        "Grupo Banido, Discord, Gameplay, Melhores Momentos",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_AI_TEMPERATURE",
        "Criatividade da análise da IA",
        NUMBER,
        "Inteligência artificial e títulos",
        "De 0 a 1,5. Perto de 0 a IA segue o formato à risca; valores altos deixam as respostas mais variadas e arriscam quebrar o formato.",
        "0.2",
        advanced=True,
        minimum=0,
        maximum=1.5,
    ),
    _field(
        "BANIDO_AI_TOKEN_MARGIN_PCT",
        "Margem de segurança do tamanho do envio (%)",
        NUMBER,
        "Inteligência artificial e títulos",
        "O aviso de “transcrição grande demais” aparece quando o envio chega a este percentual abaixo do limite do modelo. De 0 a 60.",
        "20",
        advanced=True,
        minimum=0,
        maximum=60,
        integer=True,
    ),
    _field(
        "BANIDO_OLLAMA_URL",
        "Endereço do Ollama (IA no seu computador)",
        TEXT,
        "Inteligência artificial e títulos",
        "Opcional. Só mude se o Ollama estiver em outro endereço. Vazio usa http://127.0.0.1:11434.",
        optional=True,
        advanced=True,
    ),
    _field(
        "BANIDO_OLLAMA_CTX_MAX",
        "Tamanho máximo da conversa no Ollama",
        NUMBER,
        "Inteligência artificial e títulos",
        "Tamanho máximo do texto enviado de uma vez. Valores altos usam mais memória da placa de vídeo. De 4096 a 262144.",
        "32768",
        advanced=True,
        minimum=4096,
        maximum=262144,
        integer=True,
    ),
    _field(
        "BANIDO_HIGHLIGHT_WEIGHT_AI",
        "Peso da nota da IA nos melhores momentos",
        NUMBER,
        "Melhores momentos",
        "De 0 a 100. A nota final mistura a opinião da IA com a risada e o caos de vozes. Só a proporção importa.",
        "60",
        advanced=True,
        minimum=0,
        maximum=100,
        integer=True,
    ),
    _field(
        "BANIDO_HIGHLIGHT_WEIGHT_TELEMETRY",
        "Peso da risada e do caos nos melhores momentos",
        NUMBER,
        "Melhores momentos",
        "De 0 a 100. Os dois pesos juntos definem a proporção; 60 e 40 é o padrão.",
        "40",
        advanced=True,
        minimum=0,
        maximum=100,
        integer=True,
    ),
    _field(
        "BANIDO_MAX_MOSAICS",
        "Máximo de mosaicos por vídeo",
        NUMBER,
        "Mosaicos",
        "De 1 a 30. Mais mosaicos ajudam a IA a entender o vídeo, mas aumentam o tamanho do envio.",
        "12",
        advanced=True,
        minimum=1,
        maximum=30,
        integer=True,
    ),
    _field(
        "BANIDO_SCENE_THRESHOLD",
        "Sensibilidade para detectar troca de cena",
        NUMBER,
        "Mosaicos",
        "De 0,02 a 0,9. Valores menores acham mais trocas de cena. O padrão ainda não foi calibrado com gravações reais.",
        "0.25",
        advanced=True,
        minimum=0.02,
        maximum=0.9,
    ),
    _field(
        "BANIDO_MOSAIC_CUDA_BATCH",
        "Quadros por lote na placa de vídeo (mosaico)",
        NUMBER,
        "Mosaicos",
        "De 1 a 16. Limita quantos quadros são processados de uma vez na placa de vídeo para evitar falta de memória.",
        "4",
        advanced=True,
        minimum=1,
        maximum=16,
        integer=True,
    ),
    _field(
        "BANIDO_MOSAIC_WORKERS",
        "Mosaicos adicionais em paralelo",
        NUMBER,
        "Mosaicos",
        "De 1 a 4. Quantos mosaicos extras são gerados ao mesmo tempo. Valores altos aumentam o uso de GPU e disco.",
        "2",
        advanced=True,
        minimum=1,
        maximum=4,
        integer=True,
    ),
]

FIELDS_BY_KEY = {f["key"]: f for f in FIELDS}


def read_env_file(path: Path | None = None) -> dict[str, str]:
    """Valores gravados hoje no .env (sem aspas). Linhas comentadas são ignoradas."""
    env_path = path or first_run.ENV_PATH
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    for raw in env_path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$", raw)
        if not match:
            continue
        val = match.group(2).strip()
        if val and val[0] in "\"'":
            quote = val[0]
            end_idx = val.find(quote, 1)
            if end_idx != -1:
                trailing = val[end_idx + 1 :].strip()
                if not trailing or trailing.startswith("#"):
                    val = val[1:end_idx]
            elif len(val) >= 2 and val[-1] == quote:
                val = val[1:-1]
        elif val.startswith("#"):
            val = ""
        else:
            val = re.sub(r"\s+#.*$", "", val).strip()
        values[match.group(1)] = val
    return values


def _normalize_bool(raw: str, default: str) -> str:
    text = (raw or "").strip().lower()
    if text in _TRUE:
        return "1"
    if text in _FALSE:
        return "0"
    return default


def current_values(path: Path | None = None) -> dict[str, str]:
    """Valor atual de cada opção. Opções fora do .env aparecem com o valor padrão."""
    saved = read_env_file(path)
    out: dict[str, str] = {}
    for f in FIELDS:
        raw = saved.get(f["key"])
        if f["kind"] == BOOL:
            out[f["key"]] = _normalize_bool(raw if raw is not None else f["default"], f["default"])
        elif f["key"] == "BANIDO_FIXED_TAGS":
            out[f["key"]] = f["default"] if raw is None else raw.strip()
        elif raw is None or not raw.strip():
            out[f["key"]] = "" if f["optional"] or f["kind"] == FOLDER else f["default"]
        else:
            out[f["key"]] = raw.strip()
    return out


def describe(effective_folders: dict[str, str], path: Path | None = None) -> dict[str, Any]:
    """Catálogo + valores para a tela. Pastas sem valor no .env mostram a pasta realmente em uso."""
    values = current_values(path)
    for key, folder in effective_folders.items():
        if key in values and not values[key]:
            values[key] = folder
    return {"fields": FIELDS, "values": values}


def validate(
    updates: dict[str, Any],
    create_missing_folders: bool = False,
) -> tuple[dict[str, str], dict[str, str]]:
    """Valida o que veio da tela. Devolve (valores prontos para gravar, erros por opção)."""
    clean: dict[str, str] = {}
    errors: dict[str, str] = {}
    for key, raw in (updates or {}).items():
        field = FIELDS_BY_KEY.get(key)
        if field is None:
            errors[key] = "Opção desconhecida."
            continue
        text = "" if raw is None else str(raw)
        label = field["label"]
        if field["kind"] == BOOL:
            norm = _normalize_bool(text, "")
            if not norm:
                errors[key] = f"“{label}”: escolha Ligado ou Desligado."
            else:
                clean[key] = norm
        elif field["kind"] == CHOICE:
            if text.strip() not in [v for v, _ in field["options"]]:
                errors[key] = f"“{label}”: escolha uma das opções da lista."
            else:
                clean[key] = text.strip()
        elif field["kind"] == FOLDER:
            if not text.strip():
                if field["optional"]:
                    clean[key] = ""
                else:
                    errors[key] = f"“{label}”: escolha uma pasta."
                continue
            folder, err = first_run.validate_folder(text, create_if_missing=create_missing_folders)
            if err:
                errors[key] = f"“{label}”: {err}"
            else:
                clean[key] = str(folder)
        elif field["kind"] == NUMBER:
            raw_num = text.strip().replace(",", ".")
            if not raw_num:
                clean[key] = field["default"]
                continue
            try:
                number = float(raw_num)
            except ValueError:
                errors[key] = f"“{label}”: digite um número."
                continue
            low, high = field["minimum"], field["maximum"]
            if not (low <= number <= high):
                faixa = f"{low:g} a {high:g}".replace(".", ",")
                errors[key] = f"“{label}”: use um valor de {faixa}."
            elif field["integer"] and number != int(number):
                errors[key] = f"“{label}”: use um número inteiro."
            else:
                clean[key] = str(int(number)) if field["integer"] else str(number)
        elif key == "BANIDO_OLLAMA_URL":
            raw_url = text.strip()
            if not raw_url:
                clean[key] = ""
            elif len(raw_url) > MAX_TEXT_LEN:
                errors[key] = f"“{label}”: texto longo demais (máximo {MAX_TEXT_LEN} letras)."
            else:
                normalized, url_err = validate_ollama_url(raw_url)
                if url_err or not normalized:
                    errors[key] = f"“{label}”: {url_err}"
                else:
                    clean[key] = normalized
        else:
            value = re.sub(r"\s+", " ", re.sub(r"[\r\n\t\"'#]", " ", text)).strip()
            if len(value) > MAX_TEXT_LEN:
                errors[key] = f"“{label}”: texto longo demais (máximo {MAX_TEXT_LEN} letras)."
            elif not value and not field["optional"]:
                errors[key] = f"“{label}” não pode ficar vazio."
            else:
                clean[key] = value
    return clean, errors


def changed_only(clean: dict[str, str], baseline: dict[str, str]) -> dict[str, str]:
    """Só o que mudou em relação ao que a tela mostrava, para não reescrever o .env à toa."""
    out = {}
    for key, val in clean.items():
        old = baseline.get(key, "")
        if FIELDS_BY_KEY[key]["kind"] == FOLDER and val and old and Path(val) == Path(old):
            continue
        if old != val:
            out[key] = val
    return out
