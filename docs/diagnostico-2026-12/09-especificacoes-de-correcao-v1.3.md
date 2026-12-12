---
titulo: Especificações de correção prontas para implementação, com testes de aceite
versao: 1.3
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc
situacao: documento de planejamento; nenhuma correção foi aplicada
---

# Especificações de correção — v1.3

## 1. Para que serve este documento

Os documentos 02, 07 e 08 dizem **o que está errado**. Este diz **como corrigir**, no nível de detalhe que permite a quem implementa abrir um PR pequeno sem precisar reler o diagnóstico inteiro. Cada especificação tem um código **E-xx** e cabe, de propósito, em **um PR simples**.

**Analogia:** os documentos anteriores são o laudo do mecânico; este é a ordem de serviço, com a peça, o torque do parafuso e o teste de rodagem que prova que o conserto funcionou.

### 1.1 Como cada especificação está organizada

1. **Achados cobertos:** códigos dos documentos 02, 07 e 08.
2. **Comportamento esperado:** o que o usuário passa a ver.
3. **Mudanças:** arquivos e funções, na ordem em que devem ser alteradas.
4. **Fora do escopo:** o que **não** entra no PR, para mantê-lo pequeno.
5. **Testes de aceite automáticos:** nome do arquivo de teste e casos no formato "dado / quando / então". O PR só está pronto quando todos passam, junto com a suíte atual (398 testes), `ruff` e `mypy`.
6. **Teste manual no Windows:** código W-xx do documento 10, quando o comportamento depende do sistema real.
7. **Tamanho, risco e dependências.**

### 1.2 Regras que valem para todas

1. Nenhuma mudança exige configuração manual dos usuários.
2. Mensagens novas seguem o padrão do **E6** ("o que aconteceu" + "o que fazer"), em português simples, e entram na tabela de `app/friendly_errors.py` quando forem erros.
3. Nenhuma especificação mexe em publicação no YouTube, Shorts, monetização ou assinatura do instalador (decisões registradas).
4. Testes não dependem de GPU, de rede nem do Windows; o que depende do Windows vai para o documento 10.

## 2. Ordem sugerida dos PRs

| Ordem | Código | Título curto | Achados | Prioridade | Tamanho |
|---|---|---|---|---|---|
| 1 | **E-01** | Função única de "ocupado" | F10, F11, F25 | P0 | Pequeno |
| 2 | **E-02** | Corte com nome reservado e arquivo parcial | F17, F18 | P0 | Pequeno |
| 3 | **E-06** | Instalador lê e grava o `.env` em UTF-8 | F26 | P0 | Mínimo |
| 4 | **E-07** | Tratador global de erros e log do servidor | F27 | P1 | Pequeno |
| 5 | **E-08** | Restaurar backup sem fila nem desligar | F28 | P1 | Mínimo |
| 6 | **E-03** | Corte rápido com som desde o início | F19 | P1 | Pequeno |
| 7 | **E-04** | Renomear MKV, legenda e capítulos juntos | F20, Bug 9 | P1 | Pequeno |
| 8 | **E-09** | Lotes pausam durante jogo e gravação | F22 | P1 | Pequeno |
| 9 | **E-05** | Tempo limite no FFmpeg e FFprobe | F21 | P2 | Médio |
| 10 | **E-10** | Argumentos do worker na forma `--opcao=valor` | F9 | P2 | Mínimo |
| 11 | **E-11** | Prévia de áudio com chave em milissegundos | C6 | P2 | Mínimo |
| 12 | **E-16** | `#` e apóstrofo preservados no editor do `.env` | Bug 8 (D2) | P2 | Mínimo |
| 13 | **E-17** | Tempos não finitos e segmento nulo | F23, F24 | P2 | Mínimo |
| 14 | **E-15** | `pillow <14` | F16 | P2 | Mínimo |
| 15 | **E-20** | Nomes reservados do Windows | #132 item 2 | P2 | Pequeno |
| 16 | **E-12** | Checkpoint ciente da configuração e limpeza de sobras | F12, F29 | P2 | Pequeno |
| 17 | **E-14** | Endurecimento do painel | F14 | P2 | Pequeno |
| 18 | **E-13** | Persistência segura | F13 | P3 | Médio (2 PRs) |
| 19 | **E-18** | Atualização por git com desfazer | F15 | P3 | Médio |
| 20 | **E-19** | Workers presos a um Job Object | Risco 4 (F2) | P3 | Médio |

**Critério da ordem:** primeiro o que pode **perder trabalho ou deixar o programa sem abrir** (E-01, E-02, E-06), depois o que **confunde o usuário leigo** (E-07, E-08, E-03, E-04, E-09), e por fim higiene e prevenção. E-01 vem antes de todos porque E-08 e E-09 reaproveitam a função que ele cria.

---

## 3. Especificações P0

### E-01 — Função única de "ocupado"

1. **Achados cobertos:** F10 (cortes fora das travas), F11 (fila e cortes durante atualização), F25a a F25d (reiniciar, atualizar e desligar o PC ignorando cortes e atualização), agravante de suspensão do F25.
2. **Comportamento esperado:**
   1. Enquanto houver **processamento**, **lote de cortes**, **corte avulso** ou **atualização** em andamento, as ações que encerram ou substituem algo respondem **409** com uma frase que diz **o que está rodando** e **o que fazer** ("Há uma fila de cortes em andamento (3 de 8). Aguarde terminar ou cancele a fila.").
   2. A fila noturna **espera** a atualização terminar antes de iniciar o próximo vídeo e **adia** a ação de energia (desligar ou suspender) enquanto houver corte em andamento.
   3. O PC **não suspende** no meio de um lote de cortes nem de uma atualização.
3. **Mudanças:**
   1. Criar `app/busy.py` com `motivos_ocupado(video_id: int | None = None, *, incluir_cortes=True, incluir_atualizacao=True) -> list[str]`. Ela junta: `worker_control.ACTIVE_PROCESSES` (após `reconcile_worker_processes()`), `cut_batch.running_job_id()` e o vídeo desse lote, um registro de **cortes avulsos** em andamento (item 3.3) e `updater.get_apply_state()["state"] == "running"`. Devolve frases prontas para o usuário; lista vazia significa livre.
   2. Em `app/cut_batch.py`, acrescentar `running_video_id() -> int | None` e o progresso (`feitos/total`) para a frase.
   3. Em `app/routers/media.py`, registrar o **corte avulso** num conjunto protegido por trava (`with corte_avulso_em_andamento(video_id):`), para que ele também conte como ocupado.
   4. `worker_control._ensure_not_busy` e `_launch_worker_locked`: consultar `motivos_ocupado(video_id)` em vez de olhar só `ACTIVE_PROCESSES`. O próprio lote de cortes passa seu `busy_check` sem se contar (parâmetro `ignorar_lote=job_id`).
   5. `routers/update.py::_ensure_idle_for_update` (usado por `apply` e `restart`) e `routers/backup.py` (restauração, linha 94): usar `motivos_ocupado()`.
   6. `queue_manager.tick`: devolver `"updating"` enquanto a atualização roda; antes de chamar `power(acao)`, se houver corte em andamento, **adiar** o prazo em 60 s e devolver `"waiting_power"` (não cancelar a ação: o usuário pediu para desligar ao final).
   7. `cut_batch._run` e `updater._run_apply`/`_run_apply_installer`: envolver o trabalho com `keep_awake.stay_awake()`.
4. **Fora do escopo:** a coleta de vozes e o recálculo do banco de vozes (já têm trava própria, `SPEAKER_CONFIRM_LOCK`); interface nova (as mensagens 409 já aparecem nos avisos atuais).
5. **Testes de aceite automáticos** (`tests/test_busy.py`, novo):
   1. Dado um lote de cortes falso em `cut_batch._JOBS` com estado `running`, quando chamar `POST /api/update/restart`, então a resposta é **409** e `schedule_restart` **não** é chamado.
   2. Dado `updater._apply_state["state"] = "running"`, quando chamar `POST /api/update/restart`, então **409**.
   3. Dado um lote de cortes rodando, quando chamar `POST /api/update/apply`, então **409**.
   4. Dado um lote de cortes rodando no vídeo 1, quando chamar `POST /api/rename/1` ou `POST /api/embed-chapters/1`, então **409** com a palavra "cortes" na mensagem.
   5. Dado um lote de cortes rodando, quando `tick()` encontrar `queue_power_action = "shutdown"` com prazo vencido, então devolve `"waiting_power"`, o dublê de `power` **não** é chamado e o prazo é empurrado.
   6. Dada atualização em andamento e item `waiting` na fila, quando `tick()`, então devolve `"updating"` e o dublê de `launcher` não é chamado.
   7. Dado um corte avulso em andamento (dublê de `export_lossless_highlight` que espera um `threading.Event`), quando outra requisição tentar reiniciar, então **409**.
   8. Dado nada em andamento, quando chamar as mesmas rotas, então o comportamento atual é mantido (regressão).
   9. O roteiro `prototipos/reproducao-terceira-rodada-v1.3.py` passa a imprimir "não reproduzido" em F25a a F25d.
6. **Teste manual no Windows:** W-04, W-05 e W-06.
7. **Tamanho e risco:** cerca de 120 linhas de código e 150 de teste. Risco baixo: só acrescenta recusas. O protótipo `propostas-correcoes-v1.0.patch` já tem a parte do lote (F10) e a resposta `"updating"` (F11) e pode servir de ponto de partida.
8. **Depende de:** nada.

### E-02 — Corte com nome reservado e gravação em arquivo parcial

1. **Achados cobertos:** F17 (dois cortes com o mesmo título se sobrescrevem) e F18 (corte que falha deixa arquivo parcial com nome final).
2. **Comportamento esperado:**
   1. Dois cortes com o mesmo título, ao mesmo tempo, geram **dois arquivos** (`Título.mkv` e `Título (2).mkv`), cada um com o trecho pedido.
   2. Um corte que falha **não deixa arquivo** com o nome final; o parcial é apagado.
   3. Disco cheio no meio do corte mostra a mensagem simples que já existe na tabela do E6 (`sem_espaco_disco`: "Acabou o espaço no disco. Libere espaço…"), e não o fim do log do FFmpeg.
3. **Mudanças** (só em `app/lossless_media.py`):
   1. Nova `_reservar_caminho(path) -> Path`: dentro de uma `threading.Lock` do módulo, procura o primeiro nome livre como `_unique_path` e o cria vazio com `os.open(..., O_CREAT | O_EXCL)`; em `FileExistsError`, tenta o próximo sufixo.
   2. `export_lossless_highlight` grava em `<nome>.parcial.mkv` na mesma pasta; no sucesso, `os.replace` para o nome reservado; em qualquer exceção (incluindo `KeyboardInterrupt`), apaga o parcial e o reservado vazio.
   3. Manter `-y` apenas para o arquivo `.parcial` (que é sempre novo).
   4. Na falha, montar o erro devolvido com `friendly_errors.friendly_text(stderr)`, guardando o fim do log do FFmpeg só no log do servidor. A tabela já reconhece `No space left on device`, `Errno 28`, `WinError 112` e "not enough space on the disk" (conferido em 12/12), então não é preciso padrão novo.
4. **Fora do escopo:** cortes do mosaico e da miniatura; troca da estimativa de espaço do C3.
5. **Testes de aceite automáticos** (`tests/test_corte_concorrente.py`, novo; usa vídeo sintético de 20 s gerado por FFmpeg, pulado se o FFmpeg não existir, como em `test_clip_verify.py`):
   1. Dado um vídeo sintético, quando duas threads exportarem 1–4 s e 10–18 s com o título "Mesmo título", então existem **dois** arquivos, com durações de cerca de 3 s e 8 s (tolerância de 1 s).
   2. Dado um `subprocess.run` falso que grava 1 KB no destino e levanta `CalledProcessError`, quando exportar, então **nenhum** arquivo com o título fica na pasta de cortes.
   3. Dado o mesmo dublê com `stderr` contendo "No space left on device", então a mensagem devolvida começa com "Acabou o espaço no disco".
   4. `_reservar_caminho` chamado 50 vezes em 8 threads para o mesmo nome devolve 50 caminhos diferentes.
6. **Teste manual no Windows:** W-04 (passo do lote mais corte avulso com o mesmo título).
7. **Tamanho e risco:** cerca de 60 linhas. Risco baixo; o único efeito colateral é um arquivo `.parcial.mkv` visível durante o corte.
8. **Depende de:** nada. O padrão é o mesmo que `release_updater.py` já usa para o instalador (`.part` + renomear).

### E-06 — Instalador lê e grava o `.env` em UTF-8

1. **Achado coberto:** F26.
2. **Comportamento esperado:** uma pasta de dados com acento ou cedilha (ex.: `C:\Users\João\BanidoStudio\data`) chega ao `.env` exatamente como escolhida, e os comentários do `.env` continuam legíveis.
3. **Mudanças:**
   1. `installer/Instalar.ps1`, `LerEnv` (linha 262) e `GravarEnv` (linha 271): `Get-Content $arq -Encoding UTF8`.
   2. `installer/Instalar.ps1`, linha 406 (`Get-Content $pth.FullName`): lê o arquivo `python*._pth` do Python embutido, que é ASCII, então não está quebrado. Mesmo assim, acrescentar `-Encoding ASCII` para que o teste do item 5.1 possa proibir `Get-Content` sem codificação sem exceções.
   3. `installer/Desinstalar.ps1`, `LerEnv` (linha 48): o mesmo.
   4. Ao gravar o `.env`, continuar em UTF-8 **sem BOM** (o `config._load_dotenv` lê UTF-8 e um BOM grudaria na primeira chave).
4. **Fora do escopo:** migrar os scripts para PowerShell 7.
5. **Testes de aceite automáticos** (acrescentar em `tests/test_installer_scripts.py`):
   1. Nenhuma linha dos `.ps1` do instalador chama `Get-Content` sem `-Encoding` (expressão regular sobre o texto do script).
   2. Teste de emulação (o mesmo do roteiro v1.3): simular cinco passagens de leitura e gravação com a regra do PowerShell 5.1 corrigida e conferir que `BANIDO_BASE_DIR` sai igual à entrada com "João" e "Vídeos".
6. **Teste manual no Windows:** W-07.
7. **Tamanho e risco:** quatro linhas. Risco mínimo; `-Encoding UTF8` existe desde o PowerShell 3.
8. **Depende de:** nada.

---

## 4. Especificações P1

### E-07 — Tratador global de erros e log do servidor

1. **Achados cobertos:** F27a (500 em texto puro), F27b (traceback só no console), F27c (relatório sem `update_*.log`), traceback ausente no agendador da fila.
2. **Comportamento esperado:**
   1. Um erro inesperado em qualquer rota devolve **JSON** com a mensagem simples do E6, por exemplo: `{"detail": "O Windows não deixou o programa mexer em um arquivo, porque ele está em uso. Feche o OBS, o player de vídeo…", "codigo": "arquivo_em_uso"}`.
   2. O traceback completo vai para `logs/servidor.log`, com data e rota.
   3. "Relatar um problema" passa a incluir `servidor.log` e os `update_*.log` das últimas 24 h.
3. **Mudanças:**
   1. `app/main.py`: `@app.exception_handler(Exception)` que chama `friendly_errors.explain(str(exc))`, grava o traceback com `logging.getLogger("banido.servidor")` e responde 500 em JSON. **Não** capturar `HTTPException` (o FastAPI já trata).
   2. Configurar o logger com `RotatingFileHandler(LOGS_DIR / "servidor.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")` no `lifespan`.
   3. `friendly_errors` já reconhece `PermissionError`, `WinError 32` e "being used by another process" (`arquivo_em_uso`, conferido em 12/12); não é preciso padrão novo. O tratador só precisa chamar `explain`.
   4. `problem_report.collect_logs`: aceitar uma lista de padrões (`job_*.log`, `update_*.log`, `servidor.log*`) e manter o limite de 2 MB.
   5. `queue_manager` (linha 399): `logging.getLogger("banido.fila").exception(...)` além do `print`.
   6. `app/static/js/highlights.js`: trocar os dois `await res.json()` sem proteção pelo `api()` comum de `app/static/js/api.js`.
4. **Fora do escopo:** unificar os oito `api()` duplicados do frontend (fica para o item de qualidade do documento 12).
5. **Testes de aceite automáticos** (`tests/test_erros_inesperados.py`, novo):
   1. Dada uma rota de teste registrada só no teste que levanta `PermissionError("[WinError 32] ...")`, quando chamada com `TestClient(app, raise_server_exceptions=False)`, então **500**, `content-type` JSON e `detail` em português sem a palavra "Traceback".
   2. Depois do item 1, `servidor.log` existe e contém "Traceback" e o nome da rota.
   3. Dado um `update_20261212-1200.log` na pasta de logs, `collect_logs` devolve uma chave `logs/update_20261212-1200.log`.
   4. `HTTPException(409)` continua chegando com o `detail` original (regressão).
   5. O teste de varredura de vazamento do F3 continua passando com o `servidor.log` incluído (o tratador não grava cabeçalhos com o token).
6. **Teste manual no Windows:** W-08.
7. **Tamanho e risco:** cerca de 70 linhas. Risco baixo. Cuidado: o tratador não pode gravar o corpo da requisição, porque ele pode conter chaves de API (tela de configurações).
8. **Depende de:** nada.

### E-08 — Restaurar backup sem fila nem desligar

1. **Achado coberto:** F28.
2. **Comportamento esperado:** depois de restaurar um backup, a fila fica **vazia de itens pendentes**, a opção "ao terminar" e o horário de início ficam **como estavam antes da restauração**, e o resumo da restauração diz "A fila de processamento foi esvaziada para não reprocessar vídeos antigos."
3. **Mudanças** (só em `app/backup.py`):
   1. `_current_preserved_settings`: preservar também todas as chaves que começam com `queue_` (os `K_*` de `queue_manager`), além das secretas e da pasta de backup.
   2. `_migrate_restored_db`: depois de `queue_manager.ensure_table()`, apagar os itens `waiting` e `running` da `process_queue` (a fila só conhece os estados `waiting`, `running`, `done` e `failed`; não há "cancelado") e zerar `queue_power_action` e `queue_power_deadline`. Itens `done` e `failed` ficam, porque são histórico. Não chamar `cancel_waiting()`, que apagaria também o horário de início **atual** preservado no item 3.1.
   3. Acrescentar a frase ao dicionário devolvido por `restore_backup`.
4. **Fora do escopo:** permitir escolher o que restaurar (vozes sem banco, por exemplo).
5. **Testes de aceite automáticos** (acrescentar em `tests/test_backup.py`):
   1. Dado um backup feito com um item `waiting`, `queue_after = "shutdown"` e `queue_batch_active = "1"`, quando restaurar sobre uma fila vazia com `queue_after = "none"`, então `list_items()` não tem itens `waiting`/`running` e `queue_after` continua `"none"`.
   2. Dado o mesmo cenário, quando `tick(now=agora + 7 dias)` com dublê de `launcher`, então devolve `"idle"` e o dublê não é chamado.
   3. Dado um backup feito com `queue_power_action = "shutdown"` e prazo vencido, quando restaurar e chamar `tick()`, então o dublê de `power` **não** é chamado.
   4. O resumo devolvido contém "fila".
6. **Teste manual no Windows:** W-09.
7. **Tamanho e risco:** cerca de 25 linhas. Risco mínimo.
8. **Depende de:** nada.

### E-03 — Corte rápido com som desde o início e conferência honesta

1. **Achado coberto:** F19.
2. **Comportamento esperado:**
   1. O corte rápido (sem `exact_cut`) começa no **quadro-chave anterior** ao ponto escolhido, com **imagem e som juntos** desde o primeiro quadro.
   2. A conferência do C4 deixa de mostrar o aviso amarelo de sincronia nesses cortes. Quando o corte começar mais cedo que o pedido, mostra uma nota neutra: "O corte começa 2,4 s antes do ponto escolhido (corte rápido)."
3. **Mudanças:**
   1. `app/lossless_media.py`: nova `_keyframe_anterior(mkv_path, t) -> float` usando `ffprobe -select_streams v:0 -skip_frame nokey -show_entries frame=pts_time -read_intervals <t-15>%<t+0.1>` (janela curta para não ler o arquivo inteiro), com tempo limite do E-05 quando existir. Se não achar, usa `t`.
   2. No caminho rápido (linha 180), usar esse instante como `-ss` **de entrada** e como início do filtro de áudio, para que as duas faixas comecem juntas.
   3. `app/clip_verify.py` (linhas 112 a 117): receber `requested_start_offset` e comparar o início do áudio com o do vídeo **depois** de descontar esse deslocamento; a nota do item 2.2 é `notice` só quando passar de 1 s, sem mudar a cor para amarelo.
4. **Fora do escopo:** sugerir no painel do OBS um intervalo de quadro-chave de 2 s (ideia registrada para o E5, a decidir).
5. **Testes de aceite automáticos** (acrescentar em `tests/test_clip_verify.py` ou novo `tests/test_corte_rapido.py`, com vídeo sintético que tem quadro-chave a cada 5 s, `-g 150` a 30 fps):
   1. Dado um corte rápido de 7 s a 12 s, então o vídeo e o áudio do resultado começam com diferença menor que 0,1 s.
   2. Dado o mesmo corte, então a duração fica entre 7 s e 12,5 s (começa no quadro-chave de 5 s).
   3. Dado o mesmo corte, então o estado da conferência é `"ok"` e a nota menciona "antes do ponto escolhido".
   4. Dado `exact_cut=True`, então o comportamento atual é mantido (regressão).
6. **Teste manual no Windows:** W-10.
7. **Tamanho e risco:** cerca de 50 linhas. Risco médio-baixo: muda o arquivo gerado. Por isso o teste 5.2 trava a duração máxima.
8. **Depende de:** nada; fica melhor depois do E-05.

### E-04 — Renomear MKV, legenda e capítulos juntos

1. **Achados cobertos:** F20 (MKV pareado com a legenda errada) e Bug 9 do documento 02 (o `- capitulos.txt` fica com o nome antigo).
2. **Comportamento esperado:** os três arquivos (`.mkv`, `.srt` e ` - capitulos.txt`) recebem **o mesmo nome-base**; se qualquer um dos três nomes novos já existir, **os três** ganham o mesmo sufixo " (2)".
3. **Mudanças:**
   1. `app/lossless_media.py::rename_mkv_and_srt`: calcular o nome-base livre considerando os três destinos juntos (nova `_nome_base_livre(pasta, base, sufixos)`), renomear o MKV e depois os acompanhantes.
   2. Se a renomeação de um acompanhante falhar, devolver um aviso no resultado (`"aviso": "A legenda não pôde ser renomeada: ..."`) em vez de só imprimir.
   3. `app/routers/media.py::rename_video`: gravar no banco **antes** de responder (como hoje) e, se `update_video_paths_after_rename` falhar, desfazer a renomeação do MKV (`new_path.rename(old_path)`) para não deixar o banco apontando para um arquivo que não existe (observação do F27).
4. **Fora do escopo:** mudança só de maiúsculas no Windows (vai para o teste manual W-13); nomes reservados (E-20).
5. **Testes de aceite automáticos** (acrescentar em `tests/test_core.py` ou novo `tests/test_renomear.py`):
   1. Dado `V.mkv`, `V.srt` e uma legenda antiga `V - ARK - Noite.srt`, quando renomear para "Noite"/"ARK", então existem `... Noite (2).mkv` e `... Noite (2).srt`, e a legenda antiga continua intacta.
   2. Dado `V - capitulos.txt`, quando renomear, então o `.txt` acompanha o nome novo.
   3. Dado um `update_video_paths_after_rename` falso que levanta erro, quando chamar a rota, então o MKV volta ao nome antigo e a resposta é um erro em JSON.
6. **Teste manual no Windows:** W-13.
7. **Tamanho e risco:** cerca de 50 linhas. Risco baixo.
8. **Depende de:** E-07 (para a resposta em JSON no teste 5.3); pode ir antes se o teste 5.3 checar só o arquivo.

### E-09 — Lotes pausam durante jogo e gravação

1. **Achado coberto:** F22.
2. **Comportamento esperado:** "Normalizar tudo" e o lote de cortes **pausam entre um vídeo e outro** quando o jogo ou o OBS estão ativos, com a mesma mensagem e o mesmo botão "Continuar mesmo assim" da transcrição; o vídeo que o OBS está gravando é **pulado** com aviso.
3. **Mudanças:**
   1. `app/worker.py` (modo `normalize_batch`, a partir da linha 204): antes de cada vídeo, chamar `game_guard.wait_while_paused(OBS_RECORDINGS_DIR, resume_flag_path, watched_processes=..., progress_cb=...)` com os mesmos argumentos que `transcription/pipeline.py:722` usa; antes de normalizar, pular o arquivo se `detect_active_obs_recording(..., recent_sec=60)` devolver o nome dele.
   2. `app/cut_batch.py::_run`: chamar `detect_pause_reason` entre itens; se houver motivo, marcar o item como "aguardando" e esperar como `wait_while_paused`, respeitando o cancelamento do lote.
4. **Fora do escopo:** pausar no meio de um único vídeo; mosaicos extras.
5. **Testes de aceite automáticos** (acrescentar em `tests/test_game_guard.py` e `tests/test_cut_batch.py`):
   1. Dado um `detect_pause_reason` falso que devolve um motivo duas vezes e depois `None`, quando o lote de cortes roda dois itens, então o segundo só começa depois da terceira consulta.
   2. Dado o lote cancelado durante a pausa, então o lote termina sem iniciar o item seguinte.
   3. Dado um vídeo cujo arquivo foi modificado há 5 s, quando o lote de normalização chegar nele (função extraída para teste, sem subprocesso), então ele é contado como pulado.
6. **Teste manual no Windows:** W-12.
7. **Tamanho e risco:** cerca de 40 linhas. Risco baixo.
8. **Depende de:** nada.

---

## 5. Especificações P2

### E-05 — Tempo limite no FFmpeg e FFprobe

1. **Achado coberto:** F21 (15 chamadas sem tempo limite).
2. **Comportamento esperado:** um arquivo que não responde (Google Drive não baixado, HD externo dormindo) devolve em até 60 s: "O arquivo demorou demais para responder. Se ele está no Google Drive, deixe-o disponível off-line."
3. **Mudanças:**
   1. `app/ffmpeg_tools.py` (novo, pequeno) com `FFPROBE_TIMEOUT = 60` e `run_ffprobe(args, **kw)` que repassa `timeout=` e converte `subprocess.TimeoutExpired` em `RuntimeError` com a frase do item 2.
   2. Trocar as chamadas de **inspeção** (`ffprobe`) listadas no documento 07, item 3.5, por `run_ffprobe`.
   3. Para chamadas de **gravação** (cortes, mosaicos), usar um tempo limite proporcional à duração (`max(120, duração_do_trecho * 4)` segundos), não um valor fixo.
   4. Padrão novo em `friendly_errors` para `TimeoutExpired`.
4. **Fora do escopo:** a detecção de travamento por progresso do `audio_pipeline` (já existe e fica como está).
5. **Testes de aceite automáticos** (`tests/test_tempo_limite_ffmpeg.py`, novo):
   1. Um teste de varredura da árvore sintática (como o do documento 07) falha se aparecer `subprocess.run` com `ffprobe` ou `ffmpeg` sem `timeout=` no pacote `app`.
   2. Dado `subprocess.run` falso que levanta `TimeoutExpired`, `run_ffprobe` levanta `RuntimeError` com "demorou demais".
6. **Teste manual no Windows:** W-11.
7. **Tamanho e risco:** cerca de 80 linhas espalhadas por 7 arquivos. Risco médio-baixo: um limite curto demais quebraria vídeos longos, por isso a gravação usa limite proporcional.
8. **Depende de:** nada.

### E-10 — Argumentos do worker na forma `--opcao=valor`

1. **Achado coberto:** F9 (jogo ou contexto começando por hífen derruba o worker).
2. **Mudança:** `app/worker_control.py:465-474`, trocar os pares `"--game", valor` por `f"--game={valor}"` (idem `--context`, `--model`, `--engine`).
3. **Testes de aceite:** dado `manual_game="-ARK-"` e `extra_context="--"`, o `argparse` do worker (função de análise extraída, sem iniciar o processamento) devolve exatamente esses textos. O patch v1.0 já tem esse teste.
4. **Tamanho e risco:** quatro linhas; mínimo.

### E-11 — Prévia de áudio com chave em milissegundos

1. **Achado coberto:** C6.
2. **Mudança:** `app/routers/media.py:84`, usar `int(s * 1000)` e `int(e * 1000)` no nome do arquivo em cache (idem na prévia de vídeo, se usar o mesmo padrão).
3. **Teste de aceite:** dadas as janelas 10,2–15,7 s e 10,9–15,1 s, os nomes de cache são diferentes (função de nome extraída). O patch v1.0 já tem esse teste.
4. **Tamanho e risco:** duas linhas; mínimo.

### E-16 — `#` e apóstrofo preservados no editor do `.env`

1. **Achado coberto:** Bug 8 do documento 02 (ajuste do D2).
2. **Fato conferido nesta rodada:** `first_run._format_value` já grava o valor **entre aspas duplas** e `config._load_dotenv` **não trata `#` como comentário dentro do valor**. Portanto `#` e `'` podem ser preservados sem risco; só a aspa dupla precisa sair.
3. **Mudança:** `app/env_settings.py:235`, trocar `[\r\n\t\"'#]` por `[\r\n\t\"]`. Se o valor tiver `"`, recusar com "“Nome do grupo”: não use aspas duplas." em vez de trocar em silêncio.
4. **Testes de aceite** (`tests/test_env_settings.py`): `Banido's #1` é gravado e relido igual; um valor com `"` devolve erro na chave; a leitura pelo `config._load_dotenv` de um `.env` gravado pelo `upsert_env` devolve o texto original.
5. **Tamanho e risco:** duas linhas; mínimo.

### E-17 — Tempos não finitos e segmento nulo

1. **Achados cobertos:** F23 e F24.
2. **Mudanças:** `lossless_media._parse_ts_sec` devolve `None` quando `math.isfinite` for falso; `_build_chapter_entries` trata duração não finita como 0; `app/ai/youtube.py:110` ignora segmentos que não são dicionário.
3. **Testes de aceite:** `_build_chapter_entries([{"time": "inf"}], [], 100, "chapters")` e duração `nan` não levantam erro; `normalize_ai_data({"segments": [None]}, 100)` devolve participantes vazio. Acrescentar as duas estratégias ao teste de propriedades (Hypothesis) existente.
4. **Tamanho e risco:** seis linhas; mínimo.

### E-15 — `pillow <14`

1. **Achado coberto:** F16.
2. **Mudança:** `requirements.txt`, linha 19, de `pillow>=10.2.0,<13.0.0` para `pillow>=10.2.0,<14.0.0`.
3. **Teste de aceite:** suíte inteira passa com a versão 13 instalada (`test_thumbnails.py` e `test_mosaic_generator.py` são os que usam Pillow). Rodar `pip-audit -r requirements.txt` e anexar a saída ao PR.
4. **Tamanho e risco:** uma linha; baixo.

### E-20 — Nomes reservados do Windows em `sanitize_filename`

1. **Achado coberto:** item 2 da issue **#132** (duplicata confirmada nas rodadas v1.1 e v1.2). Este item **não** depende das duas decisões pendentes da #132.
2. **Mudanças** em `app/lossless_media.py::sanitize_filename`:
   1. Remover caracteres de controle (`\x00`–`\x1f`).
   2. Remover ponto e espaço do fim.
   3. Se o nome (sem extensão, em maiúsculas) for `CON`, `PRN`, `AUX`, `NUL`, `COM1`–`COM9` ou `LPT1`–`LPT9`, prefixar com `_`.
   4. Limitar o nome a 120 caracteres, cortando no último espaço.
3. **Testes de aceite:** `CON`, `nul`, `COM1`, `aux.txt`, `título.` e `a\x01b` geram nomes válidos; a estratégia de propriedades já existente continua passando.
4. **Tamanho e risco:** cerca de 20 linhas; baixo.

### E-12 — Checkpoint ciente da configuração e limpeza de sobras

1. **Achados cobertos:** F12 (checkpoint ignora modelo, idioma e glossário; temporários de erro acumulam) e F29 (logs sem limpeza).
2. **Mudanças:**
   1. `app/transcription/pipeline.py:128`: a assinatura passa a ser `nome|tamanho|mtime|modelo|idioma|sha1(glossário)[:12]`. Checkpoint com assinatura antiga é descartado com a linha de log "Configuração mudou desde a última tentativa: transcrevendo de novo."
   2. `app/database.py::startup_maintenance` (ou nova `app/limpeza.py` chamada no `lifespan`): apagar `TEMP_DIR/video_*_work` de vídeos **sem** processamento ativo e com modificação há mais de 14 dias; apagar `job_*.log`, `job_*_boot.log` e `update_*.log` com mais de 90 dias, mantendo sempre os 50 mais novos; nunca apagar relatórios de queda com menos de 90 dias.
3. **Testes de aceite:** trocar o glossário invalida o checkpoint (teste da função de assinatura isolada); com 60 logs antigos e 10 novos, sobram os 50 mais novos; pasta de trabalho de vídeo em processamento nunca é apagada.
4. **Tamanho e risco:** cerca de 60 linhas; baixo. O risco a evitar é apagar o checkpoint de um vídeo que o usuário vai retomar: por isso os 14 dias.

### E-14 — Endurecimento do painel

1. **Achado coberto:** F14 (itens 1.1 a 1.4 do documento 03).
2. **Mudanças:**
   1. `app/main.py`: middleware que acrescenta `X-Frame-Options: DENY` e `Content-Security-Policy: frame-ancestors 'none'` a todas as respostas (o patch v1.0 tem o protótipo).
   2. `app/security.py`: sessão aleatória por login (`secrets.token_urlsafe(32)`) guardada num dicionário com expiração de 7 dias; `is_valid_session` consulta o dicionário; `logout` remove a sessão.
   3. `/logout` só por POST, com o token do painel.
   4. `_FAILURES` com no máximo 1.000 IPs (descartar os mais antigos).
3. **Testes de aceite:** cabeçalhos presentes em `/` e `/api/...`; cookie copiado deixa de valer depois do logout; `GET /logout` devolve 405; 2.000 IPs diferentes deixam `_FAILURES` com no máximo 1.000 entradas.
4. **Tamanho e risco:** cerca de 60 linhas; baixo. Só o modo rede é afetado no uso real.
5. **Atenção:** conferi que a interface atual não tem botão de sair (nenhum `.js` ou `.html` chama `/logout`); a mudança para POST não quebra nada visível. Se um botão for criado depois, ele envia POST com o token.

---

## 6. Especificações P3

### E-13 — Persistência segura (dois PRs)

1. **Achado coberto:** F13.
2. **PR 1 (pequeno):** `database.save_setting` e `backup._rewrite_settings_json` gravam `settings.json` em arquivo temporário na mesma pasta e fazem `os.replace`. Teste: um `json.dump` falso que levanta erro no meio deixa o `settings.json` anterior intacto.
3. **PR 2 (médio):** `get_connection` vira gerenciador de contexto (`with get_connection() as conn:`) que fecha sempre; as 28 chamadas de `database.py` passam a usar `with`. Teste: um teste que abre e força erro em 100 chamadas e confere, por `sqlite3` em modo `immutable`, que não há conexão pendurada (ou conta conexões com um dublê).
4. **Fora do escopo agora:** `PRAGMA user_version` com migrações numeradas. Recomendo só depois do PR 2, porque mexe na mesma função `init_db` que o #131 usa na restauração.
5. **Risco:** médio no PR 2 pela quantidade de linhas tocadas; mitigado por ser uma troca mecânica.

### E-18 — Atualização por git com desfazer

1. **Achado coberto:** F15 (atualização segue a `main` e não volta atrás se o `pip` falhar).
2. **Comportamento esperado:** se o `pip install` falhar depois do `merge`, o atualizador volta ao commit anterior (`git reset --keep <commit_antes>`), reinstala as dependências antigas e mostra "A atualização falhou e o Banido Studio voltou para a versão anterior. Nada foi perdido."
3. **Mudanças:** em `app/updater.py::_run_apply`, guardar `HEAD` antes do merge; em falha do `pip`, desfazer e rodar `pip install -r requirements.txt` de novo com as restrições do torch já usadas.
4. **Fora do escopo:** seguir **tags estáveis** em vez da `main`. É uma decisão de fluxo do Matheus (como publica as versões) e fica registrada como pergunta no documento 11.
5. **Testes de aceite** (`tests/test_updater.py`, com repositório git temporário já usado nos testes atuais): `pip` falso que falha deixa `HEAD` igual ao de antes e o estado `"error"` com a frase do item 2.
6. **Teste manual no Windows:** W-03.
7. **Risco:** médio; o desfazer roda justamente quando algo já deu errado.

### E-19 — Workers presos a um Job Object

1. **Achado coberto:** risco 4 do documento 02 (workers órfãos), pré-requisito do **F2** (retomada automática).
2. **Comportamento esperado:** se o servidor fechar ou cair, os workers e o FFmpeg que eles abriram **fecham juntos**, sem processo órfão disputando a placa.
3. **Mudanças:** em `worker_control._spawn_worker`, no Windows, criar um Job Object com `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` (via `ctypes`, sem dependência nova) e associar o processo; guardar o identificador no módulo. Em outros sistemas, nada muda.
4. **Testes de aceite:** a função de criação do Job é chamada só quando `os.name == "nt"` (dublê de `ctypes`); em Linux o comando de início continua igual.
5. **Teste manual no Windows:** W-14 (fechar a janela do servidor durante uma transcrição e conferir no Gerenciador de Tarefas).
6. **Risco:** médio, porque só pode ser validado no Windows.

---

## 7. Itens de outras origens que não viraram especificação aqui

1. **#128** (limite de tokens), **#132 itens 1 e 3** e **#127** (versões da GPU) dependem de decisão ou dado do Matheus; estão no backlog (documento 11) como "aguardando você".
2. **A1, A3, A4, F2, F5, E7, B1, D1, A7** já têm escopo detalhado no projeto original (`escopo-detalhado-melhorias-sem-pr.md`); não repito.
3. **E9, E10, E11** (Modo Simples, bandeja, pasta monitorada) são features, não correções; continuam no roteiro como propostas.
4. **Qualidade 14 e 15** (`pip-audit`/Dependabot e cache-busting) entram no documento 11 com o esforço estimado.
