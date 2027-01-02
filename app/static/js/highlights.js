const SILENCE_PROFILES = {
    padrao: { noise_db: -35.0, min_duration: 1.0, margin_sec: 0.2 },
    conservador: { noise_db: -45.0, min_duration: 1.5, margin_sec: 0.2 },
    agressivo: { noise_db: -30.0, min_duration: 0.6, margin_sec: 0.2 },
};

const cutExportState = {
    orientation: "16_9",
    container: "mkv",
    vertical_layout: "center_crop",
    cam_corner: "top_left",
    name_pattern: "padrao",
    group_by_source: false,
    savedKeepAllTracks: false,
    savedExactCut: false,
    remove_silence: false,
    silence_profile: "padrao",
};

const VALID_CUT_NAME_PATTERNS = new Set(["padrao", "titulo_primeiro", "titulo_tempo"]);
const WINDOWS_RESERVED_PREVIEW_RE = /^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])$/i;
let activePreviewSample = { title: "", startSec: 0 };

function sanitizePreviewSegment(raw, maxLen, fallback) {
    let clean = Array.from(String(raw || ""))
        .filter(ch => ch.charCodeAt(0) >= 32)
        .join("")
        .replace(/[\\/*?:"<>|]/g, "")
        .replace(/^\[\s*([^\[\]]+?)\s*\]\s*[-–—:]?\s*/, "$1 - ")
        .replace(/\[\s*([^\[\]]+?)\s*\]/g, "$1")
        .replace(/\[|\]/g, "-")
        .replace(/\s*-\s*-\s*/g, " - ")
        .replace(/\s+/g, " ")
        .replace(/^[ -]+/, "")
        .replace(/[ .-]+$/, "");
    clean = clean.slice(0, maxLen).replace(/[ .-]+$/, "");
    if (!clean) return fallback;
    const head = clean.split(".", 1)[0].trim();
    if (WINDOWS_RESERVED_PREVIEW_RE.test(head)) {
        clean = `_${clean}`.slice(0, maxLen).replace(/[ .-]+$/, "") || fallback;
    }
    return clean;
}

function getActiveSourceStemForPreview() {
    if (typeof allVideos !== "undefined" && Array.isArray(allVideos) && typeof activeVideoId !== "undefined" && activeVideoId) {
        const video = allVideos.find(v => String(v.id) === String(activeVideoId));
        if (video?.filename) {
            return String(video.filename).replace(/\.[^.]+$/, "");
        }
    }
    return "2026-04-12 20-15-00 - Gravacao";
}

function updateCutFilenamePreview(sampleTitle, sampleStartSec) {
    const previewEl = document.getElementById("cut-filename-preview");
    if (!previewEl) return;

    if (typeof sampleTitle === "string") {
        activePreviewSample.title = sampleTitle;
    }
    if (typeof sampleStartSec === "number" && Number.isFinite(sampleStartSec)) {
        activePreviewSample.startSec = Math.max(0, sampleStartSec);
    }

    const opts = getCutExportOptions();
    const ext = opts.container === "mp4" ? ".mp4" : ".mkv";
    const sourceStem = getActiveSourceStemForPreview();
    const dateMatch = sourceStem.match(/^(\d{4}-\d{2}-\d{2}\s+\d{2}-\d{2}-\d{2})/);
    const sourcePrefix = dateMatch ? dateMatch[1] : sanitizePreviewSegment(sourceStem, 45, "Gravacao");

    const firstCardInput = document.querySelector("#highlights-grid .highlight-title-input");
    const manualInput = document.getElementById("manual-cut-title");
    const rawTitle = (activePreviewSample.title || firstCardInput?.value || manualInput?.value || "Melhor momento").trim();
    const cleanTitle = sanitizePreviewSegment(rawTitle, 80, "Corte");

    let fileStem = `${sourcePrefix} - Corte - ${cleanTitle}`;
    if (opts.name_pattern === "titulo_primeiro") {
        fileStem = `${cleanTitle} - ${sourcePrefix}`;
    } else if (opts.name_pattern === "titulo_tempo") {
        const startTag = formatSecondsToHHMMSS(activePreviewSample.startSec || 0).replace(/:/g, "-");
        fileStem = `${cleanTitle} (${startTag})`;
    }

    const fileName = `${fileStem}${ext}`;
    let relPath = fileName;
    if (opts.group_by_source) {
        const folderName = sanitizePreviewSegment(sourceStem, 60, "Gravacao");
        relPath = `${folderName}/${fileName}`;
    }
    previewEl.textContent = `Prévia do arquivo: ${relPath}`;
}

function resetCutFilenamePreview() {
    activePreviewSample = { title: "", startSec: 0 };
    updateCutFilenamePreview();
}

function getCutExportOptions() {
    const keepChk = document.getElementById("chk-keep-all-tracks");
    const exactChk = document.getElementById("chk-exact-cut");
    const patternSel = document.getElementById("select-name-pattern");
    const subfolderChk = document.getElementById("chk-group-subfolder");
    const silenceChk = document.getElementById("chk-remove-silence");
    const silenceProfileSel = document.getElementById("select-silence-profile");
    const isVertical = cutExportState.orientation === "9_16";
    const isMp4 = cutExportState.container === "mp4";
    const rawPattern = patternSel?.value || cutExportState.name_pattern;
    const namePattern = VALID_CUT_NAME_PATTERNS.has(rawPattern) ? rawPattern : "padrao";
    const groupBySource = subfolderChk ? Boolean(subfolderChk.checked) : Boolean(cutExportState.group_by_source);
    const removeSilence = silenceChk ? Boolean(silenceChk.checked) : Boolean(cutExportState.remove_silence);
    const rawProfile = silenceProfileSel?.value || cutExportState.silence_profile;
    const profile = SILENCE_PROFILES[rawProfile] || SILENCE_PROFILES.padrao;
    return {
        orientation: cutExportState.orientation,
        container: cutExportState.container,
        vertical_layout: cutExportState.vertical_layout,
        cam_corner: cutExportState.cam_corner,
        keep_all_tracks: isMp4 ? false : Boolean(keepChk?.checked),
        exact_cut: isVertical ? true : Boolean(exactChk?.checked),
        name_pattern: namePattern,
        group_by_source: groupBySource,
        remove_silence: removeSilence,
        silence_noise_db: profile.noise_db,
        silence_min_duration: profile.min_duration,
        silence_margin_sec: profile.margin_sec,
    };
}

function formatCutButtonLabel() {
    const orient = cutExportState.orientation === "9_16" ? "9:16" : "16:9";
    const fmt = cutExportState.container === "mp4" ? "MP4" : "MKV";
    return `Exportar corte ${orient} ${fmt}`;
}

function _highlightA11yLabel(visibleLabel, contextText) {
    if (typeof composeAccessibleLabel === "function") {
        return composeAccessibleLabel(visibleLabel, contextText);
    }
    return `${String(visibleLabel ?? "").trim()} ${String(contextText ?? "").trim()}`.trim();
}

function updateHighlightCutButtons() {
    const label = formatCutButtonLabel();
    document.querySelectorAll("#highlights-grid .btn-cut").forEach(btn => {
        if (!btn.disabled) {
            btn.textContent = label;
            const clipTitle = btn.dataset?.clipTitle || "";
            if (clipTitle) {
                btn.setAttribute("aria-label", _highlightA11yLabel(label, clipTitle));
            }
        }
    });
}

function syncCutOptionsUI() {
    const isVertical = cutExportState.orientation === "9_16";
    const isMp4 = cutExportState.container === "mp4";

    document.querySelectorAll("[data-cut-orientation]").forEach(btn => {
        const active = btn.dataset.cutOrientation === cutExportState.orientation;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    document.querySelectorAll("[data-cut-container]").forEach(btn => {
        const active = btn.dataset.cutContainer === cutExportState.container;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    const verticalBox = document.getElementById("vertical-layout-options");
    if (verticalBox) verticalBox.hidden = !isVertical;

    document.querySelectorAll("[data-vertical-layout]").forEach(btn => {
        const active = btn.dataset.verticalLayout === cutExportState.vertical_layout;
        btn.classList.toggle("is-active", active);
        btn.setAttribute("aria-pressed", active ? "true" : "false");
    });

    const camWrap = document.getElementById("cam-corner-wrap");
    if (camWrap) camWrap.hidden = !isVertical || cutExportState.vertical_layout !== "split_screen";

    const camSel = document.getElementById("select-cam-corner");
    if (camSel && camSel.value !== cutExportState.cam_corner) {
        camSel.value = cutExportState.cam_corner;
    }

    const keepChk = document.getElementById("chk-keep-all-tracks");
    const keepLine = document.getElementById("keep-all-tracks-line");
    const keepNote = document.getElementById("keep-all-tracks-note");
    if (keepChk) {
        if (isMp4) {
            keepChk.checked = false;
            keepChk.disabled = true;
        } else {
            keepChk.disabled = false;
            keepChk.checked = cutExportState.savedKeepAllTracks;
        }
    }
    if (keepLine) keepLine.classList.toggle("is-disabled", isMp4);
    if (keepNote) keepNote.textContent = isMp4 ? "(indisponível em MP4)" : "";

    const exactChk = document.getElementById("chk-exact-cut");
    const exactLine = document.getElementById("exact-cut-line");
    const exactNote = document.getElementById("exact-cut-note");
    if (exactChk) {
        if (isVertical) {
            exactChk.checked = true;
            exactChk.disabled = true;
        } else {
            exactChk.disabled = false;
            exactChk.checked = cutExportState.savedExactCut;
        }
    }
    if (exactLine) exactLine.classList.toggle("is-disabled", isVertical);
    if (exactNote) exactNote.textContent = isVertical ? "(obrigatório em 9:16)" : "";

    const silenceChk = document.getElementById("chk-remove-silence");
    if (silenceChk && silenceChk.checked !== cutExportState.remove_silence) {
        silenceChk.checked = cutExportState.remove_silence;
    }
    const silenceWrap = document.getElementById("silence-profile-wrap");
    if (silenceWrap) silenceWrap.hidden = !cutExportState.remove_silence;
    const silenceSel = document.getElementById("select-silence-profile");
    if (silenceSel && silenceSel.value !== cutExportState.silence_profile) {
        silenceSel.value = cutExportState.silence_profile;
    }

    const hint = document.getElementById("cut-options-hint");
    if (hint) {
        let baseHint = "";
        if (!isVertical && !isMp4) {
            baseHint = "Em 16:9 MKV sem corte exato, o vídeo é copiado sem perda de qualidade e pode começar 1 ou 2 segundos antes (no quadro-chave anterior).";
        } else if (!isVertical && isMp4) {
            baseHint = "Em 16:9 MP4 sem corte exato, o vídeo é remuxado sem recodificar (qualidade original), com áudio AAC estéreo e início rápido para web.";
        } else if (isVertical && isMp4) {
            baseHint = "Shorts, TikTok e Reels recebem MP4 1080x1920 em alta qualidade (CRF 16) com áudio YouTube Gold estéreo.";
        } else {
            baseHint = "Em 9:16 MKV, o vídeo sai em 1080x1920 (CRF 16) e você pode manter todas as faixas de áudio separadas para editar depois.";
        }
        if (cutExportState.remove_silence) {
            const exactActive = isVertical || cutExportState.savedExactCut;
            baseHint += exactActive
                ? " Remoção de silêncios ativa com corte exato no quadro (CRF 16)."
                : " Remoção de silêncios ativa sem recodificar o vídeo (emendas nos quadros-chave).";
        }
        hint.textContent = baseHint;
    }

    const patternSel = document.getElementById("select-name-pattern");
    if (patternSel && patternSel.value !== cutExportState.name_pattern) {
        patternSel.value = cutExportState.name_pattern;
    }

    const subfolderChk = document.getElementById("chk-group-subfolder");
    if (subfolderChk && subfolderChk.checked !== cutExportState.group_by_source) {
        subfolderChk.checked = cutExportState.group_by_source;
    }

    updateHighlightCutButtons();
    updateCutFilenamePreview();
    if (typeof updateBatchButton === "function") updateBatchButton();
}

function setupCutOptions() {
    document.querySelectorAll("[data-cut-orientation]").forEach(btn => {
        btn.addEventListener("click", () => {
            const val = btn.dataset.cutOrientation;
            if (val === "16_9" || val === "9_16") {
                cutExportState.orientation = val;
                syncCutOptionsUI();
            }
        });
    });

    document.querySelectorAll("[data-cut-container]").forEach(btn => {
        btn.addEventListener("click", () => {
            const val = btn.dataset.cutContainer;
            if (val === "mkv" || val === "mp4") {
                cutExportState.container = val;
                syncCutOptionsUI();
            }
        });
    });

    document.querySelectorAll("[data-vertical-layout]").forEach(btn => {
        btn.addEventListener("click", () => {
            const val = btn.dataset.verticalLayout;
            if (val === "center_crop" || val === "blur_pad" || val === "split_screen") {
                cutExportState.vertical_layout = val;
                syncCutOptionsUI();
            }
        });
    });

    document.getElementById("select-cam-corner")?.addEventListener("change", (e) => {
        cutExportState.cam_corner = e.target.value || "top_left";
    });

    document.getElementById("chk-keep-all-tracks")?.addEventListener("change", (e) => {
        if (cutExportState.container === "mkv") {
            cutExportState.savedKeepAllTracks = Boolean(e.target.checked);
        }
    });

    document.getElementById("chk-exact-cut")?.addEventListener("change", (e) => {
        if (cutExportState.orientation === "16_9") {
            cutExportState.savedExactCut = Boolean(e.target.checked);
            syncCutOptionsUI();
        }
    });

    document.getElementById("chk-remove-silence")?.addEventListener("change", (e) => {
        cutExportState.remove_silence = Boolean(e.target.checked);
        syncCutOptionsUI();
    });

    document.getElementById("select-silence-profile")?.addEventListener("change", (e) => {
        const val = e.target.value;
        cutExportState.silence_profile = SILENCE_PROFILES[val] ? val : "padrao";
        syncCutOptionsUI();
    });

    document.getElementById("select-name-pattern")?.addEventListener("change", (e) => {
        const val = e.target.value;
        cutExportState.name_pattern = VALID_CUT_NAME_PATTERNS.has(val) ? val : "padrao";
        updateCutFilenamePreview();
    });

    document.getElementById("chk-group-subfolder")?.addEventListener("change", (e) => {
        cutExportState.group_by_source = Boolean(e.target.checked);
        updateCutFilenamePreview();
    });

    document.getElementById("manual-cut-title")?.addEventListener("input", (e) => {
        const startRaw = (document.getElementById("manual-cut-start")?.value || "").trim();
        const parsedStart = parseTimestampToSeconds(startRaw);
        updateCutFilenamePreview(e.target.value, Number.isNaN(parsedStart) ? 0 : parsedStart);
    });

    syncCutOptionsUI();
}

const CUT_DRAFT_STORAGE_PREFIX = "banido_cut_drafts_v1_";
const CUT_DRAFT_EPSILON = 0.005;

function _formatHighlightRangeTime(sec) {
    if (typeof formatSecondsPrecise === "function") return formatSecondsPrecise(sec);
    return formatSecondsToHHMMSS(sec);
}

function _highlightDraftStorageKey(videoId) {
    return `${CUT_DRAFT_STORAGE_PREFIX}${videoId}`;
}

function _highlightCardDraftKey(index, origStartSec) {
    const safeStart = Number.isFinite(origStartSec) ? origStartSec : 0;
    return `${index}_${safeStart.toFixed(2)}`;
}

function _readHighlightDrafts(videoId) {
    if (videoId === null || videoId === undefined) return {};
    try {
        if (typeof localStorage === "undefined") return {};
        const raw = localStorage.getItem(_highlightDraftStorageKey(videoId));
        if (!raw) return {};
        const parsed = JSON.parse(raw);
        return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch (_) {
        return {};
    }
}

function _writeHighlightDrafts(videoId, drafts) {
    if (videoId === null || videoId === undefined) return;
    try {
        if (typeof localStorage === "undefined") return;
        const key = _highlightDraftStorageKey(videoId);
        const keys = Object.keys(drafts || {});
        if (keys.length === 0) {
            localStorage.removeItem(key);
        } else {
            localStorage.setItem(key, JSON.stringify(drafts));
        }
    } catch (_) { /* armazenamento local indisponível */ }
}

function _saveHighlightCardDraft(videoId, cardKey, startSec, endSec, inBatch, origStartSec, origEndSec) {
    const drafts = _readHighlightDrafts(videoId);
    const timesEdited = (
        Math.abs(startSec - origStartSec) > CUT_DRAFT_EPSILON ||
        Math.abs(endSec - origEndSec) > CUT_DRAFT_EPSILON
    );
    if (!timesEdited && !inBatch) {
        delete drafts[cardKey];
    } else {
        drafts[cardKey] = {
            startSec,
            endSec,
            inBatch: Boolean(inBatch),
        };
    }
    _writeHighlightDrafts(videoId, drafts);
}

function _removeHighlightCardDraft(videoId, cardKey) {
    const drafts = _readHighlightDrafts(videoId);
    if (Object.hasOwn(drafts, cardKey)) {
        delete drafts[cardKey];
        _writeHighlightDrafts(videoId, drafts);
    }
}

function renderHighlights(videoId, highlights, totalDurationSec = 0, videoFps = 0) {
    const grid = document.getElementById("highlights-grid");
    grid.replaceChildren();
    resetBatchCards();

    if (highlights.length === 0) {
        grid.innerHTML = `<p class="ui-empty-note">Nenhum melhor momento identificado nesta sessão.</p>`;
        activePreviewSample = { title: "", startSec: 0 };
        updateCutFilenamePreview();
        return;
    }

    let firstSampleSet = false;

    const savedDrafts = _readHighlightDrafts(videoId);

    highlights.forEach((h, idx) => {
        const card = document.createElement("div");
        card.className = "highlight-card";

        let origStartSec = parseTimestampToSeconds(h.start);
        if (Number.isNaN(origStartSec)) origStartSec = parseTimestampToSeconds(h.start_time);
        if (Number.isNaN(origStartSec)) origStartSec = 0;

        let origEndSec = parseTimestampToSeconds(h.end);
        if (Number.isNaN(origEndSec)) origEndSec = parseTimestampToSeconds(h.end_time);
        if (Number.isNaN(origEndSec) || origEndSec <= origStartSec) origEndSec = origStartSec + 30;

        const draftKey = _highlightCardDraftKey(idx, origStartSec);
        const draft = savedDrafts[draftKey];
        let startSec = origStartSec;
        let endSec = origEndSec;
        let initialInBatch = false;

        if (draft && typeof draft === "object") {
            const dStart = Number(draft.startSec);
            const dEnd = Number(draft.endSec);
            if (Number.isFinite(dStart) && Number.isFinite(dEnd) && dStart >= 0 && dEnd > dStart) {
                const maxEnd = totalDurationSec > 0 ? totalDurationSec : dEnd;
                const clampedEnd = Math.min(maxEnd, dEnd);
                if (clampedEnd > dStart) {
                    startSec = dStart;
                    endSec = clampedEnd;
                }
            }
            initialInBatch = Boolean(draft.inBatch);
        }

        const clipTitle = String(h.title || "").trim() || "Corte";

        card.innerHTML = `
            <div>
                <div class="highlight-header">
                    <span class="hl-range-label"></span>
                    <span class="highlight-header-badges">
                        <span class="hl-edited-badge" hidden>Editado</span>
                        <span class="score-badge" title="${h.score_ai !== undefined ? `Nota final = IA (${escapeHtml(String(h.score_ai))}) combinada com risada e caos de vozes (${escapeHtml(String(h.score_hype))})` : "Nota da IA para o quanto o trecho é engraçado ou agitado"}">Nota ${escapeHtml(String(h.score ?? 85))}</span>
                    </span>
                </div>
                ${h.score_ai !== undefined ? `<div class="highlight-scores">IA ${escapeHtml(String(h.score_ai))} · Risada e caos ${escapeHtml(String(h.score_hype))}</div>` : ""}
                <input type="text" class="highlight-title-input" aria-label="Nome do corte" placeholder="Nome do corte">
                <div class="highlight-reason">${escapeHtml(h.reason || "")}</div>
                ${h.adjust_note ? `<div class="highlight-adjust ${h.needs_review ? "needs-review" : ""}">${h.needs_review ? "Revisar: " : "Ajustado à fala: "}${escapeHtml(h.adjust_note)}${h.suggestion ? " Abra a pré-visualização e use a sugestão." : ""}</div>` : ""}
            </div>
        `;

        const titleInput = card.querySelector(".highlight-title-input");
        const getCurrentTitle = () => (titleInput?.value || "").trim() || clipTitle;
        if (titleInput) {
            titleInput.value = clipTitle;
            titleInput.addEventListener("input", () => {
                updateCutFilenamePreview(getCurrentTitle(), startSec);
            });
            titleInput.addEventListener("focus", () => {
                updateCutFilenamePreview(getCurrentTitle(), startSec);
            });
            titleInput.addEventListener("blur", () => {
                if (!titleInput.value.trim()) {
                    titleInput.value = clipTitle;
                }
                updateCutFilenamePreview(getCurrentTitle(), startSec);
            });
            titleInput.addEventListener("keydown", (e) => {
                if (e.key === "Enter") {
                    titleInput.blur();
                }
            });
        }

        if (!firstSampleSet) {
            activePreviewSample = { title: clipTitle, startSec };
            firstSampleSet = true;
        }

        const rangeEl = card.querySelector(".hl-range-label");
        const editedBadge = card.querySelector(".hl-edited-badge");

        // Controles de ajuste fino (-5s / +5s no início e no fim)
        const tweakRow = document.createElement("div");
        tweakRow.className = "highlight-tweak-row";

        const batchChk = document.createElement("input");
        batchChk.type = "checkbox";
        batchChk.checked = initialInBatch;
        batchChk.setAttribute("aria-label", _highlightA11yLabel("Incluir no lote", `o corte ${clipTitle}`));

        const btnRestore = document.createElement("button");
        btnRestore.type = "button";
        btnRestore.className = "btn-tweak btn-tweak-restore";
        btnRestore.textContent = "Restaurar";
        btnRestore.setAttribute("aria-label", _highlightA11yLabel("Restaurar", `tempos do corte ${clipTitle}`));
        btnRestore.hidden = true;

        const updateRangeLabel = () => {
            const durS = Math.max(1, Math.round(endSec - startSec));
            rangeEl.textContent = `${_formatHighlightRangeTime(startSec)} até ${_formatHighlightRangeTime(endSec)} (${durS}s)`;
            const isEdited = (
                Math.abs(startSec - origStartSec) > CUT_DRAFT_EPSILON ||
                Math.abs(endSec - origEndSec) > CUT_DRAFT_EPSILON
            );
            if (editedBadge) editedBadge.hidden = !isEdited;
            if (isEdited) {
                btnRestore.hidden = false;
            } else if (!btnRestore.hidden && typeof removeOrHideWithFocus === "function") {
                removeOrHideWithFocus(btnRestore, {
                    mode: "hide",
                    siblingSelector: "button",
                    fallbacks: [
                        () => btnRestore.closest(".tweak-actions")?.querySelector("button:not([hidden]):not(:disabled)"),
                        () => tweakRow.querySelector("button:not([hidden]):not(:disabled)"),
                        () => card.querySelector("button:not([hidden]):not(:disabled)"),
                    ],
                    preventScroll: true,
                });
            } else {
                btnRestore.hidden = true;
            }
        };

        const persistCardDraft = () => {
            _saveHighlightCardDraft(videoId, draftKey, startSec, endSec, batchChk.checked, origStartSec, origEndSec);
        };

        btnRestore.addEventListener("click", () => {
            startSec = origStartSec;
            endSec = origEndSec;
            _removeHighlightCardDraft(videoId, draftKey);
            updateRangeLabel();
            updateCutFilenamePreview(getCurrentTitle(), startSec);
        });

        updateRangeLabel();

        const startGrp = createAdjustmentGroup({
            tag: "span",
            className: "tweak-group",
            groupLabel: `Ajustar início do corte ${clipTitle}`,
            visibleLabel: "Início:",
            buttonContext: `no início do corte ${clipTitle}`,
            buttons: [
                {
                    label: "-5s",
                    onClick: () => {
                        startSec = Math.max(0, startSec - 5);
                        updateRangeLabel();
                        updateCutFilenamePreview(getCurrentTitle(), startSec);
                        persistCardDraft();
                    },
                },
                {
                    label: "+5s",
                    onClick: () => {
                        startSec = Math.min(endSec - 3, startSec + 5);
                        updateRangeLabel();
                        updateCutFilenamePreview(getCurrentTitle(), startSec);
                        persistCardDraft();
                    },
                },
            ],
        });

        const endGrp = createAdjustmentGroup({
            tag: "span",
            className: "tweak-group",
            groupLabel: `Ajustar fim do corte ${clipTitle}`,
            visibleLabel: "Fim:",
            buttonContext: `no fim do corte ${clipTitle}`,
            buttons: [
                {
                    label: "-5s",
                    onClick: () => {
                        endSec = Math.max(startSec + 3, endSec - 5);
                        updateRangeLabel();
                        persistCardDraft();
                    },
                },
                {
                    label: "+5s",
                    onClick: () => {
                        const cap = totalDurationSec > 0 ? totalDurationSec : (endSec + 60);
                        endSec = Math.min(cap, endSec + 5);
                        updateRangeLabel();
                        persistCardDraft();
                    },
                },
            ],
        });

        const btnPreview = document.createElement("button");
        btnPreview.type = "button";
        btnPreview.className = "btn-tweak";
        btnPreview.textContent = "Pré-visualizar";
        btnPreview.setAttribute("aria-label", _highlightA11yLabel("Pré-visualizar", `corte ${clipTitle}`));
        btnPreview.addEventListener("click", () => {
            const cutOpts = getCutExportOptions();
            openClipPreview({
                videoId, title: getCurrentTitle(), startSec, endSec, totalDurationSec,
                fps: videoFps || undefined,
                suggestion: h.suggestion,
                orientation: cutOpts.orientation,
                verticalLayout: cutOpts.vertical_layout,
                camCorner: cutOpts.cam_corner,
                onApply: (s, e) => {
                    startSec = s;
                    endSec = e;
                    updateRangeLabel();
                    updateCutFilenamePreview(getCurrentTitle(), startSec);
                    persistCardDraft();
                }
            });
        });

        const tweakActions = document.createElement("span");
        tweakActions.className = "tweak-actions";
        tweakActions.append(btnRestore, btnPreview);

        tweakRow.appendChild(startGrp);
        tweakRow.appendChild(endGrp);
        tweakRow.appendChild(tweakActions);
        card.appendChild(tweakRow);

        // Prévia de áudio antes de exportar o corte 4K
        const previewWrap = document.createElement("div");
        previewWrap.style.marginBottom = "8px";
        const btnPrev = document.createElement("button");
        btnPrev.type = "button";
        btnPrev.className = "btn-secondary btn-sm";
        btnPrev.style.width = "100%";
        btnPrev.style.marginBottom = "5px";
        const setAudioPreviewBtnLabel = (labelText) => {
            btnPrev.textContent = labelText;
            btnPrev.setAttribute("aria-label", _highlightA11yLabel(labelText, `do corte ${clipTitle}`));
        };
        setAudioPreviewBtnLabel("Ouvir prévia");

        const audioPrev = document.createElement("audio");
        audioPrev.controls = true;
        audioPrev.preload = "none";
        audioPrev.style.width = "100%";
        audioPrev.style.height = "30px";
        audioPrev.style.display = "none";

        let previewReqSeq = 0;
        const isPreviewStillValid = (reqId) => (
            activeVideoId === videoId &&
            audioPrev.isConnected === true &&
            reqId === previewReqSeq
        );

        btnPrev.addEventListener("click", async () => {
            const key = `${startSec.toFixed(1)}_${endSec.toFixed(1)}`;
            if (audioPrev.dataset.loadedKey === key) {
                if (activeVideoId !== videoId || audioPrev.isConnected !== true) {
                    return;
                }
                audioPrev.currentTime = 0;
                audioPrev.play().catch(() => { /* autoplay bloqueado pelo navegador */ });
                return;
            }
            const reqId = ++previewReqSeq;
            const orig = btnPrev.textContent;
            btnPrev.disabled = true;
            setAudioPreviewBtnLabel("Carregando prévia...");
            try {
                const url = `/api/audio/preview/${videoId}?start=${startSec.toFixed(1)}&end=${endSec.toFixed(1)}&t=${Date.now()}`;
                const { blob } = await apiBlob(url);
                if (!isPreviewStillValid(reqId)) {
                    return;
                }
                const objUrl = registerPreviewBlobUrl(blob);
                audioPrev.src = objUrl;
                audioPrev.dataset.loadedKey = key;
                audioPrev.style.display = "block";
                setAudioPreviewBtnLabel("Ouvir de novo");
                await audioPrev.play().catch(() => { /* autoplay bloqueado pelo navegador */ });
            } catch (e) {
                if (!isPreviewStillValid(reqId)) {
                    return;
                }
                showToast("Não foi possível carregar prévia do momento: " + formatApiError(e), { kind: "error" });
                setAudioPreviewBtnLabel(orig);
            } finally {
                if (reqId === previewReqSeq && btnPrev.isConnected === true) {
                    btnPrev.disabled = false;
                }
            }
        });
        previewWrap.appendChild(btnPrev);
        previewWrap.appendChild(audioPrev);
        card.appendChild(previewWrap);

        // C3: seleção para exportar em lote
        const batchLabel = document.createElement("label");
        batchLabel.className = "check-row";
        const batchTxt = document.createElement("span");
        batchTxt.textContent = "Incluir no lote";
        batchLabel.append(batchChk, batchTxt);
        card.appendChild(batchLabel);
        batchChk.addEventListener("change", persistCardDraft);
        registerBatchCard(batchChk, () => ({ startSec, endSec }), getCurrentTitle, persistCardDraft);

        const btn = document.createElement("button");
        btn.className = "btn-cut";
        btn.dataset.clipTitle = clipTitle;
        const cutLabel = formatCutButtonLabel();
        btn.textContent = cutLabel;
        btn.setAttribute("aria-label", _highlightA11yLabel(cutLabel, clipTitle));
        btn.addEventListener("click", () => cutHighlight(btn, videoId, startSec, endSec, getCurrentTitle()));
        card.appendChild(btn);

        grid.appendChild(card);
    });

    updateCutFilenamePreview();
    if (typeof updateBatchButton === "function") {
        updateBatchButton();
    }
}

async function exportManualCut() {
    if (!activeVideoId) return;
    const targetVideoId = activeVideoId;
    showInlineFeedback("manual-cut-feedback", "");
    const startRaw = (document.getElementById("manual-cut-start")?.value || "").trim();
    const endRaw = (document.getElementById("manual-cut-end")?.value || "").trim();
    const title = (document.getElementById("manual-cut-title")?.value || "").trim() || "Corte Manual";
    const btn = document.getElementById("btn-manual-cut-export");

    const startSec = parseTimestampToSeconds(startRaw);
    const endSec = parseTimestampToSeconds(endRaw);
    if (Number.isNaN(startSec) || Number.isNaN(endSec) || endSec <= startSec) {
        showInlineFeedback("manual-cut-feedback", "Informe tempos válidos de Início e Fim (ex: 00:12:30 até 00:13:45) com Fim maior que Início.", "error");
        document.getElementById("manual-cut-start")?.focus();
        return;
    }

    const origTxt = btn ? btn.textContent : "";
    try {
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Exportando...";
        }
        const cutOpts = getCutExportOptions();
        const data = await apiJson("/api/cut", {
            method: "POST",
            body: {
                video_id: targetVideoId,
                start_sec: startSec,
                end_sec: endSec,
                title: title,
                boost_discord: true,
                keep_all_tracks: cutOpts.keep_all_tracks,
                exact_cut: cutOpts.exact_cut,
                orientation: cutOpts.orientation,
                container: cutOpts.container,
                vertical_layout: cutOpts.vertical_layout,
                cam_corner: cutOpts.cam_corner,
                name_pattern: cutOpts.name_pattern,
                group_by_source: cutOpts.group_by_source,
                remove_silence: cutOpts.remove_silence,
                silence_noise_db: cutOpts.silence_noise_db,
                silence_min_duration: cutOpts.silence_min_duration,
                silence_margin_sec: cutOpts.silence_margin_sec
            }
        });
        const clipsDir = studioConfig.clips_dir || "Cortes";
        const savedTarget = data.clip_path || `${clipsDir}/${data.filename}`;
        const silenceInfo = describeSilenceTrim(data);
        const verif = describeCutVerification(data.verification).replace(/\n+/g, " ").trim();
        const details = [silenceInfo, verif].filter(Boolean).join(" — ");
        const fullMsg = `Corte exportado: ${savedTarget}${details ? " — " + details : ""}`;
        if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
            showInlineFeedback("manual-cut-feedback", fullMsg, "ok");
        }
        showToast(fullMsg, { kind: "ok", persistent: true });
    } catch (e) {
        const errMsg = "Erro ao gerar corte manual: " + formatApiError(e);
        if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
            showInlineFeedback("manual-cut-feedback", errMsg, "error");
        }
        showToast(errMsg, { kind: "error" });
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = origTxt;
        }
    }
}

async function cutHighlight(btn, videoId, startSec, endSec, title) {
    try {
        btn.innerText = "Exportando...";
        if (title) btn.setAttribute("aria-label", _highlightA11yLabel("Exportando...", title));
        btn.disabled = true;

        const cutOpts = getCutExportOptions();
        const data = await apiJson("/api/cut", {
            method: "POST",
            body: {
                video_id: videoId,
                start_sec: startSec,
                end_sec: endSec,
                title: title,
                boost_discord: true,
                keep_all_tracks: cutOpts.keep_all_tracks,
                exact_cut: cutOpts.exact_cut,
                orientation: cutOpts.orientation,
                container: cutOpts.container,
                vertical_layout: cutOpts.vertical_layout,
                cam_corner: cutOpts.cam_corner,
                name_pattern: cutOpts.name_pattern,
                group_by_source: cutOpts.group_by_source,
                remove_silence: cutOpts.remove_silence,
                silence_noise_db: cutOpts.silence_noise_db,
                silence_min_duration: cutOpts.silence_min_duration,
                silence_margin_sec: cutOpts.silence_margin_sec
            }
        });
        const clipsDir = studioConfig.clips_dir || "Cortes";
        const savedTarget = data.clip_path || `${clipsDir}/${data.filename}`;
        const silenceInfo = describeSilenceTrim(data);
        const verif = describeCutVerification(data.verification).replace(/\n+/g, " ").trim();
        const details = [silenceInfo, verif].filter(Boolean).join(" — ");
        showToast(`Corte exportado: ${savedTarget}${details ? " — " + details : ""}`, { kind: "ok", persistent: true });
    } catch (e) {
        showToast("Erro ao gerar corte: " + formatApiError(e), { kind: "error" });
    } finally {
        const nextLabel = formatCutButtonLabel();
        btn.textContent = nextLabel;
        if (title) btn.setAttribute("aria-label", _highlightA11yLabel(nextLabel, title));
        btn.disabled = false;
    }
}


function describeSilenceTrim(data) {
    if (!data || !data.remove_silence) return "";
    if (data.silence_fallback) {
        return data.silence_notice || "Nenhuma pausa longa encontrada; exportado sem alterações.";
    }
    const removedSec = Number(data.silence_removed_sec || 0);
    const pauses = Number(data.silence_pauses_removed || 0);
    if (pauses > 0 && removedSec > 0) {
        const pausaLabel = pauses === 1 ? "pausa removida" : "pausas removidas";
        return `${pauses} ${pausaLabel} (${removedSec.toFixed(1).replace(".", ",")}s economizados)`;
    }
    return "";
}

// C4: texto da conferência automática do corte (verde, amarelo ou vermelho).
function describeCutVerification(v) {
    if (!v || !v.message) return "";
    const label = { ok: "Verificação: ", warn: "Atenção: ", bad: "Problema: " }[v.status] || "";
    return `\n\n${label}${v.message}`;
}

// C1: abre a pré-visualização a partir dos campos do corte manual.
function previewManualCut() {
    if (!activeVideoId) return;
    showInlineFeedback("manual-cut-feedback", "");
    const startInp = document.getElementById("manual-cut-start");
    const endInp = document.getElementById("manual-cut-end");
    const startSec = parseTimestampToSeconds((startInp?.value || "").trim());
    const endSec = parseTimestampToSeconds((endInp?.value || "").trim());
    if (Number.isNaN(startSec) || Number.isNaN(endSec) || endSec <= startSec) {
        showInlineFeedback("manual-cut-feedback", "Informe tempos válidos de Início e Fim (ex: 00:12:30 até 00:13:45) com Fim maior que Início.", "error");
        startInp?.focus();
        return;
    }
    const video = allVideos.find(v => v.id === activeVideoId);
    const cutOpts = getCutExportOptions();
    openClipPreview({
        videoId: activeVideoId,
        title: (document.getElementById("manual-cut-title")?.value || "").trim() || "Corte manual",
        startSec, endSec,
        totalDurationSec: (video && video.duration_sec) || 0,
        fps: video?.video_info?.fps || undefined,
        orientation: cutOpts.orientation,
        verticalLayout: cutOpts.vertical_layout,
        camCorner: cutOpts.cam_corner,
        onApply: (s, e) => {
            if (startInp) startInp.value = _formatHighlightRangeTime(s);
            if (endInp) endInp.value = _formatHighlightRangeTime(e);
        }
    });
}
