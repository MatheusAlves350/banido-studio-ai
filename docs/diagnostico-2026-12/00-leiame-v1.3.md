---
titulo: Diagnóstico técnico e plano de melhorias do Banido Studio AI
versao: 1.3
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (release v1.1)
fontes-adicionais: roadmap A-F (propostas/melhorias-alem-das-issues.md), auditoria de 09/12/2026, plano de qualidade de código, changelog v1.1 e issues abertas do projeto Banido Studio
situacao: documento de análise; nada aqui foi aplicado à main
---

# Diagnóstico técnico e plano de melhorias — v1.3

## 1. Objetivo

Registrar, de forma versionada, a análise do repositório **banido-studio-ai**. A v1.3 transforma os achados das rodadas anteriores em **trabalho pronto para executar**: especificações de correção com testes de aceite, um plano de testes no Windows, um **backlog único priorizado** e uma revisão do que o usuário leigo vê (telas, mensagens e guias).

**Importante:** esta pasta é apenas documentação. Nenhuma alteração foi aplicada ao código da `main`, nenhum merge foi feito, nenhum PR foi aberto e nenhuma issue foi criada ou fechada. As versões v1.0, v1.1 e v1.2 continuam na pasta, sem alterações, para comparação.

**Por onde começar:** o **documento 11** (backlog) é a porta de entrada. Cada linha aponta para a especificação correspondente nos documentos 09, 10 ou 12.

## 2. O que mudou da v1.2 para a v1.3

1. **Documento 08 — terceira rodada de bugs**, agora nas partes que ainda não tinham sido exercitadas: atualizador, configuração, instalador, painel, logs, exceções e backup. **Cinco achados novos (F25 a F29)**, nove situações reproduzidas pelo roteiro `prototipos/reproducao-terceira-rodada-v1.3.py`:
   1. **F25 (média-alta):** reiniciar, atualizar ou desligar o PC sem olhar cortes nem a atualização em andamento.
   2. **F26:** o instalador corrompe no `.env` uma pasta de dados com acento.
   3. **F27:** erro inesperado no servidor vira "SyntaxError" ou "Erro 500" na tela e não fica em log.
   4. **F28:** restaurar um backup ressuscita a fila antiga e o "desligar ao terminar".
   5. **F29 (baixa):** logs que crescem sem limite.
2. **Documento 09 — especificações de correção E-01 a E-20**: para cada correção, causa, arquivos e funções, desenho da mudança, testes de aceite automáticos e no Windows, riscos e tamanho do PR.
3. **Documento 10 — plano de testes no Windows (W-01 a W-16)** em quatro sessões curtas, com tabela de resultado para preencher, e **lacunas de cobertura (T-01 a T-12)**, incluindo um job Windows na CI, que não tem custo enquanto o repositório for público.
4. **Documento 11 — backlog único**: **53 itens** que juntam o roteiro A-F, as issues abertas e todos os achados F, E e C, sem duplicatas, classificados de P0 a P3 por impacto e esforço, mais **12 decisões (D-1 a D-12)** que dependem do Matheus.
5. **Documento 12 — revisão de UX, documentação e mensagens de erro (U-01 a U-14)**: erros 500 das rotas ainda em linguagem técnica, o ajuste de tela que precisa acompanhar o E-01, o guia de instalação dos amigos desatualizado e um README em duas camadas.
6. Os documentos 01 a 07 continuam valendo sem alteração.

### 2.1 Versões anteriores

O que mudou da v1.0 para a v1.1 e da v1.1 para a v1.2 está descrito em **[00-leiame-v1.2.md](00-leiame-v1.2.md)**.

## 3. Índice da v1.3

1. **[01-arquitetura-e-fluxo-v1.1.md](01-arquitetura-e-fluxo-v1.1.md)** — mapa de componentes, fluxo e pontos de concorrência.
2. **[02-bugs-e-riscos-v1.1.md](02-bugs-e-riscos-v1.1.md)** — 12 achados com severidade, local no código, situação e código do roadmap.
3. **[03-dividas-tecnicas-seguranca-dependencias-v1.1.md](03-dividas-tecnicas-seguranca-dependencias-v1.1.md)** — segurança, atualizador, dependências, CI e frontend.
4. **[04-roadmap-de-features-v1.1.md](04-roadmap-de-features-v1.1.md)** — roteiro P0, P1 e P2 alinhado às decisões.
5. **[05-propostas-de-implementacao-v1.1.md](05-propostas-de-implementacao-v1.1.md)** — desenho técnico, dividido em PRs pequenos.
6. **[06-cruzamento-com-roadmap-existente-v1.1.md](06-cruzamento-com-roadmap-existente-v1.1.md)** — matriz de cruzamento e pendências do roadmap.
7. **[07-segunda-rodada-bugs-e-testes-v1.2.md](07-segunda-rodada-bugs-e-testes-v1.2.md)** — achados F17 a F24 com vídeos sintéticos.
8. **[08-terceira-rodada-bugs-v1.3.md](08-terceira-rodada-bugs-v1.3.md)** — achados F25 a F29: atualizador, configuração, painel, logs e backup.
9. **[09-especificacoes-de-correcao-v1.3.md](09-especificacoes-de-correcao-v1.3.md)** — especificações E-01 a E-20 com testes de aceite.
10. **[10-plano-de-testes-windows-e-cobertura-v1.3.md](10-plano-de-testes-windows-e-cobertura-v1.3.md)** — roteiro W-01 a W-16 e lacunas T-01 a T-12.
11. **[11-backlog-unico-priorizado-v1.3.md](11-backlog-unico-priorizado-v1.3.md)** — backlog único de 53 itens e decisões D-1 a D-12.
12. **[12-revisao-ux-documentacao-e-mensagens-v1.3.md](12-revisao-ux-documentacao-e-mensagens-v1.3.md)** — mensagens de erro, fluxos de tela, README e guia dos amigos.
13. **[prototipos/reproducao-terceira-rodada-v1.3.py](prototipos/reproducao-terceira-rodada-v1.3.py)** — roteiro que reproduz F25 a F28 sem alterar o aplicativo.
14. **[prototipos/reproducao-segunda-rodada-v1.2.py](prototipos/reproducao-segunda-rodada-v1.2.py)** e **[prototipos/propostas-correcoes-v1.0.patch](prototipos/propostas-correcoes-v1.0.patch)** — material das versões anteriores, inalterado e não aplicado.

## 4. Os três primeiros passos sugeridos

1. **Item 1 do backlog (E-01, com o item 50):** uma única regra de "programa ocupado" para reiniciar, atualizar e desligar, e a tela de configurações avisando antes. Fecha F10, F11 e F25, os achados com maior chance de estragar o trabalho de um amigo.
2. **Item 4 (E-07):** tratador global de erros e `servidor.log`. Sem ele, qualquer problema novo chega como "Erro 500" e sem rastro no relatório.
3. **Decisão D-10:** rodar as sessões A e B do documento 10 num Windows real. Elas confirmam F21, F22 e F26, que aqui só puderam ser emulados.

## 5. Método e verificações

1. **v1.0 a v1.2:** ver o leia-me da v1.2.
2. **v1.3:** execução do servidor com o `TestClient` do FastAPI numa pasta de dados temporária, com dublês apenas para reiniciar, desligar e iniciar worker; emulação da leitura de arquivo do PowerShell 5.1; inventário das 93 mensagens de erro das rotas; leitura completa do roadmap A-F do projeto original. Os **398 testes** continuam passando e a cobertura segue em **62%**.

## 6. Histórico de versões

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.0 | 2026-12-11 | Matheus Alves de Souza | Primeira versão do diagnóstico, feita só a partir do código |
| 1.1 | 2026-12-11 | Matheus Alves de Souza | Reconciliação com o roadmap A-F, a auditoria de 09/12, o plano de qualidade e o changelog v1.1 |
| 1.2 | 2026-12-11 | Matheus Alves de Souza | Segunda rodada de bugs com execução real: achados F17 a F24 |
| 1.3 | 2026-12-12 | Matheus Alves de Souza | Terceira rodada (F25 a F29), especificações E-01 a E-20, plano de testes no Windows, backlog único de 53 itens e revisão de UX e documentação |
