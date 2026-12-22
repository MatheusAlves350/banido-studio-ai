// C1: pré-visualização do corte antes de exportar.
// A prévia é uma cópia leve (360p) gerada sob demanda pelo servidor; o arquivo original nunca é alterado.
const CLIP_PREVIEW_FRAME_SEC = 1 / 30;   // aproximação de um quadro (gravações de 30 fps ou mais)
const CLIP_PREVIEW_EDGE_SEC = 5;         // folga para testar as bordas
const CLIP_PREVIEW_MAX_SEC = 120;        // limite do servidor por prévia

function _createClipPreviewButton(label, onClick, className = "btn-tweak") {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = className;
    btn.textContent = label;
    btn.addEventListener("click", onClick);
    return btn;
}

function _buildClipPreviewDialogShell(title) {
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
    body.className = "modal-body";

    const video = document.createElement("video");
    video.controls = true;
    video.className = "clip-preview-video";
    video.preload = "none";

    const status = document.createElement("p");
    status.className = "field-hint";
    status.textContent = "Escolha uma das prévias abaixo. A prévia é uma cópia leve e fica só no disco temporário.";

    const rangeLabel = document.createElement("p");
    rangeLabel.className = "clip-preview-range";

    const timeline = document.createElement("div");
    timeline.className = "clip-preview-timeline";
    timeline.setAttribute("aria-label", "Linha do tempo das falas no trecho da prévia");

    const notice = document.createElement("p");
    notice.className = "field-hint";
    notice.textContent = "Aviso: sem a opção de corte exato, o corte real começa no quadro-chave anterior e pode ter 1 ou 2 segundos a mais no início. A prévia mostra o ponto pedido.";

    const footer = document.createElement("div");
    footer.className = "modal-footer clip-preview-footer";

    return { dialog, header, btnClose, body, video, status, rangeLabel, timeline, notice, footer };
}

function _buildClipPreviewTweakRow(prefix, currentBtnLabel, onStep, onSetCurrent) {
    const row = document.createElement("div");
    row.className = "highlight-tweak-row";
    row.append(
        prefix,
        _createClipPreviewButton("-1s", () => onStep(-1)),
        _createClipPreviewButton("-1 quadro", () => onStep(-CLIP_PREVIEW_FRAME_SEC)),
        _createClipPreviewButton("+1 quadro", () => onStep(CLIP_PREVIEW_FRAME_SEC)),
        _createClipPreviewButton("+1s", () => onStep(1)),
        _createClipPreviewButton(currentBtnLabel, onSetCurrent)
    );
    return row;
}

function _buildClipPreviewLoadRow(onLoadRange, getState) {
    const loadRow = document.createElement("div");
    loadRow.className = "highlight-tweak-row";
    const loadBtns = [];
    const actions = [
        ["Testar o início (5 s antes e depois)", () => {
            const { startSec } = getState();
            return [startSec - CLIP_PREVIEW_EDGE_SEC, startSec + CLIP_PREVIEW_EDGE_SEC];
        }],
        ["Testar o fim (5 s antes e depois)", () => {
            const { endSec } = getState();
            return [endSec - CLIP_PREVIEW_EDGE_SEC, endSec + CLIP_PREVIEW_EDGE_SEC];
        }],
        ["Ver o trecho todo", () => {
            const { startSec, endSec } = getState();
            return [startSec - CLIP_PREVIEW_EDGE_SEC, endSec + CLIP_PREVIEW_EDGE_SEC];
        }],
    ];

    actions.forEach(([label, getRange]) => {
        const btn = _createClipPreviewButton(label, () => onLoadRange(getRange()), "btn-secondary btn-sm");
        loadBtns.push(btn);
        loadRow.appendChild(btn);
    });
    return { loadRow, loadBtns };
}

function _drawClipPreviewTimeline(timeline, w0, w1, startSec, endSec) {
    timeline.replaceChildren();
    const span = Math.max(1, w1 - w0);
    const place = (el, a, b) => {
        el.style.left = `${Math.max(0, (a - w0) / span * 100)}%`;
        el.style.width = `${Math.max(0.4, (Math.min(b, w1) - Math.max(a, w0)) / span * 100)}%`;
        timeline.appendChild(el);
    };

    (typeof activeSegments !== "undefined" ? activeSegments : []).forEach(seg => {
        if (seg.end < w0 || seg.start > w1) return;
        const el = document.createElement("span");
        el.className = "clip-preview-speech";
        el.title = `${formatSecondsToHHMMSS(seg.start)} [${seg.speaker || "Discord"}] ${seg.text || ""}`;
        place(el, seg.start, seg.end);
    });

    [[startSec, "início"], [endSec, "fim"]].forEach(([t, name]) => {
        if (t < w0 || t > w1) return;
        const el = document.createElement("span");
        el.className = "clip-preview-marker";
        el.title = `Marca de ${name}`;
        place(el, t, t);
    });
}

function _revokeClipPreviewObjectUrl(url) {
    if (!url) return;
    try {
        URL.revokeObjectURL(url);
    } catch (_) {}
}

function _createClipPreviewLoader({ videoId, dialog, video, status, loadBtns, state, cap, onLoaded }) {
    return async function loadPreview([rawA, rawB]) {
        const seq = ++state.loadSeq;
        const a = Math.max(0, rawA);
        let b = Math.min(cap(), Math.max(a + 2, rawB));
        if (b - a > CLIP_PREVIEW_MAX_SEC) {
            b = a + CLIP_PREVIEW_MAX_SEC;
            status.textContent = "O trecho é longo: a prévia mostra os primeiros 2 minutos.";
        } else {
            status.textContent = "Gerando a prévia, isso leva alguns segundos...";
        }

        loadBtns.forEach(btn => { btn.disabled = true; });
        try {
            const res = await fetch(`/api/video/preview/${videoId}?start=${a.toFixed(2)}&end=${b.toFixed(2)}`);
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || `HTTP ${res.status}`);
            }
            const blob = await res.blob();
            if (state.closed || !dialog.open || seq !== state.loadSeq) return;

            const nextUrl = URL.createObjectURL(blob);
            if (state.closed || !dialog.open || seq !== state.loadSeq) {
                _revokeClipPreviewObjectUrl(nextUrl);
                return;
            }
            _revokeClipPreviewObjectUrl(state.objUrl);
            state.objUrl = nextUrl;
            state.windowStart = a;
            video.src = state.objUrl;
            video.onloadedmetadata = onLoaded;
            status.textContent = `Prévia de ${formatSecondsToHHMMSS(a)} a ${formatSecondsToHHMMSS(b)}.`;
            video.play().catch(() => {});
        } catch (e) {
            if (!state.closed && seq === state.loadSeq) {
                status.textContent = "Não foi possível gerar a prévia: " + e.message;
            }
        } finally {
            if (!state.closed && seq === state.loadSeq) {
                loadBtns.forEach(btn => { btn.disabled = false; });
            }
        }
    };
}

function _attachClipPreviewFooter(footer, { onApply, suggestion, state, refresh, close }) {
    const btnApply = _createClipPreviewButton("Usar estes tempos", () => {
        if (typeof onApply === "function") onApply(state.startSec, state.endSec);
        close();
    }, "btn-primary");
    footer.appendChild(btnApply);

    if (suggestion && Number.isFinite(suggestion.start) && Number.isFinite(suggestion.end)) {
        footer.prepend(_createClipPreviewButton("Usar a sugestão", () => {
            state.startSec = suggestion.start;
            state.endSec = suggestion.end;
            refresh();
        }, "btn-secondary"));
    }
}

function openClipPreview(opts) {
    const { videoId, title, totalDurationSec = 0, onApply, suggestion } = opts;
    const state = {
        startSec: opts.startSec,
        endSec: opts.endSec,
        windowStart: 0,
        objUrl: null,
        closed: false,
        loadSeq: 0,
    };

    const shell = _buildClipPreviewDialogShell(title);
    const { dialog, header, btnClose, body, video, status, rangeLabel, timeline, notice, footer } = shell;
    const cap = () => (totalDurationSec > 0 ? totalDurationSec : Infinity);
    const close = () => closeDialog(dialog);

    const refresh = () => {
        rangeLabel.textContent = `${formatSecondsToHHMMSS(state.startSec)} até ${formatSecondsToHHMMSS(state.endSec)} (${Math.max(1, Math.round(state.endSec - state.startSec))} s)`;
        const windowDur = video.duration && isFinite(video.duration) ? video.duration : CLIP_PREVIEW_EDGE_SEC * 2;
        _drawClipPreviewTimeline(timeline, state.windowStart, state.windowStart + windowDur, state.startSec, state.endSec);
    };

    const moveStart = (delta) => {
        state.startSec = Math.min(state.endSec - 1, Math.max(0, state.startSec + delta));
        refresh();
    };
    const moveEnd = (delta) => {
        state.endSec = Math.max(state.startSec + 1, Math.min(cap(), state.endSec + delta));
        refresh();
    };

    const startRow = _buildClipPreviewTweakRow("Início:", "Início = ponto atual", moveStart, () => {
        if (video.src) { state.startSec = Math.min(state.endSec - 1, state.windowStart + video.currentTime); refresh(); }
    });
    const endRow = _buildClipPreviewTweakRow("Fim:", "Fim = ponto atual", moveEnd, () => {
        if (video.src) { state.endSec = Math.max(state.startSec + 1, state.windowStart + video.currentTime); refresh(); }
    });

    let loadPreview = null;
    const { loadRow, loadBtns } = _buildClipPreviewLoadRow((range) => loadPreview(range), () => state);
    loadPreview = _createClipPreviewLoader({ videoId, dialog, video, status, loadBtns, state, cap, onLoaded: refresh });

    dialog.addEventListener("close", () => {
        state.closed = true;
        state.loadSeq += 1;
        _revokeClipPreviewObjectUrl(state.objUrl);
        state.objUrl = null;
        dialog.remove();
    });
    btnClose.addEventListener("click", close);
    _attachClipPreviewFooter(footer, { onApply, suggestion, state, refresh, close });

    body.append(video, status, rangeLabel, timeline, startRow, endRow, loadRow, notice);
    dialog.append(header, body, footer);
    document.body.appendChild(dialog);
    openDialogModal(dialog);
    refresh();
    loadPreview([state.startSec - CLIP_PREVIEW_EDGE_SEC, state.endSec + CLIP_PREVIEW_EDGE_SEC]);
}
