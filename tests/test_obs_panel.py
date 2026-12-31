"""Item E5: conferir e ajustar o OBS pela interface, com edição antes de aplicar."""

import copy
import json

import pytest
from fastapi.testclient import TestClient

from app import obs_fixer, obs_panel
from app.main import app, API_AUTH_TOKEN

CENA = {
    "AuxAudioDevice1": {
        "name": "Mic/Aux",
        "mixers": 255,
        "volume": 0.8,
        "filters": [{"name": "RNNoise", "id": "noise_suppress_filter"}],
    },
    "DesktopAudioDevice1": {"name": "Áudio do desktop", "mixers": 255, "volume": 1.0},
    "sources": [
        {"name": "Discord", "id": "wasapi_process_output_capture", "mixers": 255, "volume": 0.5},
        {"name": "Jogo Overwatch", "id": "wasapi_process_output_capture", "mixers": 255},
        {"name": "Soundpad", "id": "wasapi_output_capture", "mixers": 255},
        {"name": "Janela do navegador", "id": "window_capture", "mixers": 255},
        {"name": "Música", "id": "ffmpeg_source", "mixers": 255},
        {"name": "Webcam", "id": "dshow_input"},
    ],
}


@pytest.fixture
def obs_dir(tmp_path, monkeypatch):
    scenes = tmp_path / "scenes"
    scenes.mkdir()
    (scenes / "Cenas_Teste.json").write_text(json.dumps(CENA, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(obs_fixer, "OBS_SCENES_DIR", scenes)
    monkeypatch.setattr(obs_fixer, "OBS_USER_INI", tmp_path / "nao_existe.ini")
    monkeypatch.setattr(obs_fixer, "OBS_BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(obs_fixer, "_is_obs_running", lambda: False)
    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: False)
    return scenes / "Cenas_Teste.json"


def _resumo(data):
    """Só o que importa para o roteamento: faixas, volume e nomes dos filtros de cada fonte."""
    itens = {k: v for k, v in data.items() if isinstance(v, dict)}
    itens.update({f"s{i}": s for i, s in enumerate(data["sources"])})
    return {
        k: (v.get("mixers"), v.get("volume"), sorted(f["name"] for f in v.get("filters", []))) for k, v in itens.items()
    }


def test_plano_padrao_e_igual_ao_que_o_obs_fixer_aplica(obs_dir):
    """O diff mostrado ao usuário tem que ser exatamente o que o obs_fixer faria."""
    # 1) resultado do obs_fixer, que continua como está
    assert obs_fixer.apply_obs_audio_routing()["success"] is True
    esperado = _resumo(json.loads(obs_dir.read_text(encoding="utf-8")))
    # 2) volta ao original e aplica pela camada nova, com as escolhas padrão
    obs_dir.write_text(json.dumps(CENA, ensure_ascii=False), encoding="utf-8")
    estado = obs_panel.read_state()
    r = obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    assert r["changed"] is True
    assert _resumo(json.loads(obs_dir.read_text(encoding="utf-8"))) == esperado


def test_estado_descreve_fontes_e_funcoes_detectadas(obs_dir):
    estado = obs_panel.read_state()
    funcoes = {s["name"]: s["role"] for s in estado["sources"]}
    assert funcoes["Mic/Aux"] == "mic" and funcoes["Discord"] == "discord"
    assert funcoes["Jogo Overwatch"] == "game" and funcoes["Soundpad"] == "soundpad"
    assert funcoes["Janela do navegador"] == "desktop"
    assert funcoes["Música"] == "keep"  # fonte de áudio que o programa não mexe por padrão
    assert "Webcam" not in funcoes  # não é áudio
    assert estado["sources"][0]["tracks_now"] == [1, 2, 3, 4, 5, 6]
    assert estado["diff"]  # há o que mudar no cenário de teste


def test_preview_nao_grava_nada(obs_dir):
    antes = obs_dir.read_text(encoding="utf-8")
    p = obs_panel.preview("6", None, True)
    assert p["diff"]
    assert obs_dir.read_text(encoding="utf-8") == antes
    assert not obs_fixer.OBS_BACKUP_DIR.exists()


def test_edicao_funcao_e_layout_mudam_o_plano(obs_dir):
    # "Música" passa a ser tratada como Soundpad e o layout é de 2 faixas
    chave = next(s["key"] for s in obs_panel.read_state()["sources"] if s["name"] == "Música")
    plano = obs_panel.build_plan(CENA, "2", {chave: "soundpad"}, False)
    por_nome = {p["name"]: p for p in plano}
    assert por_nome["Música"]["tracks_new"] == [1]
    assert por_nome["Mic/Aux"]["tracks_new"] == [1, 2]
    assert por_nome["Discord"]["tracks_new"] == [1]
    assert all(p["new_filters"] == [] for p in plano)


def test_nao_mexer_deixa_a_fonte_fora_do_plano_e_do_arquivo(obs_dir):
    chaves = {s["name"]: s["key"] for s in obs_panel.read_state()["sources"]}
    obs_panel.apply("6", {chaves["Discord"]: "keep"}, True, "", confirm=True)
    cena = json.loads(obs_dir.read_text(encoding="utf-8"))
    assert cena["sources"][0]["mixers"] == 255 and cena["sources"][0]["volume"] == 0.5


def test_nada_e_gravado_sem_confirmacao(obs_dir):
    antes = obs_dir.read_text(encoding="utf-8")
    with pytest.raises(obs_panel.ObsPanelError):
        obs_panel.apply("6", None, True, "", confirm=False)
    assert obs_dir.read_text(encoding="utf-8") == antes
    assert not obs_fixer.OBS_BACKUP_DIR.exists()


def test_obs_aberto_impede_gravar(obs_dir, monkeypatch):
    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: True)
    with pytest.raises(obs_panel.ObsPanelError) as e:
        obs_panel.apply("6", None, True, "", confirm=True)
    assert e.value.status == 409
    with pytest.raises(obs_panel.ObsPanelError) as e_undo:
        obs_panel.undo(confirm=True)
    assert e_undo.value.status == 409
    assert obs_panel.read_state()["obs_running"] is True  # mas ler continua funcionando


def test_arquivo_mudou_depois_de_abrir_a_tela(obs_dir):
    estado = obs_panel.read_state()
    cena = json.loads(obs_dir.read_text(encoding="utf-8"))
    cena["AuxAudioDevice1"]["volume"] = 0.3  # alguém mexeu no OBS enquanto a tela estava aberta
    obs_dir.write_text(json.dumps(cena), encoding="utf-8")
    with pytest.raises(obs_panel.ObsPanelError) as e:
        obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    assert e.value.status == 409 and "mudou" in str(e.value)


def test_backup_e_desfazer(obs_dir):
    original = obs_dir.read_text(encoding="utf-8")
    assert obs_panel.read_state()["can_undo"] is False
    r = obs_panel.apply("6", None, True, obs_panel.read_state()["base_hash"], confirm=True)
    assert (obs_fixer.OBS_BACKUP_DIR / r["backup"]).exists()
    assert obs_dir.read_text(encoding="utf-8") != original
    assert obs_panel.read_state()["can_undo"] is True
    with pytest.raises(obs_panel.ObsPanelError):
        obs_panel.undo(confirm=False)
    obs_panel.undo(confirm=True)
    assert obs_dir.read_text(encoding="utf-8") == original
    # o estado de antes de desfazer também foi guardado
    assert any(p.stem.endswith("_desfeito") for p in obs_fixer.OBS_BACKUP_DIR.glob("*.json"))


def test_aplicar_duas_vezes_nao_muda_mais_nada(obs_dir):
    obs_panel.apply("6", None, True, "", confirm=True)
    r = obs_panel.apply("6", None, True, "", confirm=True)
    assert r["changed"] is False


def test_nao_tem_configuracao_do_obs(tmp_path, monkeypatch):
    monkeypatch.setattr(obs_fixer, "OBS_SCENES_DIR", tmp_path / "vazio")
    monkeypatch.setattr(obs_fixer, "OBS_USER_INI", tmp_path / "x.ini")
    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: False)
    estado = obs_panel.read_state()
    assert estado["found"] is False and "Abra o OBS uma vez" in estado["message"]


def test_api(obs_dir):
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    estado = client.get("/api/obs/state").json()
    assert estado["found"] and estado["sources"]
    prev = client.post("/api/obs/preview", json={"layout": "2", "roles": {}, "add_filters": False}).json()
    assert prev["diff"]
    assert client.post("/api/obs/preview", json={"layout": "9"}).status_code == 400
    assert client.post("/api/obs/preview", json={"roles": {"s0": "inventada"}}).status_code == 400
    sem = client.post("/api/obs/apply", json={"layout": "6", "confirm": False})
    assert sem.status_code == 400
    ok = client.post("/api/obs/apply", json={"layout": "6", "confirm": True, "base_hash": estado["base_hash"]}).json()
    assert ok["changed"] is True
    assert client.post("/api/obs/undo", json={"confirm": True}).json()["success"] is True
    assert copy.deepcopy(CENA)  # fixture não foi alterada em memória


def test_user_ini_com_bom_e_scene_collection_sem_json(tmp_path, monkeypatch):
    scenes = tmp_path / "scenes"
    scenes.mkdir()
    (scenes / "A_Primeira.json").write_text(json.dumps(CENA), encoding="utf-8")
    (scenes / "Minha_Live.json").write_text(json.dumps(CENA), encoding="utf-8")
    user_ini = tmp_path / "user.ini"
    user_ini.write_text("[Basic]\nSceneCollectionFile=Minha_Live\n", encoding="utf-8-sig")

    monkeypatch.setattr(obs_fixer, "OBS_SCENES_DIR", scenes)
    monkeypatch.setattr(obs_fixer, "OBS_USER_INI", user_ini)

    assert obs_fixer.get_active_scene_file() == scenes / "Minha_Live.json"


def test_user_ini_com_extensao_json_nao_duplica_sufixo(tmp_path, monkeypatch):
    scenes = tmp_path / "scenes"
    scenes.mkdir()
    (scenes / "A_Primeira.json").write_text(json.dumps(CENA), encoding="utf-8")
    (scenes / "Minha_Live.json").write_text(json.dumps(CENA), encoding="utf-8")
    user_ini = tmp_path / "user.ini"
    user_ini.write_text("[Basic]\nSceneCollectionFile=Minha_Live.json\n", encoding="utf-8-sig")

    monkeypatch.setattr(obs_fixer, "OBS_SCENES_DIR", scenes)
    monkeypatch.setattr(obs_fixer, "OBS_USER_INI", user_ini)

    assert obs_fixer.get_active_scene_file() == scenes / "Minha_Live.json"


def test_leitura_cena_json_com_bom_utf8(obs_dir):
    obs_dir.write_text(json.dumps(CENA, ensure_ascii=False), encoding="utf-8-sig")
    estado = obs_panel.read_state()
    assert estado["found"] is True
    assert estado["diff"]
    prev = obs_panel.preview("6", None, True)
    assert prev["diff"]
    r = obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    assert r["changed"] is True

    # Também funciona via obs_fixer.apply_obs_audio_routing()
    obs_dir.write_text(json.dumps(CENA, ensure_ascii=False), encoding="utf-8-sig")
    res = obs_fixer.apply_obs_audio_routing()
    assert res["success"] is True


def test_override_banido_obs_config_dir_direto_e_portatil(tmp_path, monkeypatch):
    # 1) Caminho direto para a pasta de configuração do OBS
    direto = tmp_path / "obs_custom"
    (direto / "basic" / "scenes").mkdir(parents=True)
    (direto / "basic" / "scenes" / "Direta.json").write_text(json.dumps(CENA), encoding="utf-8")
    monkeypatch.setenv("BANIDO_OBS_CONFIG_DIR", str(direto))
    assert obs_fixer._resolve_obs_config_dir() == direto
    assert obs_fixer.get_active_scene_file() == direto / "basic" / "scenes" / "Direta.json"

    # 2) Raiz de instalação portátil contendo config/obs-studio
    portatil_root = tmp_path / "OBS-Portable"
    portatil_cfg = portatil_root / "config" / "obs-studio"
    (portatil_cfg / "basic" / "scenes").mkdir(parents=True)
    (portatil_cfg / "basic" / "scenes" / "A_Antiga.json").write_text(json.dumps(CENA), encoding="utf-8")
    (portatil_cfg / "basic" / "scenes" / "Portatil_Ativa.json").write_text(json.dumps(CENA), encoding="utf-8")
    (portatil_cfg / "user.ini").write_text("[Basic]\nSceneCollectionFile=Portatil_Ativa\n", encoding="utf-8-sig")

    monkeypatch.setenv("BANIDO_OBS_CONFIG_DIR", str(portatil_root))
    assert obs_fixer._resolve_obs_config_dir() == portatil_cfg
    assert obs_fixer.get_active_scene_file() == portatil_cfg / "basic" / "scenes" / "Portatil_Ativa.json"


def test_escrita_atomica_em_apply_e_undo_e_limpeza_em_falha(obs_dir, monkeypatch):
    import os

    original = obs_dir.read_text(encoding="utf-8")
    chamadas = []
    real_replace = os.replace

    def rastrear_replace(src, dst):
        chamadas.append((src, dst))
        return real_replace(src, dst)

    monkeypatch.setattr(obs_fixer.os, "replace", rastrear_replace)

    # apply usa arquivo temporário na mesma pasta e não deixa .tmp para trás
    r = obs_panel.apply("6", None, True, "", confirm=True)
    assert r["changed"] is True
    assert len(chamadas) == 1
    assert chamadas[0][0].parent == obs_dir.parent
    assert chamadas[0][0].suffix == ".tmp"
    assert chamadas[0][1] == obs_dir
    assert list(obs_dir.parent.glob("*.tmp")) == []

    aplicado = obs_dir.read_text(encoding="utf-8")
    assert aplicado != original

    # Falha durante undo preserva o arquivo atual e remove o temporário
    def falhar_disco(src, dst):
        raise OSError("No space left on device")

    monkeypatch.setattr(obs_fixer.os, "replace", falhar_disco)
    with pytest.raises(OSError):
        obs_panel.undo(confirm=True)
    assert obs_dir.read_text(encoding="utf-8") == aplicado
    assert list(obs_dir.parent.glob("*.tmp")) == []

    # undo normal usa escrita atômica e restaura exatamente o original
    monkeypatch.setattr(obs_fixer.os, "replace", rastrear_replace)
    obs_panel.undo(confirm=True)
    assert len(chamadas) == 2
    assert chamadas[1][0].parent == obs_dir.parent
    assert chamadas[1][1] == obs_dir
    assert obs_dir.read_text(encoding="utf-8") == original
    assert list(obs_dir.parent.glob("*.tmp")) == []

    # Falha durante apply preserva o JSON original e remove o temporário
    monkeypatch.setattr(obs_fixer.os, "replace", falhar_disco)
    with pytest.raises(OSError):
        obs_panel.apply("6", None, True, "", confirm=True)
    assert obs_dir.read_text(encoding="utf-8") == original
    assert list(obs_dir.parent.glob("*.tmp")) == []


def test_permission_error_retorna_409_e_erro_amigavel(obs_dir, monkeypatch):
    original = obs_dir.read_text(encoding="utf-8")
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    def bloquear_arquivo(src, dst):
        raise PermissionError(13, "WinError 32: arquivo em uso")

    monkeypatch.setattr(obs_fixer.os, "replace", bloquear_arquivo)

    # 1) obs_panel.apply -> ObsPanelError 409 e arquivo intacto
    with pytest.raises(obs_panel.ObsPanelError) as exc_apply:
        obs_panel.apply("6", None, True, "", confirm=True)
    assert exc_apply.value.status == 409
    assert "bloqueado" in str(exc_apply.value).lower()
    assert obs_dir.read_text(encoding="utf-8") == original
    assert list(obs_dir.parent.glob("*.tmp")) == []

    # 2) Rota HTTP /api/obs/apply -> 409
    resp_apply = client.post("/api/obs/apply", json={"layout": "6", "confirm": True})
    assert resp_apply.status_code == 409

    # 3) obs_fixer.apply_obs_audio_routing -> success False com mensagem clara
    res_fixer = obs_fixer.apply_obs_audio_routing()
    assert res_fixer["success"] is False
    assert "bloqueado" in res_fixer["message"].lower()
    assert obs_dir.read_text(encoding="utf-8") == original
    assert list(obs_dir.parent.glob("*.tmp")) == []

    # 4) Prepara backup real e simula bloqueio durante undo -> 409
    monkeypatch.undo()
    monkeypatch.setattr(obs_fixer, "OBS_SCENES_DIR", obs_dir.parent)
    monkeypatch.setattr(obs_fixer, "OBS_USER_INI", obs_dir.parent.parent / "nao_existe.ini")
    monkeypatch.setattr(obs_fixer, "OBS_BACKUP_DIR", obs_dir.parent.parent / "backups")
    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: False)

    obs_panel.apply("6", None, True, "", confirm=True)
    aplicado = obs_dir.read_text(encoding="utf-8")

    monkeypatch.setattr(obs_fixer.os, "replace", bloquear_arquivo)
    with pytest.raises(obs_panel.ObsPanelError) as exc_undo:
        obs_panel.undo(confirm=True)
    assert exc_undo.value.status == 409
    assert "bloqueado" in str(exc_undo.value).lower()
    assert obs_dir.read_text(encoding="utf-8") == aplicado
    assert list(obs_dir.parent.glob("*.tmp")) == []

    resp_undo = client.post("/api/obs/undo", json={"confirm": True})
    assert resp_undo.status_code == 409


def _setup_obs_completo(
    tmp_path,
    monkeypatch,
    *,
    scene_name="Minha_Live.json",
    profile_dir="MeuPerfil",
    profile_display="Meu Perfil",
    basic_ini_text="",
    use_global_ini=False,
):
    base = tmp_path / "obs-studio"
    scenes = base / "basic" / "scenes"
    profiles = base / "basic" / "profiles"
    scenes.mkdir(parents=True)
    (profiles / profile_dir).mkdir(parents=True)

    scene_file = scenes / scene_name
    scene_file.write_text(json.dumps(CENA, ensure_ascii=False), encoding="utf-8")
    basic_ini = profiles / profile_dir / "basic.ini"
    basic_ini.write_bytes(basic_ini_text.encode("utf-8"))

    ini_name = "global.ini" if use_global_ini else "user.ini"
    (base / ini_name).write_text(
        f"[Basic]\nSceneCollectionFile={scene_file.stem}\nProfile={profile_display}\nProfileDir={profile_dir}\n",
        encoding="utf-8-sig",
    )

    monkeypatch.setattr(obs_fixer, "OBS_SCENES_DIR", scenes)
    monkeypatch.setattr(obs_fixer, "OBS_PROFILES_DIR", profiles)
    monkeypatch.setattr(obs_fixer, "OBS_USER_INI", base / "user.ini")
    monkeypatch.setattr(obs_fixer, "OBS_GLOBAL_INI", base / "global.ini")
    monkeypatch.setattr(obs_fixer, "OBS_BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: False)
    return base, scene_file, basic_ini


def test_global_ini_resolve_cena_e_perfil_sem_fallback_alfabetico(tmp_path, monkeypatch):
    base, scene_file, basic_ini = _setup_obs_completo(
        tmp_path,
        monkeypatch,
        scene_name="Z_Colecao_Ativa.json",
        profile_dir="Z_Perfil_Ativo",
        profile_display="Perfil Ativo",
        basic_ini_text="[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=1\n",
        use_global_ini=True,
    )
    # Cria arquivos que venceriam por ordem alfabética se global.ini fosse ignorado
    (base / "basic" / "scenes" / "A_Primeira.json").write_text(json.dumps(CENA), encoding="utf-8")
    (base / "basic" / "profiles" / "A_Outro").mkdir(parents=True)
    (base / "basic" / "profiles" / "A_Outro" / "basic.ini").write_text("[AdvOut]\nRecTracks=63\n", encoding="utf-8")
    assert not (base / "user.ini").exists()

    assert obs_fixer.get_active_scene_file() == scene_file
    nome, caminho = obs_fixer.get_active_profile_info()
    assert nome == "Perfil Ativo"
    assert caminho == basic_ini
    assert obs_fixer.get_active_profile_ini() == basic_ini


def test_rectracks_leitura_previa_e_aplicacao_6_2_1_preservando_basic_ini(tmp_path, monkeypatch):
    ini_original = (
        "; Comentario do usuario\r\n"
        "[General]\r\n"
        "Name=Meu Perfil\r\n"
        "\r\n"
        "[Output]\r\n"
        "Mode=Advanced\r\n"
        "\r\n"
        "[AdvOut]\r\n"
        "Encoder=obs_nvenc_h264_tex\r\n"
        "RecFormat2=mkv\r\n"
        "RecTracks=1\r\n"
        "RecBitrate=12000\r\n"
    )
    _base, _scene, basic_ini = _setup_obs_completo(tmp_path, monkeypatch, basic_ini_text=ini_original)

    estado = obs_panel.read_state()
    assert estado["profile_name"] == "Meu Perfil"
    assert estado["rec_tracks_now"] == 1
    assert estado["rec_tracks_new"] == 63
    assert estado["simple_mode_warning"] is None
    assert any(d["key"] == "profile_rec_tracks" for d in estado["diff"])

    # Layout 6 faixas -> RecTracks=63
    prev6 = obs_panel.preview("6", None, True)
    assert prev6["rec_tracks_now"] == 1 and prev6["rec_tracks_new"] == 63
    obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    texto6 = basic_ini.read_bytes().decode("utf-8")
    assert "RecTracks=63\r\n" in texto6
    assert "; Comentario do usuario\r\n" in texto6
    assert "Encoder=obs_nvenc_h264_tex\r\n" in texto6
    assert "RecFormat2=mkv\r\n" in texto6
    assert "RecBitrate=12000\r\n" in texto6
    assert "Mode=Advanced\r\n" in texto6

    # Layout 2 faixas -> RecTracks=3
    prev2 = obs_panel.preview("2", None, True)
    assert prev2["rec_tracks_now"] == 63 and prev2["rec_tracks_new"] == 3
    obs_panel.apply("2", None, True, prev2["base_hash"], confirm=True)
    assert "RecTracks=3\r\n" in basic_ini.read_bytes().decode("utf-8")

    # Layout 1 faixa -> RecTracks=1
    prev1 = obs_panel.preview("1", None, True)
    assert prev1["rec_tracks_now"] == 3 and prev1["rec_tracks_new"] == 1
    obs_panel.apply("1", None, True, prev1["base_hash"], confirm=True)
    assert "RecTracks=1\r\n" in basic_ini.read_bytes().decode("utf-8")


def test_rectype_ffmpeg_usa_ffaudiomixes(tmp_path, monkeypatch):
    ini_ffmpeg = "[Output]\nMode=Advanced\n\n[AdvOut]\nRecType=FFmpeg\nFFAudioMixes=1\n"
    _base, _scene, basic_ini = _setup_obs_completo(tmp_path, monkeypatch, basic_ini_text=ini_ffmpeg)
    estado = obs_panel.read_state()
    assert estado["profile"]["tracks_key"] == "FFAudioMixes"
    assert estado["rec_tracks_now"] == 1 and estado["rec_tracks_new"] == 63
    obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    texto = basic_ini.read_text(encoding="utf-8")
    assert "FFAudioMixes=63\n" in texto
    assert "RecType=FFmpeg\n" in texto


def test_modo_simples_retorna_aviso_sem_modificar_mode(tmp_path, monkeypatch):
    ini_simples = "[Output]\nMode=Simple\n\n[SimpleOutput]\nVBitrate=6000\n\n[AdvOut]\nRecTracks=1\n"
    _base, _scene, basic_ini = _setup_obs_completo(tmp_path, monkeypatch, basic_ini_text=ini_simples)

    estado = obs_panel.read_state()
    assert estado["simple_mode_warning"]
    assert "Modo Simples" in estado["simple_mode_warning"]
    assert "Avançado" in estado["simple_mode_warning"]

    prev = obs_panel.preview("6", None, True)
    assert prev["simple_mode_warning"] == estado["simple_mode_warning"]

    res = obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    assert res["changed"] is True
    assert res["simple_mode_warning"]
    texto = basic_ini.read_text(encoding="utf-8")
    assert "Mode=Simple\n" in texto
    assert "VBitrate=6000\n" in texto
    assert "RecTracks=63\n" in texto


def test_base_hash_detecta_alteracao_externa_no_basic_ini(tmp_path, monkeypatch):
    _base, _scene, basic_ini = _setup_obs_completo(
        tmp_path, monkeypatch, basic_ini_text="[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=1\n"
    )
    estado = obs_panel.read_state()
    basic_ini.write_text("[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=3\n", encoding="utf-8")
    with pytest.raises(obs_panel.ObsPanelError) as exc:
        obs_panel.apply("6", None, True, estado["base_hash"], confirm=True)
    assert exc.value.status == 409 and "mudou" in str(exc.value)


@pytest.mark.parametrize("erro_cls", [PermissionError, OSError])
def test_backup_conjunto_rollback_em_falha_no_basic_ini_e_undo(tmp_path, monkeypatch, erro_cls):
    ini_original = "[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=1\n"
    _base, scene_file, basic_ini = _setup_obs_completo(tmp_path, monkeypatch, basic_ini_text=ini_original)
    cena_original = scene_file.read_text(encoding="utf-8")

    # 1) Falha ao gravar basic.ini reverte a cena imediatamente e retorna 409
    real_write = obs_fixer.atomic_write_text

    def falhar_no_basic_ini(target, text, encoding="utf-8"):
        if target == basic_ini:
            raise erro_cls("falha simulada no basic.ini")
        return real_write(target, text, encoding)

    monkeypatch.setattr(obs_fixer, "atomic_write_text", falhar_no_basic_ini)
    with pytest.raises(obs_panel.ObsPanelError) as exc:
        obs_panel.apply("6", None, True, "", confirm=True)
    assert exc.value.status == 409
    assert scene_file.read_text(encoding="utf-8") == cena_original
    assert basic_ini.read_text(encoding="utf-8") == ini_original

    # 2) Aplicação bem-sucedida cria backup conjunto e undo restaura ambos
    monkeypatch.setattr(obs_fixer, "atomic_write_text", real_write)
    res = obs_panel.apply("6", None, True, "", confirm=True)
    assert res["changed"] is True
    assert (obs_fixer.OBS_BACKUP_DIR / res["backup"]).is_file()
    assert (obs_fixer.OBS_BACKUP_DIR / res["profile_backup"]).is_file()
    assert scene_file.read_text(encoding="utf-8") != cena_original
    assert "RecTracks=63\n" in basic_ini.read_text(encoding="utf-8")

    obs_panel.undo(confirm=True)
    assert scene_file.read_text(encoding="utf-8") == cena_original
    assert basic_ini.read_text(encoding="utf-8") == ini_original


def test_colecao_com_colchetes_mantem_can_undo_e_restaura_cena_e_perfil(tmp_path, monkeypatch):
    ini_original = "[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=1\n"
    _base, scene_file, basic_ini = _setup_obs_completo(
        tmp_path,
        monkeypatch,
        scene_name="Jogos [4K].json",
        profile_dir="Perfil [4K]",
        profile_display="Perfil [4K]",
        basic_ini_text=ini_original,
        use_global_ini=True,
    )
    cena_original = scene_file.read_text(encoding="utf-8")

    estado_inicial = obs_panel.read_state()
    assert estado_inicial["scene_name"] == "Jogos [4K].json"
    assert estado_inicial["can_undo"] is False

    res = obs_panel.apply("6", None, True, estado_inicial["base_hash"], confirm=True)
    assert res["changed"] is True
    assert obs_panel.read_state()["can_undo"] is True

    obs_panel.undo(confirm=True)
    assert scene_file.read_text(encoding="utf-8") == cena_original
    assert basic_ini.read_text(encoding="utf-8") == ini_original


def test_is_obs_running_detecta_obs64_e_obs32_via_toolhelp32_sem_tasklist(monkeypatch):
    import ctypes
    import os
    from types import SimpleNamespace

    from app import windows_probe as wp

    class _OsNT:
        name = "nt"

        def __getattr__(self, attr):
            return getattr(os, attr)

    class _OsPosix:
        name = "posix"

        def __getattr__(self, attr):
            return getattr(os, attr)

    def _make_toolhelp_mock(processes: list[tuple[int, str]], snapshot_handle: int = 555):
        closed: list[int] = []
        state = {"idx": 0}

        def CreateToolhelp32Snapshot(_flags, _pid):
            state["idx"] = 0
            return snapshot_handle

        def Process32FirstW(handle, entry_ptr):
            if handle != snapshot_handle or not processes:
                return 0
            entry = entry_ptr._obj
            assert entry.dwSize == ctypes.sizeof(entry)
            entry.th32ProcessID, entry.szExeFile = processes[0]
            state["idx"] = 1
            return 1

        def Process32NextW(handle, entry_ptr):
            idx = state["idx"]
            if handle != snapshot_handle or idx >= len(processes):
                return 0
            entry = entry_ptr._obj
            entry.th32ProcessID, entry.szExeFile = processes[idx]
            state["idx"] = idx + 1
            return 1

        def CloseHandle(handle):
            closed.append(handle)
            return 1

        kernel32 = SimpleNamespace(
            CreateToolhelp32Snapshot=CreateToolhelp32Snapshot,
            Process32FirstW=Process32FirstW,
            Process32NextW=Process32NextW,
            CloseHandle=CloseHandle,
        )
        return SimpleNamespace(kernel32=kernel32), closed

    monkeypatch.setattr(wp, "os", _OsNT())
    monkeypatch.setattr(
        "subprocess.run",
        lambda *a, **kw: (_ for _ in ()).throw(AssertionError("tasklist não deve ser chamado")),
    )

    # 1) Detecta obs64.exe (case-insensitive)
    windll_64, closed_64 = _make_toolhelp_mock([(101, "explorer.exe"), (202, "OBS64.exe")])
    monkeypatch.setattr(wp.ctypes, "windll", windll_64, raising=False)
    assert obs_panel._is_obs_running() is True
    assert 555 in closed_64

    # 2) Detecta obs32.exe
    windll_32, closed_32 = _make_toolhelp_mock([(101, "explorer.exe"), (303, "obs32.exe")])
    monkeypatch.setattr(wp.ctypes, "windll", windll_32, raising=False)
    assert obs_panel._is_obs_running() is True
    assert 555 in closed_32

    # 3) Retorna False quando o OBS não está rodando
    windll_none, closed_none = _make_toolhelp_mock([(101, "explorer.exe"), (404, "discord.exe")])
    monkeypatch.setattr(wp.ctypes, "windll", windll_none, raising=False)
    assert obs_panel._is_obs_running() is False
    assert 555 in closed_none

    # 4) Handle inválido retorna False sem fechar handle inválido
    windll_inv, closed_inv = _make_toolhelp_mock([], snapshot_handle=wp.INVALID_HANDLE_VALUE)
    monkeypatch.setattr(wp.ctypes, "windll", windll_inv, raising=False)
    assert obs_panel._is_obs_running() is False
    assert closed_inv == []

    # 5) Fora do Windows retorna False sem erro
    monkeypatch.setattr(wp, "os", _OsPosix())
    assert obs_panel._is_obs_running() is False


def test_infer_current_layout_e_read_state_preservam_layout_aplicado(tmp_path, monkeypatch):
    ini_original = "[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=1\n"
    _base, scene_file, basic_ini = _setup_obs_completo(tmp_path, monkeypatch, basic_ini_text=ini_original)

    # Cena crua com mixers: 255 continua com default_layout == "6"
    estado_cru = obs_panel.read_state()
    assert estado_cru["default_layout"] == "6"
    assert estado_cru["diff"]

    # Aplicar 2 faixas -> read_state retorna default_layout == "2" e diff vazio
    obs_panel.apply("2", None, True, estado_cru["base_hash"], confirm=True)
    estado_2 = obs_panel.read_state()
    assert estado_2["default_layout"] == "2"
    assert estado_2["diff"] == []
    assert estado_2["rec_tracks_now"] == 3 and estado_2["rec_tracks_new"] == 3

    # Aplicar 1 faixa -> read_state retorna default_layout == "1" e diff vazio
    obs_panel.apply("1", None, True, estado_2["base_hash"], confirm=True)
    estado_1 = obs_panel.read_state()
    assert estado_1["default_layout"] == "1"
    assert estado_1["diff"] == []
    assert estado_1["rec_tracks_now"] == 1 and estado_1["rec_tracks_new"] == 1

    # Aplicar 6 faixas -> read_state retorna default_layout == "6" e diff vazio
    obs_panel.apply("6", None, True, estado_1["base_hash"], confirm=True)
    estado_6 = obs_panel.read_state()
    assert estado_6["default_layout"] == "6"
    assert estado_6["diff"] == []
    assert estado_6["rec_tracks_now"] == 63 and estado_6["rec_tracks_new"] == 63

    # Configuração mista (cena em 6, basic.ini em 3) volta ao padrão "6"
    basic_ini.write_text("[Output]\nMode=Advanced\n\n[AdvOut]\nRecTracks=3\n", encoding="utf-8")
    data = json.loads(scene_file.read_text(encoding="utf-8"))
    assert obs_panel.infer_current_layout(data, basic_ini) == "6"

    # Sem fontes gerenciadas também usa padrão "6"
    assert (
        obs_panel.infer_current_layout(
            {"sources": [{"name": "Música", "id": "ffmpeg_source", "mixers": 1}]},
            None,
        )
        == "6"
    )


def test_read_state_sem_profile_ini_infere_layout_2_e_1(obs_dir):
    assert obs_panel.read_state()["default_layout"] == "6"

    obs_panel.apply("2", None, True, "", confirm=True)
    estado_2 = obs_panel.read_state()
    assert estado_2["default_layout"] == "2"
    assert estado_2["diff"] == []

    obs_panel.apply("1", None, True, "", confirm=True)
    estado_1 = obs_panel.read_state()
    assert estado_1["default_layout"] == "1"
    assert estado_1["diff"] == []


def test_preview_api_retorna_obs_running(obs_dir, monkeypatch):
    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})

    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: False)
    res_false = client.post("/api/obs/preview", json={"layout": "6", "roles": {}, "add_filters": True})
    assert res_false.status_code == 200
    assert res_false.json()["obs_running"] is False

    monkeypatch.setattr(obs_panel, "_is_obs_running", lambda: True)
    res_true = client.post("/api/obs/preview", json={"layout": "2", "roles": {}, "add_filters": True})
    assert res_true.status_code == 200
    assert res_true.json()["obs_running"] is True


def test_preview_usa_sonda_local_sem_chamar_obs_fixer(obs_dir, monkeypatch):
    def _nao_chamar_obs_fixer():
        raise AssertionError("preview() não deve chamar obs_fixer._is_obs_running()")

    chamadas: list[bool] = []

    def _sonda_local_falsa():
        chamadas.append(False)
        return False

    def _sonda_local_verdadeira():
        chamadas.append(True)
        return True

    monkeypatch.setattr(obs_fixer, "_is_obs_running", _nao_chamar_obs_fixer)

    monkeypatch.setattr(obs_panel, "_is_obs_running", _sonda_local_falsa)
    prev_false = obs_panel.preview("6", None, True)
    assert prev_false["obs_running"] is False

    monkeypatch.setattr(obs_panel, "_is_obs_running", _sonda_local_verdadeira)
    prev_true = obs_panel.preview("2", None, True)
    assert prev_true["obs_running"] is True

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    res_api = client.post("/api/obs/preview", json={"layout": "2", "roles": {}, "add_filters": True})
    assert res_api.status_code == 200
    assert res_api.json()["obs_running"] is True
    assert chamadas == [False, True, True]


def test_obs_js_preserva_feedback_ok_e_destrava_apply_em_node():
    import subprocess
    from pathlib import Path

    obs_js_path = Path(__file__).resolve().parent.parent / "app" / "static" / "obs.js"
    node_script = f"""
const fs = require("fs");
const assert = require("assert");
const vm = require("vm");

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

class El {{
    constructor(tag, id = "") {{
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.className = "";
        this.hidden = false;
        this.disabled = false;
        this.checked = false;
        this.value = "";
        this.textContent = "";
        this.dataset = {{}};
        this.attrs = {{}};
        this.listeners = {{}};
        this.children = [];
        this.parentNode = null;
        this._innerHTML = "";
    }}
    setAttribute(k, v) {{ this.attrs[k] = String(v); }}
    addEventListener(ev, fn) {{
        this.listeners[ev] = this.listeners[ev] || [];
        this.listeners[ev].push(fn);
    }}
    dispatch(ev) {{
        for (const fn of this.listeners[ev] || []) fn({{ target: this }});
    }}
    appendChild(child) {{
        child.parentNode = this;
        this.children.push(child);
        return child;
    }}
    insertBefore(node, ref) {{
        node.parentNode = this;
        const idx = this.children.indexOf(ref);
        if (idx >= 0) this.children.splice(idx, 0, node);
        else this.children.push(node);
        return node;
    }}
    get nextSibling() {{
        if (!this.parentNode) return null;
        const idx = this.parentNode.children.indexOf(this);
        return idx >= 0 ? this.parentNode.children[idx + 1] || null : null;
    }}
    get innerHTML() {{ return this._innerHTML; }}
    set innerHTML(val) {{
        this._innerHTML = String(val);
        if (this.id === "obs-modal") registerModalElements();
        if (this.id === "obs-body") parseBodyHtml(this._innerHTML);
    }}
}}

const byId = new Map();
let bodyRadios = [];
let bodySelects = [];
let bodyNewCells = new Map();

function reg(el) {{
    if (el.id) byId.set(el.id, el);
    return el;
}}

function registerModalElements() {{
    for (const id of ["obs-close", "obs-cancel", "obs-apply", "obs-undo", "obs-body", "obs-feedback"]) {{
        if (!byId.has(id)) reg(new El("div", id));
    }}
    byId.get("obs-feedback").hidden = true;
    byId.get("obs-undo").hidden = true;
}}

function parseBodyHtml(html) {{
    bodyRadios = [];
    bodySelects = [];
    bodyNewCells = new Map();
    for (const id of ["obs-running-warn", "obs-recheck", "obs-mode-warn", "obs-filters", "obs-diff"]) {{
        byId.delete(id);
    }}
    const warnMatch = html.match(/<div id="obs-running-warn"([^>]*)>/);
    if (warnMatch) {{
        const w = reg(new El("div", "obs-running-warn"));
        w.hidden = /\\bhidden\\b/.test(warnMatch[1]);
    }}
    if (html.includes('id="obs-recheck"')) reg(new El("button", "obs-recheck"));
    const modeMatch = html.match(/<p id="obs-mode-warn"([^>]*)>/);
    if (modeMatch) {{
        const mw = reg(new El("p", "obs-mode-warn"));
        mw.hidden = /\\bhidden\\b/.test(modeMatch[1]);
    }}
    const filtMatch = html.match(/<input type="checkbox" id="obs-filters"([^>]*)>/);
    if (filtMatch) {{
        const f = reg(new El("input", "obs-filters"));
        f.checked = /\\bchecked\\b/.test(filtMatch[1]);
    }}
    if (html.includes('id="obs-diff"')) reg(new El("div", "obs-diff"));

    for (const m of html.matchAll(/<input type="radio" name="obs-layout" value="([^"]+)"([^>]*)>/g)) {{
        const r = new El("input");
        r.value = m[1];
        r.checked = /\\bchecked\\b/.test(m[2]);
        bodyRadios.push(r);
    }}
    for (const m of html.matchAll(/<select data-key="([^"]+)"[^>]*>([\\s\\S]*?)<\\/select>/g)) {{
        const s = new El("select");
        s.dataset.key = m[1];
        const opt = m[2].match(/<option value="([^"]+)"[^>]*\\bselected\\b/);
        s.value = opt ? opt[1] : "";
        bodySelects.push(s);
    }}
    for (const m of html.matchAll(/data-new-for="([^"]+)"/g)) {{
        bodyNewCells.set(m[1], new El("td"));
    }}
}}

const rootContainer = new El("div", "root");
const openHost = reg(new El("button", "btn-open-fila"));
openHost.className = "btn-secondary";
rootContainer.appendChild(openHost);

const docListeners = {{}};
const document = {{
    body: new El("body"),
    getElementById: (id) => byId.get(id) || null,
    createElement: (tag) => new El(tag),
    addEventListener: (ev, fn) => {{
        docListeners[ev] = docListeners[ev] || [];
        docListeners[ev].push(fn);
    }},
    querySelector: (sel) => {{
        if (sel === '#obs-body input[name="obs-layout"]:checked') {{
            return bodyRadios.find((r) => r.checked) || null;
        }}
        const m = sel.match(/^#obs-body \\[data-new-for="(.+)"\\]$/);
        if (m) return bodyNewCells.get(m[1]) || null;
        return null;
    }},
    querySelectorAll: (sel) => {{
        if (sel === "#obs-body select[data-key]") return bodySelects;
        if (sel === "#obs-body [data-new-for]") return Array.from(bodyNewCells.values());
        return [];
    }},
}};
const origBodyAppend = document.body.appendChild.bind(document.body);
document.body.appendChild = (el) => {{
    reg(el);
    return origBodyAppend(el);
}};
const origRootInsert = rootContainer.insertBefore.bind(rootContainer);
rootContainer.insertBefore = (node, ref) => {{
    reg(node);
    return origRootInsert(node, ref);
}};

let feedbackState = {{ msg: "", kind: "" }};
let serverObsRunning = true;
let serverLayout = "6";
let serverHash = "hash-1";
let serverDiff = [{{ name: "Mic/Aux", role_label: "Meu microfone", changes: ["vai de faixas 1 a 6 para faixas 1 e 2"] }}];
let failNextPreview = false;
let stateCalls = 0;
let lastApplyPayload = null;

function makeState() {{
    return {{
        found: true,
        scene_name: "Cenas_Teste.json",
        profile_name: "Meu Perfil",
        base_hash: serverHash,
        obs_running: serverObsRunning,
        can_undo: true,
        default_layout: serverLayout,
        simple_mode_warning: null,
        layouts: [
            {{ id: "6", label: "6 faixas", help: "6" }},
            {{ id: "2", label: "2 faixas", help: "2" }},
            {{ id: "1", label: "1 faixa", help: "1" }},
        ],
        roles: [
            {{ id: "mic", label: "Meu microfone" }},
            {{ id: "discord", label: "Discord" }},
            {{ id: "keep", label: "Não mexer" }},
        ],
        sources: [
            {{ key: "AuxAudioDevice1", name: "Mic/Aux", role: "mic", tracks_now: [1, 2, 3, 4, 5, 6] }},
            {{ key: "s0", name: "Discord", role: "discord", tracks_now: [1, 2, 3, 4, 5, 6] }},
        ],
        diff: serverDiff,
    }};
}}

const sandbox = {{
    document,
    setTimeout,
    clearTimeout,
    console,
    escapeHtml: (s) => String(s ?? ""),
    formatApiError: (e) => e.message || String(e),
    openDialogModal: () => {{}},
    closeDialog: () => {{}},
    confirmDialog: async () => true,
    showInlineFeedback: (id, msg, kind = "info") => {{
        const el = byId.get(id);
        if (el) {{
            el.hidden = !msg;
            el.textContent = msg || "";
        }}
        feedbackState = {{ msg: msg || "", kind: msg ? kind : "" }};
    }},
    apiJson: async (url, method = "GET", payload = null) => {{
        if (url === "/api/obs/state") {{
            stateCalls += 1;
            return makeState();
        }}
        if (url === "/api/obs/preview") {{
            if (failNextPreview) {{
                failNextPreview = false;
                throw new Error("Falha temporária na prévia");
            }}
            return {{
                plan: [{{ key: "AuxAudioDevice1", tracks_new: payload.layout === "1" ? [1] : [1, 2] }}],
                diff: serverDiff,
                base_hash: "hash-preview-nao-deve-sobrescrever",
                obs_running: serverObsRunning,
                simple_mode_warning: null,
            }};
        }}
        if (url === "/api/obs/apply") {{
            lastApplyPayload = payload;
            serverLayout = payload.layout;
            serverDiff = [];
            serverHash = "hash-pos-apply";
            return {{ success: true, changed: true, message: "Pronto. Cópia salva." }};
        }}
        if (url === "/api/obs/undo") {{
            serverLayout = "6";
            serverDiff = [{{ name: "Mic/Aux", role_label: "Meu microfone", changes: ["vai mudar"] }}];
            serverHash = "hash-pos-undo";
            return {{ success: true, message: "A configuração anterior do OBS foi restaurada." }};
        }}
        throw new Error("Rota inesperada: " + url);
    }},
}};

vm.runInNewContext(fs.readFileSync({json.dumps(str(obs_js_path))}, "utf8"), sandbox);

(async () => {{
    // 1. Inicializa botão e abre modal com OBS rodando
    for (const fn of docListeners["DOMContentLoaded"] || []) fn();
    const openBtn = byId.get("btn-open-obs");
    assert(openBtn, "btn-open-obs deveria existir");
    openBtn.dispatch("click");
    await sleep(220);

    assert.strictEqual(byId.get("obs-running-warn").hidden, false, "aviso de OBS aberto deveria estar visível");
    assert.strictEqual(byId.get("obs-apply").disabled, true, "obs-apply deveria estar travado com OBS aberto");

    // 2. Usuário altera escolhas (layout 2, Discord -> keep, filtros desligados) com OBS ainda aberto
    for (const r of bodyRadios) r.checked = r.value === "2";
    bodySelects.find((s) => s.dataset.key === "s0").value = "keep";
    byId.get("obs-filters").checked = false;
    byId.get("obs-body").dispatch("change");
    await sleep(220);

    // 3. Usuário fecha o OBS e clica em "Verificar de novo"
    serverObsRunning = false;
    serverHash = "hash-2-apos-fechar-obs";
    const callsBefore = stateCalls;
    byId.get("obs-recheck").dispatch("click");
    await sleep(80);

    assert.strictEqual(stateCalls, callsBefore + 1, "Verificar de novo deveria chamar GET /api/obs/state");
    assert.strictEqual(byId.get("obs-running-warn").hidden, true, "aviso de OBS aberto deveria sumir");
    assert.strictEqual(byId.get("obs-apply").disabled, false, "obs-apply deveria destravar");
    // Escolhas preservadas
    assert.strictEqual(bodyRadios.find((r) => r.checked).value, "2", "layout escolhido deveria ser preservado");
    assert.strictEqual(bodySelects.find((s) => s.dataset.key === "s0").value, "keep", "função editada deveria ser preservada");
    assert.strictEqual(byId.get("obs-filters").checked, false, "checkbox de filtros deveria ser preservado");

    // 4. Aplicar layout 2: envia base_hash atualizado pelo recheck e mantém feedback ok após 150 ms
    byId.get("obs-apply").dispatch("click");
    await sleep(250);
    assert.strictEqual(lastApplyPayload.base_hash, "hash-2-apos-fechar-obs", "apply deveria usar base_hash atualizado no recheck");
    assert.strictEqual(feedbackState.kind, "ok", "aviso ok após apply deveria permanecer após debounce de 150 ms");
    assert(feedbackState.msg.includes("Pronto. Cópia salva."), "mensagem ok deveria continuar visível");
    assert.strictEqual(bodyRadios.find((r) => r.checked).value, "2", "rádio deveria continuar em 2 faixas");
    assert.strictEqual(byId.get("obs-diff").textContent, "Nada a mudar: o OBS já está assim.");

    // 5. Desfazer: mantém feedback ok após debounce de 150 ms
    byId.get("obs-undo").dispatch("click");
    await sleep(250);
    assert.strictEqual(feedbackState.kind, "ok", "aviso ok após undo deveria permanecer após debounce de 150 ms");
    assert(feedbackState.msg.includes("restaurada"), "mensagem de restauração deveria continuar visível");

    // 6. Editar um campo depois de undo limpa o aviso ok
    for (const r of bodyRadios) r.checked = r.value === "1";
    byId.get("obs-body").dispatch("change");
    await sleep(220);
    assert.strictEqual(feedbackState.msg, "", "editar um campo deveria limpar o aviso ok anterior");

    // 7. Erro de prévia é limpo quando uma prévia seguinte tem sucesso
    failNextPreview = true;
    byId.get("obs-body").dispatch("change");
    await sleep(220);
    assert.strictEqual(feedbackState.kind, "error", "erro de prévia deveria aparecer");
    byId.get("obs-body").dispatch("change");
    await sleep(220);
    assert.strictEqual(feedbackState.msg, "", "erro de prévia superado deveria ser limpo");

    // 8. runPreview() atualiza obs_running sem sobrescrever base_hash
    serverObsRunning = true;
    byId.get("obs-body").dispatch("change");
    await sleep(220);
    assert.strictEqual(byId.get("obs-running-warn").hidden, false, "runPreview deveria reexibir aviso quando OBS abre");
    assert.strictEqual(byId.get("obs-apply").disabled, true, "runPreview deveria travar apply quando OBS abre");
    serverObsRunning = false;
    byId.get("obs-body").dispatch("change");
    await sleep(220);
    assert.strictEqual(byId.get("obs-running-warn").hidden, true, "runPreview deveria ocultar aviso quando OBS fecha");
    assert.strictEqual(byId.get("obs-apply").disabled, false, "runPreview deveria destravar apply quando OBS fecha");
    byId.get("obs-apply").dispatch("click");
    await sleep(220);
    assert.strictEqual(lastApplyPayload.base_hash, "hash-pos-undo", "runPreview não deveria sobrescrever state.base_hash");
}})().catch((err) => {{
    console.error(err);
    process.exit(1);
}});
"""
    res = subprocess.run(
        ["node"],
        input=node_script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert res.returncode == 0, f"Falha no teste Node.js de obs.js:\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
