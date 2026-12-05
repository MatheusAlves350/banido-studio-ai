# M5. Migração dos 10 modais para `<dialog>` e confirmações nativas

> Documento de especificação derivado do plano completo (#102, categoria **C5**, **Fase 3**). **Nenhum código foi alterado.**

## 1. Problema

1. **10 modais reimplementados manualmente com `<div class="modal-overlay">`**:
   - Estáticos em `app/static/index.html`: `#history-modal` e `#settings-modal`.
   - Dinâmicos via JS: `js/clip_preview.js`, `setup.js`, `env-settings.js`, `fila.js`, `obs.js`, `diagnostics.js`, `backup.js` e `updater.js` (`.upd-modal-overlay`).
2. **Lacunas de acessibilidade e comportamento**:
   - Sem *focus trap* nem fundo `inert`: o usuário consegue dar `Tab` por trás do modal.
   - Sem devolução automática de foco ao botão que abriu o modal.
   - `#history-modal` e `#settings-modal` não fecham com `Esc` nem clique fora.
   - Disputa de `z-index` (`1000`, `2000`, `3000`) e verificação frágil `getComputedStyle(m).display !== "none"` em `tour.js:62-64`.
   - `clip_preview.js:189` dispara o último alerta do `legacy-scan` por implementar listener manual de clique no backdrop.
3. **Confirmações bloqueantes com `window.confirm()`**: usadas em ações destrutivas/importantes (`avisos.js`, `fila.js`, `obs.js`, `js/settings.js`, `js/processing.js`, `js/speakers.js`, `js/videos.js`), travando a thread do navegador e fora do visual do app.

## 2. Objetivo

Migrar todos os 10 modais para `<dialog>` nativo aberto com `showModal()` (ou declarativamente com `command="show-modal"`/`commandfor` onde aplicável) e substituir os `confirm()` por um diálogo de confirmação reutilizável, ganhando Top Layer nativo, `::backdrop`, `inert`, *focus trap*, `Esc`, retorno de foco e animações de entrada/saída.

## 3. Escopo e Arquivos Afetados

- `app/static/js/utils.js` (mantendo scripts clássicos sem `type="module"`):
  - `setupDialogLightDismiss(dialog)`: fallback de clique fora apenas quando `!('closedBy' in HTMLDialogElement.prototype)` (verificando coordenadas `pointerdown`/`pointerup` fora do `getBoundingClientRect()` para não fechar ao arrastar seleção de texto).
  - `confirmDialog({ title, message, confirmLabel, cancelLabel, danger })`: `<dialog>` modal reutilizável com `<form method="dialog">`, `autofocus` no botão seguro (**Cancelar**) e limpeza de `dialog.returnValue = ""` no evento `close`, retornando `Promise<boolean>`.
- `app/static/style.css` e `app/static/updater.css`:
  - Estilizar `dialog.app-dialog` escopando layout (`display: flex`) **estritamente** em `dialog[open]`.
  - Aplicar `overscroll-behavior: contain` em `dialog:modal` e `overflow: hidden; overscroll-behavior: contain` em `dialog::backdrop` (sem travar `body` com `overflow: hidden`).
  - Animar entrada e saída no Top Layer com `@starting-style`, `transition-property: opacity, transform, display, overlay` e `transition-behavior: allow-discrete` em declaração separada, respeitando `prefers-reduced-motion`.
- **Lote A (modais estáticos + preview):** `app/static/index.html`, `app/static/js/events.js`, `app/static/js/history.js`, `app/static/js/clip_preview.js` (sem `role="dialog"` nem `aria-modal` redundantes, conforme Modern Web Guidance).
- **Lote B (modais dinâmicos):** `app/static/setup.js`, `app/static/env-settings.js`, `app/static/fila.js`, `app/static/obs.js`, `app/static/diagnostics.js`, `app/static/backup.js`, `app/static/updater.js`.
- **Substituição de `confirm()`:** atualizar chamadores em `avisos.js`, `fila.js`, `obs.js`, `js/settings.js`, `js/processing.js`, `js/speakers.js` e `js/videos.js` para `await confirmDialog(...)`.
- `app/static/tour.js`: atualizar `haModalAberto()` para checar `dialog:modal` (mantendo o nome da função exigido por `tests/test_tour.py`).

## 4. Riscos e Mitigações

- **Risco:** **Médio–Alto** (alta superfície: 10 arquivos de modal + fluxos síncronos de `confirm()` virando `async/await`).
- **Pontos de atenção:**
  - Aplicar `display: flex` diretamente em `dialog` (sem `[open]`) mantém o diálogo visível mesmo fechado.
  - Em `clip_preview.js`, garantir que `URL.revokeObjectURL(objUrl)` rode no evento `close` do `<dialog>` (cobrindo `Esc`, clique fora e botão Fechar).
  - Em `tests/test_tour.py:45`, `haModalAberto()` é verificada por nome e não deve ser removida.
- **Fallbacks:**
  - `closedby="any"` (Chrome 134+, Edge 134+, Firefox 141+; sem Safari): coberto pelo fallback leve em `setupDialogLightDismiss(dialog)`.
  - `overscroll-behavior` no `::backdrop` e `overlay` na saída: progressive enhancement; `showModal()` e `Esc` são *Baseline Widely Available*.

## 5. Critérios de Aceite

- Todos os 10 modais usam `<dialog>` nativo via `showModal()`, fecham via `Esc`, botão Fechar e clique fora (`closedby="any"` + fallback), travam o foco e devolvem o foco ao botão de origem ao fechar.
- Nenhuma chamada `confirm(` restante em `app/static/`.
- `pnpx modern-web-guidance@latest legacy-scan app/static --json` retorna **0 apontamentos** (combinado com M2).
- `pytest` (incluindo `test_tour.py` e `test_static_scripts.py`) passa integralmente.

## 6. Perguntas em Aberto

1. Nos modais com formulários editáveis (`#settings-modal`, `env-settings.js`, `obs.js`), prefere permitir fechar ao clicar fora (`closedby="any"`) ou exigir `Esc`/botão Fechar (`closedby="closerequest"`) para evitar perder alterações acidentalmente?
