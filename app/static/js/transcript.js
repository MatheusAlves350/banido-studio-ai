let lastTranscriptVideoId = null;
let indexedSegments = [];
let transcriptSearchTimer = null;
let lastManualCutInputId = "manual-cut-start";
const TRANSCRIPT_SEARCH_DEBOUNCE_MS = 150;
const TRANSCRIPT_PAGE_SIZE = 150;

let transcriptVisiblePages = 1;
let lastTranscriptFilterKey = "";
let lastMatchedEntries = [];
let lastRenderedMatchCount = 0;
let lastTranscriptPreviewSpec = null;
let activeTranscriptIssueIdx = null;

let transcriptAudioUrlCache = new Map();
let transcriptAudioRequestSeq = 0;
let activeTranscriptAudioIdx = null;
let activeTranscriptAudioLoadingIdx = null;
let transcriptTabChangeBound = false;
let lastSyncedTranscriptAudioIdx = null;
let lastSyncedTranscriptAudioLoadingIdx = null;
const transcriptRenderedRowsByIdx = new Map();

function notifyManualCutTimestampSet(boundary, formattedTs) {
    lastManualCutInputId = boundary === "end" ? "manual-cut-end" : "manual-cut-start";
    const prefix = boundary === "end"
        ? "Fim do corte manual definido em"
        : "Início do corte manual definido em";
    if (typeof showToast !== "function") return;
    showToast(`${prefix} ${formattedTs}`, {
        kind: "ok",
        id: "transcript-cut-handoff",
        actionLabel: "Ir para Corte manual",
        onAction: (toastEl) => {
            if (typeof window !== "undefined" && typeof window.selectResultTab === "function") {
                window.selectResultTab("tab-momentos");
            } else {
                document.getElementById("tab-btn-momentos")?.click();
            }
            const targetInput = document.getElementById(lastManualCutInputId);
            if (targetInput) {
                if (typeof scrollIntoViewRespectingMotion === "function") {
                    scrollIntoViewRespectingMotion(targetInput, { block: "center" });
                } else if (typeof targetInput.scrollIntoView === "function") {
                    targetInput.scrollIntoView({ block: "center" });
                }
                if (typeof targetInput.focus === "function") {
                    targetInput.focus();
                }
            }
            if (typeof dismissToast === "function") {
                dismissToast(toastEl || "transcript-cut-handoff");
            }
        },
    });
}

function isOverlapSegment(seg) {
    return Boolean(seg && (seg.overlap || seg.multi_speaker || seg.speaker === "Vários"));
}

function _evaluateEntryIssues(seg, nextSeg) {
    if (typeof evaluateTranscriptSegmentIssues === "function") {
        return evaluateTranscriptSegmentIssues(seg, nextSeg);
    }
    return {
        issues: [],
        duration: 0,
        chars: 0,
        maxLineChars: 0,
        cps: null,
        displayText: "",
    };
}

function buildTranscriptSegmentIndexEntry(seg, idx, nextSeg = null) {
    const speaker = (seg && seg.speaker) || "Discord";
    return {
        seg,
        idx,
        speaker,
        textLower: String((seg && seg.text) || "").toLowerCase(),
        speakerLower: String((seg && seg.speaker) || "").toLowerCase(),
        isOverlap: isOverlapSegment(seg),
        issueCheck: _evaluateEntryIssues(seg, nextSeg),
    };
}

function ensureTranscriptIndex() {
    if (!Array.isArray(activeSegments)) {
        activeSegments = [];
    }
    const len = activeSegments.length;
    if (
        !Array.isArray(indexedSegments) ||
        indexedSegments.length !== len ||
        (len > 0 && (
            indexedSegments[0]?.seg !== activeSegments[0] ||
            indexedSegments[len - 1]?.seg !== activeSegments[len - 1]
        ))
    ) {
        indexedSegments = new Array(len);
        for (let idx = 0; idx < len; idx++) {
            const nextSeg = idx + 1 < len ? activeSegments[idx + 1] : null;
            indexedSegments[idx] = buildTranscriptSegmentIndexEntry(activeSegments[idx], idx, nextSeg);
        }
    }
    return indexedSegments;
}

function _refreshIndexedEntry(idx) {
    if (!Array.isArray(activeSegments) || idx < 0 || idx >= activeSegments.length) return;
    const seg = activeSegments[idx];
    const nextSeg = idx + 1 < activeSegments.length ? activeSegments[idx + 1] : null;
    const entry = indexedSegments[idx];
    if (!entry || entry.seg !== seg) {
        indexedSegments[idx] = buildTranscriptSegmentIndexEntry(seg, idx, nextSeg);
        return;
    }
    entry.speaker = (seg && seg.speaker) || "Discord";
    entry.textLower = String((seg && seg.text) || "").toLowerCase();
    entry.speakerLower = String((seg && seg.speaker) || "").toLowerCase();
    entry.isOverlap = isOverlapSegment(seg);
    entry.issueCheck = _evaluateEntryIssues(seg, nextSeg);
}

function updateTranscriptSegmentIndex(idx) {
    if (!Array.isArray(activeSegments) || idx < 0 || idx >= activeSegments.length) return;
    if (!Array.isArray(indexedSegments) || indexedSegments.length !== activeSegments.length) {
        ensureTranscriptIndex();
        refreshTranscriptIssueSummary();
        return;
    }
    _refreshIndexedEntry(idx);
    if (idx > 0) {
        _refreshIndexedEntry(idx - 1);
    }
    refreshTranscriptIssueSummary();
}

function _getNavigableIssueMatches() {
    const category = document.getElementById("transcript-issue-category")?.value || "";
    const out = [];
    for (let i = 0; i < lastMatchedEntries.length; i++) {
        const entry = lastMatchedEntries[i];
        const issues = entry?.issueCheck?.issues;
        if (!Array.isArray(issues) || issues.length === 0) continue;
        if (category && !issues.includes(category)) continue;
        out.push({ matchPos: i, entry });
    }
    return out;
}

function _syncTranscriptIssueNavButtons() {
    const prevBtn = document.getElementById("btn-transcript-prev-issue");
    const nextBtn = document.getElementById("btn-transcript-next-issue");
    if (!prevBtn && !nextBtn) return;
    const hasNavigable = _getNavigableIssueMatches().length > 0;
    if (prevBtn) prevBtn.disabled = !hasNavigable;
    if (nextBtn) nextBtn.disabled = !hasNavigable;
}

function refreshTranscriptIssueSummary() {
    const entries = ensureTranscriptIndex();
    const counts = {
        cps_high: 0,
        line_too_long: 0,
        too_short: 0,
        too_long: 0,
        time_overlap: 0,
    };
    let segmentsWithIssues = 0;
    let totalIssues = 0;
    for (let i = 0; i < entries.length; i++) {
        const issues = entries[i]?.issueCheck?.issues;
        if (!Array.isArray(issues) || issues.length === 0) continue;
        segmentsWithIssues++;
        for (let j = 0; j < issues.length; j++) {
            const code = issues[j];
            counts[code] = (counts[code] || 0) + 1;
            totalIssues++;
        }
    }

    const issuesBadge = document.getElementById("transcript-issues-badge");
    if (issuesBadge) {
        if (totalIssues > 0) {
            const label = segmentsWithIssues === 1 ? "fala com aviso" : "falas com aviso";
            const issueWord = totalIssues === 1 ? "aviso" : "avisos";
            issuesBadge.textContent = `${totalIssues.toLocaleString("pt-BR")} ${issueWord}`;
            const labelMap = typeof SUBTITLE_ISSUE_LABELS !== "undefined" ? SUBTITLE_ISSUE_LABELS : {};
            const details = Object.keys(counts)
                .filter(k => counts[k] > 0)
                .map(k => `${labelMap[k] || k}: ${counts[k]}`);
            issuesBadge.title = `${segmentsWithIssues} ${label} (${details.join(" · ")})`;
            issuesBadge.hidden = false;
        } else {
            issuesBadge.textContent = "";
            issuesBadge.title = "";
            issuesBadge.hidden = true;
        }
    }
    _syncTranscriptIssueNavButtons();
}

function ensureTranscriptIssueBindings() {
    if (typeof document === "undefined") return;
    const issuesChk = document.getElementById("transcript-issues-only");
    if (issuesChk && issuesChk.dataset.bound !== "1") {
        issuesChk.addEventListener("change", () => renderTranscriptResults());
        issuesChk.dataset.bound = "1";
    }
    const categorySel = document.getElementById("transcript-issue-category");
    if (categorySel && categorySel.dataset.bound !== "1") {
        categorySel.addEventListener("change", () => renderTranscriptResults());
        categorySel.dataset.bound = "1";
    }
    const prevBtn = document.getElementById("btn-transcript-prev-issue");
    if (prevBtn && prevBtn.dataset.bound !== "1") {
        prevBtn.addEventListener("click", () => navigateTranscriptIssue(-1));
        prevBtn.dataset.bound = "1";
    }
    const nextBtn = document.getElementById("btn-transcript-next-issue");
    if (nextBtn && nextBtn.dataset.bound !== "1") {
        nextBtn.addEventListener("click", () => navigateTranscriptIssue(1));
        nextBtn.dataset.bound = "1";
    }
    const tabPanel = document.getElementById("tab-transcricao");
    if (tabPanel && tabPanel.dataset.issueKeyBound !== "1") {
        tabPanel.addEventListener("keydown", (ev) => {
            if (ev.key !== "F8" || ev.ctrlKey || ev.altKey || ev.metaKey) return;
            ev.preventDefault();
            navigateTranscriptIssue(ev.shiftKey ? -1 : 1);
        });
        tabPanel.dataset.issueKeyBound = "1";
    }
}

function navigateTranscriptIssue(direction = 1) {
    const list = document.getElementById("transcript-results-list");
    if (!list) return null;
    const targets = _getNavigableIssueMatches();
    if (targets.length === 0) {
        if (typeof announceStatus === "function") {
            announceStatus("Nenhum aviso encontrado com o filtro atual.");
        }
        return null;
    }

    let chosenPos = 0;
    if (activeTranscriptIssueIdx === null) {
        chosenPos = direction < 0 ? targets.length - 1 : 0;
    } else {
        const curPos = targets.findIndex(item => item.entry.idx === activeTranscriptIssueIdx);
        if (curPos >= 0) {
            chosenPos = (curPos + (direction < 0 ? -1 : 1) + targets.length) % targets.length;
        } else if (direction < 0) {
            let prevPos = targets.length - 1;
            for (let i = targets.length - 1; i >= 0; i--) {
                if (targets[i].entry.idx < activeTranscriptIssueIdx) {
                    prevPos = i;
                    break;
                }
            }
            chosenPos = prevPos;
        } else {
            let nextPos = 0;
            for (let i = 0; i < targets.length; i++) {
                if (targets[i].entry.idx > activeTranscriptIssueIdx) {
                    nextPos = i;
                    break;
                }
            }
            chosenPos = nextPos;
        }
    }

    const chosen = targets[chosenPos];
    activeTranscriptIssueIdx = chosen.entry.idx;

    if (chosen.matchPos >= lastRenderedMatchCount) {
        const neededPages = Math.ceil((chosen.matchPos + 1) / TRANSCRIPT_PAGE_SIZE);
        transcriptVisiblePages = Math.max(transcriptVisiblePages, neededPages);
        const nextLimit = Math.min(lastMatchedEntries.length, transcriptVisiblePages * TRANSCRIPT_PAGE_SIZE);
        const fragment = document.createDocumentFragment();
        for (let i = lastRenderedMatchCount; i < nextLimit; i++) {
            fragment.appendChild(_buildTranscriptRowElement(lastMatchedEntries[i], lastTranscriptPreviewSpec));
        }
        list.appendChild(fragment);
        lastRenderedMatchCount = nextLimit;
        _updateTranscriptCountAndPagination(
            lastRenderedMatchCount,
            lastMatchedEntries.length,
            lastTranscriptPreviewSpec?.occurrenceInfo || null
        );
    }

    let targetRow = null;
    const rows = typeof list.querySelectorAll === "function"
        ? list.querySelectorAll(".transcript-row")
        : (list.children || []);
    for (let i = 0; i < rows.length; i++) {
        const row = rows[i];
        const isTarget = Number(row?.dataset?.segmentIndex) === activeTranscriptIssueIdx;
        if (row?.classList?.toggle) {
            row.classList.toggle("is-issue-current", isTarget);
        }
        if (isTarget) {
            targetRow = row;
        }
    }

    if (targetRow) {
        if (typeof scrollIntoViewRespectingMotion === "function") {
            scrollIntoViewRespectingMotion(targetRow, { block: "center" });
        } else if (typeof targetRow.scrollIntoView === "function") {
            targetRow.scrollIntoView({ block: "center" });
        }
    }

    if (typeof announceStatus === "function") {
        announceStatus(`Aviso ${chosenPos + 1} de ${targets.length}: fala #${activeTranscriptIssueIdx + 1}`);
    }
    return activeTranscriptIssueIdx;
}

function refreshTranscriptSpeakerFilter() {
    const sel = document.getElementById("transcript-speaker-filter");
    if (!sel) return;
    const entries = ensureTranscriptIndex();
    const speakerSet = new Set();
    for (let i = 0; i < entries.length; i++) {
        speakerSet.add(entries[i].speaker);
    }
    const prev = sel.value;
    const speakers = Array.from(speakerSet).sort();
    sel.innerHTML = `<option value="">Todos os Participantes (${speakers.length})</option>`;
    speakers.forEach(spk => {
        const opt = document.createElement("option");
        opt.value = spk;
        opt.textContent = spk;
        sel.appendChild(opt);
    });
    if (speakers.includes(prev)) sel.value = prev;
}

function cancelScheduledTranscriptSearch() {
    if (transcriptSearchTimer !== null) {
        clearTimeout(transcriptSearchTimer);
        transcriptSearchTimer = null;
    }
}

function scheduleTranscriptSearchRender() {
    cancelScheduledTranscriptSearch();
    transcriptSearchTimer = setTimeout(() => {
        transcriptSearchTimer = null;
        renderTranscriptResults();
    }, TRANSCRIPT_SEARCH_DEBOUNCE_MS);
}

function formatAudioClock(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}:${String(r).padStart(2, "0")}`;
}

function _transcriptA11yLabel(visibleLabel, contextText) {
    if (typeof composeAccessibleLabel === "function") {
        return composeAccessibleLabel(visibleLabel, contextText);
    }
    return `${String(visibleLabel ?? "").trim()} ${String(contextText ?? "").trim()}`.trim();
}

function _applyTranscriptAudioRowState(row, idx, isActuallyPlaying) {
    if (!row) return;
    const isCurrent = activeTranscriptAudioIdx !== null && idx === activeTranscriptAudioIdx;
    const isLoading = activeTranscriptAudioLoadingIdx !== null && idx === activeTranscriptAudioLoadingIdx;
    row.classList.toggle("is-playing", isCurrent && isActuallyPlaying);
    const playBtn = typeof row.querySelector === "function" ? row.querySelector('[data-act="play"]') : null;
    if (!playBtn) return;
    const a11yContext = playBtn.dataset?.a11yContext;
    if (isLoading) {
        playBtn.textContent = "Carregando...";
        playBtn.disabled = true;
        playBtn.setAttribute("aria-pressed", "false");
        if (a11yContext) {
            playBtn.setAttribute("aria-label", `Carregando áudio: ${a11yContext}`);
        }
    } else if (isCurrent && isActuallyPlaying) {
        playBtn.textContent = "Ouvindo";
        playBtn.disabled = false;
        playBtn.setAttribute("aria-pressed", "true");
        if (a11yContext) {
            playBtn.setAttribute("aria-label", `Pausar áudio: ${a11yContext}`);
        }
    } else {
        playBtn.textContent = "Ouvir";
        playBtn.disabled = false;
        playBtn.setAttribute("aria-pressed", "false");
        if (a11yContext) {
            playBtn.setAttribute("aria-label", `Ouvir áudio: ${a11yContext}`);
        }
    }
    if (a11yContext) {
        playBtn.setAttribute("aria-label", _transcriptA11yLabel(playBtn.textContent, a11yContext));
    }
}

function _findTranscriptRowByIndex(list, idx) {
    if (idx === null || idx === undefined) return null;
    const cached = transcriptRenderedRowsByIdx.get(idx);
    if (cached) return cached;
    if (list && typeof list.querySelector === "function") {
        return list.querySelector(`.transcript-row[data-segment-index="${idx}"]`);
    }
    return null;
}

function syncTranscriptAudioRowsUI() {
    const list = document.getElementById("transcript-results-list");
    if (!list) {
        lastSyncedTranscriptAudioIdx = activeTranscriptAudioIdx;
        lastSyncedTranscriptAudioLoadingIdx = activeTranscriptAudioLoadingIdx;
        return;
    }
    const audioEl = document.getElementById("transcript-audio-el");
    const isActuallyPlaying = Boolean(audioEl && !audioEl.paused && !audioEl.ended && audioEl.src);
    const indicesToSync = new Set();
    if (lastSyncedTranscriptAudioIdx !== null) indicesToSync.add(lastSyncedTranscriptAudioIdx);
    if (lastSyncedTranscriptAudioLoadingIdx !== null) indicesToSync.add(lastSyncedTranscriptAudioLoadingIdx);
    if (activeTranscriptAudioIdx !== null) indicesToSync.add(activeTranscriptAudioIdx);
    if (activeTranscriptAudioLoadingIdx !== null) indicesToSync.add(activeTranscriptAudioLoadingIdx);

    for (const idx of indicesToSync) {
        const row = _findTranscriptRowByIndex(list, idx);
        if (row) {
            _applyTranscriptAudioRowState(row, idx, isActuallyPlaying);
        }
    }
    lastSyncedTranscriptAudioIdx = activeTranscriptAudioIdx;
    lastSyncedTranscriptAudioLoadingIdx = activeTranscriptAudioLoadingIdx;
}

function syncTranscriptAudioProgress() {
    const audioEl = document.getElementById("transcript-audio-el");
    if (!audioEl) return;
    const seekEl = document.getElementById("transcript-audio-seek");
    const timeEl = document.getElementById("transcript-audio-time");
    const dur = Number.isFinite(audioEl.duration) && audioEl.duration > 0 ? audioEl.duration : 0;
    const cur = Number.isFinite(audioEl.currentTime) && audioEl.currentTime > 0 ? audioEl.currentTime : 0;
    if (seekEl) {
        seekEl.max = String(dur > 0 ? dur : 100);
        seekEl.value = String(dur > 0 ? Math.min(cur, dur) : 0);
    }
    if (timeEl) {
        timeEl.textContent = `${formatAudioClock(cur)} / ${formatAudioClock(dur)}`;
    }
}

function syncTranscriptAudioControls() {
    const audioEl = document.getElementById("transcript-audio-el");
    const toggleBtn = document.getElementById("btn-transcript-audio-toggle");
    if (!audioEl) return;

    const playing = !audioEl.paused && !audioEl.ended;
    if (toggleBtn) {
        toggleBtn.textContent = playing ? "❚❚" : "▶";
        toggleBtn.setAttribute("aria-label", playing ? "Pausar áudio" : "Reproduzir áudio");
        toggleBtn.setAttribute("aria-pressed", playing ? "true" : "false");
    }
    syncTranscriptAudioProgress();
    syncTranscriptAudioRowsUI();
}

function isTranscriptTabVisible() {
    if (typeof document === "undefined") return true;
    const panel = document.getElementById("tab-transcricao");
    return !panel || !panel.hidden;
}

function pauseTranscriptAudioForTabChange() {
    transcriptAudioRequestSeq++;
    activeTranscriptAudioLoadingIdx = null;
    if (typeof document === "undefined") return;
    const audioEl = document.getElementById("transcript-audio-el");
    if (audioEl) {
        if (!audioEl.paused && typeof audioEl.pause === "function") {
            try { audioEl.pause(); } catch (_) { /* falha ignorada */ }
        }
        syncTranscriptAudioControls();
    } else {
        syncTranscriptAudioRowsUI();
    }
}

function ensureTranscriptTabChangeBinding() {
    if (transcriptTabChangeBound) return;
    if (typeof document === "undefined" || typeof document.addEventListener !== "function") return;
    transcriptTabChangeBound = true;
    document.addEventListener("guide:tabchange", (e) => {
        const panelId = e?.detail?.panelId;
        if (panelId && panelId !== "tab-transcricao") {
            pauseTranscriptAudioForTabChange();
        }
    });
}

ensureTranscriptTabChangeBinding();

function ensureTranscriptAudioBindings() {
    ensureTranscriptTabChangeBinding();
    const audioEl = document.getElementById("transcript-audio-el");
    if (!audioEl || audioEl.dataset.bound === "1") return;
    audioEl.dataset.bound = "1";

    audioEl.addEventListener("play", syncTranscriptAudioControls);
    audioEl.addEventListener("pause", syncTranscriptAudioControls);
    audioEl.addEventListener("ended", () => {
        syncTranscriptAudioControls();
    });
    audioEl.addEventListener("loadedmetadata", syncTranscriptAudioControls);
    audioEl.addEventListener("timeupdate", syncTranscriptAudioProgress);

    const toggleBtn = document.getElementById("btn-transcript-audio-toggle");
    if (toggleBtn && toggleBtn.dataset.bound !== "1") {
        toggleBtn.dataset.bound = "1";
        toggleBtn.addEventListener("click", () => {
            if (!audioEl.src) return;
            if (audioEl.paused) {
                audioEl.play().catch(() => { /* falha ignorada */ });
            } else {
                audioEl.pause();
            }
        });
    }

    const seekEl = document.getElementById("transcript-audio-seek");
    if (seekEl && seekEl.dataset.bound !== "1") {
        seekEl.dataset.bound = "1";
        seekEl.addEventListener("input", () => {
            const target = Number(seekEl.value);
            if (Number.isFinite(target) && Number.isFinite(audioEl.duration) && audioEl.duration > 0) {
                audioEl.currentTime = Math.max(0, Math.min(audioEl.duration, target));
                syncTranscriptAudioProgress();
            }
        });
    }
}

function resetTranscriptAudioPlayer() {
    transcriptAudioRequestSeq++;
    transcriptAudioUrlCache.clear();
    activeTranscriptAudioIdx = null;
    activeTranscriptAudioLoadingIdx = null;
    if (typeof document === "undefined") {
        lastSyncedTranscriptAudioIdx = null;
        lastSyncedTranscriptAudioLoadingIdx = null;
        return;
    }
    const audioEl = document.getElementById("transcript-audio-el");
    if (audioEl) {
        try { audioEl.pause(); } catch (_) { /* falha ignorada */ }
        if (typeof audioEl.removeAttribute === "function") audioEl.removeAttribute("src");
        if (typeof audioEl.load === "function") {
            try { audioEl.load(); } catch (_) { /* falha ignorada */ }
        }
    }
    const bar = document.getElementById("transcript-audio-bar");
    if (bar) bar.hidden = true;
    const labelEl = document.getElementById("transcript-audio-label");
    if (labelEl) labelEl.textContent = "";
    const seekEl = document.getElementById("transcript-audio-seek");
    if (seekEl) seekEl.value = "0";
    const timeEl = document.getElementById("transcript-audio-time");
    if (timeEl) timeEl.textContent = "0:00 / 0:00";
    syncTranscriptAudioRowsUI();
}

async function playTranscriptSegment(seg, idx) {
    const currentVideoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
    if (!currentVideoId) return;
    const bar = document.getElementById("transcript-audio-bar");
    const labelEl = document.getElementById("transcript-audio-label");
    const audioEl = document.getElementById("transcript-audio-el");
    if (!bar || !audioEl) return;

    ensureTranscriptAudioBindings();

    if (activeTranscriptAudioIdx === idx && audioEl.src) {
        transcriptAudioRequestSeq++;
        activeTranscriptAudioLoadingIdx = null;
        if (audioEl.paused) {
            await audioEl.play().catch(() => { /* falha ignorada */ });
        } else {
            audioEl.pause();
        }
        syncTranscriptAudioControls();
        return;
    }

    const startSec = Math.max(0, Number(seg?.start) || 0);
    const rawEnd = Number(seg?.end);
    const endSec = Number.isFinite(rawEnd) && rawEnd > startSec
        ? Math.min(startSec + 30, Math.max(startSec + 2, rawEnd))
        : startSec + 4;
    const speaker = (seg && seg.speaker) || "Discord";
    const cacheKey = `${currentVideoId}:${Math.floor(startSec)}:${Math.floor(endSec)}`;
    const labelText = `${formatSecondsToHHMMSS(startSec)} · [${speaker}]`;

    const reqSeq = ++transcriptAudioRequestSeq;
    const cachedUrl = transcriptAudioUrlCache.get(cacheKey);
    if (cachedUrl) {
        activeTranscriptAudioLoadingIdx = null;
        activeTranscriptAudioIdx = idx;
        bar.hidden = false;
        if (labelEl) {
            labelEl.textContent = labelText;
        }
        audioEl.src = cachedUrl;
        audioEl.currentTime = 0;
        syncTranscriptAudioControls();
        await audioEl.play().catch(() => { /* falha ignorada */ });
        if (reqSeq !== transcriptAudioRequestSeq || !isTranscriptTabVisible()) {
            try { audioEl.pause(); } catch (_) { /* falha ignorada */ }
        }
        syncTranscriptAudioControls();
        return;
    }

    activeTranscriptAudioLoadingIdx = idx;
    syncTranscriptAudioRowsUI();

    try {
        const url = `/api/audio/preview/${currentVideoId}?start=${startSec.toFixed(2)}&end=${endSec.toFixed(2)}`;
        const { blob } = await apiBlob(url);
        if (reqSeq !== transcriptAudioRequestSeq || currentVideoId !== activeVideoId || !isTranscriptTabVisible()) {
            return;
        }
        const objUrl = registerPreviewBlobUrl(blob);
        transcriptAudioUrlCache.set(cacheKey, objUrl);
        activeTranscriptAudioLoadingIdx = null;
        activeTranscriptAudioIdx = idx;
        bar.hidden = false;
        if (labelEl) {
            labelEl.textContent = labelText;
        }
        audioEl.src = objUrl;
        audioEl.currentTime = 0;
        syncTranscriptAudioControls();
        await audioEl.play().catch(() => { /* falha ignorada */ });
        if (reqSeq !== transcriptAudioRequestSeq || !isTranscriptTabVisible()) {
            try { audioEl.pause(); } catch (_) { /* falha ignorada */ }
        }
        syncTranscriptAudioControls();
    } catch (err) {
        if (reqSeq !== transcriptAudioRequestSeq) return;
        activeTranscriptAudioLoadingIdx = null;
        if (!audioEl.src) {
            bar.hidden = true;
            if (labelEl) labelEl.textContent = "";
        }
        syncTranscriptAudioRowsUI();
        if (typeof showToast === "function") {
            showToast("Não foi possível carregar o áudio desta fala: " + formatApiError(err), { kind: "error" });
        }
    }
}

async function downloadTranscriptFile(format = "srt") {
    const currentVideoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
    if (!currentVideoId) return;
    const fmt = format === "txt" || format === "vtt" ? format : "srt";
    const btnId = fmt === "txt" ? "btn-download-txt" : fmt === "vtt" ? "btn-download-vtt" : "btn-download-srt";
    const btn = document.getElementById(btnId);
    const origText = btn ? btn.textContent : "";
    const speakersEl = document.getElementById("transcript-export-speakers");
    const timestampsEl = document.getElementById("transcript-export-timestamps");
    const includeSpeakers = speakersEl ? speakersEl.checked : true;
    const includeTimestamps = timestampsEl ? timestampsEl.checked : true;
    const params = new URLSearchParams({
        format: fmt,
        include_speakers: includeSpeakers ? "true" : "false",
        include_timestamps: includeTimestamps ? "true" : "false",
    });
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Baixando...";
    }
    try {
        const { blob, contentDisposition } = await apiBlob(`/api/video/${currentVideoId}/transcript/download?${params.toString()}`);
        const filename = parseDownloadFilename(contentDisposition, `legenda-${currentVideoId}.${fmt}`);
        triggerBlobDownload(blob, filename);
    } catch (err) {
        if (typeof showToast === "function") {
            showToast("Não foi possível baixar a legenda: " + formatApiError(err), { kind: "error" });
        }
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = origText;
        }
    }
}

function setupTranscriptExplorer(segments) {
    cancelScheduledTranscriptSearch();
    activeSegments = Array.isArray(segments) ? segments : [];
    indexedSegments = new Array(activeSegments.length);
    let overlapCount = 0;
    const speakerSet = new Set();
    for (let idx = 0; idx < activeSegments.length; idx++) {
        const nextSeg = idx + 1 < activeSegments.length ? activeSegments[idx + 1] : null;
        const entry = buildTranscriptSegmentIndexEntry(activeSegments[idx], idx, nextSeg);
        indexedSegments[idx] = entry;
        if (entry.isOverlap) overlapCount++;
        speakerSet.add(entry.speaker);
    }

    const badge = document.getElementById("transcript-count-badge");
    if (badge) {
        badge.textContent = `${activeSegments.length.toLocaleString("pt-BR")} falas`;
    }

    const overlapBadge = document.getElementById("transcript-overlap-badge");
    if (overlapBadge) {
        if (overlapCount > 0) {
            const label = overlapCount === 1 ? "sobreposta" : "sobrepostas";
            overlapBadge.textContent = `${overlapCount.toLocaleString("pt-BR")} ${label}`;
            overlapBadge.hidden = false;
        } else {
            overlapBadge.textContent = "";
            overlapBadge.hidden = true;
        }
    }

    const currentVideoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
    const videoChanged = currentVideoId !== lastTranscriptVideoId;
    lastTranscriptVideoId = currentVideoId;
    transcriptVisiblePages = 1;
    lastTranscriptFilterKey = "";
    lastMatchedEntries = [];
    lastRenderedMatchCount = 0;
    if (videoChanged) {
        lastTranscriptPreviewSpec = null;
        const searchInp = document.getElementById("transcript-search-input");
        if (searchInp) {
            searchInp.value = "";
        }
        activeTranscriptIssueIdx = null;
        resetTranscriptAudioPlayer();
        if (typeof resetTranscriptReplaceState === "function") {
            resetTranscriptReplaceState();
        }
        const issuesChk = document.getElementById("transcript-issues-only");
        if (issuesChk) issuesChk.checked = false;
        const categorySel = document.getElementById("transcript-issue-category");
        if (categorySel) categorySel.value = "";
    }

    ensureTranscriptIssueBindings();
    refreshTranscriptIssueSummary();

    const overlapChk = document.getElementById("transcript-overlap-only");
    if (overlapChk) {
        if (overlapChk.dataset.bound !== "1") {
            overlapChk.addEventListener("change", () => renderTranscriptResults());
            overlapChk.dataset.bound = "1";
        }
        if (videoChanged || overlapCount === 0) {
            overlapChk.checked = false;
        }
        overlapChk.disabled = overlapCount === 0;
        const filterLabel = overlapChk.closest(".transcript-overlap-filter");
        if (filterLabel) {
            filterLabel.hidden = overlapCount === 0;
        }
    }

    const sel = document.getElementById("transcript-speaker-filter");
    if (sel) {
        const prev = videoChanged ? "" : sel.value;
        const speakers = Array.from(speakerSet).sort();
        sel.innerHTML = `<option value="">Todos os Participantes (${speakers.length})</option>`;
        speakers.forEach(spk => {
            const opt = document.createElement("option");
            opt.value = spk;
            opt.textContent = spk;
            sel.appendChild(opt);
        });
        if (speakers.includes(prev)) sel.value = prev;
    }

    const body = document.getElementById("transcript-explorer-body");
    if (!body || body.style.display !== "none") {
        renderTranscriptResults();
    }
}

function isTranscriptReplaceOpen() {
    const row = document.getElementById("transcript-replace-row");
    return Boolean(row && !row.hidden);
}

function buildTranscriptFindRegex(findText, wholeWord, caseSensitive) {
    if (!findText) return null;
    const escaped = findText.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const source = wholeWord ? `(?<![\\p{L}\\p{N}_])${escaped}(?![\\p{L}\\p{N}_])` : escaped;
    return new RegExp(source, caseSensitive ? "gu" : "giu");
}

function _countTranscriptMatches(text, regex) {
    if (!regex || !text) return 0;
    regex.lastIndex = 0;
    let count = 0;
    while (regex.exec(text) !== null) {
        count++;
        if (regex.lastIndex === 0) break;
    }
    return count;
}

function _appendTranscriptTextWithPreview(targetEl, text, previewSpec) {
    const raw = String(text || "");
    if (!previewSpec || !previewSpec.regex || !raw) {
        targetEl.textContent = raw;
        return;
    }
    const regex = previewSpec.regex;
    const replaceText = previewSpec.replaceText;
    regex.lastIndex = 0;
    let lastIndex = 0;
    let match = regex.exec(raw);
    if (!match) {
        targetEl.textContent = raw;
        return;
    }
    const frag = document.createDocumentFragment();
    while (match !== null) {
        const start = match.index;
        const found = match[0];
        if (start > lastIndex) {
            frag.appendChild(document.createTextNode(raw.slice(lastIndex, start)));
        }
        if (replaceText !== "") {
            const delEl = document.createElement("del");
            delEl.className = "transcript-preview-old";
            delEl.textContent = found;
            const insEl = document.createElement("ins");
            insEl.className = "transcript-preview-new";
            insEl.textContent = replaceText;
            frag.appendChild(delEl);
            frag.appendChild(insEl);
        } else {
            const markEl = document.createElement("mark");
            markEl.className = "transcript-preview-match";
            markEl.textContent = found;
            frag.appendChild(markEl);
        }
        lastIndex = start + found.length;
        if (found.length === 0) break;
        match = regex.exec(raw);
    }
    if (lastIndex < raw.length) {
        frag.appendChild(document.createTextNode(raw.slice(lastIndex)));
    }
    targetEl.replaceChildren(frag);
}

function _buildTranscriptRowElement(entry, previewSpec = null) {
    const { seg, idx, speaker, isOverlap } = entry;
    const safeSeg = seg || {};
    const tsStart = formatSecondsToHHMMSS(safeSeg.start);
    const tsEnd = formatSecondsToHHMMSS(safeSeg.end);
    const row = document.createElement("div");
    row.className = "transcript-row";
    row.dataset.segmentIndex = String(idx);
    row.innerHTML = `
        <div class="transcript-row-text">
            <span class="chapter-ts">${escapeHtml(tsStart)}</span>
            <span class="transcript-row-speaker">[${escapeHtml(speaker)}]</span>
            <span class="transcript-row-body"></span>
        </div>
    `;
    const bodySpan = row.querySelector(".transcript-row-body");
    if (bodySpan) {
        _appendTranscriptTextWithPreview(bodySpan, safeSeg.text || "", previewSpec);
    }

    const actions = document.createElement("div");
    actions.className = "transcript-row-actions";

    const audioEl = document.getElementById("transcript-audio-el");
    const isActuallyPlaying = Boolean(audioEl && !audioEl.paused && !audioEl.ended && audioEl.src);
    const isCurrentPlaying = activeTranscriptAudioIdx !== null && idx === activeTranscriptAudioIdx && isActuallyPlaying;
    const isCurrentLoading = activeTranscriptAudioLoadingIdx !== null && idx === activeTranscriptAudioLoadingIdx;

    if (isCurrentPlaying) {
        row.classList.add("is-playing");
    }

    const speechStartContext = `fala de ${speaker} em ${tsStart}`;
    const playVisibleText = isCurrentLoading ? "Carregando..." : (isCurrentPlaying ? "Ouvindo" : "Ouvir");
    const btnPlay = document.createElement("button");
    btnPlay.type = "button";
    btnPlay.className = "btn-tweak transcript-play-btn";
    btnPlay.dataset.act = "play";
    btnPlay.dataset.a11yContext = speechStartContext;
    btnPlay.textContent = playVisibleText;
    btnPlay.disabled = isCurrentLoading;
    btnPlay.title = "Ouvir o áudio desta fala";
    btnPlay.setAttribute("aria-label", _transcriptA11yLabel(playVisibleText, speechStartContext));
    btnPlay.setAttribute("aria-pressed", isCurrentPlaying ? "true" : "false");
    btnPlay.addEventListener("click", () => playTranscriptSegment(safeSeg, idx));

    const btnSetStart = document.createElement("button");
    btnSetStart.type = "button";
    btnSetStart.className = "btn-tweak";
    btnSetStart.textContent = "Início";
    btnSetStart.title = "Definir este instante como início do Corte Manual";
    btnSetStart.setAttribute("aria-label", _transcriptA11yLabel("Início", `do corte manual na fala de ${speaker} em ${tsStart}`));
    btnSetStart.addEventListener("click", () => {
        const startInp = document.getElementById("manual-cut-start");
        const endInp = document.getElementById("manual-cut-end");
        const titleInp = document.getElementById("manual-cut-title");
        const startFormatted = formatSecondsToHHMMSS(Math.max(0, (safeSeg.start || 0) - 2));
        if (startInp) startInp.value = startFormatted;
        if (endInp && !endInp.value.trim()) {
            endInp.value = formatSecondsToHHMMSS((safeSeg.start || 0) + 45);
        }
        if (titleInp && !titleInp.value.trim()) {
            titleInp.value = String(safeSeg.text || "").slice(0, 45);
        }
        notifyManualCutTimestampSet("start", startFormatted);
    });

    const btnSetEnd = document.createElement("button");
    btnSetEnd.type = "button";
    btnSetEnd.className = "btn-tweak";
    btnSetEnd.textContent = "Fim";
    btnSetEnd.title = `Definir ${tsEnd} como fim do Corte Manual`;
    btnSetEnd.setAttribute("aria-label", _transcriptA11yLabel("Fim", `do corte manual na fala de ${speaker} em ${tsEnd}`));
    btnSetEnd.addEventListener("click", () => {
        const endInp = document.getElementById("manual-cut-end");
        const endFormatted = formatSecondsToHHMMSS((safeSeg.end || safeSeg.start || 0) + 2);
        if (endInp) endInp.value = endFormatted;
        notifyManualCutTimestampSet("end", endFormatted);
    });

    const edit = typeof getSegmentEdit === "function" ? getSegmentEdit(safeSeg, idx) : null;
    const textBox = row.querySelector(".transcript-row-text");
    if (edit && textBox) {
        const mark = document.createElement("span");
        mark.className = "tag-badge";
        mark.textContent = "editada";
        mark.title = edit.original_speaker
            ? `Original: [${edit.original_speaker}] ${edit.original}`
            : `Original: ${edit.original}`;
        textBox.appendChild(mark);
    }
    if (isOverlap) {
        row.classList.add("is-overlap");
        if (textBox) {
            const overlapMark = document.createElement("span");
            overlapMark.className = "tag-badge tag-overlap";
            const isMulti = Boolean(safeSeg.multi_speaker || safeSeg.speaker === "Vários");
            overlapMark.textContent = isMulti ? "Várias vozes" : "Sobreposta";
            overlapMark.title = isMulti
                ? "Mais de uma pessoa falando ao mesmo tempo no Discord"
                : "Fala simultânea entre o seu microfone e o Discord";
            textBox.appendChild(overlapMark);
        }
    }
    const issueCheck = entry.issueCheck;
    if (issueCheck && Array.isArray(issueCheck.issues) && issueCheck.issues.length > 0) {
        row.classList.add("has-issues");
        if (activeTranscriptIssueIdx !== null && activeTranscriptIssueIdx === idx) {
            row.classList.add("is-issue-current");
        }
        if (textBox) {
            for (let k = 0; k < issueCheck.issues.length; k++) {
                const code = issueCheck.issues[k];
                const issueMark = document.createElement("span");
                const severityCls = code === "time_overlap" ? "is-error" : "is-warn";
                issueMark.className = `tag-badge ${severityCls} transcript-issue-badge`;
                issueMark.dataset.issueCode = code;
                issueMark.textContent = typeof formatTranscriptIssueBadgeText === "function"
                    ? formatTranscriptIssueBadgeText(code, issueCheck)
                    : code;
                issueMark.title = typeof formatTranscriptIssueTooltip === "function"
                    ? formatTranscriptIssueTooltip(code, issueCheck)
                    : "";
                textBox.appendChild(issueMark);
            }
        }
    }

    const btnEdit = document.createElement("button");
    btnEdit.type = "button";
    btnEdit.className = "btn-tweak";
    btnEdit.dataset.act = "edit";
    btnEdit.textContent = "Editar";
    btnEdit.title = "Corrigir texto ou locutor desta fala";
    btnEdit.setAttribute("aria-label", _transcriptA11yLabel("Editar", speechStartContext));
    btnEdit.addEventListener("click", () => startTranscriptEdit(row, safeSeg, idx));

    actions.appendChild(btnPlay);
    actions.appendChild(btnEdit);
    actions.appendChild(btnSetStart);
    actions.appendChild(btnSetEnd);
    row.appendChild(actions);
    transcriptRenderedRowsByIdx.set(idx, row);
    return row;
}

function _updateTranscriptCountAndPagination(shownCount, totalMatched, occurrenceInfo = null) {
    const countEl = document.getElementById("transcript-match-count");
    if (countEl) {
        if (occurrenceInfo && occurrenceInfo.active) {
            const occ = occurrenceInfo.occurrences;
            if (occ === 0) {
                countEl.textContent = "0 ocorrências";
            } else {
                const occLabel = occ === 1 ? "ocorrência" : "ocorrências";
                const segLabel = totalMatched === 1 ? "fala" : "falas";
                countEl.textContent = `${occ.toLocaleString("pt-BR")} ${occLabel} em ${totalMatched.toLocaleString("pt-BR")} ${segLabel}`;
            }
        } else {
            countEl.textContent = totalMatched > shownCount
                ? `Mostrando ${shownCount} de ${totalMatched} falas`
                : `${totalMatched} fala(s) encontrada(s)`;
        }
    }
    const replaceBtn = document.getElementById("btn-transcript-replace-all");
    if (replaceBtn) {
        const busy = typeof isTranscriptBatchBusy !== "undefined" && Boolean(isTranscriptBatchBusy);
        const canReplace = Boolean(occurrenceInfo && occurrenceInfo.active && occurrenceInfo.occurrences > 0 && !busy);
        replaceBtn.disabled = !canReplace;
    }
    const pagination = document.getElementById("transcript-pagination");
    const loadMoreBtn = document.getElementById("btn-transcript-load-more");
    const remaining = Math.max(0, totalMatched - shownCount);
    if (pagination) {
        pagination.hidden = remaining <= 0;
    }
    if (loadMoreBtn && remaining > 0) {
        loadMoreBtn.textContent = `Carregar mais falas (${remaining.toLocaleString("pt-BR")} restantes)`;
    }
}

function loadMoreTranscriptResults() {
    const list = document.getElementById("transcript-results-list");
    if (!list) return;
    if (lastRenderedMatchCount >= lastMatchedEntries.length) {
        _updateTranscriptCountAndPagination(lastRenderedMatchCount, lastMatchedEntries.length, lastTranscriptPreviewSpec?.occurrenceInfo || null);
        return;
    }
    transcriptVisiblePages++;
    const nextLimit = Math.min(lastMatchedEntries.length, transcriptVisiblePages * TRANSCRIPT_PAGE_SIZE);
    const fragment = document.createDocumentFragment();
    for (let i = lastRenderedMatchCount; i < nextLimit; i++) {
        fragment.appendChild(_buildTranscriptRowElement(lastMatchedEntries[i], lastTranscriptPreviewSpec));
    }
    list.appendChild(fragment);
    lastRenderedMatchCount = nextLimit;
    _updateTranscriptCountAndPagination(lastRenderedMatchCount, lastMatchedEntries.length, lastTranscriptPreviewSpec?.occurrenceInfo || null);
}

function renderTranscriptResults() {
    cancelScheduledTranscriptSearch();
    const list = document.getElementById("transcript-results-list");
    if (!list) return;

    const rawQuery = (document.getElementById("transcript-search-input")?.value || "").trim();
    const q = rawQuery.toLowerCase();
    const spkFilter = document.getElementById("transcript-speaker-filter")?.value || "";
    const overlapOnly = Boolean(document.getElementById("transcript-overlap-only")?.checked);
    const issuesOnly = Boolean(document.getElementById("transcript-issues-only")?.checked);
    const issueCategory = document.getElementById("transcript-issue-category")?.value || "";
    const replaceOpen = isTranscriptReplaceOpen();
    const replaceText = replaceOpen ? (document.getElementById("transcript-replace-input")?.value || "") : "";
    const wholeWord = replaceOpen && Boolean(document.getElementById("transcript-replace-whole-word")?.checked);
    const caseSensitive = replaceOpen && Boolean(document.getElementById("transcript-replace-case")?.checked);
    const currentVideoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
    const filterKey = `${currentVideoId ?? ""}::${rawQuery}::${spkFilter}::${overlapOnly ? "1" : "0"}::${issuesOnly ? "1" : "0"}::${issueCategory}::${replaceOpen ? "1" : "0"}::${wholeWord ? "1" : "0"}::${caseSensitive ? "1" : "0"}`;
    if (filterKey !== lastTranscriptFilterKey) {
        transcriptVisiblePages = 1;
        lastTranscriptFilterKey = filterKey;
        activeTranscriptIssueIdx = null;
    }

    const entries = ensureTranscriptIndex();
    const maxRender = transcriptVisiblePages * TRANSCRIPT_PAGE_SIZE;
    const matched = [];
    const findRegex = replaceOpen && rawQuery ? buildTranscriptFindRegex(rawQuery, wholeWord, caseSensitive) : null;
    let totalOccurrences = 0;

    for (let i = 0; i < entries.length; i++) {
        const entry = entries[i];
        if (spkFilter && entry.speaker !== spkFilter) continue;
        if (overlapOnly && !entry.isOverlap) continue;
        const entryIssues = entry.issueCheck?.issues || [];
        if (issueCategory) {
            if (!entryIssues.includes(issueCategory)) continue;
        } else if (issuesOnly && entryIssues.length === 0) {
            continue;
        }
        if (findRegex) {
            const occ = _countTranscriptMatches(String(entry.seg?.text || ""), findRegex);
            if (occ <= 0) continue;
            totalOccurrences += occ;
        } else if (q && !entry.textLower.includes(q) && !entry.speakerLower.includes(q)) {
            continue;
        }
        matched.push(entry);
    }

    const occurrenceInfo = replaceOpen && rawQuery
        ? { active: true, occurrences: totalOccurrences }
        : { active: false, occurrences: 0 };
    lastTranscriptPreviewSpec = findRegex
        ? { regex: findRegex, replaceText, occurrenceInfo }
        : { regex: null, replaceText: "", occurrenceInfo };

    lastMatchedEntries = matched;
    if (activeTranscriptIssueIdx !== null && !matched.some(e => e.idx === activeTranscriptIssueIdx)) {
        activeTranscriptIssueIdx = null;
    }
    _syncTranscriptIssueNavButtons();
    const totalMatched = matched.length;
    const shownCount = Math.min(totalMatched, maxRender);
    lastRenderedMatchCount = shownCount;

    _updateTranscriptCountAndPagination(shownCount, totalMatched, occurrenceInfo);

    transcriptRenderedRowsByIdx.clear();

    if (shownCount === 0) {
        const hasActiveFilters = Boolean(rawQuery || spkFilter || overlapOnly);
        const emptyBox = document.createElement("div");
        emptyBox.className = "ui-empty-note ui-row-wrap";
        emptyBox.style.alignItems = "center";

        const note = document.createElement("span");
        note.textContent = hasActiveFilters
            ? "Nenhuma fala encontrada com esse filtro."
            : "Nenhuma fala encontrada.";
        emptyBox.appendChild(note);

        if (hasActiveFilters) {
            const clearBtn = document.createElement("button");
            clearBtn.type = "button";
            clearBtn.id = "btn-clear-transcript-filters";
            clearBtn.className = "btn-secondary btn-sm";
            clearBtn.textContent = "Limpar filtros";
            clearBtn.addEventListener("click", () => {
                const searchInp = document.getElementById("transcript-search-input");
                if (searchInp) searchInp.value = "";
                const speakerSel = document.getElementById("transcript-speaker-filter");
                if (speakerSel) speakerSel.value = "";
                const overlapChk = document.getElementById("transcript-overlap-only");
                if (overlapChk) overlapChk.checked = false;
                renderTranscriptResults();
                if (searchInp && typeof searchInp.focus === "function") {
                    searchInp.focus();
                }
            });
            emptyBox.appendChild(clearBtn);
        }

        list.replaceChildren(emptyBox);
        lastSyncedTranscriptAudioIdx = activeTranscriptAudioIdx;
        lastSyncedTranscriptAudioLoadingIdx = activeTranscriptAudioLoadingIdx;
        return;
    }

    const fragment = document.createDocumentFragment();
    for (let i = 0; i < shownCount; i++) {
        fragment.appendChild(_buildTranscriptRowElement(matched[i], lastTranscriptPreviewSpec));
    }
    list.replaceChildren(fragment);
    lastSyncedTranscriptAudioIdx = activeTranscriptAudioIdx;
    lastSyncedTranscriptAudioLoadingIdx = activeTranscriptAudioLoadingIdx;
}

function renderChapters(chapters) {
    const container = document.getElementById("chapters-list");
    if (!container) return;
    container.replaceChildren();

    if (!chapters || chapters.length === 0) {
        container.innerHTML = `<p class="ui-empty-note">Nenhum capítulo gerado ainda.</p>`;
        return;
    }

    chapters.forEach(c => {
        const item = document.createElement("div");
        item.className = "chapter-item";
        const ts = c.timestamp || c.time || "00:00:00";
        const title = c.title || c.name || "Capítulo";
        item.innerHTML = `<span class="chapter-ts">${escapeHtml(ts)}</span><span>${escapeHtml(title)}</span>`;
        container.appendChild(item);
    });
}

function renderTopics(topics) {
    const container = document.getElementById("topics-list");
    if (!container) return;
    container.replaceChildren();

    if (!topics || topics.length === 0) {
        container.innerHTML = `<p class="ui-empty-note">Nenhum assunto classificado ainda.</p>`;
        return;
    }

    topics.forEach(t => {
        const item = document.createElement("div");
        item.className = "topic-item";
        const tsHtml = t.timestamp ? `<span class="topic-ts">${escapeHtml(t.timestamp)}</span>` : "";
        const tags = Array.isArray(t.tags) ? t.tags : [];
        const tagsHtml = tags.length
            ? `<div class="topic-tags">${tags.map(tag => `<span class="topic-tag">${escapeHtml(tag)}</span>`).join("")}</div>`
            : "";
        item.innerHTML = `<div>${tsHtml}<span>${escapeHtml(t.topic || "")}</span></div>${tagsHtml}`;
        container.appendChild(item);
    });
}

function formatSecondsToHHMMSS(sec) {
    const s = Math.max(0, Math.floor(Number(sec) || 0));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    return [h, m, r].map(v => String(v).padStart(2, "0")).join(":");
}

