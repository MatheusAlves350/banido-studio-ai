const PERSISTED_CHECKBOXES = [
    { id: "chk-normalize-on-process", storageKey: "banido_normalize_on_process", preserveDefaultWhenUnset: false },
    { id: "chk-separate-tracks", storageKey: "banido_separate_tracks", preserveDefaultWhenUnset: true },
    { id: "chk-keep-all-tracks", storageKey: "banido_keep_all_tracks", preserveDefaultWhenUnset: false },
    { id: "chk-exact-cut", storageKey: "banido_exact_cut", preserveDefaultWhenUnset: false },
];

function _setupSidebarToggle() {
    const appLayout = document.getElementById("app-layout");
    const btnToggleSidebar = document.getElementById("btn-toggle-sidebar");
    if (!appLayout || !btnToggleSidebar) return;

    const applySidebarState = (collapsed) => {
        appLayout.classList.toggle("sidebar-collapsed", collapsed);
        btnToggleSidebar.setAttribute("aria-expanded", collapsed ? "false" : "true");
        btnToggleSidebar.title = collapsed ? "Mostrar menu lateral" : "Esconder menu lateral";
    };

    try {
        if (localStorage.getItem("banido_sidebar_collapsed") === "1") {
            applySidebarState(true);
        }
    } catch (_) {}

    btnToggleSidebar.addEventListener("click", () => {
        const nextCollapsed = !appLayout.classList.contains("sidebar-collapsed");
        applySidebarState(nextCollapsed);
        try {
            localStorage.setItem("banido_sidebar_collapsed", nextCollapsed ? "1" : "0");
        } catch (_) {}
    });
}

function _setupVideoSearchEvents() {
    document.getElementById("btn-refresh").addEventListener("click", () => loadVideos(true));

    const videoSearchInput = document.getElementById("video-search");
    if (!videoSearchInput) return;

    let videoSearchTimer = null;
    videoSearchInput.addEventListener("input", () => {
        clearTimeout(videoSearchTimer);
        videoSearchTimer = setTimeout(() => {
            videoSearchTimer = null;
            filterVideos();
        }, 150);
    });
}

function _handleGameContextEnter(e) {
    if (e.isComposing || e.keyCode === 229) return;
    if (e.key === "Enter") {
        e.preventDefault();
        saveVideoGameAndContext(true);
    }
}

function _setupGameAndContextEvents() {
    const gameInput = document.getElementById("custom-game-input");
    const ctxInput = document.getElementById("session-context-input");

    gameInput.addEventListener("input", () => {
        highlightMatchingGameChip(gameInput.value);
    });
    gameInput.addEventListener("keydown", _handleGameContextEnter);
    gameInput.addEventListener("change", () => {
        // Se escolheu um jogo do histórico que tem contexto padrão e o campo de contexto está vazio, sugere automaticamente
        const matchedGame = gameHistory.find(g => g.name.toLowerCase() === gameInput.value.trim().toLowerCase());
        if (matchedGame && matchedGame.default_context && !ctxInput.value.trim()) {
            ctxInput.value = matchedGame.default_context;
        }
        saveVideoGameAndContext(false);
    });

    ctxInput.addEventListener("keydown", _handleGameContextEnter);
    ctxInput.addEventListener("blur", () => {
        if (activeVideoId && (gameInput.value.trim() || ctxInput.value.trim())) {
            saveVideoGameAndContext(false);
        }
    });

    const btnSaveGame = document.getElementById("btn-save-game-context");
    if (btnSaveGame) {
        btnSaveGame.addEventListener("click", () => saveVideoGameAndContext(true));
    }
}

function _setupTranscriptAndManualCutEvents() {
    // Manual Cut & Transcript Explorer
    const btnManualCut = document.getElementById("btn-manual-cut-export");
    if (btnManualCut) {
        btnManualCut.addEventListener("click", exportManualCut);
    }

    setupBatchCutBar();
    document.getElementById("btn-manual-cut-preview")?.addEventListener("click", previewManualCut);

    const btnToggleTranscript = document.getElementById("btn-toggle-transcript");
    if (btnToggleTranscript) {
        btnToggleTranscript.addEventListener("click", () => {
            const body = document.getElementById("transcript-explorer-body");
            const opening = body.style.display === "none";
            body.style.display = opening ? "block" : "none";
            btnToggleTranscript.textContent = opening ? "Fechar busca" : "Abrir busca";
            btnToggleTranscript.setAttribute("aria-expanded", opening ? "true" : "false");
            if (opening) {
                renderTranscriptResults();
            } else if (typeof cancelScheduledTranscriptSearch === "function") {
                cancelScheduledTranscriptSearch();
            }
        });
    }

    const trSearch = document.getElementById("transcript-search-input");
    if (trSearch) {
        trSearch.addEventListener("input", scheduleTranscriptSearchRender);
    }
    const trSpeaker = document.getElementById("transcript-speaker-filter");
    if (trSpeaker) {
        trSpeaker.addEventListener("change", renderTranscriptResults);
    }
}

function _setupVoiceBankEvents() {
    document.getElementById("select-engine").addEventListener("change", () => {
        updateActiveModelDropdown();
    });

    document.getElementById("btn-rebuild-voice-bank")?.addEventListener("click", rebuildVoiceBank);
    document.getElementById("btn-rebuild-voice-bank-sidebar")?.addEventListener("click", rebuildVoiceBank);
    document.getElementById("btn-open-voice-cleanup")?.addEventListener("click", openVoiceCleanupModal);
    document.getElementById("btn-open-voice-cleanup-sidebar")?.addEventListener("click", openVoiceCleanupModal);
    document.getElementById("btn-close-voice-cleanup")?.addEventListener("click", closeVoiceCleanupModal);
    document.getElementById("btn-refresh-voice-cleanup")?.addEventListener("click", () => refreshVoiceCleanupPreview());
    document.getElementById("btn-execute-voice-cleanup")?.addEventListener("click", executeFriendVoiceCleanup);
}

function _setupPersistedCheckbox({ id, storageKey, preserveDefaultWhenUnset }) {
    const el = document.getElementById(id);
    if (!el) return;

    try {
        const saved = localStorage.getItem(storageKey);
        if (!preserveDefaultWhenUnset || saved !== null) {
            el.checked = saved === "1";
        }
    } catch (_) {}

    el.addEventListener("change", () => {
        try {
            localStorage.setItem(storageKey, el.checked ? "1" : "0");
        } catch (_) {}
    });
}

function _setupPersistedCheckboxes() {
    PERSISTED_CHECKBOXES.forEach(_setupPersistedCheckbox);
}

function _setupProcessingActionEvents() {
    document.getElementById("btn-start-process").addEventListener("click", startProcessing);
    document.getElementById("btn-normalize-audio").addEventListener("click", normalizeVideoAudio);
    document.getElementById("btn-remove-audio-backup")?.addEventListener("click", removeVideoAudioBackup);
    document.getElementById("btn-resume-paused")?.addEventListener("click", resumePausedProcessing);
    document.getElementById("btn-normalize-batch").addEventListener("click", toggleBatchAudioNormalize);
    document.getElementById("btn-reanalyze-ai").addEventListener("click", reanalyzeAiOnly);
    document.getElementById("btn-retry-ai-only").addEventListener("click", reanalyzeAiOnly);
    document.getElementById("btn-reset-process").addEventListener("click", resetProcessing);
    document.getElementById("btn-retry-process").addEventListener("click", () => resetProcessing(true));
    document.getElementById("btn-clear-google-key")?.addEventListener("click", () => clearSavedApiKey("google"));
    document.getElementById("btn-clear-nvidia-key")?.addEventListener("click", () => clearSavedApiKey("nvidia"));
    document.getElementById("btn-show-log-from-err").addEventListener("click", () => {
        const cc = document.getElementById("console-card");
        const co = document.getElementById("console-output");
        cc.style.display = "block";
        co.style.display = "block";
        document.getElementById("btn-toggle-console-body")?.setAttribute("aria-expanded", "true");
        scrollIntoViewRespectingMotion(cc);
    });
}

function _setupConsoleEvents() {
    // Console controls
    document.getElementById("btn-toggle-console-body").addEventListener("click", (e) => {
        const out = document.getElementById("console-output");
        const opening = out.style.display === "none";
        out.style.display = opening ? "block" : "none";
        e.currentTarget.setAttribute("aria-expanded", opening ? "true" : "false");
    });
    document.getElementById("btn-copy-log").addEventListener("click", (e) => {
        copyWithFeedback(e.currentTarget, lastRawLogText || "", { okLabel: "Log copiado!" });
    });
}

async function _handleCopyChaptersClick(e) {
    if (!activeVideoId) return;
    const btn = e.currentTarget;
    try {
        const res = await fetch(`/api/chapters/text/${activeVideoId}`);
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        await copyWithFeedback(btn, data.text, {
            okLabel: "Capítulos copiados!",
            extraNote: data.warning ? `Atenção: ${data.warning}` : "",
        });
    } catch (err) {
        showToast("Não foi possível copiar os capítulos: " + err.message, { kind: "error" });
    }
}

async function _handleSaveChaptersTxtClick() {
    if (!activeVideoId) return;
    try {
        const res = await fetch(`/api/chapters/export/${activeVideoId}`, { method: "POST" });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        showToast(
            `Arquivo salvo em: ${data.path}` + (data.warning ? ` — Atenção: ${data.warning}` : ""),
            { kind: data.warning ? "warn" : "ok", persistent: true }
        );
    } catch (err) {
        showToast("Não foi possível salvar os capítulos: " + err.message, { kind: "error" });
    }
}

function _setupChaptersAndClaudeEvents() {
    // Rename, Embed Chapters & YouTube
    document.getElementById("btn-apply-rename").addEventListener("click", applyRename);
    document.getElementById("btn-embed-chapters").addEventListener("click", embedChaptersIntoMkv);

    // C5: capítulos prontos para colar na descrição do YouTube
    document.getElementById("btn-copy-chapters")?.addEventListener("click", _handleCopyChaptersClick);
    document.getElementById("btn-save-chapters-txt")?.addEventListener("click", _handleSaveChaptersTxtClick);

    // Claude Web
    document.getElementById("btn-copy-claude-prompt").addEventListener("click", copyClaudePrompt);
    document.getElementById("btn-import-claude-response").addEventListener("click", importClaudeResponse);
}

function _setupHistoryModalEvents() {
    // History Modal
    const historyModal = document.getElementById("history-modal");
    document.getElementById("btn-open-history").addEventListener("click", openHistoryModal);
    document.getElementById("btn-topbar-history").addEventListener("click", openHistoryModal);
    document.getElementById("btn-refresh-history").addEventListener("click", () => loadHistoryList(true));
    document.getElementById("btn-close-history").addEventListener("click", () => {
        closeDialog(historyModal);
    });
    document.getElementById("btn-copy-history-log").addEventListener("click", (e) => {
        const txt = document.getElementById("history-log-viewer").innerText;
        copyWithFeedback(e.currentTarget, txt, { okLabel: "Copiado!" });
    });
}

function _bindSecretKeyToggle(btnId, inputId) {
    const btn = document.getElementById(btnId);
    const inp = document.getElementById(inputId);
    if (!btn || !inp) return;

    btn.setAttribute("aria-pressed", inp.type === "text" ? "true" : "false");
    btn.addEventListener("click", () => {
        const show = inp.type === "password";
        inp.type = show ? "text" : "password";
        btn.textContent = show ? "Esconder" : "Mostrar";
        btn.setAttribute("aria-pressed", show ? "true" : "false");
    });
}

function _setupSettingsModalEvents() {
    // Settings Modal
    const settingsModal = document.getElementById("settings-modal");
    document.getElementById("btn-open-settings").addEventListener("click", () => {
        loadSettings(false);
        openDialogModal(settingsModal);
    });
    document.getElementById("btn-close-settings").addEventListener("click", () => {
        closeDialog(settingsModal);
    });
    document.getElementById("btn-save-settings").addEventListener("click", saveSettings);

    _bindSecretKeyToggle("btn-toggle-google-key", "input-google-key");
    _bindSecretKeyToggle("btn-toggle-nvidia-key", "input-nvidia-key");

    document.getElementById("btn-test-google-key").addEventListener("click", () => testGoogleKey(true));
    document.getElementById("btn-test-nvidia-key").addEventListener("click", () => testNvidiaKey(true));
}

function setupEventListeners() {
    _setupSidebarToggle();
    _setupVideoSearchEvents();
    _setupGameAndContextEvents();
    _setupTranscriptAndManualCutEvents();
    _setupVoiceBankEvents();
    _setupPersistedCheckboxes();
    _setupProcessingActionEvents();
    _setupConsoleEvents();
    _setupChaptersAndClaudeEvents();
    _setupHistoryModalEvents();
    _setupSettingsModalEvents();
}
