---
titulo: Diagnóstico técnico e plano de melhorias do Banido Studio AI
versao: 1.2
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (157 commits, release v1.1)
fontes-adicionais-v1.1: roadmap A-F, auditoria de 09/12/2026, plano de qualidade de código e changelog v1.1 do projeto Banido Studio
situacao: documento de análise; nada aqui foi aplicado à main
---

# Diagnóstico técnico e plano de melhorias — v1.2

## 1. Objetivo

Registrar, de forma versionada, a análise do repositório **banido-studio-ai** e **reconciliá-la com o que já foi decidido e planejado** no projeto: roadmap das frentes **A a F**, auditoria de **09/12/2026**, plano de qualidade de código e changelog da **v1.1**.

**Importante:** esta pasta é apenas documentação. Nenhuma alteração foi aplicada ao código da `main`, nenhum merge foi feito, nenhum PR foi aberto e nenhuma issue foi criada. As versões v1.0 e v1.1 continuam na pasta, sem alterações, para comparação.

## 2. O que mudou da v1.1 para a v1.2

1. **Novo documento 07** — segunda rodada de caça a bugs **executando** o código: fuzzing com Hypothesis nas funções puras, vídeos sintéticos de 6 faixas gerados com FFmpeg, cortes reais em situações difíceis (corrida, disco cheio, nomes com acento e emoji), varredura de chamadas sem tempo limite, cobertura por módulo e situação das issues abertas.
2. **Oito achados novos com código do roteiro (F17 a F24)**, seis deles **reproduzidos**: dois cortes com o mesmo título se sobrescrevem (F17), corte que falha deixa arquivo parcial (F18), corte rápido começa sem som e a conferência sempre sai amarela (F19), renomear pode parear o MKV com a legenda errada (F20), 15 chamadas a FFmpeg/FFprobe sem tempo limite (F21), normalização em lote sem pausa durante o jogo (F22), tempo `inf`/`nan` nos capítulos (F23) e segmento nulo (F24).
3. **Uma duplicata identificada:** nomes reservados do Windows já estão no item 2 da **#132**.
4. **Issues revistas:** a **#128** está parcialmente resolvida, a **#14** pode ser fechada, e **#127** e **#132** continuam valendo.
5. **Novo roteiro de reprodução** em `prototipos/reproducao-segunda-rodada-v1.2.py`, que não altera o aplicativo.
6. Os documentos 01 a 06 da v1.1 continuam valendo sem alteração.

### 2.1 O que mudou da v1.0 para a v1.1

1. **Novo documento 06** — matriz que cruza cada achado com o roadmap, as issues e os PRs, apontando **duplicatas**, **complementos** e **achados novos**, e lista **o que já está planejado e ainda falta**.
2. **Retirado por contrariar decisões registradas:** envio direto ao YouTube por API e cortes verticais para Shorts (**descartados pelo usuário**); assinatura de atualizações e de código (**adiada**, item E1).
3. **Retirado por já existir:** botão "Gerar relatório de problema" (F3).
4. **Achados novos ganharam códigos do roadmap:** C6, E9, E10, E11, F9 a F16, Qualidade 14 e 15.
5. **Correções de contexto:** a #24 já confere os downloads principais do instalador; o PR #133 já confere o SHA-256 quando o arquivo existe; o torch `cu128` perde prioridade porque os amigos usam PCs mais fracos.
6. **Documentos 01, 02, 03 e 05** ganharam as referências ao roadmap; o conteúdo técnico não mudou.

## 3. Índice da v1.2

1. **[01-arquitetura-e-fluxo-v1.1.md](01-arquitetura-e-fluxo-v1.1.md)** — mapa de componentes, fluxo e pontos de concorrência.
2. **[02-bugs-e-riscos-v1.1.md](02-bugs-e-riscos-v1.1.md)** — 12 achados com severidade, local no código, situação e código do roadmap.
3. **[03-dividas-tecnicas-seguranca-dependencias-v1.1.md](03-dividas-tecnicas-seguranca-dependencias-v1.1.md)** — segurança, atualizador, dependências, CI e frontend.
4. **[04-roadmap-de-features-v1.1.md](04-roadmap-de-features-v1.1.md)** — roteiro P0, P1 e P2 alinhado às decisões e encaixado na fila existente.
5. **[05-propostas-de-implementacao-v1.1.md](05-propostas-de-implementacao-v1.1.md)** — desenho técnico, dividido em PRs pequenos.
6. **[06-cruzamento-com-roadmap-existente-v1.1.md](06-cruzamento-com-roadmap-existente-v1.1.md)** — matriz de cruzamento e pendências do roadmap.
7. **[07-segunda-rodada-bugs-e-testes-v1.2.md](07-segunda-rodada-bugs-e-testes-v1.2.md)** — segunda rodada: achados F17 a F24, robustez confirmada, issues, cobertura e limites do teste.
8. **[prototipos/reproducao-segunda-rodada-v1.2.py](prototipos/reproducao-segunda-rodada-v1.2.py)** — roteiro que reproduz os achados da segunda rodada com vídeos sintéticos.
9. **[prototipos/propostas-correcoes-v1.0.patch](prototipos/propostas-correcoes-v1.0.patch)** — protótipo inalterado (F9, F10, F11, F14, F16 e C6), não aplicado.

## 4. Resumo do cruzamento

1. **Duplicatas** (já registradas, o diagnóstico só confirma): nomes reservados e subpastas (#132), chaves de API (F6), trio de GPU e vozes separadas (#127), teste ponta a ponta (F5), cobertura das partes pesadas (Qualidade 4), aviso de atualização (#144).
2. **Complementos** de itens existentes: cortes nas travas (#130), fila durante atualização (E3/#123), workers órfãos (F2), migrações (#131), `.sha256` obrigatório (#133/F7), hashes restantes do instalador (#24).
3. **Realmente novos:** argumentos com hífen, colisão da prévia, checkpoint ciente de glossário, persistência segura, endurecimento do painel, canal estável com desfazer, `pillow`, `pip-audit`, cache-busting, Modo Simples, bandeja do sistema e pasta monitorada.
4. **Retirados:** YouTube por API, Shorts, assinatura (decisões do usuário) e relatório de problema (já existe).

## 5. Método e verificações

1. Tudo da v1.0 continua válido: `ruff` e `mypy` limpos, **398 testes**, cobertura **62%**, `pip-audit` com **42 vulnerabilidades no pillow**, reproduções dos bugs 1 e 6.
2. **v1.1:** leitura dos documentos do projeto (roadmap, auditoria, plano de qualidade, changelog v1.1) e conferência das issues e PRs abertos no GitHub em 11/12/2026.
3. **v1.2:** fuzzing com Hypothesis, testes com MKV sintéticos e FFmpeg, partição de 400 KB para simular disco cheio, varredura da árvore sintática e cobertura por módulo com `pytest-cov`. Os 398 testes continuam passando.

## 6. Histórico de versões

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.0 | 2026-12-11 | Matheus Alves de Souza | Primeira versão do diagnóstico, feita só a partir do código |
| 1.1 | 2026-12-11 | Matheus Alves de Souza | Reconciliação com o roadmap A-F, a auditoria de 09/12, o plano de qualidade e o changelog v1.1; retirada de itens descartados; códigos novos no roadmap |
| 1.2 | 2026-12-11 | Matheus Alves de Souza | Segunda rodada de bugs com execução real: achados F17 a F24, revisão das issues abertas e cobertura por módulo |
