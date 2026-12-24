// =========================================================================
// GLOSSÁRIO DO GRUPO (apelidos, gírias e nomes que o Whisper costuma errar)
// =========================================================================

let _glossaryBaseline = "";
let _glossaryStatusHint = "Ajuda o Whisper a escrever esses nomes certo na próxima transcrição.";

function clearGlossaryError() {
    const box = document.getElementById("input-glossary");
    if (box) {
        box.classList.remove("is-invalid");
        box.removeAttribute("aria-invalid");
    }
}

async function loadGlossaryEditor() {
    const box = document.getElementById("input-glossary");
    const feedback = document.getElementById("glossary-feedback");
    if (!box) return;
    clearGlossaryError();
    try {
        const res = await fetch("/api/glossary");
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        box.value = (data.terms || []).join("\n");
        _glossaryBaseline = box.value;
        _glossaryStatusHint = `${data.count} de ${data.max_terms} termos.`;
        if (feedback) feedback.textContent = _glossaryStatusHint;
    } catch (e) {
        console.error("Erro ao carregar o glossário:", e);
        if (feedback) feedback.innerHTML = `<span class="text-error">Erro ao carregar o glossário: ${escapeHtml(e.message)}</span>`;
    }
    window.BanidoSettings?.updateDirtyState?.();
}

function getGlossaryDirtyCount() {
    const box = document.getElementById("input-glossary");
    if (!box) return 0;
    return box.value !== _glossaryBaseline ? 1 : 0;
}

function resetGlossaryEditor() {
    const box = document.getElementById("input-glossary");
    const feedback = document.getElementById("glossary-feedback");
    if (box) box.value = _glossaryBaseline;
    clearGlossaryError();
    if (feedback) feedback.textContent = _glossaryStatusHint;
}

async function saveGlossaryEditor() {
    const box = document.getElementById("input-glossary");
    const feedback = document.getElementById("glossary-feedback");
    if (!box) return { ok: true };
    clearGlossaryError();
    try {
        const res = await fetch("/api/glossary", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: box.value })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        box.value = data.terms.join("\n");
        _glossaryBaseline = box.value;
        _glossaryStatusHint = `Salvo: ${data.count} de ${data.max_terms} termos. Vale a partir da próxima transcrição.`;
        if (feedback) feedback.textContent = _glossaryStatusHint;
        return { ok: true };
    } catch (e) {
        box.classList.add("is-invalid");
        box.setAttribute("aria-invalid", "true");
        if (feedback) feedback.innerHTML = `<span class="text-error">Erro ao salvar o glossário: ${escapeHtml(e.message)}</span>`;
        return { ok: false, message: e.message };
    }
}

document.getElementById("input-glossary")?.addEventListener("input", () => {
    clearGlossaryError();
    window.BanidoSettings?.updateDirtyState?.();
});

window.BanidoGlossarySettings = {
    load: loadGlossaryEditor,
    getDirtyCount: getGlossaryDirtyCount,
    hasChanges: () => getGlossaryDirtyCount() > 0,
    reset: resetGlossaryEditor,
    save: saveGlossaryEditor,
    clearError: clearGlossaryError,
};
