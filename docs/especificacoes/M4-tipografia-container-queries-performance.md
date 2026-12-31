# M4. Tipografia em `rem`, `@container` queries e `content-visibility`

> Implementação da categoria **C4** (**Fase 2**) derivada do plano completo (#102), empilhada sobre **M3** (#105).

## 1. Problema

1. **Tipografia travada em `px`**: `app/static/style.css` (incluindo as novas classes `.cleanup-*` do PR #101 em `style.css:935-948`), `setup.css` e `updater.css` definem todos os `font-size` em `px`, impedindo que a interface respeite a preferência de tamanho de fonte configurada no navegador pelo usuário (WCAG 1.4.4).
2. **Quebras de linha subótimas**: títulos curtos (`.welcome h2`, `h2`, `h3`) não usam `text-wrap: balance`, e textos explicativos (`.welcome-lead`, `.section-desc`) não usam `text-wrap: pretty`.
3. **Layout dependente apenas de viewport**: `body` e `.app-layout` usam `100vh` (em vez de `100dvh`), e os cards (`.card`, `.speaker-card`, `.highlight-card`) só se adaptam em breakpoints globais (`1100px` / `820px`), sem considerar o espaço real do container — inclusive quando a sidebar é recolhida via `#btn-toggle-sidebar` (PR #101).
4. **Reset agressivo de movimento**: `style.css` aplicava `* { transition: none !important; animation: none !important; }` em `prefers-reduced-motion: reduce`, e botões não tinham feedback tátil sutil (`:active { scale }`) para quem não solicita redução de movimento.
5. **Renderização de listas longas**: quando o usuário acumula muitas gravações (`.video-list`), execuções no histórico (`.history-list-pane`), legendas longas com milhares de falas (`.transcript-results-list`) ou centenas de arquivos `.wav` na limpeza de vozes (`.cleanup-file-list`, PR #101), o navegador faz layout e pintura de todos os itens fora da área visível.

## 2. Objetivo

Modernizar tipografia, adaptação responsiva de componentes, micro-interações e desempenho de renderização seguindo o **Modern Web Guidance**, mantendo o visual atual fiel e preservando as asserções literais de CSS nos testes.

## 3. Implementação e Arquivos Alterados

- `app/static/style.css`, `app/static/setup.css`, `app/static/updater.css`:
  - Migrados todos os `font-size` de `px` para `rem` com escala fiel à base `16px` (`14px → 0.875rem`, `13px → 0.8125rem`, `12.5px → 0.78125rem`, `12px → 0.75rem`, etc., abrangendo também `.cleanup-*` e `.flow-num`).
  - Aplicado `text-wrap: balance` em títulos (`h1`, `h2`, `h3`, `h4`) e `text-wrap: pretty` em parágrafos descritivos (`.welcome-lead`, `.section-desc`, `.setup-intro`).
  - Atualizado `height: 100vh` para `height: 100dvh` (mantendo `height: 100vh` imediatamente antes como fallback) em `body` e `.app-layout`.
  - Definido `container-type: inline-size` nos cards (`.card`, `.speaker-card`, `.highlight-card`) e adicionadas `@container` queries (`420px` e `340px`) para adaptar cabeçalhos, linhas de ajuste e formulários em linha ao espaço disponível.
  - Substituído o reset global `* { transition: none !important }` por movimento opt-in dentro de `@media (prefers-reduced-motion: no-preference)` (`scroll-behavior: smooth`, transições de cor/borda e `:active { scale: 0.98 }`).
  - Aplicado `content-visibility: auto` + `contain-intrinsic-size` nos itens de listas roláveis (`.video-item`, `.history-item`, `.transcript-row`, `.cleanup-file-item`), com fallback `@supports not (content-visibility: auto)` (`contain: layout style paint`).

## 4. Riscos e Mitigações

- **Risco:** **Baixo–Médio**.
- **Pontos de atenção:**
  - **Guardrail crítico do PR #101 (`tests/test_voice_recognition_and_ui_fixes.py:274,278-280,665`)**: preservadas exatamente as substrings literais verificadas no teste (`.app-layout.sidebar-collapsed .sidebar`, `grid-template-rows: minmax(0, 1fr)`, `.history-log-pane`, `.history-console`, `.cleanup-lists-grid`).
  - `content-visibility: auto` pareado com `contain-intrinsic-size: auto none auto <altura>` evita saltos na barra de rolagem.
- **Fallbacks:** `text-wrap`, `100dvh`, `@container` e `content-visibility: auto` degradam de forma limpa com fallback de `contain` quando necessário.

## 5. Critérios de Aceite

- Com zoom do navegador em 200% e fonte padrão aumentada, nenhum texto ou botão é cortado (incluindo o modal `#voice-cleanup-modal`).
- Cards de vozes e melhores momentos se ajustam de forma limpa tanto com a sidebar aberta quanto recolhida (`.sidebar-collapsed`).
- Listas longas (500+ falas na legenda ou centenas de `.wav` na limpeza de vozes) mantêm rolagem suave sem salto de scrollbar e permanecem navegáveis via teclado.
- `pytest` (incluindo `test_voice_recognition_and_ui_fixes.py`) passa integralmente.

## 6. Decisões Adotadas

1. Priorizados os cards de workspace (`.card`), vozes (`.speaker-card`) e melhores momentos (`.highlight-card`) nos breakpoints de `@container` (`420px` e `340px`), atendendo tanto janelas compactas (1366×768) quanto alternância de `.sidebar-collapsed`.
