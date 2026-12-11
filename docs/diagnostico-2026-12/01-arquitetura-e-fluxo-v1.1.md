---
titulo: Arquitetura e fluxo de processamento
versao: 1.1
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
---

# Arquitetura e fluxo — v1.1

**Mudança da v1.1:** inclusão dos códigos do roadmap (frentes A-F) nos pontos de concorrência; o conteúdo técnico da v1.0 foi mantido.

Complementa `docs/ARCHITECTURE.md`, com foco nos **pontos de concorrência** e nos **limites entre processos**, onde se concentram os riscos descritos no documento 02.

## 1. Componentes

1. **Servidor web (FastAPI)** — `app/main.py` monta 16 rotas em `app/routers/` (`videos`, `processing`, `media`, `ai`, `queue`, `update`, `backup`, `voices`, `transcript`, `settings`, `setup`, `obs`, `notify`, `glossary`, `diagnostics`, `env_settings`) e serve o painel estático (`app/static/`, JavaScript clássico sem módulos, versão de cache manual `?v=N`).
2. **Controle de processos** — `app/worker_control.py` mantém `ACTIVE_PROCESSES` **em memória** (chave = id do vídeo; `0` = normalização em lote), dispara `app/worker.py` como **subprocesso** e reconcilia os que terminaram.
3. **Worker** — `app/worker.py` executa o pipeline pesado: extração de áudio, transcrição (faster-whisper `large-v3`), identificação de vozes (SpeechBrain ECAPA-TDNN), mosaico, diretor criativo por IA, capítulos e normalização.
4. **Motores de IA** — `app/ai/`: Gemini, NVIDIA NIM, Ollama e o **motor manual via navegador (copiar e colar)**.
5. **Operações de mídia** — `app/lossless_media.py` (cortes com `-c copy`, capítulos via `mkvpropedit`, normalização da faixa 1), `app/cut_batch.py` (lotes de cortes em **thread** do servidor, estado em `_JOBS` na memória).
6. **Fila e energia** — `app/queue_manager.py` (agendador com `tick()` periódico, janela de horário e ação final: suspender/desligar).
7. **Atualizador** — `app/updater.py` (instalação via git: `fetch` + merge *fast-forward* + `pip install`) e `app/release_updater.py` (download do instalador da release com SHA-256 e reinício por `os._exit(0)`).
8. **Persistência** — SQLite em modo WAL (`app/database.py`) e `settings.json`; checkpoints JSON do worker em `TEMP_DIR/video_{id}_work`.
9. **Segurança** — `app/security.py`: token CSRF `X-Banido-Token` injetado no `index.html`, `TrustedHostMiddleware`, senha e cookie de sessão quando o servidor escuta na rede.
10. **Instalação** — Inno Setup + `Instalar.ps1` (Python embutido, `get-pip.py`, `7zr.exe`, FFmpeg da BtbN, torch do índice `cu121`).

## 2. Diagrama de componentes

```mermaid
flowchart LR
    U[Navegador do usuário] -->|HTTP + X-Banido-Token| API[FastAPI app/main.py]
    API --> R[Rotas app/routers]
    R --> WC[worker_control<br/>ACTIVE_PROCESSES em memória]
    R --> CB[cut_batch<br/>thread + _JOBS em memória]
    R --> UPD[updater / release_updater]
    QM[queue_manager.tick] --> WC
    WC -->|subprocesso| W[worker.py<br/>GPU: Whisper + SpeechBrain]
    W --> FF[FFmpeg / mkvpropedit]
    CB --> FF
    W --> AI[Motores de IA<br/>Gemini, NIM, Ollama, manual]
    W --> DB[(SQLite WAL)]
    R --> DB
    UPD -->|git merge + pip| SRC[Código instalado]
    UPD -->|instalador .exe| EXIT[os._exit 0]
    W --> TMP[(TEMP_DIR checkpoints)]
    FF --> MKV[(Gravações MKV do OBS)]
```

## 3. Fluxo de processamento de um vídeo

```mermaid
sequenceDiagram
    participant P as Painel
    participant S as Servidor
    participant W as Worker
    participant D as SQLite
    P->>S: POST processar (modo, jogo, contexto, motor)
    S->>S: _launch_worker_locked (confere ACTIVE_PROCESSES)
    S->>W: subprocesso com argumentos de linha de comando
    W->>D: progresso e etapa atual
    W->>W: extrai áudio em blocos de 5 min
    W->>W: transcrição + checkpoints JSON
    W->>W: libera VRAM, carrega SpeechBrain
    W->>W: mosaico 4x4 + diretor criativo (IA)
    W->>D: destaques, capítulos, títulos
    W->>W: capítulos no MKV e normalização opcional
    S->>S: reconcile_worker_processes (código de saída)
```

## 4. Pontos de concorrência (onde os riscos se concentram)

| Recurso | Quem escreve/lê | Proteção atual | Lacuna |
|---|---|---|---|
| **Arquivo MKV** | worker (normalização, capítulos), renomear, cortes em lote, corte avulso | `_ensure_not_busy` checa apenas `ACTIVE_PROCESSES` | **Cortes não entram na checagem** (bug 2; proposta **F10**) |
| **GPU** | worker em modo `full`; Ollama no modo `ai_only` | `GPU_MODES = {"full"}` | Ollama local também usa VRAM (risco 11; ajuste em **D2/B11**) |
| **Código e dependências** | atualizador | `_ensure_idle_for_update` checa `ACTIVE_PROCESSES` | **Fila e cortes ignoram a atualização** (bug 3; proposta **F11**) |
| **Processos filhos** | servidor | lista em memória | **Workers órfãos** após queda do servidor (risco 4; pré-requisito do **F2**) |
| **Checkpoints** | worker | assinatura `nome\|tamanho\|mtime` | **Não considera modelo nem glossário** (risco 7; proposta **F12**) |

## 5. Pontos fortes observados

1. **Separação servidor × worker**, que mantém o painel responsivo durante a transcrição.
2. **Bloqueio explícito** (RLock) em "confere → inicia → registra" desde o #130.
3. **Operações sem recompressão** de vídeo e checkpoints por bloco.
4. **Testes de regressão de frontend** (ordem de scripts, uso seguro de `innerHTML`).
5. **Mensagens de erro amigáveis** (`friendly_errors.py`) e relatório de quedas (`crash_capture.py`).
