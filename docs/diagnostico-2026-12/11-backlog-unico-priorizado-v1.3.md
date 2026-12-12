---
titulo: Backlog único priorizado (impacto x esforço)
versao: 1.3
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (igual à release v1.1)
situacao: documento de planejamento; a escolha do que fazer é do Matheus
---

# Backlog único priorizado — v1.3

## 1. O que este documento junta

Até aqui, o trabalho pendente estava espalhado em cinco lugares: o **roteiro vivo** do projeto original (`propostas/melhorias-alem-das-issues.md`, frentes A a F), as **issues abertas** no GitHub, a lista de **qualidade de código**, e os achados das **três rodadas de diagnóstico** (F9 a F29, C6, E9 a E11, Qualidade 14 e 15). Este documento põe tudo numa **lista única**, com **uma linha por trabalho real**: quando dois códigos descrevem a mesma coisa, eles aparecem juntos na mesma linha.

**Analogia:** é a lista de compras da semana montada a partir de cinco bilhetes na geladeira; os itens repetidos viram um só, e a ordem segue o caminho do mercado.

**Conferido em 12/12/2026:** issues e PRs abertos no GitHub (#144, #132, #128, #127, #62, #14, #12, #5), release mais nova **v1.1** (10/12, igual à `main` atual, já com o `.sha256`), repositório **público**.

## 2. Critérios

1. **Impacto:** **Alto** quando evita perder trabalho, deixar o programa sem abrir ou melhora o vídeo publicado; **Médio** quando evita confusão ou retrabalho; **Baixo** quando é higiene ou caso raro.
2. **Esforço:** **Mínimo** (menos de 1 hora), **Baixo** (até 1 dia), **Médio** (1 a 3 dias), **Alto** (uma semana ou mais). Mesma escala do roteiro original, com o degrau "Mínimo" a mais.
3. **Prioridade:**
   1. **P0 — agora:** impacto alto ou médio com esforço mínimo ou baixo, ligados a perda de trabalho.
   2. **P1 — próximo:** o que mais melhora a vida dos amigos leigos ou destrava outros itens.
   3. **P2 — depois:** correções menores, prevenção e qualidade.
   4. **P3 — quando houver demanda:** features maiores ou itens condicionais.
4. **Decisões registradas respeitadas:** sem envio ao YouTube pela API, sem Shorts (C2), sem monetização (B5), assinatura do instalador adiada (E1), PRs pequenos, nenhuma configuração manual para os amigos.

## 3. Backlog

A coluna **Especificação** aponta onde o trabalho já está descrito em detalhe: documento 09 (E-xx), documento 10 (T-xx, W-xx) ou o escopo detalhado do projeto original.

### 3.1 P0 — agora

| # | Trabalho | Códigos reunidos | Tipo | Impacto | Esforço | Depende de | Especificação |
|---|---|---|---|---|---|---|---|
| 1 | Função única de "ocupado" para processamento, cortes e atualização; PC acordado durante cortes e atualização | F10, F11, F25, Bugs 2 e 3 | Correção | Alto | Baixo | — | E-01 |
| 2 | Corte com nome reservado e arquivo parcial | F17, F18 | Correção | Alto | Baixo | — | E-02 |
| 3 | Instalador lê e grava o `.env` em UTF-8 | F26 | Correção | Médio | Mínimo | — | E-06 |

### 3.2 P1 — próximo

| # | Trabalho | Códigos reunidos | Tipo | Impacto | Esforço | Depende de | Especificação |
|---|---|---|---|---|---|---|---|
| 4 | Tratador global de erros, `servidor.log` e logs de atualização no relatório | F27, E6, F3 | Correção | Alto | Baixo | — | E-07 |
| 5 | Restaurar backup sem fila nem desligar | F28, F4, E3 | Correção | Médio | Mínimo | — | E-08 |
| 6 | Corte rápido com som desde o início e conferência sem alarme falso | F19, C4 | Correção | Alto | Baixo | — | E-03 |
| 7 | Renomear MKV, legenda e capítulos juntos, e desfazer se o banco falhar | F20, Bug 9 (ajuste do C5) | Correção | Médio | Baixo | — | E-04 |
| 8 | Lotes de normalização e de cortes pausam com jogo ou gravação | F22, D4 | Correção | Médio | Baixo | — | E-09 |
| 9 | Ligar a sugestão do B2 ao botão do C1 | B2, C1 | Feature pequena | Médio | Baixo | Seu OK (item D-6) | Pendência de 10/12 |
| 10 | **A1** — conjunto de referência e medição de qualidade | A1 | Feature | Alto | Médio | Trechos corrigidos (D-5) | Escopo detalhado, seção A1 |
| 11 | Testes automáticos dos caminhos dos achados | T-01 a T-10, Qualidade 4 | Qualidade | Médio | Médio | Pode ir junto de cada E-xx | Doc. 10, seção 6.2 |
| 12 | Fixar o trio de GPU e separar o SpeechBrain do Whisper | #127 | Correção | Alto | Médio | Suas versões (D-4) | Issue #127 |

### 3.3 P2 — depois

| # | Trabalho | Códigos reunidos | Tipo | Impacto | Esforço | Depende de | Especificação |
|---|---|---|---|---|---|---|---|
| 13 | Tempo limite no FFmpeg e FFprobe | F21 | Correção | Médio | Médio | — | E-05 |
| 14 | Ponta a ponta com MKV sintético e job Windows na CI | F5, T-11, T-12, "sem runner Windows" | Qualidade | Alto | Médio | — | F5 + doc. 10 |
| 15 | **Modo Simples** em 3 PRs (unificar abas, tela de 3 cartões, botão "Modo avançado") | E9 | Feature | Alto | Médio | — | Doc. 06, seção 4 |
| 16 | Limite de tokens: enxugar ou dividir; análise em duas etapas | #128 parte 2, B1 | Feature | Alto | Médio | Sua decisão (D-3) | Escopo B1 |
| 17 | Voz mais confiável: faixa de "não sei" e filtro de risadas | A4, A3 (A2 como verificação) | Feature | Alto | Médio | A1 | Escopo A3, A4 |
| 18 | Retomada automática depois de queda, com workers presos a um Job Object | F2, E-19, risco 4 | Feature | Alto | Médio | E-19 antes | Escopo F2 + E-19 |
| 19 | Argumentos do worker na forma `--opcao=valor` | F9 | Correção | Baixo | Mínimo | — | E-10 |
| 20 | Prévia de áudio com chave em milissegundos | C6 | Correção | Baixo | Mínimo | — | E-11 |
| 21 | `#` e apóstrofo preservados no editor do `.env` | Bug 8 (ajuste do D2) | Correção | Baixo | Mínimo | — | E-16 |
| 22 | Tempos não finitos e segmento nulo | F23, F24 | Correção | Baixo | Mínimo | — | E-17 |
| 23 | `pillow <14` | F16 | Dependência | Médio | Mínimo | — | E-15 |
| 24 | Nomes reservados do Windows e caminho longo | #132 item 2 | Correção | Baixo | Baixo | — | E-20 |
| 25 | "Suspender" sem hibernar | #132 item 3 | Correção | Baixo | Mínimo | — | Issue #132 |
| 26 | Ollama local conta como uso da placa (`GPU_MODES` passa a incluir `ai_only` quando o motor for o Ollama local) | Risco 11 (D2/B11) | Correção | Baixo | Mínimo | — | Doc. 02, item 3.11 |
| 27 | Checkpoint ciente da configuração e limpeza de temporários e logs | F12, F29 | Correção | Médio | Baixo | — | E-12 |
| 28 | Endurecimento do painel (anti-clickjacking, sessão por login, logout por POST) | F14 | Segurança | Médio | Baixo | — | E-14 |
| 29 | `pip-audit` na CI e Dependabot | Qualidade 14 | Qualidade | Médio | Baixo | — | Doc. 06, seção 4 |
| 30 | Release com testes antes, `.sha256` obrigatório no atualizador, hashes de `get-pip.py` e `7zr.exe`, FFmpeg com versão fixa | F7 (resto), #24 (complemento) | Segurança | Médio | Baixo | — | Doc. 03, seções 2 e 4 |
| 31 | Arestas do atualizador e do assistente (ver seção 5) | Observações do doc. 08 | Correção | Baixo | Baixo | — | Seção 5 |
| 32 | Teste de qualidade de modelo (`large-v3` x `turbo`) e fechar a #62 | D6, #62 | Feature | Médio | Baixo | A1 | `plano-teste-modelos-transcricao.md` |
| 33 | Inferência em lotes do faster-whisper | D1, #12 | Desempenho | Alto | Médio | A1 | Escopo D1 |
| 34 | Levar o changelog da v1.1 ao `CHANGELOG.md` | Doc. 03, seção 7 | Documentação | Baixo | Mínimo | — | `entregas/changelog-v1.1.md` do projeto original |

### 3.4 P3 — quando houver demanda

| # | Trabalho | Códigos reunidos | Tipo | Impacto | Esforço | Depende de |
|---|---|---|---|---|---|---|
| 35 | Persistência segura (dois PRs) e depois `PRAGMA user_version` | F13 | Correção | Médio | Médio | — |
| 36 | Atualização por git com desfazer | F15 | Correção | Médio | Médio | Decisão sobre tags (D-9) |
| 37 | Chaves de API protegidas pelo Windows | F6 | Segurança | Médio | Médio | — |
| 38 | Busca em toda a biblioteca | E7 | Feature | Médio | Médio | — |
| 39 | Cadastro guiado de um novo amigo | A7 | Feature | Médio | Médio | — |
| 40 | Pular blocos inteiros sem fala | D3 (resto) | Desempenho | Médio | Baixo | A1 |
| 41 | Ícone na bandeja do sistema | E10 | Feature | Médio | Médio | — |
| 42 | Pasta monitorada | E11 | Feature | Médio | Médio | Decisão de subpastas (D-2) |
| 43 | Unificar os oito `api()` do frontend e lint de JavaScript | Doc. 12, Qualidade 9 | Qualidade | Baixo | Baixo | E-07 |
| 44 | Cache-busting automático | Qualidade 15 | Qualidade | Baixo | Baixo | — |
| 45 | Snapshot de capítulos, descrição e SRT; avaliação pequena das IAs; pré-commit; código morto; mutação; esvaziar exceções do mypy | Qualidade 6, 7, 10 a 13 | Qualidade | Médio | Médio, contínuo | — |
| 46 | Dividir `voice_bank_clustering.py` (função de ~650 linhas) | Pendência de 10/12 | Qualidade | Baixo | Médio | — |
| 47 | Miniatura com o texto aplicado | Extensão do B6 | Feature | Médio | Médio | Sua decisão |
| 48 | Diarização com sobreposição (pyannote) | A8, #5 | Feature | Médio | Alto | Só se o A1 mostrar necessidade; exige conta no Hugging Face, o que fere "sem configuração manual" |
| 49 | Calibrações (B3 pesos, C4 tolerâncias, B6 limiares, B8 cena, D5 em 4K) | B3, C4, B6, B8, D5 | Ajuste | Médio | Baixo cada | A1 e gravações reais |

### 3.5 Acréscimos da revisão de UX e documentação (documento 12)

Estes itens vieram da Frente 5, depois que a numeração acima já estava fechada. A coluna **Prioridade** diz onde cada um entra na fila.

| # | Trabalho | Códigos reunidos | Tipo | Impacto | Esforço | Prioridade | Especificação |
|---|---|---|---|---|---|---|---|
| 50 | Salvar configurações sem susto: avisar antes se há trabalho rodando e, se o reinício for recusado, mostrar "Configurações salvas" com botão "Reiniciar agora" | U-05, U-06 | Correção de UX | Alto | Baixo | **P0, no mesmo PR do item 1** (E-01) | Doc. 12, seção 3.1 |
| 51 | Erros 500 das rotas em linguagem simples (função única com a tabela do E6) e mensagens sem "o que fazer" reescritas | U-01, U-02, U-03 | Correção de UX | Alto | Baixo | P1, depois do item 4 (E-07) | Doc. 12, seção 2 |
| 52 | Guia dos amigos atualizado e README em duas camadas, junto com o changelog da 1.1 | U-12, U-13, U-14, item 34 | Documentação | Alto | Baixo | P1 | Doc. 12, seções 4 e 5 |
| 53 | Lote de cortes lembrado depois de reiniciar ("5 de 8 prontos; refazer os que faltaram") | U-07 | Feature | Médio | Médio | P3, depois do item 1 | Doc. 12, seção 3.2 |

### 3.6 Fora do backlog por decisão registrada

1. **Envio ao YouTube pela API:** descartado (25/11).
2. **C2** (Shorts 9:16) e **B5** (monetização): descartados (25/11).
3. **E1** (assinatura do instalador): adiado (26/11).

## 4. O que espera por você

Estes itens não andam sem uma decisão, um dado ou uma ação sua. Estão em ordem de quanto destravam.

| Código | O que é | Destrava |
|---|---|---|
| **D-1** | **#132 item 1:** a reanálise (`ai_only`) deve **manter** ou **sobrescrever** o título e os nomes já confirmados? | Fecha a #132 junto com D-2 |
| **D-2** | **#132 item 4:** as subpastas da pasta do OBS devem aparecer na biblioteca? | #132 e E11 (pasta monitorada) |
| **D-3** | **#128:** enxugar a transcrição ou dividir em partes? | Item 16 (B1) |
| **D-4** | **#127:** mandar a linha "Bibliotecas de GPU" de "Relatar um problema" (ou o `pip list` do `runtime\python.exe`) | Item 12 |
| **D-5** | Entregar 3 a 5 trechos de 2 minutos corrigidos à mão | A1 e, por ele, os itens 17, 32, 33, 40 e 49 |
| **D-6** | OK para o PR pequeno que liga o B2 ao C1 (o outro PR pequeno, das chaves B3/B4 no editor, já entrou pelo #143) | Item 9 |
| **D-7** | Revisar o **PR #144** (lista de mudanças no painel de atualização), aberto desde 10/12 | — |
| **D-8** | Revisar os textos do tour (`app/static/tour.js`) | — |
| **D-9** | A atualização por git deve seguir **tags de versão** em vez da `main`? (afeta só quem usa a cópia git) | Item 36 |
| **D-10** | Rodar as sessões de teste no Windows do documento 10 (A e B primeiro) | Confirma F21, F22, F26 e a hipótese do risco 4 |
| **D-11** | Fechar as issues **#14** (divisão de arquivos já feita) e **#62** (depois do D6) | Organização |
| **D-12** | Trocar o nome do motor de "copiar o prompt e colar a resposta", que hoje usa o **nome comercial de um serviço de IA de terceiros**, por um nome neutro como **"IA pelo navegador (copiar e colar)"**? | U-04 (doc. 12) |

**Já resolvido desde a lista de 10/12:** a "nova release" foi publicada (v1.1, em 10/12, igual à `main` atual e já com o `.sha256`), e as chaves B3/B4 entraram no editor do `.env` pelo #143.

## 5. Arestas menores encontradas nesta rodada

Observações do documento 08 que não justificam um achado próprio. Podem entrar num único PR pequeno (item 31) ou ficar como estão.

1. **Erro de verificação fica em cache por 10 minutos:** `check_for_updates` guarda também a falha (por exemplo, sem internet); o botão "Verificar agora" usa `force=True` e já contorna. Sugestão: guardar só o sucesso.
2. **Download do instalador sempre com o mesmo nome em `%TEMP%`:** se o instalador anterior ainda estiver aberto, a nova tentativa pode falhar com `WinError 32`. Sugestão: nome com a versão (`BanidoStudio-Setup-v1.2.exe`). Teste W-02.
3. **UAC recusado na atualização:** o servidor já está saindo e o painel não volta. Sugestão: só agendar a saída depois que o instalador confirmar que começou (processo vivo após 5 s), ou instruir o instalador a reabrir o programa ao ser cancelado. Teste W-02.
4. **Assistente cria a pasta digitada errada sem perguntar:** `first_run.validate_folder` faz `mkdir` em qualquer caminho válido. Sugestão: se a pasta não existir, devolver um aviso "A pasta X será criada" e criar só ao salvar.
5. **Lista de erros 422 vira "[object Object]":** quando o FastAPI devolve uma lista de erros de validação, os `api()` mostram o objeto. Raro, porque a tela valida antes; resolvido de vez pelo item 43.

## 6. Como manter este backlog vivo

1. Ao mesclar um PR, mudar o item para **Concluído** e citar o número do PR, como já é feito no roteiro do projeto original.
2. Ao decidir um item da seção 4, registrar a decisão e a data nesta tabela e no roteiro.
3. Quando o roteiro do projeto original for atualizado, este documento pode ser **incorporado a ele** e deixar de existir como peça separada; a numeração E-xx, T-xx e W-xx continua válida como referência.
