# Arquitetura — Banido Studio AI (v1.1)

## Visão Geral

O sistema separa completamente a camada de interface/API (`app/main.py` e rotas modulares em `app/routers/`) da camada de processamento pesado (`app/worker.py`, coordenado por `app/worker_control.py`) para manter o painel web responsivo durante transcrições longas em GPU, extração de áudio ou remuxing lossless de arquivos 4K de dezenas de gigabytes.

O estado compartilhado de processos em execução (`ACTIVE_PROCESSES`) é protegido por trava única (`PROCESS_LOCK`), garantindo **1 vídeo por vez na GPU** e evitando condições de corrida em ações como confirmar vozes, iniciar backups ou editar vídeos em processamento.

## Fluxo do Pipeline

1. **Ingestão (`app/database.py` — `sync_obs_videos`)**:
   - Monitora `BANIDO_OBS_DIR` em busca de gravações `.mkv` sem apagar registros se o volume estiver temporariamente desmontado.
   - Usa SQLite em modo WAL (`database/banido_studio.db`) com migrações automáticas (inclusive ao restaurar backups antigos).
2. **Extração Segmentada em Paralelo (`app/audio_pipeline.py` — `SegmentedAudioExtractor`)**:
   - Extrai faixas de áudio em blocos de 5 minutos para `BANIDO_TEMP_DIR` com pré-buffer de segurança (3 blocos).
   - Suporta gravações de 6 faixas (Mix, Host, Discord, Jogo, Desktop, Soundpad), 2 faixas (Mix/Discord + Mic) ou 1 faixa (fallback acústico).
   - Monitora avanço do FFmpeg e encerra a extração com erro claro se ficar 10 minutos sem progresso.
   - Permite normalização **YouTube Gold (`-15.5 LUFS`)** em passada única junto da extração.
3. **Transcrição e Diarização (`app/transcriber_v3.py`, `app/transcription/`, `app/voice_bank*.py`)**:
   - `app/transcription/`: `pipeline.py` (orquestração), `runtime.py` (DLLs CUDA/memória/carregamento do Whisper), `audio_tracks.py`, `chunking.py`, `hallucination.py`, `glossary.py`, `edits.py`, `prompt.py` e `srt.py`.
   - Whisper `large-v3` com `word_timestamps=True`, checkpoints incrementais em JSON após cada bloco e liberação explícita de VRAM antes do SpeechBrain.
   - Banco de vozes modularizado (SpeechBrain ECAPA-TDNN): `voice_bank.py` (classificador, embeddings e pesos), `voice_bank_clustering.py` (extração de timbres, calibração de sessão e orquestração), `voice_bank_refinement.py` (agrupamento, sobreposições e resgate de falas curtas), `voice_bank_samples.py` (coleta e reconstrução do banco) e `voice_bank_cleanup.py` (limpeza).
4. **Visão Multimodal, Miniaturas & Direção Criativa (`app/mosaic_generator.py`, `app/extra_mosaics.py`, `app/thumbnails.py`, `app/ai_director.py`, `app/ai/`)**:
   - `mosaic_generator.py`: folha de contato 4x4 (`2240x1260`) em chamada única do FFmpeg (com fallback CPU).
   - `extra_mosaics.py`: mosaicos adicionais por hora (>1 h) e por mudança de cena.
   - `thumbnails.py`: extração e seleção de quadros nítidos (`1280x720`) nos picos de hype.
   - `app/ai/`: provedores (`gemini.py`, `nvidia.py`, `ollama.py` local offline), camada comum (`base.py`, `prompt.py`, `parsing.py`, `schema.py`), `tokens.py` (estimativa e aviso de limite do modelo), `titles.py`, `validator.py`, `highlight_check.py`, `ranking.py` e `youtube.py`.
5. **Operações Lossless & Cortes (`app/lossless_media.py`, `app/clip_preview.py`, `app/clip_verify.py`, `app/cut_batch.py`)**:
   - `clip_preview.py`: proxy leve (`360p`) temporário protegido por token para ajuste fino antes do corte (inclui botão **Usar a sugestão**).
   - `lossless_media.py`: cortes com `ffmpeg -c:v copy` (ou corte exato opcional), capítulos via `mkvpropedit` (ou fallback FFmpeg lossless) e normalização YouTube Gold preservando backup opcional da faixa original.
   - `clip_verify.py`: verificação pós-corte via `ffprobe` (duração, faixas, sincronia aproximada e integridade).
   - `cut_batch.py`: exportação sequencial em lote com verificação de espaço em disco e cancelamento seguro.

## Subsistemas de Operação, Segurança & Experiência

- **Fila & Automação:** `queue_manager.py` (fila noturna persistida no SQLite + ações pós-fila), `game_guard.py` (pausa automática com OBS/jogo em tela cheia), `keep_awake.py` (impede suspensão durante jobs) e `notifications.py` (avisos Windows e Discord webhook mascarado).
- **Robustez & Diagnóstico:** `disk_space.py` (estimativa/bloqueio `HTTP 507`), `crash_capture.py` (faulthandler, VRAM/RAM e Registro de Eventos do Windows), `friendly_errors.py` (erros em linguagem simples), `diagnostics.py` (versões de GPU/cuDNN e aviso de conflito cuDNN 8/9), `problem_report.py` (`.zip` sanitizado anti-vazamento) e `backup.py` (backup/restauração de `vozes_amigos/`, SQLite via `sqlite3.backup` e limpeza semanal).
- **Configuração, OBS & Atualização:** `env_settings.py` (catálogo e validação do editor visual de `.env`), `model_catalog.py` (cache e listagem de modelos Gemini/NVIDIA), `obs_panel.py` / `obs_fixer.py` (leitura e ajuste do roteamento de áudio do OBS com prévia, backup e desfazer), `setup_check.py` / `first_run.py` (diagnóstico inicial), `updater.py` (`git merge --ff-only`) e `release_updater.py` (GitHub Releases com conferência de tamanho e SHA-256).
- **Segurança & Interface:** `security.py` (autenticação por senha para acesso em rede + limpeza de prévias), CSRF local via `X-Banido-Token` em `main.py`, `TrustedHostMiddleware`, fronteiras de importação validadas por `tests/test_fronteiras_importacao.py` e frontend modular em `app/static/` (HTML5/CSS3 com tema escuro/claro, `<dialog>`, `popover`, módulos ES/JS em `app/static/js/` e na raiz de `app/static/`).

## Estrutura de Dados & Configuração Multi-Instância

Toda a resolução de caminhos e identidade está centralizada em `app/config.py`, carregando `.env` da raiz do projeto:

- `BANIDO_BASE_DIR`: raiz dos dados da instância (`database/`, `database/logs/`, `Cortes/`, `vozes_amigos/`, `models/`, `backups/`).
- `BANIDO_OBS_DIR`, `BANIDO_CLIPS_DIR`, `BANIDO_VOICE_BANK_DIR`, `BANIDO_MODELS_DIR`: subpastas configuráveis individualmente.
- `BANIDO_TEMP_DIR`: pasta de temporários (idealmente em SSD NVMe separado do disco das gravações).
- `BANIDO_HOST_NAME` / `BANIDO_GROUP_NAME`: identidade do anfitrião (Faixa 2) e nome do canal/grupo.
- `BANIDO_HOST`, `BANIDO_PORT`, `BANIDO_ACCESS_PASSWORD`, `BANIDO_ALLOWED_HOSTS`: rede, porta (permite múltiplas instâncias em paralelo), senha obrigatória fora de `127.0.0.1` e hosts permitidos.
- `BANIDO_WHISPER_MODEL`, `BANIDO_WHISPER_DEVICE`, `BANIDO_WHISPER_COMPUTE_TYPE`, `BANIDO_WHISPER_LANGUAGE`, `BANIDO_SEPARATE_TRACKS`, `BANIDO_KEEP_ORIG_AUDIO_BACKUP`: parâmetros do pipeline de transcrição e áudio.
- `BANIDO_AUTO_PAUSE_ON_RECORDING`, `BANIDO_PAUSE_PROCESSES`: controle de pausa automática.
- `BANIDO_AI_PROVIDER`, `BANIDO_GOOGLE_MODEL`, `BANIDO_NVIDIA_MODEL`, `BANIDO_AI_TEMPERATURE`, `BANIDO_AI_TOKEN_MARGIN_PCT`, `BANIDO_OLLAMA_URL`, `BANIDO_OLLAMA_CTX_MAX`: provedores e limites de IA.
- `BANIDO_HIGHLIGHT_WEIGHT_AI`, `BANIDO_HIGHLIGHT_WEIGHT_TELEMETRY`, `BANIDO_MAX_MOSAICS`, `BANIDO_SCENE_THRESHOLD`, `BANIDO_FIXED_TAGS`: pesos de ranking, mosaicos e tags.
- `BANIDO_UPDATE_REPO`, `BANIDO_UPDATE_BRANCH`: origem das atualizações.
- `BANIDO_OBS_*` e `BANIDO_GPU_LABEL` / `BANIDO_CPU_LABEL` / `BANIDO_RAM_LABEL`: ficha técnica exibida na descrição do YouTube.
