import types

import pytest
from fastapi.testclient import TestClient

from app import first_run
from app.main import API_AUTH_TOKEN, app


def test_clean_name_remove_caracteres_perigosos():
    assert first_run.clean_name('  Meu "Canal"\n#x ', "Padrao") == "Meu Canal x"
    assert first_run.clean_name("   ", "Padrao") == "Padrao"
    assert first_run.clean_name(None, "Padrao") == "Padrao"
    assert len(first_run.clean_name("a" * 200, "x")) == first_run.MAX_NAME_LEN


def test_validate_folder_exige_caminho_completo(tmp_path):
    pasta, erro = first_run.validate_folder("C")
    assert pasta is None and "caminho completo" in erro
    pasta, erro = first_run.validate_folder("")
    assert pasta is None and erro


def test_validate_folder_bloqueia_criacao_silenciosa_e_cria_com_flag(tmp_path):
    alvo = tmp_path / "OBS" / "gravacoes"
    pasta, erro = first_run.validate_folder(f'"{alvo}"')
    assert pasta is None
    assert first_run.is_missing_folder_error(erro)
    assert not alvo.exists()

    pasta, erro = first_run.validate_folder(f'"{alvo}"', create_if_missing=True)
    assert erro == ""
    assert pasta == alvo.resolve()
    assert alvo.is_dir()


def test_upsert_env_preserva_comentarios_e_troca_valor(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        '# comentario\nBANIDO_HOST_NAME="Host"\nBANIDO_PORT=8765\n# BANIDO_OBS_DIR=\n',
        encoding="utf-8",
    )
    first_run.upsert_env({"BANIDO_HOST_NAME": "Matheus", "BANIDO_OBS_DIR": "E:\\Videos\\OBS"}, path=env)
    linhas = env.read_text(encoding="utf-8").splitlines()
    assert "# comentario" in linhas
    assert "BANIDO_PORT=8765" in linhas
    assert 'BANIDO_HOST_NAME="Matheus"' in linhas
    assert 'BANIDO_OBS_DIR="E:/Videos/OBS"' in linhas
    assert linhas.count('BANIDO_HOST_NAME="Matheus"') == 1


def test_upsert_env_cria_arquivo(tmp_path):
    env = tmp_path / "sub" / ".env"
    first_run.upsert_env({"BANIDO_GROUP_NAME": "Meu Canal"}, path=env)
    assert env.read_text(encoding="utf-8") == 'BANIDO_GROUP_NAME="Meu Canal"\n'


def test_upsert_env_nao_duplica_chave_com_export(tmp_path):
    env = tmp_path / ".env"
    env.write_text("export BANIDO_PORT=1\n", encoding="utf-8")
    first_run.upsert_env({"BANIDO_PORT": "2"}, path=env)
    assert env.read_text(encoding="utf-8").count("BANIDO_PORT") == 1


def test_upsert_env_utf8_bom_preserva_primeira_chave_sem_duplicar_e_grava_sem_bom(tmp_path):
    env = tmp_path / ".env"
    conteudo = 'BANIDO_OBS_DIR="E:/Antigo"\nBANIDO_PORT=8765\n'
    env.write_bytes(b"\xef\xbb\xbf" + conteudo.encode("utf-8"))

    first_run.upsert_env({"BANIDO_OBS_DIR": "E:\\Novo\\OBS"}, path=env)

    raw = env.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    linhas = raw.decode("utf-8").splitlines()
    assert linhas == ['BANIDO_OBS_DIR="E:/Novo/OBS"', "BANIDO_PORT=8765"]


def test_config_load_dotenv_utf8_bom_e_comentarios_inline(tmp_path, monkeypatch):
    from app import config

    env = tmp_path / ".env"
    conteudo = (
        "BANIDO_TEST_BOM_OBS=C:/Videos/OBS # pasta gravacoes\n"
        "BANIDO_TEST_BOM_PORT=8765 # porta local\n"
        "BANIDO_TEST_BOM_HOST=192.168.1.50   # ip lan\n"
        'BANIDO_TEST_BOM_QUOTED="Som & Voz #1" # comentario apos aspas\n'
    )
    env.write_bytes(b"\xef\xbb\xbf" + conteudo.encode("utf-8"))

    for key in (
        "BANIDO_TEST_BOM_OBS",
        "BANIDO_TEST_BOM_PORT",
        "BANIDO_TEST_BOM_HOST",
        "BANIDO_TEST_BOM_QUOTED",
    ):
        monkeypatch.delenv(key, raising=False)

    config._load_dotenv(env)

    assert config.os.environ["BANIDO_TEST_BOM_OBS"] == "C:/Videos/OBS"
    assert config.os.environ["BANIDO_TEST_BOM_PORT"] == "8765"
    assert config.os.environ["BANIDO_TEST_BOM_HOST"] == "192.168.1.50"
    assert config.os.environ["BANIDO_TEST_BOM_QUOTED"] == "Som & Voz #1"
    assert "\ufeffBANIDO_TEST_BOM_OBS" not in config.os.environ


@pytest.mark.parametrize(
    "suffix",
    [
        "dir_a\nBANIDO_INERT_MARKER=1\n#",
        "dir_b\rBANIDO_INERT_MARKER=1",
        "dir_c\r\nBANIDO_INERT_MARKER=1",
        "dir_d\x00extra",
    ],
)
def test_validate_folder_rejeita_quebras_de_linha_e_nul_sem_criar_pasta(tmp_path, suffix):
    pasta, erro = first_run.validate_folder(f"{tmp_path}/{suffix}")
    assert pasta is None
    assert erro
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("wrapper", ["\n{}", "{}\n", "\r{}", "{}\r\n"])
def test_validate_folder_rejeita_quebras_nas_bordas_antes_do_strip(tmp_path, wrapper):
    alvo = tmp_path / "pasta_borda"
    pasta, erro = first_run.validate_folder(wrapper.format(alvo))
    assert pasta is None
    assert erro
    assert not alvo.exists()


def test_validate_folder_aceita_espacos_e_aspas(tmp_path):
    alvo = tmp_path / "Minhas Gravacoes" / "OBS Studio"
    alvo.mkdir(parents=True)
    pasta, erro = first_run.validate_folder(f'  "{alvo}"  ')
    assert erro == ""
    assert pasta == alvo.resolve()
    assert alvo.is_dir()


def test_format_value_preserva_unc_e_normaliza_caminho_local(tmp_path):
    assert first_run._format_value(r"\\servidor\gravacoes\OBS") == r'"\\servidor\gravacoes\OBS"'
    assert first_run._format_value(r"E:\Videos\OBS") == '"E:/Videos/OBS"'

    env = tmp_path / ".env"
    first_run.upsert_env({"BANIDO_OBS_DIR": r"\\nas01\videos\OBS"}, path=env)
    assert env.read_text(encoding="utf-8") == 'BANIDO_OBS_DIR="\\\\nas01\\videos\\OBS"\n'


@pytest.mark.parametrize("valor", ["a\nb", "a\rb", "a\r\nb", "a\x00b", "\nval", "val\r"])
def test_format_value_rejeita_multilinha_e_nul(valor):
    with pytest.raises(ValueError):
        first_run._format_value(valor)


@pytest.mark.parametrize(
    "updates",
    [
        {"BANIDO_OBS_DIR": "/tmp/a\nBANIDO_INERT_MARKER=1"},
        {"BANIDO_OBS_DIR": "/tmp/a\rBANIDO_INERT_MARKER=1"},
        {"BANIDO_OBS_DIR": "/tmp/a\r\nBANIDO_INERT_MARKER=1"},
        {"BANIDO_OBS_DIR": "/tmp/a\x00b"},
        {"1INVALID": "valor"},
        {"CHAVE COM ESPACO": "valor"},
        {"CHAVE=INJ": "valor"},
        {"CHAVE\nINJ": "valor"},
        {"": "valor"},
    ],
)
def test_upsert_env_rejeita_valores_multilinha_e_chaves_invalidas(tmp_path, updates):
    env = tmp_path / ".env"
    original = 'BANIDO_HOST_NAME="Host"\n'
    env.write_text(original, encoding="utf-8")
    with pytest.raises(ValueError):
        first_run.upsert_env(updates, path=env)
    assert env.read_text(encoding="utf-8") == original


def test_api_setup_rejeita_pasta_multilinha_sem_gravar_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# inicio\nBANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env_file)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    for obs_dir in [
        f"{tmp_path}/obs_a\nBANIDO_INERT_MARKER=1\n#",
        f"{tmp_path}/obs_b\r\nBANIDO_INERT_MARKER=1",
        f"{tmp_path}/obs_c\x00extra",
    ]:
        resp = client.post("/api/setup", json={"obs_dir": obs_dir})
        assert resp.status_code == 400
        assert "BANIDO_INERT_MARKER=1" not in env_file.read_text(encoding="utf-8")

    assert [p.name for p in tmp_path.iterdir()] == [".env"]


def test_api_setup_bloqueia_criacao_silenciosa_e_aceita_com_confirmacao(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# inicio\nBANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env_file)
    alvo = tmp_path / "nova_pasta_obs"
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    resp = client.post("/api/setup", json={"obs_dir": str(alvo)})
    assert resp.status_code == 400
    body = resp.json()
    assert body["can_create_missing_folders"] is True
    assert body["missing_folders"] == [str(alvo)]
    assert not alvo.exists()

    resp_ok = client.post("/api/setup", json={"obs_dir": str(alvo), "create_missing_folders": True})
    assert resp_ok.status_code == 200
    assert resp_ok.json()["success"] is True
    assert alvo.is_dir()


def test_api_setup_pick_folder_retorna_409_quando_ocupado(monkeypatch):
    from app.routers import setup as rs

    # Troca só o "os" visto pelo router: mudar os.name global quebra o pathlib no Linux.
    monkeypatch.setattr(rs, "os", types.SimpleNamespace(name="nt"))
    monkeypatch.setattr(rs.security, "is_network_mode", lambda _host: False)

    def fake_busy(_title):
        raise first_run.FolderPickerBusyError("Já existe uma janela de seleção de pasta aberta.")

    monkeypatch.setattr(first_run, "pick_folder_windows", fake_busy)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    resp = client.post("/api/setup/pick-folder")
    assert resp.status_code == 409
    assert "já existe" in resp.json()["detail"].lower()


@pytest.mark.parametrize(
    "caminho_esperado",
    [
        r"E:\Vídeos\Gravações OBS",
        r"\\servidor\gravações\OBS Studio",
        r"C:\Pasta Com Espaços\Ação e Áudio",
    ],
)
def test_pick_folder_windows_preserva_utf8_espacos_e_unc_e_remove_temp(monkeypatch, caminho_esperado):
    import os
    import types

    visto = {}

    def fake_run(_cmd, **kwargs):
        out_path = kwargs["env"]["BANIDO_DIALOG_OUT"]
        visto["out_path"] = out_path
        with open(out_path, "w", encoding="utf-8") as fh:
            fh.write(caminho_esperado)
        return types.SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(first_run.os, "name", "nt")
    monkeypatch.setattr(first_run.subprocess, "run", fake_run)

    assert first_run.pick_folder_windows("Escolha a pasta") == caminho_esperado
    assert not os.path.exists(visto["out_path"])


@pytest.mark.parametrize("encoding", ["utf-8", "cp1252", "cp850"])
def test_pick_folder_windows_decodifica_stderr_utf8_cp1252_e_cp850_sem_corrupcao(monkeypatch, encoding):
    import os

    mensagem = "Não foi possível abrir o diálogo de seleção: permissão negada em Gravações"
    visto = {}

    def fake_run(_cmd, **kwargs):
        visto["out_path"] = kwargs["env"]["BANIDO_DIALOG_OUT"]
        return types.SimpleNamespace(returncode=1, stdout=b"", stderr=mensagem.encode(encoding))

    with monkeypatch.context() as mp:
        mp.setattr(first_run.os, "name", "nt")
        mp.setattr(first_run.subprocess, "run", fake_run)
        with pytest.raises(RuntimeError) as exc_info:
            first_run.pick_folder_windows("Escolha a pasta")

    erro = str(exc_info.value)
    assert "\ufffd" not in erro
    assert erro == mensagem
    assert not os.path.exists(visto["out_path"])


def test_win_folder_picker_com_selecao_cancelamento_e_erro(monkeypatch, tmp_path):
    import ctypes

    from app import win_folder_picker as wfp

    # Fora do Windows retorna vazio sem tocar em DLLs
    with monkeypatch.context() as mp:
        mp.setattr(wfp.os, "name", "posix")
        assert wfp.pick_folder("Linux") == ""

    def _run_fake_com(*, show_hr: int, chosen_path: str = ""):
        state = {
            "options_set": None,
            "title_set": None,
            "owner_hwnd_seen": None,
            "dialog_released": 0,
            "item_released": 0,
            "freed_ptrs": [],
            "destroyed_hwnds": [],
            "co_uninit": 0,
        }
        path_buf = ctypes.create_unicode_buffer(chosen_path)
        path_addr = ctypes.addressof(path_buf)

        com_func = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

        # Vtable simulada para IShellItem
        @com_func(ctypes.c_uint32, ctypes.c_void_p)
        def item_release(_this):
            state["item_released"] += 1
            return 0

        @com_func(ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p))
        def item_get_display_name(_this, sigdn, out_ptr):
            assert sigdn == wfp.SIGDN_FILESYSPATH
            out_ptr[0] = path_addr
            return 0

        item_vtable = (ctypes.c_void_p * 8)()
        item_vtable[wfp._VT_RELEASE] = ctypes.cast(item_release, ctypes.c_void_p)
        item_vtable[wfp._VT_SHELL_ITEM_GET_DISPLAY_NAME] = ctypes.cast(item_get_display_name, ctypes.c_void_p)
        item_obj = ctypes.c_void_p(ctypes.addressof(item_vtable))

        # Vtable simulada para IFileOpenDialog
        @com_func(ctypes.c_uint32, ctypes.c_void_p)
        def dlg_release(_this):
            state["dialog_released"] += 1
            return 0

        @com_func(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p)
        def dlg_show(_this, hwnd):
            state["owner_hwnd_seen"] = hwnd
            return show_hr

        @com_func(ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
        def dlg_get_options(_this, out_opts):
            out_opts[0] = 0x1000
            return 0

        @com_func(ctypes.c_int32, ctypes.c_void_p, ctypes.c_uint32)
        def dlg_set_options(_this, opts):
            state["options_set"] = opts
            return 0

        @com_func(ctypes.c_int32, ctypes.c_void_p, ctypes.c_wchar_p)
        def dlg_set_title(_this, title):
            state["title_set"] = title
            return 0

        @com_func(ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
        def dlg_get_result(_this, out_item):
            out_item[0] = ctypes.addressof(item_obj)
            return 0

        dlg_vtable = (ctypes.c_void_p * 24)()
        dlg_vtable[wfp._VT_RELEASE] = ctypes.cast(dlg_release, ctypes.c_void_p)
        dlg_vtable[wfp._VT_DIALOG_SHOW] = ctypes.cast(dlg_show, ctypes.c_void_p)
        dlg_vtable[wfp._VT_DIALOG_GET_OPTIONS] = ctypes.cast(dlg_get_options, ctypes.c_void_p)
        dlg_vtable[wfp._VT_DIALOG_SET_OPTIONS] = ctypes.cast(dlg_set_options, ctypes.c_void_p)
        dlg_vtable[wfp._VT_DIALOG_SET_TITLE] = ctypes.cast(dlg_set_title, ctypes.c_void_p)
        dlg_vtable[wfp._VT_DIALOG_GET_RESULT] = ctypes.cast(dlg_get_result, ctypes.c_void_p)
        dlg_obj = ctypes.c_void_p(ctypes.addressof(dlg_vtable))

        class FakeOle32:
            def CoInitializeEx(self, _reserved, coinit):
                assert coinit & wfp.COINIT_APARTMENTTHREADED
                return 0

            def CoUninitialize(self):
                state["co_uninit"] += 1

            def CoCreateInstance(self, _clsid, _outer, clsctx, _iid, out_ppv):
                assert clsctx == wfp.CLSCTX_INPROC_SERVER
                out_ppv._obj.value = ctypes.addressof(dlg_obj)
                return 0

            def CoTaskMemFree(self, ptr):
                state["freed_ptrs"].append(ptr.value)

        class FakeUser32:
            def GetSystemMetrics(self, _idx):
                return 1920

            def CreateWindowExW(self, ex_style, cls_name, *_args):
                assert ex_style & wfp.WS_EX_TOPMOST
                assert cls_name == "STATIC"
                return 0x1234

            def SetLayeredWindowAttributes(self, *_args):
                return 1

            def ShowWindow(self, *_args):
                return 1

            def SetWindowPos(self, *_args):
                return 1

            def SetForegroundWindow(self, *_args):
                return 1

            def DestroyWindow(self, hwnd):
                state["destroyed_hwnds"].append(hwnd.value)
                return 1

        # Mantém referências vivas aos callbacks e buffers durante a chamada COM
        _keepalive = (
            path_buf,
            item_release,
            item_get_display_name,
            item_vtable,
            item_obj,
            dlg_release,
            dlg_show,
            dlg_get_options,
            dlg_set_options,
            dlg_set_title,
            dlg_get_result,
            dlg_vtable,
            dlg_obj,
        )
        assert _keepalive

        with monkeypatch.context() as mp:
            mp.setattr(wfp.os, "name", "nt")
            mp.setattr(wfp, "_get_ole32", lambda: FakeOle32())
            mp.setattr(wfp, "_get_user32", lambda: FakeUser32())
            result = wfp.pick_folder("Escolha a pasta do OBS")
        return result, state, path_addr

    # 1. Seleção com acentos e espaços
    caminho = r"E:\Vídeos\Gravações OBS"
    result, state, path_addr = _run_fake_com(show_hr=0, chosen_path=caminho)
    assert result == caminho
    assert state["options_set"] == (0x1000 | wfp.FOS_PICKFOLDERS | wfp.FOS_FORCEFILESYSTEM)
    assert state["title_set"] == "Escolha a pasta do OBS"
    assert state["owner_hwnd_seen"] == 0x1234
    assert state["freed_ptrs"] == [path_addr]
    assert state["item_released"] == 1
    assert state["dialog_released"] == 1
    assert state["destroyed_hwnds"] == [0x1234]
    assert state["co_uninit"] == 1

    # 2. Cancelamento (ERROR_CANCELLED = 0x800704C7) retorna vazio sem erro
    cancel_hr = ctypes.c_int32(wfp.HRESULT_ERROR_CANCELLED).value
    result_cancel, state_cancel, _ = _run_fake_com(show_hr=cancel_hr)
    assert result_cancel == ""
    assert state_cancel["item_released"] == 0
    assert state_cancel["dialog_released"] == 1
    assert state_cancel["destroyed_hwnds"] == [0x1234]
    assert state_cancel["co_uninit"] == 1

    # 3. Falha HRESULT levanta RuntimeError
    fail_hr = ctypes.c_int32(0x80004005).value
    with pytest.raises(RuntimeError, match="0x80004005"):
        _run_fake_com(show_hr=fail_hr)

    # 4. Ponto de entrada main() grava UTF-8 sem BOM
    out_file = tmp_path / "picked.txt"
    monkeypatch.setenv("BANIDO_DIALOG_TITLE", "Pasta")
    monkeypatch.setenv("BANIDO_DIALOG_OUT", str(out_file))
    monkeypatch.setattr(wfp, "pick_folder", lambda _t: caminho)
    assert wfp.main() == 0
    raw = out_file.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert raw.decode("utf-8") == caminho
