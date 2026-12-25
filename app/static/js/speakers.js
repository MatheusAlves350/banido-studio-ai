function createVoicePreviewControl(videoId, tag, startSec) {
    const wrap = document.createElement("div");
    wrap.style.marginBottom = "8px";

    const tsLabel = (startSec !== undefined && startSec !== null)
        ? ` [${formatSecondsToHHMMSS(startSec)}]`
        : "";

    const btnPlay = document.createElement("button");
    btnPlay.type = "button";
    btnPlay.className = "btn-secondary btn-sm";
    btnPlay.style.width = "100%";
    btnPlay.style.marginBottom = "6px";
    btnPlay.textContent = `Ouvir trecho${tsLabel}`;

    const audioEl = document.createElement("audio");
    audioEl.controls = true;
    audioEl.preload = "none";
    audioEl.style.width = "100%";
    audioEl.style.height = "32px";
    audioEl.style.display = "none";

    btnPlay.addEventListener("click", async () => {
        if (audioEl.dataset.loaded === "1") {
            audioEl.currentTime = 0;
            audioEl.play().catch(() => { /* autoplay bloqueado pelo navegador */ });
            return;
        }
        const origTxt = btnPlay.textContent;
        btnPlay.disabled = true;
        btnPlay.textContent = "Carregando trecho...";
        try {
            const url = `/api/speakers/preview/${videoId}/${encodeURIComponent(tag)}?t=${Date.now()}`;
            const res = await fetch(url);
            if (!res.ok) {
                const err = await res.json().catch(() => ({}));
                throw new Error(err.detail || `HTTP ${res.status}`);
            }
            const blob = await res.blob();
            const objUrl = URL.createObjectURL(blob);
            activePreviewUrls.push(objUrl);
            audioEl.src = objUrl;
            audioEl.dataset.loaded = "1";
            audioEl.style.display = "block";
            btnPlay.textContent = `Ouvir de novo${tsLabel}`;
            await audioEl.play().catch(() => { /* autoplay bloqueado pelo navegador */ });
        } catch (e) {
            showToast("Não foi possível carregar o áudio deste trecho: " + e.message, { kind: "error" });
            btnPlay.textContent = origTxt;
        } finally {
            btnPlay.disabled = false;
        }
    });

    wrap.appendChild(btnPlay);
    wrap.appendChild(audioEl);
    return wrap;
}

function renderSpeakers(videoId, data, knownFriends = []) {
    const grid = document.getElementById("speakers-grid");
    grid.replaceChildren();

    const datalist = document.getElementById("known-friends-datalist");
    if (datalist) {
        datalist.replaceChildren();
        (knownFriends || []).forEach(name => {
            const opt = document.createElement("option");
            opt.value = name;
            datalist.appendChild(opt);
        });
    }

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
    hostCard.appendChild(createVoicePreviewControl(videoId, hostName, null));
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
            <p class="speaker-quote">“${escapeHtml((info.text || "").slice(0, 90))}${(info.text || "").length > 90 ? "..." : ""}”</p>
        `;

        card.appendChild(createVoicePreviewControl(videoId, tag, info.start));

        const input = document.createElement("input");
        input.type = "text";
        input.setAttribute("list", "known-friends-datalist");
        input.placeholder = "Escolha ou digite o nome exato do amigo...";
        input.value = suggestedName;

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
}

async function harvestHostSamples(videoId, btnEl) {
    const hostName = studioConfig.host_name || "Host";
    try {
        if (btnEl) {
            btnEl.disabled = true;
            btnEl.textContent = `Salvando amostras de ${hostName}...`;
        }
        const res = await fetch(`/api/speakers/harvest-host/${videoId}`, { method: "POST" });
        const d = await res.json().catch(() => ({}));
        if (d.success) {
            const countSaved = (d.harvest && d.harvest.samples_saved) ? d.harvest.samples_saved.length : 0;
            showToast(`${countSaved} amostra(s) da voz de ${hostName} salvas.`, { kind: "ok" });
        } else {
            showToast(`Erro ao salvar amostras de ${hostName}: ` + (d.detail || "Falha desconhecida"), { kind: "error" });
        }
    } catch (e) {
        showToast(`Erro ao salvar amostras de ${hostName}: ` + e, { kind: "error" });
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
        title: "Gravar capítulos no arquivo MKV",
        message: `Deseja embutir "${modeLabel}" como capítulos diretamente dentro do arquivo MKV original (100% lossless, sem re-renderizar vídeo/áudio)?\n\nObs: Capítulos embutidos funcionam em players locais (VLC, MPV, PotPlayer). No YouTube, os capítulos são lidos da Descrição copiada abaixo.`,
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
        const res = await fetch(`/api/embed-chapters/${activeVideoId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ mode: mode })
        });
        const d = await res.json().catch(() => ({}));
        if (res.ok && d.success) {
            showToast(`${d.chapters_count} capítulo(s) gravados em ${d.filename} (${d.method}).`, { kind: "ok", persistent: true });
        } else {
            showToast("Erro ao embutir capítulos: " + (d.detail || d.error || "Falha desconhecida"), { kind: "error" });
        }
    } catch (e) {
        showToast("Erro ao embutir capítulos: " + e, { kind: "error" });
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
        const res = await fetch("/api/speakers/confirm", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                video_id: videoId,
                speaker_tag: tag,
                friend_name: name
            })
        });
        const d = await res.json().catch(() => ({}));
        if (d.success) {
            const countSaved = (d.harvest && d.harvest.samples_saved) ? d.harvest.samples_saved.length : 0;
            showToast(`Pronto: ${d.updated_segments || 0} falas agora aparecem como ${d.friend_name || name} na legenda, e ${countSaved} amostra(s) salvas.`, { kind: "ok" });
            fetchVideoDetails(videoId, true);
        } else {
            showToast("Erro ao confirmar voz: " + (d.detail || "Falha desconhecida"), { kind: "error" });
        }
    } catch (e) {
        showToast("Erro ao confirmar voz: " + e, { kind: "error" });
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
        message: "Recalcular todos os embeddings (embedding.npy e embeddings_bank.npy) a partir dos arquivos .wav nas pastas de vozes_amigos/?\n\nAmostras com menos de 1s, fala misturada ou muito fora do timbre serão ignoradas automaticamente.",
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
        const res = await fetch("/api/speakers/rebuild-bank", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({})
        });
        const d = await res.json().catch(() => ({}));
        if (!res.ok || !d.success) {
            throw new Error(d.detail || `HTTP ${res.status}`);
        }
        const info = d.rebuild || {};
        const details = Array.isArray(info.details) ? info.details : [];
        const totalUsed = details.reduce((acc, item) => acc + (Number(item.wav_used) || 0), 0);
        const totalWav = details.reduce((acc, item) => acc + (Number(item.wav_total) || 0), 0);
        const lines = details.map(item =>
            `${item.friend}: ${item.wav_used}/${item.wav_total} .wav válidos (${item.prototypes_saved} protótipos)`
        );
        const skipped = (info.skipped_friends || []).length;
        const skippedMsg = skipped > 0 ? `Ignorados (sem .wav válido): ${skipped}` : "";
        await showSummaryDialog({
            title: "Banco de vozes recalculado",
            summary: `${details.length} perfil(is) atualizado(s) (${totalUsed}/${totalWav} .wav válidos).`,
            items: lines,
            footerNote: skippedMsg,
        });
        if (typeof activeVideoId !== "undefined" && activeVideoId) {
            fetchVideoDetails(activeVideoId, true);
        }
    } catch (e) {
        showToast("Erro ao recalcular banco de vozes: " + (e.message || e), { kind: "error" });
    } finally {
        buttons.forEach((b, i) => {
            b.disabled = false;
            b.textContent = origLabels[i];
        });
    }
}


let voiceCleanupPlan = null;
let voiceCleanupSelectedFriend = null;

function _formatCleanupSize(bytes) {
    const n = Number(bytes) || 0;
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    if (n >= 1024) return `${Math.round(n / 1024)} KB`;
    return `${n} B`;
}

async function openVoiceCleanupModal() {
    const modal = document.getElementById("voice-cleanup-modal");
    if (!modal) return;
    if (typeof showInlineFeedback === "function") showInlineFeedback("voice-cleanup-feedback", "");
    openDialogModal(modal);
    await refreshVoiceCleanupPreview();
}

function closeVoiceCleanupModal() {
    const modal = document.getElementById("voice-cleanup-modal");
    if (modal) closeDialog(modal);
}

async function refreshVoiceCleanupPreview(preferredFriend = null) {
    const listPane = document.getElementById("voice-cleanup-friends-pane");
    const detailTitle = document.getElementById("voice-cleanup-selected-title");
    if (listPane) listPane.innerHTML = '<div class="cleanup-empty-msg">Analisando pastas em vozes_amigos/...</div>';
    if (detailTitle) detailTitle.textContent = "Carregando...";

    try {
        const res = await fetch(`/api/speakers/cleanup-preview?t=${Date.now()}`, { cache: "no-store" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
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
        if (listPane) listPane.innerHTML = `<div class="cleanup-empty-msg">Erro ao listar pastas: ${escapeHtml(e.message || String(e))}</div>`;
    }
}

function renderVoiceCleanupModal() {
    const listPane = document.getElementById("voice-cleanup-friends-pane");
    const summaryEl = document.getElementById("voice-cleanup-summary-meta");
    const titleEl = document.getElementById("voice-cleanup-selected-title");
    const deleteListEl = document.getElementById("voice-cleanup-delete-list");
    const keepListEl = document.getElementById("voice-cleanup-keep-list");
    const deleteHeadEl = document.getElementById("voice-cleanup-delete-head");
    const keepHeadEl = document.getElementById("voice-cleanup-keep-head");
    const btnExec = document.getElementById("btn-execute-voice-cleanup");
    const btnToggleAll = document.getElementById("btn-cleanup-toggle-all");
    if (!listPane || !voiceCleanupPlan) return;

    const friends = Array.isArray(voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];
    listPane.replaceChildren();

    if (!friends.length) {
        listPane.innerHTML = '<div class="cleanup-empty-msg">Nenhuma pasta encontrada em vozes_amigos/.</div>';
        if (titleEl) titleEl.textContent = "Nenhuma pasta disponível";
        if (summaryEl) summaryEl.replaceChildren();
        if (deleteListEl) deleteListEl.replaceChildren();
        if (keepListEl) keepListEl.replaceChildren();
        if (btnExec) btnExec.disabled = true;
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
            <span class="history-item-sub">${Number(item.total_wavs) || 0} .wav (${_formatCleanupSize(item.total_bytes)}) · mantém ${Number(item.keep_count) || 0}</span>
        `;
        btn.addEventListener("click", () => {
            voiceCleanupSelectedFriend = item.friend;
            renderVoiceCleanupModal();
        });
        listPane.appendChild(btn);
    });

    const current = friends.find(f => f.friend === voiceCleanupSelectedFriend) || friends[0];
    if (titleEl) titleEl.textContent = `vozes_amigos/${current.friend}/`;
    if (summaryEl) {
        const embState = current.has_embedding ? "embedding.npy OK" : "sem embedding.npy";
        const bankState = current.has_prototypes_bank ? "embeddings_bank.npy OK" : "sem embeddings_bank.npy";
        summaryEl.innerHTML =
            `<strong>Total:</strong> ${Number(current.total_wavs) || 0} .wav (${_formatCleanupSize(current.total_bytes)}) · ` +
            `<strong>Permanecem:</strong> ${Number(current.keep_count) || 0} (${_formatCleanupSize(current.keep_bytes)}) · ` +
            `<strong>Elegíveis p/ exclusão:</strong> ${Number(current.delete_count) || 0} (${_formatCleanupSize(current.delete_bytes)})` +
            `<br>Preservados intactos: ${escapeHtml(embState)} · ${escapeHtml(bankState)}`;
    }

    const updateExecuteLabel = () => {
        if (!btnExec || !deleteListEl) return;
        const checked = deleteListEl.querySelectorAll('input[type="checkbox"]:checked').length;
        btnExec.disabled = checked === 0;
        btnExec.textContent = checked > 0
            ? `Excluir ${checked} arquivo(s) de ${current.friend}`
            : `Nada selecionado em ${current.friend}`;
    };

    if (deleteHeadEl) deleteHeadEl.textContent = `Serão apagados (${Number(current.delete_count) || 0})`;
    if (keepHeadEl) keepHeadEl.textContent = `Permanecem na pasta (${Number(current.keep_count) || 0})`;

    if (deleteListEl) {
        deleteListEl.replaceChildren();
        if (!current.delete.length) {
            deleteListEl.innerHTML = `<div class="cleanup-empty-msg">Nenhum .wav excedente ou inválido nesta pasta (limite: ${Number(voiceCleanupPlan.keep_max) || 0}).</div>`;
        } else {
            current.delete.forEach(file => {
                const label = document.createElement("label");
                label.className = "cleanup-file-item";
                const cb = document.createElement("input");
                cb.type = "checkbox";
                cb.checked = true;
                cb.value = file.filename;
                cb.addEventListener("change", updateExecuteLabel);
                const info = document.createElement("div");
                info.className = "cleanup-file-info";
                info.innerHTML = `
                    <div class="cleanup-file-name">${escapeHtml(file.filename)}</div>
                    <div class="cleanup-file-sub">${Number(file.duration_sec) || 0}s · ${_formatCleanupSize(file.size_bytes)} · ${escapeHtml(file.reason)}</div>
                `;
                label.appendChild(cb);
                label.appendChild(info);
                deleteListEl.appendChild(label);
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
            keepListEl.innerHTML = '<div class="cleanup-empty-msg">Nenhum .wav válido mantido nesta pasta.</div>';
        } else {
            current.keep.forEach(file => {
                const row = document.createElement("div");
                row.className = "cleanup-file-item";
                row.innerHTML = `
                    <div class="cleanup-file-info">
                        <div class="cleanup-file-name">${escapeHtml(file.filename)}</div>
                        <div class="cleanup-file-sub">${Number(file.duration_sec) || 0}s · ${_formatCleanupSize(file.size_bytes)} · ${escapeHtml(file.reason)}</div>
                    </div>
                `;
                keepListEl.appendChild(row);
            });
        }
    }

    updateExecuteLabel();
}

async function executeFriendVoiceCleanup() {
    const deleteListEl = document.getElementById("voice-cleanup-delete-list");
    const btnExec = document.getElementById("btn-execute-voice-cleanup");
    if (!voiceCleanupSelectedFriend || !deleteListEl) return;

    const selectedFiles = Array.from(deleteListEl.querySelectorAll('input[type="checkbox"]:checked')).map(cb => cb.value);
    if (!selectedFiles.length) return;

    const friend = voiceCleanupSelectedFriend;
    if (!(await confirmDialog({
        title: "Excluir amostras de voz",
        message: `Excluir definitivamente ${selectedFiles.length} arquivo(s) .wav da pasta "${friend}"?\n\nOs arquivos embedding.npy, embeddings_bank.npy e as amostras mantidas NÃO serão apagados.`,
        confirmLabel: "Excluir arquivos",
        danger: true,
    }))) {
        return;
    }

    try {
        if (btnExec) {
            btnExec.disabled = true;
            btnExec.textContent = "Excluindo...";
        }
        const res = await fetch("/api/speakers/cleanup", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ friend_name: friend, filenames: selectedFiles })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data.success) {
            throw new Error(data.detail || `HTTP ${res.status}`);
        }
        const cl = data.cleanup || {};
        showInlineFeedback(
            "voice-cleanup-feedback",
            `Limpeza concluída em "${cl.friend || friend}": ${cl.deleted_count || 0} arquivo(s) removido(s) (${_formatCleanupSize(cl.deleted_bytes || 0)} liberados).`,
            "ok"
        );
        if (data.plan) {
            voiceCleanupPlan = data.plan;
            renderVoiceCleanupModal();
        } else {
            await refreshVoiceCleanupPreview(friend);
        }
    } catch (e) {
        showInlineFeedback("voice-cleanup-feedback", "Erro ao limpar pasta de voz: " + (e.message || e), "error");
        renderVoiceCleanupModal();
    }
}



