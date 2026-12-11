---
titulo: Bugs e riscos identificados
versao: 1.1
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc
---

# Bugs e riscos — v1.1

**Mudança da v1.1:** o quadro-resumo ganhou as colunas **Situação** e **Roadmap**, cruzando cada achado com as frentes A-F, a auditoria de 09/12/2026 e as issues abertas. O detalhamento técnico (seção 3) não mudou. Matriz completa no documento 06.

## 1. Escala de severidade

1. **Alta** — perda ou corrupção de dados, falha de segurança explorável ou parada geral.
2. **Média** — falha de uma operação importante em situação plausível de uso.
3. **Baixa** — comportamento incorreto em situação rara, ou efeito apenas cosmético/de espaço em disco.

A coluna **Status** indica: **reproduzido** (executado com o código real), **confirmado por leitura** (o caminho do código não deixa dúvida) ou **hipótese** (depende do Windows real para confirmar).

## 2. Quadro-resumo

| # | Achado | Severidade | Status | Situação | Roadmap |
|---|---|---|---|---|---|
| 1 | Jogo/contexto iniciado por hífen derruba o worker | Média-baixa | Reproduzido | Novo | **F9** |
| 2 | Cortes fora da checagem de "ocupado" | **Média-alta** | Confirmado por leitura | Complementa #130 e C3 | **F10** |
| 3 | Fila ignora atualização em andamento | Média | Confirmado por leitura | Complementa E3 e #123 | **F11** |
| 4 | Workers órfãos após queda do servidor | Média | Hipótese | Complementa F2 e #136 | **F2** |
| 5 | Colisão de cache da prévia de áudio | Baixa | Confirmado por leitura | Novo | **C6** |
| 6 | Nomes de arquivo inválidos no Windows | Baixa | Reproduzido | **Duplicata** | **#132** |
| 7 | Checkpoint ignora modelo e glossário; temporários acumulam | Baixa-média | Confirmado por leitura | Novo | **F12** |
| 8 | Configuração de texto perde `#`, aspas e apóstrofos | Baixa | Confirmado por leitura | Complementa D2 e #143 | **D2** |
| 9 | Renomear não leva o arquivo de capítulos junto | Baixa | Confirmado por leitura | Complementa C5 | **C5** |
| 10 | Escrita não atômica de `settings.json` e conexões sem `finally` | Baixa-média | Confirmado por leitura | Complementa #131 | **F13** |
| 11 | Ollama local disputa VRAM sem controle | Baixa-média | Confirmado por leitura | Complementa B11 e #136 | **D2/B11** |
| 12 | Suspender pode hibernar; subpastas do OBS | Baixa | Já registrado | **Duplicata** | **#132** |

Protótipo no patch `prototipos/propostas-correcoes-v1.0.patch`: itens 1, 2 (lote), 3 e 5, além de F14 (cabeçalhos) e F16 (pillow).

## 3. Detalhamento

### 3.1 Bug 1 — Jogo ou contexto iniciado por hífen derruba o worker

1. **Local:** `app/worker_control.py:470` monta `"--game", manual_game, "--context", extra_context` como argumentos separados.
2. **Causa:** o `argparse` do worker interpreta um valor de um único termo que começa com `-` (ex.: `-ARK-`, `--`) como outra opção.
3. **Reprodução:** executar `python -m app.worker ... --game -ARK-` → `worker: error: argument --game: expected one argument`, código de saída **2**.
4. **Efeito:** o processamento não começa e `reconcile_worker_processes` registra a saída como **queda** (relatório de erro desnecessário).
5. **Correção:** usar a forma `--game=<valor>` (protótipo incluído, com teste).

### 3.2 Bug 2 — Cortes fora da checagem de "ocupado"

1. **Local:** `app/cut_batch.py` guarda o lote em `_JOBS` (memória); `app/routers/media.py` executa o **corte avulso** dentro da própria requisição; `_ensure_not_busy` e `_launch_worker_locked` (`app/worker_control.py:169` e `:372`) olham só `ACTIVE_PROCESSES`.
2. **Cenário:** durante um lote de cortes, o usuário renomeia o vídeo, roda a normalização (que substitui o MKV com `os.replace`) ou reprocessa com normalização.
3. **Efeito:** cortes falhos ou corrompidos; no Windows, `PermissionError` ao substituir arquivo aberto.
4. **Correção:** expor `cut_batch.running_video_id()` e checá-lo em `_ensure_not_busy` e `_launch_worker_locked` (protótipo incluído). O **corte avulso** precisa de registro próprio (ver doc. 05, item 3).

### 3.3 Bug 3 — Fila ignora atualização em andamento

1. **Local:** `app/queue_manager.py` (`tick`) e `app/routers/update.py:36` (`_ensure_idle_for_update` só confere `ACTIVE_PROCESSES`).
2. **Cenário:** a atualização por git (merge + `pip install`, que pode levar vários minutos) está rodando e o agendador chega no próximo item da fila.
3. **Efeito:** worker iniciado com código novo e dependências ainda antigas; na atualização por instalador, `os._exit(0)` (`app/updater.py:465`) encerra o servidor com cortes ou coleta de vozes ainda em execução.
4. **Correção:** `tick()` devolve `"updating"` enquanto `updater.get_apply_state()["state"] == "running"` (protótipo incluído); `_ensure_idle_for_update` deve checar também cortes em lote.

### 3.4 Risco 4 — Workers órfãos após queda do servidor

1. **Local:** `worker_control._spawn_worker` cria o processo com `CREATE_NO_WINDOW`/`start_new_session`; `ACTIVE_PROCESSES` vive só na memória; `database.reset_interrupted_tasks` zera o status no boot.
2. **Cenário (hipótese a confirmar no Windows):** o console do servidor é fechado ou o processo cai durante uma transcrição. O worker continua vivo e escrevendo no banco; após reiniciar, o painel mostra o vídeo como livre.
3. **Efeito:** segundo worker no mesmo vídeo → **falta de VRAM** e colisão de checkpoints.
4. **Correção proposta:** associar workers a um **Job Object** do Windows com `KILL_ON_JOB_CLOSE`, e gravar o PID em `job_history` para adoção ou encerramento no boot (doc. 05, item 4).

### 3.5 Bug 5 — Colisão de cache da prévia de áudio

1. **Local:** `app/routers/media.py:84` usa `int(s)` e `int(e)` no nome do arquivo de cache.
2. **Efeito:** janelas como 10,2–15,7 s e 10,9–15,1 s reaproveitam o mesmo WAV; a prévia toca o trecho errado.
3. **Correção:** chave em milissegundos (protótipo incluído).

### 3.6 Bug 6 — Nomes de arquivo inválidos no Windows

1. **Local:** `app/lossless_media.py:67` (`sanitize_filename`).
2. **Reprodução:** `CON`, `nul`, `COM1`, `aux.txt`, `título.` e caracteres de controle passam inalterados.
3. **Efeito:** falha ao criar corte/arquivo quando o título sugerido pela IA cai nesses casos; caminhos longos podem ultrapassar `MAX_PATH`.
4. **Correção:** remover caracteres de controle, ponto/espaço finais, prefixar nomes reservados e limitar o caminho completo (já citado no #132).

### 3.7 Risco 7 — Checkpoint e temporários

1. **Local:** `app/transcription/pipeline.py:128` — assinatura `nome|tamanho|mtime`.
2. **Efeito:** ao repetir após falha, a transcrição antiga é reaproveitada **mesmo depois de trocar o glossário, o idioma ou o modelo**.
3. **Espaço em disco:** pastas `TEMP_DIR/video_{id}_work` de trabalhos com erro (`app/worker.py:146`) não são limpas.
4. **Correção:** incluir modelo, idioma e hash do glossário na assinatura; limpar temporários de erro com mais de N dias.

### 3.8 Bug 8 — Configuração de texto alterada silenciosamente

1. **Local:** `app/env_settings.py:235` substitui `"`, `'` e `#` por espaço.
2. **Efeito:** um nome de grupo como `Banido's #1` vira `Banido s  1` sem aviso.
3. **Correção:** gravar o valor entre aspas com escape no `.env`, ou recusar com mensagem explicando o caractere.

### 3.9 Bug 9 — Renomear não leva o arquivo de capítulos

1. **Local:** `app/routers/media.py:267` grava `<nome> - capitulos.txt` ao lado do MKV; a rota de renomear não move esse arquivo.
2. **Efeito:** arquivo órfão com o nome antigo.

### 3.10 Risco 10 — Persistência

1. `database.save_setting` (`app/database.py:156`) grava `settings.json` sem arquivo temporário + `os.replace`; queda de energia no meio corrompe o arquivo.
2. `get_connection` é usado 28 vezes em `database.py` sem `try/finally` nem gerenciador de contexto; uma exceção deixa a conexão aberta até o coletor de lixo.
3. Não há **versão de esquema** (`PRAGMA user_version`); as migrações são `ALTER TABLE` avulsos.

### 3.11 Risco 11 — Ollama local e VRAM

`GPU_MODES = ("full",)` (`app/worker_control.py:38`) não considera que o modo `ai_only` com Ollama local também ocupa a GPU; dois trabalhos simultâneos podem esgotar a VRAM.

### 3.12 Itens já registrados no #132

Reanálise sobrescreve escolhas do usuário, suspender pode hibernar, subpastas do OBS e avisos `ruff B023/B007`. Mantidos aqui apenas por completude.
