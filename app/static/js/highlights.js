const cutExportState = {
    orientation: "16_9",
    container: "mkv",
    vertical_layout: "center_crop",
    cam_corner: "top_left",
    savedKeepAllTracks: false,
    savedExactCut: false,
};

function getCutExportOptions() {
    const keepChk = document.getElementById("chk-keep-all-tracks");
    const exactChk = document.getElementById("chk-exact-cut");
    const isVertical = cutExportState.orientation === "9_16";
    const isMp4 = cutExportState.container === "mp4";
    return {
        orientation: cutExportState.orientation,
        container: cutExportState.container,
        vertical_layout: cutExportState.vertical_layout,
        cam_corner: cutExportState.cam_corner,
        keep_all_tracks: isMp4 ? false : Boolean(keepChk?.checked),
        exact_cut: isVertical ? true : Boolean(exactChk?.checked),
    };
}

function formatCutButtonLabel() {
    const orient = cutExportState.orientation === "9_16" ? "9:16" : "16:9";
    const fmt = cutExportState.container === "mp4" ? "MP4" : "MKV";
    return `Exportar corte ${orient} ${fmt}`;
}

function updateHighlightCutButtons() {
    const label = formatCutButtonLabel();
    document.querySelectorAll("#highlights-grid .btn-cut").forEach(btn => {
        if (!btn.disabled) {
            btn.textContent = label;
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

    const hint = document.getElementById("cut-options-hint");
    if (hint) {
        if (!isVertical && !isMp4) {
            hint.textContent = "Em 16:9 MKV sem corte exato, o vídeo é copiado sem perda de qualidade e pode começar 1 ou 2 segundos antes (no quadro-chave anterior).";
        } else if (!isVertical && isMp4) {
            hint.textContent = "Em 16:9 MP4 sem corte exato, o vídeo é remuxado sem recodificar (qualidade original), com áudio AAC estéreo e início rápido para web.";
        } else if (isVertical && isMp4) {
            hint.textContent = "Shorts, TikTok e Reels recebem MP4 1080x1920 em alta qualidade (CRF 16) com áudio YouTube Gold estéreo.";
        } else {
            hint.textContent = "Em 9:16 MKV, o vídeo sai em 1080x1920 (CRF 16) e você pode manter todas as faixas de áudio separadas para editar depois.";
        }
    }

    updateHighlightCutButtons();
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
        }
    });

    syncCutOptionsUI();
}

function renderHighlights(videoId, highlights, totalDurationSec = 0, videoFps = 0) {
    const grid = document.getElementById("highlights-grid");
    grid.replaceChildren();
    resetBatchCards();

    if (highlights.length === 0) {
        grid.innerHTML = `<p class="ui-empty-note">Nenhum melhor momento identificado nesta sessão.</p>`;
        return;
    }

    highlights.forEach(h => {
        const card = document.createElement("div");
        card.className = "highlight-card";

        let startSec = parseTimestampToSeconds(h.start);
        if (Number.isNaN(startSec)) startSec = parseTimestampToSeconds(h.start_time);
        if (Number.isNaN(startSec)) startSec = 0;

        let endSec = parseTimestampToSeconds(h.end);
        if (Number.isNaN(endSec)) endSec = parseTimestampToSeconds(h.end_time);
        if (Number.isNaN(endSec) || endSec <= startSec) endSec = startSec + 30;

        const clipTitle = h.title || "Corte";

        card.innerHTML = `
            <div>
                <div class="highlight-header">
                    <span class="hl-range-label"></span>
                    <span class="score-badge" title="${h.score_ai !== undefined ? `Nota final = IA (${escapeHtml(String(h.score_ai))}) combinada com risada e caos de vozes (${escapeHtml(String(h.score_hype))})` : "Nota da IA para o quanto o trecho é engraçado ou agitado"}">Nota ${escapeHtml(String(h.score ?? 85))}</span>
                </div>
                ${h.score_ai !== undefined ? `<div class="highlight-scores">IA ${escapeHtml(String(h.score_ai))} · Risada e caos ${escapeHtml(String(h.score_hype))}</div>` : ""}
                <div class="highlight-title">${escapeHtml(clipTitle)}</div>
                <div class="highlight-reason">${escapeHtml(h.reason || "")}</div>
                ${h.adjust_note ? `<div class="highlight-adjust ${h.needs_review ? "needs-review" : ""}">${h.needs_review ? "Revisar: " : "Ajustado à fala: "}${escapeHtml(h.adjust_note)}${h.suggestion ? " Abra a pré-visualização e use a sugestão." : ""}</div>` : ""}
            </div>
        `;

        const rangeEl = card.querySelector(".hl-range-label");
        const updateRangeLabel = () => {
            const durS = Math.max(1, Math.round(endSec - startSec));
            rangeEl.textContent = `${formatSecondsToHHMMSS(startSec)} até ${formatSecondsToHHMMSS(endSec)} (${durS}s)`;
        };
        updateRangeLabel();

        // Controles de ajuste fino (-5s / +5s no início e no fim)
        const tweakRow = document.createElement("div");
        tweakRow.className = "highlight-tweak-row";

        const mkBtn = (label, onClick) => {
            const b = document.createElement("button");
            b.type = "button";
            b.className = "btn-tweak";
            b.textContent = label;
            b.addEventListener("click", onClick);
            return b;
        };

        const startGrp = document.createElement("span");
        startGrp.className = "tweak-group";
        startGrp.append("Início:", mkBtn("-5s", () => {
            startSec = Math.max(0, startSec - 5);
            updateRangeLabel();
        }), mkBtn("+5s", () => {
            startSec = Math.min(endSec - 3, startSec + 5);
            updateRangeLabel();
        }));

        const endGrp = document.createElement("span");
        endGrp.className = "tweak-group";
        endGrp.append("Fim:", mkBtn("-5s", () => {
            endSec = Math.max(startSec + 3, endSec - 5);
            updateRangeLabel();
        }), mkBtn("+5s", () => {
            const cap = totalDurationSec > 0 ? totalDurationSec : (endSec + 60);
            endSec = Math.min(cap, endSec + 5);
            updateRangeLabel();
        }));

        tweakRow.appendChild(startGrp);
        tweakRow.appendChild(endGrp);
        tweakRow.appendChild(mkBtn("Pré-visualizar", () => {
            const cutOpts = getCutExportOptions();
            openClipPreview({
                videoId, title: clipTitle, startSec, endSec, totalDurationSec,
                fps: videoFps || undefined,
                suggestion: h.suggestion,
                orientation: cutOpts.orientation,
                verticalLayout: cutOpts.vertical_layout,
                camCorner: cutOpts.cam_corner,
                onApply: (s, e) => { startSec = s; endSec = e; updateRangeLabel(); }
            });
        }));
        card.appendChild(tweakRow);

        // Prévia de áudio antes de exportar o corte 4K
        const previewWrap = document.createElement("div");
        previewWrap.style.marginBottom = "8px";
        const btnPrev = document.createElement("button");
        btnPrev.type = "button";
        btnPrev.className = "btn-secondary btn-sm";
        btnPrev.style.width = "100%";
        btnPrev.style.marginBottom = "5px";
        btnPrev.textContent = "Ouvir prévia";

        const audioPrev = document.createElement("audio");
        audioPrev.controls = true;
        audioPrev.preload = "none";
        audioPrev.style.width = "100%";
        audioPrev.style.height = "30px";
        audioPrev.style.display = "none";

        btnPrev.addEventListener("click", async () => {
            const key = `${Math.round(startSec)}_${Math.round(endSec)}`;
            if (audioPrev.dataset.loadedKey === key) {
                audioPrev.currentTime = 0;
                audioPrev.play().catch(() => {});
                return;
            }
            const orig = btnPrev.textContent;
            btnPrev.disabled = true;
            btnPrev.textContent = "Carregando prévia...";
            try {
                const url = `/api/audio/preview/${videoId}?start=${startSec.toFixed(1)}&end=${endSec.toFixed(1)}&t=${Date.now()}`;
                const res = await fetch(url);
                if (!res.ok) {
                    const err = await res.json().catch(() => ({}));
                    throw new Error(err.detail || `HTTP ${res.status}`);
                }
                const blob = await res.blob();
                const objUrl = URL.createObjectURL(blob);
                activePreviewUrls.push(objUrl);
                audioPrev.src = objUrl;
                audioPrev.dataset.loadedKey = key;
                audioPrev.style.display = "block";
                btnPrev.textContent = "Ouvir de novo";
                await audioPrev.play().catch(() => {});
            } catch (e) {
                showToast("Não foi possível carregar prévia do momento: " + e.message, { kind: "error" });
                btnPrev.textContent = orig;
            } finally {
                btnPrev.disabled = false;
            }
        });
        previewWrap.appendChild(btnPrev);
        previewWrap.appendChild(audioPrev);
        card.appendChild(previewWrap);

        // C3: seleção para exportar em lote
        const batchLabel = document.createElement("label");
        batchLabel.className = "check-row";
        const batchChk = document.createElement("input");
        batchChk.type = "checkbox";
        const batchTxt = document.createElement("span");
        batchTxt.textContent = "Incluir no lote";
        batchLabel.append(batchChk, batchTxt);
        card.appendChild(batchLabel);
        registerBatchCard(batchChk, () => ({ startSec, endSec }), clipTitle);

        const btn = document.createElement("button");
        btn.className = "btn-cut";
        btn.textContent = formatCutButtonLabel();
        btn.addEventListener("click", () => cutHighlight(btn, videoId, startSec, endSec, clipTitle));
        card.appendChild(btn);

        grid.appendChild(card);
    });
}

async function exportManualCut() {
    if (!activeVideoId) return;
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
        const res = await fetch("/api/cut", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                video_id: activeVideoId,
                start_sec: startSec,
                end_sec: endSec,
                title: title,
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
        if (data.success) {
            const clipsDir = studioConfig.clips_dir || "Cortes";
            const savedTarget = data.clip_path || `${clipsDir}/${data.filename}`;
            const verif = describeCutVerification(data.verification).replace(/\n+/g, " ").trim();
            const fullMsg = `Corte exportado: ${savedTarget}${verif ? " — " + verif : ""}`;
            showInlineFeedback("manual-cut-feedback", fullMsg, "ok");
            showToast(fullMsg, { kind: "ok", persistent: true });
        } else {
            const errMsg = "Erro ao gerar corte manual: " + (data.detail || data.error || "Desconhecido");
            showInlineFeedback("manual-cut-feedback", errMsg, "error");
            showToast(errMsg, { kind: "error" });
        }
    } catch (e) {
        const errMsg = "Erro ao gerar corte manual: " + e;
        showInlineFeedback("manual-cut-feedback", errMsg, "error");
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
        btn.disabled = true;

        const cutOpts = getCutExportOptions();
        const res = await fetch("/api/cut", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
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
                cam_corner: cutOpts.cam_corner
            })
        });
        const data = await res.json().catch(() => ({}));
        if (data.success) {
            const clipsDir = studioConfig.clips_dir || "Cortes";
            const savedTarget = data.clip_path || `${clipsDir}/${data.filename}`;
            const verif = describeCutVerification(data.verification).replace(/\n+/g, " ").trim();
            showToast(`Corte exportado: ${savedTarget}${verif ? " — " + verif : ""}`, { kind: "ok", persistent: true });
        } else {
            showToast("Erro ao gerar corte: " + (data.detail || data.error || "Desconhecido"), { kind: "error" });
        }
    } catch (e) {
        showToast("Erro ao cortar: " + e, { kind: "error" });
    } finally {
        btn.textContent = formatCutButtonLabel();
        btn.disabled = false;
    }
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
            if (startInp) startInp.value = formatSecondsToHHMMSS(s);
            if (endInp) endInp.value = formatSecondsToHHMMSS(e);
        }
    });
}
