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


def test_validate_folder_cria_pasta(tmp_path):
    alvo = tmp_path / "OBS" / "gravacoes"
    pasta, erro = first_run.validate_folder(f'"{alvo}"')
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
    pasta, erro = first_run.validate_folder(f'  "{alvo}"  ')
    assert erro == ""
    assert pasta == alvo.resolve()
    assert alvo.is_dir()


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
