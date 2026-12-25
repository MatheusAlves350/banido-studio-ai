let lastTranscriptVideoId = null;
let indexedSegments = [];
let transcriptSearchTimer = null;
let lastManualCutInputId = "manual-cut-start";
const TRANSCRIPT_SEARCH_DEBOUNCE_MS = 150;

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

function buildTranscriptSegmentIndexEntry(seg, idx) {
    const speaker = (seg && seg.speaker) || "Discord";
    return {
        seg,
        idx,
        speaker,
        textLower: String((seg && seg.text) || "").toLowerCase(),
        speakerLower: String((seg && seg.speaker) || "").toLowerCase(),
        isOverlap: isOverlapSegment(seg),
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
            indexedSegments[idx] = buildTranscriptSegmentIndexEntry(activeSegments[idx], idx);
        }
    }
    return indexedSegments;
}

function updateTranscriptSegmentIndex(idx) {
    if (!Array.isArray(activeSegments) || idx < 0 || idx >= activeSegments.length) return;
    const seg = activeSegments[idx];
    if (!Array.isArray(indexedSegments) || indexedSegments.length !== activeSegments.length) {
        ensureTranscriptIndex();
        return;
    }
    const entry = indexedSegments[idx];
    if (!entry || entry.seg !== seg) {
        indexedSegments[idx] = buildTranscriptSegmentIndexEntry(seg, idx);
        return;
    }
    entry.speaker = (seg && seg.speaker) || "Discord";
    entry.textLower = String((seg && seg.text) || "").toLowerCase();
    entry.speakerLower = String((seg && seg.speaker) || "").toLowerCase();
    entry.isOverlap = isOverlapSegment(seg);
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

function setupTranscriptExplorer(segments) {
    cancelScheduledTranscriptSearch();
    activeSegments = Array.isArray(segments) ? segments : [];
    indexedSegments = new Array(activeSegments.length);
    let overlapCount = 0;
    const speakerSet = new Set();
    for (let idx = 0; idx < activeSegments.length; idx++) {
        const entry = buildTranscriptSegmentIndexEntry(activeSegments[idx], idx);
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

    const overlapChk = document.getElementById("transcript-overlap-only");
    if (overlapChk) {
        if (overlapChk.dataset.bound !== "1") {
            overlapChk.addEventListener("change", renderTranscriptResults);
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
    const body = document.getElementById("transcript-explorer-body");
    if (body && body.style.display !== "none") {
        renderTranscriptResults();
    }
}

function renderTranscriptResults() {
    cancelScheduledTranscriptSearch();
    const list = document.getElementById("transcript-results-list");
    const countEl = document.getElementById("transcript-match-count");
    if (!list) return;

    const q = (document.getElementById("transcript-search-input")?.value || "").trim().toLowerCase();
    const spkFilter = document.getElementById("transcript-speaker-filter")?.value || "";
    const overlapOnly = Boolean(document.getElementById("transcript-overlap-only")?.checked);

    const entries = ensureTranscriptIndex();
    const maxRender = 150;
    const shown = [];
    let totalMatched = 0;

    for (let i = 0; i < entries.length; i++) {
        const entry = entries[i];
        if (spkFilter && entry.speaker !== spkFilter) continue;
        if (overlapOnly && !entry.isOverlap) continue;
        if (q && !entry.textLower.includes(q) && !entry.speakerLower.includes(q)) continue;
        totalMatched++;
        if (shown.length < maxRender) {
            shown.push(entry);
        }
    }

    if (countEl) {
        countEl.textContent = totalMatched > maxRender
            ? `Mostrando ${maxRender} de ${totalMatched} falas (refine a busca)`
            : `${totalMatched} fala(s) encontrada(s)`;
    }

    if (shown.length === 0) {
        list.replaceChildren();
        list.innerHTML = `<p class="ui-empty-note">Nenhuma fala encontrada com esse filtro.</p>`;
        return;
    }

    const fragment = document.createDocumentFragment();
    for (let i = 0; i < shown.length; i++) {
        const { seg, idx, speaker, isOverlap } = shown[i];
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
                <span>${escapeHtml(safeSeg.text || "")}</span>
            </div>
        `;

        const actions = document.createElement("div");
        actions.className = "transcript-row-actions";

        const btnSetStart = document.createElement("button");
        btnSetStart.type = "button";
        btnSetStart.className = "btn-tweak";
        btnSetStart.textContent = "Início";
        btnSetStart.title = "Definir este instante como início do Corte Manual";
        btnSetStart.addEventListener("click", () => {
            const startInp = document.getElementById("manual-cut-start");
            const endInp = document.getElementById("manual-cut-end");
            const titleInp = document.getElementById("manual-cut-title");
            const formattedStart = formatSecondsToHHMMSS(Math.max(0, (safeSeg.start || 0) - 2));
            if (startInp) startInp.value = formattedStart;
            if (endInp && !endInp.value.trim()) {
                endInp.value = formatSecondsToHHMMSS((safeSeg.start || 0) + 45);
            }
            if (titleInp && !titleInp.value.trim()) {
                titleInp.value = String(safeSeg.text || "").slice(0, 45);
            }
            notifyManualCutTimestampSet("start", formattedStart);
        });

        const btnSetEnd = document.createElement("button");
        btnSetEnd.type = "button";
        btnSetEnd.className = "btn-tweak";
        btnSetEnd.textContent = "Fim";
        btnSetEnd.title = `Definir ${tsEnd} como fim do Corte Manual`;
        btnSetEnd.addEventListener("click", () => {
            const endInp = document.getElementById("manual-cut-end");
            const formattedEnd = formatSecondsToHHMMSS((safeSeg.end || safeSeg.start || 0) + 2);
            if (endInp) endInp.value = formattedEnd;
            notifyManualCutTimestampSet("end", formattedEnd);
        });

        const edit = getSegmentEdit(safeSeg, idx);
        const textBox = row.querySelector(".transcript-row-text");
        if (edit && textBox) {
            const mark = document.createElement("span");
            mark.className = "tag-badge";
            mark.textContent = "editada";
            mark.title = `Original: ${edit.original}`;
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
        const btnEdit = document.createElement("button");
        btnEdit.type = "button";
        btnEdit.className = "btn-tweak";
        btnEdit.dataset.act = "edit";
        btnEdit.textContent = "Editar";
        btnEdit.title = "Corrigir o texto desta fala";
        btnEdit.addEventListener("click", () => startTranscriptEdit(row, safeSeg, idx));
        actions.appendChild(btnEdit);
        actions.appendChild(btnSetStart);
        actions.appendChild(btnSetEnd);
        row.appendChild(actions);
        fragment.appendChild(row);
    }
    list.replaceChildren(fragment);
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

