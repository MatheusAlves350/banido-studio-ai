// C1: pré-visualização do corte antes de exportar.
// A prévia é uma cópia leve (360p) gerada sob demanda pelo servidor; o arquivo original nunca é alterado.
const CLIP_PREVIEW_DEFAULT_FPS = 30;     // fallback quando o FPS de origem não está disponível
const CLIP_PREVIEW_EDGE_SEC = 5;         // folga para testar as bordas
const CLIP_PREVIEW_MAX_SEC = 120;        // limite do servidor por prévia
const CLIP_PREVIEW_MIN_DURATION_SEC = 1; // duração mínima de um corte
const CLIP_PREVIEW_SHUTTLE_RATES = [1, 1.5, 2, 4];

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

function openClipPreview(opts) {
    const {
        videoId,
        title,
        totalDurationSec = 0,
        onApply,
        suggestion,
        orientation = "16_9",
        verticalLayout = "center_crop",
        camCorner = "top_left",
    } = opts;
    const isVertical = orientation === "9_16";
    let startSec = opts.startSec;
    let endSec = opts.endSec;
    let fps = _parsePreviewFps(opts.fps) || CLIP_PREVIEW_DEFAULT_FPS;
    let frameStepSec = 1 / fps;

    const cap = () => (totalDurationSec > 0 ? totalDurationSec : Infinity);
    let windowStart = Math.max(0, startSec - CLIP_PREVIEW_EDGE_SEC);
    let windowEnd = Math.min(cap(), Math.max(windowStart + 2, endSec + CLIP_PREVIEW_EDGE_SEC));

    const dialog = document.createElement("dialog");
    dialog.className = "app-dialog modal-card clip-preview-card";
    dialog.setAttribute("closedby", "any");
    dialog.setAttribute("aria-label", "Pré-visualizar o corte");

    const header = document.createElement("div");
    header.className = "modal-header";
    const h = document.createElement("h3");
    h.textContent = `Pré-visualizar: ${title || "Corte"}`;
    const btnClose = document.createElement("button");
    btnClose.type = "button";
    btnClose.className = "btn-close";
    btnClose.setAttribute("aria-label", "Fechar");
    btnClose.textContent = "Fechar";
    header.append(h, btnClose);

    const body = document.createElement("div");
    body.className = "modal-body clip-preview-body";

    const video = document.createElement("video");
    video.controls = true;
    video.className = isVertical ? "clip-preview-video clip-preview-video-vertical" : "clip-preview-video";
    video.preload = "none";

    // Barra de timecode, FPS e posição ao vivo do playhead
    const metaRow = document.createElement("div");
    metaRow.className = "clip-preview-meta-row";

    const metaLeft = document.createElement("div");
    metaLeft.className = "clip-preview-meta-left";

    const rangeLabel = document.createElement("span");
    rangeLabel.className = "clip-preview-range";

    const fpsBadge = document.createElement("span");
    fpsBadge.className = "clip-preview-fps-badge";
    fpsBadge.textContent = `${_formatPreviewFps(fps)} fps`;

    metaLeft.append(rangeLabel, fpsBadge);

    const playheadReadout = document.createElement("span");
    playheadReadout.className = "clip-preview-playhead-time";
    playheadReadout.textContent = _formatPreviewTimecode(startSec);

    metaRow.append(metaLeft, playheadReadout);

    // Linha do tempo interativa (scrubber + faixa de recorte + alças + playhead)
    const timeline = document.createElement("div");
    timeline.className = "clip-preview-timeline";
    timeline.setAttribute("aria-label", "Linha do tempo interativa da pré-visualização");

    const speechLayer = document.createElement("div");
    speechLayer.className = "clip-preview-speech-layer";

    const selectionBand = document.createElement("div");
    selectionBand.className = "clip-preview-selection";

    const startHandle = document.createElement("div");
    startHandle.className = "clip-preview-handle is-start";
    startHandle.setAttribute("role", "slider");
    startHandle.setAttribute("tabindex", "0");
    startHandle.setAttribute("aria-label", "Início do corte");
    startHandle.title = "Arraste para ajustar o início";

    const endHandle = document.createElement("div");
    endHandle.className = "clip-preview-handle is-end";
    endHandle.setAttribute("role", "slider");
    endHandle.setAttribute("tabindex", "0");
    endHandle.setAttribute("aria-label", "Fim do corte");
    endHandle.title = "Arraste para ajustar o fim";

    const playheadEl = document.createElement("div");
    playheadEl.className = "clip-preview-playhead";
    playheadEl.setAttribute("aria-hidden", "true");

    timeline.append(speechLayer, selectionBand, startHandle, endHandle, playheadEl);

    const mkBtn = (label, onClick, extra = "btn-tweak") => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = extra;
        b.textContent = label;
        b.addEventListener("click", onClick);
        return b;
    };

    const setFps = (nextVal) => {
        const parsed = _parsePreviewFps(nextVal);
        if (!parsed) return;
        fps = parsed;
        frameStepSec = 1 / fps;
        fpsBadge.textContent = `${_formatPreviewFps(fps)} fps`;
    };

    const getVideoSpan = () => {
        if (video.duration && Number.isFinite(video.duration) && video.duration > 0) {
            return video.duration;
        }
        return Math.max(2, windowEnd - windowStart);
    };

    const getWindowBounds = () => {
        const w0 = windowStart;
        const w1 = w0 + getVideoSpan();
        return [w0, w1];
    };

    const moveStart = (d) => {
        startSec = Math.min(endSec - CLIP_PREVIEW_MIN_DURATION_SEC, Math.max(0, startSec + d));
        refresh();
    };
    const moveEnd = (d) => {
        endSec = Math.max(startSec + CLIP_PREVIEW_MIN_DURATION_SEC, Math.min(cap(), endSec + d));
        refresh();
    };
    const markStartAtCurrent = () => {
        const currentAbs = windowStart + (Number.isFinite(video.currentTime) ? video.currentTime : 0);
        startSec = Math.min(endSec - CLIP_PREVIEW_MIN_DURATION_SEC, Math.max(0, currentAbs));
        refresh();
    };
    const markEndAtCurrent = () => {
        const currentAbs = windowStart + (Number.isFinite(video.currentTime) ? video.currentTime : 0);
        endSec = Math.max(startSec + CLIP_PREVIEW_MIN_DURATION_SEC, Math.min(cap(), currentAbs));
        refresh();
    };

    const startRow = document.createElement("div");
    startRow.className = "highlight-tweak-row clip-preview-tweak-row";
    const startLbl = document.createElement("span");
    startLbl.className = "clip-preview-row-label";
    startLbl.textContent = "Início:";
    const btnStartNow = mkBtn("Início = ponto atual", () => {
        if (video.src) markStartAtCurrent();
    }, "btn-tweak clip-preview-mark-btn");
    startRow.append(
        startLbl,
        mkBtn("-1s", () => moveStart(-1)),
        mkBtn("-1 quadro", () => moveStart(-frameStepSec)),
        mkBtn("+1 quadro", () => moveStart(frameStepSec)),
        mkBtn("+1s", () => moveStart(1)),
        btnStartNow
    );

    const endRow = document.createElement("div");
    endRow.className = "highlight-tweak-row clip-preview-tweak-row";
    const endLbl = document.createElement("span");
    endLbl.className = "clip-preview-row-label";
    endLbl.textContent = "Fim:";
    const btnEndNow = mkBtn("Fim = ponto atual", () => {
        if (video.src) markEndAtCurrent();
    }, "btn-tweak clip-preview-mark-btn");
    endRow.append(
        endLbl,
        mkBtn("-1s", () => moveEnd(-1)),
        mkBtn("-1 quadro", () => moveEnd(-frameStepSec)),
        mkBtn("+1 quadro", () => moveEnd(frameStepSec)),
        mkBtn("+1s", () => moveEnd(1)),
        btnEndNow
    );

    const loadRow = document.createElement("div");
    loadRow.className = "highlight-tweak-row clip-preview-load-row";
    const loadBtns = [];
    const addLoad = (label, getRange) => {
        const b = mkBtn(label, () => loadPreview(getRange()), "btn-secondary btn-sm");
        loadBtns.push(b);
        loadRow.appendChild(b);
    };
    addLoad("Testar o início (5 s antes e depois)", () => [startSec - CLIP_PREVIEW_EDGE_SEC, startSec + CLIP_PREVIEW_EDGE_SEC]);
    addLoad("Testar o fim (5 s antes e depois)", () => [endSec - CLIP_PREVIEW_EDGE_SEC, endSec + CLIP_PREVIEW_EDGE_SEC]);
    addLoad("Ver o trecho todo", () => [startSec - CLIP_PREVIEW_EDGE_SEC, endSec + CLIP_PREVIEW_EDGE_SEC]);

    // Legenda compacta de atalhos de teclado
    const shortcutsBar = document.createElement("div");
    shortcutsBar.className = "clip-preview-shortcuts";
    shortcutsBar.setAttribute("aria-label", "Atalhos de teclado da pré-visualização");
    [
        ["Espaço", "Reproduzir"],
        ["I", "Início"],
        ["O", "Fim"],
        ["J / K / L", "Velocidade"],
        ["← / →", "1 quadro (Shift: 1s)"],
    ].forEach(([keys, desc]) => {
        const item = document.createElement("span");
        item.className = "clip-preview-shortcut-item";
        const kbd = document.createElement("kbd");
        kbd.textContent = keys;
        const txt = document.createElement("span");
        txt.textContent = desc;
        item.append(kbd, txt);
        shortcutsBar.appendChild(item);
    });

    const status = document.createElement("p");
    status.className = "field-hint clip-preview-status";
    status.textContent = "Escolha uma das prévias abaixo. A prévia é uma cópia leve e fica só no disco temporário.";

    const notice = document.createElement("p");
    notice.className = "field-hint clip-preview-notice";
    notice.textContent = isVertical
        ? "Prévia no enquadramento vertical 9:16 escolhido. Na exportação final 1080x1920 o corte já começa exatamente no quadro pedido."
        : "Aviso: sem a opção de corte exato, o corte real começa no quadro-chave anterior e pode ter 1 ou 2 segundos a mais no início. A prévia mostra o ponto pedido.";

    const footer = document.createElement("div");
    footer.className = "modal-footer clip-preview-footer";

    let closed = false;
    let loadSeq = 0;
    let activeAbortController = null;
    let lastSpeechBoundsKey = "";

    // Estado do modo shuttle (J / K / L)
    let shuttleDir = 0; // -1 reverso, 0 normal/parado, 1 avançando
    let shuttleRateIdx = 0;
    let reverseTimer = null;

    function stopShuttle(resetRate = true) {
        if (reverseTimer !== null) {
            clearInterval(reverseTimer);
            reverseTimer = null;
        }
        shuttleDir = 0;
        shuttleRateIdx = 0;
        if (resetRate) {
            try { video.playbackRate = 1; } catch (_) { /* falha ignorada */ }
        }
    }

    function abortActiveFetch() {
        if (activeAbortController) {
            try { activeAbortController.abort(); } catch (_) { /* falha ignorada */ }
            activeAbortController = null;
        }
    }

    // Estado de arraste na linha do tempo
    let dragMode = null; // "start" | "end" | "seek" | null
    let dragPointerId = null;

    function clientXToAbsTime(clientX) {
        const rect = typeof timeline.getBoundingClientRect === "function"
            ? timeline.getBoundingClientRect()
            : { left: 0, width: 1 };
        const width = rect.width > 0 ? rect.width : 1;
        const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / width));
        const [w0, w1] = getWindowBounds();
        return w0 + ratio * Math.max(1, w1 - w0);
    }

    function applyDragAt(clientX) {
        const [w0, w1] = getWindowBounds();
        const t = clientXToAbsTime(clientX);
        if (dragMode === "start") {
            const minStart = Math.max(0, w0);
            const maxStart = Math.min(w1, endSec - CLIP_PREVIEW_MIN_DURATION_SEC);
            if (maxStart >= minStart) {
                startSec = Math.max(minStart, Math.min(maxStart, t));
            }
            refresh();
        } else if (dragMode === "end") {
            const minEnd = Math.max(w0, startSec + CLIP_PREVIEW_MIN_DURATION_SEC);
            const maxEnd = Math.min(cap(), w1);
            if (maxEnd >= minEnd) {
                endSec = Math.max(minEnd, Math.min(maxEnd, t));
            }
            refresh();
        } else if (dragMode === "seek") {
            stopShuttle(true);
            const rel = Math.max(0, Math.min(getVideoSpan(), t - w0));
            try { video.currentTime = rel; } catch (_) { /* falha ignorada */ }
            updatePlayhead();
        }
    }

    function stopTimelineDrag() {
        if (dragMode === null) return;
        dragMode = null;
        dragPointerId = null;
        if (typeof window !== "undefined" && typeof window.removeEventListener === "function") {
            window.removeEventListener("pointermove", onWindowPointerMove);
            window.removeEventListener("pointerup", onWindowPointerUp);
            window.removeEventListener("pointercancel", onWindowPointerUp);
        }
    }

    function onWindowPointerMove(e) {
        if (dragMode === null) return;
        if (dragPointerId !== null && e.pointerId !== undefined && e.pointerId !== dragPointerId) return;
        applyDragAt(e.clientX);
    }

    function onWindowPointerUp(e) {
        if (dragMode === null) return;
        if (dragPointerId !== null && e.pointerId !== undefined && e.pointerId !== dragPointerId) return;
        stopTimelineDrag();
    }

    function startTimelineDrag(mode, e) {
        if (e.button !== undefined && e.button !== 0) return;
        e.preventDefault();
        e.stopPropagation();
        dragMode = mode;
        dragPointerId = e.pointerId ?? null;
        applyDragAt(e.clientX);
        if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
            window.addEventListener("pointermove", onWindowPointerMove);
            window.addEventListener("pointerup", onWindowPointerUp);
            window.addEventListener("pointercancel", onWindowPointerUp);
        }
    }

    startHandle.addEventListener("pointerdown", (e) => startTimelineDrag("start", e));
    endHandle.addEventListener("pointerdown", (e) => startTimelineDrag("end", e));
    timeline.addEventListener("pointerdown", (e) => {
        if (e.target === startHandle || e.target === endHandle) return;
        startTimelineDrag("seek", e);
    });

    function updatePlayhead() {
        const [w0, w1] = getWindowBounds();
        const span = Math.max(1, w1 - w0);
        const rel = Number.isFinite(video.currentTime) ? video.currentTime : 0;
        const abs = w0 + rel;
        const pct = Math.max(0, Math.min(100, ((abs - w0) / span) * 100));
        playheadEl.style.left = `${pct}%`;
        playheadReadout.textContent = _formatPreviewTimecode(abs);
    }

    function drawTimeline(w0, w1) {
        const span = Math.max(1, w1 - w0);
        const boundsKey = `${w0.toFixed(2)}_${w1.toFixed(2)}`;
        if (boundsKey !== lastSpeechBoundsKey) {
            lastSpeechBoundsKey = boundsKey;
            speechLayer.replaceChildren();
            (typeof activeSegments !== "undefined" ? activeSegments : []).forEach(seg => {
                if (seg.end < w0 || seg.start > w1) return;
                const el = document.createElement("span");
                el.className = "clip-preview-speech";
                el.title = `${formatSecondsToHHMMSS(seg.start)} [${seg.speaker || "Discord"}] ${seg.text || ""}`;
                const leftPct = Math.max(0, ((seg.start - w0) / span) * 100);
                const widthPct = Math.max(0.4, ((Math.min(seg.end, w1) - Math.max(seg.start, w0)) / span) * 100);
                el.style.left = `${leftPct}%`;
                el.style.width = `${widthPct}%`;
                speechLayer.appendChild(el);
            });
        }

        const selStart = Math.max(w0, startSec);
        const selEnd = Math.min(w1, endSec);
        if (selEnd > selStart) {
            selectionBand.hidden = false;
            selectionBand.style.left = `${((selStart - w0) / span) * 100}%`;
            selectionBand.style.width = `${((selEnd - selStart) / span) * 100}%`;
        } else {
            selectionBand.hidden = true;
        }

        const startInWindow = startSec >= w0 && startSec <= w1;
        startHandle.hidden = !startInWindow;
        if (startInWindow) {
            startHandle.style.left = `${((startSec - w0) / span) * 100}%`;
            startHandle.setAttribute("aria-valuemin", String(Math.round(Math.max(0, w0))));
            startHandle.setAttribute("aria-valuemax", String(Math.round(Math.min(w1, endSec - CLIP_PREVIEW_MIN_DURATION_SEC))));
            startHandle.setAttribute("aria-valuenow", String(Math.round(startSec)));
            startHandle.setAttribute("aria-valuetext", formatSecondsToHHMMSS(startSec));
        }

        const endInWindow = endSec >= w0 && endSec <= w1;
        endHandle.hidden = !endInWindow;
        if (endInWindow) {
            endHandle.style.left = `${((endSec - w0) / span) * 100}%`;
            endHandle.setAttribute("aria-valuemin", String(Math.round(Math.max(w0, startSec + CLIP_PREVIEW_MIN_DURATION_SEC))));
            endHandle.setAttribute("aria-valuemax", String(Math.round(Math.min(cap(), w1))));
            endHandle.setAttribute("aria-valuenow", String(Math.round(endSec)));
            endHandle.setAttribute("aria-valuetext", formatSecondsToHHMMSS(endSec));
        }

        updatePlayhead();
    }

    function refresh() {
        const durSec = Math.max(CLIP_PREVIEW_MIN_DURATION_SEC, Math.round(endSec - startSec));
        rangeLabel.textContent = `${formatSecondsToHHMMSS(startSec)} até ${formatSecondsToHHMMSS(endSec)} (${durSec} s)`;
        const [w0, w1] = getWindowBounds();
        drawTimeline(w0, w1);
    }

    video.addEventListener("loadedmetadata", refresh);
    video.addEventListener("timeupdate", updatePlayhead);
    video.addEventListener("seeked", updatePlayhead);

    dialog.addEventListener("keydown", (e) => {
        if (e.ctrlKey || e.metaKey || e.altKey) return;
        if (_isTextInputTarget(e.target)) return;

        const key = e.key || "";
        const lower = key.toLowerCase();

        if (e.code === "Space" || key === " ") {
            e.preventDefault();
            stopShuttle(true);
            if (video.paused) {
                video.play().catch(() => { /* falha ignorada */ });
            } else {
                video.pause();
            }
            return;
        }

        if (lower === "i") {
            e.preventDefault();
            markStartAtCurrent();
            return;
        }

        if (lower === "o") {
            e.preventDefault();
            markEndAtCurrent();
            return;
        }

        if (lower === "k") {
            e.preventDefault();
            stopShuttle(true);
            video.pause();
            return;
        }

        if (lower === "l") {
            e.preventDefault();
            if (reverseTimer !== null) {
                clearInterval(reverseTimer);
                reverseTimer = null;
            }
            if (shuttleDir !== 1 || video.paused) {
                shuttleDir = 1;
                shuttleRateIdx = 0;
            } else {
                shuttleRateIdx = Math.min(CLIP_PREVIEW_SHUTTLE_RATES.length - 1, shuttleRateIdx + 1);
            }
            video.playbackRate = CLIP_PREVIEW_SHUTTLE_RATES[shuttleRateIdx];
            video.play().catch(() => { /* falha ignorada */ });
            return;
        }

        if (lower === "j") {
            e.preventDefault();
            if (shuttleDir === 1 && shuttleRateIdx > 0) {
                shuttleRateIdx -= 1;
                video.playbackRate = CLIP_PREVIEW_SHUTTLE_RATES[shuttleRateIdx];
                return;
            }
            if (reverseTimer !== null) {
                clearInterval(reverseTimer);
                reverseTimer = null;
            }
            video.pause();
            video.playbackRate = 1;
            if (shuttleDir !== -1) {
                shuttleDir = -1;
                shuttleRateIdx = 0;
            } else {
                shuttleRateIdx = Math.min(CLIP_PREVIEW_SHUTTLE_RATES.length - 1, shuttleRateIdx + 1);
            }
            const revRate = CLIP_PREVIEW_SHUTTLE_RATES[shuttleRateIdx];
            const stepBack = () => {
                const nextTime = Math.max(0, (Number.isFinite(video.currentTime) ? video.currentTime : 0) - 0.1 * revRate);
                video.currentTime = nextTime;
                updatePlayhead();
                if (nextTime <= 0) stopShuttle(true);
            };
            stepBack();
            if (shuttleDir === -1) {
                reverseTimer = setInterval(stepBack, 100);
            }
            return;
        }

        if (key === "ArrowLeft" || key === "ArrowRight") {
            e.preventDefault();
            const dir = key === "ArrowRight" ? 1 : -1;
            const delta = (e.shiftKey ? 1 : frameStepSec) * dir;
            if (e.target === startHandle) {
                moveStart(delta);
                return;
            }
            if (e.target === endHandle) {
                moveEnd(delta);
                return;
            }
            stopShuttle(true);
            video.pause();
            const span = getVideoSpan();
            const cur = Number.isFinite(video.currentTime) ? video.currentTime : 0;
            video.currentTime = Math.max(0, Math.min(span, cur + delta));
            updatePlayhead();
        }
    });

    function close() {
        closeDialog(dialog);
    }

    dialog.addEventListener("close", () => {
        closed = true;
        loadSeq += 1;
        abortActiveFetch();
        stopShuttle(true);
        stopTimelineDrag();
        try { video.pause(); } catch (_) { /* falha ignorada */ }
        try { video.playbackRate = 1; } catch (_) { /* falha ignorada */ }
        video.removeAttribute("src");
        video.src = "";
        try { video.load(); } catch (_) { /* falha ignorada */ }
        dialog.remove();
    });

    async function loadPreview([a, b]) {
        const seq = ++loadSeq;
        abortActiveFetch();
        stopShuttle(true);

        a = Math.max(0, a);
        b = Math.min(cap(), Math.max(a + 2, b));
        if (b - a > CLIP_PREVIEW_MAX_SEC) {
            b = a + CLIP_PREVIEW_MAX_SEC;
            status.textContent = "O trecho é longo: a prévia mostra os primeiros 2 minutos.";
        } else {
            status.textContent = "Gerando a prévia, isso leva alguns segundos...";
        }

        loadBtns.forEach(x => { x.disabled = true; });
        const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
        activeAbortController = controller;

        const params = new URLSearchParams({ start: a.toFixed(2), end: b.toFixed(2) });
        if (isVertical) {
            params.set("orientation", "9_16");
            params.set("vertical_layout", verticalLayout);
            params.set("cam_corner", camCorner);
        }
        const baseUrl = `/api/video/preview/${videoId}?${params.toString()}`;
        const apiToken = typeof BANIDO_API_TOKEN === "string" ? BANIDO_API_TOKEN : "";
        const streamUrl = apiToken ? `${baseUrl}&token=${encodeURIComponent(apiToken)}` : baseUrl;

        try {
            const fetchOpts = { headers: { Range: "bytes=0-0" } };
            if (controller) fetchOpts.signal = controller.signal;
            const res = await fetch(baseUrl, fetchOpts);
            if (!res.ok) {
                throw await apiErrorFromResponse(res);
            }
            const headerFps = res.headers && typeof res.headers.get === "function" ? res.headers.get("X-Video-Fps") : null;
            if (res.body && typeof res.body.cancel === "function") {
                res.body.cancel().catch(() => { /* falha ignorada */ });
            }
            if (closed || !dialog.open || seq !== loadSeq) return;
            if (headerFps) setFps(headerFps);

            windowStart = a;
            windowEnd = b;
            lastSpeechBoundsKey = "";
            video.preload = "auto";
            video.playbackRate = 1;
            video.src = streamUrl;
            refresh();
            status.textContent = `Prévia de ${formatSecondsToHHMMSS(a)} a ${formatSecondsToHHMMSS(b)}.`;
            video.play().catch(() => { /* autoplay bloqueado pelo navegador */ });
        } catch (e) {
            if (e && e.name === "AbortError") return;
            if (!closed && seq === loadSeq) {
                status.textContent = "Não foi possível gerar a prévia: " + formatApiError(e);
            }
        } finally {
            if (activeAbortController === controller) {
                activeAbortController = null;
            }
            if (!closed && seq === loadSeq) {
                loadBtns.forEach(x => { x.disabled = false; });
            }
        }
    }

    const btnApply = mkBtn("Usar estes tempos", () => {
        if (typeof onApply === "function") onApply(startSec, endSec);
        close();
    }, "btn-primary");
    footer.appendChild(btnApply);
    if (suggestion && Number.isFinite(suggestion.start) && Number.isFinite(suggestion.end)) {
        footer.prepend(mkBtn("Usar a sugestão", () => {
            startSec = suggestion.start;
            endSec = suggestion.end;
            refresh();
        }, "btn-secondary"));
    }

    btnClose.addEventListener("click", close);

    body.append(video, metaRow, timeline, startRow, endRow, loadRow, shortcutsBar, status, notice);
    dialog.append(header, body, footer);
    document.body.appendChild(dialog);
    openDialogModal(dialog);
    refresh();
    loadPreview([startSec - CLIP_PREVIEW_EDGE_SEC, endSec + CLIP_PREVIEW_EDGE_SEC]);
}
