// C3: exportar vários cortes de uma vez, em fila (um por vez, em ordem cronológica).
let batchCards = [];
let batchJobId = null;
let batchPoll = null;
let batchPollActive = false;
let batchPollInFlight = false;
const BATCH_POLL_MAX_ERRORS = 5;
let batchPollErrors = 0;
let batchActiveOtherVideoId = null;
let _syncActiveBatchSeq = 0;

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

function hideBatchOtherVideoNotice() {
    const notice = document.getElementById("batch-active-notice");
    const noticeText = document.getElementById("batch-active-notice-text");
    if (notice) notice.hidden = true;
    if (noticeText) noticeText.textContent = "";
}

function _resolveBatchVideoLabel(data) {
    const targetId = data ? data.video_id : null;
    const list = typeof allVideos !== "undefined" && Array.isArray(allVideos) ? allVideos : [];
    const matched = list.find(v => String(v.id) === String(targetId));
    const filename = (matched && matched.filename) || (data && data.video_filename) || "";
    if (filename) {
        if (typeof describeRecording === "function") {
            const desc = describeRecording(filename);
            if (desc && desc.title) return desc.title;
        }
        return filename;
    }
    const gameName = (matched && matched.game_name) || (data && data.video_game_name) || "";
    if (gameName) return gameName;
    return `Gravação #${targetId}`;
}

function showBatchOtherVideoNotice(data) {
    const notice = document.getElementById("batch-active-notice");
    const noticeText = document.getElementById("batch-active-notice-text");
    if (!notice || !noticeText) return;
    const label = _resolveBatchVideoLabel(data);
    const finished = Number(data.finished) || 0;
    const total = Number(data.total) || 0;
    noticeText.textContent = `Fila em andamento em outra gravação (${label} · ${finished} de ${total} cortes)`;
    notice.hidden = false;
}

function resetBatchCutState() {
    stopBatchCutPolling();
    batchPollErrors = 0;
    _syncActiveBatchSeq += 1;
    batchJobId = null;
    batchActiveOtherVideoId = null;
    batchCards = [];
    hideBatchOtherVideoNotice();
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
function registerBatchCard(checkbox, getRange, titleOrGetter, onToggle = null) {
    const getTitle = typeof titleOrGetter === "function"
        ? titleOrGetter
        : () => String(titleOrGetter || "").trim() || "Corte";
    batchCards.push({ checkbox, getRange, getTitle, onToggle });
    checkbox.addEventListener("change", updateBatchButton);
}

function selectedBatchCards() {
    return batchCards.filter(c => c.checkbox.checked);
}

function isBatchMergeEnabled() {
    return Boolean(document.getElementById("chk-batch-merge")?.checked);
}

function _sanitizeMergeSegment(raw, maxLen, fallback) {
    const clean = String(raw || "")
        .replace(/[\\/*?:"<>|]/g, "")
        .replace(/\s+/g, " ")
        .trim()
        .slice(0, maxLen)
        .replace(/[ .-]+$/, "");
    return clean || fallback;
}

function _activeSourceStemForMergePreview() {
    const list = typeof allVideos !== "undefined" && Array.isArray(allVideos) ? allVideos : [];
    const matched = typeof activeVideoId !== "undefined" && activeVideoId
        ? list.find(v => String(v.id) === String(activeVideoId))
        : null;
    if (matched?.filename) {
        return String(matched.filename).replace(/\.[^.]+$/, "");
    }
    return "2026-04-12 20-15-00 - Gravacao";
}

function updateBatchMergePreview(selectedCount) {
    const previewEl = document.getElementById("batch-merge-preview");
    if (!previewEl) return;
    const merge = isBatchMergeEnabled();
    if (!merge) {
        previewEl.hidden = true;
        previewEl.textContent = "";
        return;
    }
    const opts = typeof getCutExportOptions === "function"
        ? getCutExportOptions()
        : { container: "mkv", name_pattern: "padrao", group_by_source: false };
    const ext = opts.container === "mp4" ? ".mp4" : ".mkv";
    const sourceStem = _activeSourceStemForMergePreview();
    const dateMatch = sourceStem.match(/^(\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2})/);
    const sourcePrefix = dateMatch ? dateMatch[1] : _sanitizeMergeSegment(sourceStem, 45, "Gravacao");
    const countLabel = selectedCount > 0 ? `${selectedCount} ${selectedCount === 1 ? "corte" : "cortes"}` : "cortes";
    const compTitle = `Compilacao (${countLabel})`;
    let fileStem = `${sourcePrefix} - Corte - ${compTitle}`;
    if (opts.name_pattern === "titulo_primeiro") {
        fileStem = `${compTitle} - ${sourcePrefix}`;
    } else if (opts.name_pattern === "titulo_tempo") {
        fileStem = `${compTitle} (00-00-00)`;
    }
    let relPath = `${fileStem}${ext}`;
    if (opts.group_by_source) {
        const folderName = _sanitizeMergeSegment(sourceStem, 60, "Gravacao");
        relPath = `${folderName}/${relPath}`;
    }
    previewEl.textContent = `Compilação cronológica: ${relPath}`;
    previewEl.hidden = false;
}

function updateBatchButton() {
    const btn = document.getElementById("btn-batch-export");
    const n = selectedBatchCards().length;
    const merge = isBatchMergeEnabled();
    updateBatchMergePreview(n);
    if (!btn) return;
    btn.textContent = merge ? `Exportar compilação (${n})` : `Exportar selecionados (${n})`;
    if (btn.classList) {
        const highlight = merge && n > 0;
        btn.classList.toggle("btn-primary", highlight);
        btn.classList.toggle("btn-secondary", !highlight);
    }
    btn.disabled = n === 0 || batchPollActive || batchActiveOtherVideoId !== null;
}

function setupBatchCutBar() {
    document.getElementById("btn-batch-select-all")?.addEventListener("click", () => {
        const all = batchCards.length > 0 && batchCards.every(c => c.checkbox.checked);
        batchCards.forEach(c => {
            c.checkbox.checked = !all;
            if (typeof c.onToggle === "function") c.onToggle(c.checkbox.checked);
        });
        updateBatchButton();
    });
    document.getElementById("chk-batch-merge")?.addEventListener("change", updateBatchButton);
    document.getElementById("btn-batch-export")?.addEventListener("click", startBatchCut);
    document.getElementById("btn-batch-cancel")?.addEventListener("click", cancelBatchCut);
    document.getElementById("btn-batch-goto-video")?.addEventListener("click", async () => {
        if (batchActiveOtherVideoId !== null && typeof selectVideo === "function") {
            const targetId = batchActiveOtherVideoId;
            await selectVideo(targetId);
            document.getElementById("tab-btn-momentos")?.click();
        }
    });
}

async function syncActiveBatchCut() {
    const seq = ++_syncActiveBatchSeq;
    const reqVideoId = activeVideoId;
    try {
        const data = await apiJson("/api/cut/batch/active");
        if (seq !== _syncActiveBatchSeq || reqVideoId !== activeVideoId) return null;
        if (!data || !data.job_id || data.state !== "running") {
            batchActiveOtherVideoId = null;
            hideBatchOtherVideoNotice();
            updateBatchButton();
            return null;
        }
        if (reqVideoId !== null && reqVideoId !== undefined && String(data.video_id) === String(reqVideoId)) {
            batchActiveOtherVideoId = null;
            hideBatchOtherVideoNotice();
            batchJobId = data.job_id;
            renderBatchStatus(data);
            batchPollActive = true;
            scheduleBatchCutPoll(2000);
            updateBatchButton();
            return data;
        }
        stopBatchCutPolling();
        batchJobId = null;
        batchActiveOtherVideoId = data.video_id;
        const box = document.getElementById("batch-cut-status");
        const list = document.getElementById("batch-cut-list");
        const cancel = document.getElementById("btn-batch-cancel");
        if (box) box.textContent = "";
        if (list) list.replaceChildren();
        if (cancel) cancel.hidden = true;
        showBatchOtherVideoNotice(data);
        updateBatchButton();
        return data;
    } catch (_) {
        return null;
    }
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
        const merge = isBatchMergeEnabled();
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
                group_by_source: Boolean(cutOpts.group_by_source),
                merge
            }
        });
        if (reqVideoId !== activeVideoId) return;
        batchActiveOtherVideoId = null;
        hideBatchOtherVideoNotice();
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
        if (e && e.status === 409) {
            const active = await syncActiveBatchCut();
            if (active) {
                showToast(
                    String(active.video_id) === String(activeVideoId)
                        ? "Já existe uma fila em andamento neste vídeo. Progresso reconectado."
                        : "Já existe uma fila em andamento em outra gravação.",
                    { kind: "info" }
                );
                return;
            }
        }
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

function _formatBatchRangeTime(sec) {
    if (typeof formatSecondsPrecise === "function") return formatSecondsPrecise(sec);
    return formatSecondsToHHMMSS(sec);
}

function renderBatchStatus(data) {
    const box = document.getElementById("batch-cut-status");
    const list = document.getElementById("batch-cut-list");
    const cancel = document.getElementById("btn-batch-cancel");
    if (!box || !list) return;
    const running = data.state === "running";
    if (cancel) cancel.hidden = !running;

    if (data.merge) {
        if (running) {
            box.textContent = data.merge_status === "merging"
                ? `Todos os ${data.total} trechos prontos. Unindo em um vídeo só...`
                : `Preparando trecho ${data.finished} de ${data.total} para a compilação...`;
        } else if (data.state === "cancelled") {
            box.textContent = "Compilação cancelada. Arquivos temporários removidos.";
        } else if (data.merged_result?.filename) {
            const verif = typeof describeCutVerification === "function"
                ? describeCutVerification(data.merged_result.verification).replace(/\n+/g, " ")
                : "";
            box.textContent = `Compilação pronta: ${data.merged_result.filename}${verif}`;
        } else if (data.error) {
            box.textContent = `Não foi possível gerar a compilação: ${data.error}`;
        } else {
            box.textContent = `${data.finished} de ${data.total} trechos processados.`;
        }
    } else {
        const end = { running: "", done: " Fila concluída.", cancelled: " Fila cancelada." }[data.state] || "";
        box.textContent = `${data.finished} de ${data.total} cortes processados (${data.ok} com sucesso, ${data.failed} com erro).${end}`;
    }

    list.replaceChildren();
    data.items.forEach(it => {
        const li = document.createElement("li");
        let text = `${_formatBatchRangeTime(it.start_sec)} até ${_formatBatchRangeTime(it.end_sec)} - ${it.title}: ${BATCH_STATUS_LABEL[it.status] || it.status}`;
        if (!data.merge && it.status === "done" && it.result) {
            text += ` (${it.result.filename})${describeCutVerification(it.result.verification).replace(/\n+/g, " ")}`;
        }
        if (it.error) text += ` - ${it.error}`;
        li.textContent = text;
        list.appendChild(li);
    });
}
