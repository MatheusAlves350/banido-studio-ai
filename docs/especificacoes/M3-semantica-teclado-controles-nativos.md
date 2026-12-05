# M3. Semântica nativa, teclado, `<progress>`, abas e `<details>`

> Documento de especificação derivado do plano completo (#102, categoria **C2**, **Fase 2**). **Nenhum código foi alterado.**

## 1. Problema

1. **Listas inacessíveis por teclado**: `.video-item` (`app/static/js/videos.js:187-212`) e `.history-item` (`app/static/js/history.js:33-51`) são renderizados como `<div>` com listener de `click`, sem `<button>` nem foco por teclado — usuários que navegam com `Tab`/`Enter` não conseguem selecionar gravações nem itens do histórico.
2. **Barra de progresso sem semântica**: `app/static/index.html:204-206` usa `<div class="progress-bar-bg"><div class="progress-bar-fill">`, sem `role="progressbar"` nem valores acessíveis; `#progress-pct` e contadores não usam `font-variant-numeric: tabular-nums`, causando tremulação lateral durante atualizações.
3. **Abas de resultado (`index.html:247-255`, `style.css:553-593`, `guide.js:77-103`)**:
   - O indicador ativo `::after` usa `background` (desaparece no Modo de Alto Contraste do Windows).
   - Alternar `font-weight: 500 → 600` na aba selecionada gera deslocamento horizontal das abas vizinhas.
   - Falta suporte a `Home`/`End`, indicação visual de overflow no scroll horizontal e busca nativa da página (`Ctrl+F`) em abas fechadas.
4. **Disclosures inconsistentes e sem animação**: `sidebar-batch`, `.advanced` e `#error-tech` já usam `<details>`, mas abrem/fecham bruscamente; enquanto `#transcript-explorer-body` e `#console-output` ainda alternam `style.display` manualmente via JS.

## 2. Objetivo

Adotar controles nativos e padrões acessíveis recomendados pelo **Modern Web Guidance** para navegação por teclado, progresso, abas e painéis expansíveis, preservando 100% dos contratos dos testes (`tests/test_pacote.py`, `tests/test_static_scripts.py`).

## 3. Escopo e Arquivos Afetados

- `app/static/js/videos.js` e `app/static/js/history.js`:
  - Trocar `.video-item` e `.history-item` de `<div>` para `<button type="button">` com `aria-current="true"` no item selecionado.
  - Em `videos.js:375`, atualizar o elemento `<progress>` (`progress.value = pct`, removendo `value` para estado indeterminado) em vez de `style.width`.
- `app/static/index.html`:
  - Substituir `.progress-bar-bg`/`.progress-bar-fill` por `<progress id="progress-bar" max="100" value="0" aria-labelledby="progress-msg">`.
  - Trocar `hidden` nos painéis `.tab-panel` inativos por `hidden="until-found"` (mantendo `aria-controls="tab-publicar"` conforme exigido por `tests/test_pacote.py`).
  - Avaliar migrar os toggles manuais `#transcript-explorer-body` e `#console-output` para `<details>` nativos.
- `app/static/guide.js`:
  - Em `setupTabs()`, adicionar teclas `Home`/`End`, `scrollIntoView({ block: 'nearest', inline: 'nearest' })` e listener `beforematch` para ativar a aba correspondente quando o `Ctrl+F` encontrar texto em um painel fechado.
- `app/static/style.css`:
  - Reset explícito para `button.video-item` e `button.history-item` (largura 100%, `text-align: left`, borda/fundo corretos).
  - Estilização customizada do `<progress>` (`appearance: none`, `::-webkit-progress-bar`, `::-webkit-progress-value`, `::-moz-progress-bar` em regras separadas, estado `:indeterminate` com `container-type: inline-size` e `cqi`), mais `font-variant-numeric: tabular-nums` em `#progress-pct`, `.chapter-ts`, `.topic-ts` e contadores.
  - Abas: trocar `background` do `::after` por `border-block-end: 3px solid var(--accent)`, evitar variação de `font-weight` na aba selecionada, adicionar `scroll-snap-type: inline proximity` e fade nas bordas via `@property` + `animation-timeline: scroll(self inline)` (progressive enhancement).
  - Animar `details::details-content` com `interpolate-size: allow-keywords` e `transition-behavior: allow-discrete` dentro de `@media (prefers-reduced-motion: no-preference)`.

## 4. Riscos e Mitigações

- **Risco:** **Médio**.
- **Pontos de atenção:**
  - `button.video-item` herda `text-align: center` e bordas padrão se não houver reset cuidadoso; delegação `e.target.closest(".video-item")` em `guide.js:183` continua válida mantendo a classe.
  - `hidden="until-found"` não usa `display: none`; os `.tab-panel` não devem ter padding, borda ou fundo próprio (o estilo permanece nos `.card` internos).
  - `tests/test_pacote.py:14` verifica literalmente `id="tab-btn-publicar" aria-controls="tab-publicar"` — manter `aria-controls` intacto.
- **Fallbacks:** `hidden="until-found"`, `interpolate-size` e `animation-timeline: scroll()` degradam de forma totalmente graciosa em navegadores sem suporte (comportamento instantâneo / `hidden` simples).

## 5. Critérios de Aceite

- Toda a lista de gravações e a lista do histórico são navegáveis e acionáveis via `Tab` + `Enter`/`Space`.
- `<progress>` comunica valor atual ao leitor de tela e exibe estado indeterminado quando aplicável.
- `Ctrl+F` encontra texto em abas inativas no Chrome/Edge e ativa automaticamente a aba correspondente.
- Indicador de aba ativa permanece visível em `forced-colors: active` e não causa salto horizontal ao trocar de aba.
- `pytest` (incluindo `test_pacote.py`) passa integralmente.

## 6. Perguntas em Aberto

1. Deseja manter o botão separado "Abrir busca" na aba Legenda ou convertê-lo para `<details>` nativo (reduzindo JS manual em `events.js`)?
