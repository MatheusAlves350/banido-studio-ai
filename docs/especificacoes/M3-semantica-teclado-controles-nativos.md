# M3. Semântica nativa, teclado, `<progress>`, abas e `<details>`

> Documento de especificação derivado do plano completo (#102, categoria **C2**, **Fase 2**), **atualizado após o merge do PR #101**. **Nenhum código foi alterado.**

## 1. Problema

1. **Três listas inacessíveis por teclado**:
   - `.video-item` (`app/static/js/videos.js:187-212`);
   - `.history-item` no Histórico (`app/static/js/history.js:33-51`);
   - `.history-item` na lista de pastas de amigos do modal `#voice-cleanup-modal` (`app/static/js/speakers.js:392-410`, introduzida no PR #101).
   Todas são renderizadas como `<div>` com listener de `click`, sem `<button>` nem foco por teclado — usuários que navegam com `Tab`/`Enter` não conseguem selecionar gravações, jobs do histórico nem pastas de amigos para limpeza.
2. **Barra de progresso sem semântica**: `app/static/index.html:219-221` usa `<div class="progress-bar-bg"><div class="progress-bar-fill">`, sem `role="progressbar"` nem valores acessíveis; `#progress-pct` e contadores não usam `font-variant-numeric: tabular-nums`, causando tremulação lateral durante atualizações.
3. **Abas de resultado (`index.html:262-270`, `style.css:556-596`, `guide.js:77-103`)**:
   - O indicador ativo `::after` usa `background` (desaparece no Modo de Alto Contraste do Windows).
   - Alternar `font-weight: 500 → 600` na aba selecionada gera deslocamento horizontal das abas vizinhas.
   - Falta suporte a `Home`/`End`, indicação visual de overflow no scroll horizontal e busca nativa da página (`Ctrl+F`) em abas fechadas.
4. **Disclosures inconsistentes e sem animação**: `sidebar-batch` (agora com os 3 botões de lote após o PR #101), `.advanced` e `#error-tech` já usam `<details>`, mas abrem/fecham bruscamente; enquanto `#transcript-explorer-body` e `#console-output` ainda alternam `style.display` manualmente via JS.

## 2. Objetivo

Adotar controles nativos e padrões acessíveis recomendados pelo **Modern Web Guidance** para navegação por teclado, progresso, abas e painéis expansíveis, preservando 100% dos contratos dos testes (`tests/test_pacote.py`, `tests/test_static_scripts.py`, `tests/test_voice_recognition_and_ui_fixes.py`).

## 3. Escopo e Arquivos Afetados

- `app/static/js/videos.js`, `app/static/js/history.js` e `app/static/js/speakers.js`:
  - Trocar `.video-item` (`videos.js`) e `.history-item` (`history.js` e `#voice-cleanup-friends-pane` em `speakers.js:392-410`) de `<div>` para `<button type="button">` com `aria-current="true"` no item selecionado.
  - Em `videos.js:376`, atualizar o elemento `<progress>` (`progress.value = pct`, removendo `value` para estado indeterminado) em vez de `style.width`.
- `app/static/index.html`:
  - Substituir `.progress-bar-bg`/`.progress-bar-fill` por `<progress id="progress-bar" max="100" value="0" aria-labelledby="progress-msg">`.
  - Trocar `hidden` nos painéis `.tab-panel` inativos por `hidden="until-found"` (mantendo `aria-controls="tab-publicar"` conforme exigido por `tests/test_pacote.py`).
  - Preservar intacto o toggle do menu lateral adicionado no PR #101 (`#app-layout`, `#app-sidebar`, `#btn-toggle-sidebar` com `aria-expanded` e `aria-controls`).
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
  - `button.video-item` e `button.history-item` herdam `text-align: center` e bordas padrão sem reset explícito; a delegação `e.target.closest(".video-item")` em `guide.js:183` continua válida mantendo a classe.
  - `hidden="until-found"` não usa `display: none`; os `.tab-panel` não devem ter padding, borda ou fundo próprio (o estilo permanece nos `.card` internos).
  - `tests/test_pacote.py:14` exige literalmente `id="tab-btn-publicar" aria-controls="tab-publicar"` — manter `aria-controls` intacto.
  - Preservar as regras literais do CSS do histórico e da sidebar checadas em `tests/test_voice_recognition_and_ui_fixes.py:274,278-280`.
- **Fallbacks:** `hidden="until-found"`, `interpolate-size` e `animation-timeline: scroll()` degradam de forma graciosa em navegadores sem suporte.

## 5. Critérios de Aceite

- Lista de gravações, lista do histórico e lista de pastas de amigos na limpeza de vozes são 100% navegáveis e acionáveis via `Tab` + `Enter`/`Space`.
- `<progress>` comunica valor atual ao leitor de tela e exibe estado indeterminado quando aplicável.
- `Ctrl+F` encontra texto em abas inativas no Chrome/Edge e ativa automaticamente a aba correspondente.
- Indicador de aba ativa permanece visível em `forced-colors: active` e não causa salto horizontal ao trocar de aba.
- `pytest` (incluindo `test_pacote.py` e `test_voice_recognition_and_ui_fixes.py`) passa integralmente.

## 6. Perguntas em Aberto

1. Deseja manter o botão separado "Abrir busca" na aba Legenda ou convertê-lo para `<details>` nativo (reduzindo JS manual em `events.js`)?
2. Em telas estreitas (`<= 820px`), deseja manter o comportamento atual de recolher a sidebar (`.sidebar-collapsed`) ou evoluí-lo futuramente para um `navigation-drawer` deslizante?
