// =========================================================================
// EDITOR DE LEGENDA: corrige o texto de uma fala e refaz o .srt (A6)
// =========================================================================

let transcriptEdits = {};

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
        </div>
        <textarea aria-label="Texto da fala"></textarea>
        <div class="transcript-edit-actions">
            <button type="button" class="btn-primary btn-sm" data-act="save">Salvar</button>
            <button type="button" class="btn-secondary btn-sm" data-act="cancel">Cancelar</button>
            ${edit ? '<button type="button" class="btn-secondary btn-sm" data-act="undo">Voltar ao original</button>' : ""}
        </div>
        <small class="field-hint" data-role="msg"></small>`;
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
    el.style.display = terms.length ? "block" : "none";
    terms.slice(0, 5).forEach(term => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn-tweak";
        btn.textContent = `Adicionar "${term}" ao glossário`;
        btn.title = "Você corrigiu esta palavra mais de uma vez. Ela ajuda o Whisper nas próximas transcrições.";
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
                            if (!el.children.length) el.style.display = "none";
                        },
                        fallbacks: ["#btn-toggle-transcript", "#transcript-search-input", "#content-panel"],
                        preventScroll: true,
                    });
                } else {
                    btn.remove();
                    if (!el.children.length) el.style.display = "none";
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
}
