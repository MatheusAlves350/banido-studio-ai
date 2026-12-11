---
titulo: Propostas de implementação
versao: 1.1
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
---

# Propostas de implementação — v1.1

**Mudança da v1.1:** as seções de envio ao YouTube e de cortes para Shorts foram **descartadas pelo usuário** e ficam só como registro; a assinatura de atualizações foi marcada como **adiada (E1)**. Cada seção ganhou o código do roadmap. Nada desta pasta foi aplicado ao código.

## 1. Protótipo pronto: `prototipos/propostas-correcoes-v1.0.patch`

1. **Conteúdo:** 9 arquivos, 119 linhas adicionadas e 11 removidas.
   1. `app/worker_control.py` — argumentos `--opcao=valor`; nova `_ensure_no_cut_batch`; parâmetro `include_cuts` em `_ensure_not_busy`; checagem em `_launch_worker_locked`.
   2. `app/cut_batch.py` — `running_video_id()`.
   3. `app/routers/media.py` — rotas de corte passam `include_cuts=False`; chave da prévia em milissegundos.
   4. `app/queue_manager.py` — `_update_running()` e retorno `"updating"` no `tick()`.
   5. `app/main.py` — middleware `security_headers`.
   6. `requirements.txt` e `requirements-dev.txt` — `pillow<14.0.0`.
   7. Testes novos: `tests/test_argumentos_worker.py` e `tests/test_propostas_diagnostico.py`.
2. **Validação:** aplicado sobre `main @ 8470dcc` → `ruff` limpo, `mypy` limpo, **403 testes aprovados**.
3. **Como avaliar sem afetar a main:**

```bash
git switch -c avaliacao/correcoes-v1.0 origin/main
git apply docs/diagnostico-2026-12/prototipos/propostas-correcoes-v1.0.patch
python -m pytest -q
```

4. **Pendente antes de adotar:** teste manual no Windows (cortes em lote + renomear; fila durante atualização).

## 2. Cortes na checagem de "ocupado" (bug 2, **F10**)

1. **Lote:** coberto pelo protótipo.
2. **Corte avulso** (`/api/cut`, síncrono): registrar em um conjunto `_SINGLE_CUTS` protegido por lock, com `try/finally`, e consultar em `running_video_id()`.
3. **Atualizador:** `_ensure_idle_for_update` deve chamar `cut_batch.running_job_id()` e recusar com mensagem amigável.

## 3. Sessão por login (segurança 1.2, **F14**)

1. No login, gerar `secrets.token_urlsafe(32)` e guardar em `dict[token] = expiração` (por exemplo, 12 h, renovada por uso).
2. `is_valid_session` consulta o dicionário; `logout` (POST) remove o token.
3. Cookie com `HttpOnly`, `SameSite=Strict` e `Secure` quando houver HTTPS.
4. Esforço: **M**, com testes de expiração e logout.

## 4. Workers órfãos (risco 4, primeiro passo do **F2**)

1. **Windows:** criar um Job Object com `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` no boot do servidor (via `ctypes` ou `pywin32`) e associar cada worker com `AssignProcessToJobObject`. Se o servidor morrer, o sistema encerra os workers.
2. **Defesa extra:** gravar `pid` e horário de início em `job_history`; no boot, se o PID ainda existir e for um `python` com `app.worker` na linha de comando, encerrar a árvore antes de `reset_interrupted_tasks`.
3. **Linux/dev:** `prctl(PR_SET_PDEATHSIG)` opcional.

## 5. Atualização segura (**F15**, **F7** resto e **F11**)

1. **Hash obrigatório (F7, resto):** como a release v1.1 já publica o `.sha256` (PR #133), o atualizador passa a recusar instalador sem ele, em vez de cair para "só tamanho".
   - **Adiado pelo usuário (E1):** assinatura com minisign ou certificado de código fica só como referência.
2. **Canal estável:** a instalação via git faz `fetch --tags` e avança para a **última tag `vX.Y`**, não para a `main`.
3. **Desfazer:** se `pip install` falhar, `git reset --hard <old_sha>` e reinstalar dependências antigas; mensagem: "A atualização não foi concluída e o programa voltou para a versão anterior."
4. **Fila:** bloqueada durante todo o processo (protótipo).

## 6. Modo Simples (**E9**, em 3 PRs)

1. **Tela inicial** com três cartões: **1. Escolher gravação** (lista com miniatura, duração e data), **2. Processar** (um botão; jogo detectado automaticamente, motor de IA padrão), **3. Revisar e exportar** (destaques com prévia, título e descrição prontos, botão "Exportar cortes").
2. Botão "Modo avançado" leva às abas atuais; preferência salva.
3. Sem mudança no backend: reutiliza as rotas existentes.
4. **Divisão em PRs pequenos:** (1) unificar abas sobrepostas; (2) tela inicial com os 3 cartões; (3) "Modo avançado" com preferência salva. O tour do **E8** deve ser revisto no PR 2.

## 7. Pasta monitorada (**E11**, depende da decisão de subpastas na #132)

1. `queue_manager` ganha tarefa periódica que chama `database.sync_obs_videos` e enfileira gravações novas **estáveis** (tamanho inalterado por 2 minutos, para não pegar gravação em andamento).
2. Configurações: ligar/desligar, modo padrão, janela de horário.
3. Respeita "ocupado", atualização e GPU.

## 8. Envio ao YouTube — **descartado pelo usuário**

> Registro apenas. A decisão de 25/11/2026 é publicar no YouTube só à mão, sem API. O "Pacote de publicação" (E2) e os capítulos em `.txt` (C5) atendem esse fluxo.


1. **OAuth 2.0 para aplicativo instalado** (fluxo com loopback `127.0.0.1`), escopo `youtube.upload`; token protegido por DPAPI.
2. Upload **resumível** do MKV/MP4 com `privacyStatus=private` (rascunho), título, descrição com capítulos, tags e miniatura (`thumbnails.set`).
3. Barra de progresso no painel; nada é publicado sem o usuário abrir o YouTube Studio.
4. Observação: o projeto no Google Cloud precisa de verificação para cota e para sair do modo de teste.

## 9. Cortes verticais para Shorts — **descartado pelo usuário**

> Registro apenas. O item **C2** foi descartado em 25/11/2026.


1. FFmpeg com `crop` centralizado (ou na área da câmera, se configurada) para 1080×1920.
2. Legenda embutida gerada a partir dos segmentos da transcrição (ASS com estilo grande, duas linhas).
3. Requer recompressão de vídeo (diferente dos cortes atuais sem perda); usar NVENC quando disponível.

## 10. Persistência (**F13**, em 3 PRs)

1. `get_connection()` vira gerenciador de contexto (`with db() as conn:`) com `commit`/`rollback` e `close` garantidos.
2. `PRAGMA user_version` + lista ordenada de migrações; cada migração em transação.
3. `settings.json`: escrever em `settings.json.tmp`, `fsync`, `os.replace`.
