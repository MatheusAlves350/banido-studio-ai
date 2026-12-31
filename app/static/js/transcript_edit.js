// =========================================================================
// EDITOR DE LEGENDA: corrige o texto de uma fala e refaz o .srt (A6)
// =========================================================================

let transcriptEdits = {};
let lastTranscriptBatchId = null;
let isTranscriptBatchBusy = false;
let transcriptBatchRequestSeq = 0;

const TRANSCRIPT_REPLACE_ALL_LABEL = "Substituir tudo";
const TRANSCRIPT_UNDO_BATCH_LABEL = "Desfazer último lote";

function syncTranscriptFeedbackStrip({ undoHadFocus } = {}) {
    const strip = document.getElementById("transcript-feedback-strip");
    const glossaryEl = document.getElementById("glossary-suggestions");
    const undoBtn = document.getElementById("btn-transcript-undo-batch");
    const hasGlossary = Boolean(glossaryEl && glossaryEl.children.length > 0);
    const hasBatch = Boolean(lastTranscriptBatchId);
    if (glossaryEl) {
        glossaryEl.style.display = hasGlossary ? "flex" : "none";
    }
    if (undoBtn) {
        if (hasBatch) {
            undoBtn.hidden = false;
            if (strip) strip.hidden = false;
        } else if (typeof removeOrHideWithFocus === "function") {
            removeOrHideWithFocus(undoBtn, {
                mode: "hide",
                useSiblings: false,
                focusWasInside: undoHadFocus,
                afterMutate: () => {
                    if (strip) strip.hidden = !(hasGlossary || hasBatch);
                },
                fallbacks: [
                    "#glossary-suggestions button",
                    "#transcript-search-input",
                    "#btn-toggle-transcript-replace",
                    "#content-panel",
                ],
                preventScroll: true,
            });
        } else {
            undoBtn.hidden = true;
            if (strip) strip.hidden = !(hasGlossary || hasBatch);
        }
    } else if (strip) {
        strip.hidden = !(hasGlossary || hasBatch);
    }
}

function resetTranscriptReplaceState() {
    transcriptBatchRequestSeq++;
    lastTranscriptBatchId = null;
    isTranscriptBatchBusy = false;
    if (typeof document !== "undefined") {
        const replaceInp = document.getElementById("transcript-replace-input");
        if (replaceInp) replaceInp.value = "";
        const wholeWordChk = document.getElementById("transcript-replace-whole-word");
        if (wholeWordChk) wholeWordChk.checked = false;
        const caseChk = document.getElementById("transcript-replace-case");
        if (caseChk) caseChk.checked = false;
        const replaceRow = document.getElementById("transcript-replace-row");
        if (replaceRow) replaceRow.hidden = true;
        const toggleBtn = document.getElementById("btn-toggle-transcript-replace");
        if (toggleBtn) {
            toggleBtn.setAttribute("aria-pressed", "false");
            toggleBtn.setAttribute("aria-expanded", "false");
        }
        const searchInp = document.getElementById("transcript-search-input");
        if (searchInp) {
            searchInp.placeholder = "Digite uma palavra ou frase";
        }
    }
    const replaceBtn = document.getElementById("btn-transcript-replace-all");
    if (replaceBtn) {
        replaceBtn.textContent = TRANSCRIPT_REPLACE_ALL_LABEL;
    }
    const undoBtn = document.getElementById("btn-transcript-undo-batch");
    if (undoBtn) {
        undoBtn.disabled = false;
        undoBtn.textContent = TRANSCRIPT_UNDO_BATCH_LABEL;
    }
    syncTranscriptFeedbackStrip();
}

function setTranscriptReplaceOpen(open, { restoreFocus = false } = {}) {
    const replaceRow = document.getElementById("transcript-replace-row");
    const toggleBtn = document.getElementById("btn-toggle-transcript-replace");
    const searchInp = document.getElementById("transcript-search-input");
    const replaceInp = document.getElementById("transcript-replace-input");
    if (!replaceRow || !toggleBtn) return;

    const isOpen = Boolean(open);
    replaceRow.hidden = !isOpen;
    toggleBtn.setAttribute("aria-pressed", isOpen ? "true" : "false");
    toggleBtn.setAttribute("aria-expanded", isOpen ? "true" : "false");

    if (searchInp) {
        searchInp.placeholder = isOpen ? "Localizar na legenda" : "Digite uma palavra ou frase";
    }
    if (typeof renderTranscriptResults === "function") {
        renderTranscriptResults();
    }
    if (isOpen) {
        if (searchInp && !searchInp.value.trim()) {
            searchInp.focus();
        } else if (replaceInp) {
            replaceInp.focus();
            replaceInp.select?.();
        }
    } else if (restoreFocus) {
        toggleBtn.focus();
    }
}

function _applyTranscriptBatchResponse(reqVideoId, data) {
    transcriptEdits = data.edits || {};
    const updatedList = Array.isArray(data.updated_segments) ? data.updated_segments : [];
    for (let i = 0; i < updatedList.length; i++) {
        const item = updatedList[i];
        const idx = Number(item?.index);
        if (!Number.isInteger(idx) || idx < 0 || !Array.isArray(activeSegments) || idx >= activeSegments.length) {
            continue;
        }
        activeSegments[idx].text = String(item.text ?? "");
        if (typeof updateTranscriptSegmentIndex === "function") {
            updateTranscriptSegmentIndex(idx);
        }
    }
    if (typeof data.youtube_description === "string") {
        const ytDesc = data.youtube_description;
        const cur = allVideos.find(v => v.id === reqVideoId);
        if (cur && cur.data) cur.data.youtube_description = ytDesc;
        if (typeof updatePublishPackDescription === "function") {
            updatePublishPackDescription(ytDesc);
        }
        if (typeof refreshMetadataValidation === "function") {
            refreshMetadataValidation(reqVideoId);
        }
    }
    showGlossarySuggestions(data.glossary_suggestions || []);
}

async function executeTranscriptReplaceAll() {
    if (isTranscriptBatchBusy) return;
    const reqVideoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
    if (!reqVideoId) return;

    const findText = (document.getElementById("transcript-search-input")?.value || "").trim();
    const replaceText = document.getElementById("transcript-replace-input")?.value || "";
    const wholeWord = Boolean(document.getElementById("transcript-replace-whole-word")?.checked);
    const caseSensitive = Boolean(document.getElementById("transcript-replace-case")?.checked);
    const speaker = document.getElementById("transcript-speaker-filter")?.value || "";
    const overlapOnly = Boolean(document.getElementById("transcript-overlap-only")?.checked);

    if (!findText) {
        showToast("Informe o termo que deseja localizar antes de substituir.", { kind: "warn" });
        document.getElementById("transcript-search-input")?.focus();
        return;
    }

    const btn = document.getElementById("btn-transcript-replace-all");
    const reqSeq = ++transcriptBatchRequestSeq;
    isTranscriptBatchBusy = true;
    if (btn) {
        btn.disabled = true;
        btn.textContent = "Substituindo...";
    }

    try {
        const data = await apiJson(`/api/video/${reqVideoId}/transcript/replace-all`, {
            method: "POST",
            body: {
                find: findText,
                replace: replaceText,
                whole_word: wholeWord,
                case_sensitive: caseSensitive,
                speaker: speaker || null,
                overlap_only: overlapOnly,
            },
        });
        if (reqSeq !== transcriptBatchRequestSeq || reqVideoId !== activeVideoId) return;

        const segCount = Number(data.replaced_segments) || 0;
        const occCount = Number(data.replaced_occurrences) || 0;
        if (segCount <= 0) {
            showToast("Nenhuma fala correspondente encontrada para substituir.", { kind: "info" });
            return;
        }

        lastTranscriptBatchId = data.batch_id || null;
        _applyTranscriptBatchResponse(reqVideoId, data);
        syncTranscriptFeedbackStrip();
        if (typeof renderTranscriptResults === "function") {
            renderTranscriptResults();
        }

        const occLabel = occCount === 1 ? "ocorrência" : "ocorrências";
        const segLabel = segCount === 1 ? "fala" : "falas";
        if (typeof showToast === "function") {
            showToast(`Substituídas ${occCount} ${occLabel} em ${segCount} ${segLabel}.`, {
                kind: "ok",
                id: "transcript-batch-replace",
                durationMs: 8000,
                actionLabel: lastTranscriptBatchId ? "Desfazer lote" : undefined,
                onAction: lastTranscriptBatchId ? (toastEl) => undoLastTranscriptBatch(toastEl) : undefined,
            });
        }
    } catch (err) {
        if (reqSeq === transcriptBatchRequestSeq && reqVideoId === activeVideoId && typeof showToast === "function") {
            showToast("Não foi possível substituir na legenda: " + formatApiError(err), { kind: "error" });
        }
    } finally {
        if (reqSeq === transcriptBatchRequestSeq) {
            isTranscriptBatchBusy = false;
            if (btn) {
                btn.textContent = TRANSCRIPT_REPLACE_ALL_LABEL;
            }
            if (typeof renderTranscriptResults === "function") {
                renderTranscriptResults();
            }
        }
    }
}

async function undoLastTranscriptBatch(toastEl = null) {
    if (isTranscriptBatchBusy || !lastTranscriptBatchId) return;
    const reqVideoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
    if (!reqVideoId) return;

    const batchId = lastTranscriptBatchId;
    const undoBtn = document.getElementById("btn-transcript-undo-batch");
    const reqSeq = ++transcriptBatchRequestSeq;
    const undoHadFocus = Boolean(undoBtn && document.activeElement && undoBtn.contains(document.activeElement));
    isTranscriptBatchBusy = true;
    if (undoBtn) {
        undoBtn.disabled = true;
        undoBtn.textContent = "Desfazendo...";
    }

    try {
        const data = await apiJson(`/api/video/${reqVideoId}/transcript/undo-batch`, {
            method: "POST",
            body: { batch_id: batchId },
        });
        if (reqSeq !== transcriptBatchRequestSeq || reqVideoId !== activeVideoId) return;

        lastTranscriptBatchId = null;
        _applyTranscriptBatchResponse(reqVideoId, data);
        syncTranscriptFeedbackStrip({ undoHadFocus: undoHadFocus || undefined });
        if (typeof renderTranscriptResults === "function") {
            renderTranscriptResults();
        }
        if (typeof dismissToast === "function") {
            dismissToast(toastEl || "transcript-batch-replace");
        }
        const restored = Number(data.restored_segments) || 0;
        const segLabel = restored === 1 ? "fala restaurada" : "falas restauradas";
        if (typeof showToast === "function") {
            showToast(`Lote desfeito: ${restored} ${segLabel}.`, { kind: "ok" });
        }
    } catch (err) {
        if (reqSeq === transcriptBatchRequestSeq && reqVideoId === activeVideoId && typeof showToast === "function") {
            showToast("Não foi possível desfazer o lote: " + formatApiError(err), { kind: "error" });
        }
    } finally {
        if (reqSeq === transcriptBatchRequestSeq) {
            isTranscriptBatchBusy = false;
            if (undoBtn) {
                undoBtn.disabled = false;
                undoBtn.textContent = TRANSCRIPT_UNDO_BATCH_LABEL;
            }
            syncTranscriptFeedbackStrip();
        }
    }
}

function getSegmentEdit(seg, idx) {
    if (idx < 0) return null;
    const edit = transcriptEdits[String(idx)];
    if (!edit) return null;
    const segStart = Number(seg?.start);
    const editStart = Number(edit.start);
    if (!Number.isFinite(segStart) || !Number.isFinite(editStart)) return null;
    return Math.abs(segStart - editStart) <= 0.5 ? edit : null;
}

function getTranscriptSpeakerOptions(currentSpeaker) {
    const names = new Set();
    const addName = (val) => {
        const clean = String(val || "").trim();
        if (clean) names.add(clean);
    };
    addName(currentSpeaker);
    if (typeof activeSegments !== "undefined" && Array.isArray(activeSegments)) {
        for (let i = 0; i < activeSegments.length; i++) {
            addName(activeSegments[i]?.speaker);
        }
    }
    if (typeof activeKnownFriends !== "undefined" && Array.isArray(activeKnownFriends)) {
        activeKnownFriends.forEach(addName);
    }
    if (typeof studioConfig !== "undefined" && studioConfig?.host_name) {
        addName(studioConfig.host_name);
    }
    const datalist = document.getElementById("known-friends-datalist");
    if (datalist && datalist.children) {
        for (let i = 0; i < datalist.children.length; i++) {
            addName(datalist.children[i]?.value);
        }
    }
    return Array.from(names).sort((a, b) => a.localeCompare(b, "pt-BR"));
}

function startTranscriptEdit(row, seg, idx) {
    if (idx < 0) return;
    const textBox = row.querySelector(".transcript-row-text");
    const actions = row.querySelector(".transcript-row-actions");
    const edit = getSegmentEdit(seg, idx);
    const currentSpeaker = String(seg.speaker || "Discord").trim() || "Discord";
    const ts = escapeHtml(formatSecondsToHHMMSS(seg.start));

    const box = document.createElement("div");
    box.className = "transcript-edit-box";
    box.innerHTML = `
        <div class="transcript-edit-top">
            <span class="chapter-ts">${ts}</span>
            <select class="transcript-edit-speaker" aria-label="Locutor da fala"></select>
            <span class="tag-badge transcript-edit-index" data-role="edit-index"></span>
        </div>
        <textarea aria-label="Texto da fala"></textarea>
        <div class="transcript-edit-footer">
            <div class="transcript-edit-metrics" data-role="live-metrics">
                <span class="transcript-metric-text" data-role="metric-summary"></span>
                <span class="tag-badge transcript-metric-cps" data-role="metric-cps"></span>
                <span class="transcript-metric-extra" data-role="metric-extra"></span>
            </div>
            <div class="transcript-edit-actions">
                <button type="button" class="btn-primary btn-sm" data-act="save">Salvar</button>
                <button type="button" class="btn-secondary btn-sm" data-act="cancel">Cancelar</button>
                ${edit ? '<button type="button" class="btn-secondary btn-sm" data-act="undo">Voltar ao original</button>' : ""}
            </div>
        </div>
        <small class="field-hint" data-role="msg" role="status" aria-atomic="true"></small>`;
    const editIdxEl = box.querySelector("[data-role=edit-index]");
    if (editIdxEl) {
        editIdxEl.textContent = `Editando fala #${idx + 1}`;
    }
    const speakerSelect = box.querySelector(".transcript-edit-speaker");
    if (speakerSelect) {
        const speakerOptions = getTranscriptSpeakerOptions(currentSpeaker);
        speakerOptions.forEach(name => {
            const opt = document.createElement("option");
            opt.value = name;
            opt.textContent = name;
            speakerSelect.appendChild(opt);
        });
        speakerSelect.value = currentSpeaker;
    }
    const area = box.querySelector("textarea");
    area.value = seg.text || "";
    const msg = box.querySelector("[data-role=msg]");
    const metricSummaryEl = box.querySelector("[data-role=metric-summary]");
    const metricCpsEl = box.querySelector("[data-role=metric-cps]");
    const metricExtraEl = box.querySelector("[data-role=metric-extra]");

    const updateLiveMetrics = () => {
        if (!metricSummaryEl || !metricCpsEl) return;
        const draftSpeaker = speakerSelect && speakerSelect.value ? speakerSelect.value : currentSpeaker;
        const draftSeg = Object.assign({}, seg, {
            text: area.value,
            speaker: draftSpeaker,
        });
        if (draftSpeaker.toLowerCase() !== "vários" && draftSpeaker.toLowerCase() !== "varios") {
            draftSeg.multi_speaker = false;
        }
        const nextSeg = typeof activeSegments !== "undefined" && Array.isArray(activeSegments) && idx + 1 < activeSegments.length
            ? activeSegments[idx + 1]
            : null;
        let metrics;
        if (typeof evaluateTranscriptSegmentIssues === "function") {
            metrics = evaluateTranscriptSegmentIssues(draftSeg, nextSeg);
        } else {
            const startNum = Number(draftSeg.start) || 0;
            const endNum = Number(draftSeg.end) || startNum;
            const dur = Math.max(0, endNum - startNum);
            const chars = `[${draftSpeaker}]: ${String(area.value || "").trim()}`.length;
            const cps = dur > 0 ? Math.round((chars / dur) * 10) / 10 : null;
            metrics = { issues: cps !== null && cps > 20 ? ["cps_high"] : [], duration: Math.round(dur * 1000) / 1000, chars, maxLineChars: chars, cps };
        }

        const durStr = Number(metrics.duration || 0).toFixed(1).replace(".", ",");
        const charWord = metrics.chars === 1 ? "caractere" : "caracteres";
        metricSummaryEl.textContent = `Duração ${durStr} s • ${metrics.chars} ${charWord}`;

        const cpsHigh = metrics.issues.includes("cps_high");
        if (typeof metrics.cps === "number" && Number.isFinite(metrics.cps)) {
            const cpsStr = metrics.cps.toFixed(1).replace(".", ",");
            metricCpsEl.textContent = cpsHigh ? `${cpsStr} car/s (acima do ideal)` : `${cpsStr} car/s (ideal)`;
        } else {
            metricCpsEl.textContent = cpsHigh ? "duração 0 s (acima do ideal)" : "0,0 car/s (ideal)";
        }
        metricCpsEl.className = `tag-badge transcript-metric-cps${cpsHigh ? " is-warn" : ""}`;

        if (metricExtraEl) {
            metricExtraEl.replaceChildren();
            const otherIssues = metrics.issues.filter(code => code !== "cps_high");
            for (let i = 0; i < otherIssues.length; i++) {
                const code = otherIssues[i];
                const pill = document.createElement("span");
                const severityCls = code === "time_overlap" ? "is-error" : "is-warn";
                pill.className = `tag-badge ${severityCls} transcript-issue-badge`;
                pill.textContent = typeof formatTranscriptIssueBadgeText === "function"
                    ? formatTranscriptIssueBadgeText(code, metrics)
                    : code;
                metricExtraEl.appendChild(pill);
            }
        }
    };

    area.addEventListener("input", updateLiveMetrics);
    if (speakerSelect) {
        speakerSelect.addEventListener("change", updateLiveMetrics);
    }
    updateLiveMetrics();

    textBox.style.display = "none";
    actions.style.display = "none";
    row.insertBefore(box, textBox);
    area.focus();

    const rebuildWithFocus = () => {
        const list = document.getElementById("transcript-results-list");
        if (typeof rebuildListWithFocus === "function" && list) {
            rebuildListWithFocus(list, renderTranscriptResults, {
                key: String(idx),
                itemSelector: ".transcript-row",
                getItemKey: (item) => item?.dataset?.segmentIndex ?? null,
                focusSelector: '[data-act="edit"]',
                findTarget: (container, key) => key !== null
                    ? container.querySelector(`[data-segment-index="${key}"] [data-act="edit"]`)
                    : null,
                fallbacks: ["#transcript-search-input", "#content-panel"],
            });
        } else {
            renderTranscriptResults();
        }
    };

    box.addEventListener("click", async (ev) => {
        const triggerBtn = ev.target?.closest?.("[data-act]") || (ev.target?.dataset?.act ? ev.target : null);
        const act = triggerBtn?.dataset?.act;
        if (!act) return;
        if (act === "cancel") { rebuildWithFocus(); return; }
        const actionButtons = typeof box.querySelectorAll === "function"
            ? Array.from(box.querySelectorAll(".transcript-edit-actions button"))
            : [];
        await withButtonBusy(triggerBtn, async () => {
            const reqVideoId = activeVideoId;
            const url = `/api/video/${reqVideoId}/transcript/${act === "save" ? "edit" : "undo"}`;
            const payload = { index: idx, start: seg.start };
            if (act === "save") {
                payload.text = area.value;
                if (speakerSelect && speakerSelect.value) {
                    payload.speaker = speakerSelect.value;
                }
            }
            msg.textContent = act === "save" ? "Salvando..." : "Restaurando...";
            try {
                const data = await apiJson(url, {
                    method: "POST",
                    body: payload
                });
                if (reqVideoId !== activeVideoId) return;
                transcriptEdits = data.edits || {};
                const e = getSegmentEdit(seg, idx);
                seg.text = typeof data.text === "string" ? data.text : (e ? e.text : (edit ? edit.original : area.value));
                if (typeof data.speaker === "string" && data.speaker) {
                    seg.speaker = data.speaker;
                    if (seg.speaker.toLowerCase() !== "vários" && seg.speaker.toLowerCase() !== "varios") {
                        seg.multi_speaker = false;
                    }
                } else if (act === "save" && speakerSelect && speakerSelect.value) {
                    seg.speaker = speakerSelect.value;
                } else if (act === "undo" && edit && edit.original_speaker) {
                    seg.speaker = edit.original_speaker;
                }
                if (typeof updateTranscriptSegmentIndex === "function") {
                    updateTranscriptSegmentIndex(idx);
                }
                if (typeof refreshTranscriptSpeakerFilter === "function") {
                    refreshTranscriptSpeakerFilter();
                }
                if (typeof data.youtube_description === "string") {
                    const ytDesc = data.youtube_description;
                    const cur = allVideos.find(v => v.id === reqVideoId);
                    if (cur && cur.data) cur.data.youtube_description = ytDesc;
                    if (typeof updatePublishPackDescription === "function") {
                        updatePublishPackDescription(ytDesc);
                    }
                    if (typeof refreshMetadataValidation === "function") {
                        refreshMetadataValidation(reqVideoId);
                    }
                }
                rebuildWithFocus();
                showGlossarySuggestions(data.glossary_suggestions || []);
            } catch (err) {
                if (reqVideoId === activeVideoId) msg.textContent = "Erro: " + formatApiError(err);
            }
        }, {
            label: act === "save" ? "Salvando..." : "Restaurando...",
            relatedButtons: actionButtons,
        });
    });
}

function showGlossarySuggestions(terms) {
    const el = document.getElementById("glossary-suggestions");
    if (!el) return;
    el.replaceChildren();
    el.style.display = terms.length ? "flex" : "none";
    terms.slice(0, 5).forEach(term => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn-tweak";
        btn.textContent = `Adicionar "${term}" ao glossário`;
        btn.title = "Você corrigiu esta palavra mais de uma vez. Ela ajuda o programa nas próximas transcrições.";
        btn.addEventListener("click", async () => {
            if (btn.dataset.saving === "1") return;
            btn.dataset.saving = "1";
            btn.setAttribute("aria-disabled", "true");
            try {
                const cur = await apiJson("/api/glossary");
                await apiJson("/api/glossary", {
                    method: "POST",
                    body: { text: [...(cur.terms || []), term].join("\n") }
                });
                if (typeof removeOrHideWithFocus === "function") {
                    removeOrHideWithFocus(btn, {
                        mode: "remove",
                        siblingSelector: "button",
                        afterMutate: () => {
                            syncTranscriptFeedbackStrip();
                        },
                        fallbacks: ["#btn-toggle-transcript-replace", "#transcript-search-input", "#content-panel"],
                        preventScroll: true,
                    });
                } else {
                    btn.remove();
                    syncTranscriptFeedbackStrip();
                }
            } catch (err) {
                delete btn.dataset.saving;
                btn.removeAttribute("aria-disabled");
                btn.textContent = "Erro ao salvar no glossário";
                showToast("Erro ao salvar no glossário: " + formatApiError(err), { kind: "error" });
            }
        });
        el.appendChild(btn);
    });
    syncTranscriptFeedbackStrip();
}
