const SEPARATE_TRACKS_OVERRIDE_KEY = "banido_separate_tracks_override";

function _readSeparateTracksOverride() {
    if (typeof sessionStorage === "undefined") return null;
    try {
        const val = sessionStorage.getItem(SEPARATE_TRACKS_OVERRIDE_KEY);
        if (val === "1") return true;
        if (val === "0") return false;
    } catch (_) { /* falha ignorada */ }
    return null;
}

function _writeSeparateTracksOverride(value) {
    if (typeof sessionStorage === "undefined") return;
    try {
        if (value === null || value === undefined) {
            sessionStorage.removeItem(SEPARATE_TRACKS_OVERRIDE_KEY);
        } else {
            sessionStorage.setItem(SEPARATE_TRACKS_OVERRIDE_KEY, value ? "1" : "0");
        }
    } catch (_) { /* falha ignorada */ }
}

function syncSeparateTracksCheckbox(serverDefault) {
    const chk = document.getElementById("chk-separate-tracks");
    if (!chk) return;
    const override = _readSeparateTracksOverride();
    if (override !== null) {
        chk.checked = override;
        return;
    }
    if (typeof serverDefault === "boolean") {
        chk.checked = serverDefault;
    }
}

function getSeparateTracksRequestValue() {
    const sepEl = document.getElementById("chk-separate-tracks");
    if (!sepEl) return null;
    const checked = Boolean(sepEl.checked);
    const serverDefault = typeof separateTracksServerDefault === "boolean" ? separateTracksServerDefault : null;
    if (serverDefault !== null) {
        return checked === serverDefault ? null : checked;
    }
    return _readSeparateTracksOverride();
}

function _setupSidebarToggle() {
    const appLayout = document.getElementById("app-layout");
    const btnToggleSidebar = document.getElementById("btn-toggle-sidebar");
    if (appLayout && btnToggleSidebar) {
        const applySidebarState = (collapsed) => {
            appLayout.classList.toggle("sidebar-collapsed", collapsed);
            btnToggleSidebar.setAttribute("aria-expanded", collapsed ? "false" : "true");
            btnToggleSidebar.title = collapsed ? "Mostrar menu lateral" : "Esconder menu lateral";
        };
        try {
            if (localStorage.getItem("banido_sidebar_collapsed") === "1") {
                applySidebarState(true);
            }
        } catch (_) { /* armazenamento local indisponível */ }
        btnToggleSidebar.addEventListener("click", () => {
            const nextCollapsed = !appLayout.classList.contains("sidebar-collapsed");
            applySidebarState(nextCollapsed);
            try {
                localStorage.setItem("banido_sidebar_collapsed", nextCollapsed ? "1" : "0");
            } catch (_) { /* armazenamento local indisponível */ }
        });
    }
}

function _setupVideoSearch() {
    document.getElementById("btn-refresh").addEventListener("click", () => loadVideos(true));
    const videoSearchInput = document.getElementById("video-search");
    const btnClearVideoSearch = document.getElementById("btn-clear-video-search");
    const syncClearSearchBtn = () => {
        if (btnClearVideoSearch && videoSearchInput) {
            btnClearVideoSearch.hidden = !videoSearchInput.value;
        }
    };
    if (videoSearchInput) {
        let videoSearchTimer = null;
        syncClearSearchBtn();
        videoSearchInput.addEventListener("input", () => {
            syncClearSearchBtn();
            clearTimeout(videoSearchTimer);
            videoSearchTimer = setTimeout(() => {
                videoSearchTimer = null;
                filterVideos();
            }, 150);
        });
        if (btnClearVideoSearch) {
            btnClearVideoSearch.addEventListener("click", () => {
                clearTimeout(videoSearchTimer);
                videoSearchTimer = null;
                videoSearchInput.value = "";
                syncClearSearchBtn();
                filterVideos();
                if (typeof videoSearchInput.focus === "function") videoSearchInput.focus();
            });
        }
    }
    if (typeof setupSidebarFilters === "function") {
        setupSidebarFilters();
    }
}

function _setupGameContextListeners() {
    const gameInput = document.getElementById("custom-game-input");
    const ctxInput = document.getElementById("session-context-input");

    gameInput.addEventListener("input", () => {
        highlightMatchingGameChip(gameInput.value);
    });
    gameInput.addEventListener("keydown", (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Enter") {
            e.preventDefault();
            saveVideoGameAndContext(true);
        }
    });
    gameInput.addEventListener("change", () => {
        // Se escolheu um jogo do histórico que tem contexto padrão e o campo de contexto está vazio, sugere automaticamente
        const matchedGame = gameHistory.find(g => g.name.toLowerCase() === gameInput.value.trim().toLowerCase());
        if (matchedGame && matchedGame.default_context && !ctxInput.value.trim()) {
            ctxInput.value = matchedGame.default_context;
        }
        saveVideoGameAndContext(false);
    });

    ctxInput.addEventListener("keydown", (e) => {
        if (e.isComposing || e.keyCode === 229) return;
        if (e.key === "Enter") {
            e.preventDefault();
            saveVideoGameAndContext(true);
        }
    });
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

function _setupCutAndTranscriptListeners() {
    // Manual Cut & Transcript Explorer
    const btnManualCut = document.getElementById("btn-manual-cut-export");
    if (btnManualCut) {
        btnManualCut.addEventListener("click", exportManualCut);
    }

    if (typeof setupCutOptions === "function") {
        setupCutOptions();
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
        trSpeaker.addEventListener("change", () => renderTranscriptResults());
    }
    document.getElementById("btn-transcript-load-more")?.addEventListener("click", () => {
        if (typeof loadMoreTranscriptResults === "function") {
            loadMoreTranscriptResults();
        }
    });
    document.getElementById("btn-download-srt")?.addEventListener("click", () => {
        if (typeof downloadTranscriptFile === "function") {
            downloadTranscriptFile("srt");
        }
    });
    document.getElementById("btn-download-txt")?.addEventListener("click", () => {
        if (typeof downloadTranscriptFile === "function") {
            downloadTranscriptFile("txt");
        }
    });

    document.getElementById("select-engine").addEventListener("change", () => {
        updateActiveModelDropdown();
    });
}

function _setupVoiceListeners() {
    document.getElementById("btn-rebuild-voice-bank")?.addEventListener("click", rebuildVoiceBank);
    document.getElementById("btn-rebuild-voice-bank-sidebar")?.addEventListener("click", rebuildVoiceBank);
    if (typeof confirmAllSpeakers === "function") {
        document.getElementById("btn-confirm-all-speakers")?.addEventListener("click", confirmAllSpeakers);
    }
    document.getElementById("btn-open-voice-cleanup")?.addEventListener("click", openVoiceCleanupModal);
    document.getElementById("btn-open-voice-cleanup-sidebar")?.addEventListener("click", openVoiceCleanupModal);
    document.getElementById("btn-close-voice-cleanup")?.addEventListener("click", closeVoiceCleanupModal);
    document.getElementById("btn-refresh-voice-cleanup")?.addEventListener("click", () => refreshVoiceCleanupPreview());
    document.getElementById("btn-execute-voice-cleanup")?.addEventListener("click", executeFriendVoiceCleanup);
    if (typeof renameSelectedVoiceProfile === "function") {
        document.getElementById("btn-rename-voice-profile")?.addEventListener("click", renameSelectedVoiceProfile);
    }
    if (typeof mergeSelectedVoiceProfile === "function") {
        document.getElementById("btn-merge-voice-profile")?.addEventListener("click", mergeSelectedVoiceProfile);
    }
    if (typeof deleteSelectedVoiceProfile === "function") {
        document.getElementById("btn-delete-voice-profile")?.addEventListener("click", deleteSelectedVoiceProfile);
    }
}

function _setupProcessingOptions() {
    // Process, Normalize Audio & Cancel/Reset buttons
    const chkNormProcess = document.getElementById("chk-normalize-on-process");
    if (chkNormProcess) {
        try {
            chkNormProcess.checked = localStorage.getItem("banido_normalize_on_process") === "1";
        } catch (_) { /* armazenamento local indisponível */ }
        chkNormProcess.addEventListener("change", () => {
            try {
                localStorage.setItem("banido_normalize_on_process", chkNormProcess.checked ? "1" : "0");
            } catch (_) { /* armazenamento local indisponível */ }
        });
    }
    const chkSeparateTracks = document.getElementById("chk-separate-tracks");
    if (chkSeparateTracks) {
        syncSeparateTracksCheckbox(typeof separateTracksServerDefault === "boolean" ? separateTracksServerDefault : undefined);
        chkSeparateTracks.addEventListener("change", () => {
            const checked = Boolean(chkSeparateTracks.checked);
            if (typeof separateTracksServerDefault === "boolean" && checked === separateTracksServerDefault) {
                _writeSeparateTracksOverride(null);
            } else {
                _writeSeparateTracksOverride(checked);
            }
        });
    }
    const chkKeepTracks = document.getElementById("chk-keep-all-tracks");
    if (chkKeepTracks) {
        try {
            chkKeepTracks.checked = localStorage.getItem("banido_keep_all_tracks") === "1";
        } catch (_) { /* armazenamento local indisponível */ }
        chkKeepTracks.addEventListener("change", () => {
            try {
                localStorage.setItem("banido_keep_all_tracks", chkKeepTracks.checked ? "1" : "0");
            } catch (_) { /* armazenamento local indisponível */ }
        });
    }
    const chkExactCut = document.getElementById("chk-exact-cut");
    if (chkExactCut) {
        try {
            chkExactCut.checked = localStorage.getItem("banido_exact_cut") === "1";
        } catch (_) { /* armazenamento local indisponível */ }
        chkExactCut.addEventListener("change", () => {
            try {
                localStorage.setItem("banido_exact_cut", chkExactCut.checked ? "1" : "0");
            } catch (_) { /* armazenamento local indisponível */ }
        });
    }
}

function _setupProcessingButtons() {
    document.getElementById("btn-start-process").addEventListener("click", startProcessing);
    document.getElementById("btn-normalize-audio").addEventListener("click", normalizeVideoAudio);
    document.getElementById("btn-remove-audio-backup")?.addEventListener("click", removeVideoAudioBackup);
    document.getElementById("btn-resume-paused")?.addEventListener("click", resumePausedProcessing);
    document.getElementById("btn-normalize-batch").addEventListener("click", toggleBatchAudioNormalize);
    document.getElementById("btn-reanalyze-ai").addEventListener("click", reanalyzeAiOnly);
    document.getElementById("btn-summary-reanalyze-ai")?.addEventListener("click", reanalyzeAiOnly);
    document.getElementById("btn-toggle-setup")?.addEventListener("click", () => {
        if (typeof setSetupExpanded === "function") {
            const expanded = typeof isSetupExpandedForCompleted !== "undefined" ? isSetupExpandedForCompleted : false;
            setSetupExpanded(!expanded);
        }
    });
    document.getElementById("btn-summary-view-log")?.addEventListener("click", () => {
        if (typeof openTechnicalLog === "function") {
            openTechnicalLog();
        }
    });
    document.getElementById("btn-retry-ai-only").addEventListener("click", reanalyzeAiOnly);
    document.getElementById("btn-reset-process").addEventListener("click", resetProcessing);
    document.getElementById("btn-retry-now")?.addEventListener("click", startProcessing);
    document.getElementById("btn-retry-process").addEventListener("click", () => resetProcessing(true));
    document.getElementById("btn-clear-google-key")?.addEventListener("click", () => clearSavedApiKey("google"));
    document.getElementById("btn-clear-nvidia-key")?.addEventListener("click", () => clearSavedApiKey("nvidia"));
    document.getElementById("btn-show-log-from-err").addEventListener("click", () => {
        const cc = document.getElementById("console-card");
        const co = document.getElementById("console-output");
        if (cc) cc.style.display = "block";
        if (typeof setConsoleExpanded === "function") {
            setConsoleExpanded(true);
        } else {
            if (co) co.style.display = "block";
            document.getElementById("btn-toggle-console-body")?.setAttribute("aria-expanded", "true");
        }
        if (
            typeof activeVideoId !== "undefined" &&
            activeVideoId &&
            typeof fetchVideoLogs === "function" &&
            (typeof logsLoadedForVideoId === "undefined" || logsLoadedForVideoId !== activeVideoId)
        ) {
            fetchVideoLogs(activeVideoId, { forceLoad: true });
        }
        if (cc) scrollIntoViewRespectingMotion(cc);
    });
}

function _setupConsoleListeners() {
    // Console controls
    document.getElementById("btn-toggle-console-body").addEventListener("click", (e) => {
        const out = document.getElementById("console-output");
        const opening = out ? out.style.display === "none" : true;
        if (typeof setConsoleExpanded === "function") {
            setConsoleExpanded(opening);
        } else {
            if (out) out.style.display = opening ? "block" : "none";
            e.currentTarget.setAttribute("aria-expanded", opening ? "true" : "false");
        }
        if (
            opening &&
            typeof activeVideoId !== "undefined" &&
            activeVideoId &&
            typeof fetchVideoLogs === "function" &&
            (typeof logsLoadedForVideoId === "undefined" || logsLoadedForVideoId !== activeVideoId)
        ) {
            if (out) out.textContent = "Carregando log...";
            fetchVideoLogs(activeVideoId, { forceLoad: true });
        }
    });
    document.getElementById("btn-copy-log").addEventListener("click", (e) => {
        copyWithFeedback(e.currentTarget, lastRawLogText || "", { okLabel: "Log copiado!" });
    });
}

async function savePublishMetadata(options = {}) {
    if (!activeVideoId) return false;
    const reqVideoId = activeVideoId;
    const silent = Boolean(options && options.silent);
    const draft = typeof window.getPublishPackDraft === "function"
        ? window.getPublishPackDraft()
        : {
            title: (document.getElementById("custom-title-input")?.value || "").trim(),
            desc: document.getElementById("pack-desc")?.value || "",
            tags: document.getElementById("pack-tags")?.value || "",
            chapters: document.getElementById("pack-chapters")?.value || "",
        };

    if (typeof showInlineFeedback === "function") showInlineFeedback("pack-save-feedback", "");
    if (typeof window.setPublishPackSaving === "function") window.setPublishPackSaving(true, "Salvando...");
    try {
        const res = await apiJson(`/api/video/${reqVideoId}/publish-metadata`, {
            method: "PATCH",
            body: {
                title: draft.title,
                youtube_description: draft.desc,
                youtube_tags_csv: draft.tags,
                chapters_text: draft.chapters,
            },
        });
        if (String(reqVideoId) !== String(activeVideoId)) return false;
        const cur = typeof allVideos !== "undefined" && Array.isArray(allVideos)
            ? allVideos.find(v => String(v.id) === String(reqVideoId))
            : null;
        if (cur) {
            cur.chosen_title = res.chosen_title;
            if (cur.data && typeof cur.data === "object") {
                cur.data.youtube_description = res.youtube_description;
                cur.data.youtube_tags_csv = res.youtube_tags_csv;
                cur.data.chapters = res.chapters;
            }
        }
        if (typeof window.markPublishPackSaved === "function") {
            window.markPublishPackSaved(res);
        }
        if (typeof renderChapters === "function" && Array.isArray(res.chapters)) {
            renderChapters(res.chapters);
        }
        if (typeof refreshMetadataValidation === "function") {
            refreshMetadataValidation(reqVideoId);
        }
        if (!silent) {
            if (typeof showInlineFeedback === "function") {
                showInlineFeedback("pack-save-feedback", "Alterações salvas no vídeo.", "ok");
            }
            if (typeof showToast === "function") {
                showToast("Metadados de publicação salvos no vídeo.", { kind: "ok" });
            }
        }
        return true;
    } catch (err) {
        const msg = "Não foi possível salvar as alterações: " + formatApiError(err);
        if (typeof window.setPublishPackSaving === "function") window.setPublishPackSaving(false);
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback("pack-save-feedback", msg, "error");
        }
        if (typeof showToast === "function") {
            showToast(msg, { kind: "error" });
        }
        return false;
    }
}

async function restoreOriginalPublishMetadata() {
    if (!activeVideoId) return;
    const reqVideoId = activeVideoId;
    if (typeof showInlineFeedback === "function") showInlineFeedback("pack-save-feedback", "");
    if (typeof window.setPublishPackSaving === "function") window.setPublishPackSaving(true, "Restaurando...");
    try {
        const res = await apiJson(`/api/video/${reqVideoId}/publish-metadata`, {
            method: "PATCH",
            body: { restore_original: true },
        });
        if (String(reqVideoId) !== String(activeVideoId)) return;
        const cur = typeof allVideos !== "undefined" && Array.isArray(allVideos)
            ? allVideos.find(v => String(v.id) === String(reqVideoId))
            : null;
        if (cur) {
            cur.chosen_title = res.chosen_title;
            if (cur.data && typeof cur.data === "object") {
                cur.data.youtube_description = res.youtube_description;
                cur.data.youtube_tags_csv = res.youtube_tags_csv;
                cur.data.chapters = res.chapters;
            }
        }
        if (typeof window.markPublishPackSaved === "function") {
            window.markPublishPackSaved(res);
        }
        if (typeof renderChapters === "function" && Array.isArray(res.chapters)) {
            renderChapters(res.chapters);
        }
        if (typeof refreshMetadataValidation === "function") {
            refreshMetadataValidation(reqVideoId);
        }
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback("pack-save-feedback", "Texto original da IA restaurado.", "ok");
        }
        if (typeof showToast === "function") {
            showToast("Metadados originais da IA restaurados.", { kind: "ok" });
        }
    } catch (err) {
        const msg = "Não foi possível restaurar o original: " + formatApiError(err);
        if (typeof window.setPublishPackSaving === "function") window.setPublishPackSaving(false);
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback("pack-save-feedback", msg, "error");
        }
        if (typeof showToast === "function") {
            showToast(msg, { kind: "error" });
        }
    }
}

function _setupPublishListeners() {
    // Rename, Embed Chapters & YouTube
    document.getElementById("btn-apply-rename").addEventListener("click", applyRename);
    document.getElementById("btn-embed-chapters").addEventListener("click", embedChaptersIntoMkv);
    document.getElementById("btn-save-publish")?.addEventListener("click", () => savePublishMetadata());
    document.getElementById("btn-restore-publish-original")?.addEventListener("click", restoreOriginalPublishMetadata);

    // C5: capítulos prontos para colar na descrição do YouTube (usa rascunho atual quando disponível)
    document.getElementById("btn-copy-chapters")?.addEventListener("click", async (e) => {
        if (!activeVideoId) return;
        const btn = e.currentTarget;
        const localChapters = (document.getElementById("pack-chapters")?.value || "").trim();
        if (localChapters) {
            const count = localChapters.split(/\r?\n/).filter(line => line.trim().length > 0).length;
            const warning = count < 3
                ? "O YouTube só cria capítulos com 3 ou mais marcações; esta lista tem menos que isso."
                : "";
            await copyWithFeedback(btn, localChapters, {
                okLabel: "Capítulos copiados!",
                extraNote: warning ? `Atenção: ${warning}` : "",
            });
            return;
        }
        try {
            const data = await apiJson(`/api/chapters/text/${activeVideoId}`);
            await copyWithFeedback(btn, data.text, {
                okLabel: "Capítulos copiados!",
                extraNote: data.warning ? `Atenção: ${data.warning}` : "",
            });
        } catch (err) {
            showToast("Não foi possível copiar os capítulos: " + formatApiError(err), { kind: "error" });
        }
    });
    document.getElementById("btn-save-chapters-txt")?.addEventListener("click", async () => {
        if (!activeVideoId) return;
        if (typeof window.hasUnsavedPublishChanges === "function" && window.hasUnsavedPublishChanges()) {
            const savedOk = await savePublishMetadata({ silent: true });
            if (!savedOk) return;
        }
        try {
            const data = await apiJson(`/api/chapters/export/${activeVideoId}`, { method: "POST" });
            showToast(
                `Arquivo salvo em: ${data.path}` + (data.warning ? ` — Atenção: ${data.warning}` : ""),
                { kind: data.warning ? "warn" : "ok", persistent: true }
            );
        } catch (err) {
            showToast("Não foi possível salvar os capítulos: " + formatApiError(err), { kind: "error" });
        }
    });

    // Claude Web
    document.getElementById("btn-copy-claude-prompt").addEventListener("click", copyClaudePrompt);
    document.getElementById("btn-import-claude-response").addEventListener("click", importClaudeResponse);
}

function _setupHistoryListeners() {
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

function _setupSettingsListeners() {
    // Settings Modal
    const settingsModal = document.getElementById("settings-modal");
    document.getElementById("btn-open-settings").addEventListener("click", () => {
        if (typeof openSettingsModal === "function") {
            openSettingsModal();
        } else {
            loadSettings(false);
            openDialogModal(settingsModal);
        }
    });
    document.getElementById("btn-close-settings").addEventListener("click", () => {
        if (typeof requestCloseSettingsModal === "function") {
            requestCloseSettingsModal();
        } else {
            closeDialog(settingsModal);
        }
    });
    document.getElementById("btn-discard-settings")?.addEventListener("click", () => {
        if (typeof discardSettingsChanges === "function") {
            discardSettingsChanges();
        }
    });
    document.getElementById("btn-save-settings").addEventListener("click", saveSettings);
    if (settingsModal && typeof settingsModal.addEventListener === "function") {
        settingsModal.addEventListener("cancel", (e) => {
            if (typeof hasUnsavedSettingsChanges === "function" && hasUnsavedSettingsChanges()) {
                e.preventDefault();
                e.stopImmediatePropagation();
                requestCloseSettingsModal();
            }
        });
    }
    if (typeof initSettingsDialog === "function") {
        initSettingsDialog();
    }

    const bindKeyToggle = (btnId, inputId) => {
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
    };
    bindKeyToggle("btn-toggle-google-key", "input-google-key");
    bindKeyToggle("btn-toggle-nvidia-key", "input-nvidia-key");

    document.getElementById("btn-test-google-key").addEventListener("click", () => testGoogleKey(true));
    document.getElementById("btn-test-nvidia-key").addEventListener("click", () => testNvidiaKey(true));
}

function setupEventListeners() {
    _setupSidebarToggle();
    _setupVideoSearch();
    _setupGameContextListeners();
    _setupCutAndTranscriptListeners();
    _setupVoiceListeners();
    _setupProcessingOptions();
    _setupProcessingButtons();
    _setupConsoleListeners();
    _setupPublishListeners();
    _setupHistoryListeners();
    _setupSettingsListeners();
}

