async function startProcessing() {
    if (!activeVideoId) return;

    const manualGame = document.getElementById("custom-game-input").value.trim();
    const extraContext = (document.getElementById("session-context-input")?.value || "").trim();
    const engine = document.getElementById("select-engine").value;
    const activeModel = document.getElementById("select-active-model").value;
    const normalizeAudio = Boolean(document.getElementById("chk-normalize-on-process")?.checked);
    const sepEl = document.getElementById("chk-separate-tracks");
    const separateTracks = sepEl ? Boolean(sepEl.checked) : true;

    if (!(await confirmTokenLimitIfNeeded(activeVideoId, engine, activeModel))) return;

    try {
        lastRawLogText = "";
        const data = await apiJson(`/api/process/${activeVideoId}`, "POST", {
            manual_game: manualGame,
            extra_context: extraContext,
            engine: engine,
            custom_model: activeModel,
            normalize_audio: normalizeAudio,
            separate_tracks: separateTracks
        });
        if (data.already_running) {
            showToast(data.message, { kind: "info" });
        } else if (data.space_warning) {
            showToast(data.space_warning, { kind: "warn", persistent: true });
        }
        loadGameHistory();
        await fetchVideoDetails(activeVideoId, false);
        await fetchVideoLogs(activeVideoId);
        pollServerStatus();
    } catch (e) {
        if (e && e.status) {
            showToast("Não foi possível iniciar: " + (e.message || `HTTP ${e.status}`), { kind: "error" });
        } else {
            showToast("Erro ao iniciar processamento: " + (e && e.message ? e.message : e), { kind: "error" });
        }
    }
}

async function normalizeVideoAudio() {
    if (!activeVideoId) return;
    const current = allVideos.find(v => v.id === activeVideoId);
    if (current && current.audio_normalized) {
        showToast("Este vídeo já foi normalizado no padrão YouTube Gold!", { kind: "info" });
        return;
    }
    const fname = current ? current.filename : `Vídeo #${activeVideoId}`;
    const sizeGb = current ? current.size_gb : "?";
    const ok = await confirmDialog({
        title: "Normalizar áudio (YouTube Gold)",
        message:
            `Normalizar o áudio de "${fname}" (${sizeGb} GB) no padrão YouTube Gold?\n\n` +
            `• Vídeo 4K 60fps AV1: 100% lossless (sem re-renderizar)\n` +
            `• Faixa 1 (Mix Geral / YouTube): Mic + Discord equilibrados em ~-15,5 LUFS\n` +
            `• Faixas 2–6 originais, capítulos e transcrições: 100% preservados\n` +
            `• Validação automática com ffprobe antes de substituir o arquivo`,
        confirmLabel: "Normalizar áudio",
    });
    if (!ok) {
        return;
    }

    try {
        lastRawLogText = "";
        const data = await apiJson(`/api/normalize-audio/${activeVideoId}`, "POST");
        if (data.already_running) {
            showToast(data.message, { kind: "info" });
        }
        await fetchVideoDetails(activeVideoId);
        await fetchVideoLogs(activeVideoId);
        pollServerStatus();
    } catch (e) {
        if (e && e.status) {
            showToast("Não foi possível iniciar: " + (e.message || `HTTP ${e.status}`), { kind: "error" });
        } else {
            showToast("Erro ao iniciar normalização de áudio: " + (e && e.message ? e.message : e), { kind: "error" });
        }
    }
}

async function toggleBatchAudioNormalize() {
    if (isBatchAudioRunning) {
        const ok = await confirmDialog({
            title: "Cancelar normalização em lote",
            message: "Deseja cancelar o lote de normalização de áudio? O vídeo atual será interrompido com segurança e o arquivo original será preservado.",
            confirmLabel: "Cancelar lote",
            danger: true,
        });
        if (!ok) {
            return;
        }
        try {
            const d = await apiJson("/api/normalize-audio-batch/cancel", "POST");
            showToast(d.message || "Lote cancelado.", { kind: "info" });
            pollServerStatus();
            loadVideos();
        } catch (e) {
            showToast("Erro ao cancelar lote: " + (e && e.message ? e.message : e), { kind: "error" });
        }
        return;
    }

    const pendingCount = allVideos.filter(v => !v.audio_normalized).length;
    const obsDir = studioConfig.obs_dir || "pasta OBS configurada";
    const ok = await confirmDialog({
        title: "Normalizar lote (YouTube Gold)",
        message:
            `Iniciar normalização de áudio YouTube Gold em LOTE para todos os vídeos pendentes em ${obsDir} (${pendingCount} vídeo(s))?\n\n` +
            `• Processa 1 vídeo por vez (seguro para o espaço livre em disco)\n` +
            `• Vídeo 4K 60fps AV1: 100% lossless (-c:v copy)\n` +
            `• Pula automaticamente vídeos que já foram normalizados\n` +
            `• Você pode acompanhar o log ao vivo no botão "Histórico & Logs" ou cancelar a qualquer momento`,
        confirmLabel: "Iniciar lote",
    });
    if (!ok) {
        return;
    }

    try {
        const data = await apiJson("/api/normalize-audio-batch", "POST");
        pollServerStatus();
        if (data.job_id) {
            openHistoryModal();
        }
    } catch (e) {
        if (e && e.status) {
            showToast("Não foi possível iniciar o lote: " + (e.message || `HTTP ${e.status}`), { kind: "error" });
        } else {
            showToast("Erro ao iniciar normalização em lote: " + (e && e.message ? e.message : e), { kind: "error" });
        }
    }
}

async function reanalyzeAiOnly() {
    if (!activeVideoId) return;

    const manualGame = document.getElementById("custom-game-input").value.trim();
    const extraContext = (document.getElementById("session-context-input")?.value || "").trim();
    const engine = document.getElementById("select-engine").value;
    const activeModel = document.getElementById("select-active-model").value;

    if (!(await confirmTokenLimitIfNeeded(activeVideoId, engine, activeModel))) return;

    try {
        lastRawLogText = "";
        const data = await apiJson(`/api/reanalyze-ai/${activeVideoId}`, "POST", {
            manual_game: manualGame,
            extra_context: extraContext,
            engine: engine,
            custom_model: activeModel
        });
        if (data.already_running) {
            showToast(data.message, { kind: "info" });
        }
        loadGameHistory();
        await fetchVideoDetails(activeVideoId, false);
        await fetchVideoLogs(activeVideoId);
        pollServerStatus();
    } catch (e) {
        if (e && e.status) {
            showToast("Não foi possível iniciar reanálise de IA: " + (e.message || `HTTP ${e.status}`), { kind: "error" });
        } else {
            showToast("Erro ao iniciar reanálise de IA: " + (e && e.message ? e.message : e), { kind: "error" });
        }
    }
}

async function resetProcessing(skipConfirm = false) {
    if (!activeVideoId) return;
    const current = allVideos.find(v => v.id === activeVideoId);
    if (!skipConfirm && current && current.status === "processing") {
        const ok = await confirmDialog({
            title: "Cancelar processamento",
            message: "Deseja cancelar imediatamente o processamento em andamento e liberar a placa de vídeo?",
            confirmLabel: "Cancelar processamento",
            danger: true,
        });
        if (!ok) {
            return;
        }
    }

    try {
        await apiJson(`/api/reset/${activeVideoId}`, "POST");
        if (pollInterval) {
            clearInterval(pollInterval);
            pollInterval = null;
        }
        await fetchVideoDetails(activeVideoId, true);
        await fetchVideoLogs(activeVideoId);
        await loadVideos(true);
        pollServerStatus();
    } catch (e) {
        showToast("Erro ao resetar/cancelar: " + (e && e.message ? e.message : e), { kind: "error" });
    }
}

async function applyRename() {
    if (!activeVideoId) return;
    showInlineFeedback("rename-feedback", "");
    const titleEl = document.getElementById("custom-title-input");
    const title = titleEl.value.trim();
    if (!title) {
        showInlineFeedback("rename-feedback", "Selecione ou digite um título antes de renomear!", "error");
        titleEl.focus();
        return;
    }

    const currentVideo = allVideos.find(v => v.id === activeVideoId);
    const gameName = document.getElementById("custom-game-input").value.trim() || (currentVideo ? currentVideo.game_name : "") || "";

    try {
        const d = await apiJson(`/api/rename/${activeVideoId}`, "POST", { title: title, game_name: gameName });
        if (d.success) {
            const obsDir = studioConfig.obs_dir || "pasta OBS configurada";
            const msg = `Arquivo renomeado em ${obsDir} para: ${d.new_name}`;
            showInlineFeedback("rename-feedback", msg, "ok");
            showToast(msg, { kind: "ok", persistent: true });
            await loadGameHistory();
            await loadVideos(true);
            await selectVideo(activeVideoId);
        } else {
            const err = "Erro ao renomear: " + (d.detail || d.error || "Desconhecido");
            showInlineFeedback("rename-feedback", err, "error");
            showToast(err, { kind: "error" });
        }
    } catch (e) {
        const detail = (e && e.data && (e.data.detail || e.data.error)) || (e && e.message) || String(e);
        const err = "Erro ao renomear: " + detail;
        showInlineFeedback("rename-feedback", err, "error");
        showToast(err, { kind: "error" });
    }
}

async function copyClaudePrompt() {
    if (!activeVideoId) return;
    const btn = document.getElementById("btn-copy-claude-prompt");
    try {
        const d = await apiJson(`/api/claude-prompt/${activeVideoId}`);
        await copyWithFeedback(btn, d.prompt, { okLabel: "Prompt copiado! Cole no claude.ai (Ctrl+V)." });
    } catch (e) {
        showToast("Erro ao copiar prompt: " + (e && e.message ? e.message : e), { kind: "error" });
    }
}

async function importClaudeResponse() {
    if (!activeVideoId) return;
    showInlineFeedback("claude-import-feedback", "");
    const inputEl = document.getElementById("claude-response-input");
    const respText = inputEl.value.trim();
    if (!respText) {
        showInlineFeedback("claude-import-feedback", "Cole a resposta do Claude antes de clicar!", "error");
        inputEl.focus();
        return;
    }

    try {
        const d = await apiJson(`/api/claude-import/${activeVideoId}`, "POST", { claude_response: respText });
        if (d.success) {
            showInlineFeedback("claude-import-feedback", "Resposta do Claude aplicada com sucesso!", "ok");
            showToast("Resposta do Claude aplicada com sucesso no vídeo!", { kind: "ok" });
            fetchVideoDetails(activeVideoId);
        } else {
            const err = "Erro ao interpretar JSON do Claude: " + (d.detail || "Formato inválido");
            showInlineFeedback("claude-import-feedback", err, "error");
        }
    } catch (e) {
        if (e && e.status) {
            const err = "Erro ao interpretar JSON do Claude: " + ((e.data && e.data.detail) || e.message || "Formato inválido");
            showInlineFeedback("claude-import-feedback", err, "error");
        } else {
            showInlineFeedback("claude-import-feedback", "Erro ao aplicar resposta do Claude: " + (e && e.message ? e.message : e), "error");
        }
    }
}

