# Plano Completo de Modernização de UI/UX — Banido Studio

> Documento de especificação e planejamento. **Nenhum código foi alterado neste PR.**
> Origem: auditoria da interface em `app/static/` com base nas diretrizes do **Modern Web Guidance** (revisão de UI + `legacy-scan`), **atualizado após o merge do PR #101**.

## 1. Resumo Executivo

A interface atual do Banido Studio (“sala de edição” em `app/static/style.css`) tem identidade limpa e funcional, mas ainda reimplementa manualmente padrões que hoje existem nativamente na plataforma Web (modais, popovers, barras de progresso, toasts, confirmações) e contém pontos objetivos de acessibilidade, contraste e manutenção.

Este plano organiza as melhorias em **6 categorias (C1–C6)**, avalia os riscos técnicos e de regressão, documenta as restrições impostas pela suíte de testes (incluindo os novos contratos adicionados no PR #101) e divide a execução futura em **7 especificações independentes (M1–M7)** agrupadas em **5 fases incrementais**.

---

## 2. Restrições Arquiteturais do Projeto (Guardrails)

Qualquer implementação futura derivada deste plano deve respeitar invariantes já verificadas por `pytest`:

1. **Scripts clássicos sem ES Modules (`tests/test_static_scripts.py`)**:
   - `app/static/index.html` não pode conter `type="module"`.
   - A ordem exata de carregamento dos scripts em `app/static/js/` (`ORDEM`) deve ser preservada, sem funções globais duplicadas.
   - Helpers compartilhados devem ficar em `app/static/js/utils.js` ou em script clássico carregado após `js/thumbnails.js`.
2. **Contratos estáticos do Tour (`tests/test_tour.py`)**:
   - `app/static/tour.js` deve manter 4 passos (cada texto ≤ 190 caracteres), as 4 chaves de `DICAS` (`inicio`, `processar`, `vozes`, `publicar`), botão `"Entendi"`, `"Mostrar o tour de novo"`, função `haModalAberto()`, ≥ 3 blocos `try {` para `localStorage` e zero chamadas `fetch(`.
3. **Contrato do Pacote de Publicação (`tests/test_pacote.py`)**:
   - Preservar `id="tab-btn-publicar" aria-controls="tab-publicar"`, `data-pack-copy`, `id="pack-copy-all"` e ausência de `fetch(`/`XMLHttpRequest` em `app/static/pacote.js`.
4. **Contratos de Vozes, Sidebar e Histórico introduzidos no PR #101 (`tests/test_voice_recognition_and_ui_fixes.py`)**:
   - Preservar em `index.html`, `events.js` e `speakers.js`: `id="app-layout"`, `id="app-sidebar"`, `id="btn-toggle-sidebar"`, chave `banido_sidebar_collapsed`, `id="btn-rebuild-voice-bank-sidebar"`, `id="btn-open-voice-cleanup"`, `id="btn-open-voice-cleanup-sidebar"`, `id="btn-execute-voice-cleanup"`, `id="voice-cleanup-modal"`, `async function rebuildVoiceBank()` e `openVoiceCleanupModal`.
   - **Atenção a asserções literais em `app/static/style.css`** (`tests/test_voice_recognition_and_ui_fixes.py:274,278-280,665`): preservar as substrings `.app-layout.sidebar-collapsed .sidebar`, `grid-template-rows: minmax(0, 1fr)`, `.history-log-pane { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden;`, `.history-console { flex: 1; min-height: 0; max-height: none; overflow: auto;` e `.cleanup-lists-grid` (não reformatar essas declarações em múltiplas linhas sem atualizar o teste correspondente).
5. **Aplicação local-first (sem bundler nem CDN obrigatório)**:
   - Recursos fora de *Baseline Widely Available* devem usar **progressive enhancement** (CSS `@supports` e feature detection leve em JS puro), funcionando 100% offline.

---

## 3. Definição das Categorias

| ID | Categoria | Escopo | Especificação |
| :--- | :--- | :--- | :--- |
| **C1** | **Tema, Contraste e UI do Navegador** | `color-scheme: dark` no `:root`; correção de contraste WCAG AA em tokens/validação/destaques; corrigir classe inexistente `.status-pending` usada em `speakers.js:394`; `scrollbar-color`, `::selection`, `color-mix(in oklab, ...)` (incluindo `.cleanup-col-delete`), `@media (forced-colors: active)`; alinhamento de tokens em `updater.css` e `.cleanup-file-name`. | **M1** |
| **C3** | **Higiene de JavaScript Moderno (`legacy-scan`)** | Trocar **28 ocorrências** de `.innerHTML = ""` por `.replaceChildren()` (+6 adicionadas em `speakers.js` no PR #101); guarda IME (`e.isComposing \|\| e.keyCode === 229`) em `events.js:34,49`; trocar `[...items].sort(...)` por `items.toSorted(...)` em `guide.js:42`. | **M2** |
| **C2** | **Semântica, Teclado e Controles Nativos** | Trocar `<div>` clicáveis por `<button>` em `.video-item`, `.history-item` e na nova lista de amigos `#voice-cleanup-friends-pane` (`speakers.js:392-410`); substituir barra de progresso customizada por `<progress>` + `tabular-nums`; melhorar abas (`border-block-end`, sem salto de `font-weight`, `hidden="until-found"` + `beforematch`, fade no scroll); `<details>` animados (`::details-content` + `interpolate-size`). | **M3** |
| **C4** | **Tipografia, `@container` e Performance** | Migrar `font-size` de `px` para `rem` (incluindo `.cleanup-*` do PR #101); `text-wrap: balance`/`pretty`; `100vh` → `100dvh`; `@container` queries nos cards; micro-interações no compositor respeitando `prefers-reduced-motion`; `content-visibility: auto` + `contain-intrinsic-size` em listas longas (`.video-item`, `.history-item`, `.transcript-row`, `.cleanup-file-item`). | **M4** |
| **C5** | **Modais Nativos (`<dialog>`) e Confirmações** | Migrar os **11 modais customizados** (incluindo `#voice-cleanup-modal` do PR #101) para `<dialog>` nativo (`showModal()`, `closedby="any"` + fallback leve, `overscroll-behavior: contain`, `@starting-style` + `transition-behavior: allow-discrete` + `overlay`); substituir as **16 chamadas `confirm()`** por diálogo de confirmação nativo. | **M5** |
| **C6 (p. 1)** | **Toasts Empilháveis e Feedback de Cópia** | Substituir as **79 chamadas `alert()`** (incluindo as 4 novas de `speakers.js` do PR #101) e `.job-end-banner` por região única de toasts empilháveis (`popover="manual"` + `ariaNotify()`/fallback `aria-live`), feedback inline em modais (como `#voice-cleanup-modal`) e diálogo de resumo para relatórios longos (`rebuildVoiceBank`); padronizar botões de copiar com feedback inline (`role="status"` fora do botão). | **M6** |
| **C6 (p. 2)** | **Toggletips de Ajuda (`?`) e Tour Ancorados** | Migrar `#help-popover` para toggletips (`popover="hint"` + `popovertarget` + CSS Anchor Positioning com fallback `@supports`); migrar `tour.js` para `<dialog popover="manual">` ancorado ao alvo e orientado a eventos, tratando o novo estado `.sidebar-collapsed` do PR #101 no Passo 1 do tour. | **M7** |

---

## 4. Avaliação de Risco

| Spec | Categoria | Risco | Impacto UX | Principais riscos técnicos / regressões | Mitigação |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **M1** | C1 — Tema e Contraste | **Baixo** | Alto | Quase zero risco funcional; conferir aparência nativa de `<audio>` e `<select>` com `color-scheme: dark`; definir `.status-pending` faltante em `style.css` (ou trocar por `.status-warn` em `speakers.js`). | Inspeção visual em todas as abas e modais mantendo tokens de `:root`. |
| **M2** | C3 — Higiene JS | **Baixo** | Médio | APIs amplamente suportadas (`replaceChildren`, `toSorted`, `isComposing`); 31 de 32 itens do `legacy-scan` resolvidos aqui (o 32º fica em M5). | Rodar `pytest` + `legacy-scan` para confirmar resolução determinística. |
| **M3** | C2 — Semântica e Controles | **Médio** | Alto | Reset de estilos UA em `<button>` nas 3 listas (`videos.js`, `history.js`, `speakers.js`); `hidden="until-found"` mantém padding se o painel tiver estilo próprio; contrato de `aria-controls` em `test_pacote.py`; atualização de progresso em `js/videos.js`. | Reset explícito em `button.video-item`/`button.history-item`; manter `.tab-panel` sem estilo visual próprio; preservar `aria-controls`; atualizar `js/videos.js` para `<progress>`. |
| **M4** | C4 — Tipografia e Performance | **Baixo–Médio** | Médio–Alto | Conversão `px → rem` (incluindo `.cleanup-*`); asserções literais em `style.css` (`test_voice_recognition_and_ui_fixes.py:274,278-280,665`); `content-visibility: auto` sem `contain-intrinsic-size` calibrado gera pulo de scrollbar. | Escala fiel (`14px → 0.875rem`), preservar as linhas literais checadas nos testes, aplicar `content-visibility: auto` somente em itens de listas longas com `contain-intrinsic-size` e validar navegação via `Tab`. |
| **M5** | C5 — Modais `<dialog>` | **Médio–Alto** | Muito Alto | **11 modais** em 11 pontos (incluindo `#voice-cleanup-modal` do PR #101); `display` não escopado em `dialog[open]` quebra estado fechado; **16 `confirm()`** síncronos passam a `async/await`; `closedby` sem Safari e `overlay` sem Firefox; contratos em `test_tour.py` e `test_voice_recognition_and_ui_fixes.py`. | Helper único em `js/utils.js`; migração em dois lotes (estáticos: `#history-modal`, `#voice-cleanup-modal`, `#settings-modal` + preview → dinâmicos); fallback leve para clique fora; preservar IDs e CSS literais exigidos pelos testes. |
| **M6** | C6 (p. 1) — Toasts e Cópia | **Médio** | Muito Alto | **79 chamadas `alert()`** em 9 arquivos — incluindo alertas dentro de modais abertos (`executeFriendVoiceCleanup`, `settings.js`, `updater.js`) e relatórios longos (`rebuildVoiceBank` com até 15+ linhas). | Classificar mensagens: feedback dentro de modal → status inline no modal; relatório longo (`rebuildVoiceBank`) → `<dialog>` de resumo ou painel expansível; conclusões fora de modal → toast `popover="manual"`; cópia → `role="status"` inline. |
| **M7** | C6 (p. 2) — Popovers e Tour | **Médio–Alto** | Alto | CSS Anchor Positioning sem suporte no Firefox; `popover="hint"` / `interestfor` com suporte limitado; risco de popover ficar em `(0,0)` sem `@supports`; Passo 1 do tour aponta para `#sidebar-obs-label`, que agora pode estar oculto com `.sidebar-collapsed` (PR #101); contratos de `test_tour.py`. | Gatear ancoragem em `@supports (position-area: block-end)`, manter fallback `getBoundingClientRect()` / canto fixo, tratar `sidebar-collapsed` no Passo 1 do tour e converter `popover="hint"` → `"auto"` no `beforetoggle` onde não suportado. |

---

## 5. Plano de Implementação (5 Fases Incrementais)

```mermaid
flowchart LR
    F1["Fase 1: Quick Wins<br/>M1 + M2<br/>Risco: Baixo"] --> F2["Fase 2: Semântica e Layout<br/>M3 + M4<br/>Risco: Baixo-Médio"]
    F2 --> F3["Fase 3: Modais Nativos<br/>M5 (11 modais)<br/>Risco: Médio-Alto"]
    F3 --> F4["Fase 4: Toasts e Cópia<br/>M6 (79 alerts)<br/>Risco: Médio"]
    F4 --> F5["Fase 5: Popovers e Tour<br/>M7<br/>Risco: Médio-Alto"]
```

1. **Fase 1 — Fundação Visual e Higiene JS (`M1` + `M2`)**: retorno visual e técnico imediato, risco mínimo; resolve 31 dos 32 apontamentos do `legacy-scan`, corrige os contrastes que falham WCAG AA e o badge `.status-pending` sem estilo do PR #101.
2. **Fase 2 — Semântica, Teclado, Tipografia e Performance (`M3` + `M4`)**: destrava navegação 100% por teclado (incluindo a lista de amigos do modal de limpeza), barra de progresso semântica, abas pesquisáveis com `Ctrl+F`, `<details>` animados, `rem`, `@container` e `content-visibility: auto`.
3. **Fase 3 — Modais Nativos e Confirmações (`M5`)**: unifica os **11 modais** no Top Layer nativo (`<dialog>`), zera o 32º apontamento do `legacy-scan` (`clip_preview.js`) e remove os **16 `confirm()`** bloqueantes.
4. **Fase 4 — Toasts Empilháveis e Botões de Copiar (`M6`)**: elimina os **79 `alert()`** bloqueantes, separa feedbacks dentro de modais / relatórios longos / toasts e unifica avisos de conclusão/desligamento sem sobreposição de `bottom: 72px`.
5. **Fase 5 — Toggletips `?` e Tour Ancorados (`M7`)**: elimina cálculos manuais de posição em navegadores modernos, remove o polling `setInterval(verificar, 1500)` do tour e trata `.sidebar-collapsed` no Passo 1.

---

## 6. Especificações Derivadas (1 PR por Modificação)

Cada modificação abaixo possui seu próprio PR de especificação baseado neste plano:

- **M1**: `docs/especificacoes/M1-tema-contraste-ui-navegador.md`
- **M2**: `docs/especificacoes/M2-higiene-js-moderno.md`
- **M3**: `docs/especificacoes/M3-semantica-teclado-controles-nativos.md`
- **M4**: `docs/especificacoes/M4-tipografia-container-queries-performance.md`
- **M5**: `docs/especificacoes/M5-modais-dialog-e-confirmacoes.md`
- **M6**: `docs/especificacoes/M6-toasts-empilhaveis-e-feedback-copia.md`
- **M7**: `docs/especificacoes/M7-toggletips-e-tour-ancorados.md`

---

## 7. Critérios de Aceite Globais (quando implementado)

- `pytest` 100% verde ao final de cada fase (incluindo `test_voice_recognition_and_ui_fixes.py`).
- `pnpx modern-web-guidance@latest legacy-scan app/static --json` sem regressões (zerado a partir de M5).
- Navegação completa via teclado (`Tab`, setas, `Enter`, `Esc`), contraste WCAG AA (≥ 4.5:1 texto normal / ≥ 3:1 componentes), respeito a `prefers-reduced-motion` e `forced-colors`.
- Zero dependências externas novas, zero `type="module"`, funcionamento 100% offline.

---

## 8. Perguntas em Aberto

1. A política de navegadores-alvo será **progressive enhancement sem polyfills externos** (foco em Chrome/Edge atualizados no Windows, com degradação limpa em Firefox/Safari)?
2. Aprovando o plano, deseja iniciar a implementação pela **Fase 1 (`M1` + `M2`)** antes de avançar para os 11 modais (`M5`) e toasts (`M6`)?
