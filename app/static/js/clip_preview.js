// C1: pré-visualização do corte antes de exportar.
// A prévia é uma cópia leve (360p) gerada sob demanda pelo servidor; o arquivo original nunca é alterado.
const CLIP_PREVIEW_DEFAULT_FPS = 30;     // fallback quando o FPS de origem não está disponível
const CLIP_PREVIEW_EDGE_SEC = 5;         // folga para testar as bordas
const CLIP_PREVIEW_MAX_SEC = 120;        // limite do servidor por prévia
const CLIP_PREVIEW_MIN_DURATION_SEC = 1; // duração mínima de um corte
const CLIP_PREVIEW_SHUTTLE_RATES = [1, 1.5, 2, 4];
const CLIP_PREVIEW_WAVEFORM_BINS = 240;

function _parsePreviewFps(val) {
    const n = typeof val === "number" ? val : Number.parseFloat(String(val ?? "").trim());
    if (!Number.isFinite(n) || n <= 0 || n > 1000) return null;
    return Math.round(n * 100) / 100;
}

function _formatPreviewFps(fps) {
    const rounded = Math.round(fps * 100) / 100;
    return Number.isInteger(rounded) ? String(rounded) : String(rounded);
}

function _formatPreviewTimecode(sec) {
    const safe = Math.max(0, Number.isFinite(sec) ? sec : 0);
    const totalHundredths = Math.floor(safe * 100 + 1e-6);
    const hundredths = totalHundredths % 100;
    const totalSec = Math.floor(totalHundredths / 100);
    const hrs = Math.floor(totalSec / 3600);
    const mins = Math.floor((totalSec % 3600) / 60);
    const secs = totalSec % 60;
    return `${String(hrs).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}.${String(hundredths).padStart(2, "0")}`;
}

function _isTextInputTarget(el) {
    if (!el || typeof el !== "object") return false;
    const tag = String(el.tagName || "").toUpperCase();
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return true;
    return Boolean(el.isContentEditable);
}

function _isClipPlayerTarget(ctx, target) {
    if (!target || typeof target !== "object") return false;
    if (
        target === ctx.video ||
        target === ctx.timeline ||
        target === ctx.startHandle ||
        target === ctx.endHandle
    ) {
        return true;
    }
    return Boolean(
        ctx.timeline &&
        typeof ctx.timeline.contains === "function" &&
        ctx.timeline.contains(target)
    );
}

function _clipEl(tag, className = "", text = "") {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text) el.textContent = text;
    return el;
}

function _clipButton(label, onClick, extra = "btn-tweak") {
    const b = _clipEl("button", extra, label);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
}

function _createClipState(opts) {
    const { totalDurationSec = 0, orientation = "16_9", verticalLayout = "center_crop", camCorner = "top_left" } = opts;
    const fps = _parsePreviewFps(opts.fps) || CLIP_PREVIEW_DEFAULT_FPS;
    const cap = () => (totalDurationSec > 0 ? totalDurationSec : Infinity);
    const windowStart = Math.max(0, opts.startSec - CLIP_PREVIEW_EDGE_SEC);
    return {
        opts, verticalLayout, camCorner, cap, fps, windowStart,
        isVertical: orientation === "9_16",
        startSec: opts.startSec,
        endSec: opts.endSec,
        frameStepSec: 1 / fps,
        windowEnd: Math.min(cap(), Math.max(windowStart + 2, opts.endSec + CLIP_PREVIEW_EDGE_SEC)),
        closed: false,
        loadSeq: 0,
        activeAbortController: null,
        waveformAbortController: null,
        waveformPeaks: [],
        waveformCleanups: [],
        lastSpeechBoundsKey: "",
        visibleSpeechCount: 0,
        // Modo shuttle (J / K / L): -1 reverso, 0 normal/parado, 1 avançando
        shuttleDir: 0,
        shuttleRateIdx: 0,
        reverseTimer: null,
        // Arraste na linha do tempo: "start" | "end" | "seek" | null
        dragMode: null,
        dragPointerId: null,
        capturingFrame: false,
        captureBtn: null,
        loadBtns: [],
    };
}

function _buildClipShell(ctx) {
    const dialog = _clipEl("dialog", "app-dialog modal-card clip-preview-card");
    dialog.setAttribute("closedby", "any");
    dialog.setAttribute("aria-label", "Pré-visualizar o corte");
    const header = _clipEl("div", "modal-header");
    const h = _clipEl("h3", "", `Pré-visualizar: ${ctx.opts.title || "Corte"}`);
    const btnClose = _clipButton("Fechar", () => closeDialog(dialog), "btn-close");
    btnClose.setAttribute("aria-label", "Fechar");
    header.append(h, btnClose);
    const body = _clipEl("div", "modal-body clip-preview-body");
    const footer = _clipEl("div", "modal-footer clip-preview-footer");
    const video = _clipEl("video", ctx.isVertical ? "clip-preview-video clip-preview-video-vertical" : "clip-preview-video");
    video.controls = true;
    video.preload = "none";
    Object.assign(ctx, { dialog, header, body, footer, video });
}

// Barra de timecode, FPS e posição ao vivo do playhead
function _buildClipMetaRow(ctx) {
    const metaRow = _clipEl("div", "clip-preview-meta-row");
    const metaLeft = _clipEl("div", "clip-preview-meta-left");
    ctx.rangeLabel = _clipEl("span", "clip-preview-range");
    ctx.rangeLabel.setAttribute("role", "status");
    ctx.rangeLabel.setAttribute("aria-atomic", "true");
    ctx.fpsBadge = _clipEl("span", "clip-preview-fps-badge", `${_formatPreviewFps(ctx.fps)} fps`);
    metaLeft.append(ctx.rangeLabel, ctx.fpsBadge);
    ctx.playheadReadout = _clipEl("span", "clip-preview-playhead-time", _formatPreviewTimecode(ctx.startSec));
    metaRow.append(metaLeft, ctx.playheadReadout);
    return metaRow;
}

function _buildClipHandle(kind, label, title) {
    const handle = _clipEl("div", `clip-preview-handle is-${kind}`);
    handle.setAttribute("role", "slider");
    handle.setAttribute("tabindex", "0");
    handle.setAttribute("aria-label", label);
    handle.title = title;
    return handle;
}

// Linha do tempo interativa (scrubber + faixa de recorte + alças + playhead)
function _buildClipTimeline(ctx) {
    const timeline = _clipEl("div", "clip-preview-timeline");
    timeline.setAttribute("role", "group");
    timeline.setAttribute("tabindex", "0");
    timeline.setAttribute("aria-label", "Linha do tempo interativa da pré-visualização");
    ctx.speechLayer = _clipEl("div", "clip-preview-speech-layer");
    ctx.waveformCanvas = _clipEl("canvas", "clip-preview-waveform");
    ctx.waveformCanvas.setAttribute("aria-hidden", "true");
    ctx.waveformCanvas.hidden = true;
    ctx.selectionBand = _clipEl("div", "clip-preview-selection");
    ctx.startHandle = _buildClipHandle("start", "Início do corte", "Arraste para ajustar o início");
    ctx.endHandle = _buildClipHandle("end", "Fim do corte", "Arraste para ajustar o fim");
    ctx.playheadEl = _clipEl("div", "clip-preview-playhead");
    ctx.playheadEl.setAttribute("aria-hidden", "true");
    timeline.append(ctx.speechLayer, ctx.waveformCanvas, ctx.selectionBand, ctx.startHandle, ctx.endHandle, ctx.playheadEl);
    ctx.timeline = timeline;
    return timeline;
}

function _setClipFps(ctx, nextVal) {
    const parsed = _parsePreviewFps(nextVal);
    if (!parsed) return;
    ctx.fps = parsed;
    ctx.frameStepSec = 1 / parsed;
    ctx.fpsBadge.textContent = `${_formatPreviewFps(parsed)} fps`;
}

function _getClipSpan(ctx) {
    const { duration } = ctx.video;
    if (duration && Number.isFinite(duration) && duration > 0) return duration;
    return Math.max(2, ctx.windowEnd - ctx.windowStart);
}

function _getClipWindow(ctx) {
    return [ctx.windowStart, ctx.windowStart + _getClipSpan(ctx)];
}

function _clipCurrentTime(ctx) {
    return Number.isFinite(ctx.video.currentTime) ? ctx.video.currentTime : 0;
}

function _moveClipStart(ctx, d) {
    ctx.startSec = Math.min(ctx.endSec - CLIP_PREVIEW_MIN_DURATION_SEC, Math.max(0, ctx.startSec + d));
    _refreshClip(ctx);
}

function _moveClipEnd(ctx, d) {
    ctx.endSec = Math.max(ctx.startSec + CLIP_PREVIEW_MIN_DURATION_SEC, Math.min(ctx.cap(), ctx.endSec + d));
    _refreshClip(ctx);
}

function _markClipStart(ctx) {
    const currentAbs = ctx.windowStart + _clipCurrentTime(ctx);
    ctx.startSec = Math.min(ctx.endSec - CLIP_PREVIEW_MIN_DURATION_SEC, Math.max(0, currentAbs));
    _refreshClip(ctx);
}

function _markClipEnd(ctx) {
    const currentAbs = ctx.windowStart + _clipCurrentTime(ctx);
    ctx.endSec = Math.max(ctx.startSec + CLIP_PREVIEW_MIN_DURATION_SEC, Math.min(ctx.cap(), currentAbs));
    _refreshClip(ctx);
}

function _buildClipTweakRow(ctx, boundary, label, move, markLabel, mark) {
    const clipTitle = ctx.opts.title || "Corte";
    const groupLabel = `Ajustar ${boundary} do corte ${clipTitle}`;
    const buttonContext = `no ${boundary} do corte ${clipTitle}`;
    const markContext = `do corte ${clipTitle}`;
    const buttons = [
        { label: "-1s", onClick: () => move(ctx, -1) },
        { label: "-1 quadro", onClick: () => move(ctx, -ctx.frameStepSec) },
        { label: "+1 quadro", onClick: () => move(ctx, ctx.frameStepSec) },
        { label: "+1s", onClick: () => move(ctx, 1) },
        {
            label: markLabel,
            context: markContext,
            className: "btn-tweak clip-preview-mark-btn",
            onClick: () => {
                if (ctx.video.src) mark(ctx);
            },
        },
    ];
    if (typeof createAdjustmentGroup === "function") {
        return createAdjustmentGroup({
            tag: "div",
            className: "highlight-tweak-row clip-preview-tweak-row",
            groupLabel,
            visibleLabel: label,
            labelClass: "clip-preview-row-label",
            buttonContext,
            buttons,
        });
    }
    const row = _clipEl("div", "highlight-tweak-row clip-preview-tweak-row");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", groupLabel);
    const labelEl = _clipEl("span", "clip-preview-row-label", label);
    labelEl.setAttribute("aria-hidden", "true");
    row.appendChild(labelEl);
    buttons.forEach(item => {
        const b = _clipButton(item.label, item.onClick, item.className || "btn-tweak");
        const contextText = item.context !== undefined ? item.context : buttonContext;
        b.setAttribute("aria-label", `${item.label} ${contextText}`.trim());
        row.appendChild(b);
    });
    return row;
}

function _buildClipLoadRow(ctx) {
    const loadRow = _clipEl("div", "highlight-tweak-row clip-preview-load-row");
    const addLoad = (label, getRange) => {
        const b = _clipButton(label, () => _loadClipPreview(ctx, getRange()), "btn-secondary btn-sm");
        ctx.loadBtns.push(b);
        loadRow.appendChild(b);
    };
    const edge = CLIP_PREVIEW_EDGE_SEC;
    addLoad("Testar o início (5 s antes e depois)", () => [ctx.startSec - edge, ctx.startSec + edge]);
    addLoad("Testar o fim (5 s antes e depois)", () => [ctx.endSec - edge, ctx.endSec + edge]);
    addLoad("Ver o trecho todo", () => [ctx.startSec - edge, ctx.endSec + edge]);
    return loadRow;
}

// Legenda compacta de atalhos de teclado
function _buildClipShortcutsBar() {
    const bar = _clipEl("div", "clip-preview-shortcuts");
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", "Atalhos de teclado da pré-visualização, ativos com foco no vídeo ou na linha do tempo");
    [
        ["Espaço", "Reproduzir"],
        ["I", "Início"],
        ["O", "Fim"],
        ["J / K / L", "Velocidade"],
        ["← / →", "1 quadro (Shift: 1s)"],
        ["C", "Capturar quadro"],
    ].forEach(([keys, desc]) => {
        const item = _clipEl("span", "clip-preview-shortcut-item");
        item.append(_clipEl("kbd", "", keys), _clipEl("span", "", desc));
        bar.appendChild(item);
    });
    return bar;
}

function _clearClipReverseTimer(ctx) {
    if (ctx.reverseTimer !== null) {
        clearInterval(ctx.reverseTimer);
        ctx.reverseTimer = null;
    }
}

function _stopClipShuttle(ctx, resetRate = true) {
    _clearClipReverseTimer(ctx);
    ctx.shuttleDir = 0;
    ctx.shuttleRateIdx = 0;
    if (resetRate) {
        try { ctx.video.playbackRate = 1; } catch (_) { /* falha ignorada */ }
    }
}

function _abortClipFetch(ctx) {
    if (ctx.activeAbortController) {
        try { ctx.activeAbortController.abort(); } catch (_) { /* falha ignorada */ }
        ctx.activeAbortController = null;
    }
    if (ctx.waveformAbortController) {
        try { ctx.waveformAbortController.abort(); } catch (_) { /* falha ignorada */ }
        ctx.waveformAbortController = null;
    }
}

function _clearClipWaveform(ctx) {
    ctx.waveformPeaks = [];
    if (!ctx.waveformCanvas) return;
    ctx.waveformCanvas.hidden = true;
    const g = typeof ctx.waveformCanvas.getContext === "function" ? ctx.waveformCanvas.getContext("2d") : null;
    if (g && typeof g.clearRect === "function") {
        g.clearRect(0, 0, ctx.waveformCanvas.width || 0, ctx.waveformCanvas.height || 0);
    }
}

function _resolveWaveformColor(canvas) {
    if (typeof getComputedStyle === "function") {
        try {
            const computed = getComputedStyle(canvas);
            const color = (computed?.color || "").trim();
            if (color) return color;
        } catch (_) { /* falha ignorada */ }
    }
    return "#9198a1";
}

function _drawClipWaveform(ctx) {
    const canvas = ctx.waveformCanvas;
    const peaks = ctx.waveformPeaks;
    if (!canvas || !Array.isArray(peaks) || peaks.length === 0) {
        if (canvas) canvas.hidden = true;
        return;
    }
    canvas.hidden = false;
    const rect = typeof canvas.getBoundingClientRect === "function"
        ? canvas.getBoundingClientRect()
        : { width: 0, height: 0 };
    const fallbackRect = ctx.timeline && typeof ctx.timeline.getBoundingClientRect === "function"
        ? ctx.timeline.getBoundingClientRect()
        : { width: 240, height: 58 };
    const cssW = rect.width > 0 ? rect.width : (fallbackRect.width > 0 ? fallbackRect.width : 240);
    const cssH = rect.height > 0 ? rect.height : Math.max(18, (fallbackRect.height || 58) - 18);
    const rawDpr = (typeof window !== "undefined" && Number.isFinite(window.devicePixelRatio) && window.devicePixelRatio > 0)
        ? window.devicePixelRatio
        : 1;
    const dpr = Math.min(2, rawDpr);
    const width = Math.max(1, Math.round(cssW * dpr));
    const height = Math.max(1, Math.round(cssH * dpr));
    if (canvas.width !== width) canvas.width = width;
    if (canvas.height !== height) canvas.height = height;
    const g = typeof canvas.getContext === "function" ? canvas.getContext("2d") : null;
    if (!g) return;
    g.clearRect(0, 0, width, height);
    g.fillStyle = _resolveWaveformColor(canvas);
    const n = peaks.length;
    const midY = height / 2;
    const maxHalfH = Math.max(1, (height - 4 * dpr) / 2);
    const step = width / n;
    const barW = Math.max(1, Math.floor(step * 0.6));
    const minHalfH = Math.max(1, Math.round(dpr));
    for (let i = 0; i < n; i += 1) {
        const val = Math.max(0, Math.min(1, Number(peaks[i]) || 0));
        const halfH = Math.max(minHalfH, val * maxHalfH);
        const x = Math.round(i * step + (step - barW) / 2);
        const y = Math.round(midY - halfH);
        const barH = Math.max(2, Math.round(halfH * 2));
        g.fillRect(x, y, barW, barH);
    }
}

function _bindClipWaveformObservers(ctx) {
    const redraw = () => {
        if (!ctx.closed && ctx.waveformPeaks.length > 0) _drawClipWaveform(ctx);
    };
    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
        window.addEventListener("resize", redraw);
        ctx.waveformCleanups.push(() => {
            if (typeof window.removeEventListener === "function") window.removeEventListener("resize", redraw);
        });
    }
    if (typeof ResizeObserver === "function" && ctx.timeline) {
        try {
            const ro = new ResizeObserver(redraw);
            ro.observe(ctx.timeline);
            ctx.waveformCleanups.push(() => ro.disconnect());
        } catch (_) { /* falha ignorada */ }
    }
    if (typeof MutationObserver === "function" && typeof document !== "undefined" && document.documentElement) {
        try {
            const mo = new MutationObserver(redraw);
            mo.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
            ctx.waveformCleanups.push(() => mo.disconnect());
        } catch (_) { /* falha ignorada */ }
    }
    if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
        for (const query of ["(forced-colors: active)", "(prefers-contrast: more)"]) {
            try {
                const mq = window.matchMedia(query);
                if (mq && typeof mq.addEventListener === "function") {
                    mq.addEventListener("change", redraw);
                    ctx.waveformCleanups.push(() => mq.removeEventListener("change", redraw));
                }
            } catch (_) { /* falha ignorada */ }
        }
    }
}

async function _loadClipWaveform(ctx, a, b, seq, controller) {
    if (typeof apiJson !== "function") return;
    const params = new URLSearchParams({
        start: a.toFixed(2),
        end: b.toFixed(2),
        bins: String(CLIP_PREVIEW_WAVEFORM_BINS),
    });
    const url = `/api/video/waveform/${ctx.opts.videoId}?${params.toString()}`;
    const init = { method: "GET" };
    if (controller) init.signal = controller.signal;
    try {
        const data = await apiJson(url, init);
        if (ctx.closed || seq !== ctx.loadSeq || !ctx.dialog.open) return;
        if (data?.has_audio && Array.isArray(data.peaks) && data.peaks.length > 0) {
            ctx.waveformPeaks = data.peaks;
            _drawClipWaveform(ctx);
        } else {
            _clearClipWaveform(ctx);
        }
    } catch (_) {
        if (ctx.closed || seq !== ctx.loadSeq) return;
        _clearClipWaveform(ctx);
    } finally {
        if (ctx.waveformAbortController === controller) ctx.waveformAbortController = null;
    }
}

function _clipClientXToTime(ctx, clientX) {
    const rect = typeof ctx.timeline.getBoundingClientRect === "function"
        ? ctx.timeline.getBoundingClientRect()
        : { left: 0, width: 1 };
    const width = rect.width > 0 ? rect.width : 1;
    const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / width));
    const [w0, w1] = _getClipWindow(ctx);
    return w0 + ratio * Math.max(1, w1 - w0);
}

function _applyClipDrag(ctx, clientX) {
    const [w0, w1] = _getClipWindow(ctx);
    const t = _clipClientXToTime(ctx, clientX);
    if (ctx.dragMode === "start") {
        const minStart = Math.max(0, w0);
        const maxStart = Math.min(w1, ctx.endSec - CLIP_PREVIEW_MIN_DURATION_SEC);
        if (maxStart >= minStart) ctx.startSec = Math.max(minStart, Math.min(maxStart, t));
        _refreshClip(ctx);
    } else if (ctx.dragMode === "end") {
        const minEnd = Math.max(w0, ctx.startSec + CLIP_PREVIEW_MIN_DURATION_SEC);
        const maxEnd = Math.min(ctx.cap(), w1);
        if (maxEnd >= minEnd) ctx.endSec = Math.max(minEnd, Math.min(maxEnd, t));
        _refreshClip(ctx);
    } else if (ctx.dragMode === "seek") {
        _stopClipShuttle(ctx, true);
        const rel = Math.max(0, Math.min(_getClipSpan(ctx), t - w0));
        try { ctx.video.currentTime = rel; } catch (_) { /* falha ignorada */ }
        _updateClipPlayhead(ctx);
    }
}

// Devolve { start, stop } do arraste; os ouvintes globais só existem enquanto se arrasta.
function _createClipDrag(ctx) {
    const isOtherPointer = (e) =>
        ctx.dragPointerId !== null && e.pointerId !== undefined && e.pointerId !== ctx.dragPointerId;
    const onMove = (e) => {
        if (ctx.dragMode === null || isOtherPointer(e)) return;
        _applyClipDrag(ctx, e.clientX);
    };
    const toggleWindowListeners = (method) => {
        if (typeof window === "undefined" || typeof window[method] !== "function") return;
        window[method]("pointermove", onMove);
        window[method]("pointerup", onUp);
        window[method]("pointercancel", onUp);
    };
    const stop = () => {
        if (ctx.dragMode === null) return;
        const wasHandleDrag = ctx.dragMode === "start" || ctx.dragMode === "end";
        ctx.dragMode = null;
        ctx.dragPointerId = null;
        toggleWindowListeners("removeEventListener");
        if (wasHandleDrag) {
            ctx.rangeLabel.removeAttribute("aria-live");
            if (!ctx.closed) {
                const finalText = _formatClipRangeLabel(ctx);
                if (typeof requestAnimationFrame === "function") {
                    ctx.rangeLabel.textContent = "";
                    requestAnimationFrame(() => {
                        if (!ctx.closed && ctx.dragMode === null) {
                            ctx.rangeLabel.textContent = finalText;
                        }
                    });
                } else {
                    ctx.rangeLabel.textContent = finalText;
                }
            }
        }
    };
    function onUp(e) {
        if (ctx.dragMode === null || isOtherPointer(e)) return;
        stop();
    }
    const start = (mode, e) => {
        if (e.button !== undefined && e.button !== 0) return;
        e.preventDefault();
        e.stopPropagation();
        ctx.dragMode = mode;
        ctx.dragPointerId = e.pointerId ?? null;
        if (mode === "start" || mode === "end") {
            ctx.rangeLabel.setAttribute("aria-live", "off");
        }
        _applyClipDrag(ctx, e.clientX);
        toggleWindowListeners("addEventListener");
    };
    return { start, stop };
}

function _isClipSpeechTarget(target) {
    if (!target || typeof target !== "object") return false;
    if (typeof target.closest === "function") return Boolean(target.closest(".clip-preview-speech"));
    return String(target.className || "").split(/\s+/).includes("clip-preview-speech");
}

function _bindClipDrag(ctx) {
    ctx.drag = _createClipDrag(ctx);
    ctx.startHandle.addEventListener("pointerdown", (e) => ctx.drag.start("start", e));
    ctx.endHandle.addEventListener("pointerdown", (e) => ctx.drag.start("end", e));
    ctx.timeline.addEventListener("pointerdown", (e) => {
        if (e.target === ctx.startHandle || e.target === ctx.endHandle || _isClipSpeechTarget(e.target)) return;
        ctx.drag.start("seek", e);
    });
}

function _updateClipPlayhead(ctx) {
    const [w0, w1] = _getClipWindow(ctx);
    const span = Math.max(1, w1 - w0);
    const abs = w0 + _clipCurrentTime(ctx);
    const pct = Math.max(0, Math.min(100, ((abs - w0) / span) * 100));
    ctx.playheadEl.style.left = `${pct}%`;
    ctx.playheadReadout.textContent = _formatPreviewTimecode(abs);
}

function _formatClipSpeechLabel(seg) {
    const startLabel = formatSecondsToHHMMSS(seg.start);
    const speaker = String(seg.speaker || "").trim() || "Discord";
    const text = String(seg.text || "").trim();
    return text ? `${startLabel} [${speaker}] ${text}` : `${startLabel} [${speaker}]`;
}

function _drawClipSpeech(ctx, w0, w1) {
    const boundsKey = `${w0.toFixed(2)}_${w1.toFixed(2)}`;
    if (boundsKey === ctx.lastSpeechBoundsKey) return;
    ctx.lastSpeechBoundsKey = boundsKey;
    ctx.speechLayer.replaceChildren();
    if (ctx.speechReadout) ctx.speechReadout.textContent = "";
    const span = Math.max(1, w1 - w0);
    let visibleCount = 0;
    (typeof activeSegments !== "undefined" ? activeSegments : []).forEach(seg => {
        if (seg.end < w0 || seg.start > w1) return;
        visibleCount += 1;
        const label = _formatClipSpeechLabel(seg);
        const el = _clipEl("button", "clip-preview-speech");
        el.type = "button";
        el.setAttribute("aria-label", label);
        el.title = label;
        const showReadout = () => {
            if (ctx.speechReadout) ctx.speechReadout.textContent = label;
        };
        el.addEventListener("focus", showReadout);
        el.addEventListener("mouseenter", showReadout);
        el.addEventListener("click", () => {
            _stopClipShuttle(ctx, true);
            const [curW0] = _getClipWindow(ctx);
            const rel = Math.max(0, Math.min(_getClipSpan(ctx), seg.start - curW0));
            try { ctx.video.currentTime = rel; } catch (_) { /* falha ignorada */ }
            _updateClipPlayhead(ctx);
        });
        const leftPct = Math.max(0, ((seg.start - w0) / span) * 100);
        const widthPct = Math.max(0.4, ((Math.min(seg.end, w1) - Math.max(seg.start, w0)) / span) * 100);
        el.style.left = `${leftPct}%`;
        el.style.width = `${widthPct}%`;
        ctx.speechLayer.appendChild(el);
    });
    ctx.visibleSpeechCount = visibleCount;
}

function _formatClipPrecise(sec) {
    if (typeof formatSecondsPrecise === "function") return formatSecondsPrecise(sec);
    return formatSecondsToHHMMSS(sec);
}

function _drawClipHandle(handle, value, [w0, w1], [min, max]) {
    const inWindow = value >= w0 && value <= w1;
    handle.hidden = !inWindow;
    if (!inWindow) return;
    handle.style.left = `${((value - w0) / Math.max(1, w1 - w0)) * 100}%`;
    handle.setAttribute("aria-valuemin", String(Math.round(min)));
    handle.setAttribute("aria-valuemax", String(Math.round(max)));
    handle.setAttribute("aria-valuenow", String(Math.round(value)));
    handle.setAttribute("aria-valuetext", _formatClipPrecise(value));
}

function _drawClipTimeline(ctx, w0, w1) {
    const span = Math.max(1, w1 - w0);
    _drawClipSpeech(ctx, w0, w1);
    const speechCount = Number(ctx.visibleSpeechCount) || 0;
    const speechDesc = speechCount === 1 ? "1 trecho de fala visível" : `${speechCount} trechos de fala visíveis`;
    ctx.timeline.setAttribute(
        "aria-label",
        `Linha do tempo da pré-visualização de ${formatSecondsToHHMMSS(w0)} até ${formatSecondsToHHMMSS(w1)}, ${speechDesc}`
    );
    if (ctx.waveformPeaks.length > 0) _drawClipWaveform(ctx);
    const selStart = Math.max(w0, ctx.startSec);
    const selEnd = Math.min(w1, ctx.endSec);
    ctx.selectionBand.hidden = !(selEnd > selStart);
    if (selEnd > selStart) {
        ctx.selectionBand.style.left = `${((selStart - w0) / span) * 100}%`;
        ctx.selectionBand.style.width = `${((selEnd - selStart) / span) * 100}%`;
    }
    _drawClipHandle(ctx.startHandle, ctx.startSec, [w0, w1],
        [Math.max(0, w0), Math.min(w1, ctx.endSec - CLIP_PREVIEW_MIN_DURATION_SEC)]);
    _drawClipHandle(ctx.endHandle, ctx.endSec, [w0, w1],
        [Math.max(w0, ctx.startSec + CLIP_PREVIEW_MIN_DURATION_SEC), Math.min(ctx.cap(), w1)]);
    _updateClipPlayhead(ctx);
}

function _formatClipRangeLabel(ctx) {
    const rawDur = Math.max(CLIP_PREVIEW_MIN_DURATION_SEC, ctx.endSec - ctx.startSec);
    const roundedTenth = Math.round(rawDur * 10) / 10;
    const durText = Number.isInteger(roundedTenth)
        ? `${roundedTenth}s`
        : `${roundedTenth.toFixed(1).replace(".", ",")}s`;
    return `${_formatClipPrecise(ctx.startSec)} até ${_formatClipPrecise(ctx.endSec)} (${durText})`;
}

function _refreshClip(ctx) {
    const nextRangeText = _formatClipRangeLabel(ctx);
    if (ctx.rangeLabel.textContent !== nextRangeText) {
        ctx.rangeLabel.textContent = nextRangeText;
    }
    const [w0, w1] = _getClipWindow(ctx);
    _drawClipTimeline(ctx, w0, w1);
}

function _nextShuttleRateIdx(ctx) {
    return Math.min(CLIP_PREVIEW_SHUTTLE_RATES.length - 1, ctx.shuttleRateIdx + 1);
}

function _shuttleClipForward(ctx) {
    _clearClipReverseTimer(ctx);
    if (ctx.shuttleDir !== 1 || ctx.video.paused) {
        ctx.shuttleDir = 1;
        ctx.shuttleRateIdx = 0;
    } else {
        ctx.shuttleRateIdx = _nextShuttleRateIdx(ctx);
    }
    ctx.video.playbackRate = CLIP_PREVIEW_SHUTTLE_RATES[ctx.shuttleRateIdx];
    ctx.video.play().catch(() => { /* falha ignorada */ });
}

function _shuttleClipBackward(ctx) {
    const { video } = ctx;
    if (ctx.shuttleDir === 1 && ctx.shuttleRateIdx > 0) {
        ctx.shuttleRateIdx -= 1;
        video.playbackRate = CLIP_PREVIEW_SHUTTLE_RATES[ctx.shuttleRateIdx];
        return;
    }
    _clearClipReverseTimer(ctx);
    video.pause();
    video.playbackRate = 1;
    if (ctx.shuttleDir !== -1) {
        ctx.shuttleDir = -1;
        ctx.shuttleRateIdx = 0;
    } else {
        ctx.shuttleRateIdx = _nextShuttleRateIdx(ctx);
    }
    const revRate = CLIP_PREVIEW_SHUTTLE_RATES[ctx.shuttleRateIdx];
    const stepBack = () => {
        const nextTime = Math.max(0, _clipCurrentTime(ctx) - 0.1 * revRate);
        video.currentTime = nextTime;
        _updateClipPlayhead(ctx);
        if (nextTime <= 0) _stopClipShuttle(ctx, true);
    };
    stepBack();
    if (ctx.shuttleDir === -1) ctx.reverseTimer = setInterval(stepBack, 100);
}

function _toggleClipPlayback(ctx) {
    _stopClipShuttle(ctx, true);
    if (ctx.video.paused) {
        ctx.video.play().catch(() => { /* falha ignorada */ });
    } else {
        ctx.video.pause();
    }
}

function _stepClipByArrow(ctx, e, key) {
    const delta = (e.shiftKey ? 1 : ctx.frameStepSec) * (key === "ArrowRight" ? 1 : -1);
    if (e.target === ctx.startHandle) {
        _moveClipStart(ctx, delta);
        return;
    }
    if (e.target === ctx.endHandle) {
        _moveClipEnd(ctx, delta);
        return;
    }
    _stopClipShuttle(ctx, true);
    ctx.video.pause();
    ctx.video.currentTime = Math.max(0, Math.min(_getClipSpan(ctx), _clipCurrentTime(ctx) + delta));
    _updateClipPlayhead(ctx);
}

function _setClipStatus(ctx, text, kind = "") {
    if (!ctx.status) return;
    ctx.status.textContent = text;
    if (ctx.status.classList) {
        ctx.status.classList.remove("is-success", "is-error");
        if (kind === "success") ctx.status.classList.add("is-success");
        else if (kind === "error") ctx.status.classList.add("is-error");
    }
}

async function _captureClipFrame(ctx) {
    if (ctx.closed || ctx.capturingFrame || !ctx.video.src) return;
    const rawAbs = ctx.windowStart + _clipCurrentTime(ctx);
    const capVal = ctx.cap();
    const timeSec = Number.isFinite(capVal) ? Math.min(capVal, Math.max(0, rawAbs)) : Math.max(0, rawAbs);
    ctx.capturingFrame = true;
    if (ctx.captureBtn) ctx.captureBtn.disabled = true;
    _setClipStatus(ctx, "Capturando quadro em 1280x720...");
    try {
        const res = await apiJson(`/api/thumbnails/${ctx.opts.videoId}/capture`, {
            method: "POST",
            body: { time_sec: timeSec },
        });
        if (ctx.closed) return;
        const timeLabel = (res && res.frame && typeof res.frame.time_label === "string" && res.frame.time_label)
            ? res.frame.time_label
            : formatSecondsToHHMMSS(timeSec);
        _setClipStatus(ctx, `Quadro ${timeLabel} salvo em 1280x720 nas miniaturas da Etapa 4.`, "success");
        if (typeof showToast === "function") {
            showToast(`Quadro ${timeLabel} salvo em 1280x720 nas miniaturas da Etapa 4.`, { kind: "ok" });
        }
        if (
            res &&
            res.thumbnails &&
            typeof renderThumbnails === "function" &&
            (typeof activeVideoId === "undefined" || activeVideoId === ctx.opts.videoId)
        ) {
            renderThumbnails(res.thumbnails);
        }
    } catch (e) {
        if (ctx.closed) return;
        const msg = typeof formatApiError === "function"
            ? formatApiError(e, "Não foi possível capturar este quadro.")
            : String((e && e.message) || e || "Erro ao capturar quadro.");
        _setClipStatus(ctx, `Não foi possível capturar o quadro: ${msg}`, "error");
        if (typeof showToast === "function") {
            showToast(`Não foi possível capturar o quadro: ${msg}`, { kind: "error" });
        }
    } finally {
        ctx.capturingFrame = false;
        if (!ctx.closed && ctx.captureBtn) {
            ctx.captureBtn.disabled = !ctx.video.src;
        }
    }
}

const CLIP_PREVIEW_KEY_ACTIONS = {
    i: (ctx) => _markClipStart(ctx),
    o: (ctx) => _markClipEnd(ctx),
    k: (ctx) => { _stopClipShuttle(ctx, true); ctx.video.pause(); },
    l: (ctx) => _shuttleClipForward(ctx),
    j: (ctx) => _shuttleClipBackward(ctx),
    c: (ctx) => { _captureClipFrame(ctx); },
};

function _handleClipKey(ctx, e) {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (_isTextInputTarget(e.target) || !_isClipPlayerTarget(ctx, e.target)) return;
    const key = e.key || "";
    const lower = key.toLowerCase();
    if (e.code === "Space" || key === " ") {
        e.preventDefault();
        _toggleClipPlayback(ctx);
    } else if (Object.hasOwn(CLIP_PREVIEW_KEY_ACTIONS, lower)) {
        e.preventDefault();
        CLIP_PREVIEW_KEY_ACTIONS[lower](ctx);
    } else if (key === "ArrowLeft" || key === "ArrowRight") {
        e.preventDefault();
        _stepClipByArrow(ctx, e, key);
    }
}

function _disposeClipPreview(ctx) {
    const { video } = ctx;
    ctx.closed = true;
    ctx.loadSeq += 1;
    _abortClipFetch(ctx);
    for (const cleanup of ctx.waveformCleanups) {
        try { cleanup(); } catch (_) { /* falha ignorada */ }
    }
    ctx.waveformCleanups = [];
    _stopClipShuttle(ctx, true);
    ctx.drag.stop();
    try { video.pause(); } catch (_) { /* falha ignorada */ }
    try { video.playbackRate = 1; } catch (_) { /* falha ignorada */ }
    video.removeAttribute("src");
    video.src = "";
    try { video.load(); } catch (_) { /* falha ignorada */ }
    ctx.dialog.remove();
}

function _buildClipPreviewUrls(ctx, a, b) {
    const params = new URLSearchParams({ start: a.toFixed(2), end: b.toFixed(2) });
    if (ctx.isVertical) {
        params.set("orientation", "9_16");
        params.set("vertical_layout", ctx.verticalLayout);
        params.set("cam_corner", ctx.camCorner);
    }
    const baseUrl = `/api/video/preview/${ctx.opts.videoId}?${params.toString()}`;
    const apiToken = typeof BANIDO_API_TOKEN === "string" ? BANIDO_API_TOKEN : "";
    const streamUrl = apiToken ? `${baseUrl}&token=${encodeURIComponent(apiToken)}` : baseUrl;
    return { baseUrl, streamUrl };
}

// Gera a prévia pedindo 1 byte e devolve o cabeçalho de FPS; o vídeo depois faz streaming da mesma URL.
async function _requestClipPreview(url, controller) {
    const fetchOpts = { headers: { Range: "bytes=0-0" } };
    if (controller) fetchOpts.signal = controller.signal;
    const res = await fetch(url, fetchOpts);
    if (!res.ok) throw await apiErrorFromResponse(res);
    if (res.body && typeof res.body.cancel === "function") {
        res.body.cancel().catch(() => { /* falha ignorada */ });
    }
    return res.headers && typeof res.headers.get === "function" ? res.headers.get("X-Video-Fps") : null;
}

function _showClipStream(ctx, streamUrl, a, b) {
    ctx.windowStart = a;
    ctx.windowEnd = b;
    ctx.lastSpeechBoundsKey = "";
    ctx.video.preload = "auto";
    ctx.video.playbackRate = 1;
    ctx.video.src = streamUrl;
    if (ctx.captureBtn && !ctx.capturingFrame) ctx.captureBtn.disabled = false;
    _refreshClip(ctx);
    _setClipStatus(ctx, `Prévia de ${_formatClipPrecise(a)} a ${_formatClipPrecise(b)}.`);
    ctx.video.play().catch(() => { /* autoplay bloqueado pelo navegador */ });
}

function _limitClipRange(ctx, rawStart, rawEnd) {
    const a = Math.max(0, rawStart);
    let b = Math.min(ctx.cap(), Math.max(a + 2, rawEnd));
    if (b - a > CLIP_PREVIEW_MAX_SEC) {
        b = a + CLIP_PREVIEW_MAX_SEC;
        _setClipStatus(ctx, "O trecho é longo: a prévia mostra os primeiros 2 minutos.");
    } else {
        _setClipStatus(ctx, "Gerando a prévia, isso leva alguns segundos...");
    }
    return [a, b];
}

async function _loadClipPreview(ctx, [rawStart, rawEnd]) {
    const seq = ++ctx.loadSeq;
    _abortClipFetch(ctx);
    _clearClipWaveform(ctx);
    _stopClipShuttle(ctx, true);
    const [a, b] = _limitClipRange(ctx, rawStart, rawEnd);
    ctx.loadBtns.forEach(x => { x.disabled = true; });
    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const waveformController = typeof AbortController !== "undefined" ? new AbortController() : null;
    ctx.activeAbortController = controller;
    ctx.waveformAbortController = waveformController;
    const { baseUrl, streamUrl } = _buildClipPreviewUrls(ctx, a, b);
    const isCurrent = () => !ctx.closed && seq === ctx.loadSeq;
    _loadClipWaveform(ctx, a, b, seq, waveformController);

    try {
        const headerFps = await _requestClipPreview(baseUrl, controller);
        if (!isCurrent() || !ctx.dialog.open) return;
        if (headerFps) _setClipFps(ctx, headerFps);
        _showClipStream(ctx, streamUrl, a, b);
    } catch (e) {
        if (e && e.name === "AbortError") return;
        if (isCurrent()) ctx.status.textContent = "Não foi possível gerar a prévia: " + formatApiError(e);
    } finally {
        if (ctx.activeAbortController === controller) ctx.activeAbortController = null;
        if (isCurrent()) ctx.loadBtns.forEach(x => { x.disabled = false; });
    }
}

function _buildClipFooter(ctx) {
    const { onApply, suggestion } = ctx.opts;
    ctx.captureBtn = _clipButton("Capturar quadro (C)", () => _captureClipFrame(ctx), "btn-secondary clip-preview-capture-btn");
    ctx.captureBtn.disabled = true;
    ctx.footer.append(
        ctx.captureBtn,
        _clipButton("Usar estes tempos", () => {
            if (typeof onApply === "function") onApply(ctx.startSec, ctx.endSec);
            closeDialog(ctx.dialog);
        }, "btn-primary")
    );
    if (suggestion && Number.isFinite(suggestion.start) && Number.isFinite(suggestion.end)) {
        ctx.footer.prepend(_clipButton("Usar a sugestão", () => {
            ctx.startSec = suggestion.start;
            ctx.endSec = suggestion.end;
            _refreshClip(ctx);
        }, "btn-secondary"));
    }
}

function _buildClipBody(ctx) {
    const metaRow = _buildClipMetaRow(ctx);
    const timeline = _buildClipTimeline(ctx);
    ctx.speechReadout = _clipEl("p", "field-hint clip-preview-speech-readout");
    ctx.speechReadout.setAttribute("aria-live", "polite");
    const startRow = _buildClipTweakRow(ctx, "início", "Início:", _moveClipStart, "Início = ponto atual", _markClipStart);
    const endRow = _buildClipTweakRow(ctx, "fim", "Fim:", _moveClipEnd, "Fim = ponto atual", _markClipEnd);
    const loadRow = _buildClipLoadRow(ctx);
    ctx.status = _clipEl("p", "field-hint clip-preview-status",
        "Escolha uma das prévias abaixo. A prévia é uma cópia leve e fica só no disco temporário.");
    ctx.status.setAttribute("role", "status");
    ctx.status.setAttribute("aria-atomic", "true");
    const notice = _clipEl("p", "field-hint clip-preview-notice", ctx.isVertical
        ? "Prévia no enquadramento vertical 9:16 escolhido. Na exportação final 1080x1920 o corte já começa exatamente no quadro pedido."
        : "Aviso: sem a opção de corte exato, o corte real começa no quadro-chave anterior e pode ter 1 ou 2 segundos a mais no início. A prévia mostra o ponto pedido.");
    ctx.body.append(ctx.video, metaRow, timeline, ctx.speechReadout, startRow, endRow, loadRow,
        _buildClipShortcutsBar(), ctx.status, notice);
}

function openClipPreview(opts) {
    const ctx = _createClipState(opts);
    _buildClipShell(ctx);
    _buildClipBody(ctx);
    _buildClipFooter(ctx);
    _bindClipDrag(ctx);
    _bindClipWaveformObservers(ctx);

    ctx.video.addEventListener("loadedmetadata", () => _refreshClip(ctx));
    ctx.video.addEventListener("timeupdate", () => _updateClipPlayhead(ctx));
    ctx.video.addEventListener("seeked", () => _updateClipPlayhead(ctx));
    ctx.dialog.addEventListener("keydown", (e) => _handleClipKey(ctx, e));
    ctx.dialog.addEventListener("close", () => _disposeClipPreview(ctx));

    ctx.dialog.append(ctx.header, ctx.body, ctx.footer);
    document.body.appendChild(ctx.dialog);
    openDialogModal(ctx.dialog);
    _refreshClip(ctx);
    _loadClipPreview(ctx, [ctx.startSec - CLIP_PREVIEW_EDGE_SEC, ctx.endSec + CLIP_PREVIEW_EDGE_SEC]);
}
