// =========================================================================
// CONFIGURAÇÕES E CHAVES DE API (DIÁLOGO UNIFICADO COM ABAS)
// =========================================================================

let _generalSettingsBaseline = {
    google_model: "",
    nvidia_model: "",
};
let _settingsDialogInitialized = false;
let _settingsSaveInProgress = false;

const _SETTINGS_TAB_META = [
    { id: "general", label: "Geral e IA" },
    { id: "notify", label: "Avisos e Glossário" },
    { id: "templates", label: "Modelos de descrição" },
    { id: "env", label: "Pastas e Transcrição" },
    { id: "backup", label: "Backup" },
];

function _getGeneralDirtyCount() {
    const googleInput = document.getElementById("input-google-key");
    const nvidiaInput = document.getElementById("input-nvidia-key");
    const googleModelSelect = document.getElementById("select-google-default-model");
    const nvidiaModelSelect = document.getElementById("select-nvidia-default-model");
    let count = 0;
    if (googleInput && googleInput.value.trim()) count += 1;
    if (nvidiaInput && nvidiaInput.value.trim()) count += 1;
    if (googleModelSelect && _generalSettingsBaseline.google_model && googleModelSelect.value !== _generalSettingsBaseline.google_model) {
        count += 1;
    }
    if (nvidiaModelSelect && _generalSettingsBaseline.nvidia_model && nvidiaModelSelect.value !== _generalSettingsBaseline.nvidia_model) {
        count += 1;
    }
    return count;
}

function getSettingsDirtyReport() {
    const counts = {
        general: _getGeneralDirtyCount(),
        notify: (window.BanidoNotifySettings?.getDirtyCount?.() || 0) + (window.BanidoGlossarySettings?.getDirtyCount?.() || 0),
        templates: window.BanidoDescriptionTemplatesSettings?.getDirtyCount?.() || 0,
        env: window.BanidoEnvSettings?.getDirtyCount?.() || 0,
        backup: window.BanidoBackupSettings?.getDirtyCount?.() || 0,
    };
    const dirtyTabs = _SETTINGS_TAB_META.filter(t => counts[t.id] > 0);
    const total = Object.values(counts).reduce((acc, n) => acc + n, 0);
    return { counts, dirtyTabs, total };
}

function hasUnsavedSettingsChanges() {
    return getSettingsDirtyReport().total > 0;
}

function updateSettingsDirtyState() {
    const report = getSettingsDirtyReport();
    _SETTINGS_TAB_META.forEach(tab => {
        const badge = document.querySelector(`[data-dirty-for="${tab.id}"]`);
        if (badge) badge.hidden = report.counts[tab.id] === 0;
    });

    const summaryEl = document.getElementById("settings-dirty-summary");
    if (summaryEl) {
        if (report.total === 0) {
            summaryEl.textContent = "Nenhuma alteração pendente";
            summaryEl.classList.remove("is-dirty");
        } else {
            const label = report.total === 1 ? "1 alteração não salva" : `${report.total} alterações não salvas`;
            const tabNames = report.dirtyTabs.map(t => t.label).join(", ");
            summaryEl.textContent = `${label} (${tabNames})`;
            summaryEl.classList.add("is-dirty");
        }
    }

    const restartNotice = document.getElementById("settings-restart-notice");
    if (restartNotice) {
        const defaultMsg = "Alterações em Pastas e Transcrição exigem reiniciar o programa ao salvar.";
        const noticeMsg = restartNotice.dataset?.message
            || (restartNotice.textContent && restartNotice.textContent.trim())
            || defaultMsg;
        if (restartNotice.dataset && !restartNotice.dataset.message) {
            restartNotice.dataset.message = noticeMsg;
        }
        if (typeof revealLiveRegion === "function") {
            revealLiveRegion(restartNotice, report.counts.env > 0 ? noticeMsg : "", { role: "status" });
        } else {
            restartNotice.hidden = report.counts.env === 0;
        }
    }

    const discardBtn = document.getElementById("btn-discard-settings");
    if (discardBtn) {
        discardBtn.disabled = report.total === 0 || _settingsSaveInProgress;
    }
}

function switchSettingsTab(tabId) {
    const tabs = Array.from(document.querySelectorAll("#settings-modal .settings-nav-item[data-settings-tab]"));
    const targetTabId = tabs.some(btn => btn.dataset.settingsTab === tabId) ? tabId : "general";
    tabs.forEach(btn => {
        const active = btn.dataset.settingsTab === targetTabId;
        btn.setAttribute("aria-selected", active ? "true" : "false");
        btn.setAttribute("tabindex", active ? "0" : "-1");
        const panelId = btn.getAttribute("aria-controls");
        const panel = panelId ? document.getElementById(panelId) : null;
        if (panel) panel.hidden = !active;
    });
    const contentPane = document.getElementById("settings-content-pane");
    if (contentPane) contentPane.scrollTop = 0;
}

function initSettingsDialog() {
    if (_settingsDialogInitialized) return;
    const modal = document.getElementById("settings-modal");
    if (!modal) return;
    _settingsDialogInitialized = true;

    const tabs = Array.from(modal.querySelectorAll(".settings-nav-item[data-settings-tab]"));
    tabs.forEach((btn, idx) => {
        btn.addEventListener("click", () => switchSettingsTab(btn.dataset.settingsTab));
        btn.addEventListener("keydown", (e) => {
            if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
            e.preventDefault();
            let nextIdx = idx;
            if (e.key === "ArrowDown") nextIdx = (idx + 1) % tabs.length;
            else if (e.key === "ArrowUp") nextIdx = (idx - 1 + tabs.length) % tabs.length;
            else if (e.key === "Home") nextIdx = 0;
            else if (e.key === "End") nextIdx = tabs.length - 1;
            const target = tabs[nextIdx];
            if (target) {
                switchSettingsTab(target.dataset.settingsTab);
                target.focus();
            }
        });
    });

    const onGeneralEdit = () => updateSettingsDirtyState();
    ["input-google-key", "input-nvidia-key"].forEach(id => {
        document.getElementById(id)?.addEventListener("input", onGeneralEdit);
    });
    ["select-google-default-model", "select-nvidia-default-model"].forEach(id => {
        document.getElementById(id)?.addEventListener("change", onGeneralEdit);
    });
}

async function openSettingsModal(initialTab = "general") {
    initSettingsDialog();
    const modal = document.getElementById("settings-modal");
    if (!modal) return;
    switchSettingsTab(initialTab);
    showInlineFeedback("settings-global-feedback", "");
    const saveBtn = document.getElementById("btn-save-settings");
    if (saveBtn) {
        saveBtn.hidden = false;
        saveBtn.disabled = false;
    }
    openDialogModal(modal);
    await Promise.all([
        loadSettings(false),
        window.BanidoNotifySettings?.load?.(),
        window.BanidoGlossarySettings?.load?.(),
        window.BanidoDescriptionTemplatesSettings?.load?.(),
        window.BanidoEnvSettings?.load?.(),
        window.BanidoBackupSettings?.load?.(),
    ]);
    updateSettingsDirtyState();
}

function discardSettingsChanges() {
    if (!hasUnsavedSettingsChanges()) return;
    const googleInput = document.getElementById("input-google-key");
    const nvidiaInput = document.getElementById("input-nvidia-key");
    const googleModelSelect = document.getElementById("select-google-default-model");
    const nvidiaModelSelect = document.getElementById("select-nvidia-default-model");
    if (googleInput) googleInput.value = "";
    if (nvidiaInput) nvidiaInput.value = "";
    if (googleModelSelect && _generalSettingsBaseline.google_model) {
        googleModelSelect.value = _generalSettingsBaseline.google_model;
    }
    if (nvidiaModelSelect && _generalSettingsBaseline.nvidia_model) {
        nvidiaModelSelect.value = _generalSettingsBaseline.nvidia_model;
    }
    window.BanidoNotifySettings?.reset?.();
    window.BanidoGlossarySettings?.reset?.();
    window.BanidoDescriptionTemplatesSettings?.reset?.();
    window.BanidoEnvSettings?.reset?.();
    window.BanidoBackupSettings?.reset?.();
    showInlineFeedback("settings-global-feedback", "Alterações descartadas.", "info");
    updateSettingsDirtyState();
}

async function requestCloseSettingsModal() {
    const modal = document.getElementById("settings-modal");
    if (!modal || !modal.open) return;
    if (hasUnsavedSettingsChanges()) {
        const confirmed = await confirmDialog({
            title: "Descartar alterações não salvas?",
            message: "Você tem alterações não salvas nas configurações. Deseja fechar mesmo assim e descartá-las?",
            confirmLabel: "Descartar e fechar",
            cancelLabel: "Continuar editando",
            danger: true,
        });
        if (!confirmed) return;
        discardSettingsChanges();
    }
    showInlineFeedback("settings-global-feedback", "");
    closeDialog(modal);
}

async function loadSettings(applyToActionBar = false) {
    try {
        if (!GOOGLE_MODELS.length || !NVIDIA_MODELS.length) await loadModelCatalog();
        const data = await apiJson("/api/settings");
        if (typeof dismissToast === "function") dismissToast("load-error-settings");
        const googleInput = document.getElementById("input-google-key");
        const nvidiaInput = document.getElementById("input-nvidia-key");
        const feedback = document.getElementById("google-key-feedback");
        const nvidiaFeedback = document.getElementById("nvidia-key-feedback");
        const googleModelSelect = document.getElementById("select-google-default-model");
        const nvidiaModelSelect = document.getElementById("select-nvidia-default-model");
        const engineSelect = document.getElementById("select-engine");

        const btnClearGoogle = document.getElementById("btn-clear-google-key");
        const btnClearNvidia = document.getElementById("btn-clear-nvidia-key");

        if (typeof data.separate_tracks_default === "boolean") {
            separateTracksServerDefault = data.separate_tracks_default;
            if (typeof syncSeparateTracksCheckbox === "function") {
                syncSeparateTracksCheckbox(separateTracksServerDefault);
            }
        }

        if (googleInput) {
            googleInput.value = "";
            if (data.has_google_api_key) {
                const mask = data.google_api_key_masked || "****";
                googleInput.placeholder = `Chave salva (${mask}) — digite nova para substituir`;
                if (feedback) feedback.innerHTML = `<span class="text-ok">Chave salva (${escapeHtml(mask)}).</span> Deixe o campo em branco para manter a atual.`;
                if (btnClearGoogle) btnClearGoogle.style.display = "inline-block";
            } else {
                googleInput.placeholder = "AIzaSy...";
                if (feedback) feedback.innerHTML = `Gratuita: entre em <a href="https://aistudio.google.com" target="_blank" rel="noopener">aistudio.google.com</a>, clique em “Get API key” e cole aqui.`;
                if (btnClearGoogle) btnClearGoogle.style.display = "none";
            }
        }

        if (nvidiaInput) {
            nvidiaInput.value = "";
            if (data.has_nvidia_api_key) {
                const mask = data.nvidia_api_key_masked || "****";
                nvidiaInput.placeholder = `Chave salva (${mask}) — digite nova para substituir`;
                if (nvidiaFeedback) {
                    nvidiaFeedback.innerHTML = `<span class="text-ok">Chave salva (${escapeHtml(mask)}).</span> Deixe o campo em branco para manter a atual.`;
                }
                if (btnClearNvidia) btnClearNvidia.style.display = "inline-block";
            } else {
                nvidiaInput.placeholder = "nvapi-...";
                if (nvidiaFeedback) {
                    nvidiaFeedback.innerHTML = `Alternativa ao Gemini, com modelos abertos na nuvem da NVIDIA.`;
                }
                if (btnClearNvidia) btnClearNvidia.style.display = "none";
            }
        }

        if (data.google_model && googleModelSelect && GOOGLE_MODELS.length) {
            const validG = GOOGLE_MODELS.some(m => m.value === data.google_model) ? data.google_model : GOOGLE_MODELS[0].value;
            googleModelSelect.value = validG;
        }
        if (data.nvidia_model && nvidiaModelSelect && NVIDIA_MODELS.length) {
            const validN = NVIDIA_MODELS.some(m => m.value === data.nvidia_model) ? data.nvidia_model : NVIDIA_MODELS[0].value;
            nvidiaModelSelect.value = validN;
        }

        _generalSettingsBaseline = {
            google_model: googleModelSelect ? googleModelSelect.value : (data.google_model || ""),
            nvidia_model: nvidiaModelSelect ? nvidiaModelSelect.value : (data.nvidia_model || ""),
        };

        if (applyToActionBar) {
            if (data.ai_provider && engineSelect) {
                engineSelect.value = data.ai_provider;
            }
            const curEngine = engineSelect ? engineSelect.value : "gemini";
            const preferred = curEngine === "nvidia" ? data.nvidia_model : data.google_model;
            updateActiveModelDropdown(preferred);
        }
        updateSettingsDirtyState();
    } catch (e) {
        console.error("Erro ao carregar configurações:", e);
        reportLoadError("settings", "as configurações", () => loadSettings(applyToActionBar));
    }
}

function _formatKeyTestError(data) {
    const info = data && data.error_info && typeof data.error_info === "object" ? data.error_info : null;
    if (info) {
        const parts = [info.what, info.todo].filter(p => typeof p === "string" && p.trim());
        if (parts.length) return parts.join(" ");
    }
    if (data && typeof data.error === "string" && data.error.trim()) {
        return data.error.trim();
    }
    return "Não foi possível validar a chave agora. Tente novamente.";
}

async function testGoogleKey(_showAlert = true) {
    await withButtonBusy("#btn-test-google-key", async () => {
        const key = document.getElementById("input-google-key").value.trim();
        const model = document.getElementById("select-google-default-model").value;
        const feedback = document.getElementById("google-key-feedback");
        feedback.textContent = `Testando a chave no modelo ${model}...`;

        try {
            const data = await apiJson("/api/test-google-key", {
                method: "POST",
                body: { key: key, model: model }
            });
            if (data.success) {
                feedback.innerHTML = `<span class="text-ok">A chave funciona (modelo ${escapeHtml(data.model)}).</span>`;
            } else {
                const errorMsg = _formatKeyTestError(data);
                const modelLabel = data.model || model;
                feedback.innerHTML = `<span class="text-error">A chave não funcionou no modelo ${escapeHtml(modelLabel)}: ${escapeHtml(errorMsg)}</span>`;
            }
        } catch (e) {
            feedback.innerHTML = `<span class="text-error">Erro ao testar: ${escapeHtml(formatApiError(e))}</span>`;
        }
    }, { label: "Testando..." });
}

async function testNvidiaKey(_showAlert = true) {
    await withButtonBusy("#btn-test-nvidia-key", async () => {
        const key = document.getElementById("input-nvidia-key").value.trim();
        const model = document.getElementById("select-nvidia-default-model").value;
        const feedback = document.getElementById("nvidia-key-feedback");
        feedback.textContent = `Testando a chave no modelo ${model}...`;

        try {
            const data = await apiJson("/api/test-nvidia-key", {
                method: "POST",
                body: { key: key, model: model }
            });
            if (data.success) {
                feedback.innerHTML = `<span class="text-ok">A chave funciona (modelo ${escapeHtml(data.model)}).</span>`;
            } else {
                const errorMsg = _formatKeyTestError(data);
                const modelLabel = data.model || model;
                feedback.innerHTML = `<span class="text-error">A chave não funcionou no modelo ${escapeHtml(modelLabel)}: ${escapeHtml(errorMsg)}</span>`;
            }
        } catch (e) {
            feedback.innerHTML = `<span class="text-error">Erro ao testar: ${escapeHtml(formatApiError(e))}</span>`;
        }
    }, { label: "Testando..." });
}

async function clearSavedApiKey(provider) {
    const label = provider === "google" ? "Google Gemini" : "NVIDIA NIM";
    if (!(await confirmDialog({
        title: "Remover chave de API",
        message: `Deseja remover a chave de API salva do ${label}?`,
        confirmLabel: "Remover",
        danger: true,
    }))) return;
    const clearBtnSelector = provider === "google" ? "#btn-clear-google-key" : "#btn-clear-nvidia-key";
    const testBtnSelector = provider === "google" ? "#btn-test-google-key" : "#btn-test-nvidia-key";
    await withButtonBusy(clearBtnSelector, async () => {
        const googleModel = document.getElementById("select-google-default-model").value;
        const nvidiaModel = document.getElementById("select-nvidia-default-model").value;
        const aiProvider = document.getElementById("select-engine").value || "gemini";
        showInlineFeedback("settings-global-feedback", "");
        try {
            await apiJson("/api/settings", {
                method: "POST",
                body: {
                    clear_google_key: provider === "google",
                    clear_nvidia_key: provider === "nvidia",
                    ai_provider: aiProvider,
                    google_model: googleModel,
                    nvidia_model: nvidiaModel
                }
            });
            await loadModelCatalog(true);
            await loadSettings(false);
            const fbId = provider === "google" ? "google-key-feedback" : "nvidia-key-feedback";
            const fb = document.getElementById(fbId);
            if (fb) fb.innerHTML = `<span class="text-ok">Chave do ${escapeHtml(label)} removida com sucesso.</span>`;
            showInlineFeedback("settings-global-feedback", `Chave do ${label} removida com sucesso.`, "ok");
        } catch (e) {
            showInlineFeedback("settings-global-feedback", "Erro ao remover chave: " + formatApiError(e), "error");
        }
    }, {
        label: "Removendo...",
        relatedButtons: [testBtnSelector],
    });
}

async function _saveGeneralSettingsSection() {
    const googleKey = document.getElementById("input-google-key")?.value.trim() || "";
    const nvidiaKey = document.getElementById("input-nvidia-key")?.value.trim() || "";
    const googleModel = document.getElementById("select-google-default-model")?.value || "";
    const nvidiaModel = document.getElementById("select-nvidia-default-model")?.value || "";
    const aiProvider = document.getElementById("select-engine")?.value || "gemini";

    const payload = {
        ai_provider: aiProvider,
        google_model: googleModel,
        nvidia_model: nvidiaModel
    };
    if (googleKey) payload.google_api_key = googleKey;
    if (nvidiaKey) payload.nvidia_api_key = nvidiaKey;

    try {
        await apiJson("/api/settings", {
            method: "POST",
            body: payload
        });
        if (googleKey || nvidiaKey) {
            await loadModelCatalog(true);
        }
        await loadSettings(false);
        const preferred = aiProvider === "nvidia" ? nvidiaModel : googleModel;
        updateActiveModelDropdown(preferred);
        return { ok: true };
    } catch (e) {
        return { ok: false, message: formatApiError(e) };
    }
}

async function saveSettings() {
    if (_settingsSaveInProgress) return;
    const report = getSettingsDirtyReport();
    if (report.total === 0) {
        showInlineFeedback("settings-global-feedback", "Nenhuma alteração pendente para salvar.", "info");
        return;
    }

    const saveBtn = document.getElementById("btn-save-settings");
    const discardBtn = document.getElementById("btn-discard-settings");
    _settingsSaveInProgress = true;
    if (saveBtn) saveBtn.disabled = true;
    if (discardBtn) discardBtn.disabled = true;
    showInlineFeedback("settings-global-feedback", "Salvando alterações...", "info");

    const errors = [];
    let restartNeeded = false;
    let restartSupported = false;

    try {
        if (report.counts.general > 0) {
            const r = await _saveGeneralSettingsSection();
            if (!r.ok) errors.push({ tab: "general", label: "Geral e IA", message: r.message });
        }

        if (window.BanidoNotifySettings?.hasChanges?.()) {
            const r = await window.BanidoNotifySettings.save();
            if (!r.ok) errors.push({ tab: "notify", label: "Avisos e Glossário", message: r.message });
        }

        if (window.BanidoGlossarySettings?.hasChanges?.()) {
            const r = await window.BanidoGlossarySettings.save();
            if (!r.ok) errors.push({ tab: "notify", label: "Avisos e Glossário", message: r.message });
        }

        if (window.BanidoDescriptionTemplatesSettings?.hasChanges?.()) {
            const r = await window.BanidoDescriptionTemplatesSettings.save();
            if (!r.ok) errors.push({ tab: "templates", label: "Modelos de descrição", message: r.message });
        }

        if (window.BanidoBackupSettings?.hasChanges?.()) {
            const r = await window.BanidoBackupSettings.saveFolder();
            if (!r.ok) errors.push({ tab: "backup", label: "Backup", message: r.message });
        }

        if (errors.length === 0 && window.BanidoEnvSettings?.hasChanges?.()) {
            const r = await window.BanidoEnvSettings.save(false);
            if (!r.ok) {
                errors.push({ tab: "env", label: "Pastas e Transcrição", message: r.message });
            } else {
                restartNeeded = Boolean(r.restart_needed);
                restartSupported = Boolean(r.restart_supported);
            }
        }

        updateSettingsDirtyState();

        if (errors.length > 0) {
            const first = errors[0];
            switchSettingsTab(first.tab);
            const summary = errors.length === 1
                ? `Erro em ${first.label}: ${first.message}`
                : `Corrija os erros em ${Array.from(new Set(errors.map(e => e.label))).join(", ")}.`;
            showInlineFeedback("settings-global-feedback", summary, "error");
            return;
        }

        if (restartNeeded) {
            if (restartSupported) {
                showInlineFeedback(
                    "settings-global-feedback",
                    "Alterações salvas. Reiniciando o programa para aplicar... (alguns segundos)",
                    "ok"
                );
                await apiJson("/api/update/restart", "POST");
                waitForServerAndReload(120000, () => {
                    showInlineFeedback(
                        "settings-global-feedback",
                        "O programa não voltou a tempo. Abra o Banido Studio de novo pelo atalho.",
                        "error"
                    );
                    if (saveBtn) saveBtn.disabled = false;
                });
                return;
            }
            showInlineFeedback(
                "settings-global-feedback",
                "Alterações salvas. Feche a janela do programa e abra o Banido Studio de novo pelo atalho para aplicar.",
                "ok"
            );
            if (saveBtn) saveBtn.hidden = true;
            return;
        }

        closeDialog(document.getElementById("settings-modal"));
        showToast("Alterações salvas com sucesso!", { kind: "ok" });
    } catch (e) {
        showInlineFeedback("settings-global-feedback", "Erro ao salvar configurações: " + formatApiError(e), "error");
    } finally {
        _settingsSaveInProgress = false;
        if (saveBtn && !saveBtn.hidden) saveBtn.disabled = false;
        updateSettingsDirtyState();
    }
}

window.BanidoSettings = {
    open: openSettingsModal,
    requestClose: requestCloseSettingsModal,
    switchTab: switchSettingsTab,
    updateDirtyState: updateSettingsDirtyState,
    hasUnsavedChanges: hasUnsavedSettingsChanges,
};

async function removeVideoAudioBackup() {
    if (!activeVideoId) return;
    if (!(await confirmDialog({
        title: "Remover cópia do áudio original",
        message: "Remover a cópia do áudio original deste vídeo?\n\nA imagem e as demais faixas não são refeitas, então a qualidade não muda. Só faça isso depois de conferir que o volume ficou bom.",
        confirmLabel: "Remover cópia",
        danger: true,
    }))) {
        return;
    }
    const btn = document.getElementById("btn-remove-audio-backup");
    const origTxt = btn ? btn.textContent : "";
    try {
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Removendo...";
        }
        const data = await apiJson(`/api/audio/remove-backup/${activeVideoId}`, { method: "POST" });
        showToast(data.message || "Backup removido com sucesso.", { kind: "ok" });
        if (btn && !data.skipped) btn.style.display = "none";
        await loadVideos(false);
    } catch (e) {
        showToast("Não foi possível remover a cópia do áudio original: " + formatApiError(e), { kind: "error" });
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = origTxt;
        }
    }
}

async function resumePausedProcessing() {
    if (!activeVideoId) return;
    const btn = document.getElementById("btn-resume-paused");
    try {
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Retomando...";
        }
        await apiJson(`/api/process/${activeVideoId}/resume-override`, { method: "POST" });
        if (btn) btn.style.display = "none";
    } catch (e) {
        showToast("Não foi possível retomar o processamento: " + formatApiError(e), { kind: "error" });
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.textContent = "Continuar mesmo assim";
        }
    }
}
