const _PROCESSING_GROUP_BUTTONS = [
    "#btn-start-process",
    "#btn-retry-now",
    "#btn-normalize-audio",
    "#btn-reanalyze-ai",
    "#btn-summary-reanalyze-ai",
    "#btn-retry-ai-only",
];

const _PROCESSING_MANAGED_IDS = new Set([
    "btn-start-process",
    "btn-normalize-audio",
    "btn-reanalyze-ai",
    "btn-reset-process",
]);

async function startProcessing(ev) {
    if (!activeVideoId) return;
    const videoId = activeVideoId;

    const manualGame = document.getElementById("custom-game-input").value.trim();
    const extraContext = (document.getElementById("session-context-input")?.value || "").trim();
    const engine = document.getElementById("select-engine").value;
    const activeModel = document.getElementById("select-active-model").value;
    const normalizeAudio = Boolean(document.getElementById("chk-normalize-on-process")?.checked);
    const separateTracks = typeof getSeparateTracksRequestValue === "function"
        ? getSeparateTracksRequestValue()
        : null;

    if (!(await confirmTokenLimitIfNeeded(videoId, engine, activeModel))) return;

    const triggerBtn = (ev && ev.currentTarget) || "#btn-start-process";
    let didRefreshDetails = false;
    await withButtonBusy(triggerBtn, async () => {
        try {
            lastRawLogText = "";
            if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
            const data = await apiJson(`/api/process/${videoId}`, {
                method: "POST",
                body: {
                    manual_game: manualGame,
                    extra_context: extraContext,
                    engine: engine,
                    custom_model: activeModel,
                    normalize_audio: normalizeAudio,
                    separate_tracks: separateTracks
                }
            });
            if (data.already_running) {
                showToast(data.message, { kind: "info" });
            } else if (data.space_warning) {
                showToast(data.space_warning, { kind: "warn", persistent: true });
            }
            const [detailsRes] = await Promise.allSettled([
                fetchVideoDetails(videoId, false),
                loadGameHistory(),
                fetchVideoLogs(videoId, { forceLoad: true }),
                pollServerStatus(),
            ]);
            if (detailsRes.status === "fulfilled") {
                didRefreshDetails = true;
            }
        } catch (e) {
            showToast("Não foi possível iniciar o processamento: " + formatApiError(e), { kind: "error" });
        }
    }, {
        label: "Iniciando...",
        relatedButtons: _PROCESSING_GROUP_BUTTONS,
        shouldRestoreDisabled: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
        shouldRestoreLabel: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
    });
}

async function normalizeVideoAudio() {
    if (!activeVideoId) return;
    const videoId = activeVideoId;
    const current = allVideos.find(v => v.id === videoId);
    if (current && current.audio_normalized) {
        showToast("Este vídeo já foi normalizado no padrão YouTube Gold!", { kind: "info" });
        return;
    }
    const fname = current ? current.filename : `Vídeo #${videoId}`;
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

    let didRefreshDetails = false;
    await withButtonBusy("#btn-normalize-audio", async () => {
        try {
            lastRawLogText = "";
            if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
            const data = await apiJson(`/api/normalize-audio/${videoId}`, { method: "POST" });
            if (data.already_running) {
                showToast(data.message, { kind: "info" });
            }
            const [detailsRes] = await Promise.allSettled([
                fetchVideoDetails(videoId),
                fetchVideoLogs(videoId, { forceLoad: true }),
                pollServerStatus(),
            ]);
            if (detailsRes.status === "fulfilled") {
                didRefreshDetails = true;
            }
        } catch (e) {
            showToast("Não foi possível iniciar a normalização de áudio: " + formatApiError(e), { kind: "error" });
        }
    }, {
        label: "Iniciando ajuste...",
        relatedButtons: _PROCESSING_GROUP_BUTTONS,
        shouldRestoreDisabled: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
        shouldRestoreLabel: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
    });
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
        await withButtonBusy("#btn-normalize-batch", async () => {
            try {
                const d = await apiJson("/api/normalize-audio-batch/cancel", { method: "POST" });
                showToast(d.message || "Lote cancelado.", { kind: "info" });
                pollServerStatus();
                loadVideos();
            } catch (e) {
                showToast("Erro ao cancelar lote: " + formatApiError(e), { kind: "error" });
            }
        }, { label: "Cancelando lote..." });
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

    await withButtonBusy("#btn-normalize-batch", async () => {
        try {
            const data = await apiJson("/api/normalize-audio-batch", { method: "POST" });
            pollServerStatus();
            if (data.job_id) {
                openHistoryModal();
            }
        } catch (e) {
            showToast("Não foi possível iniciar a normalização em lote: " + formatApiError(e), { kind: "error" });
        }
    }, { label: "Iniciando lote..." });
}

async function reanalyzeAiOnly(ev) {
    if (!activeVideoId) return;
    const videoId = activeVideoId;

    const manualGame = document.getElementById("custom-game-input").value.trim();
    const extraContext = (document.getElementById("session-context-input")?.value || "").trim();
    const engine = document.getElementById("select-engine").value;
    const activeModel = document.getElementById("select-active-model").value;

    if (!(await confirmTokenLimitIfNeeded(videoId, engine, activeModel))) return;

    const triggerBtn = (ev && ev.currentTarget) || "#btn-reanalyze-ai";
    let didRefreshDetails = false;
    await withButtonBusy(triggerBtn, async () => {
        try {
            lastRawLogText = "";
            if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
            const data = await apiJson(`/api/reanalyze-ai/${videoId}`, {
                method: "POST",
                body: {
                    manual_game: manualGame,
                    extra_context: extraContext,
                    engine: engine,
                    custom_model: activeModel
                }
            });
            if (data.already_running) {
                showToast(data.message, { kind: "info" });
            }
            const [detailsRes] = await Promise.allSettled([
                fetchVideoDetails(videoId, false),
                loadGameHistory(),
                fetchVideoLogs(videoId, { forceLoad: true }),
                pollServerStatus(),
            ]);
            if (detailsRes.status === "fulfilled") {
                didRefreshDetails = true;
            }
        } catch (e) {
            showToast("Não foi possível iniciar a reanálise de IA: " + formatApiError(e), { kind: "error" });
        }
    }, {
        label: "Reanalisando...",
        relatedButtons: _PROCESSING_GROUP_BUTTONS,
        shouldRestoreDisabled: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
        shouldRestoreLabel: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
    });
}

async function resetProcessing(skipConfirm = false) {
    if (!activeVideoId) return;
    const videoId = activeVideoId;
    const isEvent = Boolean(skipConfirm && typeof skipConfirm === "object" && "currentTarget" in skipConfirm);
    const shouldSkipConfirm = !isEvent && Boolean(skipConfirm);
    const current = allVideos.find(v => v.id === videoId);
    const isCancelling = Boolean(current && current.status === "processing");
    if (!shouldSkipConfirm && isCancelling) {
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

    const triggerBtn = (isEvent && skipConfirm.currentTarget) || (shouldSkipConfirm ? "#btn-retry-process" : "#btn-reset-process");
    let didRefreshDetails = false;
    await withButtonBusy(triggerBtn, async () => {
        try {
            if (typeof logsLoadedForVideoId !== "undefined") logsLoadedForVideoId = null;
            await apiJson(`/api/reset/${videoId}`, { method: "POST" });
            stopVideoPolling();
            const [detailsRes] = await Promise.allSettled([
                fetchVideoDetails(videoId, true),
                fetchVideoLogs(videoId),
                loadVideos(true),
                pollServerStatus(),
            ]);
            if (detailsRes.status === "fulfilled") {
                didRefreshDetails = true;
            }
        } catch (e) {
            showToast("Erro ao resetar/cancelar: " + formatApiError(e), { kind: "error" });
        }
    }, {
        label: isCancelling ? "Cancelando..." : "Reiniciando...",
        relatedButtons: ["#btn-reset-process", "#btn-retry-process"],
        shouldRestoreDisabled: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
        shouldRestoreLabel: (btn) => !didRefreshDetails || !_PROCESSING_MANAGED_IDS.has(btn.id),
    });
}

async function applyRename() {
    if (!activeVideoId) return;
    const targetVideoId = activeVideoId;
    showInlineFeedback("rename-feedback", "");
    const titleEl = document.getElementById("custom-title-input");
    const title = titleEl.value.trim();
    if (!title) {
        showInlineFeedback("rename-feedback", "Selecione ou digite um título antes de renomear!", "error");
        titleEl.focus();
        return;
    }

    const currentVideo = allVideos.find(v => String(v.id) === String(targetVideoId));
    const gameName = document.getElementById("custom-game-input").value.trim() || (currentVideo ? currentVideo.game_name : "") || "";

    await withButtonBusy("#btn-apply-rename", async () => {
        try {
            const d = await apiJson(`/api/rename/${targetVideoId}`, {
                method: "POST",
                body: { title: title, game_name: gameName }
            });
            const obsDir = studioConfig.obs_dir || "pasta OBS configurada";
            const msg = `Arquivo renomeado em ${obsDir} para: ${d.new_name}`;
            if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
                showInlineFeedback("rename-feedback", msg, "ok");
            }
            showToast(msg, { kind: "ok", persistent: true });
            const refreshTasks = [loadGameHistory(), loadVideos(true)];
            if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
                refreshTasks.push(selectVideo(targetVideoId));
            }
            await Promise.allSettled(refreshTasks);
        } catch (e) {
            const err = "Erro ao renomear: " + formatApiError(e);
            if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
                showInlineFeedback("rename-feedback", err, "error");
            }
            showToast(err, { kind: "error" });
        }
    }, { label: "Renomeando..." });
}

async function copyClaudePrompt() {
    if (!activeVideoId) return;
    const btn = document.getElementById("btn-copy-claude-prompt");
    try {
        const d = await apiJson(`/api/claude-prompt/${activeVideoId}`);
        await copyWithFeedback(btn, d.prompt, { okLabel: "Prompt copiado! Cole no claude.ai (Ctrl+V)." });
    } catch (e) {
        showToast("Erro ao copiar prompt: " + formatApiError(e), { kind: "error" });
    }
}

async function importClaudeResponse() {
    if (!activeVideoId) return;
    const targetVideoId = activeVideoId;
    showInlineFeedback("claude-import-feedback", "");
    const inputEl = document.getElementById("claude-response-input");
    const respText = inputEl.value.trim();
    if (!respText) {
        showInlineFeedback("claude-import-feedback", "Cole a resposta do Claude antes de clicar!", "error");
        inputEl.focus();
        return;
    }

    await withButtonBusy("#btn-import-claude-response", async () => {
        try {
            await apiJson(`/api/claude-import/${targetVideoId}`, {
                method: "POST",
                body: { claude_response: respText }
            });
            showToast("Resposta do Claude aplicada com sucesso no vídeo!", { kind: "ok" });
            if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
                inputEl.value = "";
                showInlineFeedback("claude-import-feedback", "Resposta do Claude aplicada com sucesso!", "ok");
                fetchVideoDetails(targetVideoId);
            }
        } catch (e) {
            if (String(activeVideoId ?? "") === String(targetVideoId ?? "")) {
                showInlineFeedback("claude-import-feedback", "Erro ao aplicar resposta do Claude: " + formatApiError(e), "error");
            }
        }
    }, { label: "Aplicando..." });
}

