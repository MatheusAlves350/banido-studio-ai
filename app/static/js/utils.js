function formatDuration(sec) {
    const s = Math.max(0, Math.round(sec || 0));
    const hrs = Math.floor(s / 3600);
    const mins = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (hrs > 0) return `${hrs}h ${String(mins).padStart(2, "0")}m ${String(rem).padStart(2, "0")}s`;
    if (mins > 0) return `${mins}m ${String(rem).padStart(2, "0")}s`;
    return `${rem}s`;
}

function formatEta(sec) {
    if (typeof sec !== "number" || !Number.isFinite(sec) || sec <= 0) return "";
    if (sec < 60) return "menos de 1 min";
    const totalMins = Math.round(sec / 60);
    if (totalMins < 60) return `~${totalMins}m`;
    const hrs = Math.floor(totalMins / 60);
    const mins = totalMins % 60;
    return `~${hrs}h ${mins}m`;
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

function formatSecondsPrecise(sec) {
    const num = Number(sec);
    const safe = Math.max(0, Number.isFinite(num) ? num : 0);
    const totalHundredths = Math.round(safe * 100);
    const hundredths = totalHundredths % 100;
    const totalSec = Math.floor(totalHundredths / 100);
    const hrs = Math.floor(totalSec / 3600);
    const mins = Math.floor((totalSec % 3600) / 60);
    const secs = totalSec % 60;
    const base = [hrs, mins, secs].map(v => String(v).padStart(2, "0")).join(":");
    if (hundredths === 0) return base;
    return `${base}.${String(hundredths).padStart(2, "0")}`;
}

function escapeHtml(str) {
    return String(str == null ? "" : str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function normalizeSearchText(str) {
    return String(str == null ? "" : str)
        .normalize("NFD")
        .replace(/[\u0300-\u036f]/g, "")
        .toLowerCase()
        .trim();
}

// Nome amigável: "2026-11-20 21-14-03 - Overwatch 2 - Título.mkv" -> título + "qui., 20/11/2026 às 21:14"
const _recordingWeekdayFormatter = new Intl.DateTimeFormat("pt-BR", { weekday: "short" });
const _describeRecordingCache = new Map();
const _DESCRIBE_RECORDING_CACHE_MAX = 2000;

function describeRecording(filename) {
    const raw = String(filename || "");
    const cached = _describeRecordingCache.get(raw);
    if (cached) return cached;

    const normalized = raw.replace(/\\/g, "/");
    const lastSlash = normalized.lastIndexOf("/");
    const base = lastSlash >= 0 ? normalized.slice(lastSlash + 1) : normalized;

    const name = base.replace(/\.(mkv|mp4|mov|ts)$/i, "");
    const m = name.match(/^(\d{4})-(\d{2})-(\d{2})[ _](\d{2})-(\d{2})(?:-(\d{2}))?(?:\s*-\s*(.+))?$/);
    let result;
    if (!m) {
        result = { title: base || name, when: "" };
    } else {
        const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]));
        const weekday = _recordingWeekdayFormatter.format(d);
        const when = `${weekday} ${m[3]}/${m[2]}/${m[1]} às ${m[4]}:${m[5]}`;
        result = { title: m[7] ? m[7] : (base || name), when };
    }

    if (_describeRecordingCache.size >= _DESCRIBE_RECORDING_CACHE_MAX) {
        const oldestKey = _describeRecordingCache.keys().next().value;
        if (oldestKey !== undefined) {
            _describeRecordingCache.delete(oldestKey);
        }
    }
    _describeRecordingCache.set(raw, result);
    return result;
}

const STATUS_LABELS = {
    unprocessed: "Não processado",
    processing: "Processando",
    completed: "Pronto",
    error: "Erro"
};

function colorizeLogHtml(rawText) {
    if (!rawText) return `<span class="log-empty">Nenhum log registrado ainda para este vídeo.</span>`;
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
    if (!dialog.dataset.toastFlushBound) {
        dialog.dataset.toastFlushBound = "1";
        dialog.addEventListener("close", () => {
            setTimeout(() => flushToastQueue(), 0);
        });
    }
    dialog.removeAttribute("data-closing");
    if (!dialog.open) dialog.showModal();
}

function _openManagedDialog({
    id,
    className,
    labelledBy,
    buildContent,
    populate,
    onResolve,
    afterOpen,
}) {
    return new Promise((resolve) => {
        let dialog = document.getElementById(id);
        if (!dialog) {
            dialog = document.createElement("dialog");
            dialog.id = id;
            dialog.className = className;
            dialog.setAttribute("closedby", "any");
            dialog.setAttribute("aria-labelledby", labelledBy);
            buildContent(dialog);
            document.body.appendChild(dialog);
        }

        populate(dialog);

        const onClose = () => {
            dialog.removeEventListener("close", onClose);
            resolve(onResolve ? onResolve(dialog) : undefined);
        };
        dialog.addEventListener("close", onClose);
        openDialogModal(dialog);
        if (afterOpen) afterOpen(dialog);
    });
}

function _openFormDialog({
    prefix,
    title,
    message,
    hideEmptyMessage = false,
    confirmLabel,
    cancelLabel,
    danger = false,
    autofocusCancel = false,
    buildBody,
    populate,
    readValue,
    afterOpen,
}) {
    return _openManagedDialog({
        id: `${prefix}-dialog`,
        className: "app-dialog modal-card confirm-dialog",
        labelledBy: `${prefix}-title`,
        buildContent: (dialog) => {
            const form = document.createElement("form");
            form.setAttribute("method", "dialog");

            const header = document.createElement("div");
            header.className = "modal-header";
            const heading = document.createElement("h3");
            heading.id = `${prefix}-title`;
            header.appendChild(heading);

            const body = document.createElement("div");
            body.className = "modal-body";
            const msgEl = document.createElement("p");
            msgEl.id = `${prefix}-msg`;
            msgEl.className = "confirm-dialog-msg";
            body.appendChild(msgEl);
            if (buildBody) buildBody(body);

            const footer = document.createElement("div");
            footer.className = "modal-footer confirm-dialog-footer";

            const cancelBtn = document.createElement("button");
            cancelBtn.type = "submit";
            cancelBtn.value = "cancel";
            cancelBtn.id = `${prefix}-cancel`;
            cancelBtn.className = "btn-secondary";
            if (autofocusCancel) cancelBtn.setAttribute("autofocus", "");

            const okBtn = document.createElement("button");
            okBtn.type = "submit";
            okBtn.value = "confirm";
            okBtn.id = `${prefix}-ok`;
            okBtn.className = "btn-primary";

            footer.appendChild(cancelBtn);
            footer.appendChild(okBtn);
            form.appendChild(header);
            form.appendChild(body);
            form.appendChild(footer);
            dialog.appendChild(form);
        },
        populate: (dialog) => {
            const titleEl = document.getElementById(`${prefix}-title`);
            const msgEl = document.getElementById(`${prefix}-msg`);
            const cancelBtn = document.getElementById(`${prefix}-cancel`);
            const okBtn = document.getElementById(`${prefix}-ok`);

            titleEl.textContent = title;
            msgEl.textContent = message;
            if (hideEmptyMessage) msgEl.hidden = !message;
            cancelBtn.textContent = cancelLabel;
            okBtn.textContent = confirmLabel;
            okBtn.className = danger ? "btn-danger" : "btn-primary";
            if (populate) populate(dialog);
        },
        onResolve: (dialog) => {
            const confirmed = dialog.returnValue === "confirm";
            dialog.returnValue = "";
            return readValue(confirmed, dialog);
        },
        afterOpen,
    });
}

function confirmDialog({
    title = "Confirmar ação",
    message = "",
    confirmLabel = "Confirmar",
    cancelLabel = "Cancelar",
    danger = false,
} = {}) {
    return _openFormDialog({
        prefix: "app-confirm",
        title,
        message,
        confirmLabel,
        cancelLabel,
        danger,
        autofocusCancel: true,
        readValue: (confirmed) => confirmed,
    });
}

function promptDialog({
    title = "Informar valor",
    message = "",
    label = "Novo nome",
    defaultValue = "",
    placeholder = "",
    confirmLabel = "Salvar",
    cancelLabel = "Cancelar",
} = {}) {
    return _openFormDialog({
        prefix: "app-prompt",
        title,
        message,
        hideEmptyMessage: true,
        confirmLabel,
        cancelLabel,
        buildBody: (body) => {
            const field = document.createElement("div");
            field.className = "field";
            const labelEl = document.createElement("label");
            labelEl.id = "app-prompt-label";
            labelEl.className = "field-label";
            labelEl.setAttribute("for", "app-prompt-input");
            const inputEl = document.createElement("input");
            inputEl.type = "text";
            inputEl.id = "app-prompt-input";
            inputEl.className = "prompt-dialog-input";
            inputEl.setAttribute("autocomplete", "off");
            field.appendChild(labelEl);
            field.appendChild(inputEl);
            body.appendChild(field);
        },
        populate: () => {
            const labelEl = document.getElementById("app-prompt-label");
            const inputEl = document.getElementById("app-prompt-input");
            labelEl.textContent = label;
            inputEl.value = defaultValue;
            inputEl.placeholder = placeholder;
        },
        readValue: (confirmed) => {
            const value = document.getElementById("app-prompt-input").value.trim();
            return confirmed ? value : null;
        },
        afterOpen: () => {
            const inputEl = document.getElementById("app-prompt-input");
            inputEl.focus();
            inputEl.select();
        },
    });
}

function selectDialog({
    title = "Selecionar opção",
    message = "",
    label = "Destino",
    options = [],
    confirmLabel = "Continuar",
    cancelLabel = "Cancelar",
} = {}) {
    return _openFormDialog({
        prefix: "app-select",
        title,
        message,
        hideEmptyMessage: true,
        confirmLabel,
        cancelLabel,
        buildBody: (body) => {
            const field = document.createElement("div");
            field.className = "field";
            const labelEl = document.createElement("label");
            labelEl.id = "app-select-label";
            labelEl.className = "field-label";
            labelEl.setAttribute("for", "app-select-control");
            const selectEl = document.createElement("select");
            selectEl.id = "app-select-control";
            selectEl.className = "prompt-dialog-select";
            field.appendChild(labelEl);
            field.appendChild(selectEl);
            body.appendChild(field);
        },
        populate: () => {
            const labelEl = document.getElementById("app-select-label");
            const selectEl = document.getElementById("app-select-control");
            labelEl.textContent = label;
            selectEl.replaceChildren();
            (options || []).forEach((opt) => {
                const o = document.createElement("option");
                if (typeof opt === "string") {
                    o.value = opt;
                    o.textContent = opt;
                } else {
                    o.value = String(opt.value ?? "");
                    o.textContent = String(opt.label ?? opt.value ?? "");
                }
                selectEl.appendChild(o);
            });
        },
        readValue: (confirmed) => {
            const value = document.getElementById("app-select-control").value;
            return confirmed ? value : null;
        },
        afterOpen: () => {
            document.getElementById("app-select-control").focus();
        },
    });
}

function showSummaryDialog({
    title = "Resumo",
    summary = "",
    items = [],
    footerNote = "",
    closeLabel = "Fechar",
} = {}) {
    return _openManagedDialog({
        id: "app-summary-dialog",
        className: "app-dialog modal-card summary-dialog",
        labelledBy: "app-summary-title",
        buildContent: (dialog) => {
            const header = document.createElement("div");
            header.className = "modal-header";
            const heading = document.createElement("h3");
            heading.id = "app-summary-title";
            const closeX = document.createElement("button");
            closeX.type = "button";
            closeX.id = "app-summary-close-x";
            closeX.className = "btn-close";
            closeX.setAttribute("aria-label", "Fechar");
            closeX.textContent = "Fechar";
            closeX.addEventListener("click", () => closeDialog(dialog));
            header.appendChild(heading);
            header.appendChild(closeX);

            const body = document.createElement("div");
            body.className = "modal-body";
            const lead = document.createElement("p");
            lead.id = "app-summary-lead";
            lead.className = "summary-dialog-lead";
            const list = document.createElement("ul");
            list.id = "app-summary-list";
            list.className = "summary-dialog-list";
            const note = document.createElement("p");
            note.id = "app-summary-note";
            note.className = "summary-dialog-note";
            note.hidden = true;
            body.appendChild(lead);
            body.appendChild(list);
            body.appendChild(note);

            const footer = document.createElement("div");
            footer.className = "modal-footer";
            const okBtn = document.createElement("button");
            okBtn.type = "button";
            okBtn.id = "app-summary-ok";
            okBtn.className = "btn-primary";
            okBtn.setAttribute("autofocus", "");
            okBtn.addEventListener("click", () => closeDialog(dialog));
            footer.appendChild(okBtn);

            dialog.appendChild(header);
            dialog.appendChild(body);
            dialog.appendChild(footer);
        },
        populate: () => {
            document.getElementById("app-summary-title").textContent = title;
            document.getElementById("app-summary-lead").textContent = summary;

            const listEl = document.getElementById("app-summary-list");
            const cleanItems = Array.isArray(items) ? items : [];
            listEl.hidden = cleanItems.length === 0;
            listEl.replaceChildren(...cleanItems.map((line) => {
                const li = document.createElement("li");
                li.textContent = line;
                return li;
            }));

            const noteEl = document.getElementById("app-summary-note");
            noteEl.hidden = !footerNote;
            noteEl.textContent = footerNote || "";

            document.getElementById("app-summary-ok").textContent = closeLabel;
        },
    });
}

function scrollIntoViewRespectingMotion(el, options = {}) {
    if (!el || typeof el.scrollIntoView !== "function") return;
    const reduced = Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
    const opts = options && typeof options === "object" ? { ...options } : {};
    opts.behavior = reduced ? "auto" : "smooth";
    el.scrollIntoView(opts);
}

const _LIVE_ROLES = new Set(["status", "alert", "log", "marquee", "timer"]);
const _liveRegionSeq = new WeakMap();

function _ensureLiveSemantics(el, defaultRole = "status") {
    const existingRole = typeof el.getAttribute === "function"
        ? String(el.getAttribute("role") || "").trim().toLowerCase()
        : "";
    const existingLive = typeof el.getAttribute === "function"
        ? String(el.getAttribute("aria-live") || "").trim().toLowerCase()
        : "";
    const hasLiveSemantics = _LIVE_ROLES.has(existingRole) || (existingLive !== "" && existingLive !== "off");
    if (!hasLiveSemantics && typeof el.setAttribute === "function") {
        if (existingLive === "off" && typeof el.removeAttribute === "function") {
            el.removeAttribute("aria-live");
        }
        el.setAttribute("role", defaultRole);
    }
    if (typeof el.getAttribute === "function" && typeof el.setAttribute === "function" && !el.getAttribute("aria-atomic")) {
        el.setAttribute("aria-atomic", "true");
    }
}

function revealLiveRegion(target, content = "", options = {}) {
    const el = typeof target === "string" ? document.getElementById(target) : target;
    if (!el) return;

    const {
        role = "status",
        hideMode = "hidden",
        display = "block",
        clear = null,
        onHide = null,
    } = options || {};

    _ensureLiveSemantics(el, role);

    const seq = (_liveRegionSeq.get(el) || 0) + 1;
    _liveRegionSeq.set(el, seq);

    const isFn = typeof content === "function";
    const text = isFn ? "" : (content ? String(content) : "");
    const shouldHide = !isFn && !text;

    if (shouldHide) {
        if (typeof onHide === "function") {
            onHide(el);
        } else if (hideMode === "display") {
            if (el.style) el.style.display = "none";
        } else {
            el.hidden = true;
        }
        if (typeof clear === "function") {
            clear(el);
        } else {
            el.textContent = "";
        }
        return;
    }

    const wasHidden = Boolean(el.hidden) || el.style?.display === "none";
    if (el.hidden) {
        el.hidden = false;
    }
    if (hideMode === "display") {
        if (el.style) el.style.display = display || "block";
    } else if (el.style?.display === "none") {
        el.style.display = "";
    }

    const applyContent = () => {
        if (isFn) {
            content(el);
        } else {
            el.textContent = text;
        }
    };

    if (wasHidden && typeof requestAnimationFrame === "function") {
        if (typeof clear === "function") {
            clear(el);
        } else if (!isFn) {
            el.textContent = "";
        }
        requestAnimationFrame(() => {
            if (_liveRegionSeq.get(el) !== seq || el.hidden || el.style?.display === "none") return;
            applyContent();
        });
    } else {
        applyContent();
    }
}

function showInlineFeedback(target, message = "", kind = "info") {
    const el = typeof target === "string" ? document.getElementById(target) : target;
    if (!el) return;
    const base = el.classList && typeof el.classList.contains === "function" && el.classList.contains("setup-feedback")
        ? "setup-feedback"
        : "inline-feedback";
    el.className = `${base}${kind ? " is-" + kind : ""}`;
    revealLiveRegion(el, message || "", { role: "status" });
}

function supportsPopover() {
    return typeof HTMLElement !== "undefined" && Object.hasOwn(HTMLElement.prototype, "popover");
}

function _ensureToastRegion() {
    if (typeof document === "undefined") return null;
    let region = document.getElementById("toast-region");
    if (!region) {
        region = document.createElement("div");
        region.id = "toast-region";
        region.className = "toast-region";
        region.setAttribute("role", "region");
        region.setAttribute("aria-label", "Notificações");
        document.body.appendChild(region);
    }
    return region;
}

function announceStatus(message, { hasActions = false } = {}) {
    if (!message || typeof document === "undefined") return;
    const text = hasActions ? `${message} Ações disponíveis.` : message;
    if (typeof document.ariaNotify === "function") {
        try {
            document.ariaNotify(text);
            return;
        } catch (_) { /* fallback para região live ARIA */ }
    }
    let live = document.getElementById("toast-live");
    if (!live) {
        live = document.createElement("div");
        live.id = "toast-live";
        live.className = "sr-only";
        live.setAttribute("aria-live", "polite");
        live.setAttribute("aria-atomic", "true");
        document.body.appendChild(live);
    }
    const alt = live.dataset.alt === "1" ? "" : "\u00A0";
    live.dataset.alt = live.dataset.alt === "1" ? "0" : "1";
    live.textContent = `${text}${alt}`;
}

let _toastSeq = 0;
const _toastQueue = [];
const _toastState = new WeakMap();

function layoutToastStack() {
    if (typeof document === "undefined") return;
    const region = document.getElementById("toast-region");
    if (!region) return;
    let offset = 0;
    for (const cardId of ["dica-card", "tour-card"]) {
        const card = document.getElementById(cardId);
        if (card && !card.hidden) {
            const rect = card.getBoundingClientRect();
            if (rect.height > 0 && rect.right >= window.innerWidth - 460 && rect.bottom >= window.innerHeight - 160) {
                offset = Math.max(offset, (window.innerHeight - rect.top) + 10);
            }
        }
    }
    const toasts = Array.from(region.querySelectorAll(".toast-item"));
    for (let i = toasts.length - 1; i >= 0; i--) {
        const el = toasts[i];
        if (el.hidden || el.dataset.closing === "1") continue;
        el.style.setProperty("--toast-offset", `${offset}px`);
        offset += (el.offsetHeight || 52) + 10;
    }
}

function flushToastQueue() {
    if (typeof document === "undefined") return;
    if (document.querySelector("dialog:modal")) return;
    while (_toastQueue.length > 0) {
        const next = _toastQueue.shift();
        showToast(next.message, next.options);
    }
}

function _isFocusableVisible(el) {
    if (!el || typeof document === "undefined") return false;
    if (!el.isConnected || typeof el.focus !== "function") return false;
    if (el.hidden || el.disabled || el.hasAttribute("disabled")) return false;
    if (typeof el.closest === "function" && el.closest("[hidden], [inert], fieldset:disabled")) return false;
    if (typeof window !== "undefined" && typeof window.getComputedStyle === "function") {
        const style = window.getComputedStyle(el);
        if (style && (style.display === "none" || style.visibility === "hidden")) return false;
    }
    if (typeof el.getClientRects === "function" && el.getClientRects().length === 0) return false;
    return true;
}

function _collectFocusCandidates(item, out) {
    if (!item) return;
    if (typeof item === "function") {
        try {
            _collectFocusCandidates(item(), out);
        } catch (_) { /* ignora candidato de foco indisponível */ }
        return;
    }
    if (Array.isArray(item)) {
        for (const sub of item) _collectFocusCandidates(sub, out);
        return;
    }
    if (typeof item === "string") {
        if (typeof document !== "undefined") {
            try {
                const found = document.querySelector(item);
                if (found) out.push(found);
            } catch (_) { /* seletor inválido ou indisponível */ }
        }
        return;
    }
    if (typeof item === "object") {
        out.push(item);
    }
}

function _tryFocusElement(el, preventScroll) {
    try {
        if (preventScroll) {
            el.focus({ preventScroll: true });
        } else {
            el.focus();
        }
    } catch (_) {
        try {
            el.focus();
        } catch (__) {
            return false;
        }
    }
    return typeof document === "undefined" || document.activeElement === el;
}

function focusFirstAvailable(candidates, options = {}) {
    if (typeof document === "undefined") return null;
    const list = Array.isArray(candidates) ? candidates : [candidates];
    const resolved = [];
    _collectFocusCandidates(list, resolved);
    const openModal = document.querySelector("dialog:modal");
    const preventScroll = Boolean(options && options.preventScroll);
    const allowOutsideModal = Boolean(options && options.allowOutsideModal);

    for (const el of resolved) {
        if (openModal && !allowOutsideModal && !openModal.contains(el)) continue;
        if (!_isFocusableVisible(el)) continue;
        if (_tryFocusElement(el, preventScroll)) return el;
    }
    return null;
}

function _resolveSiblingTarget(sibling, siblingSelector) {
    if (!sibling) return null;
    if (!siblingSelector) return sibling;
    if (typeof sibling.matches === "function" && sibling.matches(siblingSelector)) return sibling;
    if (typeof sibling.querySelector === "function") return sibling.querySelector(siblingSelector);
    return null;
}

function removeOrHideWithFocus(el, options = {}) {
    if (!el || typeof document === "undefined") return null;
    const hadFocus = options.focusWasInside !== undefined
        ? Boolean(options.focusWasInside)
        : Boolean(document.activeElement && el.contains(document.activeElement));

    const siblingCandidates = [];
    if (options.useSiblings !== false) {
        const siblingSelector = options.siblingSelector || null;
        let next = el.nextElementSibling;
        while (next) {
            const target = _resolveSiblingTarget(next, siblingSelector);
            if (target) siblingCandidates.push(target);
            next = next.nextElementSibling;
        }
        let prev = el.previousElementSibling;
        while (prev) {
            const target = _resolveSiblingTarget(prev, siblingSelector);
            if (target) siblingCandidates.push(target);
            prev = prev.previousElementSibling;
        }
    }

    if (typeof options.mutate === "function") {
        options.mutate(el);
    } else if (options.mode === "hide") {
        el.hidden = true;
    } else if (el.isConnected) {
        el.remove();
    }

    if (typeof options.afterMutate === "function") {
        options.afterMutate(el);
    }

    if (!hadFocus) return null;
    const fallbacks = Array.isArray(options.fallbacks)
        ? options.fallbacks
        : (options.fallbacks ? [options.fallbacks] : []);
    return focusFirstAvailable([...siblingCandidates, ...fallbacks], {
        preventScroll: Boolean(options.preventScroll),
    });
}

function rebuildListWithFocus(container, renderFn, options = {}) {
    if (!container || typeof renderFn !== "function" || typeof document === "undefined") {
        if (typeof renderFn === "function") renderFn();
        return null;
    }

    const activeEl = document.activeElement;
    const hadFocus = options.focusWasInside !== undefined
        ? Boolean(options.focusWasInside)
        : Boolean(activeEl && container.contains(activeEl));

    const itemSelector = options.itemSelector || null;
    const focusSelector = options.focusSelector || null;
    const getItemKey = typeof options.getItemKey === "function"
        ? options.getItemKey
        : (item => item?.dataset?.segmentIndex ?? item?.dataset?.game ?? item?.dataset?.key ?? item?.id ?? null);

    let targetKey = null;
    let beforeKeys = [];
    let activeIndex = -1;

    if (hadFocus) {
        if (options.key !== undefined && options.key !== null) {
            targetKey = String(options.key);
        } else if (typeof options.getKey === "function") {
            const k = options.getKey(activeEl, container);
            targetKey = k !== undefined && k !== null ? String(k) : null;
        }

        if (itemSelector) {
            const beforeItems = Array.from(container.querySelectorAll(itemSelector));
            beforeKeys = beforeItems.map(item => {
                const k = getItemKey(item);
                return k !== undefined && k !== null ? String(k) : null;
            });
            if (activeEl) {
                activeIndex = beforeItems.findIndex(item => item === activeEl || item.contains(activeEl));
            }
            if (targetKey === null && activeIndex >= 0) {
                targetKey = beforeKeys[activeIndex];
            }
            if (activeIndex < 0 && targetKey !== null) {
                activeIndex = beforeKeys.indexOf(targetKey);
            }
        }
    }

    renderFn();

    if (!hadFocus) return null;

    const pickInItem = (item) => {
        if (!item) return null;
        if (!focusSelector) return item;
        return item.querySelector(focusSelector) || item;
    };

    const candidates = [];
    if (typeof options.findTarget === "function") {
        candidates.push(() => options.findTarget(container, targetKey));
    }

    if (itemSelector) {
        const afterItems = Array.from(container.querySelectorAll(itemSelector));
        const byKey = new Map();
        for (const item of afterItems) {
            const k = getItemKey(item);
            if (k !== undefined && k !== null && !byKey.has(String(k))) {
                byKey.set(String(k), item);
            }
        }

        if (targetKey !== null && byKey.has(targetKey)) {
            candidates.push(pickInItem(byKey.get(targetKey)));
        }

        if (activeIndex >= 0 && beforeKeys.length > 0) {
            for (let i = activeIndex + 1; i < beforeKeys.length; i++) {
                const k = beforeKeys[i];
                if (k !== null && byKey.has(k)) candidates.push(pickInItem(byKey.get(k)));
            }
            for (let i = activeIndex - 1; i >= 0; i--) {
                const k = beforeKeys[i];
                if (k !== null && byKey.has(k)) candidates.push(pickInItem(byKey.get(k)));
            }
        }

        if (afterItems.length > 0) {
            const fallbackIdx = activeIndex >= 0 ? Math.min(activeIndex, afterItems.length - 1) : 0;
            candidates.push(pickInItem(afterItems[fallbackIdx]));
            for (const item of afterItems) {
                candidates.push(pickInItem(item));
            }
        }
    }

    const fallbacks = Array.isArray(options.fallbacks)
        ? options.fallbacks
        : (options.fallbacks ? [options.fallbacks] : []);
    candidates.push(...fallbacks);

    return focusFirstAvailable(candidates, {
        preventScroll: Boolean(options.preventScroll),
    });
}

function dismissToast(idOrEl, { restoreFocus = false } = {}) {
    if (typeof document === "undefined") return;
    const el = typeof idOrEl === "string" ? document.getElementById(idOrEl) : idOrEl;
    if (!el) {
        if (typeof idOrEl === "string") {
            const idx = _toastQueue.findIndex(item => item.options && item.options.id === idOrEl);
            if (idx >= 0) _toastQueue.splice(idx, 1);
        }
        return;
    }
    const st = _toastState.get(el) || {};
    clearTimeout(st.timer);
    if (st.closing) return;
    st.closing = true;
    el.dataset.closing = "1";
    _toastState.set(el, st);

    const focusWasInside = el.contains(document.activeElement);
    const region = el.parentElement;

    const finalize = () => {
        removeOrHideWithFocus(el, {
            mode: "remove",
            useSiblings: false,
            focusWasInside: Boolean(restoreFocus && focusWasInside),
            afterMutate: layoutToastStack,
            fallbacks: [
                () => region && region.querySelector(".toast-item:not([data-closing='1']) .toast-close"),
                st.previousFocus,
            ],
            preventScroll: true,
        });
    };

    if (supportsPopover() && el.matches(":popover-open")) {
        try {
            el.hidePopover();
        } catch (_) {
            finalize();
            return;
        }
        if (canTransitionDisplay()) {
            let done = false;
            const onEnd = () => {
                if (done) return;
                done = true;
                el.removeEventListener("transitionend", onEnd);
                finalize();
            };
            el.addEventListener("transitionend", onEnd);
            setTimeout(onEnd, 280);
        } else {
            finalize();
        }
    } else {
        finalize();
    }
}

/**
 * Mostra, na tela, que algo não carregou, com botão "Tentar de novo".
 * O mesmo `id` reaproveita o aviso (não empilha) enquanto o problema continua.
 */
function reportLoadError(id, what, retryFn) {
    if (typeof showToast !== "function") return;
    showToast(`Não consegui carregar ${what}. Confira se o programa está aberto e tente de novo.`, {
        kind: "error",
        id: `load-error-${id}`,
        silentUpdate: true,
        actionLabel: typeof retryFn === "function" ? "Tentar de novo" : undefined,
        onAction: typeof retryFn === "function" ? retryFn : undefined,
    });
}

function showToast(message, options = {}) {
    if (!message || typeof document === "undefined") return null;
    const opts = { ...options };
    const kind = opts.kind || "info";
    const persistent = opts.persistent !== undefined ? Boolean(opts.persistent) : kind === "error";
    const durationMs = Number(opts.durationMs) > 0 ? Number(opts.durationMs) : 5000;

    if (document.querySelector("dialog:modal")) {
        if (opts.id) {
            const idx = _toastQueue.findIndex(item => item.options && item.options.id === opts.id);
            if (idx >= 0) _toastQueue.splice(idx, 1);
        }
        _toastQueue.push({ message, options: opts });
        return null;
    }

    const region = _ensureToastRegion();
    if (!region) return null;

    if (opts.id) {
        const existing = document.getElementById(opts.id);
        if (existing && existing.classList.contains("toast-item") && existing.dataset.closing !== "1") {
            const msgEl = existing.querySelector(".toast-msg");
            if (msgEl) msgEl.textContent = message;
            existing.className = `toast-item is-${kind}`;
            const st = _toastState.get(existing);
            if (st && !persistent && !st.paused && !st.closing) {
                clearTimeout(st.timer);
                st.timer = setTimeout(() => dismissToast(existing, { restoreFocus: true }), durationMs);
            }
            if (!opts.silentUpdate) {
                announceStatus(message, { hasActions: Boolean(opts.actionLabel) });
            }
            const existingState = _toastState.get(existing);
            if (existingState && typeof existingState.scheduleDismiss === "function") {
                existingState.scheduleDismiss();
            }
            layoutToastStack();
            return existing;
        }
    }

    const el = document.createElement("div");
    el.id = opts.id || `toast-${++_toastSeq}`;
    el.className = `toast-item is-${kind}`;
    if (supportsPopover()) {
        el.setAttribute("popover", "manual");
    }

    const msgSpan = document.createElement("span");
    msgSpan.className = "toast-msg";
    msgSpan.textContent = message;
    el.appendChild(msgSpan);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = "toast-actions";

    if (opts.actionLabel && typeof opts.onAction === "function") {
        const actBtn = document.createElement("button");
        actBtn.type = "button";
        actBtn.className = "btn-secondary btn-sm toast-action";
        actBtn.textContent = opts.actionLabel;
        actBtn.addEventListener("click", () => opts.onAction(el));
        actionsWrap.appendChild(actBtn);
    }

    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "toast-close";
    closeBtn.setAttribute("aria-label", "Fechar notificação");
    closeBtn.textContent = "✕";
    if (supportsPopover()) {
        closeBtn.setAttribute("popovertarget", el.id);
        closeBtn.setAttribute("popovertargetaction", "hide");
    } else {
        closeBtn.addEventListener("click", () => dismissToast(el, { restoreFocus: true }));
    }
    actionsWrap.appendChild(closeBtn);
    el.appendChild(actionsWrap);
    region.appendChild(el);

    const previousFocus = document.activeElement && document.activeElement !== document.body ? document.activeElement : null;
    const state = { timer: null, paused: false, closing: false, previousFocus };
    _toastState.set(el, state);

    const scheduleDismiss = () => {
        if (persistent || state.paused || state.closing) return;
        clearTimeout(state.timer);
        state.timer = setTimeout(() => dismissToast(el, { restoreFocus: true }), durationMs);
    };
    state.scheduleDismiss = scheduleDismiss;

    const pauseDismiss = () => {
        state.paused = true;
        clearTimeout(state.timer);
    };

    const resumeDismiss = () => {
        if (el.matches(":hover") || el.contains(document.activeElement)) return;
        state.paused = false;
        scheduleDismiss();
    };

    el.addEventListener("mouseenter", pauseDismiss);
    el.addEventListener("mouseleave", resumeDismiss);
    el.addEventListener("focusin", pauseDismiss);
    el.addEventListener("focusout", () => setTimeout(resumeDismiss, 0));

    if (supportsPopover()) {
        el.addEventListener("toggle", (ev) => {
            if (ev.newState === "closed" && !state.closing) {
                dismissToast(el, { restoreFocus: true });
            }
        });
        try {
            el.showPopover();
        } catch (_) { /* fallback sem suporte a popover */ }
    }

    layoutToastStack();
    announceStatus(message, { hasActions: Boolean(opts.actionLabel) });
    scheduleDismiss();
    return el;
}

const _copyTimers = new WeakMap();

async function copyWithFeedback(button, text, {
    okLabel = "Copiado!",
    failLabel = "Falha ao copiar",
    emptyLabel = "Nada para copiar",
    extraNote = "",
    durationMs = 2200,
} = {}) {
    if (!button || typeof document === "undefined") return false;
    let tip = button.nextElementSibling;
    if (!tip || !tip.classList.contains("copy-tip")) {
        tip = document.createElement("span");
        tip.className = "copy-tip";
        tip.setAttribute("role", "status");
        button.insertAdjacentElement("afterend", tip);
    }

    clearTimeout(_copyTimers.get(button));
    button.removeAttribute("data-copied");
    button.removeAttribute("data-failed");
    tip.textContent = "";

    const str = text == null ? "" : String(text);
    let ok = false;
    let msg = emptyLabel;

    if (str) {
        try {
            if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                await navigator.clipboard.writeText(str);
                ok = true;
            } else {
                throw new Error("Clipboard API unavailable");
            }
        } catch (_) {
            const previousFocus = document.activeElement;
            const area = document.createElement("textarea");
            area.value = str;
            area.setAttribute("readonly", "");
            area.style.position = "fixed";
            area.style.insetBlockStart = "0";
            area.style.opacity = "0";
            document.body.appendChild(area);
            area.select();
            try {
                ok = document.execCommand("copy");
            } catch (__) {
                ok = false;
            } finally {
                area.remove();
                if (previousFocus && previousFocus.isConnected && typeof previousFocus.focus === "function") {
                    previousFocus.focus({ preventScroll: true });
                }
            }
        }
        msg = ok ? okLabel : failLabel;
    }

    void button.offsetWidth;
    button.setAttribute(ok ? "data-copied" : "data-failed", "");
    const suffix = tip.dataset.alt === "1" ? "" : "\u00A0";
    tip.dataset.alt = tip.dataset.alt === "1" ? "0" : "1";

    requestAnimationFrame(() => {
        tip.textContent = `${msg}${suffix}`;
    });

    if (ok && extraNote) {
        showToast(extraNote, { kind: "warn", persistent: true });
    }

    _copyTimers.set(button, setTimeout(() => {
        button.removeAttribute("data-copied");
        button.removeAttribute("data-failed");
        tip.textContent = "";
    }, durationMs));

    return ok;
}

function waitForServerAndReload(timeoutMs, onTimeout) {
    let wentDown = false;
    let inFlight = false;
    let stopped = false;
    let timer = null;
    const started = Date.now();

    function stop() {
        stopped = true;
        if (timer !== null) {
            clearTimeout(timer);
            timer = null;
        }
    }

    function scheduleNext() {
        if (stopped) return;
        if (timer !== null) {
            clearTimeout(timer);
        }
        timer = setTimeout(check, 1000);
    }

    async function check() {
        timer = null;
        if (stopped || inFlight) return;
        inFlight = true;
        try {
            const r = await fetch("/api/status", { cache: "no-store" });
            if (stopped) return;
            if ((r.ok || r.status === 401 || r.status === 403) && (wentDown || Date.now() - started > 6000)) {
                stop();
                location.reload();
                return;
            }
        } catch (_) {
            wentDown = true;
        } finally {
            inFlight = false;
        }
        if (stopped) return;
        if (Date.now() - started > timeoutMs) {
            stop();
            if (typeof onTimeout === "function") onTimeout();
            return;
        }
        scheduleNext();
    }

    scheduleNext();
    return stop;
}


function _normalizeAriaIdTokens(value) {
    if (!value) return [];
    const list = Array.isArray(value) ? value : String(value).split(/\s+/);
    const tokens = [];
    for (const item of list) {
        const clean = String(item || "").trim();
        if (clean && !tokens.includes(clean)) tokens.push(clean);
    }
    return tokens;
}

function addDescribedBy(el, ids) {
    if (!el) return [];
    const tokens = _normalizeAriaIdTokens(el.getAttribute("aria-describedby"));
    for (const token of _normalizeAriaIdTokens(ids)) {
        if (!tokens.includes(token)) tokens.push(token);
    }
    if (tokens.length > 0) {
        el.setAttribute("aria-describedby", tokens.join(" "));
    }
    return tokens;
}

function removeDescribedBy(el, ids) {
    if (!el) return [];
    const toRemove = new Set(_normalizeAriaIdTokens(ids));
    const current = _normalizeAriaIdTokens(el.getAttribute("aria-describedby"));
    if (toRemove.size === 0) return current;
    const remaining = current.filter(token => !toRemove.has(token));
    if (remaining.length > 0) {
        el.setAttribute("aria-describedby", remaining.join(" "));
    } else {
        el.removeAttribute("aria-describedby");
    }
    return remaining;
}

function clearFieldErrorState(control, errorEl) {
    if (control) {
        control.classList.remove("is-invalid");
        control.removeAttribute("aria-invalid");
        if (errorEl && errorEl.id) {
            removeDescribedBy(control, errorEl.id);
        }
    }
    if (errorEl) {
        errorEl.textContent = "";
        errorEl.hidden = true;
    }
}

function setFieldError(control, errorEl, message) {
    const text = message == null ? "" : String(message).trim();
    if (!text) {
        clearFieldErrorState(control, errorEl);
        return;
    }
    if (control) {
        control.classList.add("is-invalid");
        control.setAttribute("aria-invalid", "true");
        if (errorEl && errorEl.id) {
            addDescribedBy(control, errorEl.id);
        }
    }
    if (errorEl) {
        errorEl.textContent = text;
        errorEl.hidden = false;
    }
}

let _fieldIdSeq = 0;

function createLabeledField({
    id = "",
    idPrefix = "field",
    label = "",
    control = null,
    hint = "",
    hintId = "",
    wrapperClass = "",
    labelClass = "",
    hintClass = "",
    describedBy = "",
} = {}) {
    if (!control || typeof document === "undefined") return null;

    let controlId = id || control.id || "";
    if (!controlId) {
        const prefix = String(idPrefix || "field").replace(/[^a-zA-Z0-9_-]+/g, "-") || "field";
        do {
            controlId = `${prefix}-${++_fieldIdSeq}`;
        } while (document.getElementById(controlId));
    }
    control.id = controlId;

    const wrapper = document.createElement("div");
    wrapper.className = wrapperClass ? `field ${wrapperClass}` : "field";

    const labelEl = document.createElement("label");
    labelEl.className = labelClass ? `field-label ${labelClass}` : "field-label";
    labelEl.htmlFor = controlId;
    labelEl.textContent = label;

    wrapper.appendChild(labelEl);
    wrapper.appendChild(control);

    addDescribedBy(control, describedBy);

    let hintEl = null;
    if (hint) {
        hintEl = document.createElement("small");
        hintEl.className = hintClass ? `field-hint ${hintClass}` : "field-hint";
        const resolvedHintId = hintId || `${controlId}-hint`;
        hintEl.id = resolvedHintId;
        hintEl.textContent = hint;
        wrapper.appendChild(hintEl);
        addDescribedBy(control, resolvedHintId);
    }

    return { wrapper, label: labelEl, control, hint: hintEl, id: controlId };
}

function createRadioActionRow({
    id = "",
    idPrefix = "radio-option",
    name = "",
    value = "",
    checked = false,
    labelText = "",
    badgeText = "",
    badgeClass = "",
    rowClass = "",
    labelClass = "",
    textClass = "",
    actionsClass = "",
    actions = [],
    onChange = null,
} = {}) {
    if (typeof document === "undefined") return null;

    let radioId = id || "";
    if (!radioId) {
        const prefix = String(idPrefix || "radio-option").replace(/[^a-zA-Z0-9_-]+/g, "-") || "radio-option";
        do {
            radioId = `${prefix}-${++_fieldIdSeq}`;
        } while (typeof document.getElementById === "function" && document.getElementById(radioId));
    }

    const row = document.createElement("div");
    row.className = rowClass ? `radio-action-row ${rowClass}` : "radio-action-row";

    const labelEl = document.createElement("label");
    labelEl.className = labelClass ? `radio-action-label ${labelClass}` : "radio-action-label";
    labelEl.htmlFor = radioId;

    const radio = document.createElement("input");
    radio.type = "radio";
    radio.id = radioId;
    radio.name = name;
    radio.value = value == null ? "" : String(value);
    radio.checked = Boolean(checked);
    if (typeof onChange === "function") {
        radio.addEventListener("change", onChange);
    }

    const textEl = document.createElement("span");
    if (textClass) textEl.className = textClass;
    const resolvedText = labelText == null ? "" : String(labelText);
    if (badgeText) {
        const badgeEl = document.createElement("span");
        if (badgeClass) badgeEl.className = badgeClass;
        badgeEl.textContent = String(badgeText);
        textEl.appendChild(badgeEl);
        if (typeof document.createTextNode === "function") {
            textEl.appendChild(document.createTextNode(` ${resolvedText}`));
        } else {
            textEl.append(` ${resolvedText}`);
        }
    } else {
        textEl.textContent = resolvedText;
    }

    labelEl.appendChild(radio);
    labelEl.appendChild(textEl);
    row.appendChild(labelEl);

    const actionsWrap = document.createElement("div");
    actionsWrap.className = actionsClass ? `radio-action-controls ${actionsClass}` : "radio-action-controls";

    const buttons = [];
    for (const action of Array.isArray(actions) ? actions : []) {
        if (!action || typeof action !== "object") continue;
        let btn = null;
        if (action.tagName === "BUTTON") {
            btn = action;
        } else {
            btn = document.createElement("button");
            btn.type = "button";
            btn.className = action.className || "btn-secondary btn-sm";
            btn.textContent = action.label == null ? "" : String(action.label);
            if (action.title) btn.title = String(action.title);
            if (action.ariaLabel && typeof btn.setAttribute === "function") {
                btn.setAttribute("aria-label", String(action.ariaLabel));
            }
            if (action.dataset && typeof action.dataset === "object") {
                if (!btn.dataset) btn.dataset = {};
                for (const [dataKey, dataVal] of Object.entries(action.dataset)) {
                    if (dataVal !== undefined && dataVal !== null) {
                        btn.dataset[dataKey] = String(dataVal);
                    }
                }
            }
            if (typeof action.onClick === "function") {
                btn.addEventListener("click", (ev) => action.onClick(ev, btn));
            }
        }
        actionsWrap.appendChild(btn);
        buttons.push(btn);
    }

    if (buttons.length > 0) {
        row.appendChild(actionsWrap);
    }

    return { row, label: labelEl, radio, text: textEl, actionsWrap, buttons, id: radioId };
}

const STATUS_INDICATOR_LABELS = {
    ok: "Tudo certo",
    warn: "Atenção",
    error: "Precisa resolver",
};

const _STATUS_ICON_SHAPES = {
    ok: "square-check",
    warn: "triangle-alert",
    error: "circle-x",
};

function _normalizeStatusKind(status) {
    return status === "ok" || status === "warn" || status === "error" ? status : "";
}

function createStatusIconSvg(status) {
    if (typeof document === "undefined") return null;
    const kind = _normalizeStatusKind(status);
    if (!kind) return null;

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("class", "status-indicator-icon");
    svg.setAttribute("viewBox", "0 0 16 16");
    svg.setAttribute("width", "14");
    svg.setAttribute("height", "14");
    svg.setAttribute("aria-hidden", "true");
    svg.setAttribute("focusable", "false");
    svg.setAttribute("data-status-shape", _STATUS_ICON_SHAPES[kind]);

    const addEl = (tag, attrs) => {
        const node = document.createElementNS(ns, tag);
        for (const [k, v] of Object.entries(attrs)) {
            node.setAttribute(k, v);
        }
        svg.appendChild(node);
    };

    if (kind === "ok") {
        addEl("rect", {
            x: "2",
            y: "2",
            width: "12",
            height: "12",
            rx: "2.5",
            fill: "none",
            stroke: "currentColor",
            "stroke-width": "1.6",
        });
        addEl("path", {
            d: "M5 8.2 7.2 10.4 11.2 5.8",
            fill: "none",
            stroke: "currentColor",
            "stroke-width": "1.6",
            "stroke-linecap": "round",
            "stroke-linejoin": "round",
        });
    } else if (kind === "warn") {
        addEl("path", {
            d: "M8 1.8 14.5 13.5H1.5Z",
            fill: "none",
            stroke: "currentColor",
            "stroke-width": "1.6",
            "stroke-linejoin": "round",
        });
        addEl("path", {
            d: "M8 6.1v3.3",
            fill: "none",
            stroke: "currentColor",
            "stroke-width": "1.6",
            "stroke-linecap": "round",
        });
        addEl("circle", {
            cx: "8",
            cy: "11.5",
            r: "0.95",
            fill: "currentColor",
        });
    } else {
        addEl("circle", {
            cx: "8",
            cy: "8",
            r: "6.2",
            fill: "none",
            stroke: "currentColor",
            "stroke-width": "1.6",
        });
        addEl("path", {
            d: "M5.6 5.6 10.4 10.4M10.4 5.6 5.6 10.4",
            fill: "none",
            stroke: "currentColor",
            "stroke-width": "1.6",
            "stroke-linecap": "round",
        });
    }

    return svg;
}

function createStatusIndicator(status, { label = "", className = "" } = {}) {
    if (typeof document === "undefined") return null;
    const kind = _normalizeStatusKind(status) || "warn";
    const resolvedLabel = label || STATUS_INDICATOR_LABELS[kind] || "";

    const el = document.createElement("span");
    el.className = className
        ? `status-indicator is-${kind} ${className}`
        : `status-indicator is-${kind}`;
    el.dataset.status = kind;

    const icon = createStatusIconSvg(kind);
    if (icon) el.appendChild(icon);

    const textEl = document.createElement("span");
    textEl.className = "status-indicator-label";
    textEl.textContent = resolvedLabel;
    el.appendChild(textEl);

    return el;
}

function updateStatusBadge(el, { status = "", text = "", statusLabel = "" } = {}) {
    if (!el || typeof document === "undefined") return;
    const kind = _normalizeStatusKind(status);

    el.style.color = "";
    el.classList.remove("is-ok", "is-warn", "is-error", "has-status");

    if (!kind) {
        delete el.dataset.status;
        el.textContent = text;
        return;
    }

    el.classList.add(`is-${kind}`, "has-status");
    el.dataset.status = kind;

    const nodes = [];
    const icon = createStatusIconSvg(kind);
    if (icon) nodes.push(icon);

    if (text) {
        const valueEl = document.createElement("span");
        valueEl.className = "status-badge-value";
        valueEl.textContent = text;
        nodes.push(valueEl);
    }

    const resolvedLabel = statusLabel || STATUS_INDICATOR_LABELS[kind] || "";
    if (resolvedLabel) {
        if (text) {
            const sep = document.createElement("span");
            sep.className = "status-badge-sep";
            sep.setAttribute("aria-hidden", "true");
            sep.textContent = " · ";
            nodes.push(sep);
        }
        const labelEl = document.createElement("span");
        labelEl.className = "status-indicator-label";
        labelEl.textContent = resolvedLabel;
        nodes.push(labelEl);
    }

    el.replaceChildren(...nodes);
}

function registerPreviewBlobUrl(blob) {
    const objUrl = URL.createObjectURL(blob);
    if (typeof activePreviewUrls !== "undefined" && Array.isArray(activePreviewUrls)) {
        activePreviewUrls.push(objUrl);
    }
    return objUrl;
}

function parseDownloadFilename(disposition, fallbackName = "") {
    if (!disposition) return fallbackName;
    const raw = String(disposition);
    const utf8Match = raw.match(/filename\*=UTF-8''([^;]+)/i);
    if (utf8Match && utf8Match[1]) {
        try {
            const decoded = decodeURIComponent(utf8Match[1].trim());
            if (decoded) return decoded;
        } catch (_) { /* falha ignorada */ }
    }
    const plainMatch = raw.match(/filename="([^"]+)"/i) || raw.match(/filename=([^;]+)/i);
    if (plainMatch && plainMatch[1]) {
        const cleaned = plainMatch[1].trim().replace(/^"|"$/g, "");
        if (cleaned) return cleaned;
    }
    return fallbackName;
}

function triggerBlobDownload(blob, filename) {
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename || "download";
    link.style.display = "none";
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => {
        try { URL.revokeObjectURL(url); } catch (_) { /* falha ignorada */ }
    }, 1000);
    return url;
}

function composeAccessibleLabel(visibleLabel, context = "") {
    const visible = String(visibleLabel ?? "").trim();
    const suffix = String(context ?? "").trim();
    if (!visible) return suffix;
    if (!suffix) return visible;
    return `${visible} ${suffix}`;
}

function createAdjustmentGroup({
    tag = "div",
    className = "",
    groupLabel = "",
    visibleLabel = "",
    labelClass = "",
    buttonContext = "",
    defaultButtonClass = "btn-tweak",
    buttons = [],
} = {}) {
    if (typeof document === "undefined") return null;
    const group = document.createElement(tag);
    if (className) group.className = className;
    group.setAttribute("role", "group");
    if (groupLabel) group.setAttribute("aria-label", groupLabel);

    if (visibleLabel) {
        const labelEl = document.createElement("span");
        if (labelClass) labelEl.className = labelClass;
        labelEl.setAttribute("aria-hidden", "true");
        labelEl.textContent = visibleLabel;
        group.appendChild(labelEl);
    }

    for (const item of buttons || []) {
        if (!item) continue;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = item.className || defaultButtonClass;
        btn.textContent = item.label || "";
        const contextText = item.context !== undefined ? item.context : buttonContext;
        const accessibleName = composeAccessibleLabel(item.label || "", contextText);
        if (accessibleName) btn.setAttribute("aria-label", accessibleName);
        if (item.title) btn.title = item.title;
        if (typeof item.onClick === "function") {
            btn.addEventListener("click", item.onClick);
        }
        group.appendChild(btn);
    }

    return group;
}

const _busyButtons = new WeakSet();

function _resolveBusyButton(item) {
    if (!item) return null;
    if (typeof item === "string") {
        if (typeof document === "undefined") return null;
        if (item.startsWith("#") && !/[\s.[,:>~+]/.test(item.slice(1))) {
            return document.getElementById(item.slice(1));
        }
        return document.getElementById(item) || (typeof document.querySelector === "function" ? document.querySelector(item) : null);
    }
    if (typeof item === "object") return item;
    return null;
}

function _collectBusyButtons(source, out, seen) {
    if (!source) return;
    const isList = Array.isArray(source) || (typeof source !== "string" && typeof source[Symbol.iterator] === "function");
    if (isList) {
        for (const entry of source) {
            _collectBusyButtons(entry, out, seen);
        }
        return;
    }
    const el = _resolveBusyButton(source);
    if (el && !seen.has(el)) {
        seen.add(el);
        out.push(el);
    }
}

async function withButtonBusy(target, fn, options = {}) {
    if (typeof fn !== "function") return undefined;
    const opts = options && typeof options === "object" ? options : {};
    const buttons = [];
    const seen = new Set();
    _collectBusyButtons(target, buttons, seen);
    const primary = buttons[0] || null;
    if (opts.relatedButtons) {
        _collectBusyButtons(opts.relatedButtons, buttons, seen);
    }

    if (buttons.length === 0) {
        return await fn();
    }

    const isAlreadyBusy = buttons.some(
        (btn) => _busyButtons.has(btn) || (typeof btn.getAttribute === "function" && btn.getAttribute("aria-busy") === "true")
    );
    if (isAlreadyBusy) {
        return undefined;
    }

    const busyLabel = typeof opts.label === "string" && opts.label.length > 0 ? opts.label : null;
    const states = buttons.map((btn) => {
        _busyButtons.add(btn);
        const state = {
            el: btn,
            isPrimary: btn === primary,
            wasDisabled: Boolean(btn.disabled),
            originalText: btn.textContent,
            prevAriaBusy: typeof btn.getAttribute === "function" ? btn.getAttribute("aria-busy") : null,
        };
        btn.disabled = true;
        if (typeof btn.setAttribute === "function") {
            btn.setAttribute("aria-busy", "true");
        }
        if (state.isPrimary && busyLabel !== null) {
            btn.textContent = busyLabel;
        }
        return state;
    });

    try {
        return await fn();
    } finally {
        for (const state of states) {
            const btn = state.el;
            _busyButtons.delete(btn);
            if (!btn || btn.isConnected === false) continue;

            if (state.prevAriaBusy === null || state.prevAriaBusy === undefined) {
                if (typeof btn.removeAttribute === "function") {
                    btn.removeAttribute("aria-busy");
                }
            } else if (typeof btn.setAttribute === "function") {
                btn.setAttribute("aria-busy", state.prevAriaBusy);
            }

            if (state.isPrimary && busyLabel !== null) {
                const shouldRestoreLabel = typeof opts.shouldRestoreLabel === "function"
                    ? Boolean(opts.shouldRestoreLabel(btn, state))
                    : btn.textContent === busyLabel;
                if (shouldRestoreLabel) {
                    btn.textContent = state.originalText;
                }
            }

            const shouldRestoreDisabled = typeof opts.shouldRestoreDisabled === "function"
                ? Boolean(opts.shouldRestoreDisabled(btn, state))
                : opts.restoreDisabled !== false;
            if (shouldRestoreDisabled) {
                btn.disabled = state.wasDisabled;
            }
        }
    }
}

// Tokens HTML permitidos para o atributo autocomplete conforme WCAG 2.2 SC 1.3.5 / técnica H98.
const ALLOWED_AUTOCOMPLETE_TOKENS = new Set([
    "off",
    "on",
    "name",
    "honorific-prefix",
    "given-name",
    "additional-name",
    "family-name",
    "honorific-suffix",
    "nickname",
    "organization-title",
    "username",
    "new-password",
    "current-password",
    "one-time-code",
    "organization",
    "street-address",
    "address-line1",
    "address-line2",
    "address-line3",
    "address-level4",
    "address-level3",
    "address-level2",
    "address-level1",
    "country",
    "country-name",
    "postal-code",
    "cc-name",
    "cc-given-name",
    "cc-additional-name",
    "cc-family-name",
    "cc-number",
    "cc-exp",
    "cc-exp-month",
    "cc-exp-year",
    "cc-csc",
    "cc-type",
    "transaction-currency",
    "transaction-amount",
    "language",
    "bday",
    "bday-day",
    "bday-month",
    "bday-year",
    "sex",
    "url",
    "photo",
    "tel",
    "tel-country-code",
    "tel-national",
    "tel-area-code",
    "tel-local",
    "tel-local-prefix",
    "tel-local-suffix",
    "tel-extension",
    "email",
    "impp",
]);

function resolveAutocompleteToken(value) {
    if (typeof value !== "string") return "off";
    const normalized = value.trim().toLowerCase();
    return ALLOWED_AUTOCOMPLETE_TOKENS.has(normalized) ? normalized : "off";
}


