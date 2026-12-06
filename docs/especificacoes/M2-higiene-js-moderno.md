# M2. Higiene de JavaScript moderno (`legacy-scan`)

> Documento de especificação derivado do plano completo (#102, categoria **C3**, **Fase 1**), **atualizado após o merge do PR #101**. **Nenhum código foi alterado.**

## 1. Problema

A varredura estática `modern-web-guidance legacy-scan app/static --json` (reexecutada após o PR #101) identificou **32 apontamentos** de padrões legados no JavaScript da interface — **31 diretos de higiene JS** (o 32º é o listener manual de backdrop em `clip_preview.js:189`, coberto em **M5**):

1. **28 ocorrências de `element.innerHTML = ""`** (+6 introduzidas no PR #101 em `app/static/js/speakers.js:379,384,385,386,437,474`): aciona o parser HTML desnecessariamente para limpar containers e é incompatível com Trusted Types. Presente em `clip_preview.js`, `cut_batch.js`, `highlights.js`, `history.js`, `mosaics.js`, `speakers.js`, `state.js`, `status.js`, `thumbnails.js`, `transcript_edit.js`, `transcript.js`, `validation.js` e `videos.js`.
2. **Handlers de `Enter` sem proteção IME** (`app/static/js/events.js:34` e `events.js:49`, deslocados após o PR #101): interceptam `e.key === "Enter"` nos campos de jogo e contexto da sessão sem verificar `e.isComposing || e.keyCode === 229`, podendo submeter prematuramente durante composição de caracteres/IME.
3. **Cópia manual antes de `.sort()`** (`app/static/guide.js:42`): usa `[...items].sort(...)` em vez do método imutável nativo `items.toSorted(...)`.

## 2. Objetivo

Substituir esses padrões legados por equivalentes nativos modernos, mais seguros e idiomáticos, sem alterar comportamento funcional nem quebrar a arquitetura de scripts clássicos (`tests/test_static_scripts.py`) ou os contratos de `tests/test_voice_recognition_and_ui_fixes.py`.

## 3. Escopo e Arquivos Afetados

- `app/static/js/events.js`: adicionar guarda `if (e.isComposing || e.keyCode === 229) return;` nos listeners de `keydown` de `#custom-game-input` (linha 34) e `#session-context-input` (linha 49).
- `app/static/guide.js`: trocar `[...items].sort(...)` por `items.toSorted(...)` em `renderSetup()` (linha 42).
- `app/static/js/` (`clip_preview.js`, `cut_batch.js`, `highlights.js`, `history.js`, `mosaics.js`, `speakers.js` incluindo `renderVoiceCleanupModal()`, `state.js`, `status.js`, `thumbnails.js`, `transcript_edit.js`, `transcript.js`, `validation.js`, `videos.js`): substituir os **28 usos** de `*.innerHTML = ""` por `*.replaceChildren()`.

## 4. Riscos e Mitigações

- **Risco:** **Baixo**.
- **Compatibilidade:** `Element.replaceChildren()` e `KeyboardEvent.isComposing` são *Baseline Widely Available*; `Array.prototype.toSorted()` é suportado em Chrome 110+, Edge 110+, Firefox 115+ e Safari 16+ (Baseline).
- **Mitigação:** validar que nenhum trecho depende de side-effects de `innerHTML` e rodar `pytest` + `legacy-scan`.

## 5. Critérios de Aceite

- `pnpx modern-web-guidance@latest legacy-scan app/static --json` reduz de **32 para 1 apontamento** (restando apenas o backdrop manual de `clip_preview.js:189`, tratado em M5).
- `pytest` (incluindo `tests/test_static_scripts.py` e `tests/test_voice_recognition_and_ui_fixes.py`) passa integralmente.
- Fluxos de renderização de listas (incluindo o modal de limpeza de vozes), filtros e envio com `Enter` continuam idênticos.

## 6. Perguntas em Aberto

1. Há interesse em complementar M2 com uma checagem automática opcional no CI rodando `legacy-scan` para evitar regressões futuras?
