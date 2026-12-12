---
titulo: Diagnóstico técnico e plano de melhorias do Banido Studio AI
versao: 1.4
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (release v1.1)
fontes-adicionais: roadmap A-F (propostas/melhorias-alem-das-issues.md), auditoria de 09/12/2026, plano de qualidade de código, changelog v1.1 e issues abertas do projeto Banido Studio
situacao: documento de análise; nada aqui foi aplicado à main
---

# Diagnóstico técnico e plano de melhorias — v1.4

## 1. Objetivo

Registrar, de forma versionada, a análise do repositório **banido-studio-ai**. A v1.4 transforma o backlog da v1.3 em **material pronto para publicar**: textos de issues, uma nova versão proposta do roteiro vivo, um guia de contribuição com lista de checagem de revisão e rascunhos completos do README e do guia dos amigos.

**Importante:** esta pasta é apenas documentação. Nenhuma alteração foi aplicada ao código da `main`, nenhum merge foi feito, nenhum PR foi aberto e **nenhuma issue foi criada, editada ou fechada no GitHub**. O roteiro vivo do projeto original, o `README.md` e o `docs/INSTALACAO_AMIGOS.md` continuam como estavam. As versões v1.0 a v1.3 continuam na pasta, sem alterações.

**Por onde começar:** o **documento 11** (backlog) segue como porta de entrada. Para abrir as issues, use o **documento 13**; para atualizar o roteiro, o **documento 14**.

## 2. O que mudou da v1.3 para a v1.4

1. **Documento 13 — textos prontos de issues (I-01 a I-28)** para todos os achados sem issue aberta (F9 a F29, E9 a E11, C6, Qualidade 14 e 15 e os riscos e bugs sem número). Cada texto traz título, resumo, como reproduzir, efeito, critério de aceite e a especificação E-xx correspondente. Há também um agrupamento alternativo de **23 issues, uma por PR**, que é o recomendado, e a lista do que ficou de fora por já ter issue (#132, #128, #127) ou estar no roteiro.
2. **Documento 14 — proposta de nova versão do roteiro vivo**: **30 códigos novos** encaixados nas áreas A-F (o roteiro passa de 46 para 76 itens), atualização de situação dos itens já entregues na v1.1, tabela de nove duplicatas, pendências de 12/12 (incluindo a divergência da #14, que continua aberta) e ajustes de texto. O arquivo original não foi alterado.
3. **Documento 15 — proposta de `CONTRIBUTING.md`**: princípios do projeto, ambiente, comandos da CI e **sete regras** tiradas dos padrões de erro das três rodadas (travas de "ocupado", arquivos, FFmpeg e processos, codificação, erros e logs, estado guardado e dados de fora), além de convenções de commit, ramo e título de PR em linguagem simples.
4. **Documento 16 — lista de checagem de revisão** em nove blocos, com três verificações automatizáveis novas (erro 500 sem `str(e)`, `res.json()` sem proteção e faixas de dependência divergentes entre os dois arquivos de requisitos) e um modelo de PR para `.github/pull_request_template.md`.
5. **Documento 17 — rascunho completo do README em duas camadas** ("Para quem vai usar" e "Para quem desenvolve"), com as novidades da v1.1, a tabela de variáveis indicando o que a tela edita e os mesmos comandos da CI.
6. **Documento 18 — rascunho completo do guia dos amigos**: pastas pela tela de Configurações, atualização pelo botão Versão, chave do Gemini grátis, conferência do OBS, problemas comuns depois de instalar, como pedir ajuda (com o que vai e o que não vai no relatório) e link para desinstalar.
7. Os documentos 01 a 12 continuam valendo, com as correções da seção 3.

### 2.1 Versões anteriores

O que mudou até a v1.3 está descrito em **[00-leiame-v1.3.md](00-leiame-v1.3.md)** e, antes disso, em **[00-leiame-v1.2.md](00-leiame-v1.2.md)**.

## 3. Errata dos documentos da v1.3

Os documentos da v1.3 não foram editados. As correções abaixo valem sobre eles:

| Documento | Onde | Texto da v1.3 | Correção |
|---|---|---|---|
| 11 | Item 43 | "Unificar os **oito** `api()` do frontend" | São **sete** funções `api()` duplicadas, mais o invólucro de `fetch` em `app/static/js/api.js`. O documento 12 já traz a contagem certa. |
| 09 | E-07, "Fora do escopo" | "unificar os **oito** `api()` duplicados" | Mesma correção: **sete** mais o invólucro. |
| 09 | E-15, "Mudança" | Altera só `requirements.txt`, linha 19 | Alterar **também** `requirements-dev.txt`, linha 15, que tem a mesma faixa `pillow>=10.2.0,<13.0.0`. A CI instala o `requirements-dev.txt`; trocar só um arquivo faz a CI testar uma versão e o usuário instalar outra. O documento 13 (I-09) e o documento 16 (seção 5) já trazem a correção. |

## 4. Índice da v1.4

1. **[01-arquitetura-e-fluxo-v1.1.md](01-arquitetura-e-fluxo-v1.1.md)** — mapa de componentes, fluxo e pontos de concorrência.
2. **[02-bugs-e-riscos-v1.1.md](02-bugs-e-riscos-v1.1.md)** — 12 achados com severidade, local no código, situação e código do roadmap.
3. **[03-dividas-tecnicas-seguranca-dependencias-v1.1.md](03-dividas-tecnicas-seguranca-dependencias-v1.1.md)** — segurança, atualizador, dependências, CI e frontend.
4. **[04-roadmap-de-features-v1.1.md](04-roadmap-de-features-v1.1.md)** — roteiro P0, P1 e P2 alinhado às decisões.
5. **[05-propostas-de-implementacao-v1.1.md](05-propostas-de-implementacao-v1.1.md)** — desenho técnico, dividido em PRs pequenos.
6. **[06-cruzamento-com-roadmap-existente-v1.1.md](06-cruzamento-com-roadmap-existente-v1.1.md)** — matriz de cruzamento e pendências do roadmap.
7. **[07-segunda-rodada-bugs-e-testes-v1.2.md](07-segunda-rodada-bugs-e-testes-v1.2.md)** — achados F17 a F24 com vídeos sintéticos.
8. **[08-terceira-rodada-bugs-v1.3.md](08-terceira-rodada-bugs-v1.3.md)** — achados F25 a F29.
9. **[09-especificacoes-de-correcao-v1.3.md](09-especificacoes-de-correcao-v1.3.md)** — especificações E-01 a E-20 (ver errata).
10. **[10-plano-de-testes-windows-e-cobertura-v1.3.md](10-plano-de-testes-windows-e-cobertura-v1.3.md)** — roteiro W-01 a W-16 e lacunas T-01 a T-12.
11. **[11-backlog-unico-priorizado-v1.3.md](11-backlog-unico-priorizado-v1.3.md)** — backlog único de 53 itens e decisões D-1 a D-12 (ver errata).
12. **[12-revisao-ux-documentacao-e-mensagens-v1.3.md](12-revisao-ux-documentacao-e-mensagens-v1.3.md)** — mensagens de erro, fluxos de tela, README e guia dos amigos.
13. **[13-textos-de-issues-v1.4.md](13-textos-de-issues-v1.4.md)** — textos prontos I-01 a I-28.
14. **[14-proposta-roteiro-vivo-v1.4.md](14-proposta-roteiro-vivo-v1.4.md)** — nova versão proposta do roteiro A-F.
15. **[15-guia-de-contribuicao-proposta-v1.4.md](15-guia-de-contribuicao-proposta-v1.4.md)** — proposta de `CONTRIBUTING.md`.
16. **[16-lista-de-checagem-de-revisao-v1.4.md](16-lista-de-checagem-de-revisao-v1.4.md)** — checagem de revisão e modelo de PR.
17. **[17-rascunho-readme-v1.4.md](17-rascunho-readme-v1.4.md)** — README em duas camadas.
18. **[18-rascunho-guia-dos-amigos-v1.4.md](18-rascunho-guia-dos-amigos-v1.4.md)** — guia de instalação dos amigos atualizado.
19. **[prototipos/](prototipos/)** — roteiros de reprodução das rodadas v1.2 e v1.3 e o patch da v1.0, inalterados e não aplicados.

## 5. Próximos passos sugeridos

1. **Decidir como abrir as issues:** uma por achado (28) ou uma por PR (23, recomendado). Depois, publicar os textos do documento 13 com os rótulos sugeridos em cada um.
2. **Publicar o guia dos amigos (documento 18)** antes de qualquer correção de código: é só texto, prioridade P1, e evita que eles editem o `.env` à mão.
3. **Manter os três primeiros passos da v1.3:** item 1 do backlog (E-01 com o ajuste de tela do item 50), item 4 (E-07) e a decisão D-10 (sessões A e B do plano de testes num Windows real).
4. **Decisões novas desta rodada**, além de D-1 a D-12: canal fixo para os amigos mandarem o relatório de problema (citado nos documentos 17 e 18) e adoção ou não do `CONTRIBUTING.md` e do modelo de PR (documentos 15 e 16).

## 6. Método e verificações

1. **Até a v1.3:** ver os leia-me anteriores.
2. **v1.4:** leitura completa do roteiro vivo do projeto original; conferência de cada nome de botão e tela citado nos rascunhos contra o código da v1.1 (`setup.js`, `env-settings.js`, `obs.js`, `updater.js`, `diagnostics.js`, `index.html`, `videos.js`); conteúdo do relatório de problema conferido em `problem_report.py`; comandos e limites da CI conferidos em `.github/workflows/ci.yml` e no piso de cobertura de 55%; novidades da v1.1 tiradas de `git log v1.0..v1.1` (37 commits); faixas de dependência conferidas nos dois arquivos de requisitos. Nenhum código foi executado contra o aplicativo nesta rodada; os **398 testes** e a cobertura de **62%** são os da v1.3, sobre a mesma base.

## 7. Histórico de versões

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.0 | 2026-12-11 | Matheus Alves de Souza | Primeira versão do diagnóstico, feita só a partir do código |
| 1.1 | 2026-12-11 | Matheus Alves de Souza | Reconciliação com o roadmap A-F, a auditoria de 09/12, o plano de qualidade e o changelog v1.1 |
| 1.2 | 2026-12-11 | Matheus Alves de Souza | Segunda rodada de bugs com execução real: achados F17 a F24 |
| 1.3 | 2026-12-12 | Matheus Alves de Souza | Terceira rodada (F25 a F29), especificações E-01 a E-20, plano de testes no Windows, backlog único de 53 itens e revisão de UX e documentação |
| 1.4 | 2026-12-12 | Matheus Alves de Souza | Textos de issues I-01 a I-28, proposta do roteiro vivo, guia de contribuição, lista de checagem de revisão, rascunhos do README e do guia dos amigos e errata da v1.3 |
