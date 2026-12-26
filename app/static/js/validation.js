// Validador de metadados do YouTube (B4): mostra avisos sobre título, descrição, tags e capítulos.
let validationTimer = null;

function scheduleMetadataValidation() {
    clearTimeout(validationTimer);
    validationTimer = setTimeout(() => refreshMetadataValidation(), 350);
}

async function refreshMetadataValidation(videoId) {
    const box = document.getElementById("yt-validation");
    if (!box) return;
    const id = videoId || activeVideoId;
    if (!id) {
        box.hidden = true;
        return;
    }
    const titleInput = document.getElementById("custom-title-input");
    const descInput = document.getElementById("pack-desc");
    const tagsInput = document.getElementById("pack-tags");
    const chaptersInput = document.getElementById("pack-chapters");
    const payload = {
        title: titleInput ? titleInput.value.trim() : "",
    };
    if (descInput) payload.youtube_description = descInput.value;
    if (tagsInput) payload.youtube_tags_csv = tagsInput.value;
    if (chaptersInput) payload.chapters_text = chaptersInput.value;

    try {
        const d = await apiJson(`/api/validate-metadata/${id}`, {
            method: "POST",
            body: payload,
        });
        if (String(id) !== String(activeVideoId)) return;
        box.replaceChildren();
        if (!d.issues.length) {
            box.className = "validation-box validation-ok";
            box.textContent = "Título, descrição, tags e capítulos estão dentro das regras do YouTube.";
            box.hidden = false;
            return;
        }
        box.className = "validation-box " + (d.ok ? "validation-warn" : "validation-error");
        const list = document.createElement("ul");
        d.issues.forEach(i => {
            const li = document.createElement("li");
            li.textContent = (i.level === "erro" ? "Corrigir: " : "Atenção: ") + i.message;
            list.appendChild(li);
        });
        box.appendChild(list);
        box.hidden = false;
    } catch (e) {
        console.error("Erro ao validar metadados:", e);
        box.hidden = true;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    for (const fieldId of ["custom-title-input", "pack-desc", "pack-tags", "pack-chapters"]) {
        const el = document.getElementById(fieldId);
        if (el) {
            el.addEventListener("input", scheduleMetadataValidation);
        }
    }
});
