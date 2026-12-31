"""Texto enviado ao Whisper antes de transcrever: prompt inicial e palavras de destaque (hotwords).

O faster-whisper só usa o initial_prompt na primeira janela de ~30 s de cada áudio quando
condition_on_previous_text=False. As hotwords são reenviadas em todas as janelas, por isso
os nomes e os termos do grupo vão nelas.
"""

from app.config import HOST_SPEAKER_NAME
from app.transcription.glossary import load_glossary
from app.voice_bank import list_known_voice_names

# Limite seguro (~224 tokens do initial_prompt do Whisper ≈ 700 chars em PT-BR)
MAX_PROMPT_CHARS = 680
# As hotwords ocupam espaço em todas as janelas e listas longas atrapalham a transcrição.
MAX_HOTWORDS_CHARS = 400


def _game_name(manual_game: str) -> str:
    game = str(manual_game or "").strip()
    return "" if game.lower() in ("gameplay", "videogame") else game


def build_whisper_initial_prompt(manual_game: str = "", extra_context: str = "") -> str:
    """Frase de contexto com o jogo escolhido e o texto extra digitado pelo usuário."""
    parts = ["Conversa informal, engraçada e descontraída entre amigos jogando no Discord."]
    game_clean = _game_name(manual_game)
    if game_clean:
        parts.append(f"Jogo: {game_clean}.")

    ctx_clean = " ".join(str(extra_context or "").strip().split())
    if ctx_clean:
        parts.append(f"Contexto e termos: {ctx_clean[:260]}.")

    return " ".join(parts)[:MAX_PROMPT_CHARS]


def build_whisper_hotwords(manual_game: str = "", glossary_terms: list[str] | None = None) -> str:
    """
    Lista curta com os nomes do Banco de Vozes, o jogo e o glossário do grupo (A5), nessa ordem.
    Os termos que não cabem inteiros no limite ficam de fora.
    """
    try:
        known = list_known_voice_names(exclude_host=False)
    except Exception:
        known = []
    if glossary_terms is None:
        try:
            glossary_terms = load_glossary()
        except Exception:
            glossary_terms = []

    chosen: list[str] = []
    seen: set[str] = set()
    used = 0
    for item in [HOST_SPEAKER_NAME, *known, _game_name(manual_game), *glossary_terms]:
        term = str(item or "").strip()
        if not term or term.lower() in seen:
            continue
        cost = len(term) + (2 if chosen else 0)  # ", "
        if used + cost > MAX_HOTWORDS_CHARS:
            break
        seen.add(term.lower())
        chosen.append(term)
        used += cost
    return ", ".join(chosen)
