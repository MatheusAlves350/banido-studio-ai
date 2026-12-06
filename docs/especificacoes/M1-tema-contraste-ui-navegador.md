# M1. Tema escuro nativo, contraste WCAG AA e UI do navegador

> Implementação da categoria **C1** (**Fase 1**) derivada do plano completo (#102).

## 1. Problema

1. **Ausência de `color-scheme: dark` no `:root`** (`app/static/style.css:6-43`): hoje o atributo existe apenas em `.fila-card input[type="time"]` (`style.css:896`). Sem ele no `:root`, elementos nativos do navegador — scrollbars, popups de `<select>`, controles de `<audio>`/`<video>` e o botão de limpar do `input[type="search"]` — renderizam em modo claro no Windows.
2. **Contraste insuficiente (falha WCAG AA)** (`app/static/style.css:838-856`): `.token-ok` (`#2f7d4f`), `.token-atencao` / `.needs-review` (`#a56a00`) e `.token-estoura` / `.validation-error` (`#b3261e`) usam cores escuras sobre o painel `#24282e` (contraste ~2:1 a 3.4:1, abaixo do mínimo 4.5:1), e `.validation-box` referencia `var(--border, #ccc)` (variável inexistente que cai em `#ccc`). Além disso, `--faint` (`#7d848d`) e `--err` (`#e05a4f`) ficavam abaixo de 4.5:1 sobre `--panel` / `--panel-2`.
3. **Classe de badge inexistente introduzida no PR #101**: `app/static/js/speakers.js:394` aplica `.status-pending` aos badges de pastas com arquivos elegíveis para limpeza no modal `#voice-cleanup-modal`, mas `.status-pending` não está definida em `app/static/style.css` (o badge cai sem cor/borda própria).
4. **Inconsistência de tokens e falta de Alto Contraste**:
   - `app/static/updater.css` usa fallbacks desalinhados (`"JetBrains Mono"`, `#3b82c4`).
   - `.cleanup-file-name` (`style.css:946`, PR #101) usa `font-family: monospace` em vez de `var(--font-data)`, e `.cleanup-col-delete` (`style.css:940`) adiciona mais um `rgba(224, 90, 79, 0.4)` hardcoded.
   - Não há suporte explícito a `@media (forced-colors: active)` (Modo de Alto Contraste do Windows).

## 2. Objetivo

- Integrar toda a UI nativa do navegador ao tema escuro do Banido Studio.
- Garantir contraste mínimo WCAG AA (≥ 4.5:1 para texto normal, ≥ 3:1 para bordas e controles) em toda a interface, incluindo o novo modal de limpeza de vozes.
- Unificar tokens de cor/fonte entre `style.css`, `setup.css` e `updater.css`.

## 3. Implementação e Arquivos Alterados

- `app/static/index.html`:
  - Adicionado `<meta name="color-scheme" content="dark">` no `<head>` para evitar flash claro antes do CSS.
- `app/static/style.css`:
  - Adicionado `color-scheme: dark`, `accent-color: var(--accent)`, `scrollbar-color` (com fallback `@supports not (scrollbar-color: auto)` para WebKit legado mantendo largura acessível) e `::selection` em `:root`.
  - Ajustados `--faint` (`#9198a1`) e `--err` (`#ea766c`) para garantir contraste ≥ 4.5:1 também sobre `--panel` e `--panel-2`.
  - Trocadas as cores hardcoded de `.token-ok`, `.token-atencao`, `.token-estoura`, `.validation-box`, `.validation-ok`, `.validation-warn`, `.validation-error` e `.highlight-adjust.needs-review` pelos tokens do tema (`--ok`, `--warn`, `--err`, `--line`).
  - Definida `.status-pending` compartilhando o estilo de `.status-warn` (`--warn` + `color-mix(in oklab, ...)`).
  - Substituídos `rgba(...)` e `#f5cb67` por `color-mix(in oklab, ...)` (incluindo `.cleanup-col-delete`) e `font-family: monospace` em `.cleanup-file-name` por `var(--font-data)`.
  - Adicionado suporte a `@media (forced-colors: active)` com keywords do sistema (`Highlight`, `HighlightText`, `CanvasText`).
- `app/static/updater.css`:
  - Alinhados `"JetBrains Mono"` → `var(--font-data, ui-monospace, monospace)` e todos os fallbacks de cor com os tokens de `style.css`.

## 4. Riscos e Mitigações

- **Risco:** **Baixo** (mudanças puramente visuais em CSS e meta tag HTML).
- **Atenção:**
  - Mantidas literalmente as regras de `.app-layout.sidebar-collapsed .sidebar`, `.history-log-pane`, `.history-console` e `.cleanup-lists-grid` checadas por `tests/test_voice_recognition_and_ui_fixes.py`.
- **Fallback:** `color-scheme: dark`, `scrollbar-color` e `color-mix()` degradam de forma graciosa em navegadores antigos sem necessidade de polyfill.

## 5. Critérios de Aceite

- Scrollbars, `<select>` e `<audio>` exibem cromo escuro nativo no Windows (Chrome/Edge).
- Todas as mensagens de tokens, validação do YouTube, alertas de destaque e badges `.status-pending` (limpeza de vozes) atingem contraste ≥ 4.5:1.
- Em `forced-colors: active`, bordas, abas ativas e foco permanecem claramente visíveis.
- `pytest` (incluindo `test_voice_recognition_and_ui_fixes.py`) passa integralmente.

## 6. Decisões Adotadas

1. Tema mantido estritamente escuro (`color-scheme: dark` no `<head>` e `:root`).
2. Criada a classe `.status-pending` em `style.css` alinhada a `.status-warn`, preservando `speakers.js` sem conflitos com modificações futuras.
