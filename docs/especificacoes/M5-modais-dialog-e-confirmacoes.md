# M5. Migração dos 11 modais para `<dialog>` e confirmações nativas

> Documento de especificação derivado do plano completo (#102, categoria **C5**, **Fase 3**), **atualizado após implementação da M5**.

## 1. Problema

1. **11 modais reimplementados manualmente com `<div class="modal-overlay">`**:
   - **Estáticos em `app/static/index.html` (3):** `#history-modal`, `#voice-cleanup-modal` (adicionado no PR #101) e `#settings-modal`.
   - **Dinâmicos via JS (8):** `js/clip_preview.js`, `setup.js`, `env-settings.js`, `fila.js`, `obs.js`, `diagnostics.js`, `backup.js` e `updater.js` (`.upd-modal-overlay`).
2. **Lacunas de acessibilidade e comportamento**:
   - Sem *focus trap* nem fundo `inert`: o usuário consegue dar `Tab` por trás do modal.
   - Sem devolução automática de foco ao botão que abriu o modal.
   - `#history-modal` e `#settings-modal` não fechavam com `Esc` nem clique fora; `#voice-cleanup-modal` tinha clique fora manual em `events.js`, sem `Esc` nem *focus trap*.
   - Disputa de `z-index` (`1000`, `2000`, `3000`) e verificação frágil `getComputedStyle(m).display !== "none"` em `tour.js`.
   - `clip_preview.js:189` disparava o último apontamento do `legacy-scan` por implementar listener manual de clique no backdrop.
3. **16 confirmações bloqueantes com `window.confirm()`**: usadas em ações destrutivas/importantes em 8 arquivos (`avisos.js`, `fila.js`, `obs.js`, `updater.js`, `js/settings.js`, `js/processing.js`, `js/videos.js` e `js/speakers.js`), travando a thread do navegador e fora do visual do app.

## 2. Objetivo

Migrar todos os **11 modais** para `<dialog>` nativo aberto com `showModal()` e substituir todas as **16 chamadas `confirm()`** por um diálogo de confirmação reutilizável (`confirmDialog()`), ganhando Top Layer nativo, `::backdrop`, `inert`, *focus trap*, `Esc`, retorno de foco e animações de entrada/saída.

## 3. Escopo e Implementação

- `app/static/js/utils.js` (mantendo scripts clássicos sem `type="module"` e zero referências top-level ao DOM para o teste Node.js):
  - `openDialogModal(dialog)` / `closeDialog(dialog)`: helpers com transição de saída no Top Layer e proteção contra dupla chamada.
  - `setupDialogLightDismiss(dialog)`: fallback de clique fora para diálogos com `closedby="any"` quando `!('closedBy' in HTMLDialogElement.prototype)` (checando coordenadas `pointerdown`/`pointerup` fora do `getBoundingClientRect()`).
  - `confirmDialog({ title, message, confirmLabel, cancelLabel, danger })`: `<dialog class="modal-card confirm-dialog" closedby="any">` reutilizável com `<form method="dialog">`, botão seguro **Cancelar** com foco inicial, e leitura via evento `close`, retornando `Promise<boolean>`.
- `app/static/style.css` e `app/static/updater.css`:
  - Migração de `.modal-overlay`/`.modal-card`/`.upd-modal` para `dialog:modal`, escopando layout flex estritamente em `dialog.modal-card[open]` / `dialog.upd-modal[open]`.
  - `overscroll-behavior: contain` em `dialog:modal` e `overflow: hidden; overscroll-behavior: contain` em `dialog::backdrop`.
  - Animação de entrada e saída no Top Layer com `@starting-style`, `transition-property: opacity, transform, display, overlay` e `transition-behavior: allow-discrete` dentro de `@media (prefers-reduced-motion: no-preference)`.
  - Preservação literal das regras de `.history-log-pane`, `.history-console`, `.cleanup-lists-grid` e `grid-template-rows: minmax(0, 1fr)` exigidas por `tests/test_voice_recognition_and_ui_fixes.py`.
- **Política `closedby` definida e aplicada:**
  - **Modais de leitura/preview/confirmação (`closedby="any"`):** `#history-modal`, `js/clip_preview.js`, `diagnostics.js`, `updater.js` e `confirmDialog`.
  - **Modais com formulários/seleções editáveis (`closedby="closerequest"`):** `#settings-modal`, `#voice-cleanup-modal`, `setup.js`, `env-settings.js`, `fila.js`, `obs.js` e `backup.js` (fecham via `Esc` ou botão Fechar, evitando perda acidental de alterações ao clicar fora).
- **Substituição dos 16 `confirm()`:** todas as chamadas em `avisos.js` (1), `fila.js` (2), `obs.js` (2), `updater.js` (1), `js/settings.js` (2), `js/processing.js` (4), `js/speakers.js` (3) e `js/videos.js` (1) convertidas para `await confirmDialog(...)`.
- `app/static/tour.js`: `haModalAberto()` atualizado para `Boolean(document.querySelector("dialog:modal"))`.

## 4. Riscos e Mitigações

- **Fallbacks:** `closedby="any"` em navegadores sem suporte é coberto por `setupDialogLightDismiss(dialog)`; `showModal()` e `Esc` são *Baseline Widely Available*.
- **Contratos preservados:** `haModalAberto()` (`tests/test_tour.py`), `id="voice-cleanup-modal"`, `openVoiceCleanupModal`, `rebuildVoiceBank()`, `id="btn-execute-voice-cleanup"` e regras CSS de scroll (`tests/test_voice_recognition_and_ui_fixes.py`).

## 5. Critérios de Aceite

- Todos os **11 modais** usam `<dialog>` nativo via `showModal()`, travam o foco, devolvem foco ao fechar e respeitam `closedby="any"` (leitura/preview) ou `closedby="closerequest"` (editáveis).
- Empilhamento de `confirmDialog()` sobre `#voice-cleanup-modal` funciona nativamente no Top Layer.
- Nenhuma chamada `confirm(` restante em `app/static/`.
- `modern-web-guidance legacy-scan app/static --json` retorna **0 apontamentos**.
- Suite completa `pytest` passa integralmente.

## 6. Decisões Resolvidas

1. **Modais editáveis vs leitura:** Modais com formulários ou seleções editáveis (`#settings-modal`, `#voice-cleanup-modal`, `setup.js`, `env-settings.js`, `fila.js`, `obs.js`, `backup.js`) usam `closedby="closerequest"`; modais de leitura, preview e confirmação (`#history-modal`, `clip_preview.js`, `diagnostics.js`, `updater.js`, `confirmDialog`) usam `closedby="any"`.
