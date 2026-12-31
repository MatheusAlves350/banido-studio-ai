import re


def test_sanitize_log_text_redacts_secrets_paths_ips_and_transcripts():
    from app.diagnostics import sanitize_log_text

    raw = "\n".join(
        [
            "GOOGLE_API_KEY=AIzaSyDummyKey1234567890abcdefghijk",
            "NVIDIA_API_KEY=nvapi-1234567890abcdef",
            "Authorization: Bearer super_secret_token_99999",
            r"Abrindo C:\Users\Matheus\Videos\2026-07-26 18-32-49.mkv",
            "Log em /home/fulano/banido/data/log.txt no IP 192.168.1.42 (local 127.0.0.1)",
            "[FALA #0001] [00:00:05 -> 00:00:08] [Host]: fala privada da call",
            "[FALA #0002] [00:00:09 -> 00:00:12] [Discord]: outra fala privada",
            "Traceback: RuntimeError: falha simulada",
        ]
    )

    clean = sanitize_log_text(raw, strip_transcript_lines=True, redact_filenames=True)
    assert "AIzaSy" not in clean
    assert "nvapi-" not in clean
    assert "super_secret_token" not in clean
    assert "Matheus" not in clean
    assert "fulano" not in clean
    assert "192.168.1.42" not in clean
    assert "127.0.0.1" in clean
    assert "fala privada" not in clean
    assert "2 fala(s) transcrita(s) omitida(s)" in clean
    assert "2026-07-26 18-32-49.mkv" not in clean
    assert "<ARQUIVO.mkv>" in clean
    assert "RuntimeError: falha simulada" in clean


def test_diagnostics_endpoint_requires_token_and_returns_sanitized_report(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    import app.config as config
    import app.database as db
    import app.main as m

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "diag.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "diag.json")
    monkeypatch.setattr(db, "LOGS_DIR", tmp_path / "logs")
    monkeypatch.setattr(config, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    db.init_db()

    from pathlib import Path

    job = db.create_job_record(video_id=1, filename="sessao_teste.mkv", engine="gemini", model="gemini-2.5-flash")
    Path(job["log_file"]).write_text(
        "[FALA #0001] [00:00:01 -> 00:00:03] [Host]: segredo da call\n"
        "Erro com chave AIzaSySecretKey1234567890abcdefghij em C:\\Users\\Joao\\test.mkv\n",
        encoding="utf-8",
    )
    db.finish_job_record(
        job["job_id"],
        status="error",
        last_step="Falha na IA",
        error_detail="Falha com nvapi-abcdef1234567890",
    )

    client = TestClient(m.app)
    token = re.search(r'<meta name="banido-token" content="([^"]+)">', client.get("/").text).group(1)

    assert client.get("/api/diagnostics/report").status_code == 403
    r = client.get(
        f"/api/diagnostics/report?job_id={job['job_id']}&strip_transcripts=true&redact_filenames=true",
        headers={"X-Banido-Token": token},
    )
    assert r.status_code == 200
    data = r.json()
    md = data["report_markdown"]
    assert "AIzaSy" not in md
    assert "nvapi-" not in md
    assert "Joao" not in md
    assert "segredo da call" not in md
    assert "sessao_teste.mkv" not in md
    assert data["github_issue_url"].startswith("https://github.com/")
    assert "privacy_notice" in data


def test_sanitize_log_text_e_report_ocultam_segredos_runtime_sem_prefixo(tmp_path, monkeypatch):
    from pathlib import Path
    from fastapi.testclient import TestClient
    import app.config as cfg
    import app.database as db
    import app.main as m
    import app.worker_control as wc
    from app.diagnostics import sanitize_log_text

    senha = "SenhaDeAcessoSemPrefixo_777"
    token = wc.API_AUTH_TOKEN
    monkeypatch.setattr(cfg, "ACCESS_PASSWORD", senha)

    raw = f"falha ao validar {senha} usando {token} sem prefixo"
    clean = sanitize_log_text(raw)
    assert senha not in clean
    assert token not in clean
    assert "<REDACTED>" in clean

    monkeypatch.setattr(db, "DB_PATH", tmp_path / "diag_runtime.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "diag_runtime.json")
    monkeypatch.setattr(db, "LOGS_DIR", tmp_path / "logs")
    (tmp_path / "logs").mkdir(parents=True, exist_ok=True)
    db.init_db()

    job = db.create_job_record(video_id=1, filename="teste.mkv", engine="gemini", model="gemini-2.5-flash")
    Path(job["log_file"]).write_text(
        f"Log com senha solta {senha} e token solto {token}\n",
        encoding="utf-8",
    )
    db.finish_job_record(
        job["job_id"],
        status="error",
        last_step=f"Etapa com {senha}",
        error_detail=f"Detalhe com {token}",
    )

    client = TestClient(m.app)
    r = client.get(
        f"/api/diagnostics/report?job_id={job['job_id']}",
        headers={"X-Banido-Token": token},
    )
    assert r.status_code == 200
    md = r.json()["report_markdown"]
    assert senha not in md
    assert token not in md


def test_sanitize_log_text_oculta_sobrenomes_em_todos_formatos_windows():
    from app.diagnostics import sanitize_log_text

    raw = "\n".join(
        [
            r"Barra simples: C:\Users\Nome Sobrenome\Videos\gravacao.mkv",
            "Barra normal: C:/Users/Nome Sobrenome/Videos/gravacao.mkv",
            r'JSON escapado: {"path": "C:\\Users\\Nome Sobrenome\\Videos\\gravacao.mkv"}',
            r"Sem unidade: \\Users\\Nome Sobrenome\\Videos\\gravacao.mkv",
            "macOS: /Users/Nome Sobrenome/Movies/gravacao.mkv",
        ]
    )

    clean = sanitize_log_text(raw)
    assert "Nome" not in clean
    assert "Sobrenome" not in clean
    assert r"C:\Users\<USER>\Videos\gravacao.mkv" in clean
    assert "C:/Users/<USER>/Videos/gravacao.mkv" in clean
    assert r"C:\\Users\\<USER>\\Videos\\gravacao.mkv" in clean
    assert r"\\Users\\<USER>\\Videos\\gravacao.mkv" in clean
    assert "/Users/<USER>/Movies/gravacao.mkv" in clean


def test_build_diagnostic_report_usa_find_mkvpropedit_fora_do_path_e_exibe_cpu(monkeypatch):
    import app.diagnostics as diag
    import app.lossless_media as lm

    monkeypatch.setattr(diag.shutil, "which", lambda name: None if name == "mkvpropedit" else f"/usr/bin/{name}")
    monkeypatch.setattr(lm, "find_mkvpropedit", lambda: r"C:\Program Files\MKVToolNix\mkvpropedit.exe")
    monkeypatch.setitem(diag.PC_SPECS, "cpu", "AMD Ryzen 7 7800X3D (16 Threads)")

    md = diag.build_diagnostic_report()["report_markdown"]
    assert "**mkvpropedit:** OK" in md
    assert "**CPU:** AMD Ryzen 7 7800X3D (16 Threads)" in md


def test_sanitize_log_text_nao_trunca_frase_apos_caminho_windows_sem_subpasta():
    from app.diagnostics import sanitize_log_text

    raw = "\n".join(
        [
            r"Erro ao abrir C:\Users\Joao no disco principal",
            r"Falha em C:\Users\Joao e depois em D:\Videos\clipe.mkv",
            r"Subpasta com espaço: C:\Users\Nome Sobrenome\Videos\gravacao.mkv",
        ]
    )

    clean = sanitize_log_text(raw)
    lines = clean.splitlines()
    assert lines[0] == r"Erro ao abrir C:\Users\<USER> no disco principal"
    assert lines[1] == r"Falha em C:\Users\<USER> e depois em D:\Videos\clipe.mkv"
    assert lines[2] == r"Subpasta com espaço: C:\Users\<USER>\Videos\gravacao.mkv"
    # Idempotência para scan_for_leaks
    assert sanitize_log_text(clean) == clean


def test_sanitize_log_text_preserva_versoes_quatro_numeros_e_mascara_ips_reais():
    from app.diagnostics import sanitize_log_text

    raw = "\n".join(
        [
            "- nvidia-cudnn-cu12: 9.1.0.70",
            "- nvidia-cublas-cu12: 12.1.3.1",
            "- **Bibliotecas de GPU:** ctranslate2 `4.5.0` | nvidia-cudnn-cu12 `9.1.0.70` | nvidia-cublas-cu12 `12.1.3.1`",
            "Versão: 10.0.190.1 | driver 551.86.0.1 | octeto inválido 256.1.2.3",
            "Falha de rede em 203.0.113.7 e 192.168.1.42 (locais 127.0.0.1 e 0.0.0.0)",
            "- host: 198.51.100.23",
        ]
    )

    clean = sanitize_log_text(raw)
    assert "- nvidia-cudnn-cu12: 9.1.0.70" in clean
    assert "- nvidia-cublas-cu12: 12.1.3.1" in clean
    assert "nvidia-cudnn-cu12 `9.1.0.70`" in clean
    assert "nvidia-cublas-cu12 `12.1.3.1`" in clean
    assert "Versão: 10.0.190.1" in clean
    assert "driver 551.86.0.1" in clean
    assert "256.1.2.3" in clean
    assert "203.0.113.7" not in clean
    assert "192.168.1.42" not in clean
    assert "198.51.100.23" not in clean
    assert "127.0.0.1" in clean
    assert "0.0.0.0" in clean
    assert "Falha de rede em <IP> e <IP> (locais 127.0.0.1 e 0.0.0.0)" in clean
    assert "- host: <IP>" in clean
    # Idempotência para scan_for_leaks
    assert sanitize_log_text(clean) == clean


def test_has_sensitive_content_equivale_a_sanitize_log_text_em_casos_limpos_e_sensiveis(monkeypatch):
    import app.config as cfg
    from app.diagnostics import has_sensitive_content, sanitize_log_text

    monkeypatch.setattr(cfg, "ACCESS_PASSWORD", "SenhaPainelTeste_999")

    casos_limpos = [
        "",
        "Processamento concluído sem erros.",
        "- nvidia-cudnn-cu12: 9.1.0.70\n- nvidia-cublas-cu12: 12.1.3.1",
        "nvidia-cudnn-cu12 `9.1.0.70` | driver 551.86.0.1 | octeto 256.1.2.3",
        "Servidor local em 127.0.0.1 e 0.0.0.0",
        "GOOGLE_API_KEY=<REDACTED>\nNVIDIA_API_KEY=<REDACTED>\nAuthorization: Bearer <TOKEN>",
        r"C:\Users\<USER>\Videos\<ARQUIVO.mkv> e /home/<USER>/logs/<ARQUIVO.wav>",
        "[... 2 fala(s) transcrita(s) omitida(s) por privacidade ...]",
    ]
    for texto in casos_limpos:
        assert not has_sensitive_content(
            texto,
            strip_transcript_lines=True,
            redact_filenames=True,
            literal_secrets=["SegredoExtraLiteral_123"],
        ), f"Falso positivo para: {texto!r}"

    casos_sensiveis = [
        "AIzaSyDummyKey1234567890abcdefghijk",
        "nvapi-1234567890abcdef",
        "GOOGLE_API_KEY=valor_real_nao_redigido",
        "Authorization: Bearer super_secret_token_99999",
        "https://discord.com/api/webhooks/123456789/abcdef-token",
        "segredo runtime SenhaPainelTeste_999 no log",
        "segredo extra SegredoExtraLiteral_123 no log",
        r"Erro em C:\Users\Nome Sobrenome\Videos\saida.txt",
        "Erro em /home/fulano/banido/log.txt",
        "Falha de rede em 203.0.113.7",
        "[FALA #0001] [00:00:05 -> 00:00:08] [Host]: fala privada",
        "[15:24:49] [FALA #0002] [00:00:09 -> 00:00:12] [Discord]: outra fala",
        "Abrindo sessao_privada.mkv",
        "Arquivo sem marcadores ARQUIVO.mkv",
    ]
    for texto in casos_sensiveis:
        assert has_sensitive_content(
            texto,
            strip_transcript_lines=True,
            redact_filenames=True,
            literal_secrets=["SegredoExtraLiteral_123"],
        ), f"Falso negativo para: {texto!r}"
        sanitizado = sanitize_log_text(
            texto,
            strip_transcript_lines=True,
            redact_filenames=True,
            literal_secrets=["SegredoExtraLiteral_123"],
        )
        assert not has_sensitive_content(
            sanitizado,
            strip_transcript_lines=True,
            redact_filenames=True,
            literal_secrets=["SegredoExtraLiteral_123"],
        ), f"Conteúdo sanitizado ainda sinalizado: {sanitizado!r}"

    # Respeita flags strip_transcript_lines e redact_filenames
    assert not has_sensitive_content("[FALA #0001] texto", strip_transcript_lines=False, redact_filenames=False)
    assert not has_sensitive_content("gravacao.mkv", strip_transcript_lines=True, redact_filenames=False)
    assert has_sensitive_content("gravacao.mkv", strip_transcript_lines=True, redact_filenames=True)
