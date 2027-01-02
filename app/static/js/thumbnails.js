// Sugestão de miniatura (B6): quadros 1280x720 nos picos de hype e dois textos curtos para escolher.
const SAFE_THUMBNAIL_URL_RE = /^\/mosaics\/[A-Za-z0-9._-]+$/;
let _thumbnailRequestSeq = 0;

function isSafeThumbnailUrl(url) {
    return typeof url === "string"
        && SAFE_THUMBNAIL_URL_RE.test(url)
        && !url.includes("..")
        && url !== "/mosaics/.";
}

function resetThumbnailState() {
    _thumbnailRequestSeq += 1;
    const grid = document.getElementById("thumbnail-grid");
    const texts = document.getElementById("thumbnail-texts");
    const status = document.getElementById("thumbnail-status");
    const btn = document.getElementById("btn-suggest-thumbnails");
    if (grid) grid.replaceChildren();
    if (texts) texts.replaceChildren();
    if (status) status.textContent = "";
    if (btn) btn.disabled = false;
}

function renderThumbnails(t) {
    const grid = document.getElementById("thumbnail-grid");
    const texts = document.getElementById("thumbnail-texts");
    const status = document.getElementById("thumbnail-status");
    if (status) status.textContent = "";
    if (!grid || !texts) return;
    grid.replaceChildren();
    texts.replaceChildren();
    if (!t || typeof t !== "object") return;
    (Array.isArray(t.frames) ? t.frames : []).forEach(f => {
        if (!f || typeof f !== "object" || !isSafeThumbnailUrl(f.url)) return;
        const timeLabel = typeof f.time_label === "string" ? f.time_label : "";
        const name = typeof f.name === "string" ? f.name : "";
        const isManual = f.source === "manual";
        const fig = document.createElement("figure");
        fig.className = isManual ? "thumbnail-item thumbnail-item-manual" : "thumbnail-item";
        const img = document.createElement("img");
        img.src = `${f.url}?t=${Date.now()}`;
        img.alt = isManual ? `Quadro manual de ${timeLabel}` : `Quadro de ${timeLabel}`;
        img.loading = "lazy";
        const cap = document.createElement("figcaption");
        const a = document.createElement("a");
        a.href = f.url;
        a.download = name;
        a.textContent = "Baixar";
        if (isManual) {
            const badge = document.createElement("span");
            badge.className = "thumbnail-source-badge";
            badge.textContent = "Manual";
            cap.append(`${timeLabel} · `, badge, " · ", a);
        } else {
            cap.append(`${timeLabel} · `, a);
        }
        fig.append(img, cap);
        grid.appendChild(fig);
    });
    (Array.isArray(t.texts) ? t.texts : []).forEach((txt, i) => {
        if (typeof txt !== "string") return;
        const onCopyClick = async (ev, targetBtn) => {
            ev.preventDefault();
            if (typeof copyWithFeedback === "function") {
                await copyWithFeedback(targetBtn, txt, { okLabel: "Copiado!", failLabel: "Selecione e copie" });
            } else {
                try { await navigator.clipboard.writeText(txt); targetBtn.textContent = "Copiado"; } catch (_) { targetBtn.textContent = "Selecione e copie"; }
                setTimeout(() => { targetBtn.textContent = "Copiar"; }, 1500);
            }
        };
        const copyAriaLabel = `Copiar texto de miniatura: ${txt}`;

        if (typeof createRadioActionRow === "function") {
            const item = createRadioActionRow({
                idPrefix: "thumbnail-text",
                name: "thumbnail-text",
                value: txt,
                checked: i === 0,
                labelText: txt,
                rowClass: "thumbnail-text-option",
                actions: [
                    {
                        label: "Copiar",
                        className: "btn-secondary btn-sm",
                        ariaLabel: copyAriaLabel,
                        onClick: onCopyClick,
                    },
                ],
            });
            if (item) {
                texts.appendChild(item.row);
            }
            return;
        }

        const radioId = `thumbnail-text-${i + 1}`;
        const row = document.createElement("div");
        row.className = "radio-action-row thumbnail-text-option";
        const label = document.createElement("label");
        label.className = "radio-action-label";
        label.htmlFor = radioId;
        const radio = document.createElement("input");
        radio.type = "radio";
        radio.id = radioId;
        radio.name = "thumbnail-text";
        radio.value = txt;
        radio.checked = i === 0;
        const span = document.createElement("span");
        span.textContent = txt;
        label.append(radio, span);

        const actionsWrap = document.createElement("div");
        actionsWrap.className = "radio-action-controls";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn-secondary btn-sm";
        btn.textContent = "Copiar";
        if (typeof btn.setAttribute === "function") {
            btn.setAttribute("aria-label", copyAriaLabel);
        }
        btn.addEventListener("click", (ev) => onCopyClick(ev, btn));
        actionsWrap.appendChild(btn);

        row.append(label, actionsWrap);
        texts.appendChild(row);
    });
}

async function suggestThumbnails() {
    const reqVideoId = activeVideoId;
    if (!reqVideoId) return;
    const reqSeq = ++_thumbnailRequestSeq;
    const status = document.getElementById("thumbnail-status");
    const btn = document.getElementById("btn-suggest-thumbnails");
    const engineEl = document.getElementById("select-engine");
    const engine = engineEl ? engineEl.value : "";
    const modelSel = document.getElementById("select-active-model");
    const isStale = () => reqSeq !== _thumbnailRequestSeq || String(reqVideoId) !== String(activeVideoId);
    if (status) status.textContent = "Escolhendo quadros... pode levar alguns segundos.";
    if (btn) btn.disabled = true;
    try {
        const d = await apiJson(`/api/thumbnails/${reqVideoId}`, {
            method: "POST",
            body: { engine: engine === "manual_claude" ? "" : engine, model: modelSel ? modelSel.value : "" }
        });
        if (isStale()) return;
        renderThumbnails(d);
        let noteText = typeof d.note === "string" ? d.note.trim() : "";
        if (!noteText && d.note_error_info && typeof d.note_error_info === "object") {
            const parts = [d.note_error_info.what, d.note_error_info.todo].filter(p => typeof p === "string" && p.trim());
            if (parts.length) {
                noteText = `Quadros prontos, mas a IA não sugeriu textos. ${parts.join(" ")}`;
            }
        }
        if (status) status.textContent = noteText || "Pronto.";
    } catch (e) {
        if (isStale()) return;
        const msg = formatApiError(e, "Não foi possível gerar as miniaturas agora.");
        if (status) status.textContent = msg;
        showToast("Não foi possível gerar as miniaturas: " + msg, { kind: "error" });
    } finally {
        if (btn && reqSeq === _thumbnailRequestSeq) btn.disabled = false;
    }
}

document.addEventListener("DOMContentLoaded", () => {
    const btn = document.getElementById("btn-suggest-thumbnails");
    if (btn) btn.addEventListener("click", suggestThumbnails);
});
