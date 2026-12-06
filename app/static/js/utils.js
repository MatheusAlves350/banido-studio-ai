function formatDuration(sec) {
    const s = Math.max(0, Math.round(sec || 0));
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (hrs > 0) return `${hrs}h ${String(mins).padStart(2, "0")}m ${String(rem).padStart(2, "0")}s`;
    if (mins > 0) return `${mins}m ${String(rem).padStart(2, "0")}s`;
    return `${rem}s`;
}

function parseTimestampToSeconds(val) {
    if (typeof val === "number" && !Number.isNaN(val)) return val;
    if (typeof val !== "string") return NaN;
    const trimmed = val.trim();
    if (!trimmed) return NaN;
    const num = Number(trimmed);
    if (!Number.isNaN(num)) return num;
    const parts = trimmed.split(":").map(Number);
    if (parts.some(Number.isNaN)) return NaN;
    if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
    if (parts.length === 2) return parts[0] * 60 + parts[1];
    return NaN;
}

function escapeHtml(str) {
    return String(str || "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

// Nome amigável: "2026-11-20 21-14-03 - Overwatch 2 - Título.mkv" -> título + "qui., 20/11/2026 às 21:14"
function describeRecording(filename) {
    const raw = String(filename || "");
    const name = raw.replace(/\.mkv$/i, "");
    const m = name.match(/^(\d{4})-(\d{2})-(\d{2})[ _](\d{2})-(\d{2})(?:-(\d{2}))?(?:\s*-\s*(.+))?$/);
    if (!m) return { title: raw || name, when: "" };
    const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]));
    const weekday = d.toLocaleDateString("pt-BR", { weekday: "short" });
    const when = `${weekday} ${m[3]}/${m[2]}/${m[1]} às ${m[4]}:${m[5]}`;
    return { title: m[7] ? m[7] : (raw || name), when };
}

const STATUS_LABELS = {
    unprocessed: "Não processado",
    processing: "Processando",
    completed: "Pronto",
    error: "Erro"
};

function colorizeLogHtml(rawText) {
    if (!rawText) return `<span style="color:#64748b;">Nenhum log registrado ainda para este vídeo.</span>`;
    return rawText.split("\n").map(line => {
        const safe = escapeHtml(line);
        if (line.includes("[SUCESSO]") || line.includes("✅")) {
            return `<span class="log-line-ok">${safe}</span>`;
        }
        if (line.includes("[ERRO") || line.includes("❌") || line.includes("Traceback") || line.includes("RuntimeError")) {
            return `<span class="log-line-err">${safe}</span>`;
        }
        if (line.includes("[AVISO") || line.includes("🛑") || line.includes("⚠️")) {
            return `<span class="log-line-warn">${safe}</span>`;
        }
        if (line.includes("[IA ")) {
            return `<span class="log-line-ai">${safe}</span>`;
        }
        if (line.includes("[WHISPER]") || line.includes("[SRT]") || line.includes("[VOZES]")) {
            return `<span class="log-line-whisper">${safe}</span>`;
        }
        if (line.includes("[FALA #")) {
            return `<span class="log-line-speech">${safe}</span>`;
        }
        if (line.includes("[FFMPEG]") || line.includes("[MOSAICO]") || line.includes("[TELEMETRIA]") || line.includes("[AUDIO NORM]") || line.includes("[AUDIO LOTE]")) {
            return `<span class="log-line-ffmpeg">${safe}</span>`;
        }
        return safe;
    }).join("\n");
}

let _supportsDisplayTransition;
function canTransitionDisplay() {
    if (_supportsDisplayTransition !== undefined) return _supportsDisplayTransition;
    if (typeof window === "undefined" || !window.CSS?.supports?.("transition-behavior", "allow-discrete") || !document.body) {
        return false;
    }
    const probe = document.createElement("div");
    probe.style.cssText = "transition: display 1s allow-discrete !important; display: block;";
    document.body.appendChild(probe);
    getComputedStyle(probe).display;
    probe.style.display = "none";
    _supportsDisplayTransition = getComputedStyle(probe).display === "block";
    probe.remove();
    return _supportsDisplayTransition;
}

function supportsTopLayerExit() {
    return typeof window !== "undefined" && Boolean(window.CSS?.supports?.("overlay", "auto")) && canTransitionDisplay();
}

async function closeDialog(dialog) {
    if (!dialog || !dialog.open) return;
    if (!supportsTopLayerExit()) {
        dialog.setAttribute("data-closing", "");
        const animations = dialog.getAnimations({ subtree: true });
        if (animations.length > 0) {
            await Promise.race([
                Promise.allSettled(animations.map((a) => a.finished)),
                new Promise((r) => setTimeout(r, 400)),
            ]);
        }
        if (!dialog.hasAttribute("data-closing")) return;
        dialog.removeAttribute("data-closing");
    }
    if (dialog.open) dialog.close();
}

function setupDialogLightDismiss(dialog) {
    if (!dialog || dialog.dataset.dialogInit === "1") return;
    dialog.dataset.dialogInit = "1";

    if (!("closedBy" in HTMLDialogElement.prototype) && dialog.getAttribute("closedby") === "any") {
        const outside = (e) => {
            const r = dialog.getBoundingClientRect();
            return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
        };
        let pressedOutside = false;
        dialog.addEventListener("pointerdown", (e) => {
            pressedOutside = outside(e);
        });
        dialog.addEventListener("pointerup", (e) => {
            if (pressedOutside && outside(e)) closeDialog(dialog);
            pressedOutside = false;
        });
    }

    dialog.addEventListener("cancel", (e) => {
        if (dialog.getAttribute("closedby") === "none") {
            e.preventDefault();
            return;
        }
        if (!supportsTopLayerExit()) {
            e.preventDefault();
            closeDialog(dialog);
        }
    });
}

function openDialogModal(dialog) {
    if (!dialog) return;
    setupDialogLightDismiss(dialog);
    dialog.removeAttribute("data-closing");
    if (!dialog.open) dialog.showModal();
}

function confirmDialog({
    title = "Confirmar ação",
    message = "",
    confirmLabel = "Confirmar",
    cancelLabel = "Cancelar",
    danger = false,
} = {}) {
    return new Promise((resolve) => {
        let dialog = document.getElementById("app-confirm-dialog");
        if (!dialog) {
            dialog = document.createElement("dialog");
            dialog.id = "app-confirm-dialog";
            dialog.className = "app-dialog modal-card confirm-dialog";
            dialog.setAttribute("closedby", "any");
            dialog.setAttribute("aria-labelledby", "app-confirm-title");
            dialog.innerHTML = `
                <form method="dialog">
                    <div class="modal-header">
                        <h3 id="app-confirm-title"></h3>
                    </div>
                    <div class="modal-body">
                        <p id="app-confirm-msg" class="confirm-dialog-msg"></p>
                    </div>
                    <div class="modal-footer confirm-dialog-footer">
                        <button type="submit" value="cancel" id="app-confirm-cancel" class="btn-secondary" autofocus></button>
                        <button type="submit" value="confirm" id="app-confirm-ok" class="btn-primary"></button>
                    </div>
                </form>
            `;
            document.body.appendChild(dialog);
            setupDialogLightDismiss(dialog);
        }

        const titleEl = document.getElementById("app-confirm-title");
        const msgEl = document.getElementById("app-confirm-msg");
        const cancelBtn = document.getElementById("app-confirm-cancel");
        const okBtn = document.getElementById("app-confirm-ok");

        titleEl.textContent = title;
        msgEl.textContent = message;
        cancelBtn.textContent = cancelLabel;
        okBtn.textContent = confirmLabel;
        okBtn.className = danger ? "btn-danger" : "btn-primary";

        const onClose = () => {
            dialog.removeEventListener("close", onClose);
            const confirmed = dialog.returnValue === "confirm";
            dialog.returnValue = "";
            resolve(confirmed);
        };
        dialog.addEventListener("close", onClose);
        openDialogModal(dialog);
    });
}

