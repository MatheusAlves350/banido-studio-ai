"""Seletor nativo de pastas do Windows via COM (IFileOpenDialog) usando apenas ctypes.

Executado em subprocesso Python isolado (``python -m app.win_folder_picker``) para evitar
compilação dinâmica de C# via PowerShell/csc.exe e proteger o servidor FastAPI contra
extensões de shell de terceiros.
"""

import ctypes
import os
import sys
from typing import Any


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


# {DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}
CLSID_FILE_OPEN_DIALOG = GUID(
    0xDC1C5A9C,
    0xE88A,
    0x4DDE,
    (ctypes.c_ubyte * 8)(0xA5, 0xA1, 0x60, 0xF8, 0x2A, 0x20, 0xAE, 0xF7),
)

# {D57C7288-D4AD-4768-BE02-9D969532D960}
IID_IFILE_OPEN_DIALOG = GUID(
    0xD57C7288,
    0xD4AD,
    0x4768,
    (ctypes.c_ubyte * 8)(0xBE, 0x02, 0x9D, 0x96, 0x95, 0x32, 0xD9, 0x60),
)

COINIT_APARTMENTTHREADED = 0x2
COINIT_DISABLE_OLE1DDE = 0x4
CLSCTX_INPROC_SERVER = 0x1

FOS_PICKFOLDERS = 0x20
FOS_FORCEFILESYSTEM = 0x40
SIGDN_FILESYSPATH = 0x80058000

HRESULT_ERROR_CANCELLED = 0x800704C7
HRESULT_RPC_E_CHANGED_MODE = 0x80010106

WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_POPUP = 0x80000000
LWA_ALPHA = 0x00000002
SW_SHOW = 5
HWND_TOPMOST = -1
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040
SM_CXSCREEN = 0
SM_CYSCREEN = 1

# Índices da vtable de IFileOpenDialog (IUnknown -> IModalWindow -> IFileDialog -> IFileOpenDialog)
_VT_RELEASE = 2
_VT_DIALOG_SHOW = 3
_VT_DIALOG_SET_OPTIONS = 9
_VT_DIALOG_GET_OPTIONS = 10
_VT_DIALOG_SET_TITLE = 17
_VT_DIALOG_GET_RESULT = 20

# Índices da vtable de IShellItem (IUnknown -> IShellItem)
_VT_SHELL_ITEM_GET_DISPLAY_NAME = 5


def _load_win_dll(name: str) -> Any | None:
    """Carrega uma DLL do Windows sem usar atributos ausentes no Linux."""
    if os.name != "nt":
        return None
    win_dll = getattr(ctypes, "WinDLL", None)
    if win_dll is not None:
        return win_dll(name)
    windll = getattr(ctypes, "windll", None)
    if windll is None:
        return None
    return getattr(windll, name, None)


def _configure_ole32(ole32: Any) -> None:
    try:
        ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        ole32.CoInitializeEx.restype = ctypes.c_int32

        ole32.CoUninitialize.argtypes = []
        ole32.CoUninitialize.restype = None

        ole32.CoCreateInstance.argtypes = [
            ctypes.POINTER(GUID),
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        ole32.CoCreateInstance.restype = ctypes.c_int32

        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
    except Exception:
        pass


def _configure_user32(user32: Any) -> None:
    try:
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int

        user32.CreateWindowExW.argtypes = [
            ctypes.c_uint32,
            ctypes.c_wchar_p,
            ctypes.c_wchar_p,
            ctypes.c_uint32,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        user32.CreateWindowExW.restype = ctypes.c_void_p

        user32.SetLayeredWindowAttributes.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_ubyte,
            ctypes.c_uint32,
        ]
        user32.SetLayeredWindowAttributes.restype = ctypes.c_int

        user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user32.ShowWindow.restype = ctypes.c_int

        user32.SetWindowPos.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint32,
        ]
        user32.SetWindowPos.restype = ctypes.c_int

        user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        user32.SetForegroundWindow.restype = ctypes.c_int

        user32.DestroyWindow.argtypes = [ctypes.c_void_p]
        user32.DestroyWindow.restype = ctypes.c_int
    except Exception:
        pass


def _get_ole32() -> Any | None:
    ole32 = _load_win_dll("ole32")
    if ole32 is not None:
        _configure_ole32(ole32)
    return ole32


def _get_user32() -> Any | None:
    user32 = _load_win_dll("user32")
    if user32 is not None:
        _configure_user32(user32)
    return user32


def _create_topmost_owner(user32: Any | None) -> int | None:
    """Cria uma janela proprietária invisível TopMost para trazer o diálogo ao primeiro plano."""
    if user32 is None:
        return None
    try:
        cx = int(user32.GetSystemMetrics(SM_CXSCREEN) or 0)
        cy = int(user32.GetSystemMetrics(SM_CYSCREEN) or 0)
        x = max(0, cx // 2)
        y = max(0, cy // 2)
        hwnd = user32.CreateWindowExW(
            WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_LAYERED,
            "STATIC",
            "",
            WS_POPUP,
            x,
            y,
            1,
            1,
            None,
            None,
            None,
            None,
        )
        if not hwnd:
            return None
        user32.SetLayeredWindowAttributes(hwnd, 0, 0, LWA_ALPHA)
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.SetWindowPos(
            hwnd,
            ctypes.c_void_p(HWND_TOPMOST),
            0,
            0,
            0,
            0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW,
        )
        user32.SetForegroundWindow(hwnd)
        return int(hwnd)
    except Exception:
        return None


def _destroy_owner(user32: Any | None, hwnd: int | None) -> None:
    if user32 is None or not hwnd:
        return
    try:
        user32.DestroyWindow(ctypes.c_void_p(hwnd))
    except Exception:
        pass


def _vtable_call(com_ptr: ctypes.c_void_p, index: int, restype: Any, argtypes: list[Any], *args: Any) -> Any:
    """Invoca um método de interface COM pelo índice na vtable."""
    vtable = ctypes.cast(com_ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn_addr = vtable[index]
    if not fn_addr:
        raise RuntimeError(f"Método COM inválido no índice {index} da vtable.")
    fn_factory = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
    fn = fn_factory(restype, ctypes.c_void_p, *argtypes)(fn_addr)
    return fn(com_ptr, *args)


def _hr_failed(hr: int) -> bool:
    return (hr & 0x80000000) != 0


def _check_hr(hr: int, step: str) -> None:
    if _hr_failed(hr):
        raise RuntimeError(f"Falha COM em {step} (HRESULT 0x{hr & 0xFFFFFFFF:08X}).")


def _release_com(ptr: ctypes.c_void_p) -> None:
    if ptr.value:
        try:
            _vtable_call(ptr, _VT_RELEASE, ctypes.c_uint32, [])
        except Exception:
            pass


def pick_folder(title: str = "Escolha a pasta") -> str:
    """Abre o diálogo nativo IFileOpenDialog em modo pasta. Retorna vazio ao cancelar."""
    if os.name != "nt":
        return ""

    ole32 = _get_ole32()
    if ole32 is None:
        raise RuntimeError("Não foi possível carregar ole32.dll para abrir o seletor de pastas.")
    user32 = _get_user32()

    co_hr = int(ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE))
    should_uninit = not _hr_failed(co_hr)
    if _hr_failed(co_hr) and (co_hr & 0xFFFFFFFF) != HRESULT_RPC_E_CHANGED_MODE:
        _check_hr(co_hr, "CoInitializeEx")

    owner_hwnd: int | None = None
    dialog_ptr = ctypes.c_void_p()
    shell_item = ctypes.c_void_p()
    try:
        hr = int(
            ole32.CoCreateInstance(
                ctypes.byref(CLSID_FILE_OPEN_DIALOG),
                None,
                CLSCTX_INPROC_SERVER,
                ctypes.byref(IID_IFILE_OPEN_DIALOG),
                ctypes.byref(dialog_ptr),
            )
        )
        _check_hr(hr, "CoCreateInstance")
        if not dialog_ptr.value:
            raise RuntimeError("IFileOpenDialog retornou ponteiro nulo.")

        options = ctypes.c_uint32(0)
        hr = int(
            _vtable_call(
                dialog_ptr,
                _VT_DIALOG_GET_OPTIONS,
                ctypes.c_int32,
                [ctypes.POINTER(ctypes.c_uint32)],
                ctypes.byref(options),
            )
        )
        _check_hr(hr, "IFileOpenDialog::GetOptions")

        hr = int(
            _vtable_call(
                dialog_ptr,
                _VT_DIALOG_SET_OPTIONS,
                ctypes.c_int32,
                [ctypes.c_uint32],
                options.value | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM,
            )
        )
        _check_hr(hr, "IFileOpenDialog::SetOptions")

        if title:
            hr = int(
                _vtable_call(
                    dialog_ptr,
                    _VT_DIALOG_SET_TITLE,
                    ctypes.c_int32,
                    [ctypes.c_wchar_p],
                    title,
                )
            )
            _check_hr(hr, "IFileOpenDialog::SetTitle")

        owner_hwnd = _create_topmost_owner(user32)
        owner_arg = ctypes.c_void_p(owner_hwnd) if owner_hwnd else None
        hr = int(
            _vtable_call(
                dialog_ptr,
                _VT_DIALOG_SHOW,
                ctypes.c_int32,
                [ctypes.c_void_p],
                owner_arg,
            )
        )
        if (hr & 0xFFFFFFFF) == HRESULT_ERROR_CANCELLED:
            return ""
        _check_hr(hr, "IFileOpenDialog::Show")

        hr = int(
            _vtable_call(
                dialog_ptr,
                _VT_DIALOG_GET_RESULT,
                ctypes.c_int32,
                [ctypes.POINTER(ctypes.c_void_p)],
                ctypes.byref(shell_item),
            )
        )
        _check_hr(hr, "IFileOpenDialog::GetResult")
        if not shell_item.value:
            return ""

        raw_path = ctypes.c_void_p()
        hr = int(
            _vtable_call(
                shell_item,
                _VT_SHELL_ITEM_GET_DISPLAY_NAME,
                ctypes.c_int32,
                [ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)],
                SIGDN_FILESYSPATH,
                ctypes.byref(raw_path),
            )
        )
        _check_hr(hr, "IShellItem::GetDisplayName")
        if not raw_path.value:
            return ""
        try:
            return ctypes.wstring_at(raw_path.value)
        finally:
            ole32.CoTaskMemFree(raw_path)
    finally:
        _release_com(shell_item)
        _release_com(dialog_ptr)
        _destroy_owner(user32, owner_hwnd)
        if should_uninit:
            try:
                ole32.CoUninitialize()
            except Exception:
                pass


def main() -> int:
    """Ponto de entrada do subprocesso isolado: grava o caminho escolhido em BANIDO_DIALOG_OUT."""
    title = os.environ.get("BANIDO_DIALOG_TITLE") or "Escolha a pasta"
    out_path = os.environ.get("BANIDO_DIALOG_OUT") or ""
    try:
        chosen = pick_folder(title)
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if chosen and out_path:
        with open(out_path, "w", encoding="utf-8", newline="") as fh:
            fh.write(chosen)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
