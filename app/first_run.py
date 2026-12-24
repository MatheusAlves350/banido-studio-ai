"""
Assistente de primeira configuração.

Na primeira abertura do painel, o usuário informa o essencial (pasta das gravações do OBS, nome do
apresentador e do canal, chave do Gemini) sem editar o arquivo .env à mão. Este módulo valida as
respostas e grava os valores no .env (preservando comentários e as demais linhas).
"""
import ntpath
import os
import re
import subprocess  # noqa: F401 - mantido para compatibilidade com monkeypatch em testes
import tempfile
import threading
from pathlib import Path

from app.win_subproc import run_silent

from app.config import PROJECT_ROOT
from app.win_fs import safe_replace_windows, safe_unlink_windows

ENV_PATH = PROJECT_ROOT / ".env"
SETUP_DONE_KEY = "setup_done"
MAX_NAME_LEN = 60
FOLDER_MISSING_ERROR_PREFIX = "A pasta informada não existe:"
_ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FORBIDDEN_ENV_CHARS = ("\r", "\n", "\x00")
_FOLDER_PICKER_LOCK = threading.Lock()


class FolderPickerBusyError(RuntimeError):
    """Levantado quando já existe uma janela de seleção de pasta aberta."""


def _has_forbidden_env_chars(text: str) -> bool:
    return any(ch in text for ch in _FORBIDDEN_ENV_CHARS)


def is_missing_folder_error(error: str) -> bool:
    return FOLDER_MISSING_ERROR_PREFIX in (error or "")


def clean_name(raw: str | None, default: str) -> str:
    """Nome curto e seguro para o .env: sem quebras de linha, aspas ou '#'."""
    text = re.sub(r"[\r\n\t\"'#]", " ", raw or "")
    text = re.sub(r"\s+", " ", text).strip()[:MAX_NAME_LEN].strip()
    return text or default


def validate_folder(raw: str | None, create_if_missing: bool = False) -> tuple[Path | None, str]:
    """Aceita só caminho completo. Só cria a pasta se create_if_missing=True. Devolve (pasta, mensagem de erro)."""
    if raw and _has_forbidden_env_chars(raw):
        return None, "O caminho da pasta não pode conter quebras de linha ou caracteres de controle."
    text = (raw or "").strip().strip('"').strip("'")
    if not text:
        return None, "Informe a pasta onde o OBS salva as gravações."
    path = Path(text).expanduser()
    if not path.is_absolute():
        return None, "Informe o caminho completo da pasta, por exemplo E:\\Videos\\OBS."
    try:
        exists = path.exists()
    except OSError as e:
        return None, f"Não consegui acessar essa pasta: {e}"
    if not exists:
        if not create_if_missing:
            return None, f"{FOLDER_MISSING_ERROR_PREFIX} {path}"
        try:
            path.mkdir(parents=True, exist_ok=True)
        except Exception as e:
            return None, f"Não consegui acessar ou criar essa pasta: {e}"
    if not path.is_dir():
        return None, "O caminho informado não é uma pasta."
    return path.resolve(), ""


def _format_value(value: str) -> str:
    if _has_forbidden_env_chars(value):
        raise ValueError("Valor do .env não pode conter quebras de linha ou caractere NUL.")
    normalized = value if value.startswith("\\\\") else value.replace("\\", "/")
    return '"' + normalized.replace('"', "") + '"'


def upsert_env(updates: dict[str, str], path: Path | None = None) -> None:
    """Atualiza (ou acrescenta) chaves no .env sem mexer em comentários e nas outras linhas."""
    pending: dict[str, str] = {}
    for key, value in updates.items():
        if not isinstance(key, str) or not _ENV_KEY_RE.fullmatch(key):
            raise ValueError(f"Chave do .env inválida: {key!r}")
        pending[key] = _format_value(value)

    env_path = path or ENV_PATH
    lines = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for line in lines:
        match = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=", line)
        line_key = match.group(1) if match else None
        if line_key in pending:
            out.append(f"{line_key}={pending.pop(line_key)}")
        else:
            out.append(line)
    for key, formatted_value in pending.items():
        out.append(f"{key}={formatted_value}")

    env_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".env.", suffix=".tmp", dir=str(env_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write("\n".join(out) + "\n")
        safe_replace_windows(tmp_name, env_path)
    except Exception:
        try:
            safe_unlink_windows(tmp_name, missing_ok=True)
        except OSError:
            pass
        raise


def _resolve_powershell_exe() -> str:
    system_root = (os.environ.get("SystemRoot") or os.environ.get("SYSTEMROOT") or r"C:\Windows").strip() or r"C:\Windows"
    return ntpath.join(system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def pick_folder_windows(title: str = "Escolha a pasta") -> str:
    """Abre a janela nativa moderna de pastas do Windows em primeiro plano. Vazio se cancelar."""
    if os.name != "nt":
        return ""
    if not _FOLDER_PICKER_LOCK.acquire(blocking=False):
        raise FolderPickerBusyError(
            "Já existe uma janela de seleção de pasta aberta. Feche ou conclua a janela atual."
        )
    out_path = ""
    try:
        fd, out_path = tempfile.mkstemp(prefix="banido_folder_picker_", suffix=".txt")
        os.close(fd)
        env = os.environ.copy()
        env["BANIDO_DIALOG_TITLE"] = str(title or "Escolha a pasta")
        env["BANIDO_DIALOG_OUT"] = out_path
        csharp_type = (
            "using System;\n"
            "using System.Runtime.InteropServices;\n"
            "public static class BanidoNativeFolderPicker {\n"
            "  private const uint FOS_PICKFOLDERS = 0x20;\n"
            "  private const uint FOS_FORCEFILESYSTEM = 0x40;\n"
            "  private const uint SIGDN_FILESYSPATH = 0x80058000;\n"
            "  private const int ERROR_CANCELLED = unchecked((int)0x800704C7);\n"
            "  [ComImport, Guid(\"DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7\")]\n"
            "  private class FileOpenDialogCom {}\n"
            "  [ComImport, Guid(\"D57C7288-D4AD-4768-BE02-9D969532D960\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
            "  private interface IFileOpenDialog {\n"
            "    [PreserveSig] int Show([In] IntPtr hwndOwner);\n"
            "    void SetFileTypes(uint cFileTypes, IntPtr rgFilterSpec);\n"
            "    void SetFileTypeIndex(uint iFileType);\n"
            "    void GetFileTypeIndex(out uint piFileType);\n"
            "    void Advise(IntPtr pfde, out uint pdwCookie);\n"
            "    void Unadvise(uint dwCookie);\n"
            "    void SetOptions(uint fos);\n"
            "    void GetOptions(out uint pfos);\n"
            "    void SetDefaultFolder(IShellItem psi);\n"
            "    void SetFolder(IShellItem psi);\n"
            "    void GetFolder(out IShellItem ppsi);\n"
            "    void GetCurrentSelection(out IShellItem ppsi);\n"
            "    void SetFileName([MarshalAs(UnmanagedType.LPWStr)] string pszName);\n"
            "    void GetFileName([MarshalAs(UnmanagedType.LPWStr)] out string pszName);\n"
            "    void SetTitle([MarshalAs(UnmanagedType.LPWStr)] string pszTitle);\n"
            "    void SetOkButtonLabel([MarshalAs(UnmanagedType.LPWStr)] string pszText);\n"
            "    void SetFileNameLabel([MarshalAs(UnmanagedType.LPWStr)] string pszLabel);\n"
            "    void GetResult(out IShellItem ppsi);\n"
            "    void AddPlace(IShellItem psi, int alignment);\n"
            "    void SetDefaultExtension([MarshalAs(UnmanagedType.LPWStr)] string pszDefaultExtension);\n"
            "    void Close(int hr);\n"
            "    void SetClientGuid(ref Guid guid);\n"
            "    void ClearClientData();\n"
            "    void SetFilter(IntPtr pFilter);\n"
            "    void GetResults(out IntPtr ppenum);\n"
            "    void GetSelectedItems(out IntPtr ppsai);\n"
            "  }\n"
            "  [ComImport, Guid(\"43826D1E-E718-42EE-BC55-A1E261C37BFE\"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]\n"
            "  private interface IShellItem {\n"
            "    void BindToHandler(IntPtr pbc, ref Guid bhid, ref Guid riid, out IntPtr ppv);\n"
            "    void GetParent(out IShellItem ppsi);\n"
            "    void GetDisplayName(uint sigdnName, [MarshalAs(UnmanagedType.LPWStr)] out string ppszName);\n"
            "    void GetAttributes(uint sfgaoMask, out uint psfgaoAttribs);\n"
            "    void Compare(IShellItem psi, uint hint, out int piOrder);\n"
            "  }\n"
            "  public static string Pick(IntPtr hwndOwner, string title) {\n"
            "    IFileOpenDialog dialog = (IFileOpenDialog)new FileOpenDialogCom();\n"
            "    IShellItem item = null;\n"
            "    try {\n"
            "      uint options;\n"
            "      dialog.GetOptions(out options);\n"
            "      dialog.SetOptions(options | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM);\n"
            "      if (!string.IsNullOrEmpty(title)) { dialog.SetTitle(title); }\n"
            "      int hr = dialog.Show(hwndOwner);\n"
            "      if (hr == ERROR_CANCELLED) { return string.Empty; }\n"
            "      if (hr != 0) { Marshal.ThrowExceptionForHR(hr); }\n"
            "      dialog.GetResult(out item);\n"
            "      string path;\n"
            "      item.GetDisplayName(SIGDN_FILESYSPATH, out path);\n"
            "      return path ?? string.Empty;\n"
            "    } finally {\n"
            "      if (item != null) { Marshal.ReleaseComObject(item); }\n"
            "      if (dialog != null) { Marshal.ReleaseComObject(dialog); }\n"
            "    }\n"
            "  }\n"
            "}\n"
        )
        script = (
            "$ErrorActionPreference = 'Stop';\n"
            "Add-Type -AssemblyName System.Windows.Forms;\n"
            "Add-Type -AssemblyName System.Drawing;\n"
            f"Add-Type -TypeDefinition '{csharp_type}';\n"
            "$owner = New-Object System.Windows.Forms.Form;\n"
            "$owner.TopMost = $true;\n"
            "$owner.ShowInTaskbar = $false;\n"
            "$owner.FormBorderStyle = [System.Windows.Forms.FormBorderStyle]::None;\n"
            "$owner.StartPosition = [System.Windows.Forms.FormStartPosition]::CenterScreen;\n"
            "$owner.Size = New-Object System.Drawing.Size(1, 1);\n"
            "$owner.Opacity = 0;\n"
            "try {\n"
            "  $owner.Show();\n"
            "  $owner.Activate();\n"
            "  $owner.BringToFront();\n"
            "  $chosen = [BanidoNativeFolderPicker]::Pick($owner.Handle, $env:BANIDO_DIALOG_TITLE);\n"
            "  if ($chosen) {\n"
            "    $utf8NoBom = New-Object System.Text.UTF8Encoding($false);\n"
            "    [System.IO.File]::WriteAllText($env:BANIDO_DIALOG_OUT, $chosen, $utf8NoBom);\n"
            "  }\n"
            "} finally {\n"
            "  $owner.Close();\n"
            "  $owner.Dispose();\n"
            "}\n"
        )
        res = run_silent(
            [_resolve_powershell_exe(), "-NoProfile", "-STA", "-Command", script],
            env=env,
            capture_output=True,
            timeout=600,
        )
        returncode = getattr(res, "returncode", 0)
        if returncode != 0:
            stderr = (getattr(res, "stderr", None) or b"").decode("utf-8", errors="replace").strip()
            raise RuntimeError(stderr or f"PowerShell retornou código {returncode}.")
        try:
            with open(out_path, encoding="utf-8-sig") as fh:
                return fh.read().strip()
        except FileNotFoundError:
            return ""
    finally:
        if out_path:
            try:
                os.unlink(out_path)
            except OSError:
                pass
        _FOLDER_PICKER_LOCK.release()
