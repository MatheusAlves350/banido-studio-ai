"""Montagem de título, descrição, tags e capítulos para o YouTube a partir da resposta da IA."""

import os
import re
from typing import Any
from app.config import PC_SPECS, OBS_SPECS, AI_SPECS, HOST_SPEAKER_NAME
from app.timecode import format_seconds_to_hhmmss, parse_timestamp_to_seconds


YT_MAX_DESC_CHARS = 5000
YT_MAX_TAGS_CHARS = 480
DEFAULT_FIXED_TAGS = ["Grupo Banido", "Discord", "Gameplay", "Melhores Momentos"]


def get_fixed_tags() -> list[str]:
    """Tags fixas do canal. BANIDO_FIXED_TAGS no .env (separadas por vírgula) substitui a lista padrão."""
    raw = os.getenv("BANIDO_FIXED_TAGS")
    if raw is None:
        return list(DEFAULT_FIXED_TAGS)
    return [t.strip() for t in raw.split(",") if t.strip()]


GENERIC_SPEAKER_LABELS = {
    "discord",
    "vários (discord)",
    "varios (discord)",
    "vários",
    "varios",
    "amigo",
    "amiga",
    "desconhecido",
    "desconhecida",
    "indefinido",
    "indefinida",
    "outro",
    "outra",
    "participante",
    "voz",
    "ninguém",
    "ninguem",
    "",
}


def sanitize_video_title(title: str) -> str:
    """
    Substitui colchetes [] por '-' conforme padrão aceito no YouTube.
    Ex: '[GTA V] O Golpe' -> 'GTA V - O Golpe'
    """
    txt = str(title or "").strip()
    if not txt:
        return ""
    # Caso clássico de prefixo "[Jogo] Resto" -> "Jogo - Resto"
    txt = re.sub(r"^\[\s*([^\[\]]+?)\s*\]\s*[-–—:]?\s*", r"\1 - ", txt)
    # Qualquer outro colchete restante no meio do título -> " - "
    txt = re.sub(r"\[\s*([^\[\]]+?)\s*\]", r"\1", txt)
    txt = txt.replace("[", "-").replace("]", "-")
    txt = re.sub(r"\s*-\s*-\s*", " - ", txt)
    txt = re.sub(r"\s{2,}", " ", txt).strip(" -")
    return txt


def extract_video_participants(ai_data: dict[str, Any]) -> list[str]:
    """
    Extrai a lista de integrantes do vídeo presumidos pela detecção de áudio
    (segmentos + mapeamento confirmado/deduzido), sempre colocando o anfitrião primeiro.
    """
    found: list[str] = []
    seen_lower = set()

    def _add(name: str):
        clean = str(name or "").strip()
        low = clean.lower()
        if not clean or low in GENERIC_SPEAKER_LABELS:
            return
        if re.match(r"^voz[_\s]*\d+$", low):
            return
        if low.startswith("desconhecid") or low.startswith("não ") or low.startswith("nao "):
            return
        if low not in seen_lower:
            seen_lower.add(low)
            found.append(clean)

    # 1. Nomes presentes nos segmentos de fala
    host_low = HOST_SPEAKER_NAME.strip().lower()
    has_host = False
    for seg in ai_data.get("segments") or []:
        spk = str(seg.get("speaker") or "").strip()
        if spk.lower() == host_low:
            has_host = True
        else:
            _add(spk)

    # 2. Nomes no speaker_mapping (caso algum tenha sido confirmado ou deduzido)
    mapping = ai_data.get("speaker_mapping") or {}
    if isinstance(mapping, dict):
        for _, info in mapping.items():
            raw = str(info.get("name") if isinstance(info, dict) else info or "").strip()
            head = re.split(r"[\(\-\—\:\[]", raw, maxsplit=1)[0].strip()
            if head and not any(
                head.lower().startswith(bad)
                for bad in (
                    "desconhecid",
                    "provavelmente",
                    "possivelmente",
                    "talvez",
                    "não",
                    "nao",
                    "sem ",
                    "indefinid",
                )
            ):
                _add(head)

    if has_host or host_low not in seen_lower:
        # Anfitrião da gravação sempre listado primeiro
        found = [n for n in found if n.lower() != host_low]
        found.insert(0, HOST_SPEAKER_NAME)

    return found


def build_youtube_tags_csv(ai_data: dict[str, Any], max_chars: int = YT_MAX_TAGS_CHARS) -> str:
    """
    Gera lista contínua de tags separadas por vírgula (sem '#'), pronta para colar
    direto no campo de Tags do YouTube Studio (respeitando limite de ~500 chars).
    """
    raw_tags: list[str] = []
    main_game = str(ai_data.get("main_game") or "").strip()
    if main_game and main_game.lower() not in ("gameplay", "videogame"):
        raw_tags.append(main_game)

    for og in ai_data.get("other_games") or []:
        og_str = str(og or "").strip()
        if og_str and og_str.lower() not in ("gameplay", "videogame"):
            raw_tags.append(og_str)

    for t in ai_data.get("topics") or []:
        if isinstance(t, dict):
            for tag in t.get("tags") or []:
                raw_tags.append(str(tag))

    raw_tags.extend(get_fixed_tags())
    info = ai_data.get("video_info") or {}
    if int(info.get("width") or 0) >= 3840 and float(info.get("fps") or 0) >= 59.0:
        raw_tags.append("4K 60fps")  # só entra se o ffprobe confirmou (B4)

    cleaned_tags: list[str] = []
    seen = set()
    for tag in raw_tags:
        clean = re.sub(r"^[#]+", "", str(tag or "").strip())
        clean = re.sub(r"[,\[\]]+", "", clean).strip()
        if not clean:
            continue
        key = clean.lower()
        if key not in seen:
            seen.add(key)
            cleaned_tags.append(clean)

    # Montar texto contínuo separado por ", " respeitando max_chars
    selected: list[str] = []
    cur_len = 0
    for tag in cleaned_tags:
        add_len = len(tag) + (2 if selected else 0)
        if cur_len + add_len > max_chars:
            break
        selected.append(tag)
        cur_len += add_len

    return ", ".join(selected)


def normalize_youtube_chapters(raw_chapters: Any, duration_sec: float | None = None) -> list[dict[str, str]]:
    """
    Normaliza capítulos segundo as regras obrigatórias do YouTube:
    - Ordenação estritamente cronológica;
    - Sem timestamps após o fim do vídeo;
    - Espaçamento mínimo de 10s entre capítulos (exigência do YouTube);
    - Primeiro capítulo obrigatoriamente em 00:00:00 (sem isso o YouTube desativa todos os capítulos!).
    """
    parsed: list[tuple] = []
    for c in raw_chapters or []:
        if not isinstance(c, dict):
            continue
        ts_raw = str(c.get("timestamp") or c.get("time") or "00:00:00").strip()
        ts_sec = parse_timestamp_to_seconds(ts_raw)
        if ts_sec is None or ts_sec < 0:
            continue
        if duration_sec and duration_sec > 0 and ts_sec > duration_sec + 5:
            continue
        title = sanitize_video_title(str(c.get("title") or c.get("name") or "Capítulo").strip()) or "Capítulo"
        parsed.append((int(round(ts_sec)), title))

    parsed.sort(key=lambda x: x[0])

    # Filtrar duplicados e garantir >= 10s entre capítulos consecutivos
    clean_entries: list[tuple] = []
    for sec_val, title in parsed:
        if not clean_entries:
            clean_entries.append((sec_val, title))
        else:
            prev_sec, _ = clean_entries[-1]
            if sec_val - prev_sec >= 10:
                clean_entries.append((sec_val, title))

    # Regra obrigatória do YouTube: primeiro capítulo DEVE começar em 00:00:00
    if not clean_entries:
        clean_entries = [(0, "Início da Sessão")]
    elif clean_entries[0][0] > 0:
        if clean_entries[0][0] < 10:
            clean_entries[0] = (0, clean_entries[0][1])
        else:
            clean_entries.insert(0, (0, "Início da Sessão"))

    return [
        {"timestamp": format_seconds_to_hhmmss(sec_val, mode="round"), "title": title}
        for sec_val, title in clean_entries
    ]


def build_chapters_text(raw_chapters: Any, duration_sec: float | None = None) -> str:
    """C5: só os capítulos, uma linha por capítulo (`00:00:00 - Título`), prontos para colar na descrição.

    Usa a mesma normalização da descrição completa (primeiro em 00:00:00, mínimo de 10 s entre eles).
    """
    chapters = normalize_youtube_chapters(raw_chapters, duration_sec=duration_sec)
    return "\n".join(f"{c['timestamp']} - {c['title']}" for c in chapters)


_CHAPTER_LINE_RE = re.compile(r"^\s*(\d{1,2}:\d{2}(?::\d{2})?)\s*(?:[-–—:]\s*|\s+)(.+?)\s*$")


def parse_chapters_text(chapters_text: str) -> tuple[list[dict[str, str]], list[str]]:
    """Interpreta linhas de capítulos nos formatos `HH:MM:SS - Título` ou `MM:SS - Título`.

    Nunca lança exceção: devolve `(capitulos_validos, linhas_invalidas)` para uso na
    validação ao vivo e na persistência de sobrescritas manuais.
    """
    parsed: list[dict[str, str]] = []
    invalid_lines: list[str] = []
    for raw_line in str(chapters_text or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = _CHAPTER_LINE_RE.match(line)
        if not match:
            invalid_lines.append(line)
            continue
        ts_raw, title_raw = match.group(1), match.group(2).strip()
        parts = ts_raw.split(":")
        try:
            nums = [int(p) for p in parts]
        except ValueError:
            invalid_lines.append(line)
            continue
        if len(nums) == 3:
            hrs, mins, secs = nums
            if mins >= 60 or secs >= 60:
                invalid_lines.append(line)
                continue
            total_sec = hrs * 3600 + mins * 60 + secs
        elif len(nums) == 2:
            mins, secs = nums
            if secs >= 60:
                invalid_lines.append(line)
                continue
            total_sec = mins * 60 + secs
        else:
            invalid_lines.append(line)
            continue
        title = title_raw.lstrip("-–—:").strip()
        if not title:
            invalid_lines.append(line)
            continue
        parsed.append({"timestamp": format_seconds_to_hhmmss(float(total_sec), mode="round"), "title": title})
    return parsed, invalid_lines


def apply_youtube_overrides(data: dict[str, Any]) -> dict[str, bool]:
    """Aplica `youtube_overrides` (se presente) sobre `data` e retorna mapa de campos ativos."""
    active = {
        "youtube_description": False,
        "youtube_tags_csv": False,
        "chapters": False,
    }
    overrides = data.get("youtube_overrides")
    if not isinstance(overrides, dict):
        return active
    if "chapters" in overrides and isinstance(overrides["chapters"], list):
        data["chapters"] = list(overrides["chapters"])
        active["chapters"] = True
    if "youtube_tags_csv" in overrides and isinstance(overrides["youtube_tags_csv"], str):
        data["youtube_tags_csv"] = overrides["youtube_tags_csv"]
        active["youtube_tags_csv"] = True
    if "youtube_description" in overrides and isinstance(overrides["youtube_description"], str):
        data["youtube_description"] = overrides["youtube_description"]
        active["youtube_description"] = True
    return active


ALLOWED_AI_KEYS = (
    "main_game",
    "other_games",
    "session_summary",
    "title_options",
    "chapters",
    "topics",
    "highlights",
    "speaker_mapping",
    "youtube_tags_csv",
    "youtube_description",
)


def normalize_ai_data(data: dict[str, Any], duration_sec: float | None = None) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise ValueError("A resposta JSON da IA não é um objeto válido.")

    normalized: dict[str, Any] = {}
    if "main_game" in data:
        normalized["main_game"] = str(data.get("main_game") or "").strip()
    if "session_summary" in data:
        normalized["session_summary"] = str(data.get("session_summary") or "").strip()

    # A IA às vezes devolve número, texto ou true onde deveria vir uma lista: trata como lista vazia
    # (antes isso derrubava a análise inteira com TypeError). Texto em "topics" continua aceito.
    raw_chapters_val = data.get("chapters")
    raw_chapters: list[Any] = raw_chapters_val if isinstance(raw_chapters_val, list) else []
    raw_highlights_val = data.get("highlights")
    raw_highlights: list[Any] = raw_highlights_val if isinstance(raw_highlights_val, list) else []
    raw_topics_val = data.get("topics")
    raw_topics: list[Any]
    if isinstance(raw_topics_val, list):
        raw_topics = raw_topics_val
    elif isinstance(raw_topics_val, str):
        raw_topics = [raw_topics_val]
    else:
        raw_topics = []

    main_game_low = str(data.get("main_game") or "").strip().lower()

    # Normalizar other_games (removendo vazios, duplicados e repetições de main_game)
    og = data.get("other_games", [])
    if isinstance(og, str):
        og_list = [x.strip() for x in og.split(",") if x.strip()]
    elif isinstance(og, list):
        og_list = [str(x or "").strip() for x in og if str(x or "").strip()]
    else:
        og_list = []

    clean_other_games = []
    seen_og = set()
    for g in og_list:
        gl = g.lower()
        if (
            gl
            and gl != main_game_low
            and gl not in ("nenhum", "none", "n/a", "gameplay", "videogame")
            and gl not in seen_og
        ):
            seen_og.add(gl)
            clean_other_games.append(g)
    normalized["other_games"] = clean_other_games

    # Normalizar title_options (trocando [] por -)
    raw_titles = data.get("title_options")
    if isinstance(raw_titles, list):
        normalized["title_options"] = [sanitize_video_title(t) for t in raw_titles if str(t or "").strip()]
    else:
        normalized["title_options"] = []

    # Normalizar chapters seguindo regras estritas do YouTube (ordem cronológica + 00:00:00 obrigatório)
    normalized["chapters"] = normalize_youtube_chapters(raw_chapters, duration_sec=duration_sec)

    # Normalizar topics
    norm_topics = []
    for t in raw_topics:
        if isinstance(t, dict):
            tags = t.get("tags") or []
            if isinstance(tags, str):
                tags = [x.strip() for x in re.split(r"[\s,]+", tags) if x.strip()]
            norm_topics.append(
                {
                    "topic": str(t.get("topic") or t.get("title") or t.get("name") or "").strip(),
                    "timestamp": str(t.get("timestamp") or t.get("time") or "").strip(),
                    "tags": [re.sub(r"^[#]+", "", str(tag).strip()) for tag in tags if str(tag).strip()],
                }
            )
        elif isinstance(t, str) and t.strip():
            norm_topics.append({"topic": t.strip(), "timestamp": "", "tags": []})
    normalized["topics"] = [t for t in norm_topics if t["topic"]]

    # Normalizar highlights (garantir start/end dentro da duração real e ordem cronológica)
    norm_highlights: list[dict[str, Any]] = []
    for h in raw_highlights:
        if not isinstance(h, dict):
            continue
        start_val = parse_timestamp_to_seconds(h.get("start"))
        if start_val is None:
            start_val = parse_timestamp_to_seconds(h.get("start_time"))
        end_val = parse_timestamp_to_seconds(h.get("end"))
        if end_val is None:
            end_val = parse_timestamp_to_seconds(h.get("end_time"))

        start_sec = max(0.0, start_val if start_val is not None else 0.0)
        if duration_sec and duration_sec > 0 and start_sec >= duration_sec:
            # Descartar highlights alucinados após o fim do vídeo
            continue

        end_sec = end_val if (end_val is not None and end_val > start_sec) else (start_sec + 30.0)
        if (end_sec - start_sec) < 10.0:
            end_sec = start_sec + 15.0
        if duration_sec and duration_sec > 0:
            end_sec = min(end_sec, duration_sec)
            if end_sec <= start_sec:
                continue

        try:
            score = int(round(float(h.get("score", 85))))
        except (ValueError, TypeError, OverflowError):
            score = 85
        score = max(0, min(100, score))

        norm_highlights.append(
            {
                "start": round(start_sec, 2),
                "end": round(end_sec, 2),
                "start_time": format_seconds_to_hhmmss(start_sec, mode="round"),
                "end_time": format_seconds_to_hhmmss(end_sec, mode="round"),
                "score": score,
                "title": sanitize_video_title(str(h.get("title") or "Melhor Momento").strip()),
                "reason": str(h.get("reason") or "").strip(),
            }
        )

    norm_highlights.sort(key=lambda x: x["start"])
    normalized["highlights"] = norm_highlights

    raw_mapping = data.get("speaker_mapping")
    normalized["speaker_mapping"] = raw_mapping if isinstance(raw_mapping, dict) else {}

    normalized["youtube_tags_csv"] = build_youtube_tags_csv(normalized)
    normalized["youtube_description"] = build_youtube_description(normalized)
    return {k: normalized[k] for k in ALLOWED_AI_KEYS if k in normalized}


DESCRIPTION_PROFILES_SETTING_KEY = "youtube_description_profiles"
DEFAULT_DESCRIPTION_PROFILE_ID = "padrao-banido-studio"
DEFAULT_DESCRIPTION_PROFILE_NAME = "Padrão Banido Studio"
MAX_DESCRIPTION_PROFILES = 20
MAX_DESCRIPTION_TEMPLATE_CHARS = 4000

DESCRIPTION_PLACEHOLDERS: tuple[str, ...] = (
    "resumo",
    "integrantes",
    "jogos",
    "capitulos",
    "assuntos",
    "melhores_momentos",
    "ficha_tecnica",
    "tags",
)
_DESCRIPTION_PLACEHOLDER_SET = frozenset(DESCRIPTION_PLACEHOLDERS)
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")

DESCRIPTION_PLACEHOLDER_META: tuple[dict[str, str], ...] = (
    {"key": "resumo", "token": "{{resumo}}", "label": "Resumo", "description": "Resumo da sessão gerado pela IA"},
    {
        "key": "integrantes",
        "token": "{{integrantes}}",
        "label": "Integrantes",
        "description": "Lista de participantes identificados",
    },
    {"key": "jogos", "token": "{{jogos}}", "label": "Jogos", "description": "Jogo principal e outros jogos da sessão"},
    {"key": "capitulos", "token": "{{capitulos}}", "label": "Capítulos", "description": "Capítulos com horários"},
    {"key": "assuntos", "token": "{{assuntos}}", "label": "Assuntos", "description": "Bloco de assuntos da call"},
    {
        "key": "melhores_momentos",
        "token": "{{melhores_momentos}}",
        "label": "Melhores momentos",
        "description": "Destaques com horários e nota",
    },
    {
        "key": "ficha_tecnica",
        "token": "{{ficha_tecnica}}",
        "label": "Ficha técnica",
        "description": "PC, OBS Studio e pipeline de IA",
    },
    {"key": "tags", "token": "{{tags}}", "label": "Tags", "description": "Bloco de tags para o YouTube"},
)

DEFAULT_DESCRIPTION_TEMPLATE_BODY = """🎮 {{resumo}}

👥 INTEGRANTES:
{{integrantes}}

🕹️ JOGOS DESTA SESSÃO:
{{jogos}}

⏱️ CAPÍTULOS E ASSUNTOS:
{{capitulos}}

{{assuntos}}

🏆 MELHORES MOMENTOS (HIGHLIGHTS DA SESSÃO):
{{melhores_momentos}}

{{ficha_tecnica}}

⚠️ AVISO: Todo o conteúdo deste vídeo consiste em brincadeiras, ironias e humor interno entre amigos no Discord, sem refletir opiniões reais ou literais dos participantes.

{{tags}}"""


def find_unknown_description_placeholders(template_body: str) -> list[str]:
    """Retorna marcadores `{{...}}` desconhecidos encontrados no modelo, sem duplicatas."""
    unknown: list[str] = []
    seen: set[str] = set()
    for match in _PLACEHOLDER_RE.finditer(str(template_body or "")):
        key = match.group(1).strip().lower()
        if key not in _DESCRIPTION_PLACEHOLDER_SET:
            token = f"{{{{{match.group(1).strip()}}}}}"
            if token not in seen:
                seen.add(token)
                unknown.append(token)
    return unknown


def render_description_template(template_body: str, blocks: dict[str, str]) -> str:
    """Substitui marcadores conhecidos via regex controlada e limpa linhas em branco extras."""
    raw = str(template_body or "").replace("\r\n", "\n").replace("\r", "\n")

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1).strip().lower()
        if key in _DESCRIPTION_PLACEHOLDER_SET:
            return str(blocks.get(key) or "")
        return ""

    rendered = _PLACEHOLDER_RE.sub(_replace, raw)
    lines = [line.rstrip() for line in rendered.split("\n")]
    cleaned = "\n".join(lines)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    return cleaned


def _build_technical_specs_block() -> str:
    return f"""⚙️ FICHA TÉCNICA E CONFIGURAÇÕES DE GRAVAÇÃO / IA
🖥️ Especificações do PC:
• Processador (CPU): {PC_SPECS["cpu"]}
• Placa de Vídeo (GPU): {PC_SPECS["gpu"]}
• Memória RAM: {PC_SPECS["ram"]}
• Sistema Operacional: {PC_SPECS["os"]}

🎥 Configurações de Gravação (OBS Studio - Alta Fidelidade):
• Resolução e Taxa de Quadros: {OBS_SPECS["resolution"]}
• Encoder de Vídeo: {OBS_SPECS["encoder"]}
• Controle de Taxa de Bits: {OBS_SPECS["rate_control"]}
• Preset & Multipass: {OBS_SPECS["preset"]}
• Espaço de Cor: {OBS_SPECS["color_format"]}
• Áudio Multi-Track: {OBS_SPECS["audio"]}

🤖 Pipeline Automatizado de Transcrição, Catalogação e Cortes (Banido Studio AI):
• Transcrição de Áudio (Speech-to-Text): {AI_SPECS["whisper"]}
• Separação de Vozes e Diarização: {AI_SPECS["diarization"]}
• Edição e Cortes: {AI_SPECS["cutting"]}"""


def build_sample_description_blocks() -> dict[str, str]:
    """Retorna blocos de exemplo realistas para pré-visualização instantânea na interface."""
    return {
        "resumo": (
            "Hoje fomos investigar o corredor mais amaldiçoado do mapa e quase deu tudo errado "
            "logo nos primeiros minutos. Confira os melhores momentos da partida e o clutch inesperado no round final!"
        ),
        "integrantes": f"{HOST_SPEAKER_NAME}, Lucas, Rafael",
        "jogos": "• Jogo Principal: Phasmophobia\n• Outros Jogos na Sessão: Lethal Company",
        "capitulos": ("00:00:00 - Introdução\n00:03:45 - Primeiro susto no corredor\n00:08:12 - Clutch no round final"),
        "assuntos": "💬 ASSUNTOS DA CALL:\n• 00:03:45 - Estratégia para escapar do fantasma",
        "melhores_momentos": "• 00:08:12 a 00:09:05 - Clutch no round final (Hype: 96/100)",
        "ficha_tecnica": _build_technical_specs_block(),
        "tags": "🏷️ TAGS:\nPhasmophobia, Grupo Banido, Discord, Gameplay, Melhores Momentos",
    }


def _resolve_default_template_body() -> str:
    """Lê o corpo do modelo padrão salvo em settings, com fallback seguro para o padrão embutido."""
    try:
        from app.description_templates import get_default_description_template_body

        body = get_default_description_template_body()
        if isinstance(body, str) and body.strip():
            return body
    except Exception:
        pass
    return DEFAULT_DESCRIPTION_TEMPLATE_BODY


def build_youtube_description(
    ai_data: dict[str, Any],
    max_chars: int = YT_MAX_DESC_CHARS,
    template_body: str | None = None,
) -> str:
    summary = str(ai_data.get("session_summary") or "").strip()
    main_game = str(ai_data.get("main_game") or "Videogame").strip()
    raw_other_games = ai_data.get("other_games") or []
    other_games = [
        str(g).strip() for g in raw_other_games if str(g or "").strip() and str(g).strip().lower() != main_game.lower()
    ]

    participants = extract_video_participants(ai_data)
    if len(participants) <= 1:
        participants_text = f"{HOST_SPEAKER_NAME} e Amigos"
    else:
        participants_text = ", ".join(participants)

    raw_chapters = ai_data.get("chapters")
    has_raw_chapters = isinstance(raw_chapters, list) and len(raw_chapters) > 0
    norm_chaps = normalize_youtube_chapters(raw_chapters or [])
    chapters_lines = [f"{c['timestamp']} - {c['title']}" for c in norm_chaps]

    topics_lines = []
    for t in ai_data.get("topics") or []:
        if isinstance(t, dict) and t.get("topic"):
            ts_prefix = f"{t['timestamp']} - " if t.get("timestamp") else ""
            topics_lines.append(f"• {ts_prefix}{t['topic']}")

    highlights_lines = []
    for h in ai_data.get("highlights") or []:
        if isinstance(h, dict):
            st = h.get("start_time") or format_seconds_to_hhmmss(float(h.get("start") or 0), mode="round")
            et = h.get("end_time") or format_seconds_to_hhmmss(float(h.get("end") or 0), mode="round")
            score = h.get("score", 90)
            title = h.get("title", "Melhor Momento")
            highlights_lines.append(f"• {st} a {et} - {title} (Hype: {score}/100)")

    tags_csv = build_youtube_tags_csv(ai_data)
    ai_data["youtube_tags_csv"] = tags_csv
    other_games_line = f"\n• Outros Jogos na Sessão: {', '.join(other_games)}" if other_games else ""
    games_block = f"• Jogo Principal: {main_game}{other_games_line}"
    tech_specs_block = _build_technical_specs_block()

    active_template = _resolve_default_template_body() if template_body is None else str(template_body)
    is_builtin_default = active_template.strip() == DEFAULT_DESCRIPTION_TEMPLATE_BODY.strip()

    def _assemble(ch_list: list[str], tp_list: list[str], hl_list: list[str]) -> str:
        if ch_list:
            chapters_text = "\n".join(ch_list)
        elif is_builtin_default or has_raw_chapters:
            chapters_text = "00:00:00 - Início da Sessão"
        else:
            chapters_text = ""
        topics_block = ("💬 ASSUNTOS DA CALL:\n" + "\n".join(tp_list)) if tp_list else ""
        if hl_list:
            highlights_text = "\n".join(hl_list)
        elif is_builtin_default:
            highlights_text = "Confira os melhores momentos no vídeo!"
        else:
            highlights_text = ""
        tags_block = f"🏷️ TAGS:\n{tags_csv}" if tags_csv else ""

        blocks = {
            "resumo": summary,
            "integrantes": participants_text,
            "jogos": games_block,
            "capitulos": chapters_text,
            "assuntos": topics_block,
            "melhores_momentos": highlights_text,
            "ficha_tecnica": tech_specs_block,
            "tags": tags_block,
        }
        return render_description_template(active_template, blocks)

    ch_curr = list(chapters_lines) if (has_raw_chapters or is_builtin_default) else []
    tp_curr = list(topics_lines)
    hl_curr = list(highlights_lines)

    desc = _assemble(ch_curr, tp_curr, hl_curr)

    # Garantir que respeita o limite de 5000 caracteres do YouTube sem cortar o rodapé/ficha técnica
    while len(desc) > max_chars and len(tp_curr) > 4:
        tp_curr.pop()
        desc = _assemble(ch_curr, tp_curr, hl_curr)

    while len(desc) > max_chars and len(hl_curr) > 5:
        hl_curr.pop()
        desc = _assemble(ch_curr, tp_curr, hl_curr)

    while len(desc) > max_chars and len(ch_curr) > 10:
        # Reduz capítulos mantendo espaçamento uniforme (sempre preservando o primeiro 00:00:00 e o último)
        step = 2
        reduced = [ch_curr[0]] + ch_curr[1:-1:step] + [ch_curr[-1]]
        if len(reduced) >= len(ch_curr):
            ch_curr.pop(-2)
        else:
            ch_curr = reduced
        desc = _assemble(ch_curr, tp_curr, hl_curr)

    while len(desc) > max_chars and tp_curr:
        tp_curr.pop()
        desc = _assemble(ch_curr, tp_curr, hl_curr)

    while len(desc) > max_chars and hl_curr:
        hl_curr.pop()
        desc = _assemble(ch_curr, tp_curr, hl_curr)

    while len(desc) > max_chars and len(ch_curr) > 1:
        if len(ch_curr) > 2:
            ch_curr.pop(-2)
        else:
            ch_curr.pop()
        desc = _assemble(ch_curr, tp_curr, hl_curr)

    if len(desc) > max_chars:
        desc = desc[: max_chars - 3].rstrip() + "..."

    return desc
