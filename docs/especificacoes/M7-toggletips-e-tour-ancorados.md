# M7. Toggletips de ajuda (`?`) e Tour ancorados (Popover + Anchor Positioning)

> Documento de especificação derivado do plano completo (#102, categoria **C6 — Parte 2**, **Fase 5**). **Nenhum código foi alterado.**

## 1. Problema

1. **Ajuda contextual (`?`) manual e desconectada do scroll** (`app/static/index.html:124,132,139,322,327,590` e `app/static/guide.js:190-229`):
   - `#help-popover` usa `position: fixed; z-index: 3000;`, calcula coordenadas na mão com `getBoundingClientRect()`, fecha imediatamente se o usuário rolar a página e não oferece abertura por hover/foco (WCAG 1.4.13) nem inversão automática quando encosta nas bordas da tela.
2. **Tour inicial desconectado do alvo e com polling contínuo** (`app/static/tour.js:82-109,198-199`):
   - `#tour-card` é um `<div role="dialog">` fixo no canto inferior direito (`position: fixed; right: 16px; bottom: 16px`), separado do elemento destacado (`.tour-destaque`).
   - Roda `setInterval(verificar, 1500)` indefinidamente mesmo quando não há mudança de tela.

## 2. Objetivo

Usar **Popover API** e **CSS Anchor Positioning** (com progressive enhancement offline, sem CDN) para:
- Transformar os botões `?` em **toggletips** nativos no Top Layer que acompanham o scroll e viram automaticamente nas bordas da janela.
- Transformar o tour inicial em um `<dialog popover="manual">` ancorado diretamente ao elemento explicado em cada passo, preservando todas as invariantes verificadas em `tests/test_tour.py`.

## 3. Escopo e Arquivos Afetados

- `app/static/index.html` e `app/static/guide.js`:
  - Associar cada botão `?` a seu popover imediatamente seguinte no DOM (`<div id="help-..." popover="hint" role="tooltip">`) com `popovertarget="help-..."`, `popovertargetaction="show"` e `interestfor="help-..."`, mantendo `aria-label` descritivo (ex.: "Mais sobre contexto da sessão") e sincronizando `aria-expanded` via listener de captura no evento `toggle`.
  - Fallback para `popover="hint"`: quando `probe.popover !== "hint"` (ex.: Safari), alternar toggletips para `popover="auto"` no evento `beforetoggle` em fase de captura para não ficarem presos em `"manual"`.
  - Fallback de posicionamento: manter o cálculo leve de `getBoundingClientRect()` no `beforetoggle` **apenas** quando `!CSS.supports("position-area: block-end")`.
- `app/static/tour.js`:
  - Renderizar `#tour-card` como `<dialog id="tour-card" popover="manual" aria-labelledby="tour-step-title">` ancorado dinamicamente ao elemento `p.alvo` via `anchor-name` / `position-anchor`.
  - Manter todos os contratos de `tests/test_tour.py`: 4 passos (≤ 190 chars), `DICAS` (`inicio`, `processar`, `vozes`, `publicar`), `"Entendi"`, `"Mostrar o tour de novo"`, `haModalAberto()`, ≥ 3 `try {` para `localStorage` e zero `fetch(`.
  - Substituir `setInterval(verificar, 1500)` por observação de eventos de navegação (troca de vídeo, clique em abas, fechamento de modais/`MutationObserver` leve).
- `app/static/style.css`:
  - **Regra crítica de fallback:** aplicar `inset: auto; margin: 0; position-area: ...; position-try-fallbacks: flip-block, flip-inline;` **exclusivamente** dentro de `@supports (position-area: block-end)`.
  - Em `@supports not (position-area: block-end)`, manter o fallback limpo (posicionamento JS nos `?` e canto inferior direito fixo no tour), garantindo que nenhum popover fique preso em `(0, 0)`.
  - Animar abertura/saída dos popovers com `@starting-style` + `transition-behavior: allow-discrete` + `overlay` respeitando `prefers-reduced-motion` e garantindo que o tour não cubra elementos focados (WCAG 2.4.11).

## 4. Riscos e Mitigações

- **Risco:** **Médio–Alto**.
- **Compatibilidade (sem polyfills de CDN):**
  - `popover` (`auto`/`manual`): *Baseline Newly Available* (Chrome 116+, Edge 116+, Firefox 125+, Safari 17+).
  - CSS Anchor Positioning (`position-area`, `position-try-fallbacks`): Chrome/Edge/Safari modernos; sem suporte no Firefox → mitigado via `@supports (position-area: block-end)` + fallback JS/fixo.
  - `popover="hint"` e `interestfor`: suporte limitado (Chrome/Edge modernos) → mitigado mantendo `popovertarget` como acionador principal de clique/teclado e fallback `hint → auto` no `beforetoggle`.
- **Testes:** `tests/test_tour.py` faz verificações estáticas diretas no código-fonte de `tour.js` — rodar `pytest tests/test_tour.py` após cada ajuste.

## 5. Critérios de Aceite

- No Chrome/Edge, os popovers `?` e o tour ficam visualmente ancorados ao elemento-alvo, acompanham o scroll e viram automaticamente quando próximos das bordas da janela.
- Em navegadores sem CSS Anchor Positioning (ou testando com `@supports` desabilitado), os `?` posicionam-se corretamente via fallback e o tour aparece no canto inferior direito sem ir para `(0, 0)`.
- `Esc` e clique fora fecham os `?`; o tour permanece aberto durante interação (`popover="manual"`) e fecha pelos botões "Pular o tour" / "Entendi, vamos começar".
- `pytest` (especialmente `tests/test_tour.py`) passa integralmente.

## 6. Perguntas em Aberto

1. As dicas contextuais (`.tour-dica` em `tour.js`) devem continuar como card discreto no canto inferior direito ou também ficar ancoradas ao elemento principal da tela (ex.: `#setup-check-title`, `#step-setup`, `#tab-btn-vozes`, `#pack-copy-all`)?
