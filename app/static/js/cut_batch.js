// C3: exportar vários cortes de uma vez, em fila (um por vez, em ordem cronológica).
let batchCards = [];
let batchJobId = null;
let batchPoll = null;

function resetBatchCards() {
    batchCards = [];
    updateBatchButton();
}

function resetBatchCutState() {
    if (batchPoll) {
        clearInterval(batchPoll);
        batchPoll = null;
    }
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

// Chamado por renderHighlights para cada card: `getRange` devolve o início e o fim atuais do card.
function registerBatchCard(checkbox, getRange, title) {
    batchCards.push({ checkbox, getRange, title });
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
    btn.disabled = n === 0 || Boolean(batchPoll);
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
        return { start_sec: r.startSec, end_sec: r.endSec, title: c.title };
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
            };
        const res = await fetch("/api/cut/batch", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                video_id: reqVideoId,
                items,
                boost_discord: true,
                keep_all_tracks: cutOpts.keep_all_tracks,
                exact_cut: cutOpts.exact_cut,
                orientation: cutOpts.orientation,
                container: cutOpts.container,
                vertical_layout: cutOpts.vertical_layout,
                cam_corner: cutOpts.cam_corner
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        if (reqVideoId !== activeVideoId) return;
        batchJobId = data.job_id;
        renderBatchStatus(data);
        if (batchPoll) clearInterval(batchPoll);
        batchPoll = setInterval(pollBatchCut, 2000);
        updateBatchButton();
    } catch (e) {
        showToast("Não foi possível iniciar a fila de cortes: " + e.message, { kind: "error" });
    }
}

async function pollBatchCut() {
    const reqJobId = batchJobId;
    if (!reqJobId) return;
    try {
        const res = await fetch(`/api/cut/batch/${reqJobId}`);
        if (reqJobId !== batchJobId) return;
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json().catch(() => ({}));
        if (reqJobId !== batchJobId) return;
        renderBatchStatus(data);
        if (data.state !== "running") {
            clearInterval(batchPoll);
            batchPoll = null;
            updateBatchButton();
        }
    } catch (e) {
        if (reqJobId !== batchJobId) return;
        clearInterval(batchPoll);
        batchPoll = null;
        updateBatchButton();
        showToast("Erro ao acompanhar a fila de cortes: " + (e.message || e), { kind: "error" });
    }
}

async function cancelBatchCut() {
    const reqJobId = batchJobId;
    if (!reqJobId) return;
    try {
        const res = await fetch(`/api/cut/batch/${reqJobId}/cancel`, { method: "POST" });
        if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.detail || `HTTP ${res.status}`);
        }
    } catch (e) {
        showToast("Não foi possível cancelar a fila de cortes: " + (e.message || e), { kind: "error" });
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
