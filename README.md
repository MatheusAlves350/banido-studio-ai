# 🎮 Banido Studio AI

Do `.mkv` bruto do **OBS Studio** (até **4K 60fps AV1**, multi-track) ao vídeo pronto para publicar no **YouTube**: transcrição fiel em GPU, identificação de vozes por biometria acústica, detecção visual de jogos, direção criativa com múltiplos motores de IA (nuvem ou local), pré-visualização e cortes **100% lossless**.

---

## ⚡ Principais Recursos (v1.0)

### 🎙️ Transcrição & Legendas
- **Whisper `large-v3` (`faster-whisper`)**: `Beam Size 5`, `word_timestamps=True`, filtro anti-alucinação e suporte automático a **CUDA (`float16` / `int8_float16`)** com fallback para **CPU (`int8`)**.
- **Pipeline Paralelo em Blocos**: extração segmentada de 5 minutos com pré-buffer, corte em fronteiras de silêncio e **checkpoints incrementais em JSON** (retoma gravações longas exatamente de onde pararam).
- **Falas Simultâneas (`BANIDO_SEPARATE_TRACKS`)**: opção na tela para transcrever microfone e Discord em passadas separadas (com fallback automático se as faixas forem idênticas).
- **Glossário do Grupo**: lista editável pela interface (`database/glossario.txt`, até 200 termos) injetada no `initial_prompt` do Whisper para acertar apelidos, gírias e nomes de jogos.
- **Editor de Legenda na Interface**: corrija falas direto no painel, regrave o `.srt`, recalcule a descrição/prompt da IA, desfaça a qualquer momento e receba sugestões automáticas de termos corrigidos 2+ vezes para o glossário.

### 🗣️ Diarização Híbrida & Banco de Vozes
- **Anfitrião (`BANIDO_HOST_NAME`)**: isolado matematicamente pelo diferencial de energia entre a **Faixa 2 (Microfone)** e a **Faixa 3 (Discord)**, com fallback automático para gravações de 1 ou 2 faixas.
- **Biometria Vocal (`SpeechBrain ECAPA-TDNN`)**: agrupa vozes do Discord, oferece player de prévia por pessoa no painel e evolui o Banco de Vozes (`vozes_amigos/<Nome>/`) ao confirmar os nomes.
- **Backup e Restauração**: gera `.zip` com vozes, banco SQLite (via `sqlite3.backup`) e configurações — **sem chaves de API** —, faz backup automático semanal, valida integridade ao importar e cria backup de segurança antes de restaurar.

### 🧠 Visão Multimodal, IA Criativa & Metadados do YouTube
- **Mosaico 4x4 + Mosaicos Adicionais**: gera a folha de contato `2240x1260` em **uma chamada do FFmpeg** (NVDEC CUDA com fallback automático) e, em sessões longas (>1h) ou com mudanças de cena, cria mosaicos extras por hora e por transição para não perder trocas de jogo.
- **4 Opções de Motor de IA**:
  - **Google Gemini** (`google-genai`) com visão multimodal (mosaicos), streaming, heartbeat ao vivo e fallback automático entre modelos.
  - **NVIDIA NIM** (`integrate.api.nvidia.com`) para modelos abertos na nuvem.
  - **Ollama (IA Local)**: roda 100% offline no seu PC, calcula `num_ctx` dinamicamente e descarrega a VRAM (`keep_alive: 0`) ao terminar.
  - **Claude Web (1-Clique)**: copia o prompt pronto e importa o JSON de volta no painel.
- **Qualidade e Controle de Saída**:
  - Temperatura baixa (`0.2`) para estrutura + **validação rígida de esquema JSON** com nova tentativa automática se a IA errar o formato.
  - **Estimativa de Tokens antes do Envio**: calcula transcrição + mosaicos (no Gemini) + prompt + reserva de resposta, com semáforo verde/amarelo/vermelho.
  - **5 Estilos de Título** (*Engraçado*, *Curioso*, *Direto* e 2 *Livres*) + botões **Mais curto** e **Outro tom** para refazer um único título.
  - **Destaques Conferidos & Ranking Híbrido**: alinha início/fim às bordas reais das falas (sem cortar no meio da frase) e combina nota da IA (60%) + telemetria de risada/caos/Soundpad (40%).
  - **Sugestão de Miniatura**: separa 3 a 5 quadros nítidos (`1280x720`) nos picos de hype (descartando telas escuras, borradas ou menus) com 2 sugestões curtas de texto de chamada.
  - **Validador de Metadados + Pacote de Publicação**: confere limites do YouTube, só inclui `4K 60fps` quando confirmado via `ffprobe` e oferece a aba **Pacote de publicação** com contadores e botões de copiar na ordem exata do YouTube Studio.

### ✂️ Cortes 100% Lossless & Áudio YouTube Gold
- **Pré-visualização do Corte**: player leve (`360p`, temporário) para testar os 5 s iniciais/finais, ajustar de 1 s ou 1 quadro com linha do tempo das falas antes de exportar.
- **Exportação Lossless (e Corte Exato Opcional)**: corte instantâneo via `ffmpeg -c:v copy` (sem recodificar vídeo) ou corte exato no quadro quando necessário, com opção de manter todas as faixas de áudio.
- **Verificação Automática Pós-Corte**: checa duração, quantidade de faixas, sincronia aproximada e integridade do arquivo via `ffprobe` após cada exportação (sem nunca apagar o corte).
- **Cortes em Lote**: selecione vários destaques e exporte em fila cronológica com cancelamento seguro.
- **Normalização YouTube Gold (`-15.5 LUFS`)**: em **Passada Única** em paralelo com o Whisper, avulsa ou em lote; preserva o mix original como faixa extra de backup (removível depois pela interface para liberar espaço).
- **Capítulos no `.mkv` e em `.txt`**: gravação in-place no MKV com `mkvpropedit` + botões **Copiar capítulos** e **Salvar capítulos em `.txt`**.

### 🖥️ Experiência para Iniciantes, Automação & Robustez
- **Instalador Windows (`BanidoStudio-Setup.exe`) & Atualização em 1 Clique**: instala Python, PyTorch CUDA, FFmpeg e MKVToolNix sem precisar programar, permite escolher pasta de programa e pasta de dados (ou rodar pelo ZIP com `Instalar_Banido_Studio.bat`).
- **Tour Inicial & Dicas Contextuais**: guia interativo em 4 passos na primeira abertura e quadro **"Seu computador está pronto?"** verificando todo o ambiente.
- **Configuração Visual do OBS e do `.env`**: edite todas as opções do `.env` pela interface e confira/ajuste o roteamento de áudio do OBS com prévia das diferenças, backup e desfazer.
- **Fila Noturna & Energia**: enfileire vários vídeos no SQLite (1 por vez), agende horário de início, impeça o Windows de suspender durante o trabalho, receba avisos no Windows/Discord e opcionalmente suspenda/desligue o PC ao concluir (com contagem regressiva cancelável de 60 s).
- **Pausa Automática Inteligente**: reduz prioridade de CPU e pausa entre blocos automaticamente quando o OBS está gravando ou um jogo D3D em tela cheia está aberto.
- **Proteção & Diagnóstico**: erros traduzidos para linguagem simples ("o que aconteceu" + "o que fazer agora"), alerta de espaço livre em disco antes de iniciar, caixa-preta para quedas nativas (`0xC0000409` + Registro de Eventos do Windows) e gerador de **relatório de problema `.zip` sanitizado** (sem chaves, falas, IPs ou caminhos pessoais).

---

## 🖼️ Como é a interface

| Tela inicial e diagnóstico | Vídeo processado (etapas e abas) |
| :---: | :---: |
| ![Tela inicial com o passo a passo e o quadro "Seu computador está pronto?"](docs/capturas/tela-inicial.png) | ![Vídeo processado com a faixa de etapas e as abas de resultado](docs/capturas/video-etapas.png) |
| **Conferir vozes** | **Atualização pelo GitHub** |
| ![Aba Vozes com os cartões para ouvir e confirmar cada pessoa](docs/capturas/aba-vozes.png) | ![Janela de atualização com a lista do que mudou](docs/capturas/atualizacao.png) |

*Capturas feitas com dados de demonstração.*

---

## 🚀 Instalação no Windows (Recomendada para quem não programa)

Veja o guia completo em [docs/INSTALACAO_AMIGOS.md](docs/INSTALACAO_AMIGOS.md). Resumindo:

1. Baixe **`BanidoStudio-Setup.exe`** na página de [**Releases**](https://github.com/MatheusAlves350/banido-studio-ai/releases) (ou baixe o ZIP e rode `Instalar_Banido_Studio.bat`).
2. Siga o assistente escolhendo onde instalar o programa e onde salvar dados/gravações (recomendado: disco com 15+ GB livres).
3. Abra pelo atalho **Banido Studio AI** na Área de Trabalho e configure suas chaves de IA em **Configurações**.

> **Nota do Windows SmartScreen:** como o instalador não possui certificado digital pago, o Windows pode exibir "O Windows protegeu o computador". Clique em **Mais informações → Executar assim mesmo**.

---

## 🛠️ Instalação Manual (Desenvolvedores / `git clone`)

### Pré-requisitos
1. **Python 3.10+** (testado em 3.10, 3.11 e 3.12)
2. **FFmpeg** e **FFprobe** no `PATH`:
   - **Windows**: `winget install Gyan.FFmpeg`
   - **Ubuntu / Debian**: `sudo apt install ffmpeg`
   - **macOS**: `brew install ffmpeg`
3. **Opcional (Recomendado)**:
   - **GPU NVIDIA com CUDA** (Whisper + SpeechBrain + NVDEC)
   - **MKVToolNix (`mkvpropedit`)** para gravar capítulos no `.mkv` em `<0.5s` (`winget install MoritzBunkus.MKVToolNix` / `sudo apt install mkvtoolnix`)
   - **Ollama** (opcional, apenas se quiser usar IA local offline)

### Passo a passo
```bash
git clone https://github.com/MatheusAlves350/banido-studio-ai.git
cd banido-studio-ai
python -m venv .venv
```
- **Windows:**
  ```cmd
  .venv\Scripts\activate
  python -m pip install --upgrade pip
  :: Se tiver GPU NVIDIA (CUDA 12.1):
  pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu121
  pip install -r requirements.txt
  ```
- **Linux / macOS:**
  ```bash
  source .venv/bin/activate
  python -m pip install --upgrade pip
  pip install -r requirements.txt
  ```

### Configurar e iniciar
Copie [`.env.example`](.env.example) para `.env` (ou configure tudo direto pela interface após abrir):
- **Windows:** dois cliques em `Iniciar_Banido_Studio.bat`
- **Linux / macOS:** `chmod +x start.sh && ./start.sh`
- **Via Python:** `python -m app.main`

Acesse em **`http://127.0.0.1:8765`** (ou na porta definida em `BANIDO_PORT`).

---

## ⚙️ Variáveis de Ambiente (`.env`) & Múltiplas Instâncias

Todas as variáveis ficam centralizadas em [`app/config.py`](app/config.py) e a maioria também pode ser editada direto no painel (**Configurações → Configurações avançadas**):

| Variável | Padrão | Descrição |
| :--- | :--- | :--- |
| `BANIDO_HOST_NAME` | `Host` | Nome do anfitrião atribuído automaticamente à Faixa 2 (microfone isolado) |
| `BANIDO_GROUP_NAME` | `Banido Studio` | Nome do canal/grupo usado no prompt criativo da IA |
| `BANIDO_BASE_DIR` | `./data` | Pasta raiz dos dados (`database/`, `Cortes/`, `vozes_amigos/`, `models/`, `backups/`) |
| `BANIDO_OBS_DIR` | `<BASE_DIR>/obs_recordings` | Pasta monitorada para gravações `.mkv` do OBS |
| `BANIDO_CLIPS_DIR` | `<BASE_DIR>/Cortes` | Pasta de saída dos cortes |
| `BANIDO_VOICE_BANK_DIR` | `<BASE_DIR>/vozes_amigos` | Diretório de perfis vocais conhecidos |
| `BANIDO_MODELS_DIR` | `<BASE_DIR>/models` | Diretório de cache dos modelos Whisper / SpeechBrain |
| `BANIDO_TEMP_DIR` | Temp do SO (`/BanidoStudioTemp`) | Pasta temporária para extração de áudio e prévias (ideal em **SSD NVMe**) |
| `BANIDO_HOST` | `127.0.0.1` | Endereço de bind do servidor FastAPI |
| `BANIDO_ACCESS_PASSWORD` | _(vazio)_ | Senha obrigatória quando `BANIDO_HOST != 127.0.0.1` (sessão via cookie por 7 dias) |
| `BANIDO_PORT` | `8765` | Porta HTTP da instância |
| `BANIDO_WHISPER_MODEL` | `large-v3` | Modelo do `faster-whisper` (`large-v3`, `large-v2`, `medium`, `small`, etc.) |
| `BANIDO_WHISPER_DEVICE` | `auto` | Dispositivo (`auto`, `cuda` ou `cpu`) |
| `BANIDO_WHISPER_COMPUTE_TYPE` | `auto` | Precisão (`auto`, `float16`, `int8_float16`, `int8`, `float32`) |
| `BANIDO_WHISPER_LANGUAGE` | `pt` | Idioma da transcrição (`pt`, `en`, `auto`, etc.) |
| `BANIDO_SEPARATE_TRACKS` | `1` | Transcreve mic e Discord separados quando há faixa isolada (`0` = mix único) |
| `BANIDO_KEEP_ORIG_AUDIO_BACKUP` | `1` | Mantém o mix original como faixa extra de backup ao normalizar (`0` = não manter) |
| `BANIDO_AUTO_PAUSE_ON_RECORDING` | `1` | Pausa automaticamente entre blocos se o OBS estiver gravando ou jogo aberto |
| `BANIDO_PAUSE_PROCESSES` | _(vazio)_ | Executáveis extras que pausam o processamento (ex.: `cs2.exe,valorant.exe`) |
| `GOOGLE_API_KEY` / `NVIDIA_API_KEY` | _(vazio)_ | Chaves opcionais (recomendado salvar pela tela de Configurações) |
| `BANIDO_OLLAMA_URL` | `http://127.0.0.1:11434` | Endereço do servidor Ollama local (opcional) |
| `BANIDO_FIXED_TAGS` | _(padrão do canal)_ | Lista de tags fixas separadas por vírgula (opcional) |

---

## 🔐 Segurança & Privacidade

- **Nenhuma chave de API fica no código-fonte.** Chaves e link de webhook do Discord são armazenados localmente e retornados **sempre mascarados** pela API.
- Proteção contra CSRF local (`X-Banido-Token` por sessão) em todas as rotas de escrita e GETs sensíveis, além de `TrustedHostMiddleware`.
- O relatório de problema (`.zip`) sanitiza em duas camadas — e **bloqueia o download** se detectar qualquer chave, caminho de usuário, IP ou fala transcrita.

---

## 🔄 Atualizações pelo GitHub

O botão **Versão** no painel avisa quando há novidade no GitHub:
- **Instalador (`BanidoStudio-Setup.exe`)**: consulta a última release e baixa/executa a atualização silenciosamente preservando `.env` e dados.
- **Instalação via `git clone`**: baixa commits via `git merge --ff-only`, atualiza dependências se `requirements.txt` mudou e reinicia o servidor (com `Iniciar_Banido_Studio.bat` ou `./start.sh`).
- **ZIP manual**: mostra aviso e link direto para download.

---

## 📂 Estrutura do Projeto

```text
├── app/
│   ├── main.py                  # Servidor FastAPI, middlewares de segurança e lifecycle
│   ├── worker.py                # Subprocesso isolado para GPU/FFmpeg/Whisper/SpeechBrain/IA
│   ├── worker_control.py        # Gerenciamento de jobs, travas, boot logs e captura de quedas
│   ├── config.py                # Configuração portável via .env / variáveis de ambiente
│   ├── database.py              # SQLite (WAL), histórico de jobs, vídeos e configurações
│   ├── audio_pipeline.py        # Extração paralela, energia multifaixa e telemetria de hype
│   ├── transcriber_v3.py        # Fachada do pipeline de transcrição
│   ├── transcription/           # chunking, audio_tracks, hallucination, glossary, edits, prompt, srt
│   ├── voice_bank.py            # Biometria vocal (SpeechBrain ECAPA-TDNN): classificador, embeddings e pesos
│   ├── voice_bank_clustering.py # Extração de timbres, calibração de sessão e orquestração da identificação
│   ├── voice_bank_refinement.py # Agrupamento de vozes novas, sobreposição, resgate de falas curtas e amostras
│   ├── voice_bank_samples.py    # Coleta amostras de voz e recalcula o banco de vozes
│   ├── voice_bank_cleanup.py    # Limpeza do banco de vozes
│   ├── mosaic_generator.py      # Folha de contato 4x4 (chamada única FFmpeg + fallback)
│   ├── extra_mosaics.py         # Mosaicos adicionais por hora e por mudança de cena
│   ├── thumbnails.py            # Extração e seleção de quadros nítidos para miniatura
│   ├── ai_director.py           # Fachada de IA e geração de metadados
│   ├── ai/                      # gemini, nvidia, ollama, schema, tokens, titles, validator, highlight_check, ranking, youtube
│   ├── lossless_media.py        # Normalização YouTube Gold, cortes, capítulos MKV e renomeação
│   ├── clip_preview.py          # Proxy leve (360p) para pré-visualização antes do corte
│   ├── clip_verify.py           # Verificação automática pós-corte via ffprobe
│   ├── cut_batch.py             # Fila sequencial de cortes em lote
│   ├── queue_manager.py         # Fila noturna persistida em SQLite + ações pós-fila
│   ├── friendly_errors.py       # Tradução de erros técnicos para linguagem simples
│   ├── disk_space.py            # Estimativa e alerta/bloqueio por falta de espaço em disco
│   ├── crash_capture.py         # Caixa-preta de quedas (faulthandler, VRAM/RAM, Registro do Windows)
│   ├── problem_report.py        # Gerador de relatório .zip sanitizado com varredura anti-vazamento
│   ├── backup.py                # Backup/restauração de vozes + SQLite + limpeza semanal
│   ├── obs_fixer.py / obs_panel.py # Roteamento do OBS por CLI ou interface com prévia e desfazer
│   ├── env_settings.py          # Catálogo e validação de edição do .env pela interface
│   ├── game_guard.py            # Pausa automática quando OBS/jogo está ativo
│   ├── keep_awake.py / notifications.py # Impedir suspensão + notificações Windows/Discord
│   ├── setup_check.py / first_run.py    # Diagnóstico inicial e criação de ambiente
│   ├── updater.py / release_updater.py  # Atualização via git ou GitHub Releases
│   ├── routers/                 # Rotas REST moduladas por domínio
│   └── static/                  # Interface Web (index.html, style.css, módulos JS em js/ e raiz)
├── installer/                   # Scripts PowerShell e Inno Setup para BanidoStudio-Setup.exe
├── docs/                        # Arquitetura, guia de instalação, desinstalação e capturas
├── tests/                       # Suíte automatizada com 287 testes (pytest, sem GPU)
├── .github/workflows/           # ci.yml (AST, JS check, Ruff, pytest) e release.yml (build .exe)
├── CHANGELOG.md                 # Histórico detalhado de versões
└── requirements.txt
```

---

## 🧪 Testes Automatizados

Os testes rodam sem GPU, PyTorch ou Whisper — apenas com `requirements-dev.txt`:

```bash
pip install -r requirements-dev.txt
ruff check app tests --select E9,F63,F7,F82,F401,F541,F841
pytest -q
```
