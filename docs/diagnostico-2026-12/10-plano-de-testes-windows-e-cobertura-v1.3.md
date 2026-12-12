---
titulo: Plano de testes no Windows e lacunas de cobertura automática
versao: 1.3
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc
situacao: documento de planejamento; nenhum teste foi executado no Windows
---

# Plano de testes no Windows e lacunas de cobertura — v1.3

## 1. Por que este documento existe

Todas as rodadas de diagnóstico rodaram em **Linux**, sem OBS, sem jogo e sem o PowerShell do Windows. A CI também não tem máquina Windows. Isso deixa três tipos de dúvida que só o PC real resolve:

1. **Achados que dependem do Windows** e ficaram como hipótese ou emulação (F21, F22, F26, risco 4 dos workers órfãos, comportamento do `shutdown` com FFmpeg gravando).
2. **O patch de protótipo da v1.0** (`prototipos/propostas-correcoes-v1.0.patch`), que passou nos testes em Linux mas **nunca rodou no Windows**.
3. **Itens já mesclados sem teste real**, listados nas pendências de 10/12 do roteiro: F1, E4, E3, E5, F8, F4, D5 em 4K, C1/C3/C4, B8 e os PRs #136 a #140.

A segunda parte (seção 6) mostra o que a suíte automática **não cobre** hoje e propõe testes que reduzem a dependência do teste manual.

**Analogia:** os testes automáticos são o simulador de voo; o roteiro abaixo é o voo de verdade, com checklist, para confirmar que o simulador não deixou passar nada.

## 2. Preparação (uma vez, cerca de 20 minutos)

1. **PC:** o do Matheus (RTX 4060). Quando possível, repetir W-01, W-06 e W-15 no PC mais fraco de um amigo.
2. **Gravação curta de teste:** 2 a 5 minutos no OBS, com as **6 faixas de áudio** de sempre e alguém falando no Discord. Copiar para uma pasta à parte e usar só a cópia.
3. **Programas de apoio:** Gerenciador de Tarefas (aba Detalhes), Visualizador de Eventos e um player (VLC ou o Filmes e TV).
4. **Pasta de anotações:** um arquivo de texto ou a tabela da seção 5, preenchida a cada teste.
5. **Backup antes de começar:** em "Backup", exportar um `.zip` completo. Vários testes mexem em fila, backup e configurações.
6. **Duas abas do painel** abertas no mesmo navegador facilitam os testes de concorrência.

## 3. Roteiro por sessões

O roteiro foi agrupado para caber em **quatro sessões de 30 a 45 minutos**. A coluna "Quando" diz se o teste serve **agora** (para confirmar o problema na versão atual) ou **depois** da correção indicada.

| Sessão | Testes | Tempo | Precisa de |
|---|---|---|---|
| **A. Instalação e atualização** | W-01, W-07, W-02, W-03 | 45 min | Instalador da última release, internet |
| **B. Cortes e servidor** | W-04, W-05, W-06, W-08, W-10, W-13 | 45 min | Gravação de teste |
| **C. Fila, backup e processos** | W-09, W-14, W-16 | 40 min | Gravação de teste, backup feito |
| **D. Jogo, OBS e discos lentos** | W-11, W-12, W-15 | 45 min ou mais | OBS, um jogo, Google Drive ou HD externo |

## 4. Casos de teste

### W-01 — Instalação limpa padrão

1. **Objetivo:** confirmar que o caminho feliz continua funcionando antes de testar o resto.
2. **Quando:** agora e a cada release.
3. **Passos:** rodar o instalador da última release numa pasta nova; aceitar a pasta de dados padrão; abrir pelo atalho; completar o assistente de primeira abertura.
4. **Esperado:** o painel abre sozinho no navegador; "Diagnóstico" sem itens vermelhos; o `.env` da pasta do programa abre legível no Bloco de Notas, com os comentários acentuados corretos.
5. **Anotar:** tempo total da instalação e qualquer aviso do SmartScreen (esperado, porque o E1 está adiado).

### W-02 — Atualização pelo instalador com o painel aberto

1. **Objetivo:** conferir o caminho `release_updater` (download, SHA-256, `/SILENT`) e o que acontece se o UAC for recusado.
2. **Quando:** agora (precisa de uma release mais nova que a instalada).
3. **Passos:** com uma versão anterior instalada, clicar em "Atualizar"; numa segunda rodada, **recusar** o pedido de permissão do Windows.
4. **Esperado:** com permissão, o programa fecha, instala e reabre sozinho. **Com a recusa**, hoje o servidor já está fechando e o painel não volta (observação do documento 08); anotar se o painel reabre, se aparece alguma mensagem e o que fica na pasta `%TEMP%`.
5. **Repetir:** clicar em "Atualizar" duas vezes seguidas, com o primeiro instalador ainda aberto. Anotar se aparece erro de arquivo em uso (`WinError 32`), porque o download usa sempre o mesmo nome em `%TEMP%`.

### W-03 — Atualização por git e reinício pelo launcher

1. **Objetivo:** conferir `merge --ff-only`, `pip install` com as restrições do torch e o laço de reinício do `Iniciar_Banido_Studio.bat`.
2. **Quando:** só se alguém usa a instalação por git (cópia do repositório); depois do E-18 para o caso de falha.
3. **Passos:** numa cópia git atrás da `main`, clicar em "Atualizar" e depois em "Reiniciar".
4. **Esperado:** a janela do servidor reinicia sozinha (código de saída 3) e a versão mostrada muda. Conferir em "Diagnóstico" que a linha de bibliotecas de GPU continua com o mesmo `torch` (as restrições impedem trocar CUDA por CPU).
5. **Caso de falha (depois do E-18):** desligar a internet logo depois do `merge` para o `pip` falhar; esperado "voltou para a versão anterior".

### W-04 — Lote de cortes contra reiniciar, atualizar, renomear e corte avulso

1. **Objetivo:** confirmar F10, F17 e F25 no Windows e, depois, as correções E-01 e E-02.
2. **Quando:** agora (para ver o problema) e depois de E-01 e E-02.
3. **Passos:**
   1. Na gravação de teste, iniciar um **lote de cortes** com pelo menos 5 destaques.
   2. Na segunda aba, enquanto o lote roda: tentar **renomear** o vídeo; abrir "Configurações avançadas" e **salvar** sem mudar nada (isso pede reinício); tentar **Atualizar**.
   3. Em outra rodada, durante o lote, fazer um **corte avulso** de um destaque com **o mesmo título** de um item do lote.
4. **Esperado hoje (problema):** renomear e salvar são aceitos; o lote some ou falha; o corte avulso e o do lote podem virar um único arquivo.
5. **Esperado depois da correção:** cada ação responde com aviso "Há uma fila de cortes em andamento…"; os dois cortes de mesmo título viram `Título.mkv` e `Título (2).mkv`, ambos tocando o trecho certo.
6. **Anotar:** mensagens exibidas e arquivos que sobraram na pasta de cortes (inclusive `.parcial.mkv` depois do E-02).

### W-05 — Desligar ao terminar com corte em andamento

1. **Objetivo:** ver o que o Windows faz com `shutdown /s /t 0` enquanto o FFmpeg grava (F25d), e confirmar a correção do E-01.
2. **Quando:** depois do E-01. **Hoje**, só se aceitar perder o corte em andamento (o PC desliga).
3. **Passos:** fila com um vídeo curto já processado (para terminar rápido), "Ao terminar: desligar", e um lote de cortes longo iniciado logo antes de a fila acabar.
4. **Esperado depois da correção:** o aviso de 60 s aparece, mas o desligamento **espera** o lote terminar; quando o lote acaba, o PC desliga.
5. **Anotar:** se o Windows pediu para fechar programas, quanto tempo esperou e se o corte final abre no player.

### W-06 — O PC não dorme no meio do lote de cortes nem da atualização

1. **Objetivo:** conferir E4 (já mesclado, nunca testado) e a extensão proposta no E-01 para cortes e atualização.
2. **Quando:** agora para o processamento (E4) e depois do E-01 para cortes.
3. **Passos:** em "Energia" do Windows, deixar a suspensão em **1 minuto** (voltar ao normal depois); iniciar um processamento completo e, numa segunda rodada, um lote de cortes longo; não tocar no PC.
4. **Esperado:** o PC não suspende enquanto o trabalho roda e suspende 1 minuto depois que termina. Hoje, no lote de cortes, o esperado é que **suspenda** (problema registrado no F25).

### W-07 — Pasta de dados com acento no instalador

1. **Objetivo:** confirmar o F26 no PowerShell 5.1 real e, depois, a correção E-06.
2. **Quando:** agora e depois do E-06.
3. **Passos:** instalação nova escolhendo uma pasta de dados com acento e cedilha, por exemplo `C:\Testes\Conceição Vídeos\data`.
4. **Esperado hoje (problema):** abrir o `.env` no Bloco de Notas e ver `BANIDO_BASE_DIR` com caracteres estranhos no lugar do "ç" e do "í"; o Explorer mostra uma pasta nova com nome estranho em `C:\Testes`.
5. **Esperado depois:** o caminho aparece igual ao escolhido e o programa usa a pasta certa.
6. **Limpeza:** desinstalar e apagar as pastas de teste.

### W-08 — Renomear com o vídeo aberto no player

1. **Objetivo:** ver a mensagem do F27 e confirmar a correção E-07.
2. **Quando:** agora e depois do E-07.
3. **Passos:** abrir a gravação de teste no player e, com ela tocando, renomear pelo painel.
4. **Esperado hoje:** "Erro 500" ou mensagem técnica; nada em `logs`.
5. **Esperado depois:** a mensagem simples "O Windows não deixou o programa mexer em um arquivo, porque ele está em uso…" e uma entrada em `logs\servidor.log`; o vídeo continua com o nome antigo e aparece normalmente na biblioteca.
6. **Bônus:** gerar "Relatar um problema" e conferir que o `.zip` contém `servidor.log`.

### W-09 — Restaurar backup com fila agendada

1. **Objetivo:** confirmar o F28 e a correção E-08.
2. **Quando:** depois do E-08. **Hoje** só com "Ao terminar: nada", para não desligar o PC.
3. **Passos:** colocar a gravação de teste na fila para as 23:00; exportar um backup; esvaziar a fila; restaurar o backup.
4. **Esperado hoje:** a fila volta com o vídeo agendado.
5. **Esperado depois:** a fila fica vazia e o resumo da restauração avisa que ela foi esvaziada.

### W-10 — Sincronia do corte rápido

1. **Objetivo:** medir o tamanho real do F19 com o intervalo de quadro-chave do OBS de cada PC e confirmar o E-03.
2. **Quando:** agora e depois do E-03.
3. **Passos:** anotar o "Intervalo de quadro-chave" do OBS (Configurações > Saída > Gravação); fazer três cortes rápidos de 10 s em pontos diferentes; abrir cada um no player.
4. **Esperado hoje:** os primeiros segundos sem som e conferência amarela.
5. **Esperado depois:** som desde o primeiro quadro, conferência verde e nota "começa X s antes do ponto escolhido".

### W-11 — Arquivo no Google Drive não baixado ou HD externo dormindo

1. **Objetivo:** confirmar o F21 e o E-05.
2. **Quando:** agora (com cuidado: o painel pode ficar em "Exportando…") e depois do E-05.
3. **Passos:** apontar a pasta do OBS para uma pasta do Google Drive em modo "somente on-line" com uma gravação, ou para um HD externo que entrou em repouso; pedir a prévia de áudio e um corte.
4. **Esperado hoje:** a ação pode ficar parada por vários minutos.
5. **Esperado depois:** em até 60 s, a mensagem "O arquivo demorou demais para responder…".

### W-12 — Normalização em lote com OBS gravando ou jogo aberto

1. **Objetivo:** confirmar o F22 e o E-09, e a hipótese de `os.replace` falhar em arquivo que o OBS mantém aberto.
2. **Quando:** agora e depois do E-09.
3. **Passos:** iniciar uma gravação no OBS; **pausá-la** por mais de 60 s; com ela pausada, rodar "Normalizar tudo". Numa segunda rodada, abrir um jogo em tela cheia durante o lote.
4. **Esperado hoje:** o lote continua com o jogo aberto; a gravação pausada pode entrar no lote e falhar no fim com arquivo em uso.
5. **Esperado depois:** o lote pausa com a mesma mensagem da transcrição e pula a gravação em curso.
6. **Anotar:** a queda de quadros no jogo durante o lote (contador do OBS ou do jogo), que ajuda a decidir a prioridade.

### W-13 — Renomear só trocando maiúsculas, e caminhos longos

1. **Objetivo:** dois casos que só o Windows tem: sistema de arquivos que não diferencia maiúsculas e o limite de 260 caracteres (`MAX_PATH`).
2. **Quando:** agora e depois do E-04 e do E-20.
3. **Passos:**
   1. Renomear um vídeo para "noite" e depois para "Noite".
   2. Usar uma pasta de cortes com caminho longo (aninhar pastas até ~200 caracteres) e cortar um destaque com título de 100 letras.
4. **Esperado:** no 3.1, o nome muda para "Noite" sem virar "Noite (2)" e a legenda acompanha. No 3.2, ou o corte funciona, ou aparece uma mensagem clara de caminho longo (não um erro técnico).

### W-14 — Workers órfãos ao fechar a janela do servidor

1. **Objetivo:** confirmar a hipótese do risco 4 e a correção E-19.
2. **Quando:** agora e depois do E-19.
3. **Passos:** iniciar um processamento completo; quando estiver transcrevendo, **fechar a janela preta do servidor** no X; abrir o Gerenciador de Tarefas, aba Detalhes, e procurar `python.exe` e `ffmpeg.exe`.
4. **Esperado hoje (hipótese):** o `python.exe` do worker continua rodando e usando a placa.
5. **Esperado depois:** nenhum processo do Banido Studio sobra 10 s depois de fechar.
6. **Anotar:** reabrir o programa e ver se o vídeo aparece como livre; se aparecer e o worker antigo ainda estiver vivo, não reprocessar (risco de falta de memória de vídeo).

### W-15 — Itens mesclados que nunca rodaram no Windows

Lista das pendências de 10/12 do roteiro, com o que observar em cada uma. Cada linha leva poucos minutos e pode ser feita aos poucos.

| Item | O que fazer | Esperado |
|---|---|---|
| **F1** (caixa-preta da queda) | Só se a queda 0xC0000409 acontecer de novo: abrir "Relatar um problema" logo depois | O `.zip` traz o relatório de queda com módulo e etapa |
| **E4** (não suspender e avisar) | Coberto pelo W-06; conferir também a notificação do Windows no fim | Notificação aparece; Discord só se configurado |
| **E3** (fila noturna) | Fila com dois vídeos curtos e início em 5 minutos, "Ao terminar: nada" | Os dois rodam em sequência no horário |
| **E5** (conferência do OBS) | Abrir a tela do OBS no painel | Mostra as configurações reais e explica cada uma |
| **F8** (espaço em disco) | Rodar com `BANIDO_SIMULAR_ESPACO_LIVRE_GB=1` no `.env` | Aviso e bloqueio com mensagem simples |
| **F4** (backup) | Exportar, importar num PC de amigo e restaurar | Vozes aparecem no outro PC |
| **D5** (mosaico em 4K) | Processar uma gravação 4K de 1 h e cronometrar o mosaico | Mosaico em segundos, não minutos |
| **C1/C3/C4** (prévia, lote, conferência) | Coberto por W-04 e W-10 | — |
| **B8** (mosaicos adicionais) | Gravação com troca de jogo no meio | Mosaicos extras perto da troca |
| **#136 a #140** (travas, FFmpeg parado, avisos) | Tentar processar dois vídeos ao mesmo tempo; confirmar voz durante processamento | Recusa com mensagem clara; "Bibliotecas de GPU" no Diagnóstico |

### W-16 — Patch de protótipo da v1.0 no Windows

1. **Objetivo:** o patch `prototipos/propostas-correcoes-v1.0.patch` (F9, F10 parcial, F11, C6, F14 cabeçalhos, F16 pillow) passou em Linux, mas nunca rodou no Windows. Este teste é opcional e serve só se o patch for usado como base dos PRs E-01, E-10, E-11, E-14 e E-15.
2. **Quando:** antes de abrir esses PRs, numa **cópia local** do programa (nunca na instalação do dia a dia).
3. **Passos:** numa cópia git, `git apply` do patch; `runtime\python.exe -m pip install -r requirements-dev.txt`; `runtime\python.exe -m pytest -q`; abrir o painel e conferir: jogo "-ARK-" na tela de processar (F9), duas prévias de áudio próximas (C6), cabeçalhos `X-Frame-Options` nas ferramentas do navegador (F14) e "Diagnóstico" com Pillow 13 (F16).
4. **Esperado:** todos os testes passam e cada conferência funciona.

## 5. Tabela para anotar os resultados

| Código | Data | PC (meu / amigo) | Antes ou depois da correção | Resultado (passou / falhou / não deu) | Observação |
|---|---|---|---|---|---|
| W-01 | | | | | |
| W-02 | | | | | |
| … | | | | | |

Um resultado "falhou" no teste **de hoje** é o esperado para os itens que confirmam um problema; o importante é anotar **o que** aconteceu, porque isso ajusta a prioridade no backlog (documento 11).

## 6. Lacunas de cobertura automática

### 6.1 Situação medida em 12/12/2026

Suíte: **398 testes**, cobertura total **62%**, piso da CI **55%**. Medido com `pytest --cov=app`.

| Módulo | Cobertura | O que está sem teste (linhas conferidas) | Achados ligados |
|---|---|---|---|
| `lossless_media.py` | 44% | `rename_mkv_and_srt` inteira (94–135), caminhos de corte sem recodificar, capítulos no MKV | F17–F20, F23 |
| `routers/media.py` | 51% | Rota de renomear (46–65), rotas do lote de cortes (173–212), embutir capítulos (221–240) | F10, F25, F27 |
| `updater.py` | 65% | `_run_apply` depois do fetch (332–361), `_run_apply_installer` (387–425), `schedule_restart` (458–466) | F15, F25 |
| `worker_control.py` | 42% | Início do worker, reconciliação, `kill_process_tree` | F9, risco 4 |
| `worker.py` | 10% | Todos os modos, inclusive `normalize_batch` | F22 |
| `transcription/pipeline.py` | 9% | Assinatura do checkpoint e laço de blocos | F12 |
| `routers/setup.py` | 49% | Gravação do assistente (76–106) | F25 (reinício) |
| `game_guard.py` | 52% | Detecção de gravação ativa por data de modificação | F22 |

### 6.2 Testes propostos

Cada teste roda em Linux, sem GPU e sem rede, e pode entrar no mesmo PR da especificação ligada ou num PR só de testes.

| Código | Teste | Onde | Ganho estimado | Ligado a |
|---|---|---|---|---|
| **T-01** | `rename_mkv_and_srt` com arquivos vazios em pasta temporária: nome livre, legenda antiga, capítulos, falha de renomeação | `tests/test_renomear.py` | `lossless_media` +5 pontos | E-04 |
| **T-02** | Rotas de renomear e embutir capítulos com `TestClient` e dublês de `rename_mkv_and_srt` e `embed_chapters_into_mkv` | `tests/test_routes.py` | `routers/media` +15 | E-01, E-07 |
| **T-03** | Rotas do lote de cortes (iniciar, consultar, cancelar) com dublê de `export_lossless_highlight` | `tests/test_cut_batch.py` | `routers/media` +10 | E-01 |
| **T-04** | `_run_apply` com repositório git temporário: fetch que falha, merge que não é avanço rápido, `pip` que falha | `tests/test_updater.py` | `updater` +12 | E-18 |
| **T-05** | `_run_apply_installer` e `schedule_restart` com dublês de `subprocess.Popen` e `os._exit` | `tests/test_updater.py` | `updater` +8 | E-01 |
| **T-06** | `launch_worker_subprocess` e `reconcile_worker_processes` com um "worker" falso (`python -c "import time; time.sleep(30)"`), e `kill_process_tree` | `tests/test_processos_ativos.py` | `worker_control` +15 | E-10, E-19 |
| **T-07** | Laço do `normalize_batch` extraído para uma função pura (lista de vídeos, verificador de pausa e normalizador injetados) | `tests/test_game_guard.py` | `worker` +5 | E-09 |
| **T-08** | Função de assinatura do checkpoint extraída de `pipeline.py` | `tests/test_core.py` | `pipeline` +2 | E-12 |
| **T-09** | Gravação do assistente de primeira abertura até o pedido de reinício | `tests/test_first_run.py` | `routers/setup` +30 | E-01 |
| **T-10** | `detect_active_obs_recording` com arquivos temporários e `os.utime` | `tests/test_game_guard.py` | `game_guard` +10 | E-09 |
| **T-11** | Ponta a ponta com MKV sintético de 20 s e 6 faixas: cadastrar, cortar, capítulos `.txt` (sem transcrição) | `tests/test_ponta_a_ponta.py` | Vários | **F5** do roteiro |
| **T-12** | Job **Windows** na CI rodando só `pytest -q` (sem GPU), para pegar diferenças de caminho, maiúsculas e codificação | `.github/workflows` | — | F5, F26 |

**Estimativa:** com T-01 a T-10, a cobertura total sobe de **62%** para algo entre **66% e 68%**. A estimativa é aproximada, feita pelas linhas descobertas de cada módulo. Mais importante que o número é que os caminhos dos achados F17 a F28 passam a ter teste.

**Observação sobre o T-12:** o repositório é **público** hoje, e em repositório público os minutos de Windows na CI são gratuitos. Se ele voltar a ser privado, esses minutos passam a contar em dobro na cota. Por isso o custo não impede o T-12 agora.

### 6.3 O que continua só manual

1. Comportamento do `shutdown`, do UAC e do repouso do Windows (W-02, W-05, W-06).
2. OBS gravando de verdade e jogo em tela cheia (W-12).
3. Google Drive e discos lentos (W-11).
4. Queda 0xC0000409 (F1 e issue #127), que depende do trio de versões da GPU.
