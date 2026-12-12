---
titulo: Proposta de nova versão do roteiro vivo (melhorias além das issues)
versao: 1.4
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
documento-de-origem: propostas/melhorias-alem-das-issues.md do projeto Banido Studio (última atualização 10/12/2026)
base-analisada: main @ 8470dcc (release v1.1); issues e PRs conferidos no GitHub em 12/12/2026
situacao: proposta; o arquivo original não foi alterado
---

# Proposta de nova versão do roteiro vivo — v1.4

## 1. Como usar esta proposta

O roteiro vivo do projeto (`propostas/melhorias-alem-das-issues.md`, atualizado em 10/12) continua sendo a referência. Este arquivo propõe a **próxima versão** dele, com os achados das quatro rodadas de diagnóstico **encaixados nas frentes A a F**, as **duplicatas marcadas** e as **pendências atualizadas para 12/12**.

**Analogia:** é a planta revisada entregue ao lado da planta original. Quem decide se ela substitui a antiga é o dono da obra.

**Para aplicar, se o Matheus aprovar:**

1. Substituir, no original, o bloco **"Painel de status"** pela seção 3 deste arquivo.
2. Substituir **"Pendências em 10/12/2026"** pela seção 5 (a lista de 10/12 passa a ficar marcada como superada, como já foi feito com a de 08/12).
3. Acrescentar ao fim de cada frente (A a F) as linhas novas da seção 4.
4. Aplicar os quatro ajustes de texto da seção 6.
5. Manter sem mudança as seções "0. O que já está coberto", "Como ler as tabelas" e as tabelas de propostas das frentes A a F.

## 2. O que muda em relação à versão de 10/12

1. **Itens novos encaixados nas frentes:** C6; E9 a E14; F9 a F29; Qualidade 14 e 15. São **30 códigos novos**, dos quais 3 (E12 a E14) vêm da revisão de UX de 12/12.
2. **Estados atualizados:** F7 (hash publicado na v1.1), D2 e B3 (chaves no editor pelo #143), E8 (textos ainda sem revisão), release (v1.1 publicada em 10/12).
3. **Duplicatas marcadas:** 9 achados das rodadas de diagnóstico eram itens já registrados (seção 4.7).
4. **Uma divergência encontrada:** o roteiro diz que a **issue #14 foi fechada** pelo #135, mas no GitHub ela continua **aberta** em 12/12 (seção 5, item 7).
5. **Perguntas do roteiro já respondidas** passam a mostrar a resposta (seção 6, item 4).
6. **Recomendação de prioridade:** as "ondas" de 25/11 dão lugar a uma referência ao backlog único (documento 11 do diagnóstico), que já ordena tudo por impacto e esforço.

## 3. Painel de status (proposta, 12/12/2026)

### 3.1 Contagem

| Situação | Antes (10/12) | Agora (12/12) |
|---|---|---|
| Itens no roteiro | 46 | **76** (46 + 30 novos) |
| Concluídos na `main` | 30 | 30 |
| Aprovados e pendentes | 1 (D6) | 1 (D6) |
| Sem PR, com escopo detalhado | 13 | 13 |
| Novos, com especificação de correção (E-xx) | — | 22 (C6 e F9 a F29) |
| Novos, sem especificação E-xx | — | 8 (E9 a E14, Qualidade 14 e 15) |
| Adiado | 1 (E1) | 1 (E1) |
| Descartados | 2 (B5, C2) | 2 (B5, C2) |

### 3.2 Estado dos itens que já existiam e mudaram

| # | Item | Estado em 10/12 | Estado proposto em 12/12 | Motivo |
|---|---|---|---|---|
| B3 | Ranking híbrido | Concluído; "incluir as chaves no editor do D2" pendente | Concluído; chaves no editor **feitas** | PR #143 |
| D2 | Gestão de VRAM e edição do `.env` | Concluído; "chaves novas ainda podem ser incluídas" | Concluído; chaves incluídas. Complemento: **Bug 8** (`#` e apóstrofo trocados por espaço) e **risco 11** (Ollama local não conta como uso da placa) | PR #143; diagnóstico v1.0 |
| E6 | Mensagens em linguagem simples | Concluído | Concluído. Complemento: **E12** (as rotas ainda devolvem texto técnico) e **F27** (erro inesperado vira "Erro 500") | Diagnóstico v1.3 |
| E8 | Tour inicial | Concluído; textos aguardam revisão | Igual: textos ainda aguardam revisão | Sem mudança em `tour.js` |
| F3 | Relatório de problema | Concluído | Concluído. Complemento: **F27c** (relatório não inclui `update_*.log`) | Diagnóstico v1.3 |
| F4 | Backup e restauração | Concluído | Concluído. Complemento: **F28** (restaurar traz de volta a fila) | Diagnóstico v1.3 |
| F7 | Publicação automática da release | Sem PR; faltam hash, testes prévios e assinatura | **Parcial:** o `.sha256` já sai na release v1.1. Faltam testes antes de publicar e tornar o `.sha256` obrigatório no atualizador; assinatura segue adiada (E1) | Release v1.1, PR #133 |
| C3 | Lote de cortes | Concluído | Concluído. Complementos: **F10**, **F17**, **F18**, **F22**, **F25** | Diagnóstico v1.0 a v1.3 |
| C4 | Verificação pós-corte | Concluído | Concluído. Complemento: **F19** (aviso amarelo falso em todo corte rápido) | Diagnóstico v1.2 |
| C5 | Capítulos em `.txt` | Concluído | Concluído. Complemento: **Bug 9** (renomear deixa o `.txt` para trás), junto com **F20** | Diagnóstico v1.0 e v1.2 |
| E3 | Fila noturna | Concluído | Concluído. Complementos: **F11**, **F25d**, **F28** | Diagnóstico |
| E4 | Não suspender | Concluído | Concluído. Complemento: lote de cortes e atualização ainda não impedem a suspensão (**F25**) | Diagnóstico v1.3 |
| D4 | Pausar com jogo ou OBS | Concluído | Concluído. Complemento: **F22** (lotes de normalização e de cortes não pausam) | Diagnóstico v1.2 |
| F2 | Retomada automática | Sem PR | Sem PR. Pré-requisito novo: workers presos a um Job Object (**risco 4**, especificação E-19) | Diagnóstico v1.0 |

## 4. Linhas novas, por frente

As colunas seguem o padrão do roteiro (**Impacto**, **Esforço**, **Risco**), com duas a mais: **Estado** e **Onde está**. "Especificação E-xx" aponta para `docs/diagnostico-2026-12/09-especificacoes-de-correcao-v1.3.md`; "issue I-xx", para os textos prontos em `13-textos-de-issues-v1.4.md`.

### 4.1 Frente C. Cortes, lossless e capítulos

| # | Proposta | Impacto | Esforço | Risco | Estado | Onde está |
|---|---|---|---|---|---|---|
| C6 | **Prévia de áudio com chave em milissegundos.** Duas janelas com o mesmo segundo inteiro tocam o mesmo trecho. | Baixo | Baixo | Baixo | Novo, especificado | E-11; issue I-22 |

### 4.2 Frente E. Experiência para usuários leigos

| # | Proposta | Impacto | Esforço | Risco | Estado | Onde está |
|---|---|---|---|---|---|---|
| E9 | **Modo Simples** em 3 PRs: unificar abas sobrepostas, tela inicial com 3 cartões, botão "Modo avançado" com preferência salva. | Alto | Médio | Baixo | Novo, só proposta | Diagnóstico, doc. 06; issue I-27 |
| E10 | **Ícone na bandeja do sistema** (abrir painel, ver progresso, sair), sem janela de console. Reduz o risco de fechar o console no meio de um trabalho. | Médio | Médio | Médio | Novo, só proposta | Doc. 06; issue I-28 |
| E11 | **Pasta monitorada:** gravação nova e estável entra na fila sozinha. | Médio | Médio | Baixo | Novo, só proposta; depende da decisão de subpastas (#132) | Doc. 06; issue I-28 |
| E12 | **Erros das rotas em linguagem simples:** os erros 500 de sistema (gravar o `.env`, salvar glossário, salvar capítulos, ler o OBS) passam pela tabela do E6; mensagens sem "o que fazer" reescritas; sem jargão ("Job", "MKV"). | Alto | Baixo | Baixo | Novo, especificado | Doc. 12 (U-01 a U-03) |
| E13 | **Guia dos amigos e README atualizados:** o guia deixa de mandar editar o `.env` e reinstalar para atualizar; README em duas camadas ("Para quem vai usar" e "Para quem desenvolve"). | Alto | Baixo | Baixo | Novo; rascunhos prontos | Doc. 12 (U-12 a U-14); rascunhos na rodada v1.4 |
| E14 | **Lote de cortes lembrado depois de reiniciar:** "5 de 8 prontos; refazer os que faltaram". | Médio | Médio | Baixo | Novo, só proposta; depois do F25 | Doc. 12 (U-07) |

### 4.3 Frente F. Robustez e operação

| # | Proposta | Impacto | Esforço | Risco | Estado | Onde está |
|---|---|---|---|---|---|---|
| F9 | Jogo ou contexto começando por hífen derruba o worker; usar `--opcao=valor`. | Baixo | Baixo | Baixo | Novo, especificado | E-10; I-01 |
| F10 | Cortes (lote e avulso) incluídos nas travas de "ocupado". | **Alto** | Baixo | Baixo | Novo, especificado; complementa #130 (fechada) | E-01; I-02 |
| F11 | Fila e cortes bloqueados durante a atualização. | Médio | Baixo | Baixo | Novo, especificado; complementa E3 | E-01; I-03 |
| F12 | Checkpoint considera modelo, idioma e glossário; limpeza de temporários de trabalhos com erro. | Médio | Baixo | Baixo | Novo, especificado | E-12; I-05 |
| F13 | Persistência segura: `settings.json` atômico, conexões com `finally`, depois `PRAGMA user_version`. | Médio | Médio | Baixo | Novo, especificado; complementa #131 (fechada) | E-13; I-06 |
| F14 | Endurecimento do painel no modo rede: anti-clickjacking, sessão por login, logout por POST, limite em `_FAILURES`. | Médio | Baixo | Baixo | Novo, especificado | E-14; I-07 |
| F15 | Atualização por git com **desfazer** se o `pip` falhar; seguir tags é decisão pendente. | Médio | Médio | Médio | Novo, especificado | E-18; I-08 |
| F16 | `pillow <14` (42 vulnerabilidades conhecidas nas versões permitidas hoje). | Médio | Baixo | Baixo | Novo, especificado | E-15; I-09 |
| F17 | Dois cortes com o mesmo título se sobrescrevem. | Médio | Baixo | Baixo | Novo, especificado; complementa C3 | E-02; I-10 |
| F18 | Corte que falha deixa arquivo parcial com o nome final. | Médio | Baixo | Baixo | Novo, especificado; complementa C3 | E-02; I-11 |
| F19 | Corte rápido começa sem som e a conferência sai sempre amarela. | Alto | Baixo | Médio-baixo | Novo, especificado; resto da #13 (fechada), que levou o vídeo ao quadro-chave mas não o áudio | E-03; I-12 |
| F20 | Renomear pareia o MKV com a legenda errada; leva também o `.txt` de capítulos (Bug 9). | Médio | Baixo | Baixo | Novo, especificado; complementa C5 | E-04; I-13 |
| F21 | FFmpeg e FFprobe sem tempo limite (15 chamadas). | Médio | Médio | Médio-baixo | Novo, especificado | E-05; I-14 |
| F22 | Lotes de normalização e de cortes não pausam com jogo ou gravação. | Médio | Baixo | Baixo | Novo, especificado; complementa D4 | E-09; I-15 |
| F23 | Tempo `inf` ou duração `nan` derruba os capítulos. | Baixo | Baixo | Baixo | Novo, especificado | E-17; I-16 |
| F24 | Segmento nulo derruba a lista de participantes. | Baixo | Baixo | Baixo | Novo, especificado | E-17; I-17 |
| F25 | Reiniciar, atualizar e "desligar ao terminar" não esperam cortes nem a atualização; cortes e atualização não impedem a suspensão. | **Alto** | Baixo | Baixo | Novo, especificado; amplia F10 e F11 | E-01; I-04 |
| F26 | Instalador grava errado no `.env` uma pasta com acento ou cedilha. | Médio | Baixo | Baixo | Novo, especificado; complementa #24 (fechada) | E-06; I-18 |
| F27 | Erro inesperado vira "Erro 500" ou "SyntaxError" e não fica em log; relatório sem `update_*.log`. | Alto | Baixo | Baixo | Novo, especificado; complementa E6 e F3 | E-07; I-19 |
| F28 | Restaurar backup traz de volta a fila antiga e o "desligar ao terminar". | Médio | Baixo | Baixo | Novo, especificado; complementa F4 e E3 | E-08; I-20 |
| F29 | Logs acumulam sem limite. | Baixo | Baixo | Baixo | Novo, especificado; mesmo PR do F12 | E-12; I-21 |

**Itens do diagnóstico sem código novo, ligados a itens existentes:**

| Achado | Liga-se a | Onde está |
|---|---|---|
| Risco 4: workers continuam vivos depois que o servidor fecha | Pré-requisito do **F2** | E-19; I-24 |
| Bug 8: editor do `.env` troca `#` e apóstrofo por espaço | Ajuste do **D2** | E-16; I-23 |
| Risco 11: Ollama local não conta como uso da placa | Ajuste do **B11** e do **D2** | Diagnóstico, doc. 02, item 3.11 |

### 4.4 Plano de qualidade de código (itens 14 e 15)

| # | Proposta | Impacto | Esforço | Risco | Estado | Onde está |
|---|---|---|---|---|---|---|
| Qualidade 14 | `pip-audit` na CI e Dependabot (sem merge automático). | Médio | Baixo | Baixo | Novo, só proposta | I-25 |
| Qualidade 15 | Cache-busting automático no lugar do `?v=N` escrito à mão (36 ocorrências no `index.html`). | Baixo | Baixo | Baixo | Novo, só proposta | I-26 |

### 4.5 Testes no Windows

O item 5 das pendências de 10/12 ("teste manual no Windows dos itens mesclados sem teste real") ganhou um roteiro de 16 testes em quatro sessões curtas: `docs/diagnostico-2026-12/10-plano-de-testes-windows-e-cobertura-v1.3.md` (W-01 a W-16). Ele cobre também F21, F22, F25 e F26, que só puderam ser reproduzidos por leitura ou emulação.

### 4.6 Achados que não entram como item (já registrados)

| Achado do diagnóstico | Já registrado em | Marca |
|---|---|---|
| Nomes reservados do Windows (`CON`, `NUL`) | #132, item 2 | **Duplicata** |
| "Suspender" pode hibernar | #132, item 3 | **Duplicata** |
| Subpastas do OBS não aparecem | #132, item 4 | **Duplicata** |
| Reanálise sobrescreve título e nomes confirmados | #132, item 1 | **Duplicata** |
| Transcrição longa passa do limite de tokens | #128 (parte 1 feita no #139) | **Duplicata** |
| Versões das bibliotecas de GPU | #127 (parte 1 feita no #140) | **Duplicata** |
| Teste de ponta a ponta com vídeo sintético | F5 | **Duplicata** |
| Aviso de mudanças no painel de atualização | PR #144 (aberto) | **Duplicata** |
| Cobertura baixa nos módulos pesados | Qualidade 4 do plano de qualidade | **Duplicata** |

### 4.7 Fora do roteiro por decisão registrada (sem mudança)

1. Envio ao YouTube pela API: descartado (25/11).
2. C2 (Shorts 9:16) e B5 (monetização): descartados (25/11).
3. E1 (assinatura do instalador): adiado (26/11).

## 5. Pendências em 12/12/2026 (proposta para substituir a lista de 10/12)

**Mudou desde 10/12:**

1. **Release v1.1 publicada** em 10/12, igual à `main` atual e já com o `.sha256`.
2. **Chaves B3 e B4 no editor do `.env`:** feitas pelo #143.
3. **PR #144** (lista de mudanças no painel de atualização): aberto desde 10/12, aguardando revisão.
4. **Diagnóstico técnico** em quatro rodadas no ramo `analise/diagnostico-2026-12`: achados F9 a F29, especificações E-01 a E-20, plano de testes no Windows, backlog único e textos prontos de issues. Nada foi aplicado à `main`.

**Com o Matheus (precisa dele):**

1. **#127:** enviar a linha "Bibliotecas de GPU" de "Relatar um problema" (ou o `pip list` do `runtime\python.exe`).
2. **#128:** decidir entre enxugar a transcrição ou dividir em partes.
3. **#132:** decidir se a reanálise mantém ou sobrescreve título e nomes confirmados, e se as subpastas do OBS aparecem na biblioteca.
4. **OK para o PR pequeno** que liga a sugestão do B2 ao botão do C1 (o outro PR pequeno, das chaves, já entrou).
5. **Revisar o PR #144.**
6. **Revisar os textos do tour** (`app/static/tour.js`) e **entregar 3 a 5 trechos de 2 min corrigidos à mão** (insumo do A1).
7. **Issue #14:** o roteiro de 10/12 a dá como fechada, mas ela continua **aberta** no GitHub. Fechar quando quiser (a divisão já foi feita); a `voice_bank_clustering.py` segue como item à parte.
8. **Rodar as sessões A e B do plano de testes no Windows** (instalação e atualização; cortes e servidor).
9. **Duas decisões novas:** seguir **tags de versão** na atualização por git (afeta só a cópia git) e trocar o nome do motor de copiar e colar, que hoje usa o nome comercial de um serviço de IA de terceiros, por um nome neutro.
10. **Fechar a #62** depois do D6.

**Sem decisão nova (pode andar quando o Matheus autorizar implementação):**

1. **P0 do backlog:** F10, F11 e F25 juntos (E-01), F17 e F18 juntos (E-02), F26 (E-06).
2. **P1:** F27 (E-07), F28 (E-08), F19 (E-03), F20 com o Bug 9 (E-04), F22 (E-09).
3. **Qualidade:** limpar as exceções do mypy uma por vez; testes com dublês em `pipeline.py`, `worker.py`, `audio_pipeline` e `gemini`; teste de ponta a ponta (F5) com o vídeo sintético que o diagnóstico já usa.
4. **Itens sem PR ainda não aprovados:** A1 primeiro; depois A3 e A4, F2 (com o risco 4 antes), F5, E7, B1, D1, A7.

## 6. Ajustes de texto propostos no restante do roteiro

1. **"Base da análise"** (topo): hoje diz que vários módulos "não foram abertos". Proposta: acrescentar "Desde 11/12, o diagnóstico em `docs/diagnostico-2026-12` cobre todo o código; os pontos marcados 'a confirmar' abaixo foram conferidos lá."
2. **Frente B, "Achados no ai_director.py":** os itens 2, 3, 4 e 6 foram resolvidos por B2, B4 (tags fixas editáveis), B4 (limite do título) e B7. Proposta: acrescentar ao fim de cada um "(resolvido pelo Bx)". O item 5 (mosaico no fluxo de copiar e colar) precisa ser conferido contra o que o B8 entregou. O item 1 (transcrição inteira em uma chamada) continua aberto como B1 e #128.
3. **Menções ao nome comercial do serviço de IA de terceiros** (no achado 5 da frente B, na B8 e nas observações do B9 e do B10): trocar por "fluxo de copiar e colar no navegador", para alinhar com a decisão pendente sobre o nome do motor.
4. **"Perguntas para você decidir":** quatro das cinco já têm resposta registrada. Proposta de texto:
   1. Publicação: **só à mão**, sem API do YouTube (25/11).
   2. Shorts e TikTok: **fora** (C2 descartado, 25/11).
   3. Monetização: **fora** (B5 descartado, 25/11).
   4. Amigos: **cerca de três**, com PCs **mais fracos** que o do Matheus; por isso D2 e o modo de CPU continuam importantes.
   5. Privacidade da transcrição na nuvem: **em aberto**.

## 7. Recomendação de prioridade (proposta para substituir as "ondas")

As três ondas de 25/11 foram em grande parte cumpridas (30 itens concluídos). Proposta: substituir a seção por um parágrafo que aponte para o **backlog único** (`docs/diagnostico-2026-12/11-backlog-unico-priorizado-v1.3.md`), que ordena os 53 trabalhos em P0 a P3 e lista as decisões D-1 a D-12, e resumir os três primeiros passos:

1. **Programa ocupado (F10, F11, F25):** um PR, com o ajuste da tela de configurações.
2. **Erros com log (F27):** um PR.
3. **Sessões A e B no Windows:** confirmam F21, F22 e F26.

## 8. Histórico

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.4 | 2026-12-12 | Matheus Alves de Souza | Proposta de nova versão do roteiro vivo com 30 códigos novos, duplicatas marcadas e pendências de 12/12 |
