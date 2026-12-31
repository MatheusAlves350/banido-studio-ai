"""Erros em linguagem simples (item E6): cada erro conhecido gera a mensagem esperada e o original é mantido."""

import uuid

import pytest
from fastapi.testclient import TestClient

from app import friendly_errors
from app.friendly_errors import explain, friendly_text, REGRAS
from app.main import app, API_AUTH_TOKEN
from app.database import update_video_progress


EXEMPLOS = {
    "sem_memoria_gpu": "RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB",
    "sem_espaco_disco": "OSError: [Errno 28] No space left on device",
    "ffmpeg_ausente": "FileNotFoundError: ffmpeg não encontrado no PATH",
    "mkvtoolnix_ausente": "mkvpropedit não encontrado nos caminhos padrão",
    "porta_ocupada": "OSError: [WinError 10048] Only one usage of each socket address",
    "arquivo_em_uso": "PermissionError: [WinError 32] O arquivo está sendo usado por outro processo",
    "video_ausente": "Arquivo MKV não encontrado no disco: E:/OBS/a.mkv",
    "video_fora_do_banco": "Vídeo #7 não encontrado no banco de dados.",
    "sem_audio": "O vídeo 'a.mkv' não possui nenhuma faixa de áudio.",
    "sem_transcricao": "Este vídeo ainda não possui transcrição salva. Execute o Processamento Completo primeiro.",
    "chave_ia_invalida": "Falha na etapa da IA Gemini (x): 400 API key not valid. Please pass a valid API key.",
    "chave_ia_ausente": "Chave da API NVIDIA NIM não configurada.",
    "limite_ia": "Falha na etapa da IA Gemini (x): 429 RESOURCE_EXHAUSTED",
    "rede": "httpx.ConnectError: getaddrinfo failed",
    "modelo_nao_baixou": "huggingface_hub.errors.LocalEntryNotFoundError: cached snapshot",
    "erro_resposta_claude": "Erro ao interpretar resposta do Claude: Expecting value: line 1 column 1 (char 0)",
    "resposta_ia_invalida": "Resposta vazia recebida da IA.",
    "erro_obs": "Não consegui ler a configuração do OBS: JSONDecodeError",
    "erro_banco_vozes": "Erro ao recalcular banco de vozes: subprocess exited with code 1",
    "falha_mkvpropedit": "mkvpropedit falhou: Error: The file could not be opened",
    "falha_ffmpeg": "FFmpeg falhou ao extrair faixas (código 1): Invalid data",
    "seletor_pastas": "Seletor de pastas retornou código 1.",
    "falha_gravacao_arquivo": "Não foi possível salvar o glossário: Read-only file system",
    "worker_caiu": "Processo worker encerrou abruptamente (código 3221226505). Verifique o log.",
    "interrompido": "Processamento anterior interrompido (checkpoint em disco preservado). Clique em Processar para retomar.",
    "cancelado": "Cancelado pelo usuário",
}


def test_todo_codigo_da_tabela_tem_exemplo_de_teste():
    # Quem acrescentar uma regra precisa acrescentar o exemplo aqui, senão este teste avisa.
    assert {r[0] for r in REGRAS} == set(EXEMPLOS)


@pytest.mark.parametrize("codigo,texto", EXEMPLOS.items())
def test_cada_erro_conhecido_gera_a_mensagem_esperada(codigo, texto):
    info = explain(texto)
    assert info["known"] is True
    assert info["code"] == codigo
    assert info["what"] and info["todo"]
    assert "{" not in info["what"] + info["todo"]


def test_erro_original_continua_disponivel_sem_o_prefixo_do_programa():
    info = explain("Erro: CUDA out of memory em bloco 3")
    assert info["technical"] == "CUDA out of memory em bloco 3"
    info = explain("Aviso (transcrição e .SRT preservados!): Erro: RuntimeError boom")
    assert info["technical"] == "RuntimeError boom"


def test_erro_desconhecido_cai_na_mensagem_generica_com_relatorio():
    info = explain("falha estranha xyz")
    assert info["known"] is False and info["code"] == "desconhecido"
    assert info["report"] is True
    assert info["technical"] == "falha estranha xyz"
    assert explain("")["known"] is False and explain(None)["technical"] == ""


def test_mensagens_de_disco_e_porta_trazem_os_valores():
    disco = explain("No space left on device")
    assert str(friendly_errors.TEMP_DIR) in disco["todo"]
    assert str(friendly_errors.SERVER_PORT) in explain("address already in use")["what"]


def test_codigos_http_so_valem_perto_de_palavras_de_erro():
    assert explain("Extraídos 4290 quadros")["known"] is False
    assert explain("HTTP 429 Too Many Requests")["code"] == "limite_ia"


def test_friendly_text_junta_o_que_houve_e_o_que_fazer():
    txt = friendly_text("CUDA out of memory")
    assert txt.startswith("A placa de vídeo ficou sem memória.")


def test_detalhes_do_video_com_erro_trazem_a_explicacao(tmp_path):
    from app.database import get_connection

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    nome = f"e6_{uuid.uuid4().hex[:8]}.mkv"  # nome novo a cada execução: o banco de teste persiste
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status) VALUES (?, ?, 'unprocessed')",
        (nome, str(tmp_path / nome)),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    update_video_progress(vid, "Erro: CUDA out of memory", 0.0, "error")
    data = client.get(f"/api/video/{vid}?include_data=false").json()
    assert data["error_info"]["code"] == "sem_memoria_gpu"
    assert data["error_info"]["technical"] == "CUDA out of memory"


def test_erro_de_disco_identifica_pasta_e_espaco_do_volume_afetado(monkeypatch, tmp_path):
    from collections import namedtuple
    from pathlib import Path

    Uso = namedtuple("Uso", "total used free")
    obs_dir = tmp_path / "obs"
    clips_dir = tmp_path / "cortes"
    temp_dir = tmp_path / "temp"
    for d in (obs_dir, clips_dir, temp_dir):
        d.mkdir()

    monkeypatch.setattr(friendly_errors, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(friendly_errors, "CLIPS_DIR", clips_dir)
    monkeypatch.setattr(friendly_errors, "TEMP_DIR", temp_dir)

    free_map = {
        str(obs_dir): int(1.2 * (1024**3)),
        str(clips_dir): int(3.4 * (1024**3)),
        str(temp_dir): int(50.0 * (1024**3)),
    }
    monkeypatch.setattr(
        friendly_errors.shutil,
        "disk_usage",
        lambda p: Uso(100 * (1024**3), 0, free_map[str(p)]),
    )

    info_obs = explain(f"OSError: [Errno 28] No space left on device: '{obs_dir / 'live.mkv'}'")
    assert info_obs["code"] == "sem_espaco_disco"
    assert str(obs_dir) in info_obs["todo"]
    assert "1,2 GB" in info_obs["todo"]

    info_clips = explain(f"No space left on device ao salvar {clips_dir / 'corte1.mp4'}")
    assert info_clips["code"] == "sem_espaco_disco"
    assert str(clips_dir) in info_clips["todo"]
    assert "3,4 GB" in info_clips["todo"]

    # Fallback padrão continua sendo TEMP_DIR quando o erro não cita diretório
    info_default = explain("OSError: [Errno 28] No space left on device")
    assert str(temp_dir) in info_default["todo"]
    assert "50,0 GB" in info_default["todo"]

    # Detecção por letra de unidade Windows
    win_obs = Path(r"E:\OBS\Gravacoes")
    win_clips = Path(r"D:\Cortes")
    win_temp = Path(r"C:\Temp\BanidoStudioTemp")
    monkeypatch.setattr(friendly_errors, "OBS_RECORDINGS_DIR", win_obs)
    monkeypatch.setattr(friendly_errors, "CLIPS_DIR", win_clips)
    monkeypatch.setattr(friendly_errors, "TEMP_DIR", win_temp)
    win_free = {
        str(win_obs): int(0.8 * (1024**3)),
        str(win_clips): int(2.5 * (1024**3)),
        str(win_temp): int(80.0 * (1024**3)),
    }
    monkeypatch.setattr(
        friendly_errors.shutil,
        "disk_usage",
        lambda p: Uso(100 * (1024**3), 0, win_free[str(p)]),
    )

    info_win = explain(r"[WinError 112] There is not enough space on the disk: 'E:\outro_arquivo.mkv'")
    assert str(win_obs) in info_win["todo"]
    assert "0,8 GB" in info_win["todo"]


def _inserir_video_teste(tmp_path, prefixo="rst"):
    from app.database import get_connection

    nome = f"{prefixo}_{uuid.uuid4().hex[:8]}.mkv"
    conn = get_connection()
    conn.execute(
        "INSERT INTO videos (filename, file_path, status) VALUES (?, ?, 'unprocessed')",
        (nome, str(tmp_path / nome)),
    )
    conn.commit()
    vid = conn.execute("SELECT id FROM videos WHERE filename=?", (nome,)).fetchone()[0]
    conn.close()
    return vid


def test_reset_video_com_erro_preserva_checkpoint_quando_ha_video_data(tmp_path):
    import json
    from app.database import get_connection, get_video_by_id, has_video_data

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    vid = _inserir_video_teste(tmp_path, "rst_com_dados")
    conn = get_connection()
    conn.execute(
        "INSERT OR REPLACE INTO video_data (video_id, data_json) VALUES (?, ?)",
        (vid, json.dumps({"segments": [{"start": 0.0, "end": 2.5, "text": "Fala salva"}]})),
    )
    conn.commit()
    conn.close()
    update_video_progress(vid, "Erro: 429 RESOURCE_EXHAUSTED", 0.0, "error")

    detalhes_erro = client.get(f"/api/video/{vid}?include_data=false").json()
    assert detalhes_erro["has_video_data"] is True
    assert detalhes_erro["error_info"]["code"] == "limite_ia"

    detalhes_completo = client.get(f"/api/video/{vid}?include_data=true").json()
    assert detalhes_completo["has_video_data"] is True

    resp = client.post(f"/api/reset/{vid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["cancelled_job_id"] is None
    assert "transcrição salva restaurada" in body["message"]

    atual = get_video_by_id(vid, include_data=True)
    assert atual is not None
    assert atual["status"] == "completed"
    assert atual["progress_pct"] == 1.0
    assert "Re-analisar só com IA" in (atual["progress_msg"] or "")
    assert has_video_data(vid) is True
    assert atual["data"]["segments"][0]["text"] == "Fala salva"


def test_reset_video_com_erro_sem_video_data_volta_para_unprocessed(tmp_path):
    from app.database import get_video_by_id, has_video_data

    client = TestClient(app, headers={"X-Banido-Token": API_AUTH_TOKEN})
    vid = _inserir_video_teste(tmp_path, "rst_sem_dados")
    update_video_progress(vid, "Erro: CUDA out of memory", 0.0, "error")

    detalhes_erro = client.get(f"/api/video/{vid}?include_data=false").json()
    assert detalhes_erro["has_video_data"] is False
    assert detalhes_erro["error_info"]["code"] == "sem_memoria_gpu"

    resp = client.post(f"/api/reset/{vid}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["cancelled_job_id"] is None
    assert "resetado com sucesso" in body["message"]

    atual = get_video_by_id(vid, include_data=False)
    assert atual is not None
    assert atual["status"] == "unprocessed"
    assert atual["progress_pct"] == 0.0
    assert has_video_data(vid) is False


def test_erro_resposta_claude_usa_linguagem_simples():
    info = explain("Erro ao interpretar resposta do Claude: Expecting value")
    assert info["code"] == "erro_resposta_claude"
    assert "bloco JSON inteiro" not in info["todo"]
    assert "resposta completa do Claude" in info["todo"]


def test_explain_nao_falha_quando_os_name_simulado_como_nt(monkeypatch, tmp_path):
    import os

    temp_simulado = str(tmp_path / "banido_temp_simulado")
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(friendly_errors, "TEMP_DIR", temp_simulado)
    info_generico = explain("Já existe uma janela de seleção de pasta aberta.")
    assert info_generico["known"] is False
    info_disco = explain("OSError: [Errno 28] No space left on device")
    assert info_disco["code"] == "sem_espaco_disco"
    assert temp_simulado in info_disco["todo"]


def test_explain_cobre_ffprobe_ausente_e_falha() -> None:
    for msg in (
        "ffprobe não encontrado",
        "ffprobe not found",
        "No such file or directory: 'ffprobe'",
        "[WinError 2] O sistema não pode encontrar o arquivo especificado: 'ffprobe'",
        "'ffprobe' is not recognized as an internal or external command",
    ):
        info = explain(msg)
        assert info["code"] == "ffmpeg_ausente", msg
        assert info["known"] is True
        assert info["what"] and info["todo"]

    for msg in (
        "ffprobe falhou (código 1): Invalid data found",
        "Falha ao inspecionar MKV com ffprobe: timeout",
        "ffprobe exited with code 1",
        "[matroska,webm @ 0x7f] Invalid data found when processing input",
        "Conversion failed!",
    ):
        info = explain(msg)
        assert info["code"] == "falha_ffmpeg", msg
        assert info["known"] is True
        assert info["what"] and info["todo"]


def test_explain_cobre_seletor_pastas_mkvpropedit_e_gravacao() -> None:
    info_picker = explain("Seletor de pastas retornou código 1: COMError")
    assert info_picker["code"] == "seletor_pastas"
    assert info_picker["known"] is True

    info_mkv = explain("mkvpropedit falhou: Error: The file could not be opened")
    assert info_mkv["code"] == "falha_mkvpropedit"
    assert info_mkv["known"] is True

    info_ro = explain("OSError: [Errno 30] Read-only file system")
    assert info_ro["code"] == "falha_gravacao_arquivo"
    assert info_ro["known"] is True
