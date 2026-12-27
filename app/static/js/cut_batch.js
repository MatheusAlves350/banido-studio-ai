// C3: exportar vários cortes de uma vez, em fila (um por vez, em ordem cronológica).
let batchCards = [];
let batchJobId = null;
let batchPoll = null;
let batchPollActive = false;
let batchPollInFlight = false;
const BATCH_POLL_MAX_ERRORS = 5;
let batchPollErrors = 0;

function clearBatchPollTimer() {
    if (batchPoll) {
        clearTimeout(batchPoll);
        batchPoll = null;
    }
}

function stopBatchCutPolling() {
    batchPollActive = false;
    batchPollErrors = 0;
    clearBatchPollTimer();
}

function scheduleBatchCutPoll(delayMs = 2000) {
    clearBatchPollTimer();
    if (!batchPollActive || !batchJobId || (typeof document !== "undefined" && document.hidden)) {
        return;
    }
    batchPoll = setTimeout(pollBatchCut, delayMs);
}

function resetBatchCards() {
    batchCards = [];
    updateBatchButton();
}

function resetBatchCutState() {
    stopBatchCutPolling();
    batchPollErrors = 0;
    batchJobId = null;
    batchCards = [];
    const box = document.getElementById("batch-cut-status");
    const list = document.getElementById("batch-cut-list");
    const cancel = document.getElementById("btn-batch-cancel");
    if (box) box.textContent = "";
    if (list) list.replaceChildren();
    if (cancel) cancel.hidden = true;
    updateBatchButton();
}

if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", () => {
        if (!batchPollActive || !batchJobId) return;
        if (document.hidden) {
            clearBatchPollTimer();
        } else {
            pollBatchCut();
        }
    });
}

// Chamado por renderHighlights para cada card: `getRange` devolve o início e o fim atuais do card
// e `titleOrGetter` (função ou texto) devolve o título atual editado no card.
function registerBatchCard(checkbox, getRange, titleOrGetter) {
    const getTitle = typeof titleOrGetter === "function"
        ? titleOrGetter
        : () => String(titleOrGetter || "").trim() || "Corte";
    batchCards.push({ checkbox, getRange, getTitle });
    checkbox.addEventListener("change", updateBatchButton);
}

function selectedBatchCards() {
    return batchCards.filter(c => c.checkbox.checked);
}

function updateBatchButton() {
    const btn = document.getElementById("btn-batch-export");
    if (!btn) return;
    const n = selectedBatchCards().length;
    btn.textContent = `Exportar selecionados (${n})`;
    btn.disabled = n === 0 || batchPollActive;
}

function setupBatchCutBar() {
    document.getElementById("btn-batch-select-all")?.addEventListener("click", () => {
        const all = batchCards.length > 0 && batchCards.every(c => c.checkbox.checked);
        batchCards.forEach(c => { c.checkbox.checked = !all; });
        updateBatchButton();
    });
    document.getElementById("btn-batch-export")?.addEventListener("click", startBatchCut);
    document.getElementById("btn-batch-cancel")?.addEventListener("click", cancelBatchCut);
}

async function startBatchCut() {
    const reqVideoId = activeVideoId;
    if (!reqVideoId) return;
    const picked = selectedBatchCards();
    if (picked.length === 0) return;
    const items = picked.map(c => {
        const r = c.getRange();
        const title = (typeof c.getTitle === "function" ? c.getTitle() : c.title) || "Corte";
        return { start_sec: r.startSec, end_sec: r.endSec, title };
    });
    try {
        const cutOpts = typeof getCutExportOptions === "function"
            ? getCutExportOptions()
            : {
                orientation: "16_9",
                container: "mkv",
                vertical_layout: "center_crop",
                cam_corner: "top_left",
                keep_all_tracks: Boolean(document.getElementById("chk-keep-all-tracks")?.checked),
                exact_cut: Boolean(document.getElementById("chk-exact-cut")?.checked),
                name_pattern: document.getElementById("select-name-pattern")?.value || "padrao",
                group_by_source: Boolean(document.getElementById("chk-group-subfolder")?.checked),
            };
        const data = await apiJson("/api/cut/batch", {
            method: "POST",
            body: {
                video_id: reqVideoId,
                items,
                boost_discord: true,
                keep_all_tracks: cutOpts.keep_all_tracks,
                exact_cut: cutOpts.exact_cut,
                orientation: cutOpts.orientation,
                container: cutOpts.container,
                vertical_layout: cutOpts.vertical_layout,
                cam_corner: cutOpts.cam_corner,
                name_pattern: cutOpts.name_pattern || "padrao",
                group_by_source: Boolean(cutOpts.group_by_source)
            }
        });
        if (reqVideoId !== activeVideoId) return;
        batchJobId = data.job_id;
        batchPollErrors = 0;
        renderBatchStatus(data);
        if (data.state === "running") {
            batchPollActive = true;
            scheduleBatchCutPoll(2000);
        } else {
            stopBatchCutPolling();
        }
        updateBatchButton();
    } catch (e) {
        showToast("Não foi possível iniciar a fila de cortes: " + formatApiError(e), { kind: "error" });
    }
}

async function pollBatchCut() {
    clearBatchPollTimer();
    const reqJobId = batchJobId;
    if (!reqJobId || !batchPollActive || batchPollInFlight) return;
    if (typeof document !== "undefined" && document.hidden) return;
    batchPollInFlight = true;
    try {
        const data = await apiJson(`/api/cut/batch/${reqJobId}`);
        if (reqJobId !== batchJobId) return;
        batchPollErrors = 0;
        renderBatchStatus(data);
        if (data.state !== "running") {
            stopBatchCutPolling();
            updateBatchButton();
        }
    } catch (e) {
        if (reqJobId !== batchJobId) return;
        batchPollErrors += 1;
        if (e?.status === 404 || batchPollErrors >= BATCH_POLL_MAX_ERRORS) {
            stopBatchCutPolling();
            updateBatchButton();
            showToast("Erro ao acompanhar a fila de cortes: " + formatApiError(e), { kind: "error" });
        }
    } finally {
        batchPollInFlight = false;
        if (batchPollActive && reqJobId === batchJobId) {
            scheduleBatchCutPoll(2000);
        }
    }
}

async function cancelBatchCut() {
    const reqJobId = batchJobId;
    if (!reqJobId) return;
    try {
        await apiJson(`/api/cut/batch/${reqJobId}/cancel`, { method: "POST" });
    } catch (e) {
        showToast("Não foi possível cancelar a fila de cortes: " + formatApiError(e), { kind: "error" });
    }
}

const BATCH_STATUS_LABEL = { pending: "Aguardando", running: "Exportando...", done: "Pronto", error: "Falhou", skipped: "Cancelado" };

function renderBatchStatus(data) {
    const box = document.getElementById("batch-cut-status");
    const list = document.getElementById("batch-cut-list");
    const cancel = document.getElementById("btn-batch-cancel");
    if (!box || !list) return;
    const running = data.state === "running";
    if (cancel) cancel.hidden = !running;
    const end = { running: "", done: " Fila concluída.", cancelled: " Fila cancelada." }[data.state] || "";
    box.textContent = `${data.finished} de ${data.total} cortes processados (${data.ok} com sucesso, ${data.failed} com erro).${end}`;
    list.replaceChildren();
    data.items.forEach(it => {
        const li = document.createElement("li");
        let text = `${formatSecondsToHHMMSS(it.start_sec)} até ${formatSecondsToHHMMSS(it.end_sec)} - ${it.title}: ${BATCH_STATUS_LABEL[it.status] || it.status}`;
        if (it.status === "done" && it.result) {
            text += ` (${it.result.filename})${describeCutVerification(it.result.verification).replace(/\n+/g, " ")}`;
        }
        if (it.error) text += ` - ${it.error}`;
        li.textContent = text;
        list.appendChild(li);
    });
}
