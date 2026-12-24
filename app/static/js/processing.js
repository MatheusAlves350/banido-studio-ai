async function startProcessing() {
    if (!activeVideoId) return;

    const manualGame = document.getElementById("custom-game-input").value.trim();
    const extraContext = (document.getElementById("session-context-input")?.value || "").trim();
    const engine = document.getElementById("select-engine").value;
    const activeModel = document.getElementById("select-active-model").value;
    const normalizeAudio = Boolean(document.getElementById("chk-normalize-on-process")?.checked);
    const separateTracks = typeof getSeparateTracksRequestValue === "function"
        ? getSeparateTracksRequestValue()
        : null;

    if (!(await confirmTokenLimitIfNeeded(activeVideoId, engine, activeModel))) return;

    try {
        lastRawLogText = "";
        if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
        const res = await fetch(`/api/process/${activeVideoId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                manual_game: manualGame,
                extra_context: extraContext,
                engine: engine,
                custom_model: activeModel,
                normalize_audio: normalizeAudio,
                separate_tracks: separateTracks
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast("Não foi possível iniciar: " + (data.detail || `HTTP ${res.status}`), { kind: "error" });
            return;
        }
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
        showToast("Erro ao iniciar processamento: " + e, { kind: "error" });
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
        if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
        const res = await fetch(`/api/normalize-audio/${activeVideoId}`, { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast("Não foi possível iniciar: " + (data.detail || `HTTP ${res.status}`), { kind: "error" });
            return;
        }
        if (data.already_running) {
            showToast(data.message, { kind: "info" });
        }
        await fetchVideoDetails(activeVideoId);
        await fetchVideoLogs(activeVideoId);
        pollServerStatus();
    } catch (e) {
        showToast("Erro ao iniciar normalização de áudio: " + e, { kind: "error" });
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
            const res = await fetch("/api/normalize-audio-batch/cancel", { method: "POST" });
            const d = await res.json().catch(() => ({}));
            if (!res.ok) {
                showToast("Erro ao cancelar lote: " + (d.detail || `HTTP ${res.status}`), { kind: "error" });
                return;
            }
            showToast(d.message || "Lote cancelado.", { kind: "info" });
            pollServerStatus();
            loadVideos();
        } catch (e) {
            showToast("Erro ao cancelar lote: " + e, { kind: "error" });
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
        const res = await fetch("/api/normalize-audio-batch", { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast("Não foi possível iniciar o lote: " + (data.detail || `HTTP ${res.status}`), { kind: "error" });
            return;
        }
        pollServerStatus();
        if (data.job_id) {
            openHistoryModal();
        }
    } catch (e) {
        showToast("Erro ao iniciar normalização em lote: " + e, { kind: "error" });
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
        if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
        const res = await fetch(`/api/reanalyze-ai/${activeVideoId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({
                manual_game: manualGame,
                extra_context: extraContext,
                engine: engine,
                custom_model: activeModel
            })
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast("Não foi possível iniciar reanálise de IA: " + (data.detail || `HTTP ${res.status}`), { kind: "error" });
            return;
        }
        if (data.already_running) {
            showToast(data.message, { kind: "info" });
        }
        loadGameHistory();
        await fetchVideoDetails(activeVideoId, false);
        await fetchVideoLogs(activeVideoId);
        pollServerStatus();
    } catch (e) {
        showToast("Erro ao iniciar reanálise de IA: " + e, { kind: "error" });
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
        if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
        await fetch(`/api/reset/${activeVideoId}`, { method: "POST" });
        if (pollInterval) {
            clearInterval(pollInterval);
            pollInterval = null;
        }
        await fetchVideoDetails(activeVideoId, true);
        await fetchVideoLogs(activeVideoId);
        await loadVideos(true);
        pollServerStatus();
    } catch (e) {
        showToast("Erro ao resetar/cancelar: " + e, { kind: "error" });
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
        const res = await fetch(`/api/rename/${activeVideoId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ title: title, game_name: gameName })
        });
        const d = await res.json().catch(() => ({}));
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
        const err = "Erro ao renomear: " + e;
        showInlineFeedback("rename-feedback", err, "error");
        showToast(err, { kind: "error" });
    }
}

async function copyClaudePrompt() {
    if (!activeVideoId) return;
    const btn = document.getElementById("btn-copy-claude-prompt");
    try {
        const res = await fetch(`/api/claude-prompt/${activeVideoId}`);
        const d = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(d.detail || `HTTP ${res.status}`);
        await copyWithFeedback(btn, d.prompt, { okLabel: "Prompt copiado! Cole no claude.ai (Ctrl+V)." });
    } catch (e) {
        showToast("Erro ao copiar prompt: " + e, { kind: "error" });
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
        const res = await fetch(`/api/claude-import/${activeVideoId}`, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ claude_response: respText })
        });
        const d = await res.json().catch(() => ({}));
        if (d.success) {
            showInlineFeedback("claude-import-feedback", "Resposta do Claude aplicada com sucesso!", "ok");
            showToast("Resposta do Claude aplicada com sucesso no vídeo!", { kind: "ok" });
            fetchVideoDetails(activeVideoId);
        } else {
            const err = "Erro ao interpretar JSON do Claude: " + (d.detail || "Formato inválido");
            showInlineFeedback("claude-import-feedback", err, "error");
        }
    } catch (e) {
        showInlineFeedback("claude-import-feedback", "Erro ao aplicar resposta do Claude: " + e, "error");
    }
}

