---
titulo: Roteiro de features e melhorias
versao: 1.1
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
---

# Roteiro de features e melhorias — v1.1

## 1. O que mudou em relação à v1.0

1. **Retirados por contrariar decisões já tomadas:**
   1. **Envio direto ao YouTube** — **descartado pelo usuário** (publicação só à mão, sem API, decisão de 25/11/2026).
   2. **Cortes verticais para Shorts** — **descartado pelo usuário** (item C2, 25/11/2026).
   3. **Assinatura de atualizações e de código** — **adiado pelo usuário** (item E1, 26/11/2026).
2. **Retirado por já existir:** botão "Gerar relatório de problema" (**F3**, PR #86).
3. **Fundidos com o que já está planejado:** DPAPI → **F6**; SpeechBrain separado e trio de GPU → **#127**; teste com MKV sintético → **F5**; aviso de atualização com notas → **PR #144**; `.mp4` e subpastas → **#132**.
4. **Códigos novos** seguem a numeração das frentes A-F (C6, E9-E11, F9-F16, Qualidade 14-15), descritos no documento 06.
5. **Tamanho dos PRs:** cada item é um PR pequeno; itens maiores (E9, F13) são divididos em passos, seguindo a preferência registrada no projeto.

## 2. Critérios de prioridade

1. **P0 — corrigir agora:** risco de dado corrompido, falha de segurança ou dependência vulnerável.
2. **P1 — maior ganho para quem usa:** menos passos, menos erros, menos suporte aos amigos.
3. **P2 — base de engenharia:** acelera e protege as próximas entregas.

**Esforço:** Baixo (até 1 dia), Médio (1 a 3 dias), Alto (uma semana ou mais), na mesma escala do roadmap A-F.

## 3. P0 — Correções e segurança (todos novos ou complementos)

| # | Código | Item | Esforço | Protótipo |
|---|---|---|---|---|
| 1 | **F10** | Cortes (lote e avulso) nas travas de "ocupado" | Baixo | Sim (lote) |
| 2 | **F11** | Fila e cortes bloqueados durante atualização | Baixo | Sim (fila) |
| 3 | **F9** | Argumentos do worker na forma `--opcao=valor` | Baixo | Sim |
| 4 | **F14** | Cabeçalhos anti-clickjacking | Baixo | Sim |
| 5 | **F16** | `pillow <14` | Baixo | Sim |
| 6 | **C6** | Chave da prévia em milissegundos | Baixo | Sim |
| 7 | **F14** | Sessão aleatória por login, logout só por POST, limite em `_FAILURES` | Médio | Não |
| 8 | **F7** (resto) | `.sha256` obrigatório no atualizador | Baixo | Não |
| 9 | **F15** | Desfazer a atualização git se o `pip` falhar | Médio | Não |

## 4. P1 — Experiência para os amigos leigos

| # | Código | Feature | Situação | Esforço |
|---|---|---|---|---|
| 1 | **E9** | **Modo Simples** em 3 PRs: (1) unificar abas sobrepostas; (2) tela inicial com 3 cartões; (3) "Modo avançado" com preferência salva | Novo | Médio por PR |
| 2 | **E10** | **Ícone na bandeja do sistema**, sem janela de console | Novo | Médio |
| 3 | **E11** | **Pasta monitorada**: gravação nova e estável entra na fila | Novo; depende da decisão de subpastas na #132 | Médio |
| 4 | **F15** | Atualização via git por **tags estáveis** | Novo | Médio |
| 5 | **#144** | Lista de mudanças no painel de atualização | PR aberto | — |
| 6 | **#127** | Trio de GPU fixado e vozes em subprocesso | Aguarda versões do PC | Médio |
| 7 | **F6** | Chaves de API protegidas pelo Windows | Já planejado, sem PR | Médio |
| 8 | **B6** (extensão) | Miniatura com texto aplicado sobre o quadro escolhido | A decidir (o B6 foi entregue sem montar a capa) | Médio |

## 5. P2 — Base de engenharia

| # | Código | Item | Situação | Esforço |
|---|---|---|---|---|
| 1 | **F13** | Persistência segura em 3 PRs: `settings.json` atômico; conexões com `finally`; `PRAGMA user_version` | Novo | Médio |
| 2 | **F12** | Checkpoint ciente de modelo, idioma e glossário; limpeza de temporários | Novo | Baixo |
| 3 | **F2** | Retomada automática, com Job Object do Windows como primeiro passo | Já planejado, sem PR | Médio |
| 4 | **F5** | Ponta a ponta no CI com MKV sintético, incluindo job Windows | Já planejado, sem PR | Médio |
| 5 | **F7** (resto) | Release só depois dos testes; actions fixadas por SHA; hash automático | Já planejado | Baixo |
| 6 | **Qualidade 14** | `pip-audit` e Dependabot | Novo | Baixo |
| 7 | **Qualidade 15** | Cache-busting automático do frontend | Novo | Baixo |
| 8 | **Qualidade 4** | Testes com dublês em `pipeline.py` e `worker.py` | Já planejado | Médio a Alto |
| 9 | **#24** (complemento) | Hash de `get-pip.py` e `7zr.exe`; FFmpeg em versão datada | Novo | Baixo |
| 10 | Documentação | Levar o changelog da v1.1 ao `CHANGELOG.md`; fechar a #14 | Pendência simples | Baixo |

## 6. Sequência sugerida, encaixada no que já está na fila

1. **Antes de tudo (já combinado no projeto):** A1, as decisões da #128 e da #132, e as versões do PC para a #127.
2. **Ciclo 1 — estabilidade:** F10, F11, F9, C6, F14 (cabeçalhos), F16, F7 (`.sha256` obrigatório). Todos pequenos; o patch de protótipo cobre a maior parte.
3. **Ciclo 2 — confiança na atualização:** F15, F14 (sessão), #144, Qualidade 14.
4. **Ciclo 3 — conforto dos amigos:** E10, E11 (depois da #132), E9 em 3 PRs.
5. **Ciclo 4 — fundação:** F13, F12, F2, F5, junto com os itens A1-A4 e D6 já planejados.

**Itens fora do roteiro ativo:** envio ao YouTube por API, Shorts e monetização (descartados), assinatura de código e de atualizações (adiada).
