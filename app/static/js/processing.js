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
            showToast("Não foi possível iniciar: " + formatApiError(res, data), { kind: "error" });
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
        title: "Ajustar volume para o YouTube",
        message:
            `Ajustar o volume de "${fname}" (${sizeGb} GB) para o padrão do YouTube?\n\n` +
            `• Imagem do vídeo: preservada sem perda de qualidade (sem reprocessar o vídeo)\n` +
            `• Faixa 1 (áudio principal): sua voz e o Discord equilibrados no volume ideal do YouTube\n` +
            `• Demais faixas de áudio, capítulos e legendas: 100% preservados\n` +
            `• Verificação automática do arquivo antes de substituir o original`,
        confirmLabel: "Ajustar volume",
    });
    if (!ok) {
        return;
    }

    try {
        lastRawLogText = "";
        const res = await fetch(`/api/normalize-audio/${activeVideoId}`, { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast("Não foi possível iniciar: " + formatApiError(res, data), { kind: "error" });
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
                showToast("Erro ao cancelar lote: " + formatApiError(res, d), { kind: "error" });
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
        title: "Ajustar volume em lote",
        message:
            `Ajustar o volume para o padrão do YouTube em todos os vídeos pendentes (${pendingCount} vídeo(s))?\n\n` +
            `• Processa 1 vídeo por vez (seguro para o espaço livre em disco)\n` +
            `• Imagem do vídeo: preservada sem perda de qualidade\n` +
            `• Pula automaticamente vídeos que já estão com o volume ajustado\n` +
            `• Você pode acompanhar o andamento no botão "Histórico de processamentos" ou cancelar a qualquer momento`,
        confirmLabel: "Iniciar lote",
    });
    if (!ok) {
        return;
    }

    try {
        const res = await fetch("/api/normalize-audio-batch", { method: "POST" });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
            showToast("Não foi possível iniciar o lote: " + formatApiError(res, data), { kind: "error" });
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
            showToast("Não foi possível iniciar reanálise de IA: " + formatApiError(res, data), { kind: "error" });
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
        if (!res.ok) throw new Error(formatApiError(res, d));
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

