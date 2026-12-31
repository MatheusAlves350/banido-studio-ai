// Estilos de título e botões "Mais curto" / "Outro tom" (B9). Os cinco títulos vêm nesta ordem.
const TITLE_STYLE_LABELS = ["Engraçado", "Curioso", "Direto", "Livre", "Livre"];

async function regenerateTitle(index, mode, button) {
    const status = document.getElementById("title-regen-status");
    if (!activeVideoId) return;
    const reqVideoId = activeVideoId;
    const engine = document.getElementById("select-engine").value || "gemini";
    const modelSel = document.getElementById("select-active-model");
    const model = modelSel ? modelSel.value : "";
    if (status) status.textContent = "Pedindo um novo título à IA...";
    if (button) button.disabled = true;
    try {
        const res = await apiJson(`/api/titles/regenerate/${reqVideoId}`, {
            method: "POST",
            body: { index, mode, engine, model }
        });
        if (String(reqVideoId) !== String(activeVideoId)) return;
        const options = Array.isArray(res.title_options) ? res.title_options : [];
        const newTitle = (typeof options[index] === "string" ? options[index] : (res.title || "")).trim();
        const curVideo = Array.isArray(allVideos) ? allVideos.find(v => String(v.id) === String(reqVideoId)) : null;
        if (curVideo && curVideo.data && options.length) {
            curVideo.data.title_options = options;
        }

        const list = document.getElementById("title-options-list");
        const items = list ? list.querySelectorAll(".title-option-item") : [];
        const targetItem = items[index];
        if (targetItem && newTitle) {
            const radio = targetItem.querySelector('input[type="radio"]');
            const wasSelected = Boolean(radio && radio.checked);
            if (radio) radio.value = newTitle;
            const textEl = targetItem.querySelector(".title-option-text");
            if (textEl) {
                const styleLabel = TITLE_STYLE_LABELS[index] || "";
                textEl.replaceChildren();
                if (styleLabel) {
                    const tagSpan = document.createElement("span");
                    tagSpan.className = "title-style-tag";
                    tagSpan.textContent = styleLabel;
                    textEl.appendChild(tagSpan);
                    textEl.appendChild(document.createTextNode(" "));
                }
                textEl.appendChild(document.createTextNode(newTitle));
            }
            if (typeof targetItem.querySelectorAll === "function") {
                targetItem.querySelectorAll("button[data-title-action]").forEach((actionBtn) => {
                    const action = actionBtn.dataset?.titleAction;
                    if (action === "shorter") {
                        actionBtn.setAttribute?.("aria-label", `Mais curto: ${newTitle}`);
                    } else if (action === "other_tone") {
                        actionBtn.setAttribute?.("aria-label", `Outro tom: ${newTitle}`);
                    }
                });
            }
            if (wasSelected) {
                const titleInput = document.getElementById("custom-title-input");
                if (titleInput) {
                    titleInput.value = newTitle;
                    titleInput.dispatchEvent(new Event("input", { bubbles: true }));
                }
            }
        }
        if (status) status.textContent = "Título atualizado.";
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
