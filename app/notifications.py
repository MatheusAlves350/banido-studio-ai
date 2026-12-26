"""
Avisos ao terminar um processamento (item E4 do roadmap).

Dois canais:
1. Notificação do Windows (balão), automática, sem configuração.
2. Mensagem em um canal do Discord por webhook, opcional. O link do webhook é segredo: fica no banco como as
   chaves de API, aparece mascarado e nunca vai para log nem para mensagem de erro.

Falha ao avisar nunca derruba o processamento: tudo aqui engole o erro e devolve False.
"""

import json
import os
import re
import subprocess
import threading
import urllib.request
from typing import Any

from app.database import get_job_by_id, get_setting
from app.friendly_errors import friendly_text
from app.win_subproc import resolve_powershell_exe, run_silent

WEBHOOK_SETTING = "discord_webhook_url"
_WEBHOOK_RE = re.compile(r"^https://(?:(?:canary|ptb)\.)?(?:discord|discordapp)\.com/api/webhooks/\d+/[\w-]+/?$")
_TOAST_TIMEOUT_SEC = 15

_TOAST_SCRIPT = (
    "$ErrorActionPreference = 'Stop'\n"
    "$rawTitle = [string]$env:BANIDO_TOAST_TITLE\n"
    "$rawText = [string]$env:BANIDO_TOAST_TEXT\n"
    "try {\n"
    "  [void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]\n"
    "  [void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime]\n"
    "  $title = [System.Security.SecurityElement]::Escape($rawTitle)\n"
    "  $text = [System.Security.SecurityElement]::Escape($rawText)\n"
    "  $xml = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
    "  $xml.LoadXml(\"<toast><visual><binding template='ToastGeneric'><text>$title</text><text>$text</text></binding></visual></toast>\")\n"
    "  $appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'\n"
    "  $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)\n"
    "  [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)\n"
    "} catch {\n"
    "  Add-Type -AssemblyName System.Windows.Forms\n"
    "  Add-Type -AssemblyName System.Drawing\n"
    "  $n = New-Object System.Windows.Forms.NotifyIcon\n"
    "  try {\n"
    "    $n.Icon = [System.Drawing.SystemIcons]::Information\n"
    "    $n.Visible = $true\n"
    "    $n.ShowBalloonTip(5000, $rawTitle, $rawText, [System.Windows.Forms.ToolTipIcon]::Info)\n"
    "    Start-Sleep -Seconds 5\n"
    "  } finally {\n"
    "    $n.Visible = $false\n"
    "    $n.Dispose()\n"
    "  }\n"
    "}\n"
)


def is_valid_webhook(url: str) -> bool:
    return bool(_WEBHOOK_RE.match((url or "").strip()))


def _fmt_duration(sec: Any) -> str:
    try:
        s = max(0, int(float(sec or 0)))
    except (TypeError, ValueError):
        return ""
    h, rest = divmod(s, 3600)
    m, sc = divmod(rest, 60)
    if h:
        return f"{h}h {m:02d}min"
    if m:
        return f"{m}min {sc:02d}s"
    return f"{sc}s"


def describe_job_end(job: dict[str, Any] | None) -> dict[str, str] | None:
    """Título e texto do aviso, em linguagem simples. None quando não há o que avisar (cancelado)."""
    if not job:
        return None
    status = job.get("status")
    nome = job.get("filename") or "gravação"
    tempo = _fmt_duration(job.get("elapsed_sec"))
    if status == "completed":
        texto = f"{nome} terminou" + (f" em {tempo}." if tempo else ".")
        return {"kind": "ok", "title": "Banido Studio: processamento concluído", "text": texto}
    if status == "error":
        motivo = friendly_text(job.get("error_detail") or job.get("last_step"))
        return {"kind": "error", "title": "Banido Studio: o processamento falhou", "text": f"{nome}. {motivo}"}
    return None


def _short_error_detail(raw: str | None, fallback: str) -> str:
    text = " ".join((raw or "").split()).strip()
    if not text:
        return fallback
    return text[:200]


def send_windows_toast_result(title: str, text: str) -> dict[str, str]:
    """Envia toast nativo WinRT no Windows e devolve status explícito e detalhe curto em caso de falha."""
    if os.name != "nt":
        return {"status": "unsupported", "error": ""}
    try:
        env = os.environ.copy()
        env["BANIDO_TOAST_TITLE"] = str(title or "")[:60]
        env["BANIDO_TOAST_TEXT"] = str(text or "")[:250]
        res = run_silent(
            [
                resolve_powershell_exe(),
                "-NoProfile",
                "-NonInteractive",
                "-WindowStyle",
                "Hidden",
                "-Command",
                _TOAST_SCRIPT,
            ],
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TOAST_TIMEOUT_SEC,
        )
    except subprocess.TimeoutExpired:
        return {"status": "error", "error": "O PowerShell demorou demais para exibir o aviso do Windows."}
    except FileNotFoundError:
        return {"status": "error", "error": "PowerShell do Windows não foi encontrado no sistema."}
    except Exception as exc:
        return {
            "status": "error",
            "error": _short_error_detail(str(exc), "Falha ao executar o PowerShell para exibir o aviso."),
        }

    returncode = getattr(res, "returncode", 0)
    if returncode == 0:
        return {"status": "sent", "error": ""}

    stderr = getattr(res, "stderr", "") or ""
    stdout = getattr(res, "stdout", "") or ""
    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")
    if isinstance(stdout, bytes):
        stdout = stdout.decode("utf-8", errors="replace")
    detail = _short_error_detail(
        stderr or stdout,
        f"O PowerShell retornou código {returncode} ao enviar o aviso.",
    )
    return {"status": "error", "error": detail}


def send_windows_toast(title: str, text: str) -> bool:
    return send_windows_toast_result(title, text)["status"] == "sent"


def send_discord(webhook_url: str, text: str) -> bool:
    if not is_valid_webhook(webhook_url):
        return False
    try:
        req = urllib.request.Request(
            webhook_url.strip(),
            data=json.dumps({"content": text[:1800]}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "BanidoStudio/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=10) as resp:
            return 200 <= resp.status < 300
    except Exception:
        # Nada de imprimir a exceção: ela pode trazer o link do webhook.
        return False


def notify(title: str, text: str) -> dict[str, bool]:
    """Envia pelos dois canais. Devolve o que funcionou."""
    result = {"windows": send_windows_toast(title, text), "discord": False}
    hook = get_setting(WEBHOOK_SETTING, "")
    if hook:
        result["discord"] = send_discord(hook, f"**{title}**\n{text}")
    return result


def notify_async(title: str, text: str) -> None:
    """Envia pelos canais configurados em segundo plano (thread daemon), sem bloquear o chamador."""

    def _run() -> None:
        try:
            notify(title, text)
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


def notify_job_end(job_id: int, wait: bool = False) -> None:
    """Avisa o resultado de um job. Com wait=False roda em segundo plano (uso no servidor)."""

    def _run():
        try:
            info = describe_job_end(get_job_by_id(job_id))
            if info:
                notify(info["title"], info["text"])
        except Exception:
            pass

    if wait:
        _run()
    else:
        threading.Thread(target=_run, daemon=True).start()
