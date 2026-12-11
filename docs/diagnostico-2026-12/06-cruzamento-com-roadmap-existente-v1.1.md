---
titulo: Cruzamento do diagnóstico com o roadmap A-F, issues e PRs existentes
versao: 1.1
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
fontes-consultadas:
  - propostas/melhorias-alem-das-issues.md (roadmap vivo, frentes A-F, atualizado em 10/12/2026)
  - auditorias/auditoria-2026-12-09.md (issues #127 a #132)
  - propostas/tecnicas-qualidade-agentes.md (itens 1 a 13 de qualidade de código)
  - entregas/changelog-v1.1.md
  - issues e PRs abertos no GitHub em 11/12/2026
---

# Cruzamento com o roadmap existente — v1.1

## 1. Por que este documento existe

A v1.0 do diagnóstico foi feita só a partir do código. A v1.1 confronta cada achado com o que **já foi decidido, planejado ou entregue** no projeto: o roadmap das frentes **A a F**, a auditoria de **09/12/2026**, o plano de qualidade de código e o changelog da **v1.1**. O objetivo é não repetir trabalho, não reabrir decisões já tomadas e mostrar com clareza o que é **realmente novo**.

**Analogia:** a v1.0 foi um exame feito sem olhar o prontuário. A v1.1 é o mesmo exame lido junto com o prontuário: alguns achados já estavam anotados, outros já foram tratados, e alguns são de fato novidade.

## 2. Decisões já tomadas que este diagnóstico respeita

| Decisão | Data | Efeito sobre o diagnóstico v1.0 |
|---|---|---|
| **Publicação no YouTube só à mão, sem API** | 25/11/2026 | Proposta "envio direto ao YouTube como rascunho" → **descartada pelo usuário** |
| **Sem Shorts** (C2 descartado) | 25/11/2026 | Proposta "cortes verticais para Shorts" → **descartada pelo usuário** |
| **Sem monetização** (B5 descartado) | 25/11 e 26/11/2026 | Nenhuma proposta da v1.0 dependia disso |
| **E1 (assinatura do instalador/certificado) sem interesse por ora** | 26/11/2026 | Propostas de assinatura de código e de atualização → **adiadas**, mantidas só como referência |
| **PRs pequenos e simples** (#67 rejeitado por ser complexo) | 25/11/2026 | Propostas grandes (Modo Simples, persistência) passam a ser divididas em passos pequenos |
| **Cerca de 3 amigos leigos, PCs mais fracos** | 25/11/2026 | Reduz a prioridade da migração do torch para `cu128` (foco em placas novas) e aumenta a de robustez |
| **Nada de configuração manual para o usuário** | 25/11/2026 | Reforça propostas de bandeja do sistema e pasta monitorada |

## 3. Matriz de cruzamento dos achados

**Legenda da coluna Situação:**
1. **Novo** — não aparece no roadmap, na auditoria nem nas issues.
2. **Complementa** — o tema existe, mas o achado cobre um caso que ficou de fora.
3. **Duplicata** — já está registrado; o diagnóstico só confirma.
4. **Já entregue** — resolvido na main antes deste diagnóstico.
5. **Descartado pelo usuário** / **Adiado pelo usuário** — contraria uma decisão registrada.

### 3.1 Bugs e riscos (documento 02)

| # v1.0 | Achado | Situação | Onde já aparece | Item do roadmap proposto |
|---|---|---|---|---|
| 1 | Jogo/contexto com hífen derruba o worker | **Novo** | — | **F9** (novo) |
| 2 | Cortes fora da checagem de "ocupado" | **Complementa** | #130 / PRs #136-#138 (travas) e C3 (lote) cobrem worker e voz, não cortes | **F10** (novo) |
| 3 | Fila ignora atualização em andamento | **Complementa** | E3 (fila) e #123 (desligamento) não tratam atualização; PR #144 mexe no painel de atualização | **F11** (novo) |
| 4 | Workers órfãos após queda do servidor | **Complementa** | F2 (retomada automática, sem PR) e #136 (trava de placa) | **F2** (pré-requisito) |
| 5 | Colisão de cache da prévia de áudio | **Novo** | Relacionado a C1 (pré-visualização) | **C6** (novo) |
| 6 | Nomes reservados do Windows em `sanitize_filename` | **Duplicata** | Issue **#132** | — |
| 7 | Checkpoint ignora glossário/modelo; temporários acumulam | **Novo** | Relacionado a A5 (glossário) e F8 (espaço em disco) | **F12** (novo) |
| 8 | Configuração de texto perde `#` e aspas | **Complementa** | D2 e PR #143 (editor do `.env`) | **D2** (ajuste) |
| 9 | Renomear não leva `- capitulos.txt` | **Complementa** | C5 (capítulos em `.txt`) | **C5** (ajuste) |
| 10 | Escrita não atômica, conexões sem `finally`, sem versão de esquema | **Complementa** | #131 / PR #134 (migrações ao restaurar backup) | **F13** (novo) |
| 11 | Ollama local disputa VRAM | **Complementa** | B11 (Ollama) e #136 (um vídeo por vez na placa) | **D2** / **B11** (ajuste) |
| 12 | Suspender hiberna; subpastas do OBS | **Duplicata** | Issue **#132** | — |

### 3.2 Segurança, atualizador e dependências (documento 03)

| Achado | Situação | Onde já aparece | Item proposto |
|---|---|---|---|
| Sem proteção contra clickjacking | **Novo** | Auditoria 09/12, item 14, trata rotas GET só como "higiene" | **F14** (novo) |
| Cookie de sessão fixo por processo; logout por GET | **Novo** | #124 tratou só acentos no token/cookie | **F14** (novo) |
| `_FAILURES` sem limite | **Novo** | — | **F14** (novo) |
| Chaves de API em texto puro | **Duplicata** | **F6** (sem PR) | F6 |
| Atualização sem assinatura | **Adiado pelo usuário** | **E1** adiado em 26/11 | — |
| `.sha256` opcional no atualizador | **Complementa** | #129 / PR **#133** já confere SHA-256 quando o arquivo existe | **F7** (resto) |
| Instalação via git segue a `main`; sem desfazer | **Novo** | — | **F15** (novo) |
| `get-pip.py` e `7zr.exe` sem hash; FFmpeg "latest" | **Complementa** | Issue **#24** (fechada) cobriu Python, FFmpeg e MKVToolNix | **#24** (complemento) |
| `pillow <13` impede correções | **Novo** | Issue #9 (fechada) fixou faixas, não esta | **F16** (novo) |
| torch `cu121` limitado à 2.5.1 | **Complementa** | Issue **#127** (trio de GPU) | #127 |
| Release sem testes, actions sem SHA fixo | **Duplicata** | **F7** ("faltam hash, testes prévios e assinatura") | F7 |
| Sem runner Windows no CI | **Complementa** | **F5** (ponta a ponta) | F5 |
| Sem `pip-audit`/Dependabot/CodeQL | **Novo** | Não consta na lista de qualidade (itens 1-13) | **Qualidade 14** (novo) |
| Cobertura baixa em `pipeline.py` e `worker.py` | **Duplicata** | Qualidade, item **4** | Qualidade 4 |
| Teste com MKV sintético | **Duplicata** | **F5** | F5 |
| Cache-busting manual `?v=N` | **Novo** | — | **Qualidade 15** (novo) |
| CHANGELOG da v1.1 ausente no repositório | **Complementa** | `entregas/changelog-v1.1.md` existe no projeto; falta levar ao `CHANGELOG.md` | Tarefa de documentação |

### 3.3 Features propostas na v1.0 (documento 04)

| Feature v1.0 | Situação | Onde já aparece | Destino na v1.1 |
|---|---|---|---|
| Envio direto ao YouTube (API) | **Descartado pelo usuário** | Decisão de 25/11 | Retirado |
| Cortes verticais para Shorts | **Descartado pelo usuário** | **C2** descartado | Retirado |
| Assinatura de atualizações e de código | **Adiado pelo usuário** | **E1** | Retirado do roteiro ativo |
| Modo Simples (3 passos) | **Novo** | Relacionado a E8 (tour) e à modernização M1-M7 | **E9** (novo, em passos pequenos) |
| Unificar abas sobrepostas | **Novo** | Relacionado a E2 (Pacote de publicação) | **E9** (passo 1) |
| Ícone na bandeja do sistema | **Novo** | — | **E10** (novo) |
| Aviso de atualização com notas simples | **Duplicata** | PR **#144** aberto | #144 |
| Canal estável por tags e desfazer | **Novo** | — | **F15** (novo) |
| Pasta monitorada | **Complementa** | **E3** (fila); depende da decisão de subpastas na **#132** | **E11** (novo) |
| `.mp4` e subpastas | **Duplicata** | **#132** (decisão pendente) | #132 |
| Miniatura com texto aplicado | **Complementa** | **B6** foi entregue "sem montar a capa" | Extensão do **B6**, a decidir |
| SpeechBrain em processo separado | **Duplicata** | **#127** | #127 |
| Chaves protegidas por DPAPI | **Duplicata** | **F6** | F6 |
| Botão "Gerar relatório" | **Já entregue** | **F3** (PR #86) | Retirado |
| Versão de esquema e persistência atômica | **Novo** | Relacionado a #131 | **F13** |
| Job Object para workers | **Complementa** | **F2** | F2 |
| Checkpoint ciente de configuração | **Novo** | — | **F12** |

## 4. Itens novos propostos para o roadmap

Numeração contínua às frentes existentes. Todos com **estado "Proposto (diagnóstico 11/12)"**, aguardando a decisão do Matheus, e pensados como **PRs pequenos**.

| Código | Proposta | Impacto | Esforço | Risco | Origem |
|---|---|---|---|---|---|
| **C6** | Chave da prévia de áudio em milissegundos | Baixo | Baixo | Baixo | Bug 5 |
| **E9** | **Modo Simples** em 3 passos, entregue em 3 PRs: (1) unificar abas sobrepostas; (2) tela inicial com 3 cartões; (3) botão "Modo avançado" com preferência salva | Alto | Médio | Baixo | Feature v1.0 |
| **E10** | **Ícone na bandeja do sistema** (abrir painel, ver progresso, sair), sem janela de console | Médio | Médio | Médio | Feature v1.0; reduz o risco 4 |
| **E11** | **Pasta monitorada:** gravação nova e estável entra na fila sozinha | Médio | Médio | Baixo | Feature v1.0; depende da #132 |
| **F9** | Argumentos do worker na forma `--opcao=valor` | Baixo | Baixo | Baixo | Bug 1 |
| **F10** | Cortes (lote e avulso) incluídos nas travas de "ocupado" | **Alto** | Baixo | Baixo | Bug 2 |
| **F11** | Fila e cortes bloqueados durante atualização | Médio | Baixo | Baixo | Bug 3 |
| **F12** | Checkpoint considera modelo, idioma e glossário; limpeza de temporários de trabalhos com erro | Médio | Baixo | Baixo | Risco 7 |
| **F13** | Persistência segura: `settings.json` atômico, conexões com `finally`, `PRAGMA user_version` | Médio | Médio | Baixo | Risco 10 |
| **F14** | Endurecimento do painel: cabeçalhos anti-clickjacking, sessão aleatória por login, logout só por POST, limite em `_FAILURES` | Médio | Baixo | Baixo | Seg. 1.1-1.4 |
| **F15** | Atualização via git por **tags estáveis**, com **desfazer** automático se o `pip` falhar | Médio | Médio | Médio | Atualizador |
| **F16** | `pillow <14` (correção de 42 vulnerabilidades conhecidas) | Médio | Baixo | Baixo | Dependências |
| **Qualidade 14** | `pip-audit` no CI e Dependabot | Médio | Baixo | Baixo | CI |
| **Qualidade 15** | Cache-busting automático do frontend | Baixo | Baixo | Baixo | Frontend |

**Ajustes em itens existentes (sem código novo de roadmap):** D2 (não alterar `#` e aspas), C5 (renomear leva o `.txt`), D2/B11 (Ollama local conta como uso de placa), F2 (Job Object como pré-requisito), F7 (`.sha256` obrigatório agora que a release já o publica), #24 (hash de `get-pip.py` e `7zr.exe`), #127 (avaliar `cu128` só depois de conferir as placas dos amigos).

## 5. O que já está planejado no roadmap e ainda falta

Situação conferida nos documentos do projeto (10/12/2026) e no GitHub (11/12/2026).

### 5.1 Itens do roadmap sem PR

1. **A1** — conjunto de referência e medição de qualidade (**primeiro da fila**; destrava A2-A4, D1 e D6).
2. **A2** (escopo reduzido), **A3**, **A4** — confiabilidade da identificação de voz.
3. **A7** (cadastro guiado de amigo) e **A8** (diarização com sobreposição; só se A1 mostrar necessidade).
4. **B1** — análise em duas etapas para sessões longas (conversa com a decisão da **#128**).
5. **D1** — inferência em lotes do faster-whisper; **D3** — pular blocos inteiros sem fala.
6. **D6** — teste de qualidade de modelo (aprovado; espera o A1; plano manual em `propostas/plano-teste-modelos-transcricao.md`).
7. **E7** — busca em toda a biblioteca.
8. **F2** — retomada automática depois de queda.
9. **F5** — teste de ponta a ponta no CI.
10. **F6** — chaves de API protegidas pelo Windows.
11. **F7** (resto) — testes antes da release e hash gerado automaticamente.
12. **Adiado:** E1. **Descartados:** B5 e C2.

### 5.2 Issues e PRs abertos

1. **#127** — falta enviar as versões das bibliotecas de GPU do PC para fixar o trio; depois, vozes em subprocesso.
2. **#128** — falta decidir entre enxugar a transcrição ou dividir em partes (aviso já entregue no #139).
3. **#132** — duas decisões (reanálise sobrescreve título e nomes? subpastas do OBS?) e ajustes do ruff.
4. **#62** — fechar depois do D6.
5. **#14** — continua **aberta no GitHub**, embora o changelog da v1.1 diga que o assunto foi encerrado (#135, #141). Fechar.
6. **#12** (custo da passada única de normalização) e **#5** (falas sobrepostas) — abertas, dependem do A1.
7. **PR #144** — lista de mudanças no painel de atualização, aberto.

### 5.3 Pendências com o Matheus

1. Teste manual no Windows dos itens mesclados sem teste real: F1, E4, E3, E5, F8, F4, D5 em 4K, C1/C3/C4, B8 e PRs #136-#140.
2. Revisar os textos do tour (`tour.js`, E8).
3. Entregar 3 a 5 trechos de 2 minutos corrigidos à mão (insumo do A1).

### 5.4 Qualidade de código ainda não feita

1. Item **4** — testes com dublês nas partes pesadas (`pipeline.py` 9%, `worker.py` 10%).
2. Item **6** — snapshot/golden de capítulos, descrição e SRT.
3. Item **7** — avaliação pequena das IAs.
4. Item **9** — lint de JavaScript.
5. Itens **10** a **13** — pré-commit, código morto, mutação, ponta a ponta com navegador.
6. Esvaziar a lista de exceções do mypy (16 arquivos), um por vez.

### 5.5 Calibrações pendentes registradas nos itens entregues

1. **B3** — pesos 60/40 e penalidade de 5 pontos.
2. **C4** — tolerâncias da verificação pós-corte.
3. **B6** — limiares de qualidade dos quadros.
4. **B8** — limiar de cena 0,25.
5. **D5** — medição em vídeo 4K real.

Todas dependem do **A1** ou de teste em gravação real.
