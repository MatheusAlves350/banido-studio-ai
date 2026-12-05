# M2. Higiene de JavaScript moderno (`legacy-scan`)

> Documento de especificação derivado do plano completo (#102, categoria **C3**, **Fase 1**). **Nenhum código foi alterado.**

## 1. Problema

A varredura estática `modern-web-guidance legacy-scan app/static --json` identificou padrões legados recorrentes no JavaScript da interface (25 apontamentos diretos de JS; o 26º é o listener manual de backdrop em `clip_preview.js`, coberto em **M5**):

1. **22 ocorrências de `element.innerHTML = ""`**: aciona o parser HTML desnecessariamente para limpar containers e é incompatível com Trusted Types. Presente em `clip_preview.js`, `cut_batch.js`, `highlights.js`, `history.js`, `mosaics.js`, `speakers.js`, `state.js`, `status.js`, `thumbnails.js`, `transcript_edit.js`, `transcript.js`, `validation.js` e `videos.js`.
2. **Handlers de `Enter` sem proteção IME** (`app/static/js/events.js:12` e `events.js:27`): interceptam `e.key === "Enter"` nos campos de jogo e contexto da sessão sem verificar `e.isComposing || e.keyCode === 229`, podendo submeter prematuramente durante composição de caracteres/IME.
3. **Cópia manual antes de `.sort()`** (`app/static/guide.js:42`): usa `[...items].sort(...)` em vez do método imutável nativo `items.toSorted(...)`.

## 2. Objetivo

Substituir esses padrões legados por equivalentes nativos modernos, mais seguros e idiomáticos, sem alterar comportamento funcional nem quebrar a arquitetura de scripts clássicos (`tests/test_static_scripts.py`).

## 3. Escopo e Arquivos Afetados

- `app/static/js/events.js`: adicionar guarda `if (e.isComposing || e.keyCode === 229) return;` nos listeners de `keydown` de `#custom-game-input` e `#session-context-input`.
- `app/static/guide.js`: trocar `[...items].sort(...)` por `items.toSorted(...)` em `renderSetup()`.
- `app/static/js/` (`clip_preview.js`, `cut_batch.js`, `highlights.js`, `history.js`, `mosaics.js`, `speakers.js`, `state.js`, `status.js`, `thumbnails.js`, `transcript_edit.js`, `transcript.js`, `validation.js`, `videos.js`): substituir os 22 usos de `*.innerHTML = ""` por `*.replaceChildren()`.

## 4. Riscos e Mitigações

- **Risco:** **Baixo**.
- **Compatibilidade:** `Element.replaceChildren()` e `KeyboardEvent.isComposing` são *Baseline Widely Available*; `Array.prototype.toSorted()` é suportado em Chrome 110+, Edge 110+, Firefox 115+ e Safari 16+ (Baseline).
- **Mitigação:** validar que nenhum trecho depende de side-effects de `innerHTML` e rodar `pytest` + `legacy-scan`.

## 5. Critérios de Aceite

- `pnpx modern-web-guidance@latest legacy-scan app/static --json` reduz de 26 para 1 apontamento (restando apenas o backdrop manual de `clip_preview.js`, tratado em M5).
- `pytest` (incluindo `tests/test_static_scripts.py`) passa integralmente.
- Fluxos de renderização de listas, filtros e envio com `Enter` continuam idênticos.

## 6. Perguntas em Aberto

1. Há interesse em complementar M2 com uma checagem automática opcional no CI rodando `legacy-scan` para evitar regressões futuras?
