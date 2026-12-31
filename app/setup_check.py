"""
Diagnóstico de "Primeiros passos": verifica, em linguagem simples, se tudo o que o
Banido Studio precisa está instalado e configurado, e explica como resolver cada item.

Não importa PyTorch nem Whisper (resposta rápida, < 1 s na maioria das máquinas).
"""

import shutil
from pathlib import Path
from typing import Any

from app import windows_probe
from app.config import (
    OBS_RECORDINGS_DIR,
    TEMP_DIR,
    MODELS_DIR,
    VOICE_BANK_DIR,
    PC_SPECS,
    WHISPER_MODEL_SIZE,
    SUPPORTED_VIDEO_EXTENSIONS,
    iter_supported_video_files,
)

OK, WARN, ERROR = "ok", "warn", "error"


INSTALLER_RELEASES_URL = "https://github.com/MatheusAlves350/banido-studio-ai/releases/latest"


def _item(
    key: str,
    status: str,
    title: str,
    detail: str,
    fix: str = "",
    action: str = "",
    action_label: str = "",
    action_url: str = "",
    technical: str = "",
) -> dict[str, str]:
    item = {"key": key, "status": status, "title": title, "detail": detail, "fix": fix, "action": action}
    if action_label:
        item["action_label"] = action_label
    if action_url:
        item["action_url"] = action_url
    if technical:
        item["technical"] = technical
    return item


def _install_hint(winget_id: str) -> str:
    return f"Abra o PowerShell e rode: winget install {winget_id} — depois feche e abra o Banido Studio de novo."


def _check_ffmpeg() -> dict[str, str]:
    missing = [b for b in ("ffmpeg", "ffprobe") if not shutil.which(b)]
    if missing:
        return _item(
            "ffmpeg",
            ERROR,
            "Componente de vídeo não encontrado (FFmpeg)",
            "Sem esse componente, o programa não consegue ler o áudio nem exportar cortes.",
            "Reinstale o Banido Studio pelo instalador oficial para incluir tudo automaticamente.",
            action="open-installer",
            action_label="Baixar instalador oficial",
            action_url=INSTALLER_RELEASES_URL,
            technical=_install_hint("Gyan.FFmpeg"),
        )
    return _item(
        "ffmpeg", OK, "Componente de vídeo instalado (FFmpeg)", "Leitura de áudio e cortes de vídeo funcionando."
    )


def _check_mkvpropedit() -> dict[str, str]:
    try:
        from app.lossless_media import find_mkvpropedit

        found = find_mkvpropedit()
    except Exception:
        found = shutil.which("mkvpropedit")
    if not found:
        return _item(
            "mkvtoolnix",
            WARN,
            "MKVToolNix não instalado (opcional)",
            "Gravar capítulos no arquivo continua funcionando, só que mais devagar (o arquivo é copiado inteiro).",
            "Para gravar capítulos em segundos, reinstale pelo instalador oficial do Banido Studio.",
            action="open-installer",
            action_label="Baixar instalador oficial",
            action_url=INSTALLER_RELEASES_URL,
            technical=_install_hint("MoritzBunkus.MKVToolNix"),
        )
    return _item("mkvtoolnix", OK, "MKVToolNix instalado", "Capítulos são gravados no arquivo em menos de 1 segundo.")


def _check_gpu() -> dict[str, str]:
    probe = windows_probe.probe_gpu_readiness()
    probe_status = str(probe.get("probe_status") or "")
    if probe_status == "timeout":
        base_detail = "O driver da placa NVIDIA demorou para responder (comum quando a placa está em economia de energia no notebook)."
        issue = str(probe.get("issue") or "").strip()
        detail = f"{base_detail} Além disso: {issue}" if issue else base_detail
        probe_fix = str(probe.get("fix") or "").strip()
        if probe_fix:
            return _item(
                "gpu",
                WARN,
                "Driver da placa NVIDIA demorou para responder",
                detail,
                f"Aguarde alguns segundos e verifique novamente. {probe_fix}",
                action="open-installer",
                action_label="Baixar instalador oficial",
                action_url=INSTALLER_RELEASES_URL,
            )
        return _item(
            "gpu",
            WARN,
            "Driver da placa NVIDIA demorou para responder",
            detail,
            "Aguarde alguns segundos e rode a verificação novamente. Se continuar assim, reinicie o computador ou atualize o driver NVIDIA.",
        )
    if not probe.get("has_nvidia"):
        return _item(
            "gpu",
            WARN,
            "Sem placa de vídeo NVIDIA",
            "A transcrição vai rodar no processador, o que leva mais tempo.",
            "Se o computador tem placa NVIDIA, atualize o driver. Sem placa NVIDIA, escolha um modelo mais leve nas configurações para ganhar velocidade.",
            action="open-env-settings",
            action_label="Ajustar modelo nas configurações",
        )
    gpu_label = str(probe.get("gpu_label") or PC_SPECS.get("gpu") or "").strip()
    if not probe.get("cuda_ready"):
        issue = str(probe.get("issue") or "Os recursos de aceleração da placa de vídeo precisam de reparo.")
        fix = str(
            probe.get("fix")
            or "Reinstale o Banido Studio pelo instalador oficial para reparar a aceleração da placa de vídeo."
        )
        detail = f"{gpu_label}. {issue}" if gpu_label else issue
        return _item(
            "gpu",
            WARN,
            "Placa NVIDIA detectada, mas precisa de reparo",
            detail,
            fix,
            action="open-installer",
            action_label="Baixar instalador oficial",
            action_url=INSTALLER_RELEASES_URL,
        )
    return _item(
        "gpu",
        OK,
        "Placa de vídeo NVIDIA detectada",
        f"{gpu_label}. A transcrição vai usar a placa de vídeo (bem mais rápido).",
    )


def _check_whisper_model() -> dict[str, str]:
    model_dir = MODELS_DIR / "whisper"
    has_files = model_dir.exists() and any(p.is_file() and p.stat().st_size > 1_000_000 for p in model_dir.rglob("*"))
    if has_files:
        return _item(
            "whisper", OK, "Modelo de transcrição baixado", f"Whisper {WHISPER_MODEL_SIZE} já está no computador."
        )
    return _item(
        "whisper",
        WARN,
        "Modelo de transcrição ainda não baixado",
        f"No primeiro processamento o Whisper {WHISPER_MODEL_SIZE} (cerca de 3 GB) será baixado automaticamente.",
        "Nada a fazer: só garanta internet e espaço livre na primeira vez.",
    )


def _check_ai_key() -> dict[str, str]:
    from app.database import get_setting

    has_google = bool(get_setting("google_api_key", ""))
    has_nvidia = bool(get_setting("nvidia_api_key", ""))
    if has_google or has_nvidia:
        which = " e ".join(n for n, ok in (("Google Gemini", has_google), ("NVIDIA", has_nvidia)) if ok)
        return _item(
            "ai_key",
            OK,
            "Chave de IA configurada",
            f"{which} pronto para criar títulos, capítulos e melhores momentos.",
        )
    return _item(
        "ai_key",
        WARN,
        "Nenhuma chave de IA configurada",
        "A legenda é gerada mesmo assim, mas títulos, capítulos e melhores momentos precisam de uma IA.",
        "Crie uma chave gratuita em aistudio.google.com e cole em Configurações. Ou use a opção Claude Web (copiar e colar).",
        action="open-settings",
        action_label="Abrir configurações",
    )


def _check_obs_folder() -> dict[str, str]:
    if not OBS_RECORDINGS_DIR.exists():
        return _item(
            "obs_folder",
            ERROR,
            "Pasta de gravações não encontrada",
            "A pasta configurada para as gravações ainda não existe neste computador.",
            "Escolha a pasta onde o OBS salva suas gravações nas configurações do programa.",
            action="open-env-settings",
            action_label="Escolher pasta das gravações",
            technical=f"Pasta configurada: {OBS_RECORDINGS_DIR}",
        )
    video_files = iter_supported_video_files(OBS_RECORDINGS_DIR)
    count = len(video_files)
    if count == 0:
        formats_label = ", ".join(ext.lstrip(".").upper() for ext in SUPPORTED_VIDEO_EXTENSIONS[:-1])
        last_format = SUPPORTED_VIDEO_EXTENSIONS[-1].lstrip(".").upper()
        return _item(
            "obs_folder",
            WARN,
            "Nenhuma gravação encontrada na pasta",
            f"Pasta usada: {OBS_RECORDINGS_DIR}",
            f"No OBS, em Configurações > Saída > Gravação, escolha {formats_label} ou {last_format} e esta pasta (inclusive subpastas). Ou copie seus arquivos para ela.",
            action="open-setup-folder",
            action_label="Escolher pasta",
        )
    plural = "gravação encontrada" if count == 1 else "gravações encontradas"
    return _item("obs_folder", OK, f"{count} {plural}", f"Pasta: {OBS_RECORDINGS_DIR}")


def _free_gb(path: Path) -> float:
    try:
        return shutil.disk_usage(str(path)).free / (1024**3)
    except Exception:
        return -1.0


def _fmt_free_gb(val: float) -> str:
    return f"{val:.0f} GB" if val >= 0 else "não disponível"


def _check_disk() -> dict[str, str]:
    rec_free = _free_gb(OBS_RECORDINGS_DIR)
    tmp_free = _free_gb(TEMP_DIR)
    biggest = 0.0
    try:
        biggest = max((p.stat().st_size for p in iter_supported_video_files(OBS_RECORDINGS_DIR)), default=0) / (1024**3)
    except Exception:
        pass
    detail = f"Livre no disco das gravações: {_fmt_free_gb(rec_free)}. No disco temporário: {_fmt_free_gb(tmp_free)}."

    inaccessible: list[str] = []
    if rec_free < 0:
        inaccessible.append(f"pasta de gravações ({OBS_RECORDINGS_DIR})")
    if tmp_free < 0:
        inaccessible.append(f"pasta temporária ({TEMP_DIR})")
    if inaccessible:
        return _item(
            "disk",
            WARN,
            "Não foi possível medir o espaço em disco",
            f"{detail} Não foi possível acessar: {' e '.join(inaccessible)}.",
            "Verifique se as pastas configuradas existem e se os discos estão conectados, ou escolha outras pastas nas configurações.",
            action="open-env-settings",
            action_label="Escolher pastas nas configurações",
        )

    if biggest > 0 and rec_free < biggest + 2:
        return _item(
            "disk",
            WARN,
            "Pouco espaço para ajustar o áudio",
            detail + f" Ajustar o áudio da maior gravação ({biggest:.0f} GB) precisa de espaço igual ao tamanho dela.",
            "Libere espaço no disco das gravações. Transcrever e criar títulos continua funcionando.",
        )
    if tmp_free < 5:
        return _item(
            "disk",
            WARN,
            "Pouco espaço temporário",
            detail,
            "Libere espaço neste disco ou escolha outra pasta temporária nas configurações.",
            action="open-env-settings",
            action_label="Trocar pasta temporária",
        )
    return _item("disk", OK, "Espaço em disco suficiente", detail)


def _check_voice_bank() -> dict[str, str]:
    names: list[str] = []
    if VOICE_BANK_DIR.exists():
        names = [d.name for d in VOICE_BANK_DIR.iterdir() if d.is_dir()]
    if not names:
        return _item(
            "voices",
            WARN,
            "Banco de vozes vazio",
            "É normal no começo: o sistema ainda não conhece a voz dos seus amigos.",
            "Depois do primeiro vídeo, ouça cada voz na aba Vozes e confirme o nome. Ele aprende a partir daí.",
        )
    return _item("voices", OK, f"{len(names)} voz(es) conhecida(s)", ", ".join(sorted(names)[:8]))


CHECKS = [
    _check_ffmpeg,
    _check_obs_folder,
    _check_ai_key,
    _check_gpu,
    _check_whisper_model,
    _check_disk,
    _check_mkvpropedit,
    _check_voice_bank,
]


def run_setup_check() -> dict[str, Any]:
    items = []
    for fn in CHECKS:
        try:
            items.append(fn())
        except Exception as e:  # um item com problema não derruba o diagnóstico inteiro
            items.append(_item(fn.__name__.replace("_check_", ""), WARN, "Não foi possível verificar", str(e)))
    errors = sum(1 for i in items if i["status"] == ERROR)
    warns = sum(1 for i in items if i["status"] == WARN)
    return {
        "ready": errors == 0,
        "errors": errors,
        "warnings": warns,
        "items": items,
    }
