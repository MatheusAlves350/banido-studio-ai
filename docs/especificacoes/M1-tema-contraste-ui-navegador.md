# M1. Tema escuro nativo, contraste WCAG AA e UI do navegador

> Documento de especificação derivado do plano completo (#102, categoria **C1**, **Fase 1**). **Nenhum código foi alterado.**

## 1. Problema

1. **Ausência de `color-scheme: dark` no `:root`** (`app/static/style.css:6-43`): hoje o atributo existe apenas em `.fila-card input[type="time"]` (`style.css:893`). Sem ele no `:root`, elementos nativos do navegador — scrollbars, popups de `<select>`, controles de `<audio>`/`<video>` e o botão de limpar do `input[type="search"]` — renderizam em modo claro no Windows.
2. **Contraste insuficiente (falha WCAG AA)** (`app/static/style.css:835-853`): `.token-ok` (`#2f7d4f`), `.token-atencao` / `.needs-review` (`#a56a00`) e `.token-estoura` / `.validation-error` (`#b3261e`) usam cores escuras sobre o painel `#24282e` (contraste ~2:1 a 3.4:1, abaixo do mínimo 4.5:1), e `.validation-box` referencia `var(--border, #ccc)` (variável inexistente que cai em `#ccc`).
3. **Inconsistência de tokens e falta de Alto Contraste**: `app/static/updater.css` usa fallbacks desalinhados (`"JetBrains Mono"`, `#3b82c4`), variações de cor em `style.css` repetem `rgba(...)` hardcoded, e não há suporte explícito a `@media (forced-colors: active)` (Modo de Alto Contraste do Windows).

## 2. Objetivo

- Integrar toda a UI nativa do navegador ao tema escuro do Banido Studio.
- Garantir contraste mínimo WCAG AA (≥ 4.5:1 para texto normal, ≥ 3:1 para bordas e controles) em toda a interface.
- Unificar tokens de cor/fonte entre `style.css`, `setup.css` e `updater.css`.

## 3. Escopo e Arquivos Afetados

- `app/static/style.css`:
  - Adicionar `color-scheme: dark;` em `:root`.
  - Configurar `scrollbar-color` mantendo `scrollbar-width: auto` (preservar área de clique acessível) e estilizar `::selection`.
  - Trocar cores hardcoded de `.token-ok`, `.token-atencao`, `.token-estoura`, `.validation-box`, `.validation-ok`, `.validation-warn`, `.validation-error` e `.highlight-adjust.needs-review` pelos tokens do tema (`--ok`, `--warn`, `--err`, `--line`).
  - Usar `color-mix(in oklab, ...)` no lugar de variações `rgba(...)` / `#f5cb67` duplicadas (evitando `in oklch` com neutros, conforme Modern Web Guidance).
  - Adicionar regras `@media (forced-colors: active)` usando keywords do sistema (`CanvasText`, `Highlight`, `ButtonText`) para bordas e indicadores de seleção.
- `app/static/updater.css`:
  - Alinhar `"JetBrains Mono"` → `var(--font-data)` e fallbacks de cor com os tokens de `style.css`.

## 4. Riscos e Mitigações

- **Risco:** **Baixo** (mudanças puramente visuais em CSS).
- **Atenção:** validar a aparência dos controles nativos de `<audio>` (aba Vozes) e `<select>` no Chrome/Edge com `color-scheme: dark` para assegurar contraste suficiente sobre `--bg` e `--panel`.
- **Fallback:** `color-scheme: dark`, `scrollbar-color` e `color-mix()` degradam de forma graciosa em navegadores antigos sem necessidade de polyfill.

## 5. Critérios de Aceite

- Scrollbars, `<select>` e `<audio>` exibem cromo escuro nativo no Windows (Chrome/Edge).
- Todas as mensagens de tokens, validação do YouTube e alertas de destaque atingem contraste ≥ 4.5:1.
- Teste manual no Modo de Alto Contraste do Windows (ou emulação `forced-colors: active` no DevTools) mantém bordas, abas ativas e foco claramente visíveis.
- `pytest` passa integralmente.

## 6. Perguntas em Aberto

1. Manter o tema estritamente escuro (`color-scheme: dark`) ou há interesse futuro em alternância claro/escuro (`light-dark()`)?
