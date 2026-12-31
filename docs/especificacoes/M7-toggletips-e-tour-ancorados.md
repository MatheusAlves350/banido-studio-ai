# M7. Toggletips de ajuda (`?`) e Tour ancorados (Popover + Anchor Positioning)

> Documento de especificação derivado do plano completo (#102, categoria **C6 — Parte 2**, **Fase 5**), **atualizado após implementação da M7**.

## 1. Problema

1. **Ajuda contextual (`?`) manual e desconectada do scroll** (`app/static/index.html` e `app/static/guide.js`):
   - `#help-popover` compartilhado usava `position: fixed; z-index: 3000;`, calculava coordenadas manualmente com `getBoundingClientRect()`, fechava ao rolar a página e não oferecia abertura por hover/foco (WCAG 1.4.13) nem inversão automática nas bordas da tela.
2. **Tour inicial desconectado do alvo e com polling contínuo** (`app/static/tour.js`):
   - `#tour-card` era um `<div role="dialog">` fixo no canto inferior direito (`position: fixed`), separado do elemento destacado (`.tour-destaque`).
   - Executava `setInterval(verificar, 1500)` continuamente mesmo sem mudança de tela.
   - **Caso de borda do PR #101**: o Passo 1 do tour aponta para `#sidebar-obs-label` dentro de `#app-sidebar`, mas com a sidebar recolhida (`.sidebar-collapsed`), o alvo fica oculto (`display: none`).

## 2. Objetivo

Usar **Popover API** e **CSS Anchor Positioning** (com progressive enhancement offline, sem CDN) para:
- Transformar os 5 botões `?` em **toggletips** nativos no Top Layer que acompanham o scroll e viram automaticamente nas bordas da janela.
- Transformar o tour inicial em um `<dialog popover="manual">` ancorado ao elemento explicado em cada passo (com fallback para `#btn-toggle-sidebar` quando `.sidebar-collapsed` estiver ativo), preservando todas as invariantes verificadas em `tests/test_tour.py`.

## 3. Escopo e Implementação

- `app/static/index.html` e `app/static/guide.js`:
  - Cada botão `?` passa a referenciar seu `<div id="help-..." class="help-popover" popover="hint" role="tooltip">` imediatamente seguinte no DOM com `popovertarget="help-..."`, `popovertargetaction="show"` e `interestfor="help-..."`, `aria-label` descritivo (ex.: `"Mais sobre contexto da sessão"`) e sincronização de `aria-expanded` em listener de captura no evento `toggle`.
  - Fallback para `popover="hint"`: quando `probe.popover !== "hint"` (ex.: Safari / versões sem suporte), `setupHelp()` e `beforetoggle` em fase de captura convertem para `popover="auto"` para não prender o toggletip como `"manual"`.
  - Fallback de posicionamento: cálculo leve de `getBoundingClientRect()` em `beforetoggle` apenas quando `!CSS.supports("position-area: block-end")`.
- `app/static/tour.js`:
  - `#tour-card` convertido para `<dialog id="tour-card" class="tour-card" popover="manual" aria-labelledby="tour-step-title">`, ancorado dinamicamente via `anchor-name: --tour-target` e `position-anchor: --tour-target`.
  - **Tratamento de sidebar recolhida (PR #101):** quando `#sidebar-obs-label` não está visível (`.sidebar-collapsed` ativo), o Passo 1 ancora automaticamente em `#btn-toggle-sidebar`; se o usuário expandir ou recolher o menu lateral durante o tour, o ancoramento é recalculado na hora.
  - `.tour-dica` permanece como card discreto no canto inferior direito (`right: 16px; bottom: 16px`), coordenado com `layoutToastStack()` para que toasts nunca colidam com dicas.
  - Mantidos todos os contratos de `tests/test_tour.py` (4 passos ≤ 190 chars, `DICAS`, `"Entendi"`, `"Mostrar o tour de novo"`, `haModalAberto()`, ≥ 3 `try {` para `localStorage` e zero `fetch(`).
  - Substituído `setInterval(verificar, 1500)` por `MutationObserver` leve nos contêineres de estado + listeners de clique em abas/vídeos e evento `close` de diálogos.
- `app/static/style.css`:
  - Regras `inset: auto; margin: 0; position-area: ...; position-try-fallbacks: flip-block, flip-inline;` aplicadas exclusivamente dentro de `@supports (position-area: block-end)` (`.help-popover[popover]` e `.tour-card.tour-anchored`).
  - Fallback limpo no canto inferior direito para `.tour-card` fora de `@supports (position-area: block-end)` ou sem alvo visível.
  - Animações de abertura/saída com `@starting-style` e `transition-behavior: allow-discrete` em declaração separada sob `@media (prefers-reduced-motion: no-preference)`.

## 4. Riscos e Mitigações

- **Compatibilidade (sem polyfills de CDN):**
  - `popover` (`auto`/`manual`) tem suporte amplo; fallback de clique/`hidden` mantido para navegadores sem Popover API.
  - CSS Anchor Positioning isolado em `@supports (position-area: block-end)` com fallbacks limpos no Firefox e navegadores anteriores.
  - `popover="hint"` e `interestfor` cobertos por `popovertarget` no clique/teclado e fallback `hint → auto` no `beforetoggle`.

## 5. Critérios de Aceite

- No Chrome/Edge, os popovers `?` e o tour ficam ancorados ao elemento-alvo, acompanham o scroll e invertem automaticamente nas bordas da janela.
- Com `.sidebar-collapsed` ativo, o Passo 1 do tour ancora em `#btn-toggle-sidebar` (sem ir para `(0, 0)`).
- Sem CSS Anchor Positioning, os `?` posicionam-se via fallback JS e o tour aparece no canto inferior direito.
- Suite `pytest` completa (`test_tour.py`, `test_static_scripts.py`, `test_voice_recognition_and_ui_fixes.py`, etc.) e `legacy-scan` aprovados.

## 6. Decisões Resolvidas

1. **Dicas contextuais (`.tour-dica`):** mantidas como card discreto no canto inferior direito (`right: 16px; bottom: 16px`), empilhando acima com os toasts sem colisão.
2. **Tour com sidebar recolhida (`.sidebar-collapsed`):** o Passo 1 ancora no botão `Menu` (`#btn-toggle-sidebar`), respeitando a preferência visual do usuário sem forçar a abertura do menu lateral.
