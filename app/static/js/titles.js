// Estilos de título e botões "Mais curto" / "Outro tom" (B9). Os cinco títulos vêm nesta ordem.
const TITLE_STYLE_LABELS = ["Engraçado", "Curioso", "Direto", "Livre", "Livre"];

async function regenerateTitle(index, mode, button) {
    const status = document.getElementById("title-regen-status");
    if (!activeVideoId) return;
    const engine = document.getElementById("select-engine").value || "gemini";
    const modelSel = document.getElementById("select-active-model");
    const model = modelSel ? modelSel.value : "";
    if (status) status.textContent = "Pedindo um novo título à IA...";
    if (button) button.disabled = true;
    try {
        await apiJson(`/api/titles/regenerate/${activeVideoId}`, {
            method: "POST",
            body: { index, mode, engine, model }
        });
        if (status) status.textContent = "Título atualizado.";
        await fetchVideoDetails(activeVideoId, true);
    } catch (e) {
        const msg = formatApiError(e, "Não foi possível refazer o título agora.");
        if (status) status.textContent = msg;
        showToast("Não foi possível refazer o título: " + msg, { kind: "error" });
    } finally {
        if (button) button.disabled = false;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const list = document.getElementById("title-options-list");
    if (!list) return;
    list.addEventListener("click", (ev) => {
        const btn = ev.target.closest("button[data-title-action]");
        if (!btn) return;
        ev.preventDefault();
        ev.stopPropagation();
        regenerateTitle(parseInt(btn.dataset.titleIndex, 10), btn.dataset.titleAction, btn);
    });
});
