# Plano Completo de Modernização de UI/UX — Banido Studio

> Documento de especificação e planejamento. **Nenhum código foi alterado neste PR.**
> Origem: auditoria da interface em `app/static/` com base nas diretrizes do **Modern Web Guidance** (revisão de UI + `legacy-scan`).

## 1. Resumo Executivo

A interface atual do Banido Studio (“sala de edição” em `app/static/style.css`) tem identidade limpa e funcional, mas ainda reimplementa manualmente padrões que hoje existem nativamente na plataforma Web (modais, popovers, barras de progresso, toasts, confirmações) e contém pontos objetivos de acessibilidade, contraste e manutenção.

Este plano organiza as melhorias em **6 categorias (C1–C6)**, avalia os riscos técnicos e de regressão, documenta as restrições impostas pela suíte de testes e divide a execução futura em **7 especificações independentes (M1–M7)** agrupadas em **5 fases incrementais**.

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
4. **Aplicação local-first (sem bundler nem CDN obrigatório)**:
   - Recursos fora de *Baseline Widely Available* devem usar **progressive enhancement** (CSS `@supports` e feature detection leve em JS puro), funcionando 100% offline.

---

## 3. Definição das Categorias

| ID | Categoria | Escopo | Especificação |
| :--- | :--- | :--- | :--- |
| **C1** | **Tema, Contraste e UI do Navegador** | `color-scheme: dark` no `:root`; correção de contraste WCAG AA em tokens/validação/destaques; `scrollbar-color`, `::selection`, `color-mix(in oklab, ...)`, `@media (forced-colors: active)`; alinhamento de tokens em `updater.css`. | **M1** |
| **C3** | **Higiene de JavaScript Moderno (`legacy-scan`)** | Trocar 22 ocorrências de `.innerHTML = ""` por `.replaceChildren()`; guarda IME (`e.isComposing \|\| e.keyCode === 229`) nos handlers de `Enter`; trocar `[...items].sort(...)` por `items.toSorted(...)`. | **M2** |
| **C2** | **Semântica, Teclado e Controles Nativos** | Trocar `<div>` clicáveis por `<button>` em `.video-item` e `.history-item`; substituir barra de progresso customizada por `<progress>` + `tabular-nums`; melhorar abas (`border-block-end`, sem salto de `font-weight`, `hidden="until-found"` + `beforematch`, fade no scroll); `<details>` animados (`::details-content` + `interpolate-size`). | **M3** |
| **C4** | **Tipografia, `@container` e Performance** | Migrar `font-size` de `px` para `rem`; `text-wrap: balance`/`pretty`; `100vh` → `100dvh`; `@container` queries nos cards; micro-interações no compositor respeitando `prefers-reduced-motion`; `content-visibility: auto` + `contain-intrinsic-size` em listas longas. | **M4** |
| **C5** | **Modais Nativos (`<dialog>`) e Confirmações** | Migrar os 10 modais customizados (`.modal-overlay`) para `<dialog>` nativo (`showModal()`, `closedby="any"` + fallback leve, `overscroll-behavior: contain`, `@starting-style` + `transition-behavior: allow-discrete` + `overlay`); substituir `confirm()` destrutivos por diálogo de confirmação nativo. | **M5** |
| **C6 (p. 1)** | **Toasts Empilháveis e Feedback de Cópia** | Substituir ~55 `alert()` e `.job-end-banner` por região única de toasts empilháveis (`popover="manual"` + `ariaNotify()`/fallback `aria-live`); padronizar botões de copiar com feedback inline (`role="status"` fora do botão). | **M6** |
| **C6 (p. 2)** | **Toggletips de Ajuda (`?`) e Tour Ancorados** | Migrar `#help-popover` para toggletips (`popover="hint"` + `popovertarget` + CSS Anchor Positioning com fallback `@supports`); migrar `tour.js` para `<dialog popover="manual">` ancorado ao alvo e orientado a eventos. | **M7** |

---

## 4. Avaliação de Risco

| Spec | Categoria | Risco | Impacto UX | Principais riscos técnicos / regressões | Mitigação |
| :--- | :--- | :---: | :---: | :--- | :--- |
| **M1** | C1 — Tema e Contraste | **Baixo** | Alto | Quase zero risco funcional; conferir aparência nativa de `<audio>` e `<select>` com `color-scheme: dark` no Chrome/Edge. | Inspeção visual em todas as abas e modais mantendo tokens de `:root`. |
| **M2** | C3 — Higiene JS | **Baixo** | Médio | APIs amplamente suportadas (`replaceChildren`, `toSorted`, `isComposing`); risco mínimo. | Rodar `pytest` + `legacy-scan` para confirmar resolução determinística. |
| **M3** | C2 — Semântica e Controles | **Médio** | Alto | Reset de estilos UA em `<button>` nas listas; `hidden="until-found"` mantém padding se o próprio painel tiver estilo; contrato de `aria-controls` em `test_pacote.py`; atualização de progresso em `js/videos.js`. | Reset explícito em `button.video-item`/`button.history-item`; manter `.tab-panel` sem estilo visual próprio; preservar `aria-controls`; atualizar `js/videos.js` para `<progress>`. |
| **M4** | C4 — Tipografia e Performance | **Baixo–Médio** | Médio–Alto | Conversão `px → rem` pode variar ligeiramente espaçamentos; `content-visibility: auto` sem `contain-intrinsic-size` calibrado gera pulo de scrollbar ou quebra navegação sequencial por teclado se aplicado acima da dobra. | Escala fiel (`14px → 0.875rem`), aplicar `content-visibility: auto` somente em itens de listas longas com `contain-intrinsic-size` e validar navegação via `Tab`. |
| **M5** | C5 — Modais `<dialog>` | **Médio–Alto** | Muito Alto | 10 modais em 10 arquivos JS; `display` não escopado em `dialog[open]` quebra estado fechado; `confirm()` síncrono passa a `async/await`; `closedby` sem Safari e `overlay` sem Firefox; `haModalAberto()` em `tour.js`. | Helper único em `js/utils.js`; migração em dois lotes (estáticos → dinâmicos); fallback leve para clique fora; atualizar `haModalAberto()` mantendo o nome da função. |
| **M6** | C6 (p. 1) — Toasts e Cópia | **Médio** | Muito Alto | ~55 chamadas `alert()` em 7 arquivos — risco de transformar erro crítico de formulário em toast transitório. | Classificar mensagens: erro de campo → inline; conclusão/cópia → toast ou `role="status"` inline; aviso persistente → toast sem auto-fechar. |
| **M7** | C6 (p. 2) — Popovers e Tour | **Médio–Alto** | Alto | CSS Anchor Positioning sem suporte no Firefox; `popover="hint"` / `interestfor` com suporte limitado; risco de popover ficar em `(0,0)` se `inset: auto` não estiver dentro de `@supports`; contratos estritos de `test_tour.py`. | Gatear ancoragem em `@supports (position-area: block-end)`, manter fallback `getBoundingClientRect()` / canto fixo e converter `popover="hint"` → `"auto"` no `beforetoggle` onde não suportado. |

---

## 5. Plano de Implementação (5 Fases Incrementais)

```mermaid
flowchart LR
    F1["Fase 1: Quick Wins<br/>M1 + M2<br/>Risco: Baixo"] --> F2["Fase 2: Semântica e Layout<br/>M3 + M4<br/>Risco: Baixo-Médio"]
    F2 --> F3["Fase 3: Modais Nativos<br/>M5<br/>Risco: Médio-Alto"]
    F3 --> F4["Fase 4: Toasts e Cópia<br/>M6<br/>Risco: Médio"]
    F4 --> F5["Fase 5: Popovers e Tour<br/>M7<br/>Risco: Médio-Alto"]
```

1. **Fase 1 — Fundação Visual e Higiene JS (`M1` + `M2`)**: retorno visual e técnico imediato, risco mínimo; resolve 25 dos 26 apontamentos do `legacy-scan` e corrige os contrastes que falham WCAG AA.
2. **Fase 2 — Semântica, Teclado, Tipografia e Performance (`M3` + `M4`)**: destrava navegação 100% por teclado, barra de progresso semântica, abas pesquisáveis com `Ctrl+F`, `<details>` animados, `rem`, `@container` e `content-visibility: auto`.
3. **Fase 3 — Modais Nativos e Confirmações (`M5`)**: unifica os 10 modais no Top Layer nativo (`<dialog>`), zera o 26º apontamento do `legacy-scan` (`clip_preview.js`) e remove os `confirm()` bloqueantes.
4. **Fase 4 — Toasts Empilháveis e Botões de Copiar (`M6`)**: elimina os ~55 `alert()` bloqueantes e unifica avisos de conclusão/desligamento sem sobreposição de `bottom: 72px`.
5. **Fase 5 — Toggletips `?` e Tour Ancorados (`M7`)**: elimina cálculos manuais de posição em navegadores modernos e remove o polling `setInterval(verificar, 1500)` do tour.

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

- `pytest` 100% verde ao final de cada fase.
- `pnpx modern-web-guidance@latest legacy-scan app/static --json` sem regressões (zerado a partir de M5).
- Navegação completa via teclado (`Tab`, setas, `Enter`, `Esc`), contraste WCAG AA (≥ 4.5:1 texto normal / ≥ 3:1 componentes), respeito a `prefers-reduced-motion` e `forced-colors`.
- Zero dependências externas novas, zero `type="module"`, funcionamento 100% offline.

---

## 8. Perguntas em Aberto

1. A política de navegadores-alvo será **progressive enhancement sem polyfills externos** (foco em Chrome/Edge atualizados no Windows, com degradação limpa em Firefox/Safari)?
2. Aprovando o plano, deseja iniciar a implementação pela **Fase 1 (`M1` + `M2`)** antes de avançar para os modais (`M5`) e toasts (`M6`)?
