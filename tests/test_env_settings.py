from fastapi.testclient import TestClient

from app import env_settings, first_run
from app.main import app, API_AUTH_TOKEN


def test_catalogo_nao_expoe_chaves_nem_senha():
    chaves = {f["key"] for f in env_settings.FIELDS}
    assert not any("API_KEY" in k or "PASSWORD" in k for k in chaves)
    assert "BANIDO_HOST" not in chaves and "BANIDO_PORT" not in chaves


def test_catalogo_autocomplete_metadados():
    campos = {f["key"]: f for f in env_settings.FIELDS}
    assert campos["BANIDO_HOST_NAME"]["autocomplete"] == "name"
    for chave, campo in campos.items():
        if chave == "BANIDO_HOST_NAME":
            continue
        assert campo["autocomplete"] == "off", f"{chave} deveria manter autocomplete='off'"


def test_api_env_settings_expoe_metadado_autocomplete(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("BANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    resp = client.get("/api/env-settings")
    assert resp.status_code == 200
    campos = {f["key"]: f for f in resp.json()["fields"]}
    assert campos["BANIDO_HOST_NAME"]["autocomplete"] == "name"
    for chave, campo in campos.items():
        if chave == "BANIDO_HOST_NAME":
            continue
        if campo["kind"] in (env_settings.TEXT, env_settings.FOLDER, env_settings.NUMBER):
            assert campo["autocomplete"] == "off", f"{chave} deveria retornar autocomplete='off'"


def test_valores_atuais_usam_padrao_e_leem_o_env(tmp_path):
    env = tmp_path / ".env"
    env.write_text('BANIDO_WHISPER_MODEL=medium\nBANIDO_SEPARATE_TRACKS=0\nBANIDO_HOST_NAME="Zé"\n', encoding="utf-8")
    vals = env_settings.current_values(env)
    assert vals["BANIDO_WHISPER_MODEL"] == "medium"
    assert vals["BANIDO_SEPARATE_TRACKS"] == "0"
    assert vals["BANIDO_HOST_NAME"] == "Zé"
    assert vals["BANIDO_WHISPER_LANGUAGE"] == "pt"
    assert vals["BANIDO_AUTO_PAUSE_ON_RECORDING"] == "1"
    assert vals["BANIDO_ISOLATE_VOICE_SUBPROCESS"] == "1"


def test_read_env_file_utf8_bom_e_comentarios_inline(tmp_path):
    env = tmp_path / ".env"
    conteudo = (
        'BANIDO_OBS_DIR="C:/Videos/Som & Voz!" # pasta do OBS\n'
        "BANIDO_WHISPER_MODEL=medium # modelo leve\n"
        "BANIDO_PORT=8765 # porta local\n"
    )
    env.write_bytes(b"\xef\xbb\xbf" + conteudo.encode("utf-8"))

    lidos = env_settings.read_env_file(env)
    assert lidos["BANIDO_OBS_DIR"] == "C:/Videos/Som & Voz!"
    assert lidos["BANIDO_WHISPER_MODEL"] == "medium"
    assert lidos["BANIDO_PORT"] == "8765"
    assert "\ufeffBANIDO_OBS_DIR" not in lidos


def test_validar_rejeita_valor_fora_da_lista_e_opcao_desconhecida():
    _, erros = env_settings.validate(
        {"BANIDO_WHISPER_MODEL": "gigante", "BANIDO_X": "1", "BANIDO_SEPARATE_TRACKS": "talvez"}
    )
    assert set(erros) == {"BANIDO_WHISPER_MODEL", "BANIDO_X", "BANIDO_SEPARATE_TRACKS"}


def test_validar_limpa_texto_e_cria_pasta_somente_com_confirmacao(tmp_path):
    alvo = tmp_path / "Cortes"
    payload = {
        "BANIDO_HOST_NAME": ' Ma"theus\n#',
        "BANIDO_CLIPS_DIR": str(alvo),
        "BANIDO_TEMP_DIR": "",
        "BANIDO_WHISPER_COMPUTE_TYPE": "int8_float16",
    }
    _, erros = env_settings.validate(payload)
    assert "BANIDO_CLIPS_DIR" in erros
    assert first_run.is_missing_folder_error(erros["BANIDO_CLIPS_DIR"])
    assert not alvo.exists()

    limpo, erros = env_settings.validate(payload, create_missing_folders=True)
    assert erros == {}
    assert limpo["BANIDO_HOST_NAME"] == "Ma theus"
    assert limpo["BANIDO_TEMP_DIR"] == ""
    assert alvo.is_dir()


def test_validar_exige_pasta_com_caminho_completo_e_nome_nao_vazio():
    _, erros = env_settings.validate({"BANIDO_OBS_DIR": "relativa", "BANIDO_HOST_NAME": "  "})
    assert set(erros) == {"BANIDO_OBS_DIR", "BANIDO_HOST_NAME"}


def test_so_grava_o_que_mudou():
    base = {"BANIDO_WHISPER_MODEL": "large-v3", "BANIDO_OBS_DIR": "/a/b"}
    out = env_settings.changed_only({"BANIDO_WHISPER_MODEL": "large-v3", "BANIDO_OBS_DIR": "/a/b/"}, base)
    assert out == {}
    out = env_settings.changed_only({"BANIDO_WHISPER_MODEL": "medium"}, base)
    assert out == {"BANIDO_WHISPER_MODEL": "medium"}


def test_api_get_e_post(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# comentario\nBANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    dados = client.get("/api/env-settings").json()
    assert dados["values"]["BANIDO_WHISPER_MODEL"] == "large-v3"
    assert any(f["key"] == "BANIDO_OBS_DIR" for f in dados["fields"])

    sem_mudanca = client.post("/api/env-settings", json={"values": {"BANIDO_WHISPER_MODEL": "large-v3"}}).json()
    assert sem_mudanca["restart_needed"] is False
    assert "BANIDO_WHISPER_MODEL" not in env.read_text(encoding="utf-8")

    r = client.post("/api/env-settings", json={"values": {"BANIDO_WHISPER_MODEL": "medium"}}).json()
    assert r["changed"] == ["BANIDO_WHISPER_MODEL"] and r["restart_needed"] is True
    linhas = env.read_text(encoding="utf-8").splitlines()
    assert "# comentario" in linhas and "BANIDO_PORT=8765" in linhas
    assert 'BANIDO_WHISPER_MODEL="medium"' in linhas

    ruim = client.post("/api/env-settings", json={"values": {"BANIDO_WHISPER_MODEL": "gigante"}})
    assert ruim.status_code == 400
    assert "BANIDO_WHISPER_MODEL" in ruim.json()["errors"]


def test_api_post_rejeita_caminho_multilinha_sem_injetar_env(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# comentario\nBANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env_file)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    payloads = [
        f"{tmp_path}/dir_a\nBANIDO_INERT_MARKER=1\n#",
        f"{tmp_path}/dir_b\rBANIDO_INERT_MARKER=1",
        f"{tmp_path}/dir_c\r\nBANIDO_INERT_MARKER=1",
        f"\n{tmp_path}/dir_d",
        f"{tmp_path}/dir_e\n",
        f"{tmp_path}/dir_f\x00extra",
    ]
    for test_path in payloads:
        resp = client.post("/api/env-settings", json={"values": {"BANIDO_TEMP_DIR": test_path}})
        assert resp.status_code == 400
        assert "BANIDO_TEMP_DIR" in resp.json()["errors"]
        assert "BANIDO_INERT_MARKER=1" not in env_file.read_text(encoding="utf-8")

    assert [p.name for p in tmp_path.iterdir()] == [".env"]


def test_api_env_settings_exige_confirmacao_para_criar_pasta(tmp_path, monkeypatch):
    env_file = tmp_path / ".env"
    env_file.write_text("# comentario\nBANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env_file)
    alvo = tmp_path / "cortes_novos"
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    resp = client.post("/api/env-settings", json={"values": {"BANIDO_CLIPS_DIR": str(alvo)}})
    assert resp.status_code == 400
    body = resp.json()
    assert body["can_create_missing_folders"] is True
    assert body["missing_folders"] == [str(alvo)]
    assert "BANIDO_CLIPS_DIR" in body["errors"]
    assert not alvo.exists()

    resp_ok = client.post(
        "/api/env-settings",
        json={"values": {"BANIDO_CLIPS_DIR": str(alvo)}, "create_missing_folders": True},
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json()["success"] is True
    assert alvo.is_dir()


def test_api_env_settings_pick_folder_retorna_409_quando_ocupado(monkeypatch):
    from app.routers import env_settings as res

    monkeypatch.setattr(res, "_can_pick_folder", lambda: True)

    def fake_busy(_title):
        raise first_run.FolderPickerBusyError("Já existe uma janela de seleção de pasta aberta.")

    monkeypatch.setattr(first_run, "pick_folder_windows", fake_busy)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    resp = client.post("/api/env-settings/pick-folder")
    assert resp.status_code == 409
    assert "já existe" in resp.json()["detail"].lower()


def test_tags_fixas_pode_ficar_vazio(tmp_path, monkeypatch):
    from app.ai import youtube

    env = tmp_path / ".env"
    env.write_text("", encoding="utf-8")
    assert env_settings.current_values(env)["BANIDO_FIXED_TAGS"] == ", ".join(youtube.DEFAULT_FIXED_TAGS)

    limpo, erros = env_settings.validate({"BANIDO_FIXED_TAGS": "  "})
    assert erros == {} and limpo["BANIDO_FIXED_TAGS"] == ""

    env.write_text('BANIDO_FIXED_TAGS=""\n', encoding="utf-8")
    assert env_settings.current_values(env)["BANIDO_FIXED_TAGS"] == ""
    monkeypatch.setenv("BANIDO_FIXED_TAGS", "")
    assert youtube.get_fixed_tags() == []


def test_numero_fora_da_faixa_ou_com_virgula():
    limpo, erros = env_settings.validate(
        {
            "BANIDO_AI_TEMPERATURE": "0,4",
            "BANIDO_MAX_MOSAICS": "40",
            "BANIDO_AI_TOKEN_MARGIN_PCT": "12,5",
            "BANIDO_OLLAMA_CTX_MAX": "abc",
            "BANIDO_HIGHLIGHT_WEIGHT_AI": "",
        }
    )
    assert limpo["BANIDO_AI_TEMPERATURE"] == "0.4"
    assert limpo["BANIDO_HIGHLIGHT_WEIGHT_AI"] == "60"  # vazio volta ao padrão
    assert set(erros) == {"BANIDO_MAX_MOSAICS", "BANIDO_AI_TOKEN_MARGIN_PCT", "BANIDO_OLLAMA_CTX_MAX"}
    assert "1 a 30" in erros["BANIDO_MAX_MOSAICS"] and erros["BANIDO_MAX_MOSAICS"].endswith(".")


def test_ollama_exige_http():
    _, erros = env_settings.validate({"BANIDO_OLLAMA_URL": "localhost:11434"})
    assert "BANIDO_OLLAMA_URL" in erros
    limpo, erros = env_settings.validate({"BANIDO_OLLAMA_URL": "http://192.168.0.5:11434"})
    assert not erros and limpo["BANIDO_OLLAMA_URL"] == "http://192.168.0.5:11434"


def test_ollama_url_valida_origens_e_normaliza_barra_final():
    casos_validos = {
        "": "",
        "http://127.0.0.1:11434": "http://127.0.0.1:11434",
        "http://127.0.0.1:11434/": "http://127.0.0.1:11434",
        "http://localhost:11434/": "http://localhost:11434",
        "https://[::1]:11434/": "https://[::1]:11434",
        "http://192.168.0.5:11434": "http://192.168.0.5:11434",
        "http://10.0.0.2:11434/": "http://10.0.0.2:11434",
        "http://172.16.1.10:11434": "http://172.16.1.10:11434",
    }
    for entrada, esperado in casos_validos.items():
        limpo, erros = env_settings.validate({"BANIDO_OLLAMA_URL": entrada})
        assert not erros, f"Esperava aceitar {entrada!r}, mas deu erro: {erros}"
        assert limpo["BANIDO_OLLAMA_URL"] == esperado


def test_ollama_url_rejeita_enderecos_nao_permitidos():
    invalidas = [
        "http://169.254.169.254/latest/meta-data?probe=1",
        "http://169.254.169.254",
        "http://[fe80::1]:11434",
        "http://[::ffff:169.254.169.254]:11434",
        "http://0.0.0.0:11434",
        "http://[::]:11434",
        "http://224.0.0.1:11434",
        "http://8.8.8.8:11434",
        "http://example.com:11434",
        "http://metadata.google.internal",
        "http://127.0.0.1:11434/redirect-entry",
        "http://127.0.0.1:11434?probe=1",
        "http://127.0.0.1:11434#frag",
        "http://user:pass@127.0.0.1:11434",
        "http://127.0.0.1:0",
        "http://127.0.0.1:99999",
        "http://127.0.0.1:",
    ]
    for url in invalidas:
        _, erros = env_settings.validate({"BANIDO_OLLAMA_URL": url})
        assert "BANIDO_OLLAMA_URL" in erros, f"Esperava rejeitar {url!r}"


def test_api_env_settings_rejeita_ollama_url_ssrf(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("BANIDO_PORT=8765\n", encoding="utf-8")
    monkeypatch.setattr(first_run, "ENV_PATH", env)
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    r1 = client.post(
        "/api/env-settings",
        json={"values": {"BANIDO_OLLAMA_URL": "http://169.254.169.254/latest/meta-data?probe=1"}},
    )
    assert r1.status_code == 400
    assert "BANIDO_OLLAMA_URL" in r1.json()["errors"]

    r2 = client.post(
        "/api/env-settings",
        json={"values": {"BANIDO_OLLAMA_URL": "http://127.0.0.1:11434/redirect-entry"}},
    )
    assert r2.status_code == 400
    assert "BANIDO_OLLAMA_URL" in r2.json()["errors"]
    assert env.read_text(encoding="utf-8") == "BANIDO_PORT=8765\n"


def test_padroes_do_editor_batem_com_os_do_codigo():
    from app import extra_mosaics
    from app.ai import ollama, ranking, schema, tokens, youtube

    padrao = {f["key"]: f["default"] for f in env_settings.FIELDS}
    assert padrao["BANIDO_FIXED_TAGS"] == ", ".join(youtube.DEFAULT_FIXED_TAGS)
    assert float(padrao["BANIDO_AI_TEMPERATURE"]) == schema.TEMPERATURE_STRUCTURE
    assert int(padrao["BANIDO_AI_TOKEN_MARGIN_PCT"]) == tokens.DEFAULT_MARGIN_PCT
    assert int(padrao["BANIDO_OLLAMA_CTX_MAX"]) == ollama.DEFAULT_CTX_MAX
    assert int(padrao["BANIDO_HIGHLIGHT_WEIGHT_AI"]) == ranking.DEFAULT_WEIGHT_AI
    assert int(padrao["BANIDO_HIGHLIGHT_WEIGHT_TELEMETRY"]) == ranking.DEFAULT_WEIGHT_TELEMETRY
    assert int(padrao["BANIDO_MAX_MOSAICS"]) == extra_mosaics.DEFAULT_MAX_MOSAICS
    assert float(padrao["BANIDO_SCENE_THRESHOLD"]) == extra_mosaics.SCENE_DEFAULT_THRESHOLD


# Chaves BANIDO_* do código que ficam de fora do editor de propósito (e por quê).
FORA_DO_EDITOR = {
    "BANIDO_ACCESS_PASSWORD": "senha de rede: não deve aparecer nem ser editada na tela",
    "BANIDO_API_TOKEN": "segredo de sessão da interface",
    "BANIDO_BASE_DIR": "escolhida na instalação; mudar de lugar exige mover os dados",
    "BANIDO_HOST": "rede: mexer aqui expõe o programa; só pelo .env",
    "BANIDO_PORT": "rede: só pelo .env",
    "BANIDO_ALLOWED_HOSTS": "rede: só pelo .env",
    "BANIDO_UPDATE_REPO": "uso de quem mantém o programa",
    "BANIDO_UPDATE_BRANCH": "uso de quem mantém o programa",
    "BANIDO_UPDATE_REMOTE": "uso de quem mantém o programa",
    "BANIDO_AI_PROVIDER": "já tem tela própria em Configurações (guardado no banco)",
    "BANIDO_GOOGLE_MODEL": "já tem tela própria em Configurações (guardado no banco)",
    "BANIDO_NVIDIA_MODEL": "já tem tela própria em Configurações (guardado no banco)",
    "BANIDO_AUDIO_NORM": "marca interna gravada no vídeo, não é configuração",
    "BANIDO_ORIGINAL_MIX": "marca interna gravada no vídeo, não é configuração",
    "BANIDO_HARVEST_JSON": "prefixo de mensagem entre processos, não é configuração",
    "BANIDO_CHAMADO_PELO_INICIAR": "sinal interno do Iniciar_Banido_Studio.bat",
    "BANIDO_LAUNCHER": "sinal interno do inicializador",
    "BANIDO_NO_AUTOINSTALL": "sinal interno do inicializador",
    "BANIDO_PYTHON": "caminho do Python usado pelo inicializador",
    "BANIDO_TOAST_TITLE": "uso interno do aviso do Windows",
    "BANIDO_TOAST_TEXT": "uso interno do aviso do Windows",
    "BANIDO_DIALOG_TITLE": "uso interno da janela de escolher pasta do Windows",
    "BANIDO_DIALOG_OUT": "uso interno da janela de escolher pasta do Windows",
    "BANIDO_SIMULAR_ESPACO_LIVRE_GB": "só para testes manuais do aviso de disco",
}


def test_toda_chave_do_codigo_esta_no_editor_ou_na_lista_de_excecoes():
    """Quem criar uma BANIDO_* nova precisa decidir: entra no editor ou vai para FORA_DO_EDITOR com o motivo."""
    import re
    from pathlib import Path

    raiz = Path(__file__).resolve().parent.parent / "app"
    achadas = set()
    for arq in raiz.rglob("*.py"):
        if arq.name == "env_settings.py":
            continue
        achadas |= set(re.findall(r'["\'](BANIDO_[A-Z0-9_]+)["\']', arq.read_text(encoding="utf-8")))
    no_editor = {f["key"] for f in env_settings.FIELDS}
    sem_destino = {k for k in achadas if k not in no_editor and k not in FORA_DO_EDITOR}
    assert not sem_destino, f"Chaves sem destino: {sorted(sem_destino)}"
