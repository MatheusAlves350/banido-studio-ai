# M6. Toasts empilháveis (`popover="manual"`) e botões de copiar sem `alert()`

> Documento de especificação derivado do plano completo (#102, categoria **C6 — Parte 1**, **Fase 4**). **Nenhum código foi alterado.**

## 1. Problema

1. **~55 chamadas bloqueantes de `window.alert()`**: espalhadas por `js/events.js`, `js/processing.js`, `js/settings.js`, `js/speakers.js`, `js/highlights.js`, `js/cut_batch.js` e `diagnostics.js`. Mesmo ações rotineiras ("Log copiado!", "Descrição copiada!", "Configurações salvas!") interrompem completamente a aba com um popup nativo bloqueante.
2. **Sobreposição de avisos flutuantes**: `.job-end-banner` (`avisos.js:98-110`), `.fila-power-global` (`fila.js`) e `.tour-dica` (`tour.js`) usam `position: fixed` com `bottom: 16px` / `bottom: 72px` hardcoded, podendo colidir entre si e com outros elementos.
3. **Feedback de cópia inconsistente**: `pacote.js` já oferece feedback inline no botão, enquanto `events.js` (log, tags, descrição, capítulos, histórico) e `diagnostics.js` ainda usam `alert()`. Além disso, alterar o texto dentro do próprio `<button>` não é anunciado de forma confiável por leitores de tela.

## 2. Objetivo

- Eliminar todas as chamadas `alert()` não-bloqueantes substituindo-as por toasts empilháveis no Top Layer (`popover="manual"`) ou feedback inline no próprio componente.
- Unificar o gerenciamento de avisos em uma única região acessível (`role="region"`), sem colisões de posicionamento.
- Padronizar todos os botões de copiar com feedback inline acessível (`role="status"` fora do botão).

## 3. Escopo e Arquivos Afetados

- `app/static/index.html`:
  - Adicionar região persistente de notificações (`<div id="toast-region" class="toast-region" role="region" aria-label="Notificações"></div>`) e live region oculta de fallback (`aria-live="polite"`) para navegadores sem `ariaNotify()`.
- `app/static/js/utils.js`:
  - `showToast(message, { kind = "info", persistent = false, durationMs = 5000 })`: cria toast com `popover="manual"` (sem *light-dismiss* acidental), botão explícito de fechar (`popovertargetaction="hide"`), pausa de temporizador enquanto focado, supressão/enfileiramento enquanto houver `dialog:modal` aberto (evitando toasts perdidos atrás de modais) e anúncio via `document.ariaNotify()` com fallback para `aria-live`.
  - `copyWithFeedback(button, text, { okLabel = "Copiado!", failLabel = "Falha ao copiar" })`: usa Async Clipboard API (`navigator.clipboard.writeText`) + fallback síncrono de último recurso, atualiza `<span class="copy-tip" role="status">` **fora do botão** (nunca desabilita o botão durante o feedback; inclui proteção de anúncio repetido no VoiceOver com `\u00A0`).
- `app/static/avisos.js` e `app/static/fila.js`:
  - Integrar `.job-end-banner` (fim de processamento) e o aviso global de desligamento na mesma pilha/região, removendo offsets fixos `bottom: 72px`.
- `app/static/js/events.js`, `diagnostics.js`, `pacote.js`:
  - Padronizar todos os botões de cópia com `copyWithFeedback(...)` (preservando os atributos `data-pack-copy`, `id="pack-copy-all"` e ausência de `fetch(` em `pacote.js` exigidos por `tests/test_pacote.py`).
- `app/static/js/processing.js`, `js/settings.js`, `js/speakers.js`, `js/highlights.js`, `js/cut_batch.js`:
  - Classificar cada `alert()` existente:
    - Validação de campo (ex.: "Informe tempos válidos", "Digite o nome do amigo", "Cole a resposta do Claude") → feedback inline próximo ao controle.
    - Confirmações de ação concluída e erros operacionais → `showToast(...)` (erros e avisos importantes com `persistent: true` para não sumirem antes de serem lidos).
- `app/static/style.css`:
  - Estilizar `.toast-region`, `.toast-item` (com `transition-behavior: allow-discrete` em declaração separada e `prefers-reduced-motion`) e `.copy-tip` (exibido via `opacity`, nunca `display: none`).

## 4. Riscos e Mitigações

- **Risco:** **Médio** (~55 pontos de substituição em 7 arquivos).
- **Pontos de atenção:**
  - Não usar toasts com auto-dismiss curto para erros ou mensagens longas (ex.: caminho de arquivo salvo no corte ou aviso de espaço em disco) — esses devem ser **persistentes** até o usuário fechar ou inline no card.
  - Não exibir toasts enquanto um `<dialog>` modal estiver aberto (o conteúdo fora do modal fica `inert`); dentro de modais (como `#settings-modal`), usar feedback inline no próprio modal (como `#google-key-feedback` / `#glossary-feedback` já fazem).
- **Fallbacks:**
  - `popover="manual"` é *Baseline Newly Available* (Chrome 116+, Edge 116+, Firefox 125+, Safari 17+); fallback leve por atributo `hidden`/posicionamento fixo quando `!Object.hasOwn(HTMLElement.prototype, "popover")`.
  - `ariaNotify()` → fallback automático na `aria-live` region pré-carregada no DOM.

## 5. Critérios de Aceite

- `rg '\balert\(' app/static/` retorna **0 ocorrências**.
- Múltiplos toasts empilham sem se sobrepor e permitem fechamento por mouse e teclado (retornando foco corretamente ao fechar).
- Botões de copiar dão feedback visual e acessível sem travar a tela.
- `pytest` (incluindo `test_pacote.py`, `test_avisos.py` e `test_static_scripts.py`) passa integralmente.

## 6. Perguntas em Aberto

1. Para confirmações de corte exportado (que hoje mostram o caminho do arquivo salvo + verificação), prefere **toast persistente** (com botão "Fechar") ou uma área de status inline dentro do próprio card de Melhores Momentos?
