# Changelog — Banido Studio AI

Todas as mudanças relevantes deste projeto estão documentadas neste arquivo.

---

## [1.1.0] — 2026-12-10

Atualização de estabilidade, modernização da interface (M1–M7), qualidade automatizada e diagnóstico, reunindo **37 commits** desde a `v1.0` (tag `v1.1`).

### 🛡️ Estabilidade, Processos & Diagnóstico
- **Trava única em `ACTIVE_PROCESSES` e fila na GPU (`#136`):** serializa o uso da placa de vídeo para um vídeo por vez e evita condições de corrida no controle de processos ativos.
- **Timeout de 10 min no FFmpeg (`#138`):** encerra a extração com erro claro caso o processo fique travado sem avançar.
- **Revalidação ao confirmar voz (`#137`):** checa novamente se o vídeo entrou em processamento antes de aplicar alterações no banco de vozes.
- **Versões exatas de GPU e aviso de cuDNN misturado (`#140`, parcial `#127`):** diagnóstico e relatório passam a registrar as versões das bibliotecas `nvidia-*` / GPU e avisar sobre conflitos cuDNN 8/9.
- **Gemini com tempo limite e streaming seguro (`#122`):** evita chamadas travadas e não repete chamada paga em caso de erro durante o streaming.
- **Resiliência da resposta da IA (`#125`):** tipos inválidos retornados pela IA não derrubam mais a análise.
- **Validação de entrada na API (`#124`):** token, cookie e tempos inválidos retornam `400`/`403` em vez de erro `500`.
- **Fila noturna mais segura (`#123`):** remover o último vídeo da fila não agenda mais desligamento do computador.
- **Corte manual protegido (`#126`):** aplica as mesmas verificações e proteções já usadas no corte em lote.
- **Integridade do atualizador (`#133` / `#129`):** confere tamanho e hash **SHA-256** do `BanidoStudio-Setup.exe` antes de executar.
- **Restauração de backup antigo (`#134` / `#131`):** aplica as migrações do banco SQLite ao restaurar backups de versões anteriores.
- **Vozes, UTF-8/`cp1252` e UI (`#101`):** melhora reconhecimento/sobreposição de vozes, corrige problemas de codificação `cp1252` e ajusta histórico e menu.

### ✨ Novos Recursos & Configuração
- **Botão "Usar a sugestão" (`#142`):** aplica diretamente o ajuste sugerido na pré-visualização dos melhores momentos.
- **Aviso de limite de tokens do modelo (`#139`, parcial `#128`):** avisa antes do envio quando a transcrição ultrapassa o limite do modelo escolhido.
- **Editor de `.env` completo (`#143`):** adiciona ao editor visual do painel e ao `.env.example` as chaves que faltavam.

### 🎨 Modernização da Interface (UI/UX)
- **Plano M1–M7 (`#102`–`#109`):** tema escuro nativo com contraste WCAG AA e cores da UI do navegador (`M1`), higiene de JavaScript moderno (`M2`), semântica nativa/teclado/`<progress>`/abas/`<details>` (`M3`), tipografia em `rem`/`@container` queries/`content-visibility` (`M4`), migração de 11 modais para `<dialog>` + `confirmDialog` (`M5`), toasts empilháveis com `popover="manual"` + `copyWithFeedback` sem `alert()` (`M6`) e toggletips (`?`) + tour ancorados com Popover + Anchor Positioning (`M7`).
- **Menu recolhível animado e CSS unificado (`#110`, `#114`):** menu recolhido libera largura, adiciona link para pular ao conteúdo, anima abertura/fechamento e move estilos inline do JS para o CSS.
- **Aviso com "Tentar de novo" (`#116`):** exibe alerta recuperável na tela quando uma seção não carrega.
- **Tema claro opcional (`#117`):** opção de alternar entre tema escuro e claro em Configurações.
- **Microtextos e limpeza visual (`#112`, `#113`):** explicações longas em botões de lote/vozes movidas para toggletips (`?`) e remoção de emojis nos botões e avisos do Diagnóstico.
- **Proteção anti-XSS (`#115`):** auditoria de todos os usos de `innerHTML` e teste automatizado que impede valores sem escape.

### 🧪 Qualidade, Refatoração & Documentação
- **Modularização do banco de vozes (`#135`, `#141`, issue `#14`):** divide `voice_bank.py` em quatro módulos (`voice_bank.py`, `voice_bank_clustering.py`, `voice_bank_refinement.py`, `voice_bank_samples.py`, além de `voice_bank_cleanup.py`) e quebra `cluster_and_identify_speakers` em etapas menores.
- **Ruff ampliado e cobertura mínima (`#118`):** ativa regras `B` (Bugbear) e `PLE` (Pylint) e impõe piso de cobertura de testes de `55%`.
- **Checagem de tipos com `mypy` (`#119`):** adiciona verificação de tipos em modo brando no CI (`mypy.ini`).
- **Testes de propriedade com Hypothesis (`#120`):** valida tempos, capítulos e blocos de áudio por geração automática de casos.
- **Testes de fronteira de importação (`#121`):** impede acoplamentos indevidos entre painel web, worker e bibliotecas internas.
- **Referência de arquitetura Rust (`#111`):** documenta avaliação técnica de eventual migração para Rust em `docs/referencia-rust/`.

---

## [1.0.0] — 2026-11-28

Primeira versão completa (**v1.0.0**) pronta para uso contínuo do OBS Studio até a publicação no YouTube, reunindo **26 melhorias** integradas após a série `v0.1.x` e validadas com **287 testes automatizados**.

### ⚡ Desempenho & GPU
- **Mosaico em chamada única do FFmpeg (D5 / #71):** extração dos 16 quadros em um único processo (com salto rápido `-ss` antes do `-i`, `-an -sn -dn`), preservando quadros válidos em falha parcial e registrando motivo em caso de fallback para CPU.
- **Gestão de VRAM e edição completa do `.env` pela interface (D2 / #70):** configure pastas, modelo/precisão do Whisper, dispositivo, faixas separadas, pausa automática e ficha técnica do OBS direto pelo painel sem editar arquivos na mão.
- **Pausa automática com jogo ou gravação ativos (D4 / #61):** reduz prioridade do worker e pausa entre blocos ao detectar gravação do OBS ou jogo D3D em tela cheia no Windows.

### 🎙️ Transcrição & Legendas
- **Glossário do grupo para o Whisper (A5 / #72):** lista editável pela interface (`database/glossario.txt`, até 200 termos, com leitura tolerante a BOM UTF-8 do Bloco de Notas) injetada no `initial_prompt` sem nunca cortar termos no meio.
- **Editor de transcrição na interface (A6 / #78):** edite o texto de qualquer fala na aba **Legenda**, regrave o `.srt`, atualize o prompt da IA e a descrição do YouTube, desfaça com **Voltar ao original**, preserve correções ao reprocessar (com reindexação automática) e receba sugestões automáticas de termos corrigidos 2+ vezes para o glossário.

### 🛡️ Robustez, Backup & Diagnóstico
- **Alerta de espaço em disco antes de processar (F8 / #73):** estima blocos WAV e normalização (ignorando vídeos já normalizados), soma pastas no mesmo disco e avisa ou bloqueia (`HTTP 507`) antes de começar.
- **Caixa-preta de quedas nativas — ex.: `0xC0000409` (F1 / #80):** `faulthandler` + cabeçalho de versões + monitor de VRAM/RAM e etapa a cada 5 s, leitura do módulo que falhou no Registro de Eventos do Windows (`wevtutil`) e captura também em encerramentos abruptos com código `1` (`TerminateProcess`).
- **Relatório de problema em `.zip` sanitizado (F3 / #86):** empacota diagnóstico, ambiente, histórico, configurações sem segredos, logs das últimas 24 h (sem falas `[FALA #...]`) e relatórios de queda dos últimos 7 dias, com varredura final que bloqueia o download se encontrar qualquer vazamento.
- **Backup e restauração (F4 / #90):** gera `.zip` com `vozes_amigos/`, SQLite (consolidando WAL via `sqlite3.backup`) e configurações sem chaves de API; backup automático semanal (mantém os 4 últimos), importação validada e restauração segura com backup prévio do estado atual e preservação das chaves locais.

### ✂️ Cortes 100% Lossless & Capítulos
- **Pré-visualização do corte antes de exportar (C1 / #79):** gera cópia leve temporária (`360p`) protegida por token de sessão, com linha do tempo das falas, ajuste fino de 1 s / 1 quadro e botões para testar os 5 s do início e do fim.
- **Verificação automática após cada corte (C4 / #76):** inspeciona duração, faixas de áudio, sincronia aproximada e leitura completa via `ffprobe` após exportar (verde/amarelo/vermelho), sem nunca apagar o arquivo gerado.
- **Exportar cortes em lote (C3 / #83):** seleção de múltiplos destaques com fila sequencial em ordem cronológica, verificação de espaço livre (`disk_space`), cancelamento limpo e status por item.
- **Capítulos em texto e `.txt` (C5 / #85):** botões **Copiar capítulos** e **Salvar capítulos em `.txt`** na aba YouTube usando a mesma normalização do YouTube (`00:00:00`, intervalo mínimo de 10 s e aviso quando há menos de 3 capítulos).

### 🧠 IA, Metadados & Miniaturas
- **Temperatura menor e esquema rígido JSON (B7 / #74):** usa temperatura baixa (`0.2`) na extração estruturada, valida esquema estrito da resposta e faz retry automático com nota de correção.
- **Estimativa de tokens antes do envio (B10 / #77):** exibe custo aproximado (transcrição + mosaicos no Gemini + instruções + reserva de saída) com indicador verde/amarelo/vermelho antes de processar/reanalisar.
- **Validador de metadados do YouTube (B4 / #81):** alerta sobre limites de título/descrição/tags, capítulos inválidos e só adiciona a tag `4K 60fps` quando confirmada pelo `ffprobe`.
- **Estilos de título com 5 opções + refazer título único (B9 / #84):** gera títulos nos tons *Engraçado*, *Curioso*, *Direto* e 2 *Livres*, permitindo refazer individualmente com **Mais curto** ou **Outro tom**.
- **Conferência de destaques contra a fala (B2 / #87):** ajusta pontas dos destaques para bordas reais de frase (com folga de início/fim), descarta trechos sem fala nem hype e sinaliza trechos que precisam de revisão.
- **Ranking híbrido de destaques (B3 / #88):** combina nota da IA (60%) com telemetria de risada/caos/Soundpad (40%) e exibe as duas notas nos cards.
- **Mosaicos adicionais (B8 / #89):** gera mosaicos por hora (vídeos >1 h) e por mudança de cena e os envia ao Gemini junto do mosaico principal para detectar trocas de jogo com precisão.
- **Sugestão de miniatura (B6 / #92):** extrai 3 a 5 quadros nítidos (`1280x720`) nos picos de hype filtrando telas escuras/borradas/lisas e sugere 2 textos curtos de chamada.
- **IA local opcional com Ollama (B11 / #94):** integração com Ollama offline (`127.0.0.1:11434`), cálculo automático de `num_ctx`, limpeza de VRAM antes e `keep_alive: 0` após a execução.

### 🖥️ Experiência no Painel & OBS
- **Erros em linguagem simples (E6 / #75):** traduz 19 cenários comuns de falha (VRAM, disco, FFmpeg, porta em uso, arquivo aberto, cota/chave de IA, queda do worker) para explicação clara e ação imediata, mantendo detalhes técnicos recolhíveis.
- **Impedir suspensão do Windows e avisar ao terminar (E4 / #82):** usa `SetThreadExecutionState` durante o processamento (sem alterar plano de energia), envia notificação balão no Windows e opcionalmente mensagem em webhook do Discord (mascarado e protegido contra vazamento em logs).
- **Fila de vários vídeos e processamento noturno (E3 / #91):** fila persistida no SQLite (`process_queue`), execução sequencial 1 por vez, retomada automática via checkpoints, agendamento de horário e ação pós-fila (nada / suspender / desligar) com confirmação e contagem cancelável de 60 s.
- **Pacote de publicação (E2 / #93):** aba dedicada com título, descrição, tags e capítulos na ordem do YouTube Studio, contadores de limite e botões individuais + **Copiar tudo**.
- **Conferir e ajustar o OBS pela interface (E5 / #95):** lê fontes do OBS em modo leitura, permite escolher layout (6/2/1 faixas) e função por fonte, mostra prévia das mudanças, aplica somente com OBS fechado e arquivo inalterado (`base_hash`) criando backup e permitindo **Desfazer**.
- **Tour inicial e dicas contextuais (E8 / #96):** tour interativo em 4 passos na primeira visita e dicas por tela sem coletar dados pessoais.

---

## [0.1.3] — 2026-11-26

- **Instalador Windows (`BanidoStudio-Setup.exe`)** com escolha de pasta de instalação e pasta de dados (`#68`), verificação SHA-256 e dependências fixadas (`#28`).
- **Atualizador integrado** para instalações via `.exe` (GitHub Releases, `#22`) e via `git clone`.
- **Interface guiada para iniciantes (`#63`, `#27`)**: quadro "Seu computador está pronto?", assistente inicial e botões de ajuda.
- **Refatoração modular (`#64`, `#65`, `#66`, `#69`)**: separação em `app/routers/`, `app/ai/`, `app/transcription/` e `app/static/js/`.
- **Áudio & Corte exato (`#29`, `#30`, `#31`)**: preservação opcional da faixa de mix original como backup e modo de corte exato no quadro.
- **Licença GPL-3.0 e relatório sanitizado inicial (`#26`)**.

## [0.1.0] — 2026-11-25

- Versão inicial com pipeline paralelo em blocos (`faster-whisper` + `SpeechBrain ECAPA-TDNN`), mosaico 4x4 para visão multimodal, suporte a Google Gemini, NVIDIA NIM e Claude Web, normalização lossless YouTube Gold (`-15.5 LUFS`) em passada única, cortes lossless, gravação de capítulos no `.mkv` e painel web em FastAPI.
