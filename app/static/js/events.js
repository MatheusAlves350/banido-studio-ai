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

function _setupSidebarToolsMenu() {
    const btn = document.getElementById("btn-sidebar-tools");
    const menu = document.getElementById("sidebar-tools-menu");
    if (!btn || !menu) return;

    const hasNativePopover = typeof supportsPopover === "function"
        ? supportsPopover()
        : (typeof HTMLElement !== "undefined" && Object.hasOwn(HTMLElement.prototype, "popover"));

    const isMenuOpen = () => {
        if (hasNativePopover && typeof menu.matches === "function") {
            try {
                return menu.matches(":popover-open");
            } catch (_) { /* fallback para classe .is-open */ }
        }
        return menu.classList.contains("is-open");
    };

    const positionMenu = () => {
        if (typeof btn.getBoundingClientRect !== "function" || typeof window === "undefined") return;
        const rect = btn.getBoundingClientRect();
        if (!rect || (!rect.width && !rect.height)) return;
        const gap = 6;
        const menuWidth = menu.offsetWidth || 212;
        const menuHeight = menu.offsetHeight || 152;
        const vw = window.innerWidth || 1280;
        const left = Math.max(8, Math.min(rect.right - menuWidth, vw - menuWidth - 8));
        const top = Math.max(8, rect.top - menuHeight - gap);
        menu.style.left = `${Math.round(left)}px`;
        menu.style.top = `${Math.round(top)}px`;
        menu.style.right = "auto";
        menu.style.bottom = "auto";
    };

    const syncExpanded = (open) => {
        btn.setAttribute("aria-expanded", open ? "true" : "false");
        if (open) positionMenu();
    };

    const closeMenu = ({ restoreFocus = false } = {}) => {
        if (hasNativePopover && typeof menu.hidePopover === "function") {
            try {
                if (isMenuOpen()) menu.hidePopover();
            } catch (_) { /* popover já fechado */ }
        } else {
            menu.classList.remove("is-open");
            syncExpanded(false);
        }
        if (restoreFocus && typeof btn.focus === "function") {
            btn.focus();
        }
    };

    if (typeof menu.addEventListener === "function") {
        menu.addEventListener("toggle", (e) => {
            const open = e && typeof e.newState === "string" ? e.newState === "open" : isMenuOpen();
            syncExpanded(open);
        });
        menu.addEventListener("click", (e) => {
            const target = e && e.target;
            const item = target && typeof target.closest === "function" ? target.closest('[role="menuitem"]') : null;
            if (item && !item.disabled) {
                closeMenu();
            }
        });
        menu.addEventListener("keydown", (e) => {
            if (!e) return;
            if (e.key === "Escape" && !hasNativePopover && isMenuOpen()) {
                e.preventDefault();
                closeMenu({ restoreFocus: true });
                return;
            }
            if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
            if (typeof menu.querySelectorAll !== "function") return;
            const items = Array.from(menu.querySelectorAll('[role="menuitem"]')).filter((el) => !el.disabled);
            if (!items.length) return;
            e.preventDefault();
            const currentIdx = items.indexOf(document.activeElement);
            let nextIdx = 0;
            if (e.key === "ArrowDown") {
                nextIdx = currentIdx < 0 ? 0 : (currentIdx + 1) % items.length;
            } else if (e.key === "ArrowUp") {
                nextIdx = currentIdx <= 0 ? items.length - 1 : currentIdx - 1;
            } else if (e.key === "End") {
                nextIdx = items.length - 1;
            }
            if (typeof items[nextIdx].focus === "function") {
                items[nextIdx].focus();
            }
        });
    }

    if (!hasNativePopover) {
        btn.addEventListener("click", () => {
            const nextOpen = !menu.classList.contains("is-open");
            menu.classList.toggle("is-open", nextOpen);
            syncExpanded(nextOpen);
        });
        if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
            document.addEventListener("click", (e) => {
                if (!isMenuOpen()) return;
                const target = e && e.target;
                if (btn.contains(target) || menu.contains(target)) return;
                closeMenu();
            });
        }
    }

    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
        window.addEventListener("resize", () => {
            if (isMenuOpen()) positionMenu();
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
    if (typeof setupNleExportBars === "function") {
        setupNleExportBars();
    }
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
    if (typeof ensureTranscriptIssueBindings === "function") {
        ensureTranscriptIssueBindings();
    }
    const trToggleReplace = document.getElementById("btn-toggle-transcript-replace");
    if (trToggleReplace) {
        trToggleReplace.addEventListener("click", () => {
            const replaceRow = document.getElementById("transcript-replace-row");
            if (typeof setTranscriptReplaceOpen === "function") {
                setTranscriptReplaceOpen(Boolean(replaceRow?.hidden));
            }
        });
    }
    document.getElementById("btn-transcript-replace-close")?.addEventListener("click", () => {
        if (typeof setTranscriptReplaceOpen === "function") {
            setTranscriptReplaceOpen(false, { restoreFocus: true });
        }
    });
    const trReplaceInput = document.getElementById("transcript-replace-input");
    if (trReplaceInput) {
        trReplaceInput.addEventListener("input", scheduleTranscriptSearchRender);
        trReplaceInput.addEventListener("keydown", (ev) => {
            if (ev.key === "Enter") {
                ev.preventDefault();
                if (typeof executeTranscriptReplaceAll === "function") {
                    executeTranscriptReplaceAll();
                }
            } else if (ev.key === "Escape") {
                ev.preventDefault();
                if (typeof setTranscriptReplaceOpen === "function") {
                    setTranscriptReplaceOpen(false, { restoreFocus: true });
                }
            }
        });
    }
    document.getElementById("transcript-replace-whole-word")?.addEventListener("change", () => renderTranscriptResults());
    document.getElementById("transcript-replace-case")?.addEventListener("change", () => renderTranscriptResults());
    document.getElementById("btn-transcript-replace-all")?.addEventListener("click", () => {
        if (typeof executeTranscriptReplaceAll === "function") {
            executeTranscriptReplaceAll();
        }
    });
    document.getElementById("btn-transcript-undo-batch")?.addEventListener("click", () => {
        if (typeof undoLastTranscriptBatch === "function") {
            undoLastTranscriptBatch();
        }
    });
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
    document.getElementById("btn-download-vtt")?.addEventListener("click", () => {
        if (typeof downloadTranscriptFile === "function") {
            downloadTranscriptFile("vtt");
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
    if (typeof confirmAllSpeakers === "function") {
        document.getElementById("btn-confirm-all-speakers")?.addEventListener("click", confirmAllSpeakers);
    }
    document.getElementById("btn-open-voice-cleanup")?.addEventListener("click", openVoiceCleanupModal);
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

function _setupPublishListeners() {
    // Rename, Embed Chapters & YouTube
    document.getElementById("btn-apply-rename").addEventListener("click", applyRename);
    document.getElementById("btn-embed-chapters").addEventListener("click", embedChaptersIntoMkv);

    // C5: capítulos prontos para colar na descrição do YouTube (usa o texto editado atual quando presente)
    document.getElementById("btn-copy-chapters")?.addEventListener("click", async (e) => {
        if (!activeVideoId) return;
        const btn = e.currentTarget;
        const chaptersEl = document.getElementById("pack-chapters");
        const draftText = chaptersEl ? chaptersEl.value.trim() : "";
        if (draftText) {
            const count = draftText.split(/\r?\n/).map(line => line.trim()).filter(Boolean).length;
            const warning = count < 3
                ? "O YouTube só cria capítulos com 3 ou mais marcações; esta lista tem menos que isso."
                : "";
            await copyWithFeedback(btn, draftText, {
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
    document.getElementById("btn-topbar-history")?.addEventListener("click", openHistoryModal);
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

    const bindKeyToggle = (btnId, inputId, resourceLabel = "") => {
        const btn = document.getElementById(btnId);
        const inp = document.getElementById(inputId);
        if (!btn || !inp) return;
        const syncToggleState = (shown) => {
            const visibleText = shown ? "Esconder" : "Mostrar";
            btn.textContent = visibleText;
            btn.setAttribute("aria-pressed", shown ? "true" : "false");
            if (resourceLabel) {
                const label = typeof composeAccessibleLabel === "function"
                    ? composeAccessibleLabel(visibleText, resourceLabel)
                    : `${visibleText} ${resourceLabel}`.trim();
                btn.setAttribute("aria-label", label);
            }
        };
        syncToggleState(inp.type === "text");
        btn.addEventListener("click", () => {
            const show = inp.type === "password";
            inp.type = show ? "text" : "password";
            syncToggleState(show);
        });
    };
    bindKeyToggle("btn-toggle-google-key", "input-google-key", "chave do Google Gemini");
    bindKeyToggle("btn-toggle-nvidia-key", "input-nvidia-key", "chave da NVIDIA NIM");

    document.getElementById("btn-test-google-key").addEventListener("click", () => testGoogleKey(true));
    document.getElementById("btn-test-nvidia-key").addEventListener("click", () => testNvidiaKey(true));
}

function setupEventListeners() {
    _setupSidebarToggle();
    _setupSidebarToolsMenu();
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

