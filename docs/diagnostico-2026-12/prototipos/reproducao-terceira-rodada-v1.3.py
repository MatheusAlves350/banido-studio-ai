"""
Reprodução dos achados da terceira rodada (F25 a F29) do diagnóstico do Banido Studio AI — v1.3.

Não altera o aplicativo. Cria uma pasta de dados temporária (BANIDO_BASE_DIR) antes de importar o
pacote `app`, usa o TestClient do FastAPI e substitui por dublês só as ações perigosas
(reiniciar o servidor, desligar o PC, iniciar worker).

Uso, na raiz do repositório, com as dependências de desenvolvimento instaladas:
    python docs/diagnostico-2026-12/prototipos/reproducao-terceira-rodada-v1.3.py

Autor: Matheus Alves de Souza (matheusalvessouza1@gmail.com; alvesmatheus@prefeitura.sp.gov.br)
"""
import os
import sys
import tempfile
import time
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="banido-v13-"))
os.environ["BANIDO_BASE_DIR"] = str(TMP / "dados")
os.environ["BANIDO_TEMP_DIR"] = str(TMP / "temp")
os.environ["BANIDO_LAUNCHER"] = "1"  # como se o servidor tivesse sido aberto pelo Iniciar_Banido_Studio.bat
sys.path.insert(0, str(Path.cwd()))

from fastapi.testclient import TestClient  # noqa: E402

from app import config, cut_batch, problem_report, queue_manager as qm, updater  # noqa: E402
from app import backup as bk  # noqa: E402
from app.database import get_connection, get_setting, save_setting  # noqa: E402
from app.main import app, API_AUTH_TOKEN  # noqa: E402
from app.routers import media  # noqa: E402

H = {"X-Banido-Token": API_AUTH_TOKEN}
RESULTADOS = []


def registrar(codigo, descricao, reproduzido, detalhe):
    RESULTADOS.append((codigo, descricao, reproduzido))
    print(f"[{codigo}] {descricao}: {'REPRODUZIDO' if reproduzido else 'não reproduzido'} — {detalhe}")


def lote_de_cortes_falso(video_id=1):
    """Coloca um lote 'rodando' no registro em memória, sem FFmpeg."""
    with cut_batch._LOCK:
        cut_batch._JOBS["lote-falso"] = {
            "job_id": "lote-falso", "video_id": video_id, "state": "running", "cancel": False,
            "created": time.time(), "items": [],
        }


def limpar_lote():
    with cut_batch._LOCK:
        cut_batch._JOBS.pop("lote-falso", None)


# ---------------------------------------------------------------------------------------------
# F25 — ações que encerram o servidor ou o PC não olham cortes nem a atualização em andamento
# ---------------------------------------------------------------------------------------------
reinicios = []
updater.schedule_restart = lambda *a, **k: reinicios.append(k or a or "padrão")  # dublê: não mata o processo

with TestClient(app) as cliente:
    # F25a: reiniciar enquanto a atualização (git + pip) está rodando
    with updater._state_lock:
        updater._apply_state["state"] = "running"
        updater._apply_state["step"] = "As dependências mudaram. Instalando com pip..."
    r = cliente.post("/api/update/restart", headers=H)
    registrar("F25a", "Reiniciar durante a instalação de dependências da atualização",
              r.status_code == 200 and len(reinicios) == 1,
              f"HTTP {r.status_code}, reinícios pedidos = {len(reinicios)}")
    with updater._state_lock:
        updater._apply_state["state"] = "idle"

    # F25b: salvar configurações e reiniciar com um lote de cortes rodando
    lote_de_cortes_falso()
    r = cliente.post("/api/update/restart", headers=H)
    registrar("F25b", "Reiniciar (ex.: ao salvar Configurações avançadas) com lote de cortes rodando",
              r.status_code == 200 and len(reinicios) == 2,
              f"HTTP {r.status_code}, reinícios pedidos = {len(reinicios)}")

    # F25c: aplicar atualização com lote de cortes rodando (o instalador encerra o servidor com os._exit)
    chamadas = []
    original_start_apply = updater.start_apply
    updater.start_apply = lambda **k: chamadas.append(k) or {"started": True, "message": "dublê"}
    r = cliente.post("/api/update/apply", headers=H)
    updater.start_apply = original_start_apply
    registrar("F25c", "Aplicar atualização com lote de cortes rodando",
              r.status_code == 200 and len(chamadas) == 1, f"HTTP {r.status_code}")

    # F25d: fim da fila com 'desligar o PC' enquanto o lote de cortes roda
    qm.ensure_table()
    conn = get_connection()
    conn.execute("DELETE FROM process_queue")
    conn.commit()
    conn.close()
    save_setting(qm.K_POWER_ACTION, "shutdown")
    save_setting(qm.K_POWER_DEADLINE, str(time.time() - 1))
    acoes = []
    res = qm.tick(power=lambda a: acoes.append(a) or True, notifier=lambda *a: None, active_video_ids=lambda: [])
    registrar("F25d", "Fila termina e desliga o PC com lote de cortes rodando",
              res == "power" and acoes == ["shutdown"], f"tick() = {res!r}, ações = {acoes}")
    limpar_lote()

    # -----------------------------------------------------------------------------------------
    # F27 — erro inesperado numa rota: resposta 500 sem JSON e nada gravado nos logs
    # -----------------------------------------------------------------------------------------
    conn = get_connection()
    conn.execute("INSERT INTO videos (filename, file_path, status) VALUES ('teste.mkv', ?, 'completed')",
                 (str(TMP / "teste.mkv"),))
    vid = conn.execute("SELECT max(id) FROM videos").fetchone()[0]
    conn.commit()
    conn.close()

    def renomear_quebrado(*_a, **_k):
        raise PermissionError(32, "O arquivo já está sendo usado por outro processo")

    original_rename = media.rename_mkv_and_srt
    media.rename_mkv_and_srt = renomear_quebrado
    with TestClient(app, raise_server_exceptions=False) as cliente_500:
        r = cliente_500.post(f"/api/rename/{vid}", headers=H, json={"title": "Noite", "game_name": "ARK"})
    media.rename_mkv_and_srt = original_rename
    tipo = r.headers.get("content-type", "")
    try:
        r.json()
        corpo_json = True
    except Exception:
        corpo_json = False
    logs = list(config.LOGS_DIR.glob("*"))
    com_traceback = [p.name for p in logs if p.is_file() and "PermissionError" in p.read_text(errors="replace")]
    registrar("F27a", "Erro inesperado vira 500 em texto puro (a tela mostra 'SyntaxError' ou 'Erro 500')",
              r.status_code == 500 and not corpo_json,
              f"HTTP {r.status_code}, content-type={tipo!r}, corpo={r.text[:40]!r}")
    registrar("F27b", "O erro não fica em nenhum arquivo da pasta de logs", not com_traceback,
              f"arquivos com o erro: {com_traceback or 'nenhum'}")

    # F27c: o relatório de problema não inclui o log da atualização
    (config.LOGS_DIR / "update_20261212_010000.log").write_text("ERRO: pip install terminou com código 1",
                                                                encoding="utf-8")
    (config.LOGS_DIR / "job_1.log").write_text("log do job", encoding="utf-8")
    from datetime import datetime
    coletados = problem_report.collect_logs(config.LOGS_DIR, datetime.now())
    registrar("F27c", "Relatório de problema deixa de fora o log da atualização",
              not any("update_" in k for k in coletados), f"arquivos coletados: {sorted(coletados)}")

# ---------------------------------------------------------------------------------------------
# F28 — restaurar um backup ressuscita a fila antiga e a ação de desligar
# ---------------------------------------------------------------------------------------------
qm.ensure_table()
conn = get_connection()
conn.execute("DELETE FROM process_queue")
conn.execute("INSERT INTO videos (filename, file_path, status) VALUES ('antigo.mkv', ?, 'completed')",
             (str(TMP / "antigo.mkv"),))
vid_antigo = conn.execute("SELECT max(id) FROM videos").fetchone()[0]
conn.commit()
conn.close()
# Fila montada pela própria função do programa: começa às 23:00 e desliga o PC no fim.
qm.add_to_queue([vid_antigo], after="shutdown", confirm_power=True, start_time="23:00")
save_setting(qm.K_ACTIVE, "1")
save_setting(qm.K_POWER_ACTION, "")
copia = bk.create_backup(prefix="teste-v13")

# Depois do backup, a fila foi concluída/limpa e a ação final desligada.
conn = get_connection()
conn.execute("DELETE FROM process_queue")
conn.commit()
conn.close()
save_setting(qm.K_AFTER, "none")
save_setting(qm.K_ACTIVE, "")

bk.restore_backup(copia)
iniciados = []


def lancador_falso(**kw):
    iniciados.append(kw["video_id"])
    return {"error": "dublê: worker não iniciado"}


# O backup é de dias atrás: o horário marcado (23:00 daquele dia) já passou quando ele é restaurado.
from datetime import datetime, timedelta  # noqa: E402
res = qm.tick(now=datetime.now() + timedelta(days=7), launcher=lancador_falso, power=lambda a: True, notifier=lambda *a: None, active_video_ids=lambda: [])
registrar("F28", "Restaurar backup volta a fila antiga e o 'desligar ao terminar'",
          bool(iniciados) and get_setting(qm.K_AFTER, "") == "shutdown",
          f"tick() = {res!r}, vídeos que a fila tentou processar = {iniciados}, queue_after = {get_setting(qm.K_AFTER, '')!r}")

# ---------------------------------------------------------------------------------------------
# F26 — instalador (PowerShell 5.1) corrompe caminho com acento no .env
# ---------------------------------------------------------------------------------------------
# Emulação fiel de LerEnv/GravarEnv (installer/Instalar.ps1): Get-Content sem -Encoding lê arquivo
# sem BOM como ANSI (cp1252) no Windows PowerShell 5.1; WriteAllLines grava UTF-8 sem BOM.
exemplo = (Path.cwd() / ".env.example").read_text(encoding="utf-8")
bruto = exemplo.encode("utf-8")


def gravar_env(conteudo: bytes, chave: str, valor):
    linhas = conteudo.decode("cp1252", errors="replace").splitlines()  # Get-Content (ANSI)
    novas, achou = [], False
    for linha in linhas:
        if linha.lstrip().startswith(chave) and "=" in linha:
            achou = True
            novas.append(f'{chave}="{valor}"' if valor is not None else f"# {linha}")
        else:
            novas.append(linha)
    if not achou and valor is not None:
        novas.append(f'{chave}="{valor}"')
    return ("\r\n".join(novas) + "\r\n").encode("utf-8")  # WriteAllLines(UTF8Encoding($false))


pasta = "C:/Users/João/Vídeos/BanidoStudio/data"
bruto = gravar_env(bruto, "BANIDO_BASE_DIR", pasta)
for k in ("BANIDO_OBS_DIR", "BANIDO_CLIPS_DIR", "BANIDO_VOICE_BANK_DIR", "BANIDO_MODELS_DIR"):
    bruto = gravar_env(bruto, k, None)  # valores relativos do .env.example são comentados
lido = None
for linha in bruto.decode("utf-8").splitlines():  # app/config.py lê em UTF-8
    if linha.startswith("BANIDO_BASE_DIR="):
        lido = linha.split("=", 1)[1].strip('"')
registrar("F26", "Instalador grava pasta de dados com acento corrompida no .env",
          lido != pasta, f"escolhida = {pasta!r}; o programa vai usar = {lido!r}")

# ---------------------------------------------------------------------------------------------
print()
print(f"Pasta temporária usada: {TMP}")
print("Resumo:", ", ".join(f"{c}={'sim' if ok else 'não'}" for c, _, ok in RESULTADOS))
