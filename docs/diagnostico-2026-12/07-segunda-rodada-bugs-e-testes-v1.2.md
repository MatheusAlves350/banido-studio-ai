---
titulo: Segunda rodada de caça a bugs, casos-limite e testes
versao: 1.2
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc
situacao: documento de análise; nada aqui foi aplicado à main
---

# Segunda rodada: bugs, casos-limite e testes — v1.2

## 1. Objetivo e método

Esta rodada procurou falhas que a leitura do código não mostra sozinha, **executando** o código em situações difíceis. Nenhuma linha do aplicativo foi alterada; todos os testes rodaram fora do repositório ou com a pasta de cortes apontada para uma pasta temporária.

1. **Fuzzing com Hypothesis** (cerca de 2 mil entradas aleatórias por função) nas funções puras que recebem dados da IA, do usuário ou do FFprobe: `normalize_ai_data`, `build_youtube_description`, `check_highlights`, `rank_highlights`, `validate_youtube_metadata`, `_build_chapter_entries`, `_parse_ts_sec`, `seconds_to_srt_time`, `sanitize_filename`, `sanitize_video_title`, `parse_ai_json_response`, `parse_glossary_text` e outras.
2. **Vídeos sintéticos gerados com FFmpeg**: MKV com **6 faixas de áudio** (como a gravação do OBS), nome com acento, espaço, emoji, colchetes e `#`, pasta com cedilha, arquivo truncado e arquivo gravado sem índice (como uma gravação em andamento).
3. **Cortes reais** com `export_lossless_highlight` nas cinco combinações de opções, além de corrida entre dois cortes, disco cheio (partição de 400 KB) e renomeação com legenda antiga na pasta.
4. **Varredura da árvore sintática** para achar chamadas a `subprocess.run` sem tempo limite.
5. **Cobertura de testes por módulo** com `pytest-cov`.
6. **Situação das issues abertas** conferida contra a `main` atual.

O roteiro que reproduz os achados está em **[prototipos/reproducao-segunda-rodada-v1.2.py](prototipos/reproducao-segunda-rodada-v1.2.py)**. Ele cria os vídeos numa pasta temporária e imprime o resultado de cada item.

## 2. Quadro-resumo

A escala de severidade é a mesma do documento 02.

| Código | Achado | Severidade | Reproduzido | Relação com o roteiro |
|---|---|---|---|---|
| **F17** | Dois cortes com o mesmo título se sobrescrevem | Média | Sim | Complementa **F10** |
| **F18** | Corte que falha deixa arquivo parcial | Média | Sim (disco cheio) | Complementa **C3** |
| **F19** | Corte rápido começa sem som e sempre sai amarelo | Média | Sim | Complementa **C4** |
| **F20** | Renomear pode parear o MKV com a legenda errada | Média | Sim | Complementa o Bug 9 do doc. 02 |
| **F21** | 15 chamadas a FFmpeg/FFprobe sem tempo limite | Média (risco) | Não (exige disco lento) | Novo |
| **F22** | Normalização em lote não pausa durante o jogo nem a gravação | Média | Não (exige OBS) | Complementa a pausa automática da transcrição |
| **F23** | Tempo `inf` ou duração `nan` derruba a gravação de capítulos | Baixa | Sim | Novo |
| **F24** | Segmento nulo derruba a lista de participantes | Baixa | Sim | Novo |
| — | Nomes reservados do Windows (`CON`, `NUL`) | Baixa | Sim | **Duplicata** do item 2 da **#132** |

## 3. Detalhamento

### 3.1 F17 — Dois cortes com o mesmo título se sobrescrevem

1. **Local:** `app/lossless_media.py:78` (`_unique_path`) e `:247` (FFmpeg chamado com `-y`).
2. **Causa:** o nome livre é escolhido **antes** de o arquivo existir. Dois cortes ao mesmo tempo recebem o mesmo nome, e o `-y` manda o FFmpeg sobrescrever.
3. **Reprodução:** dois cortes simultâneos do mesmo vídeo, ambos com o título "Mesmo título" (1–4 s e 10–18 s).
4. **Resultado:** as duas exportações respondem **sucesso** com o **mesmo nome de arquivo**; sobra **um único arquivo**, com 9,7 s, que não corresponde a nenhum dos dois pedidos.
5. **Quando acontece:** lote de cortes rodando e corte avulso de um destaque com o mesmo título; dois amigos usando o modo em rede; duas abas abertas. O botão da tela é desativado durante a exportação, então o clique duplo comum não dispara o problema.
6. **Proposta:** reservar o nome de forma atômica (criar o arquivo vazio com `os.open(..., O_CREAT | O_EXCL)` dentro de uma trava do módulo) e trocar `-y` por gravação em arquivo temporário seguida de `os.replace` (ver F18). PR pequeno, só no `lossless_media.py`, com teste de duas threads.

### 3.2 F18 — Corte que falha deixa arquivo parcial

1. **Local:** `app/lossless_media.py:270` (tratamento de `CalledProcessError`).
2. **Reprodução:** pasta de cortes numa partição de 400 KB e corte de 19 s com todas as faixas.
3. **Resultado:** o FFmpeg falha ("Conversion failed!") e fica na pasta um arquivo de **400 KB com o nome final do corte**, que parece válido no Explorer. O disco continua cheio, e a próxima tentativa ganha o sufixo " (2)". A mensagem mostrada é o fim do log do FFmpeg, sem dizer "disco cheio".
4. **Relação:** a conferência de espaço do **C3** reduz o risco, mas usa estimativa; não cobre outro programa enchendo o disco no meio do corte nem pendrive ou Google Drive.
5. **Proposta:** gravar em `<nome>.parcial.mkv`, renomear só no sucesso e apagar o parcial em qualquer falha. Traduzir "No space left on device" para uma frase simples ("O disco encheu durante o corte. Libere espaço e tente de novo."). Mesmo PR do F17.

### 3.3 F19 — Corte rápido começa sem som e sempre sai amarelo

1. **Local:** `app/lossless_media.py:180` (busca com `-ss` antes do `-i`) combinado com `-c:v copy` e áudio refeito pelo filtro **YouTube Gold**.
2. **Causa:** sem recodificar, o vídeo só pode começar num **quadro-chave**, então ele começa no quadro-chave anterior ao ponto pedido. O áudio passa pelo filtro, é decodificado e começa exatamente no ponto pedido. O resultado tem a imagem sincronizada, mas os primeiros segundos ficam **sem som**.
3. **Reprodução:** corte de 3 s a 8 s num vídeo com quadro-chave em 0 s. Vídeo começa em **0,000 s** e áudio em **2,956 s**; o arquivo tem 8 s em vez de 5 s.
4. **Efeito na conferência (C4):** todo corte rápido sai **amarelo** com "Imagem e som começam com 3,0 s de diferença. Confira a sincronia", mesmo estando sincronizado. Para usuários leigos isso vira um alarme que aparece sempre e passa a ser ignorado.
5. **Tamanho do problema:** igual ao intervalo de quadros-chave do OBS. Com "0 = automático", o NVENC e o x264 usam cerca de 250 quadros (4 a 8 s); com 2 s, o atraso cai para no máximo 2 s.
6. **Propostas, em ordem de simplicidade:**
   1. Descobrir o quadro-chave anterior com `ffprobe -skip_frame nokey -read_intervals` e usar esse instante como início **das duas faixas**. O corte fica alguns segundos maior, mas com som desde o primeiro quadro.
   2. Na conferência, comparar o início do áudio com o instante pedido, e não com o início do vídeo, e trocar o texto por "O corte começa X s antes do ponto escolhido (corte rápido)".
   3. No painel do OBS (`obs_fixer`/`obs_panel`), sugerir intervalo de quadro-chave de **2 s**, o que também ajuda a precisão dos cortes.

### 3.4 F20 — Renomear pode parear o MKV com a legenda errada

1. **Local:** `app/lossless_media.py:121-130` (`rename_mkv_and_srt`).
2. **Causa:** se já existe uma legenda com o novo nome (sobra de outro vídeo ou de renomeação antiga), o MKV fica com o nome limpo e a legenda certa ganha " (2)".
3. **Reprodução:** pasta com `2026-12-10 21-00-00.mkv`, a legenda certa dele e uma legenda antiga chamada `2026-12-10 21-00-00 - ARK - Noite.srt`; renomear para "Noite" com jogo "ARK".
4. **Resultado:** o banco aponta para `... Noite (2).srt` (correto), mas na pasta o MKV `... Noite.mkv` fica ao lado de `... Noite.srt`, que é a **legenda antiga**. Quem sobe à mão no YouTube, ou a sincronização (`sync_obs_videos` procura a legenda pelo mesmo nome), pega a errada.
5. **Proposta:** escolher o nome final olhando **MKV e SRT juntos**: se qualquer um dos dois já existir, os dois ganham o mesmo sufixo. Mesmo PR pode levar o arquivo de capítulos do Bug 9.

### 3.5 F21 — Chamadas a FFmpeg/FFprobe sem tempo limite

1. **Local (15 chamadas):** `audio_pipeline.py:61`; `lossless_media.py:33, 247, 480, 526, 976`; `mosaic_generator.py:16, 68, 138`; `transcription/audio_tracks.py:34`; `voice_bank.py:125, 164`; `voice_bank_samples.py:262, 351`; `worker_control.py:188`.
2. **Risco:** um `ffprobe` num arquivo do Google Drive ainda não baixado, num HD externo que dormiu ou numa pasta de rede fica preso para sempre. As rotas `/api/cut`, `/api/rename` e as de prévia rodam dentro da requisição; cada travamento ocupa uma das 40 threads do servidor, e o botão fica em "Exportando..." sem fim.
3. **Ponto positivo:** não há nenhum `shell=True` no pacote `app`.
4. **Proposta:** constante `FFPROBE_TIMEOUT = 60` para todas as chamadas de inspeção; para cortes e mosaicos, reaproveitar a detecção de travamento que já existe no `audio_pipeline` (`check_stalled`, que olha o progresso) em vez de um tempo fixo. Mensagem: "O arquivo demorou demais para responder. Se ele está no Google Drive, deixe-o disponível off-line."

### 3.6 F22 — Normalização em lote não pausa durante o jogo nem a gravação

1. **Local:** `app/worker.py:204` (modo `normalize_batch`); a pausa automática (`game_guard.wait_while_paused`) só é chamada em `app/transcription/pipeline.py:722`.
2. **Risco:** "Normalizar tudo" passa por **todos** os vídeos, com leitura e escrita pesadas no disco das gravações, sem pausar quando o jogo ou o OBS estão ativos. Nos PCs mais fracos dos amigos isso pode derrubar quadros da gravação em curso. O lote de cortes e os mosaicos extras também não pausam.
3. **Caso extremo:** uma gravação **pausada** no OBS por mais de 60 s passa a ser cadastrada (o filtro é só a data de modificação) e pode entrar no lote enquanto o OBS ainda a mantém aberta. No Windows, o `os.replace` final tende a falhar por arquivo em uso; a hipótese precisa ser confirmada com o OBS.
4. **Proposta:** chamar `wait_while_paused` entre um vídeo e outro no lote de normalização e no lote de cortes, e pular o arquivo que `detect_active_obs_recording` apontar como em gravação. PR pequeno, sem mudança de tela.

### 3.7 F23 — Tempo `inf` ou duração `nan` derruba a gravação de capítulos

1. **Local:** `app/lossless_media.py:277` (`_parse_ts_sec` aceita `"inf"`, `"nan"` e `"1e309"` porque tenta `float()` primeiro) e `:322` (`int(round(nan))`).
2. **Reprodução:** `_build_chapter_entries([{"time": "inf"}], [], 100, "chapters")` gera `OverflowError`; duração `nan` gera `ValueError`.
3. **Alcance:** baixo. O `normalize_ai_data` já descarta esses valores quando vêm da IA (`_parse_ts_to_seconds` devolve `None`), e as rotas de corte recusam `inf`/`nan`. Sobra o caminho de dados antigos no banco ou editados à mão.
4. **Proposta:** em `_parse_ts_sec`, devolver `None` quando o número não for finito; em `_build_chapter_entries`, tratar duração não finita como zero. Duas linhas e um teste.

### 3.8 F24 — Segmento nulo derruba a lista de participantes

1. **Local:** `app/ai/youtube.py:110` (`seg.get("speaker")` sem conferir se `seg` é dicionário).
2. **Reprodução:** `normalize_ai_data({"segments": [None]}, 100)` gera `AttributeError`.
3. **Alcance:** baixo, porque os segmentos vêm da transcrição. O mesmo laço já trata `speaker_mapping` com `isinstance`, então a correção é só repetir o cuidado.

## 4. O que o fuzzing confirmou como robusto

1. `normalize_ai_data` absorveu listas, textos, números, `None` e tempos inválidos nas chaves de capítulos, destaques e tópicos sem cair (exceto o F24), e o resultado normalizado passou sem erro por `build_youtube_description`, `check_highlights`, `rank_highlights` e `validate_youtube_metadata`.
2. As quedas que o fuzzing encontrou nessas quatro funções com dados **não normalizados** não chegam ao usuário, porque todos os caminhos do aplicativo normalizam antes. Ficam registradas como **observação**: se alguma rota nova pular a normalização, elas voltam.
3. `sanitize_filename`, `sanitize_video_title` e os leitores de JSON e glossário não caíram com texto arbitrário (incluindo emoji, controle e escrita da direita para a esquerda).
4. Cortes com acento, cedilha, emoji, colchetes, `#` e espaços no nome e na pasta funcionaram nas cinco combinações de opções.

## 5. Situação das issues abertas na `main` atual

| Issue | Situação conferida |
|---|---|
| **#132** | Itens 2, 3 e 4 continuam valendo: `sanitize_filename` ainda aceita `CON`/`NUL` (reproduzido), a suspensão ainda usa `SetSuspendState 0,1,0` (`queue_manager.py:253`) e a sincronização ainda lê só `*.mkv` na pasta principal. Item 1 depende de decisão. |
| **#128** | **Parcialmente resolvida:** o worker já registra aviso antes de enviar (`warn_if_over_limit`) e explica a falha depois (`explain_ai_failure`). Faltam o aviso **na tela antes de começar** e o enxugamento automático da transcrição. |
| **#127** | Continua valendo: `requirements.txt` ainda deixa `faster-whisper` e `torch` em faixas abertas e não fixa a `ctranslate2`. |
| **#14** | A divisão em arquivos já foi feita (16 rotas, pacotes `ai` e `transcription`). Pode ser fechada pelo Matheus quando quiser. |
| **#12** | Depende de medição em HD mecânico; nada mudou no código. |
| **#5** | Melhoria de longo prazo de identificação de falantes; não reavaliada nesta rodada. |
| **#62** | Índice de especificações; sem ação. |

## 6. Cobertura de testes por módulo

Total: **62%** (398 testes passando). Os módulos com menos cobertura são justamente os que esta rodada mais exercitou:

| Módulo | Cobertura | Observação |
|---|---|---|
| `transcription/pipeline.py` | 9% | Depende de GPU; candidato a teste com modelo falso |
| `worker.py` | 10% | Inclui o lote de normalização (F22) |
| `ai/nvidia.py` | 15% | |
| `transcription/runtime.py` | 18% | |
| `routers/ai.py` | 23% | |
| `audio_pipeline.py` | 30% | |
| `routers/processing.py` | 31% | |
| `ai/gemini.py` | 34% | |
| `voice_bank.py` | 41% | |
| `worker_control.py` | 42% | Bug 1 e F10 |
| `lossless_media.py` | 44% | F17 a F20 e F23 |

**Proposta de qualidade (complementa o item Qualidade 14 da v1.1):** um teste de integração que gere um MKV sintético de 6 faixas com FFmpeg, como o roteiro desta rodada, e rode corte, renomeação e capítulos. Ele cobre de uma vez os pontos menos testados do `lossless_media.py` e roda em segundos no GitHub Actions, que já tem FFmpeg.

## 7. O que não foi possível testar aqui

1. **Comportamento específico do Windows:** renomear mudando só maiúsculas e minúsculas (o `exists()` do Windows ignora a diferença e o vídeo ganharia " (2)" sem necessidade), limite de 260 caracteres em pastas profundas e a data de modificação de um arquivo que o OBS ainda mantém aberto.
2. **OBS real gravando**, necessário para confirmar o caso extremo do F22.
3. **Google Drive ou disco de rede lento**, necessário para reproduzir o F21.
4. **Teste de mutação** (`mutmut`): não rodado nesta rodada. Recomendado começar por `clip_verify.py`, `cut_batch._normalize_items` e `game_guard.py`, que são pequenos e já têm testes.
5. **`mkvpropedit`** não está instalado no ambiente de análise; o caminho que usa a ferramenta para gravar capítulos não foi executado, só o caminho alternativo do FFmpeg.

## 8. Encaixe no roteiro

1. **P0 (próximo PR pequeno):** F17 e F18 juntos, só em `lossless_media.py`, porque os dois tratam de como o arquivo do corte é criado.
2. **P1:** F19 (início pelo quadro-chave e texto da conferência), F20 (renomear MKV e SRT juntos, com o Bug 9) e F22 (pausa no lote de normalização).
3. **P2:** F21 (tempo limite padronizado), F23 e F24 (duas linhas cada), e o teste de integração com MKV sintético.
4. Nada desta rodada contraria as decisões registradas: não há envio por API ao YouTube, não há Shorts e nenhuma configuração manual é exigida dos amigos.
