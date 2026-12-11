---
titulo: Roteiro de features e melhorias
versao: 1.0
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
---

# Roteiro de features e melhorias — v1.0

## 1. Critérios de prioridade

1. **P0 — corrigir agora:** risco de dado corrompido, falha de segurança ou dependência vulnerável.
2. **P1 — maior ganho para o usuário:** reduz passos, erros ou suporte para quem não é técnico.
3. **P2 — base de engenharia:** acelera e torna seguras as próximas entregas.

**Esforço** em dias de trabalho de uma pessoa: **P** ≤ 1 dia, **M** 2–4 dias, **G** 5–10 dias, **GG** > 10 dias.

## 2. P0 — Correções e segurança

| # | Item | Esforço | Referência |
|---|---|---|---|
| 1 | Cortes (lote e avulso) na checagem de "ocupado" | P | Bug 2; protótipo |
| 2 | Fila e cortes bloqueados durante atualização | P | Bug 3; protótipo |
| 3 | Argumentos do worker na forma `--opcao=valor` | P | Bug 1; protótipo |
| 4 | Cabeçalhos anti-clickjacking | P | Seg. 1.1; protótipo |
| 5 | `pillow <14` | P | Dep.; protótipo |
| 6 | Chave da prévia em milissegundos | P | Bug 5; protótipo |
| 7 | Sessão aleatória por login, logout só por POST | M | Seg. 1.2–1.3 |
| 8 | Trio GPU fixado + torch `cu128` | M | #127; Dep. |
| 9 | Desfazer atualização git em caso de falha no `pip` | M | Atualizador 2.3 |
| 10 | `sanitize_filename` completo para Windows | P | Bug 6; #132 |

## 3. P1 — Experiência para quem não é técnico

| # | Feature | Valor | Esforço |
|---|---|---|---|
| 1 | **Modo Simples (3 passos):** escolher gravação → "Processar" → revisar e exportar. Abas avançadas recolhidas | Reduz a curva de aprendizado; esconde 7 abas | G |
| 2 | **Unificar abas sobrepostas** ("Pacote de publicação" + "Descrição do YouTube") | Menos confusão | M |
| 3 | **Ícone na bandeja do sistema** (sem console aberto): abrir painel, ver progresso, sair | Evita fechar o console por engano (risco 4) | M |
| 4 | **Verificação automática de atualização** com aviso discreto e **notas em linguagem simples** (#144) | Usuário fica atualizado sem procurar | M |
| 5 | **Canal estável por tags** e assinatura das atualizações | Segurança e previsibilidade | M |
| 6 | **Pasta monitorada:** nova gravação do OBS entra na fila automaticamente, com horário configurável | Zero cliques no dia a dia | M |
| 7 | Suporte a `.mp4` e subpastas do OBS | Menos erros de "vídeo não encontrado" | M |
| 8 | **Envio direto ao YouTube** como **rascunho privado** (título, descrição, tags, capítulos, miniatura) via YouTube Data API v3 com OAuth | Elimina copiar e colar | G |
| 9 | **Miniatura com texto** sobre o melhor quadro do mosaico | Publicação mais rápida | M |
| 10 | **Cortes verticais para Shorts** (9:16, legenda embutida a partir da transcrição) | Novo formato de distribuição | G |
| 11 | SpeechBrain em processo separado | Menos quedas de GPU (#127) | M |
| 12 | Chaves de API protegidas por DPAPI | Segurança | P |
| 13 | Assistente de diagnóstico: "Algo deu errado? Gerar relatório" com um clique | Suporte mais fácil | P |

## 4. P2 — Base de engenharia

| # | Item | Esforço |
|---|---|---|
| 1 | Versão de esquema (`PRAGMA user_version`) e migrações numeradas | M |
| 2 | Conexões SQLite por gerenciador de contexto; escrita atômica de `settings.json` | M |
| 3 | Testes de integração com MKV sintético e Whisper `tiny` no CI | G |
| 4 | Job Windows no CI | P |
| 5 | `pip-audit`, Dependabot e CodeQL | P |
| 6 | Release condicionada aos testes; actions fixadas por SHA; hash e assinatura automáticos | P |
| 7 | Job Object do Windows para workers e adoção de PID no boot | M |
| 8 | Checkpoint com modelo, idioma e glossário; limpeza de temporários antigos | P |
| 9 | Cache-busting automático do frontend | P |
| 10 | CHANGELOG da v1.1 e revisão do roteiro (#62) | P |

## 5. Sequência sugerida

1. **Ciclo 1 (1–2 semanas):** P0 inteiro + P2 itens 4, 5 e 6 → release **v1.2** ("estabilidade e segurança").
2. **Ciclo 2 (2–3 semanas):** P1 itens 3, 4, 5, 6, 11, 12 e 13 → **v1.3** ("instala e esquece").
3. **Ciclo 3 (3–4 semanas):** P1 itens 1, 2 e 7 + P2 itens 1, 2 e 3 → **v1.4** ("Modo Simples").
4. **Ciclo 4 (3–4 semanas):** P1 itens 8, 9 e 10 → **v1.5** ("publicação direta").
