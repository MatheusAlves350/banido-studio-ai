# M6. Toasts empilháveis (`popover="manual"`) e botões de copiar sem `alert()`

> Documento de especificação derivado do plano completo (#102, categoria **C6 — Parte 1**, **Fase 4**), **atualizado após implementação da M6**.

## 1. Problema

1. **79 chamadas bloqueantes de `window.alert()`**: espalhadas por **9 arquivos** (`js/processing.js`: 25, `js/speakers.js`: 15, `js/settings.js`: 11, `js/events.js`: 9, `js/highlights.js`: 9, `updater.js`: 5, `diagnostics.js`: 3, `js/cut_batch.js`: 1, `env-settings.js`: 1). Mesmo ações rotineiras interrompiam a aba com popup nativo bloqueante.
2. **Sobreposição de avisos flutuantes**: `.job-end-banner` (`avisos.js`) e `.fila-power-global` (`fila.js`) usavam `position: fixed` com `bottom: 72px` hardcoded.
3. **Feedback de cópia inconsistente**: `pacote.js` alterava texto interno do botão, enquanto `events.js` e `diagnostics.js` ainda usavam `alert()`.

## 2. Objetivo

- Eliminar todas as **79 chamadas `alert()`** classificando cada mensagem pelo seu contexto: feedback inline em campos/modais, `<dialog>` de resumo para `rebuildVoiceBank()`, ou toasts empilháveis no Top Layer (`popover="manual"`).
- Unificar avisos em `#toast-region` (`role="region"`), sem colisões de posicionamento.
- Padronizar botões de copiar com feedback inline acessível (`role="status"` fora do botão).

## 3. Escopo e Implementação

- `app/static/index.html`:
  - Adicionados `<div id="toast-region" class="toast-region" role="region" aria-label="Notificações"></div>` e `#toast-live` (`aria-live="polite"`) como fallback para `document.ariaNotify()`.
  - Áreas `.inline-feedback` (`role="status"`) adicionadas dentro de `#voice-cleanup-modal` (`#voice-cleanup-feedback`), `#settings-modal` (`#settings-global-feedback`), corte manual (`#manual-cut-feedback`), renomeação (`#rename-feedback`), importação do Claude (`#claude-import-feedback`), `#diag-modal` (`#diag-feedback`) e `#upd-modal` (`#upd-feedback`).
  - Adicionado `role="status"` em `#google-key-feedback` e `#nvidia-key-feedback`.
- `app/static/js/utils.js`:
  - `showToast(message, { id, kind, persistent, durationMs, actionLabel, onAction })` e `dismissToast()`: toasts com `popover="manual"`, botão fechar com `popovertargetaction="hide"`, pausa ao passar mouse ou focar, empilhamento dinâmico em `--toast-offset`, enfileiramento enquanto houver `dialog:modal` aberto (despachado automaticamente ao fechar), e anúncio via `document.ariaNotify()` com fallback em `#toast-live`.
  - `showSummaryDialog({ title, summary, items, footerNote })`: `<dialog class="modal-card summary-dialog">` para exibir o relatório completo de `rebuildVoiceBank()` sem truncamento.
  - `copyWithFeedback(button, text, opts)`: Async Clipboard API + fallback de último recurso, atualizando `<span class="copy-tip" role="status">` **fora do botão** (nunca desabilita o botão; alterna `\u00A0` para reanúncio confiável no VoiceOver).
- `app/static/avisos.js` e `app/static/fila.js`:
  - `.job-end-banner` e `.fila-power-global` integrados via `showToast()`/`dismissToast()`, removendo `bottom: 72px`.
- `app/static/js/events.js`, `diagnostics.js`, `pacote.js`, `js/thumbnails.js`:
  - Botões de copiar padronizados via `copyWithFeedback(...)` (preservando os seletores e invariantes de `tests/test_pacote.py`).
- `app/static/js/processing.js`, `js/settings.js`, `js/speakers.js`, `js/highlights.js`, `js/cut_batch.js`, `updater.js`, `env-settings.js`:
  - Todas as 79 chamadas `alert()` substituídas por validação inline, relatório inline em modal aberto, `showSummaryDialog()` (`rebuildVoiceBank()`), ou `showToast()` (`persistent: true` para erros e caminhos longos de arquivos exportados/renomeados).
- `app/static/style.css`:
  - Estilos de `.toast-region`, `.toast-item` (incluindo `@starting-style` e `transition-behavior: allow-discrete` em declaração separada sob `prefers-reduced-motion: no-preference`), `.copy-tip` (via `opacity`, nunca `display: none`), `.inline-feedback` e `.summary-dialog-list`.

## 4. Riscos e Mitigações

- **Fallbacks:** `popover="manual"` conta com fallback de exibição/clique quando `!Object.hasOwn(HTMLElement.prototype, "popover")`; `ariaNotify()` cai automaticamente para `#toast-live`.
- **Modais ativos:** toasts disparados com modal aberto ficam na fila e são exibidos ao fechar; feedback interno de modais permanece inline dentro do próprio `<dialog>`.

## 5. Critérios de Aceite

- `rg '\balert\(' app/static/` retorna **0 ocorrências**.
- Múltiplos toasts empilham sem se sobrepor e fecham por mouse ou teclado com gerenciamento de foco.
- `executeFriendVoiceCleanup()` reporta inline em `#voice-cleanup-modal` e `rebuildVoiceBank()` abre `<dialog>` de resumo completo.
- Botões de copiar usam feedback externo `role="status"` sem bloquear foco ou clique repetido.
- Suite `pytest` completa e `legacy-scan` aprovados.

## 6. Decisões Resolvidas

1. **Cortes exportados:** usam **toast persistente** (`persistent: true`, botão Fechar explícito) para preservar caminho completo e resultado da verificação sem auto-dismiss curto (além de feedback inline no corte manual).
2. **Relatório de `rebuildVoiceBank()`:** abre um `<dialog>` de resumo (`showSummaryDialog()`) com a lista completa de perfis recalculados e estatísticas de `.wav`.
