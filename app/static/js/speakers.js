let speakerCardEntries = [];
let speakerCardsVideoId = null;

function _formatSpeakerQuote(text) {
    const clean = String(text || "").trim();
    if (!clean) return "";
    return `“${clean.slice(0, 90)}${clean.length > 90 ? "..." : ""}”`;
}

function _buildSpeakerCandidates(tag, info, segments, isHost = false) {
    if (!isHost && info && Array.isArray(info.candidates) && info.candidates.length > 0) {
        const valid = info.candidates
            .filter(c => c && c.start !== undefined && c.start !== null && c.end !== undefined && c.end !== null)
            .slice(0, 5);
        if (valid.length > 0) return valid;
    }

    const out = [];
    if (!isHost && info && info.start !== undefined && info.start !== null) {
        out.push({
            start: Number(info.start),
            end: Number(info.end ?? info.start),
            text: String(info.text || ""),
        });
    }

    const segList = Array.isArray(segments) ? segments : [];
    const tagLow = String(tag || "").trim().toLowerCase();
    const matching = segList.filter(s => {
        if (!s) return false;
        const cTag = String(s.cluster_tag || "").trim().toLowerCase();
        const spk = String(s.speaker || "").trim().toLowerCase();
        return cTag === tagLow || spk === tagLow;
    });

    const scoreSeg = (s) => {
        const dur = Math.max(0, Number(s.end || 0) - Number(s.start || 0));
        const conf = Number(s.speaker_confidence ?? 0.5);
        const durScore = dur < 1.0 ? dur * 0.3 : (dur <= 7.5 ? Math.min(1.0, dur / 5.0) : Math.max(0.35, 1.0 - (dur - 7.5) * 0.06));
        const penalty = (s.multi_speaker || s.overlap) ? 1.0 : 0.0;
        return (conf * 1.4) + 0.6 + durScore - penalty;
    };

    const clean = matching.filter(s => !s.multi_speaker).sort((a, b) => scoreSeg(b) - scoreSeg(a));
    const noisy = matching.filter(s => s.multi_speaker).sort((a, b) => scoreSeg(b) - scoreSeg(a));
    const ranked = clean.concat(noisy);

    for (const seg of ranked) {
        if (out.length >= 5) break;
        const sStart = Number(seg.start || 0);
        const sEnd = Number(seg.end || 0);
        if (out.some(c => Math.abs(c.start - sStart) < 0.05 && Math.abs(c.end - sEnd) < 0.05)) continue;
        out.push({
            start: sStart,
            end: sEnd,
            text: String(seg.text || ""),
        });
    }
    return out;
}

function createVoicePreviewControl(videoId, tag, candidatesOrStart, quoteEl = null) {
    const candidates = Array.isArray(candidatesOrStart)
        ? candidatesOrStart.slice(0, 5)
        : (candidatesOrStart !== undefined && candidatesOrStart !== null
            ? [{ start: Number(candidatesOrStart), end: Number(candidatesOrStart), text: "" }]
            : []);

    const wrap = document.createElement("div");
    wrap.className = "voice-preview-wrap";

    const bar = document.createElement("div");
    bar.className = "voice-preview-bar";

    let clipIndex = 0;
    let previewRequestSeq = 0;
    const loadedBlobs = new Map();

    const getClipTsLabel = () => {
        const current = candidates[clipIndex];
        return (current && current.start !== undefined && current.start !== null)
            ? ` [${formatSecondsToHHMMSS(current.start)}]`
            : "";
    };

    const btnPlay = document.createElement("button");
    btnPlay.type = "button";
    btnPlay.className = "btn-secondary btn-sm voice-play-btn";

    const audioEl = document.createElement("audio");
    audioEl.controls = true;
    audioEl.preload = "none";
    audioEl.style.width = "100%";
    audioEl.style.height = "32px";
    audioEl.style.display = "none";

    const indicator = document.createElement("span");
    indicator.className = "voice-clip-indicator";

    const btnPrev = document.createElement("button");
    btnPrev.type = "button";
    btnPrev.className = "btn-secondary btn-sm voice-clip-btn";
    btnPrev.textContent = "‹";
    btnPrev.setAttribute("aria-label", "Trecho anterior");
    btnPrev.title = "Trecho anterior";

    const btnNext = document.createElement("button");
    btnNext.type = "button";
    btnNext.className = "btn-secondary btn-sm voice-clip-btn";
    btnNext.textContent = "›";
    btnNext.setAttribute("aria-label", "Próximo trecho");
    btnNext.title = "Próximo trecho";

    const syncClipUi = () => {
        const tsLabel = getClipTsLabel();
        const isLoaded = loadedBlobs.has(clipIndex);
        btnPlay.textContent = isLoaded ? `Ouvir de novo${tsLabel}` : `Ouvir trecho${tsLabel}`;
        if (candidates.length > 1) {
            indicator.textContent = `Trecho ${clipIndex + 1}/${candidates.length}`;
        }
        if (quoteEl && candidates[clipIndex] && candidates[clipIndex].text) {
            quoteEl.textContent = _formatSpeakerQuote(candidates[clipIndex].text);
        }
    };

    const isVideoStale = () => (
        typeof activeVideoId !== "undefined"
        && String(activeVideoId) !== String(videoId)
    );

    const loadAndPlayCurrentClip = async () => {
        const targetIndex = clipIndex;
        const reqSeq = ++previewRequestSeq;
        const cachedUrl = loadedBlobs.get(targetIndex);
        if (cachedUrl) {
            if (audioEl.src !== cachedUrl) {
                audioEl.src = cachedUrl;
            }
            audioEl.style.display = "block";
            audioEl.currentTime = 0;
            syncClipUi();
            await audioEl.play().catch(() => { /* falha ignorada */ });
            return;
        }
        btnPlay.disabled = true;
        btnPlay.textContent = "Carregando trecho...";
        try {
            const url = `/api/speakers/preview/${videoId}/${encodeURIComponent(tag)}?clip_index=${targetIndex}&t=${Date.now()}`;
            const res = await fetch(url);
            if (!res.ok) {
                throw await apiErrorFromResponse(res);
            }
            const blob = await res.blob();
            if (reqSeq !== previewRequestSeq || isVideoStale()) {
                return;
            }
            const objUrl = URL.createObjectURL(blob);
            activePreviewUrls.push(objUrl);
            loadedBlobs.set(targetIndex, objUrl);
            audioEl.src = objUrl;
            audioEl.dataset.loaded = "1";
            audioEl.style.display = "block";
            syncClipUi();
            await audioEl.play().catch(() => { /* falha ignorada */ });
        } catch (e) {
            if (reqSeq !== previewRequestSeq || isVideoStale()) return;
            showToast("Não foi possível carregar o áudio deste trecho: " + formatApiError(e), { kind: "error" });
            syncClipUi();
        } finally {
            if (reqSeq === previewRequestSeq) {
                btnPlay.disabled = false;
            }
        }
    };

    const switchClip = (delta) => {
        if (candidates.length <= 1) return;
        previewRequestSeq += 1;
        const wasVisible = audioEl.style.display === "block";
        audioEl.pause();
        clipIndex = (clipIndex + delta + candidates.length) % candidates.length;
        btnPlay.disabled = false;
        syncClipUi();
        if (loadedBlobs.has(clipIndex)) {
            audioEl.src = loadedBlobs.get(clipIndex);
            if (wasVisible) {
                audioEl.currentTime = 0;
                audioEl.play().catch(() => { /* falha ignorada */ });
            }
        } else if (wasVisible) {
            loadAndPlayCurrentClip();
        }
    };

    btnPlay.addEventListener("click", loadAndPlayCurrentClip);
    btnPrev.addEventListener("click", () => switchClip(-1));
    btnNext.addEventListener("click", () => switchClip(1));

    bar.appendChild(btnPlay);
    if (candidates.length > 1) {
        const nav = document.createElement("div");
        nav.className = "voice-clip-nav";
        nav.appendChild(btnPrev);
        nav.appendChild(indicator);
        nav.appendChild(btnNext);
        bar.appendChild(nav);
    }

    syncClipUi();
    wrap.appendChild(bar);
    wrap.appendChild(audioEl);
    return wrap;
}

function _getPendingBatchAssignments() {
    const out = [];
    for (const entry of speakerCardEntries) {
        const name = entry.input ? entry.input.value.trim() : "";
        if (!name) continue;
        const changed = !entry.isConfirmed || name.toLowerCase() !== entry.baselineName.toLowerCase();
        if (changed) {
            out.push({ speaker_tag: entry.tag, friend_name: name });
        }
    }
    return out;
}

function updateBatchConfirmButton() {
    const btn = document.getElementById("btn-confirm-all-speakers");
    if (!btn) return;
    const pending = _getPendingBatchAssignments();
    btn.hidden = pending.length === 0;
    btn.disabled = pending.length === 0;
    btn.textContent = `Confirmar todos (${pending.length})`;
}

function renderSpeakers(videoId, data, knownFriends = []) {
    const grid = document.getElementById("speakers-grid");
    grid.replaceChildren();
    speakerCardEntries = [];
    speakerCardsVideoId = videoId;

    const datalist = document.getElementById("known-friends-datalist");
    if (datalist) {
        datalist.replaceChildren();
        (knownFriends || []).forEach(name => {
            const opt = document.createElement("option");
            opt.value = name;
            datalist.appendChild(opt);
        });
    }

    const segments = Array.isArray(data.segments) ? data.segments : [];
    const hostName = studioConfig.host_name || "Host";
    const hostCard = document.createElement("div");
    hostCard.className = "speaker-card";
    hostCard.innerHTML = `
        <div class="speaker-header">
            <span class="speaker-tag">${escapeHtml(hostName)}</span>
            <span class="status-badge status-completed">Você (microfone)</span>
        </div>
        <p class="speaker-note">Reconhecido pela faixa do seu microfone no OBS. Salvar amostras ajuda quando a gravação tem uma faixa só.</p>
    `;
    const hostCandidates = _buildSpeakerCandidates(hostName, null, segments, true);
    hostCard.appendChild(createVoicePreviewControl(videoId, hostName, hostCandidates, null));
    const btnHost = document.createElement("button");
    btnHost.className = "btn-secondary";
    btnHost.style.width = "100%";
    btnHost.textContent = `Salvar amostras da voz de ${hostName}`;
    btnHost.addEventListener("click", () => harvestHostSamples(videoId, btnHost));
    hostCard.appendChild(btnHost);
    grid.appendChild(hostCard);

    const speakerSamples = data.speaker_samples || {};
    const speakerMapping = data.speaker_mapping || {};

    Object.keys(speakerSamples).forEach(tag => {
        const info = speakerSamples[tag] || {};
        const isKnown = Boolean(info.known);
        const confirmedManually = Boolean(info.confirmed_manually);
        const confirmedName = String(info.confirmed_name || "").trim();
        const rawDeduced = speakerMapping[tag];
        const deduced = typeof rawDeduced === "object" && rawDeduced !== null
            ? (rawDeduced.name || "")
            : String(rawDeduced || "");

        const suggestedName = confirmedName
            ? confirmedName
            : (isKnown
                ? tag
                : (deduced && !deduced.toLowerCase().startsWith("desconhecid")
                    ? deduced.split(/[(—:]/)[0].trim()
                    : ""));

        let badgeHtml = `<span class="speaker-suggestion">Ainda sem nome</span>`;
        if (confirmedManually && confirmedName) {
            badgeHtml = `<span class="status-badge status-completed">Confirmado: ${escapeHtml(confirmedName)}</span>`;
        } else if (isKnown) {
            badgeHtml = `<span class="status-badge status-completed">Reconhecido (confiança ${Math.round((info.avg_confidence || 0.7) * 100)}%)</span>`;
        } else if (deduced) {
            badgeHtml = `<span class="speaker-suggestion">A IA acha que é: ${escapeHtml(deduced)}</span>`;
        }

        const segInfo = info.segment_count ? ` (${info.segment_count} falas)` : "";
        const displayTag = (confirmedManually && confirmedName && confirmedName.toLowerCase() !== tag.toLowerCase())
            ? `${confirmedName} ← ${tag}`
            : tag;

        const readableTag = displayTag.replace(/^Voz_(\d+)/, "Voz $1");
        const card = document.createElement("div");
        card.className = "speaker-card";
        card.innerHTML = `
            <div class="speaker-header">
                <span class="speaker-tag">${escapeHtml(readableTag)}<span class="speaker-count">${escapeHtml(segInfo)}</span></span>
                ${badgeHtml}
            </div>
            <p class="speaker-quote">${escapeHtml(_formatSpeakerQuote(info.text || ""))}</p>
        `;

        const quoteEl = card.querySelector(".speaker-quote");
        const candidates = _buildSpeakerCandidates(tag, info, segments, false);
        card.appendChild(createVoicePreviewControl(videoId, tag, candidates, quoteEl));

        const input = document.createElement("input");
        input.type = "text";
        input.setAttribute("list", "known-friends-datalist");
        input.placeholder = "Escolha ou digite o nome exato do amigo...";
        input.value = suggestedName;
        input.addEventListener("input", updateBatchConfirmButton);

        speakerCardEntries.push({
            tag,
            input,
            baselineName: confirmedName || (isKnown ? tag : ""),
            isConfirmed: Boolean(confirmedManually || isKnown),
        });

        const nameField = createLabeledField({
            idPrefix: "speaker-name",
            label: `Nome do amigo (${readableTag})`,
            control: input,
            wrapperClass: "speaker-name-field",
        });

        const btn = document.createElement("button");
        btn.className = "btn-secondary";
        btn.style.width = "100%";
        btn.textContent = isKnown
            ? "Salvar mais amostras desta voz"
            : "Confirmar nome";
        btn.addEventListener("click", () => confirmSpeakerName(videoId, tag, input, btn));

        card.appendChild(nameField.wrapper);
        card.appendChild(btn);
        grid.appendChild(card);
    });

    updateBatchConfirmButton();
}

async function undoSpeakerConfirmation(videoId, receiptId, toastEl = null) {
    try {
        if (toastEl && typeof dismissToast === "function") {
            dismissToast(toastEl);
        }
        const d = await apiJson("/api/speakers/undo", "POST", { video_id: videoId, receipt_id: receiptId || null });
        if (!d.success) {
            throw new Error(d.detail || "Não foi possível concluir a ação.");
        }
        const removedTotal = Array.isArray(d.removed_files)
            ? d.removed_files.reduce((acc, item) => acc + ((item.filenames && item.filenames.length) || 0), 0)
            : 0;
        showToast(
            `Confirmação desfeita: ${d.restored_segments || 0} fala(s) restaurada(s) e ${removedTotal} amostra(s) removida(s).`,
            { kind: "ok" }
        );
        fetchVideoDetails(videoId, true);
    } catch (e) {
        showToast("Erro ao desfazer confirmação: " + (e.message || e), { kind: "error" });
    }
}

async function confirmAllSpeakers() {
    const videoId = speakerCardsVideoId || (typeof activeVideoId !== "undefined" ? activeVideoId : null);
    if (!videoId) return;
    const assignments = _getPendingBatchAssignments();
    if (!assignments.length) return;

    const btn = document.getElementById("btn-confirm-all-speakers");
    const origText = btn ? btn.textContent : "";
    try {
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Confirmando todos...";
        }
        const d = await apiJson("/api/speakers/confirm-batch", "POST", { video_id: videoId, assignments });
        if (!d.success) {
            throw new Error(d.detail || "Não foi possível concluir a ação.");
        }
        const confirmedCount = Array.isArray(d.confirmed) ? d.confirmed.length : assignments.length;
        const toastOpts = { kind: "ok", durationMs: 12000 };
        if (d.receipt_id) {
            toastOpts.actionLabel = "Desfazer";
            toastOpts.onAction = (toastEl) => undoSpeakerConfirmation(videoId, d.receipt_id, toastEl);
        }
        showToast(
            `${confirmedCount} voz(es) confirmada(s) em lote (${d.total_updated_segments || 0} falas atualizadas, ${d.total_samples_saved || 0} amostra(s) salvas).`,
            toastOpts
        );
        fetchVideoDetails(videoId, true);
    } catch (e) {
        showToast("Erro ao confirmar vozes em lote: " + (e.message || e), { kind: "error" });
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = origText;
            updateBatchConfirmButton();
        }
    }
}

async function harvestHostSamples(videoId, btnEl) {
    const hostName = studioConfig.host_name || "Host";
    try {
        if (btnEl) {
            btnEl.disabled = true;
            btnEl.textContent = `Salvando amostras de ${hostName}...`;
        }
        const d = await apiJson(`/api/speakers/harvest-host/${videoId}`, { method: "POST" });
        const countSaved = (d.harvest && d.harvest.samples_saved) ? d.harvest.samples_saved.length : 0;
        showToast(`${countSaved} amostra(s) da voz de ${hostName} salvas.`, { kind: "ok" });
    } catch (e) {
        showToast(`Erro ao salvar amostras de ${hostName}: ` + formatApiError(e), { kind: "error" });
    } finally {
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = `Salvar amostras da voz de ${hostName}`;
        }
    }
}

async function embedChaptersIntoMkv() {
    if (!activeVideoId) return;
    const modeSelect = document.getElementById("select-embed-mode");
    const mode = modeSelect ? modeSelect.value : "both";
    const modeLabel = modeSelect ? modeSelect.options[modeSelect.selectedIndex].text : mode;

    if (!(await confirmDialog({
        title: "Gravar capítulos no arquivo do vídeo",
        message: `Deseja gravar "${modeLabel}" como capítulos diretamente dentro do arquivo do vídeo (sem mexer na qualidade da imagem ou do áudio)?\n\nObs.: Capítulos gravados no arquivo funcionam em players locais (VLC, MPV, PotPlayer). No YouTube, os capítulos são lidos da descrição que você copia na aba Publicar.`,
        confirmLabel: "Gravar capítulos",
    }))) {
        return;
    }

    const btn = document.getElementById("btn-embed-chapters");
    const origText = btn ? btn.textContent : "";
    try {
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Gravando capítulos...";
        }
        const d = await apiJson(`/api/embed-chapters/${activeVideoId}`, {
            method: "POST",
            body: { mode: mode }
        });
        showToast(`${d.chapters_count} capítulo(s) gravados em ${d.filename} (${d.method}).`, { kind: "ok", persistent: true });
    } catch (e) {
        showToast("Erro ao embutir capítulos: " + formatApiError(e), { kind: "error" });
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = origText;
        }
    }
}

async function confirmSpeakerName(videoId, tag, inputEl, btnEl) {
    const name = inputEl ? inputEl.value.trim() : "";
    const card = (inputEl || btnEl)?.closest(".speaker-card");
    let fb = card ? card.querySelector(".speaker-feedback") : null;
    if (!fb && card) {
        fb = document.createElement("p");
        fb.className = "inline-feedback speaker-feedback";
        fb.setAttribute("role", "status");
        fb.hidden = true;
        card.appendChild(fb);
    }
    if (fb) showInlineFeedback(fb, "");
    if (!name) {
        if (fb) showInlineFeedback(fb, "Digite o nome do amigo antes de confirmar!", "error");
        inputEl?.focus();
        return;
    }

    const origLabel = btnEl ? btnEl.textContent : "";
    try {
        if (btnEl) {
            btnEl.disabled = true;
            btnEl.textContent = "Salvando...";
        }
        const d = await apiJson("/api/speakers/confirm", {
            method: "POST",
            body: {
                video_id: videoId,
                speaker_tag: tag,
                friend_name: name
            }
        });
        if (d.harvest_ok === false) {
            const errInfo = d.harvest_error || {};
            const guidance = [errInfo.what, errInfo.todo].filter(Boolean).join(" ")
                || "Confira se a gravação ainda está na pasta e tente novamente ou use “Recalcular banco de vozes”.";
            showToast(
                `Rótulos salvos (${d.updated_segments || 0} falas como ${d.friend_name || name}), mas não foi possível salvar as amostras de voz. ${guidance}`,
                { kind: "warn", persistent: true }
            );
        } else {
            const countSaved = (d.harvest && d.harvest.samples_saved) ? d.harvest.samples_saved.length : 0;
            const toastOpts = { kind: "ok", durationMs: 12000 };
            if (d.receipt_id) {
                toastOpts.actionLabel = "Desfazer";
                toastOpts.onAction = (toastEl) => undoSpeakerConfirmation(videoId, d.receipt_id, toastEl);
            }
            showToast(
                `Pronto: ${d.updated_segments || 0} falas agora aparecem como ${d.friend_name || name} na legenda, e ${countSaved} amostra(s) salvas.`,
                toastOpts
            );
        }
        fetchVideoDetails(videoId, true);
    } catch (e) {
        showToast("Erro ao confirmar voz: " + formatApiError(e), { kind: "error" });
    } finally {
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = origLabel;
        }
    }
}


async function rebuildVoiceBank() {
    if (!(await confirmDialog({
        title: "Recalcular banco de vozes",
        message: "Recalcular o perfil de voz de todos os amigos usando as amostras de áudio já salvas?\n\nTrechos muito curtos, com falas misturadas ou fora do padrão de voz serão ignorados automaticamente.",
        confirmLabel: "Recalcular",
    }))) {
        return;
    }

    const buttons = [
        document.getElementById("btn-rebuild-voice-bank"),
        document.getElementById("btn-rebuild-voice-bank-sidebar")
    ].filter(Boolean);
    const origLabels = buttons.map(b => b.textContent);

    try {
        buttons.forEach(b => {
            b.disabled = true;
            b.textContent = "Recalculando banco...";
        });
        const d = await apiJson("/api/speakers/rebuild-bank", {
            method: "POST",
            body: {}
        });
        const info = d.rebuild || {};
        const details = Array.isArray(info.details) ? info.details : [];
        const totalUsed = details.reduce((acc, item) => acc + (Number(item.wav_used) || 0), 0);
        const totalWav = details.reduce((acc, item) => acc + (Number(item.wav_total) || 0), 0);
        const lines = details.map(item =>
            `${item.friend}: ${item.wav_used}/${item.wav_total} amostra(s) válida(s) (${item.prototypes_saved} referência(s) de voz)`
        );
        const skipped = (info.skipped_friends || []).length;
        const skippedMsg = skipped > 0 ? `Ignorados (sem amostras válidas): ${skipped}` : "";
        await showSummaryDialog({
            title: "Banco de vozes recalculado",
            summary: `${details.length} perfil(is) atualizado(s) (${totalUsed}/${totalWav} amostra(s) válida(s)).`,
            items: lines,
            footerNote: skippedMsg,
        });
        if (typeof activeVideoId !== "undefined" && activeVideoId) {
            fetchVideoDetails(activeVideoId, true);
        }
    } catch (e) {
        showToast("Erro ao recalcular banco de vozes: " + formatApiError(e), { kind: "error" });
    } finally {
        buttons.forEach((b, i) => {
            b.disabled = false;
            b.textContent = origLabels[i];
        });
    }
}


let voiceCleanupPlan = null;
let voiceCleanupSelectedFriend = null;
let voiceBankSampleAudio = null;
let voiceBankPlayingBtn = null;
let voiceBankPlayingKey = "";
let voiceBankRequestSeq = 0;
let voiceBankLoadingBtn = null;

function _formatCleanupSize(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    if (n >= 1024) return `${Math.round(n / 1024)} KB`;
    return `${n} B`;
}

function stopVoiceBankSamplePlayback() {
    voiceBankRequestSeq += 1;
    if (voiceBankSampleAudio) {
        try {
            voiceBankSampleAudio.pause();
            voiceBankSampleAudio.src = "";
        } catch (_) { /* falha ignorada */ }
    }
    if (voiceBankLoadingBtn) {
        voiceBankLoadingBtn.disabled = false;
        voiceBankLoadingBtn.textContent = "Ouvir";
        voiceBankLoadingBtn.classList.remove("is-playing");
        voiceBankLoadingBtn = null;
    }
    if (voiceBankPlayingBtn) {
        voiceBankPlayingBtn.disabled = false;
        voiceBankPlayingBtn.textContent = "Ouvir";
        voiceBankPlayingBtn.classList.remove("is-playing");
        voiceBankPlayingBtn = null;
    }
    voiceBankPlayingKey = "";
}

async function playVoiceBankSample(friendName, filename, btnEl) {
    const key = `${friendName}::${filename}`;
    if (voiceBankPlayingKey === key && voiceBankSampleAudio && !voiceBankSampleAudio.paused) {
        stopVoiceBankSamplePlayback();
        return;
    }
    stopVoiceBankSamplePlayback();
    const reqSeq = ++voiceBankRequestSeq;

    const origText = btnEl ? btnEl.textContent : "Ouvir";
    try {
        if (btnEl) {
            voiceBankLoadingBtn = btnEl;
            btnEl.disabled = true;
            btnEl.textContent = "Carregando...";
        }
        const url = `/api/speakers/bank/${encodeURIComponent(friendName)}/sample/${encodeURIComponent(filename)}?t=${Date.now()}`;
        const res = await fetch(url);
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw new Error(err.detail || formatHttpStatus(res.status));
        }
        const blob = await res.blob();
        if (reqSeq !== voiceBankRequestSeq) {
            return;
        }
        const objUrl = URL.createObjectURL(blob);
        activePreviewUrls.push(objUrl);

        if (!voiceBankSampleAudio) {
            voiceBankSampleAudio = new Audio();
        }
        if (voiceBankLoadingBtn === btnEl) {
            voiceBankLoadingBtn = null;
        }
        voiceBankSampleAudio.src = objUrl;
        voiceBankPlayingKey = key;
        voiceBankPlayingBtn = btnEl || null;
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = "Parar";
            btnEl.classList.add("is-playing");
        }
        voiceBankSampleAudio.onended = () => {
            if (voiceBankPlayingKey === key) stopVoiceBankSamplePlayback();
        };
        await voiceBankSampleAudio.play().catch(() => { /* falha ignorada */ });
    } catch (e) {
        if (reqSeq !== voiceBankRequestSeq) {
            return;
        }
        stopVoiceBankSamplePlayback();
        if (btnEl) {
            btnEl.disabled = false;
            btnEl.textContent = origText;
        }
        showInlineFeedback("voice-cleanup-feedback", "Não foi possível reproduzir a amostra: " + (e.message || e), "error");
    }
}

async function openVoiceCleanupModal() {
    const modal = document.getElementById("voice-cleanup-modal");
    if (!modal) return;
    stopVoiceBankSamplePlayback();
    if (typeof showInlineFeedback === "function") showInlineFeedback("voice-cleanup-feedback", "");
    openDialogModal(modal);
    await refreshVoiceCleanupPreview();
}

function closeVoiceCleanupModal() {
    stopVoiceBankSamplePlayback();
    const modal = document.getElementById("voice-cleanup-modal");
    if (modal) closeDialog(modal);
}

async function refreshVoiceCleanupPreview(preferredFriend = null) {
    const listPane = document.getElementById("voice-cleanup-friends-pane");
    const detailTitle = document.getElementById("voice-cleanup-selected-title");
    if (listPane) listPane.innerHTML = '<div class="cleanup-empty-msg">Analisando amostras de voz salvas...</div>';
    if (detailTitle) detailTitle.textContent = "Carregando...";

    try {
        const data = await apiJson(`/api/speakers/cleanup-preview?t=${Date.now()}`, { cache: "no-store" });
        voiceCleanupPlan = data;
        const friends = Array.isArray(data.friends) ? data.friends : [];
        const target = preferredFriend || voiceCleanupSelectedFriend;
        if (target && friends.some(f => f.friend === target)) {
            voiceCleanupSelectedFriend = target;
        } else {
            voiceCleanupSelectedFriend = friends.length ? friends[0].friend : null;
        }
        renderVoiceCleanupModal();
    } catch (e) {
        if (listPane) listPane.innerHTML = `<div class="cleanup-empty-msg">Erro ao listar pastas: ${escapeHtml(formatApiError(e))}</div>`;
    }
}

function _createVoiceBankSampleRow(friendName, file, { listType, defaultChecked, onChange }) {
    const row = document.createElement("div");
    row.className = "cleanup-file-item";

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = Boolean(defaultChecked);
    cb.value = file.filename;
    cb.dataset.listType = listType;
    cb.setAttribute("aria-label", `Selecionar ${file.filename}`);
    cb.addEventListener("change", onChange);

    const playBtn = document.createElement("button");
    playBtn.type = "button";
    playBtn.className = "btn-secondary btn-sm cleanup-play-btn";
    playBtn.textContent = "Ouvir";
    playBtn.setAttribute("aria-label", `Ouvir ${file.filename}`);
    playBtn.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        playVoiceBankSample(friendName, file.filename, playBtn);
    });

    const info = document.createElement("div");
    info.className = "cleanup-file-info";
    info.innerHTML = `
        <div class="cleanup-file-name">${escapeHtml(file.filename)}</div>
        <div class="cleanup-file-sub">${Number(file.duration_sec) || 0}s · ${_formatCleanupSize(file.size_bytes)} · ${escapeHtml(file.reason)}</div>
    `;

    row.appendChild(cb);
    row.appendChild(playBtn);
    row.appendChild(info);
    return row;
}

function renderVoiceCleanupModal() {
    stopVoiceBankSamplePlayback();
    const listPane = document.getElementById("voice-cleanup-friends-pane");
    const summaryEl = document.getElementById("voice-cleanup-summary-meta");
    const titleEl = document.getElementById("voice-cleanup-selected-title");
    const deleteListEl = document.getElementById("voice-cleanup-delete-list");
    const keepListEl = document.getElementById("voice-cleanup-keep-list");
    const deleteHeadEl = document.getElementById("voice-cleanup-delete-head");
    const keepHeadEl = document.getElementById("voice-cleanup-keep-head");
    const btnExec = document.getElementById("btn-execute-voice-cleanup");
    const btnToggleAll = document.getElementById("btn-cleanup-toggle-all");
    const btnRename = document.getElementById("btn-rename-voice-profile");
    const btnMerge = document.getElementById("btn-merge-voice-profile");
    const btnDeleteProfile = document.getElementById("btn-delete-voice-profile");
    if (!listPane || !voiceCleanupPlan) return;

    const friends = Array.isArray(voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];
    listPane.replaceChildren();

    if (!friends.length) {
        listPane.innerHTML = '<div class="cleanup-empty-msg">Nenhuma amostra de voz encontrada.</div>';
        if (titleEl) titleEl.textContent = "Nenhuma voz disponível";
        if (summaryEl) summaryEl.replaceChildren();
        if (deleteListEl) deleteListEl.replaceChildren();
        if (keepListEl) keepListEl.replaceChildren();
        if (btnExec) btnExec.disabled = true;
        if (btnRename) btnRename.disabled = true;
        if (btnMerge) btnMerge.disabled = true;
        if (btnDeleteProfile) btnDeleteProfile.disabled = true;
        return;
    }

    friends.forEach(item => {
        const btn = document.createElement("button");
        btn.type = "button";
        const isActive = item.friend === voiceCleanupSelectedFriend;
        btn.className = "history-item" + (isActive ? " active" : "");
        if (isActive) btn.setAttribute("aria-current", "true");
        const badgeCls = item.delete_count > 0 ? "status-pending" : "status-completed";
        const badgeTxt = item.delete_count > 0
            ? `${item.delete_count} p/ limpar (${_formatCleanupSize(item.delete_bytes)})`
            : "Limpo";
        btn.innerHTML = `
            <span class="history-item-top">
                <span class="history-item-file">${escapeHtml(item.friend)}</span>
                <span class="status-badge ${badgeCls}">${escapeHtml(badgeTxt)}</span>
            </span>
            <span class="history-item-sub">${Number(item.total_wavs) || 0} amostra(s) (${_formatCleanupSize(item.total_bytes)}) · mantém ${Number(item.keep_count) || 0}</span>
        `;
        btn.addEventListener("click", () => {
            voiceCleanupSelectedFriend = item.friend;
            renderVoiceCleanupModal();
        });
        listPane.appendChild(btn);
    });

    const current = friends.find(f => f.friend === voiceCleanupSelectedFriend) || friends[0];
    voiceCleanupSelectedFriend = current.friend;
    if (titleEl) titleEl.textContent = `Amostras de ${current.friend}`;
    if (btnRename) btnRename.disabled = false;
    if (btnMerge) btnMerge.disabled = friends.length < 2;
    if (btnDeleteProfile) btnDeleteProfile.disabled = false;

    if (summaryEl) {
        const embState = current.has_embedding ? "perfil principal salvo" : "sem perfil principal";
        const bankState = current.has_prototypes_bank ? "referências extras salvas" : "sem referências extras";
        summaryEl.innerHTML =
            `<strong>Total:</strong> ${Number(current.total_wavs) || 0} amostra(s) (${_formatCleanupSize(current.total_bytes)}) · ` +
            `<strong>Permanecem:</strong> ${Number(current.keep_count) || 0} (${_formatCleanupSize(current.keep_bytes)}) · ` +
            `<strong>Elegíveis para exclusão:</strong> ${Number(current.delete_count) || 0} (${_formatCleanupSize(current.delete_bytes)})` +
            `<br>Reconhecimento preservado: ${escapeHtml(embState)} · ${escapeHtml(bankState)}`;
    }

    const updateExecuteLabel = () => {
        if (!btnExec) return;
        const delChecked = deleteListEl ? deleteListEl.querySelectorAll('input[type="checkbox"]:checked').length : 0;
        const keepChecked = keepListEl ? keepListEl.querySelectorAll('input[type="checkbox"]:checked').length : 0;
        const totalChecked = delChecked + keepChecked;
        btnExec.disabled = totalChecked === 0;
        btnExec.textContent = totalChecked > 0
            ? `Excluir selecionados (${totalChecked})`
            : `Excluir selecionados`;
    };

    if (deleteHeadEl) deleteHeadEl.textContent = `Excedentes ou inválidos (${Number(current.delete_count) || 0})`;
    if (keepHeadEl) keepHeadEl.textContent = `Amostras mantidas (${Number(current.keep_count) || 0})`;

    if (deleteListEl) {
        deleteListEl.replaceChildren();
        if (!current.delete.length) {
            deleteListEl.innerHTML = `<div class="cleanup-empty-msg">Nenhuma amostra excedente ou inválida para este amigo (limite: ${Number(voiceCleanupPlan.keep_max) || 0}).</div>`;
        } else {
            current.delete.forEach(file => {
                deleteListEl.appendChild(_createVoiceBankSampleRow(current.friend, file, {
                    listType: "delete",
                    defaultChecked: true,
                    onChange: updateExecuteLabel,
                }));
            });
        }
    }

    if (btnToggleAll) {
        btnToggleAll.disabled = !current.delete.length;
        btnToggleAll.onclick = () => {
            if (!deleteListEl) return;
            const cbs = Array.from(deleteListEl.querySelectorAll('input[type="checkbox"]'));
            const anyUnchecked = cbs.some(c => !c.checked);
            cbs.forEach(c => { c.checked = anyUnchecked; });
            updateExecuteLabel();
        };
    }

    if (keepListEl) {
        keepListEl.replaceChildren();
        if (!current.keep.length) {
            keepListEl.innerHTML = '<div class="cleanup-empty-msg">Nenhuma amostra válida mantida para este amigo.</div>';
        } else {
            current.keep.forEach(file => {
                keepListEl.appendChild(_createVoiceBankSampleRow(current.friend, file, {
                    listType: "keep",
                    defaultChecked: false,
                    onChange: updateExecuteLabel,
                }));
            });
        }
    }

    updateExecuteLabel();
}

function _applyVoiceCleanupPlanUpdate(planUpdate) {
    if (!voiceCleanupPlan || !planUpdate || typeof planUpdate !== "object") {
        return false;
    }
    const removedSet = new Set(
        Array.isArray(planUpdate.removed_friends) ? planUpdate.removed_friends : []
    );
    const updatedList = Array.isArray(planUpdate.updated_friends) ? planUpdate.updated_friends : [];
    const currentFriends = Array.isArray(voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];

    const byFriend = new Map();
    for (const item of currentFriends) {
        if (!item?.friend || removedSet.has(item.friend)) continue;
        byFriend.set(item.friend, item);
    }
    for (const item of updatedList) {
        if (!item?.friend) continue;
        byFriend.set(item.friend, item);
    }

    const nextFriends = Array.from(byFriend.values());
    nextFriends.sort((a, b) => {
        const delDiff = (Number(b.delete_bytes) || 0) - (Number(a.delete_bytes) || 0);
        if (delDiff !== 0) return delDiff;
        const totalDiff = (Number(b.total_bytes) || 0) - (Number(a.total_bytes) || 0);
        if (totalDiff !== 0) return totalDiff;
        const nameA = String(a.friend || "").toLowerCase();
        const nameB = String(b.friend || "").toLowerCase();
        return nameA < nameB ? -1 : (nameA > nameB ? 1 : 0);
    });

    let totalDeleteCount = 0;
    let totalDeleteBytes = 0;
    for (const item of nextFriends) {
        totalDeleteCount += Number(item.delete_count) || 0;
        totalDeleteBytes += Number(item.delete_bytes) || 0;
    }

    voiceCleanupPlan = {
        ...voiceCleanupPlan,
        friends: nextFriends,
        total_delete_count: totalDeleteCount,
        total_delete_bytes: totalDeleteBytes,
    };
    return true;
}

async function executeFriendVoiceCleanup() {
    const deleteListEl = document.getElementById("voice-cleanup-delete-list");
    const keepListEl = document.getElementById("voice-cleanup-keep-list");
    const btnExec = document.getElementById("btn-execute-voice-cleanup");
    if (!voiceCleanupSelectedFriend) return;

    const delFiles = deleteListEl
        ? Array.from(deleteListEl.querySelectorAll('input[type="checkbox"]:checked')).map(cb => cb.value)
        : [];
    const keepFiles = keepListEl
        ? Array.from(keepListEl.querySelectorAll('input[type="checkbox"]:checked')).map(cb => cb.value)
        : [];
    const selectedFiles = delFiles.concat(keepFiles);
    if (!selectedFiles.length) return;

    const friend = voiceCleanupSelectedFriend;
    const includesKept = keepFiles.length > 0;
    const msg = includesKept
        ? `Excluir definitivamente ${selectedFiles.length} amostra(s) de áudio de "${friend}" (incluindo ${keepFiles.length} amostra(s) mantida(s))?\n\nO reconhecimento de voz de "${friend}" será recalculado automaticamente.`
        : `Excluir definitivamente ${selectedFiles.length} amostra(s) de áudio de "${friend}"?\n\nO perfil de voz já aprendido e as amostras mantidas NÃO serão apagados.`;

    if (!(await confirmDialog({
        title: "Excluir amostras de voz",
        message: msg,
        confirmLabel: "Excluir amostras",
    }))) {
        return;
    }

    try {
        stopVoiceBankSamplePlayback();
        if (btnExec) {
            btnExec.disabled = true;
            btnExec.textContent = includesKept ? "Excluindo e recalculando..." : "Excluindo...";
        }
        const endpoint = includesKept ? "/api/speakers/bank/delete-samples" : "/api/speakers/cleanup";
        const data = await apiJson(endpoint, {
            method: "POST",
            body: { friend_name: friend, filenames: selectedFiles },
        });
        const summaryObj = includesKept ? (data.deleted || {}) : (data.cleanup || {});
        const suffix = includesKept ? " Perfis de voz atualizados." : "";
        showInlineFeedback(
            "voice-cleanup-feedback",
            `${summaryObj.deleted_count || 0} arquivo(s) removido(s) de "${summaryObj.friend || friend}" (${_formatCleanupSize(summaryObj.deleted_bytes || 0)} liberados).${suffix}`,
            "ok"
        );
        if (data.plan) {
            voiceCleanupPlan = data.plan;
            renderVoiceCleanupModal();
        } else if (data.plan_update && _applyVoiceCleanupPlanUpdate(data.plan_update)) {
            renderVoiceCleanupModal();
        } else {
            await refreshVoiceCleanupPreview(friend);
        }
    } catch (e) {
        showInlineFeedback("voice-cleanup-feedback", "Erro ao excluir amostras de voz: " + formatApiError(e), "error");
        renderVoiceCleanupModal();
    }
}

const _VOICE_PROFILE_BUTTONS = [
    "#btn-rename-voice-profile",
    "#btn-merge-voice-profile",
    "#btn-delete-voice-profile",
];

async function renameSelectedVoiceProfile() {
    if (!voiceCleanupSelectedFriend) return;
    const oldName = voiceCleanupSelectedFriend;
    const newName = await promptDialog({
        title: "Renomear perfil de voz",
        message: `Renomear o perfil "${oldName}" para:`,
        label: "Novo nome do perfil",
        defaultValue: oldName,
        placeholder: "Digite o novo nome...",
        confirmLabel: "Renomear",
    });
    if (!newName || newName === oldName) return;

    let didRenderModal = false;
    await withButtonBusy("#btn-rename-voice-profile", async () => {
        try {
            stopVoiceBankSamplePlayback();
            const data = await apiJson("/api/speakers/profiles/rename", "POST", { old_name: oldName, new_name: newName });
            if (!data.success) {
                throw new Error(data.detail || "Não foi possível concluir a ação.");
            }
            const finalName = (data.profile && data.profile.new_name) || newName;
            voiceCleanupSelectedFriend = finalName;
            showInlineFeedback("voice-cleanup-feedback", `Perfil "${oldName}" renomeado para "${finalName}".`, "ok");
            if (data.plan) {
                voiceCleanupPlan = data.plan;
                renderVoiceCleanupModal();
            } else if (data.plan_update && _applyVoiceCleanupPlanUpdate(data.plan_update)) {
                renderVoiceCleanupModal();
            } else {
                await refreshVoiceCleanupPreview(finalName);
            }
            didRenderModal = true;
            if (typeof activeVideoId !== "undefined" && activeVideoId) {
                fetchVideoDetails(activeVideoId, true);
            }
        } catch (e) {
            showInlineFeedback("voice-cleanup-feedback", "Erro ao renomear perfil: " + (e.message || e), "error");
        }
    }, {
        label: "Renomeando...",
        relatedButtons: _VOICE_PROFILE_BUTTONS,
        shouldRestoreDisabled: () => !didRenderModal,
    });
}

async function mergeSelectedVoiceProfile() {
    if (!voiceCleanupSelectedFriend || !voiceCleanupPlan) return;
    const sourceName = voiceCleanupSelectedFriend;
    const friends = Array.isArray(voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];
    const sourceInfo = friends.find(f => f.friend === sourceName);
    const others = friends.filter(f => f.friend !== sourceName);
    if (!others.length) {
        showInlineFeedback("voice-cleanup-feedback", "É necessário ter ao menos dois perfis para mesclar.", "error");
        return;
    }

    const targetName = await selectDialog({
        title: "Mesclar perfil de voz",
        message: `Mover todas as amostras de áudio de "${sourceName}" (${sourceInfo ? sourceInfo.total_wavs : 0} amostra(s)) para outro perfil:`,
        label: "Perfil de destino",
        options: others.map(f => ({ value: f.friend, label: `${f.friend} (${f.total_wavs} amostra(s))` })),
        confirmLabel: "Continuar",
    });
    if (!targetName) return;

    const targetInfo = others.find(f => f.friend === targetName);
    const confirmed = await confirmDialog({
        title: "Confirmar mesclagem de perfis",
        message: `Mesclar o perfil "${sourceName}" (${sourceInfo ? sourceInfo.total_wavs : 0} amostra(s)) em "${targetName}" (${targetInfo ? targetInfo.total_wavs : 0} amostra(s))?\n\nO perfil "${sourceName}" será removido e o reconhecimento de "${targetName}" será recalculado automaticamente.`,
        confirmLabel: "Mesclar perfis",
        danger: true,
    });
    if (!confirmed) return;

    let didRenderModal = false;
    await withButtonBusy("#btn-merge-voice-profile", async () => {
        try {
            stopVoiceBankSamplePlayback();
            const data = await apiJson("/api/speakers/profiles/merge", "POST", { source_name: sourceName, target_name: targetName });
            if (!data.success) {
                throw new Error(data.detail || "Não foi possível concluir a ação.");
            }
            const m = data.merge || {};
            voiceCleanupSelectedFriend = m.target_name || targetName;
            showInlineFeedback(
                "voice-cleanup-feedback",
                `Perfil "${sourceName}" mesclado em "${voiceCleanupSelectedFriend}" (${m.moved_count || 0} amostra(s) movida(s), reconhecimento recalculado).`,
                "ok"
            );
            if (data.plan) {
                voiceCleanupPlan = data.plan;
                renderVoiceCleanupModal();
            } else if (data.plan_update && _applyVoiceCleanupPlanUpdate(data.plan_update)) {
                renderVoiceCleanupModal();
            } else {
                await refreshVoiceCleanupPreview(voiceCleanupSelectedFriend);
            }
            didRenderModal = true;
            if (typeof activeVideoId !== "undefined" && activeVideoId) {
                fetchVideoDetails(activeVideoId, true);
            }
        } catch (e) {
            showInlineFeedback("voice-cleanup-feedback", "Erro ao mesclar perfis: " + (e.message || e), "error");
        }
    }, {
        label: "Mesclando...",
        relatedButtons: _VOICE_PROFILE_BUTTONS,
        shouldRestoreDisabled: () => !didRenderModal,
    });
}

async function deleteSelectedVoiceProfile() {
    if (!voiceCleanupSelectedFriend || !voiceCleanupPlan) return;
    const friend = voiceCleanupSelectedFriend;
    const friends = Array.isArray(voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];
    const info = friends.find(f => f.friend === friend);
    const wavCount = info ? (Number(info.total_wavs) || 0) : 0;

    const confirmed = await confirmDialog({
        title: "Excluir perfil de voz",
        message: `Excluir definitivamente o perfil "${friend}" com ${wavCount} amostra(s) de áudio?\n\nEsta ação não pode ser desfeita.`,
        confirmLabel: "Excluir perfil",
        danger: true,
    });
    if (!confirmed) return;

    let didRenderModal = false;
    await withButtonBusy("#btn-delete-voice-profile", async () => {
        try {
            stopVoiceBankSamplePlayback();
            const data = await apiJson(`/api/speakers/profiles/${encodeURIComponent(friend)}`, "DELETE");
            if (!data.success) {
                throw new Error(data.detail || "Não foi possível concluir a ação.");
            }
            showInlineFeedback("voice-cleanup-feedback", `Perfil "${friend}" excluído definitivamente.`, "ok");
            if (data.plan) {
                voiceCleanupPlan = data.plan;
                const remaining = Array.isArray(data.plan.friends) ? data.plan.friends : [];
                voiceCleanupSelectedFriend = remaining.length ? remaining[0].friend : null;
                renderVoiceCleanupModal();
            } else if (data.plan_update && _applyVoiceCleanupPlanUpdate(data.plan_update)) {
                const remaining = Array.isArray(voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];
                voiceCleanupSelectedFriend = remaining.length ? remaining[0].friend : null;
                renderVoiceCleanupModal();
            } else {
                await refreshVoiceCleanupPreview();
            }
            didRenderModal = true;
            if (typeof activeVideoId !== "undefined" && activeVideoId) {
                fetchVideoDetails(activeVideoId, true);
            }
        } catch (e) {
            showInlineFeedback("voice-cleanup-feedback", "Erro ao excluir perfil: " + (e.message || e), "error");
        }
    }, {
        label: "Excluindo...",
        relatedButtons: _VOICE_PROFILE_BUTTONS,
        shouldRestoreDisabled: () => !didRenderModal,
    });
}



