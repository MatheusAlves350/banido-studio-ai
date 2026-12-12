---
titulo: Terceira rodada de caça a bugs — atualizador, configuração, painel, logs e exceções
versao: 1.3
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc
situacao: documento de análise; nada aqui foi aplicado à main
---

# Terceira rodada: atualizador, configuração, painel, logs e exceções — v1.3

## 1. Objetivo e método

As rodadas anteriores cobriram o processamento (v1.0), o cruzamento com o roteiro (v1.1) e os cortes com vídeos sintéticos (v1.2). Esta rodada olhou as partes que **ainda não tinham sido exercitadas**: o **atualizador** (git e instalador), a **configuração** (`.env`, assistente de primeira abertura, instalador PowerShell), o **painel** (rotas de reinício, tratamento de erro no JavaScript), os **logs** e o **tratamento de exceções**, além do **backup e restauração**.

**Analogia:** as rodadas anteriores testaram o motor do carro. Esta testou a ignição, o painel de instrumentos e o que acontece quando alguém desliga a chave com o motor girando.

1. **Leitura dirigida** de `updater.py`, `release_updater.py`, `routers/update.py`, `env_settings.py`, `first_run.py`, `config.py`, `main.py`, `queue_manager.py`, `cut_batch.py`, `backup.py`, `problem_report.py`, dos `api()` do frontend e dos scripts `installer/*.ps1` e `Iniciar_Banido_Studio.bat`.
2. **Execução** com o `TestClient` do FastAPI numa pasta de dados temporária (`BANIDO_BASE_DIR`), trocando por dublês apenas as ações perigosas (reiniciar o servidor, desligar o PC e iniciar worker).
3. **Emulação** do PowerShell 5.1 para o instalador (leitura ANSI de arquivo sem BOM), porque o ambiente de análise não tem Windows.
4. Os **398 testes** continuam passando; nenhuma linha do aplicativo foi alterada.

O roteiro está em **[prototipos/reproducao-terceira-rodada-v1.3.py](prototipos/reproducao-terceira-rodada-v1.3.py)** e imprime "REPRODUZIDO" ou "não reproduzido" para cada item. Resultado em 12/12/2026: **9 de 9 itens reproduzidos**.

## 2. Quadro-resumo

A escala de severidade é a mesma do documento 02.

| Código | Achado | Severidade | Reproduzido | Relação com o roteiro |
|---|---|---|---|---|
| **F25** | Reiniciar, atualizar ou desligar o PC sem olhar cortes nem a atualização em andamento | **Média-alta** | Sim (4 caminhos) | Amplia **F10** e **F11** |
| **F26** | Instalador corrompe no `.env` uma pasta de dados com acento | Média | Sim (emulação do PowerShell 5.1) | Novo; complementa **#24** |
| **F27** | Erro inesperado no servidor vira "SyntaxError"/"Erro 500" na tela e não fica em log | Média | Sim | Complementa **E6** e **F3** |
| **F28** | Restaurar um backup ressuscita a fila antiga e o "desligar ao terminar" | Média | Sim | Complementa **F4** e **E3** |
| **F29** | Logs de jobs, inícios, quedas e atualizações acumulam sem limite | Baixa | Por leitura | Complementa **F12** (temporários) |

## 3. Detalhamento

### 3.1 F25 — Reiniciar, atualizar ou desligar o PC sem olhar cortes nem a atualização

1. **Causa comum:** as únicas travas antes de encerrar o servidor ou o PC olham `ACTIVE_PROCESSES` (workers). O **lote de cortes** roda numa thread dentro do servidor (`cut_batch._JOBS`) e a **atualização** roda noutra (`updater._apply_state`); nenhuma das duas é consultada.
2. **Caminhos reproduzidos:**
   1. **F25a — reiniciar durante a instalação de dependências.** `POST /api/update/restart` (`app/routers/update.py:58`) responde 200 e chama `schedule_restart` mesmo com `_apply_state["state"] == "running"`. Se o `pip install` estiver no meio, o `os._exit` encerra o servidor e o launcher sobe a versão nova **com as bibliotecas pela metade**. É o pior cenário: o programa pode não abrir mais. O caminho mais provável é a tela **Configurações avançadas** ou o **assistente**, que chamam essa rota logo depois de salvar (`app/static/env-settings.js:188`, `app/static/setup.js:141`), por exemplo em outra aba.
   2. **F25b — reiniciar com lote de cortes rodando.** Mesma rota; o lote some da tela, o corte em andamento fica pela metade (ver F18) e os que faltavam não são feitos, sem aviso.
   3. **F25c — aplicar atualização com lote de cortes rodando.** `_ensure_idle_for_update` deixa passar. Na instalação pelo `.exe`, `schedule_restart(code=0)` encerra o servidor 2,5 s depois de abrir o instalador. (O F11 da v1.1 já apontava a fila; este é o caso dos cortes.)
   4. **F25d — fim da fila desliga o PC com lote de cortes rodando.** `queue_manager.tick` (`app/queue_manager.py:307`) só olha workers e itens da fila. Com "desligar ao terminar", `shutdown /s /t 0` é executado com o lote ainda gravando.
3. **Agravante:** `stay_awake` (impedir suspensão) só é usado pelo worker (`app/worker.py:666`). Lote de cortes e atualização não impedem que o Windows durma no meio.
4. **Agravante 2:** `os._exit` pula o encerramento do FastAPI (`lifespan`), então qualquer worker ainda vivo vira órfão (risco 4 da v1.0) e o `ffmpeg` de um corte continua gravando sem dono.
5. **Proposta:** uma função única `app/busy.py::motivos_para_nao_encerrar()` que junte workers, `cut_batch.running_job_id()` e `updater.get_apply_state()["state"] == "running"`, usada por `_ensure_idle_for_update`, pela rota de reinício, por `tick()` antes da ação de energia e pelo `_ensure_not_busy` do F10. O lote de cortes e a atualização passam a usar `stay_awake`. Especificação completa no documento 09, item E-01.

### 3.2 F26 — Instalador corrompe no `.env` uma pasta de dados com acento

1. **Local:** `installer/Instalar.ps1:260-282` (`LerEnv` e `GravarEnv`).
2. **Causa:** `Get-Content` sem `-Encoding` no **Windows PowerShell 5.1** (o `powershell.exe` que o Inno Setup chama) lê arquivos **sem BOM** como **ANSI (cp1252)**. O próprio `InstalarSemPerguntas.ps1` registra esse comportamento no cabeçalho. `GravarEnv` grava em **UTF-8 sem BOM**. Cada chamada lê UTF-8 como ANSI e regrava, e o texto acentuado é codificado de novo a cada passagem.
3. **Sequência numa instalação nova:** copia `.env.example` → grava `BANIDO_BASE_DIR` (correto) → comenta `BANIDO_OBS_DIR`, `BANIDO_CLIPS_DIR`, `BANIDO_VOICE_BANK_DIR` e `BANIDO_MODELS_DIR` (quatro chamadas a `GravarEnv`, cada uma relendo o arquivo como ANSI).
4. **Reprodução por emulação:** pasta escolhida `C:/Users/João/Vídeos/BanidoStudio/data`; o programa passaria a usar `C:/Users/JoÃƒÆ’Ã†â€™Ãƒâ€šÃ‚Â£o/...`. O `config.py` cria essa pasta com nome estranho e grava ali gravações, banco, modelos e cortes.
5. **Também afetados:** os comentários do `.env` (ficam ilegíveis, sem efeito) e `installer/Desinstalar.ps1:48`, que lê `BANIDO_BASE_DIR` do mesmo jeito para decidir o que manter.
6. **Quando acontece:** pasta de dados com acento ou cedilha, inclusive dentro do perfil de um usuário chamado, por exemplo, "João" ou "Conceição". O padrão do instalador (`<disco>:\BanidoStudio\data`) não tem acento, por isso o problema ainda não apareceu.
7. **Não confirmado no Windows real:** a emulação reproduz a regra documentada do PowerShell 5.1; o teste W-07 do documento 10 confirma em 5 minutos.
8. **Proposta:** `Get-Content -Encoding UTF8` em `LerEnv` e `GravarEnv` (as duas cópias, em `Instalar.ps1` e `Desinstalar.ps1`) e um teste em `tests/test_installer_scripts.py` que proíba `Get-Content` sem `-Encoding`. Especificação no documento 09, item E-06.

### 3.3 F27 — Erro inesperado vira "SyntaxError"/"Erro 500" e não fica em log

1. **Local:** `app/main.py` não registra um tratador global de exceções. O FastAPI responde **500 em texto puro** ("Internal Server Error").
2. **Reprodução:** rota de renomear com o arquivo em uso (`PermissionError [WinError 32]`, comum quando o vídeo está aberto no player). Resultado: HTTP 500, `content-type: text/plain`, corpo `Internal Server Error`.
3. **O que o usuário vê:** em `app/static/js/highlights.js` (corte avulso), `res.json()` falha e a mensagem fica "Erro ao gerar corte manual: SyntaxError: Unexpected token 'I'...". Nos outros sete `api()` do frontend aparece só "Erro 500". Nenhum dos dois diz o que fazer, contrariando o E6.
4. **O que se perde:** o traceback vai só para a janela de console do servidor, que o usuário leigo costuma fechar. **Nenhum arquivo da pasta de logs** recebe o erro (conferido na reprodução), e o relatório de problema (F3) lê só `job_*.log` e os relatórios de queda.
5. **Achados relacionados:**
   1. **F27c:** `problem_report.collect_logs` não inclui `update_*.log`; uma atualização que falhou no `pip` fica fora do relatório (reproduzido).
   2. O agendador da fila imprime só o nome da exceção (`queue_manager.py:399`), sem mensagem nem traceback, e repete a cada 5 s.
   3. A rota de renomear muda o arquivo no disco **antes** de gravar no banco; se o banco falhar, o vídeo aponta para um caminho que não existe mais. É raro (há `busy_timeout` de 30 s), mas não há volta.
6. **Proposta:** tratador global que grave o traceback em `logs/servidor.log` (rotativo, 1 MB x 3) e devolva JSON `{"detail": <mensagem simples>, "codigo": "ERRO_INESPERADO"}` usando `friendly_errors`; `collect_logs` passa a incluir `servidor.log` e `update_*.log`; o agendador grava o traceback no mesmo log. Especificação no documento 09, item E-07.

### 3.4 F28 — Restaurar backup ressuscita a fila antiga e o "desligar ao terminar"

1. **Local:** `app/backup.py:286` (`restore_backup`) copia o banco inteiro com `src.backup(dst)` e preserva só as chaves secretas e a pasta de backup (`_current_preserved_settings`, linha 255).
2. **Causa:** a tabela `process_queue` e as chaves `queue_after`, `queue_start_at`, `queue_batch_active`, `queue_power_action` e `queue_power_deadline` voltam ao estado do dia do backup. O backup **automático semanal** é feito na abertura do programa (`main.py:45`), então pode capturar uma fila montada para a noite.
3. **Reprodução:** fila com um vídeo para as 23:00 e "desligar ao terminar" → backup → fila esvaziada e ação desligada → restauração dias depois → o primeiro `tick()` **inicia o processamento** do vídeo antigo e `queue_after` volta a `shutdown`.
4. **Efeito:** o usuário restaura um backup para recuperar as vozes e, em seguida, o programa reprocessa vídeos já prontos (o que pode sobrescrever títulos e nomes confirmados, ponto pendente da **#132**) e **desliga o PC** ao terminar.
5. **Caso extremo:** se o backup foi feito dentro da janela de 60 s do aviso de desligar, `queue_power_action` volta com o prazo vencido e o PC desliga no primeiro `tick()` depois da restauração.
6. **Proposta:** na restauração, apagar os itens `waiting`/`running` da `process_queue` (ou marcá-los como "cancelado pela restauração") e preservar os valores **atuais** de todas as chaves `queue_*`, além das secretas. Especificação no documento 09, item E-08.

### 3.5 F29 — Logs acumulam sem limite

1. **Local:** `LOGS_DIR` recebe `job_<id>.log`, `job_<id>_boot.log`, relatórios de queda do F1 (`job_<id>_crash_report.txt` e afins), `update_<data>.log` e o arquivo temporário de restrições do torch. Nada é apagado; só a pasta de prévias tem limpeza (`security.prune_directory`).
2. **Efeito:** baixo. Ocupa disco aos poucos e deixa a pasta difícil de navegar quando o Matheus precisa mandar um log à mão.
3. **Proposta:** na abertura, apagar logs com mais de 90 dias, mantendo sempre os 50 mais novos e qualquer relatório de queda ainda não lido. Pode ir no mesmo PR da limpeza de temporários do F12.

## 4. O que foi conferido e está correto

1. **Atualizador por git:** usa `merge --ff-only`, bloqueia com arquivos alterados e commits locais, e trava `torch`/`torchaudio` com `pip freeze` antes do `pip install`, evitando trocar a versão CUDA pela de CPU.
2. **Atualizador por instalador:** aceita só endereços das releases do repositório, confere tamanho, o cabeçalho `MZ` e o SHA-256 quando existe, grava em `.part` e só renomeia no fim. O F18 dos cortes poderia copiar esse padrão.
3. **`upsert_env`** (painel) grava o `.env` de forma atômica com arquivo temporário e `os.replace`.
4. **Launcher `.bat`:** o laço de reinício fica num bloco único, então uma atualização que reescreva o `.bat` não quebra a execução em andamento.
5. **Restauração de backup:** confere caminhos dentro do ZIP contra a pasta de vozes e aplica as migrações (#131).
6. **Corte avulso no frontend:** recusa tempos inválidos antes de chamar o servidor.

## 5. Limites desta rodada

1. O F26 foi reproduzido por **emulação**; falta o teste W-07 no Windows.
2. O comportamento de `shutdown /s /t 0` com um `ffmpeg` gravando (se o Windows espera ou mata o processo) depende do Windows real; teste W-05.
3. O efeito de `os._exit` sobre o `pip` filho (continua rodando ou morre) depende do Windows; em ambos os casos o ambiente fica inconsistente.

## 6. Encaixe no roteiro

1. **P0:** F25 (junto com F10 e F11, porque os três usam a mesma função de "ocupado") e F26 (duas linhas no PowerShell e um teste).
2. **P1:** F27 (tratador global e logs no relatório) e F28 (restauração sem fila).
3. **P2:** F29.
4. Nada desta rodada contraria as decisões registradas: não envolve YouTube, Shorts nem assinatura (E1), e todas as correções evitam configuração manual.
