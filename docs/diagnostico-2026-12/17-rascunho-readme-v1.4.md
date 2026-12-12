---
titulo: "Rascunho do README em duas camadas"
versao: "1.4"
data: "2026-12-12"
autor: "Matheus Alves de Souza"
emails:
  - "matheusalvessouza1@gmail.com"
  - "alvesmatheus@prefeitura.sp.gov.br"
repositorio: "MatheusAlves350/banido-studio-ai"
base: "main @ 8470dcc (release v1.1)"
status: "proposta; o README.md real não foi alterado"
relacionados:
  - "12-revisao-ux-documentacao-e-mensagens-v1.3.md (U-12)"
  - "11-backlog-unico-priorizado-v1.3.md (item 52)"
  - "15-guia-de-contribuicao-proposta-v1.4.md"
---

# Rascunho do README em duas camadas (v1.4)

## 1. O que é este documento

1. É o **texto completo proposto** para substituir o `README.md` da raiz, seguindo a estrutura **U-12** do documento 12: uma camada curta **"Para quem vai usar"** e uma camada técnica **"Para quem desenvolve"**.
2. **Nada foi trocado no repositório.** O `README.md` real continua como está; a troca deve entrar num PR só de documentação, junto do changelog da 1.1 (item 34 e item 52 do backlog).
3. Os links do rascunho foram escritos **a partir da raiz do repositório**, porque é lá que o arquivo vai morar. Lidos daqui, de `docs/diagnostico-2026-12/`, eles não abrem; isso é esperado.
4. Todos os nomes de botões e telas foram **conferidos no código da v1.1** (arquivos citados na seção 4).

## 2. O que muda em relação ao README atual

| Ponto | README atual | Rascunho |
|---|---|---|
| **Ordem** | Abre com termos técnicos (`faster-whisper`, `ECAPA-TDNN`, `NVDEC`) | Abre com o que o programa faz, em quatro linhas, e com a instalação |
| **Versão dos recursos** | "Principais Recursos (v1.0)" | Recursos da v1.1, com a seção "Novidades da v1.1" |
| **Primeiro uso** | "configure suas chaves de IA em Configurações" | Assistente "Configuração inicial", chave do Gemini **grátis** pela própria tela, primeiro download de ~3 GB |
| **Atualizar** | Só na parte técnica | Passo curto com o botão **Versão** na camada de uso |
| **Pedir ajuda** | Não existe | Seção **"Deu problema?"** com o botão "Relatar um problema" e o que vai no arquivo |
| **Desinstalar** | Sem link | Link para `docs/DESINSTALAR.md` |
| **Motor de IA de terceiros** | Nome comercial de um serviço de IA no título do item | Nome neutro "IA pelo navegador (copiar e colar)", com a decisão **D-12** pendente |
| **Testes** | "287 testes" e um comando `ruff` com regras que a CI não usa | 398 testes e os **mesmos comandos da CI** (`mypy app`, `ruff check app tests`, `coverage run -m pytest -q`) |
| **Segurança** | Não fala do modo rede | Cuidado com `BANIDO_HOST` fora de `127.0.0.1` e senha obrigatória |
| **Cabeçalhos** | Com emojis | Sem emojis, como já foi feito nos botões (#113). É escolha de estilo; reverter é trivial |

## 3. Pendências antes de publicar

1. **D-12:** nome definitivo do fluxo de copiar e colar no navegador. O rascunho usa "IA pelo navegador (copiar e colar)".
2. **Canal de ajuda dos amigos:** o rascunho diz "mande para o Matheus pelo canal que o grupo já usa". Se houver um canal fixo (grupo do Discord, por exemplo), trocar pela indicação exata.
3. **Contagem de testes:** 398 na data deste documento. Se preferir não manter número no README, trocar por "suíte automatizada sem GPU".
4. **Guia de contribuição:** o rascunho aponta para `CONTRIBUTING.md`, que só existirá se a proposta do documento 15 for aceita. Até lá, remover essa linha.

## 4. Onde cada informação foi conferida

| Informação | Fonte no código |
|---|---|
| Assistente "Configuração inicial" e campos (pasta do OBS, seu nome, nome do canal, chave do Gemini opcional e grátis) | `app/static/setup.js` |
| Botão "Configurações avançadas" e campos editáveis | `app/static/env-settings.js`, `app/env_settings.py` |
| Botão "Conferir o OBS" no menu lateral | `app/static/obs.js` |
| Botão "Versão", "Verificar agora", "Atualizar agora" | `app/static/updater.js` |
| Botão "Relatar um problema" (menu lateral, aviso de erro, histórico) e conteúdo do `.zip` | `app/static/diagnostics.js`, `app/problem_report.py` (`build_report_files`, `describe_contents`) |
| Quadro "Seu computador está pronto?" e botão "Continuar mesmo assim" | `app/static/index.html` |
| Comandos da CI | `.github/workflows/ci.yml` |
| Novidades da v1.1 | `git log v1.0..v1.1` (37 commits) |

---

**Início do rascunho** (copiar daqui até "Fim do rascunho")

---

# Banido Studio AI

Programa para Windows que transforma a gravação do **OBS Studio** em vídeo pronto para o **YouTube**:

1. **Transcreve** as falas (microfone e Discord) e identifica quem falou.
2. **Sugere** títulos, descrição, capítulos, tags e miniaturas com ajuda de IA.
3. **Encontra** os melhores momentos e **corta** sem perder qualidade.
4. **Ajusta o volume** para o padrão do YouTube.

Tudo roda no seu computador. Você revisa e publica no YouTube **à mão**.

---

## Para quem vai usar

### O que você precisa

1. Windows 10 ou 11 de 64 bits.
2. Placa de vídeo **NVIDIA** com driver atualizado (recomendado: 8 GB de memória de vídeo). Sem NVIDIA o programa funciona, mas a transcrição fica bem mais lenta.
3. Cerca de **15 GB livres** para o programa e os modelos, fora o espaço das gravações.
4. Internet durante a instalação.

### Instalar (3 passos)

1. Baixe **`BanidoStudio-Setup.exe`** na página de [Releases](https://github.com/MatheusAlves350/banido-studio-ai/releases).
2. Dê dois cliques. Se aparecer **"O Windows protegeu o computador"**, clique em **Mais informações** e depois em **Executar assim mesmo** (o instalador ainda não tem assinatura digital paga). Escolha onde instalar e onde guardar os dados e aguarde: leva de 10 a 30 minutos.
3. Abra pelo atalho **Banido Studio AI** na Área de Trabalho. O painel abre no navegador.

Guia passo a passo, com problemas comuns: [docs/INSTALACAO_AMIGOS.md](docs/INSTALACAO_AMIGOS.md).

### Primeiro uso

1. Na primeira abertura aparece a tela **Configuração inicial**: escolha a pasta onde o OBS salva as gravações, seu nome e o nome do canal.
2. A **chave do Google Gemini** é opcional e **gratuita**; a própria tela mostra onde pegá-la. Sem ela, use a **IA pelo navegador (copiar e colar)**: o programa copia o pedido pronto e você cola a resposta de volta.
3. Clique em **Conferir o OBS**, no menu lateral, para ver se as faixas de áudio estão separadas (microfone e Discord). Nada muda sem a sua confirmação.
4. Na **primeira transcrição**, o modelo de transcrição (cerca de **3 GB**) é baixado uma vez.
5. O quadro **"Seu computador está pronto?"**, na tela inicial, mostra o que está certo e o que falta.

Para mudar pastas e outras opções depois: **Configurações → Configurações avançadas**. Não é preciso editar nenhum arquivo.

### Atualizar

O botão **Versão**, no rodapé do menu lateral, avisa quando há novidade. Clique nele, depois em **Atualizar agora**. Suas configurações, gravações, cortes e vozes são mantidos. Atualize quando nada estiver sendo processado ou cortado.

### Deu problema?

1. Leia a mensagem na tela: ela diz **o que aconteceu** e **o que fazer agora**.
2. Se não resolver, clique em **Relatar um problema** (no menu lateral ou no próprio aviso de erro) e depois em **Gerar relatório de problema (.zip)**.
3. Mande o arquivo para o Matheus pelo canal que o grupo já usa, ou use o botão **Abrir issue no GitHub** se tiver conta lá.

O arquivo leva os registros das últimas 24 horas (sem as falas transcritas), o resultado da verificação do programa, as versões instaladas, o histórico das últimas execuções e o relatório de queda, se houver. **Não leva vídeos, chaves de IA nem caminhos pessoais**; se a verificação achar algo assim, o download é bloqueado.

### Desinstalar

Veja [docs/DESINSTALAR.md](docs/DESINSTALAR.md). Por padrão, seus dados ficam guardados.

---

## Para quem desenvolve

### Recursos (v1.1)

**Transcrição e legendas**

- **Whisper `large-v3` (`faster-whisper`)** com `word_timestamps`, filtro de alucinação, CUDA (`float16` / `int8_float16`) e queda automática para CPU (`int8`).
- **Blocos de 5 minutos em paralelo**, corte em silêncio e checkpoints em JSON para retomar gravações longas.
- **Faixas separadas** (`BANIDO_SEPARATE_TRACKS`) para falas simultâneas de microfone e Discord.
- **Glossário do grupo** (até 200 termos) no `initial_prompt` e **editor de legenda** com desfazer e sugestão de termos.

**Vozes**

- **Anfitrião** isolado pela diferença de energia entre a Faixa 2 (microfone) e a Faixa 3 (Discord), com tratamento de gravações de 1 ou 2 faixas.
- **Banco de vozes** com SpeechBrain ECAPA-TDNN, prévia por pessoa e evolução ao confirmar nomes.
- **Backup e restauração** em `.zip` (vozes, SQLite via `sqlite3.backup`, configurações, sem chaves), automático semanal, com migrações aplicadas ao restaurar um backup antigo.

**Visão e IA**

- **Mosaico 4x4** em uma chamada do FFmpeg (NVDEC com queda para CPU) e mosaicos extras por hora e por troca de cena.
- **Motores:** Google Gemini (com imagens), NVIDIA NIM, Ollama (local) e IA pelo navegador (copiar e colar).
- **Saída validada** por esquema JSON, estimativa de tokens com aviso antes de enviar, 5 estilos de título, melhores momentos com ranking híbrido (IA 60% + telemetria 40%), sugestão de miniatura e pacote de publicação na ordem do YouTube Studio.

**Cortes e áudio**

- **Pré-visualização** leve (360p) com ajuste fino e botão "Usar a sugestão".
- **Corte sem recodificar** (`-c:v copy`) ou corte exato, verificação automática pós-corte e **cortes em lote**.
- **Normalização a -15.5 LUFS** com cópia opcional do áudio original e **capítulos** no `.mkv` (`mkvpropedit`) e em `.txt`.

**Uso no dia a dia**

- **Instalador** (`BanidoStudio-Setup.exe`) e **atualização em um clique** pelo GitHub Releases, com conferência de tamanho e SHA-256.
- **Assistente de primeira configuração**, **Configurações avançadas** (edição do `.env` pela tela) e **Conferir o OBS** com prévia e desfazer.
- **Fila noturna** com agendamento, bloqueio de suspensão, avisos no Windows/Discord e ação ao terminar (suspender/desligar com contagem cancelável).
- **Pausa automática** quando o OBS grava ou um jogo em tela cheia está aberto.
- **Erros em linguagem simples**, alerta de espaço em disco, caixa-preta de quedas nativas e **relatório de problema sanitizado**.

### Novidades da v1.1

1. **Correções:** trava única para processos ativos e um vídeo por vez na placa de vídeo (#136); FFmpeg parado por 10 minutos encerra com erro claro (#138); confirmar voz confere de novo se o vídeo entrou em processamento (#137); restaurar backup antigo aplica as migrações (#134); atualizador confere tamanho e SHA-256 do instalador (#133); corte manual com as proteções do corte em lote (#126); resposta da IA com tipos errados não derruba a análise (#125); entradas inválidas dão 400/403 em vez de 500 (#124); tirar o último vídeo da fila não agenda desligamento (#123); tempo limite no Gemini sem repetir chamada paga (#122).
2. **Interface:** tema escuro nativo com contraste AA, `<dialog>` em todos os modais, toasts, toggletips de ajuda, tema claro opcional, menu lateral recolhível, aviso com "Tentar de novo" e botões sem emojis (#103 a #117).
3. **Recursos:** aviso antes de enviar transcrição maior que o limite do modelo (#139), versões exatas das bibliotecas de GPU no diagnóstico (#140), botão "Usar a sugestão" (#142) e chaves que faltavam no editor de `.env` (#143).
4. **Qualidade:** `mypy` em modo brando (#119), Ruff com regras de armadilhas e piso de cobertura (#118), testes de propriedade com Hypothesis (#120), regras de importação entre módulos (#121) e divisão do `voice_bank.py` (#135, #141).

Histórico completo em [CHANGELOG.md](CHANGELOG.md).

### Instalação manual (`git clone`)

**Pré-requisitos**

1. **Python 3.10 ou mais novo** (a CI e o instalador usam 3.11).
2. **FFmpeg** e **FFprobe** no `PATH` (`winget install Gyan.FFmpeg`, `sudo apt install ffmpeg` ou `brew install ffmpeg`).
3. Recomendado: **GPU NVIDIA com CUDA** e **MKVToolNix** (`mkvpropedit`). Opcional: **Ollama**.

**Passo a passo**

```bash
git clone https://github.com/MatheusAlves350/banido-studio-ai.git
cd banido-studio-ai
python -m venv .venv
```

Windows:

```cmd
.venv\Scripts\activate
python -m pip install --upgrade pip
:: Com GPU NVIDIA (CUDA 12.1):
pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
pip install -r requirements.txt
```

Linux / macOS:

```bash
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -r requirements.txt
```

**Iniciar**

1. Windows: `Iniciar_Banido_Studio.bat`. Linux / macOS: `chmod +x start.sh && ./start.sh`. Direto: `python -m app.main`.
2. Abra **`http://127.0.0.1:8765`** (ou a porta de `BANIDO_PORT`).
3. O `.env` é criado pelo assistente na primeira abertura; [`.env.example`](.env.example) mostra todas as opções.

**Atualizar uma instalação por `git clone`:** o botão **Versão** faz `git merge --ff-only`, reinstala dependências se `requirements.txt` mudou e reinicia o servidor.

### Variáveis do `.env`

Todas estão em [`app/config.py`](app/config.py). As marcadas com **tela** também podem ser editadas em **Configurações → Configurações avançadas**.

| Variável | Padrão | Para que serve | Tela |
| :--- | :--- | :--- | :---: |
| `BANIDO_HOST_NAME` | `Host` | Nome do anfitrião (Faixa 2) | sim |
| `BANIDO_GROUP_NAME` | `Banido Studio` | Nome do canal ou grupo nos textos da IA | sim |
| `BANIDO_BASE_DIR` | `./data` | Pasta raiz dos dados (`database/`, `Cortes/`, `vozes_amigos/`, `models/`, `backups/`) | não |
| `BANIDO_OBS_DIR` | `<BASE_DIR>/obs_recordings` | Pasta das gravações do OBS | sim |
| `BANIDO_CLIPS_DIR` | `<BASE_DIR>/Cortes` | Pasta dos cortes | sim |
| `BANIDO_VOICE_BANK_DIR` | `<BASE_DIR>/vozes_amigos` | Banco de vozes | sim |
| `BANIDO_MODELS_DIR` | `<BASE_DIR>/models` | Modelos baixados | sim |
| `BANIDO_TEMP_DIR` | Temp do sistema | Arquivos temporários (ideal em SSD) | sim |
| `BANIDO_HOST` | `127.0.0.1` | Endereço do servidor | não |
| `BANIDO_ACCESS_PASSWORD` | vazio | Senha obrigatória quando `BANIDO_HOST` não é `127.0.0.1` | não |
| `BANIDO_PORT` | `8765` | Porta do painel | não |
| `BANIDO_WHISPER_MODEL` | `large-v3` | Modelo de transcrição | sim |
| `BANIDO_WHISPER_DEVICE` | `auto` | `auto`, `cuda` ou `cpu` | sim |
| `BANIDO_WHISPER_COMPUTE_TYPE` | `auto` | Precisão | sim |
| `BANIDO_WHISPER_LANGUAGE` | `pt` | Idioma das falas | sim |
| `BANIDO_SEPARATE_TRACKS` | `1` | Transcrever microfone e Discord separados | sim |
| `BANIDO_KEEP_ORIG_AUDIO_BACKUP` | `1` | Guardar o áudio original ao normalizar | sim |
| `BANIDO_AUTO_PAUSE_ON_RECORDING` | `1` | Pausar enquanto o OBS grava | sim |
| `BANIDO_PAUSE_PROCESSES` | vazio | Executáveis extras que pausam (ex.: `cs2.exe`) | sim |
| `GOOGLE_API_KEY` / `NVIDIA_API_KEY` | vazio | Chaves de IA (melhor salvar pela tela de Configurações) | Configurações |
| `BANIDO_OLLAMA_URL` | `http://127.0.0.1:11434` | Endereço do Ollama | sim |
| `BANIDO_FIXED_TAGS` | padrão do canal | Tags fixas | sim |

A tela também edita a ficha técnica da descrição (`BANIDO_OBS_*`, `BANIDO_GPU_LABEL`, `BANIDO_CPU_LABEL`, `BANIDO_RAM_LABEL`), a criatividade e a margem da IA, os pesos dos melhores momentos e os mosaicos.

### Segurança e privacidade

1. **Nenhuma chave no código.** Chaves e o link do webhook do Discord ficam no computador e voltam sempre **mascarados** pela API.
2. **Proteção local:** token `X-Banido-Token` por sessão nas rotas de escrita e nas leituras sensíveis, e `TrustedHostMiddleware`.
3. **Modo rede:** mudar `BANIDO_HOST` para fora de `127.0.0.1` expõe o painel na rede local; a senha (`BANIDO_ACCESS_PASSWORD`) passa a ser obrigatória. Use só em rede de confiança.
4. **Relatório de problema** sanitizado em duas camadas, com download bloqueado se sobrar chave, caminho pessoal, IP ou fala.

### Estrutura do projeto

```text
├── app/
│   ├── main.py, worker.py, worker_control.py   # servidor, subprocesso de trabalho e travas
│   ├── config.py, database.py, env_settings.py # configuração, SQLite e edição do .env pela tela
│   ├── audio_pipeline.py, transcriber_v3.py, transcription/   # extração e transcrição
│   ├── voice_bank*.py                          # biometria vocal (dividida em cinco arquivos)
│   ├── mosaic_generator.py, extra_mosaics.py, thumbnails.py
│   ├── ai_director.py, ai/                     # motores de IA, esquema, tokens, títulos, ranking
│   ├── lossless_media.py, clip_preview.py, clip_verify.py, cut_batch.py
│   ├── queue_manager.py, game_guard.py, keep_awake.py, notifications.py
│   ├── friendly_errors.py, disk_space.py, crash_capture.py, problem_report.py, backup.py
│   ├── obs_fixer.py, obs_panel.py, setup_check.py, first_run.py
│   ├── updater.py, release_updater.py
│   ├── routers/                                # rotas por área
│   └── static/                                 # interface (index.html, CSS, JS)
├── installer/                                  # PowerShell e Inno Setup do instalador
├── docs/                                       # arquitetura, guias e capturas
├── tests/                                      # 398 testes, sem GPU
├── .github/workflows/                          # ci.yml e release.yml
├── CHANGELOG.md
├── requirements.txt                            # dependências do programa
└── requirements-dev.txt                        # dependências leves de teste e lint
```

Arquitetura em detalhe: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

### Testes e verificações (os mesmos da CI)

Rodam sem GPU, PyTorch ou Whisper:

```bash
pip install -r requirements-dev.txt
mypy app
ruff check app tests
coverage run -m pytest -q
coverage report
```

A CI também confere a sintaxe dos `.py` de `app/`, dos `.js` de `app/static/` e do `start.sh`, e exige cobertura mínima de 55%.

Antes de abrir um PR, leia o [guia de contribuição](CONTRIBUTING.md).

---

**Fim do rascunho**

---

## 5. Notas para quem for aplicar

1. **Capturas de tela:** o rascunho tirou a tabela de capturas para a camada de uso caber numa tela. Se quiser mantê-las, a melhor posição é logo depois de "Primeiro uso", com as quatro imagens atuais de `docs/capturas/`.
2. **Tabela de variáveis:** a coluna "Tela" foi conferida contra o catálogo de `app/env_settings.py` da v1.1. `BANIDO_BASE_DIR`, `BANIDO_HOST`, `BANIDO_ACCESS_PASSWORD` e `BANIDO_PORT` **não** estão na tela; as chaves de IA ficam na tela de Configurações, fora do editor avançado.
3. **"Atualize quando nada estiver sendo processado ou cortado":** é uma orientação temporária enquanto o achado **F25** (atualizar ou reiniciar sem olhar cortes em andamento, especificação E-01) não for corrigido. Depois da correção, a frase pode sair.
4. **Novidades da v1.1:** os números de PR vêm do `git log v1.0..v1.1`. O changelog real da 1.1 (item 34 do backlog) deve trazer o mesmo conteúdo, com mais detalhe.
