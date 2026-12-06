# M4. Tipografia em `rem`, `@container` queries e `content-visibility`

> Documento de especificação derivado do plano completo (#102, categoria **C4**, **Fase 2**), **atualizado após o merge do PR #101**. **Nenhum código foi alterado.**

## 1. Problema

1. **Tipografia travada em `px`**: `app/static/style.css` (incluindo as novas classes `.cleanup-*` do PR #101 em `style.css:935-948`), `setup.css` e `updater.css` definem todos os `font-size` em `px`, impedindo que a interface respeite a preferência de tamanho de fonte configurada no navegador pelo usuário (WCAG 1.4.4).
2. **Quebras de linha subótimas**: títulos curtos (`.welcome h2`, `h2`, `h3`) não usam `text-wrap: balance`, e textos explicativos (`.welcome-lead`, `.section-desc`) não usam `text-wrap: pretty`.
3. **Layout dependente apenas de viewport**: `body` e `.app-layout` usam `100vh` (em vez de `100dvh`), e os cards (`.card`, `.speaker-card`, `.highlight-card`) só se adaptam em breakpoints globais (`1100px` / `820px`), sem considerar o espaço real do container — inclusive quando a sidebar é recolhida via `#btn-toggle-sidebar` (PR #101).
4. **Reset agressivo de movimento**: `style.css:72-74` aplica `* { transition: none !important; animation: none !important; }` em `prefers-reduced-motion: reduce`, e botões não têm feedback tátil sutil (`:active { scale }`) para quem não solicita redução de movimento.
5. **Renderização de listas longas**: quando o usuário acumula muitas gravações (`.video-list`), execuções no histórico (`.history-list-pane`), legendas longas com milhares de falas (`.transcript-results-list`) ou centenas de arquivos `.wav` na limpeza de vozes (`.cleanup-file-list`, PR #101), o navegador faz layout e pintura de todos os itens fora da área visível.

## 2. Objetivo

Modernizar tipografia, adaptação responsiva de componentes, micro-interações e desempenho de renderização seguindo o **Modern Web Guidance**, mantendo o visual atual fiel e preservando as asserções literais de CSS nos testes.

## 3. Escopo e Arquivos Afetados

- `app/static/style.css`, `app/static/setup.css`, `app/static/updater.css`:
  - Migrar `font-size` de `px` para `rem` usando escala fiel à base `16px` (`14px → 0.875rem`, `13px → 0.8125rem`, `12.5px → 0.78125rem`, `12px → 0.75rem`, etc., abrangendo também `.cleanup-*`) e evitar alturas fixas em elementos com texto.
  - Aplicar `text-wrap: balance` em títulos (`h1`, `h2`, `h3`, `.welcome h2`) e `text-wrap: pretty` em parágrafos descritivos (`.welcome-lead`, `.section-desc`) — nunca em `*`.
  - Trocar `height: 100vh` por `height: 100dvh` (com fallback `height: 100vh` antes).
  - Definir `container-type: inline-size` nos cards (`.speaker-card`, `.highlight-card`, `.card`) e escrever `@container` rules para adaptar cabeçalhos, linhas de ajuste e ações ao espaço disponível do próprio card (inclusive ao alternar `.sidebar-collapsed`).
  - Substituir o reset global `* { transition: none !important }` por movimento opt-in dentro de `@media (prefers-reduced-motion: no-preference)` (ex.: `:active { scale: 0.97 }` e transições no compositor) mantendo fades curtos acessíveis sob `reduce`.
  - Aplicar `content-visibility: auto` + `contain-intrinsic-size: auto none auto <altura-estimada>` nos itens de `.video-item`, `.history-item`, `.transcript-row` e `.cleanup-file-item` (somente itens de listas roláveis; nunca em conteúdo acima da dobra crítica).

## 4. Riscos e Mitigações

- **Risco:** **Baixo–Médio**.
- **Pontos de atenção:**
  - **Guardrail crítico do PR #101 (`tests/test_voice_recognition_and_ui_fixes.py:274,278-280,665`)**: o teste verifica substrings literais em `style.css` (`.app-layout.sidebar-collapsed .sidebar`, `grid-template-rows: minmax(0, 1fr)`, `.history-log-pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden;`, `.history-console { flex: 1; min-height: 0; max-height: none; overflow: auto;` e `.cleanup-lists-grid`). Não reformatar essas declarações ao editar `style.css`.
  - A conversão `px → rem` requer validação de reflow em zoom 200% e largura de 320px (WCAG 1.4.10 / 1.4.12).
  - `content-visibility: auto` **exige** `contain-intrinsic-size` bem calibrado para evitar saltos na barra de rolagem e verificação manual de navegação por `Tab` através de itens fora da tela.
- **Fallbacks:** `text-wrap`, `100dvh`, `@container` e `content-visibility: auto` são progressive enhancement sem necessidade de polyfill.

## 5. Critérios de Aceite

- Com zoom do navegador em 200% e fonte padrão aumentada, nenhum texto ou botão é cortado (incluindo o modal `#voice-cleanup-modal`).
- Cards de vozes e melhores momentos se ajustam de forma limpa tanto com a sidebar aberta quanto recolhida (`.sidebar-collapsed`).
- Listas longas (500+ falas na legenda ou centenas de `.wav` na limpeza de vozes) mantêm rolagem suave sem salto de scrollbar e permanecem navegáveis via teclado.
- `pytest` (incluindo `test_voice_recognition_and_ui_fixes.py`) passa integralmente.

## 6. Perguntas em Aberto

1. Há alguma tela ou card que você considere mais apertado hoje em monitores menores (ex.: 1366×768) para priorizarmos nos breakpoints de `@container`?
