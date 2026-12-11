---
titulo: Diagnóstico técnico e plano de melhorias do Banido Studio AI
versao: 1.0
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (157 commits, release v1.1)
situacao: documento de análise; nada aqui foi aplicado à main
---

# Diagnóstico técnico e plano de melhorias — v1.0

## 1. Objetivo

Registrar, de forma versionada, uma análise completa do repositório **banido-studio-ai**: arquitetura, **bugs** com arquivo e linha, **riscos**, **dívidas técnicas**, **segurança**, **dependências**, **roteiro de features** priorizado com estimativas e **propostas de implementação** com protótipos testados.

**Importante:** esta pasta é apenas documentação. Nenhuma alteração foi aplicada ao código da `main`, nenhum merge foi feito e nenhum pull request foi aberto. Os protótipos ficam em arquivo `.patch` separado, para avaliação.

## 2. Índice

1. **[01-arquitetura-e-fluxo-v1.0.md](01-arquitetura-e-fluxo-v1.0.md)** — mapa de componentes, fluxo de processamento e pontos de concorrência.
2. **[02-bugs-e-riscos-v1.0.md](02-bugs-e-riscos-v1.0.md)** — 12 achados com severidade, local no código e como reproduzir.
3. **[03-dividas-tecnicas-seguranca-dependencias-v1.0.md](03-dividas-tecnicas-seguranca-dependencias-v1.0.md)** — segurança do painel, atualizador, cadeia de suprimentos, banco de dados, CI e frontend.
4. **[04-roadmap-de-features-v1.0.md](04-roadmap-de-features-v1.0.md)** — roteiro P0, P1 e P2 com esforço estimado.
5. **[05-propostas-de-implementacao-v1.0.md](05-propostas-de-implementacao-v1.0.md)** — desenho técnico dos itens principais.
6. **[prototipos/propostas-correcoes-v1.0.patch](prototipos/propostas-correcoes-v1.0.patch)** — 6 correções prototipadas com testes.

## 3. Método e verificações executadas

1. **Leitura integral** do código em `app/`, `app/routers/`, `app/transcription/`, `app/ai/`, `app/static/`, instalador (`installer/`, `Instalar.ps1`) e workflows de CI.
2. **Ferramentas estáticas:** `ruff check app tests` → sem apontamentos; `mypy app` → sem erros em 81 arquivos (configuração permissiva).
3. **Testes:** `pytest` → **398 aprovados**; cobertura total **62%** (piso do CI: 55%).
4. **Auditoria de dependências leves:** `pip-audit` → **42 vulnerabilidades conhecidas, todas no `pillow 12.3.0`**, corrigidas no `pillow 13.0.0`, que a faixa atual `<13.0.0` impede. Dependências pesadas (torch, ctranslate2) não foram auditadas neste ambiente.
5. **Reproduções:** os bugs marcados como "reproduzido" no documento 02 foram executados em ambiente Linux com o código real.
6. **Protótipos:** aplicados apenas em cópia de trabalho isolada; com eles, a suíte passa com **403 testes aprovados**, `ruff` e `mypy` limpos.

## 4. Resumo executivo

1. **Estado geral bom:** código organizado em rotas, testes numerosos, CI com lint, tipos e cobertura, histórico recente de auditorias (#130, #132).
2. **Riscos mais relevantes:**
   1. **Cortes em lote fora do controle de "ocupado"** — renomear, normalizar ou reprocessar o mesmo MKV durante a exportação pode gerar cortes corrompidos ou falha de acesso no Windows.
   2. **Fila ignora atualização em andamento** — a fila pode iniciar processamento durante `git merge`/`pip install` ou antes do reinício do instalador.
   3. **Worker recusa jogo/contexto que começa com hífen** — erro de linha de comando registrado como "queda".
   4. **`pillow` travado abaixo da versão corrigida** e **torch limitado a `cu121`** (máximo 2.5.1), com vulnerabilidade conhecida em `torch.load` e provável falta de suporte às GPUs mais novas.
   5. **Atualizações sem assinatura** e com verificação de hash opcional.
   6. **Painel sem proteção contra clickjacking** e sessão de rede com valor fixo por processo.
3. **Oportunidades de produto** para quem não é técnico: **Modo Simples** em 3 passos, inicialização pela bandeja do sistema, atualização automática com notas em linguagem simples, pasta monitorada com fila automática, envio direto ao YouTube como rascunho privado e cortes verticais para Shorts.

## 5. Histórico de versões

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.0 | 2026-12-11 | Matheus Alves de Souza | Primeira versão do diagnóstico |
