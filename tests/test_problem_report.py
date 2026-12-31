"""F3: relatório de problema (.zip). Sem GPU, sem modelos e sem rede."""

import io
import os
import re
import time
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

import app.database as db
import app.problem_report as pr

CHAVE_GOOGLE = "AIzaSyChaveSecretaDeTeste1234567890abcdef"
CHAVE_NVIDIA = "nvapi-ChaveNvidiaDeTeste1234567890"


@pytest.fixture
def ambiente(tmp_path, monkeypatch):
    logs = tmp_path / "logs"
    logs.mkdir()
    base = tmp_path / "MinhaPastaBase"
    obs = tmp_path / "Gravacoes OBS"
    for d in (base, obs):
        d.mkdir()
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "t.json")
    monkeypatch.setattr(db, "LOGS_DIR", logs)
    monkeypatch.setattr(pr.config, "LOGS_DIR", logs)
    monkeypatch.setattr(pr.config, "BASE_DIR", base)
    monkeypatch.setattr(pr.config, "OBS_RECORDINGS_DIR", obs)
    db.init_db()
    db.save_setting("google_api_key", CHAVE_GOOGLE)
    db.save_setting("nvidia_api_key", CHAVE_NVIDIA)
    db.save_setting("google_model", "gemini-2.5-flash")
    return {"logs": logs, "base": base, "obs": obs}


def _criar_job_com_segredos(env):
    job = db.create_job_record(video_id=1, filename="sessao_do_grupo.mkv", engine="gemini", model="gemini-2.5-flash")
    Path(job["log_file"]).write_text(
        "[FALA #0001] [00:00:01 -> 00:00:03] [Host]: conversa privada da call\n"
        f"Chave usada: {CHAVE_GOOGLE} e {CHAVE_NVIDIA}\n"
        f"Abrindo {env['obs']}\\sessao_do_grupo.mkv e {env['base']}/database\n"
        "Falha em C:\\Users\\Joaozinho\\Videos\\x.mkv no IP 203.0.113.7\n",
        encoding="utf-8",
    )
    db.finish_job_record(job["job_id"], status="error", last_step="Falha", error_detail=f"erro com {CHAVE_GOOGLE}")
    return job


def _conteudo(zip_bytes):
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        return {n: zf.read(n).decode("utf-8") for n in zf.namelist()}


def test_zip_nao_contem_chaves_falas_nomes_nem_caminhos(ambiente):
    _criar_job_com_segredos(ambiente)
    dados, nome = pr.build_problem_zip()
    assert nome.startswith("banido-relatorio-") and nome.endswith(".zip")
    arquivos = _conteudo(dados)
    tudo = "\n".join(arquivos.values())
    for proibido in (
        CHAVE_GOOGLE,
        CHAVE_NVIDIA,
        "AIzaSy",
        "nvapi-",
        "conversa privada",
        "Joaozinho",
        "203.0.113.7",
        "sessao_do_grupo",
        str(ambiente["obs"]),
        str(ambiente["base"]),
        "MinhaPastaBase",
        "Gravacoes OBS",
    ):
        assert proibido not in tudo, proibido


def test_zip_traz_o_conteudo_prometido(ambiente):
    _criar_job_com_segredos(ambiente)
    arquivos = _conteudo(pr.build_problem_zip()[0])
    for esperado in ("LEIA-ME.txt", "ambiente.txt", "diagnostico.txt", "historico_jobs.json", "configuracoes.json"):
        assert esperado in arquivos
    assert any(n.startswith("logs/job_") for n in arquivos)
    assert "<OBS_DIR>" in "\n".join(arquivos.values())
    cfg = arquivos["configuracoes.json"]
    assert '"google_api_key_configurada": true' in cfg and "gemini-2.5-flash" in cfg
    assert "Python:" in arquivos["ambiente.txt"]


def test_inclui_relatorio_de_queda_do_f1_com_caminhos_trocados(ambiente):
    (ambiente["logs"] / "job_9_crash_report.txt").write_text(
        f"Código 0xC0000409 em {ambiente['base']}\\models\n", encoding="utf-8"
    )
    arquivos = _conteudo(pr.build_problem_zip()[0])
    queda = arquivos["queda/job_9_crash_report.txt"]
    assert "0xC0000409" in queda and "<BASE_DIR>" in queda and str(ambiente["base"]) not in queda


def test_logs_antigos_ficam_de_fora_e_o_total_respeita_o_limite(ambiente, monkeypatch):
    velho = ambiente["logs"] / "job_1.log"
    velho.write_text("antigo", encoding="utf-8")
    dois_dias = time.time() - 2 * 24 * 3600
    os.utime(velho, (dois_dias, dois_dias))
    (ambiente["logs"] / "job_2.log").write_text("linha\n" * 600_000, encoding="utf-8")  # ~3,6 MB
    arquivos = pr.build_report_files()
    assert "logs/job_1.log" not in arquivos
    assert len(arquivos["logs/job_2.log"].encode()) <= pr.MAX_LOG_BYTES_TOTAL + 200
    assert "omitido pelo limite" in arquivos["logs/job_2.log"]


def test_varredura_final_bloqueia_vazamento(ambiente, monkeypatch):
    _criar_job_com_segredos(ambiente)
    monkeypatch.setattr(pr, "clean", lambda t: t or "")  # simula uma falha na limpeza
    with pytest.raises(pr.ReportBlocked) as e:
        pr.build_problem_zip()
    msg = str(e.value)
    assert "bloqueado" in msg
    assert CHAVE_GOOGLE not in msg  # a mensagem nunca repete o conteúdo vazado


def test_varredura_pega_chave_salva_e_pasta_conhecida(ambiente):
    achados = pr.scan_for_leaks({"x.txt": f"abc {CHAVE_NVIDIA} def", "y.txt": f"em {ambiente['obs']}"})
    assert any("chave de API salva" in a for a in achados)
    assert any("caminho completo" in a for a in achados)
    assert pr.scan_for_leaks({"ok.txt": "tudo limpo aqui"}) == []


def test_endpoint_do_zip_exige_token_e_baixa_o_arquivo(ambiente):
    from fastapi.testclient import TestClient
    import app.main as m

    _criar_job_com_segredos(ambiente)
    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)
    assert client.get("/api/diagnostics/package").status_code == 403
    r = client.get("/api/diagnostics/package", headers={"X-Banido-Token": token})
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert "attachment" in r.headers["content-disposition"]
    assert "Joaozinho" not in "\n".join(_conteudo(r.content).values())
    assert datetime.now().strftime("%Y%m%d") in r.headers["content-disposition"]


def test_falas_com_carimbo_de_hora_sao_omitidas(ambiente):
    log_txt = (
        "[15:24:41] [WHISPER] Inicio\n"
        "[15:24:49] [FALA #0001] [00:00:04 -> 00:00:10] [Discord]: conversa privada do grupo\n"
        "[15:24:49] [FALA #0002] [00:00:10 -> 00:00:14] [Discord]: outra fala secreta\n"
        "[15:24:50] [WHISPER] Fim\n"
    )
    limpo = pr.clean(log_txt)
    assert "conversa privada" not in limpo
    assert "outra fala secreta" not in limpo
    assert "2 fala(s) transcrita(s) omitida(s)" in limpo
    assert pr.scan_for_leaks({"logs/job_1.log": log_txt}) != []
    assert pr.scan_for_leaks({"logs/job_1.log": limpo}) == []


def test_clean_e_scan_cobrem_senha_token_webhook_e_backup_dir(ambiente, tmp_path, monkeypatch):
    import app.worker_control as wc

    senha = "SenhaSuperSecretaDoPainel_987"
    token_api = "TokenApiRuntimeSecreto_123456"
    webhook_custom = "https://proxy.exemplo.local/hooks/segredo-discord-xyz987"
    backup_custom = tmp_path / "BackupsForaDaBase"
    backup_custom.mkdir()

    monkeypatch.setattr(pr.config, "ACCESS_PASSWORD", senha)
    monkeypatch.setattr(wc, "API_AUTH_TOKEN", token_api)
    db.save_setting("discord_webhook_url", webhook_custom)
    db.save_setting("backup_dir", str(backup_custom))

    bruto = (
        f"Falha autenticando com {senha} e sessao {token_api}\n"
        f"Notificando {webhook_custom}\n"
        f"Gravando copia em {backup_custom}/banido-backup-2026.zip\n"
    )
    limpo = pr.clean(bruto)
    assert senha not in limpo
    assert token_api not in limpo
    assert webhook_custom not in limpo
    assert str(backup_custom) not in limpo
    assert "<BACKUP_DIR>" in limpo
    assert pr.scan_for_leaks({"logs/job_1.log": limpo}) == []

    # Varredura final detecta cada vazamento isoladamente caso a limpeza falhe
    for rotulo, texto in (
        ("senha", f"valor solto {senha} aqui"),
        ("token", f"valor solto {token_api} aqui"),
        ("webhook", f"destino {webhook_custom} falhou"),
        ("backup_dir", f"pasta {backup_custom}/copia.zip"),
    ):
        achados = pr.scan_for_leaks({"logs/job_1.log": texto})
        assert achados, f"scan_for_leaks deveria detectar vazamento de {rotulo}"


def test_endpoint_zip_oculta_segredos_sem_prefixo_e_backup_dir(ambiente, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.main as m
    import app.worker_control as wc

    senha = "PassMarkerSemPrefixo_456789"
    webhook_custom = "https://meu-webhook.interno/canal/segredo-998877"
    backup_custom = tmp_path / "PastaBackupExterna"
    backup_custom.mkdir()

    monkeypatch.setattr(pr.config, "ACCESS_PASSWORD", senha)
    db.save_setting("discord_webhook_url", webhook_custom)
    db.save_setting("backup_dir", str(backup_custom))

    token_atual = wc.API_AUTH_TOKEN
    (ambiente["logs"] / "job_1.log").write_text(
        f"linha com senha solta: {senha}\n"
        f"linha com token solto: {token_atual}\n"
        f"linha com webhook solto: {webhook_custom}\n"
        f"linha com backup customizado: {backup_custom}/copia.zip\n",
        encoding="utf-8",
    )

    client = TestClient(m.app)
    r = client.get("/api/diagnostics/package", headers={"X-Banido-Token": token_atual})
    assert r.status_code == 200
    arquivos = _conteudo(r.content)
    log_txt = arquivos["logs/job_1.log"]
    assert senha not in log_txt
    assert token_atual not in log_txt
    assert webhook_custom not in log_txt
    assert str(backup_custom) not in log_txt
    assert "<BACKUP_DIR>" in log_txt
    assert '"discord_webhook_url_configurada": true' in arquivos["configuracoes.json"]


def test_segredos_muito_curtos_nao_corrompem_logs(ambiente, monkeypatch):
    monkeypatch.setattr(pr.config, "ACCESS_PASSWORD", "erro")
    texto = "ocorreu um erro inesperado no processamento"
    limpo = pr.clean(texto)
    assert limpo == texto
    assert pr.scan_for_leaks({"logs/job_1.log": limpo}) == []


def test_zip_preserva_versoes_nvidia_quatro_numeros_sem_disparar_report_blocked(ambiente, monkeypatch):
    import app.diagnostics as diag

    versoes_gpu = [
        ("ctranslate2", "4.5.0"),
        ("faster-whisper", "1.1.0"),
        ("torch", "2.5.1+cu121"),
        ("nvidia-cudnn-cu12", "9.1.0.70"),
        ("nvidia-cublas-cu12", "12.1.3.1"),
    ]
    monkeypatch.setattr(pr, "gpu_library_versions", lambda: versoes_gpu)
    monkeypatch.setattr(diag, "gpu_library_versions", lambda: versoes_gpu)

    dados, _ = pr.build_problem_zip()
    arquivos = _conteudo(dados)

    assert "- nvidia-cudnn-cu12: 9.1.0.70" in arquivos["ambiente.txt"]
    assert "- nvidia-cublas-cu12: 12.1.3.1" in arquivos["ambiente.txt"]
    assert "nvidia-cudnn-cu12 `9.1.0.70`" in arquivos["diagnostico.txt"]
    assert "nvidia-cublas-cu12 `12.1.3.1`" in arquivos["diagnostico.txt"]
    assert "<IP>" not in arquivos["ambiente.txt"]
    assert pr.scan_for_leaks(arquivos) == []


def test_endpoint_zip_com_job_id_antigo_inclui_execucao_log_e_queda_sanitizados(ambiente):
    from fastapi.testclient import TestClient
    import app.main as m

    job_antigo = db.create_job_record(
        video_id=10, filename="gravacao_antiga.mkv", engine="gemini", model="gemini-2.5-flash"
    )
    log_antigo = Path(job_antigo["log_file"])
    log_antigo.write_text(
        "[10:00:00] [WHISPER] Marcador antigo exclusivo\n"
        "[10:00:01] [FALA #0001] [00:00:01 -> 00:00:04] [Host]: fala secreta antiga\n"
        f"Chave antiga: {CHAVE_GOOGLE} em C:\\Users\\Maria\\Videos\\gravacao_antiga.mkv\n",
        encoding="utf-8",
    )
    db.finish_job_record(
        job_antigo["job_id"],
        status="error",
        last_step="Falha antiga na IA",
        error_detail="erro_exclusivo_antigo",
    )
    queda_antiga = ambiente["logs"] / f"job_{job_antigo['job_id']}_crash_report.txt"
    queda_antiga.write_text(
        f"Queda antiga 0xC0000409 em {ambiente['base']}\\models\n",
        encoding="utf-8",
    )

    # Envelhece log (>24h) e relatório de queda (>7d)
    ha_10_dias = time.time() - 10 * 24 * 3600
    os.utime(log_antigo, (ha_10_dias, ha_10_dias))
    os.utime(queda_antiga, (ha_10_dias, ha_10_dias))

    # Cria execução mais recente com log grande (>2 MB) para validar prioridade no orçamento
    job_novo = db.create_job_record(video_id=20, filename="gravacao_nova.mkv", engine="nvidia", model="llama-3")
    Path(job_novo["log_file"]).write_text("linha_nova\n" * 300_000, encoding="utf-8")
    db.finish_job_record(
        job_novo["job_id"],
        status="completed",
        last_step="Concluído recente",
        error_detail="",
    )

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)

    r = client.get(
        f"/api/diagnostics/package?job_id={job_antigo['job_id']}",
        headers={"X-Banido-Token": token},
    )
    assert r.status_code == 200
    arquivos = _conteudo(r.content)

    assert f"Job:** #{job_antigo['job_id']}" in arquivos["diagnostico.txt"]
    assert "erro_exclusivo_antigo" in arquivos["diagnostico.txt"]
    assert f"Job:** #{job_novo['job_id']}" not in arquivos["diagnostico.txt"]

    chave_log_antigo = f"logs/job_{job_antigo['job_id']}.log"
    chave_queda_antiga = f"queda/job_{job_antigo['job_id']}_crash_report.txt"
    assert chave_log_antigo in arquivos
    assert "Marcador antigo exclusivo" in arquivos[chave_log_antigo]
    assert "fala secreta antiga" not in arquivos[chave_log_antigo]
    assert CHAVE_GOOGLE not in arquivos[chave_log_antigo]
    assert "Maria" not in arquivos[chave_log_antigo]
    assert "gravacao_antiga" not in arquivos[chave_log_antigo]
    assert chave_queda_antiga in arquivos
    assert "0xC0000409" in arquivos[chave_queda_antiga]
    assert str(ambiente["base"]) not in arquivos[chave_queda_antiga]

    total_logs_bytes = sum(len(v.encode("utf-8")) for k, v in arquivos.items() if k.startswith("logs/"))
    assert total_logs_bytes <= pr.MAX_LOG_BYTES_TOTAL + 512
    assert pr.scan_for_leaks(arquivos) == []

    # Sem parâmetros, mantém comportamento padrão (execução mais recente)
    r_default = client.get("/api/diagnostics/package", headers={"X-Banido-Token": token})
    assert r_default.status_code == 200
    arquivos_default = _conteudo(r_default.content)
    assert f"Job:** #{job_novo['job_id']}" in arquivos_default["diagnostico.txt"]
    assert chave_log_antigo not in arquivos_default


def test_endpoint_zip_com_video_id_seleciona_ultima_execucao_do_video(ambiente):
    from fastapi.testclient import TestClient
    import app.main as m

    job_v1 = db.create_job_record(video_id=101, filename="video_a.mkv", engine="gemini", model="gemini-2.5-flash")
    Path(job_v1["log_file"]).write_text("log_video_101\n", encoding="utf-8")
    db.finish_job_record(job_v1["job_id"], status="error", last_step="Falha video 101", error_detail="erro_v101")

    job_v2 = db.create_job_record(video_id=202, filename="video_b.mkv", engine="gemini", model="gemini-2.5-flash")
    Path(job_v2["log_file"]).write_text("log_video_202\n", encoding="utf-8")
    db.finish_job_record(job_v2["job_id"], status="completed", last_step="Ok video 202", error_detail="")

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)

    r = client.get("/api/diagnostics/package?video_id=101", headers={"X-Banido-Token": token})
    assert r.status_code == 200
    arquivos = _conteudo(r.content)
    assert f"Job:** #{job_v1['job_id']}" in arquivos["diagnostico.txt"]
    assert "erro_v101" in arquivos["diagnostico.txt"]
    assert f"logs/job_{job_v1['job_id']}.log" in arquivos
    assert pr.scan_for_leaks(arquivos) == []


def test_build_problem_zip_reutiliza_contexto_sqlite_e_regex_em_lote(ambiente, tmp_path, monkeypatch):
    import inspect

    backup_custom = tmp_path / "BackupsLote"
    backup_custom.mkdir()
    db.save_setting("backup_dir", str(backup_custom))

    for i in range(10):
        job = db.create_job_record(
            video_id=i + 1,
            filename=f"sessao_{i}.mkv",
            engine="gemini",
            model="gemini-2.5-flash",
        )
        Path(job["log_file"]).write_text(
            f"[15:24:41] [INFO] Lendo {ambiente['obs']}/sessao_{i}.mkv e {backup_custom}/copia_{i}.zip\n"
            f"GOOGLE_API_KEY={CHAVE_GOOGLE}\n" * 20,
            encoding="utf-8",
        )
        db.finish_job_record(job["job_id"], status="completed", last_step=f"Etapa {i}", error_detail="")

    for i in range(3):
        (ambiente["logs"] / f"job_{900 + i}_crash_report.txt").write_text(
            f"Queda em {ambiente['base']}/models\n",
            encoding="utf-8",
        )

    conn_calls = 0
    orig_get_connection = db.get_connection

    def counted_connection(*args, **kwargs):
        nonlocal conn_calls
        conn_calls += 1
        return orig_get_connection(*args, **kwargs)

    monkeypatch.setattr(db, "get_connection", counted_connection)

    pr_resub_calls = 0
    orig_re_sub = re.sub

    def counted_re_sub(*args, **kwargs):
        nonlocal pr_resub_calls
        frame = inspect.currentframe()
        caller = frame.f_back if frame is not None else None
        if caller is not None and caller.f_globals.get("__name__") == "app.problem_report":
            pr_resub_calls += 1
        return orig_re_sub(*args, **kwargs)

    monkeypatch.setattr(pr.re, "sub", counted_re_sub)

    dados, _ = pr.build_problem_zip()
    arquivos = _conteudo(dados)

    # Sem reutilização de contexto, 10 jobs + 10 logs + 3 crash reports abrem >150 conexões SQLite
    # e executam centenas de chamadas re.sub em loop dentro de app/problem_report.py.
    assert conn_calls <= 10, f"Esperado no máximo 10 conexões SQLite, obteve {conn_calls}"
    assert pr_resub_calls == 0, f"Esperado 0 chamadas re.sub em loop em problem_report.py, obteve {pr_resub_calls}"
    tudo = "\n".join(arquivos.values())
    assert CHAVE_GOOGLE not in tudo
    assert str(ambiente["obs"]) not in tudo
    assert str(backup_custom) not in tudo
    assert "<OBS_DIR>" in tudo
    assert "<BACKUP_DIR>" in tudo


def test_chamadas_isoladas_nao_usam_cache_obsoleto_e_mascaram_variantes_case_insensitive(
    ambiente, tmp_path, monkeypatch
):
    models_dir = ambiente["base"] / "models"
    models_dir.mkdir()
    monkeypatch.setattr(pr.config, "MODELS_DIR", models_dir)

    backup_1 = tmp_path / "Backup Um"
    backup_2 = tmp_path / "Backup Dois"
    backup_1.mkdir()
    backup_2.mkdir()

    db.save_setting("backup_dir", str(backup_1))
    texto_1 = f"Modelos em {str(models_dir).upper()} e backup em {str(backup_1).upper()}/a.zip"
    mascarado_1 = pr.mask_known_paths(texto_1)
    assert "<MODELS_DIR>" in mascarado_1
    assert "<BACKUP_DIR>" in mascarado_1
    assert str(backup_1).upper() not in mascarado_1

    # Alterar configuração entre chamadas isoladas deve surtir efeito imediato
    db.save_setting("backup_dir", str(backup_2))
    segredo_novo = "SegredoNovoAposAtualizacao_789"
    monkeypatch.setattr(pr.config, "ACCESS_PASSWORD", segredo_novo)

    limpo_2 = pr.clean(f"Backup em {backup_2}/b.zip com {segredo_novo}")
    assert "<BACKUP_DIR>" in limpo_2
    assert str(backup_2) not in limpo_2
    assert segredo_novo not in limpo_2
    assert pr.scan_for_leaks({"logs/job_1.log": limpo_2}) == []
    assert pr.scan_for_leaks({"logs/job_1.log": f"vazou {backup_2}"}) != []
    assert pr.scan_for_leaks({"logs/job_1.log": f"vazou {segredo_novo}"}) != []


def test_scan_for_leaks_aceita_redacted_e_arquivo_placeholder_mas_bloqueia_segredo_literal(ambiente):
    texto_seguro = (
        "GOOGLE_API_KEY=<REDACTED>\nNVIDIA_API_KEY=<REDACTED>\nArquivo: <ARQUIVO.mkv>\n- nvidia-cudnn-cu12: 9.1.0.70\n"
    )
    assert pr.scan_for_leaks({"logs/job_1.log": texto_seguro}) == []

    achados = pr.scan_for_leaks({"logs/job_1.log": f"GOOGLE_API_KEY={CHAVE_GOOGLE}\n"})
    assert any("chave de API salva" in a for a in achados)
    assert any("padrão de chave" in a for a in achados)
