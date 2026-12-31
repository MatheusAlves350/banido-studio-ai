let statusPollInFlight = null;
let batchStatusRenderSeq = 0;
let lastConnectionState = "connecting";

function _updateConnectionStatus(statusText, nextState, displayText, announceText) {
    if (statusText) {
        statusText.innerText = displayText;
    }
    if (nextState !== lastConnectionState) {
        lastConnectionState = nextState;
        const liveEl = document.getElementById("connection-status-live");
        if (liveEl) {
            liveEl.textContent = announceText;
        }
    }
}

function pollServerStatus() {
    if (statusPollInFlight) return statusPollInFlight;
    statusPollInFlight = (async () => {
        const statusText = document.getElementById("connection-status");
        const pulseDot = document.getElementById("server-pulse-dot");
        try {
            const st = await apiJson("/api/status");

            if (st.config) {
                studioConfig = { ...studioConfig, ...st.config };
                const obsLabel = document.getElementById("sidebar-obs-label");
                if (obsLabel && studioConfig.obs_dir) {
                    obsLabel.textContent = "Gravações";
                    obsLabel.title = studioConfig.obs_dir;
                }
                const gpuBadge = document.getElementById("badge-gpu-label");
                if (gpuBadge && studioConfig.gpu) {
                    gpuBadge.textContent = studioConfig.gpu;
                }
                const pathsBox = document.getElementById("instance-paths-info");
                if (pathsBox) {
                    pathsBox.innerHTML =
                        `<div><strong>Anfitrião:</strong> ${escapeHtml(studioConfig.host_name || "Host")} (${escapeHtml(studioConfig.group_name || "Banido Studio")})</div>` +
                        `<div><strong>Gravações (.mkv):</strong> ${escapeHtml(studioConfig.obs_dir || "")}</div>` +
                        `<div><strong>Cortes:</strong> ${escapeHtml(studioConfig.clips_dir || "")}</div>` +
                        `<div><strong>Banco de Vozes:</strong> ${escapeHtml(studioConfig.voice_bank_dir || "")}</div>` +
                        `<div><strong>Temporários:</strong> ${escapeHtml(studioConfig.temp_dir || "")}</div>`;
                }
            }

            const historyBadge = document.getElementById("history-count-badge");
            if (historyBadge) {
                historyBadge.innerText = st.total_jobs ?? 0;
            }

            isBatchAudioRunning = Boolean(st.batch_audio_active);
            const btnBatch = document.getElementById("btn-normalize-batch");
            const batchStatusEl = document.getElementById("batch-audio-status");
            if (btnBatch && batchStatusEl) {
                if (isBatchAudioRunning && st.batch_job) {
                    const bj = st.batch_job;
                    const bpct = Math.round((bj.progress_pct || 0) * 100);
                    btnBatch.innerText = `Cancelar ajuste em lote (${bpct}%)`;
                    btnBatch.classList.add("is-error");
                    btnBatch.classList.remove("is-ok");
                    const wasHidden = batchStatusEl.style.display === "none";
                    const bStep = bj.last_step || "Processando lote...";
                    const bEta = !bStep.startsWith("⏸️ Pausado") && typeof formatEta === "function" ? formatEta(bj.eta_sec) : "";
                    const bEtaSuffix = bEta ? ` • Restam ${bEta}` : "";
                    const nextText = `${bStep} (${formatDuration(bj.elapsed_sec)}${bEtaSuffix})`;
                    const seq = ++batchStatusRenderSeq;
                    batchStatusEl.style.display = "block";
                    if (wasHidden && typeof requestAnimationFrame === "function") {
                        batchStatusEl.innerText = "";
                        requestAnimationFrame(() => {
                            if (seq !== batchStatusRenderSeq || batchStatusEl.style.display === "none") return;
                            batchStatusEl.innerText = nextText;
                        });
                    } else {
                        batchStatusEl.innerText = nextText;
                    }
                    loadVideos(false);
                } else {
                    btnBatch.innerText = "Ajustar volume de todas";
                    btnBatch.classList.add("is-ok");
                    btnBatch.classList.remove("is-error");
                    batchStatusRenderSeq += 1;
                    batchStatusEl.style.display = "none";
                    batchStatusEl.innerText = "";
                    if (wasBatchAudioRunning) {
                        loadVideos(true);
                        if (activeVideoId) fetchVideoDetails(activeVideoId, true);
                    }
                }
            }
            wasBatchAudioRunning = isBatchAudioRunning;

            if (st.active_count > 0) {
                const j = st.active_jobs[0];
                if (pulseDot) {
                    pulseDot.style.backgroundColor = "var(--accent-gold)";
                    pulseDot.style.boxShadow = "0 0 10px var(--accent-gold)";
                }
                if (statusText) {
                    statusText.style.color = "var(--accent-gold)";
                }
                const jStep = j.last_step || "";
                const jEta = !jStep.startsWith("⏸️ Pausado") && typeof formatEta === "function" ? formatEta(j.eta_sec) : "";
                const jEtaSuffix = jEta ? ` • Restam ${jEta}` : "";
                _updateConnectionStatus(
                    statusText,
                    "processing",
                    `Processando (${formatDuration(j.elapsed_sec)}${jEtaSuffix})`,
                    "Processando"
                );
            } else {
                if (pulseDot) {
                    pulseDot.style.backgroundColor = "var(--success)";
                    pulseDot.style.boxShadow = "0 0 8px var(--success)";
                }
                if (statusText) {
                    statusText.style.color = "var(--text-secondary)";
                }
                _updateConnectionStatus(statusText, "ready", "Pronto", "Pronto");
            }

            if (typeof window !== "undefined" && typeof window.dispatchEvent === "function" && typeof CustomEvent === "function") {
                window.dispatchEvent(new CustomEvent("banido:status", { detail: st }));
            }
        } catch (e) {
            if (pulseDot) {
                pulseDot.style.backgroundColor = "var(--danger)";
                pulseDot.style.boxShadow = "0 0 10px var(--danger)";
            }
            if (statusText) {
                statusText.style.color = "var(--danger)";
            }
            _updateConnectionStatus(
                statusText,
                "disconnected",
                "Desconectado: abra o Banido Studio novamente",
                "Desconectado: abra o Banido Studio novamente"
            );
        } finally {
            statusPollInFlight = null;
        }
    })();
    return statusPollInFlight;
}

function updateActiveModelDropdown(preferredModel = null) {
    const engine = document.getElementById("select-engine").value;
    const modelSelect = document.getElementById("select-active-model");
    modelSelect.replaceChildren();

    if (engine === "gemini") {
        modelSelect.style.display = "inline-block";
        GOOGLE_MODELS.forEach(m => {
            const opt = document.createElement("option");
            opt.value = m.value;
            opt.textContent = m.label;
            modelSelect.appendChild(opt);
        });
        const fallbackGoogle = GOOGLE_MODELS.length ? GOOGLE_MODELS[0].value : "";
        const defaultGoogle = preferredModel || document.getElementById("select-google-default-model")?.value || fallbackGoogle;
        const validGoogle = GOOGLE_MODELS.some(m => m.value === defaultGoogle) ? defaultGoogle : fallbackGoogle;
        if (validGoogle) modelSelect.value = validGoogle;
    } else if (engine === "nvidia") {
        modelSelect.style.display = "inline-block";
        NVIDIA_MODELS.forEach(m => {
            const opt = document.createElement("option");
            opt.value = m.value;
            opt.textContent = m.label;
            modelSelect.appendChild(opt);
        });
        const fallbackNvidia = NVIDIA_MODELS.length ? NVIDIA_MODELS[0].value : "";
        const defaultNvidia = preferredModel || document.getElementById("select-nvidia-default-model")?.value || fallbackNvidia;
        const validNvidia = NVIDIA_MODELS.some(m => m.value === defaultNvidia) ? defaultNvidia : fallbackNvidia;
        if (validNvidia) modelSelect.value = validNvidia;
    } else if (engine === "ollama") {
        modelSelect.style.display = "inline-block";
        loadOllamaModels(preferredModel);
    } else {
        modelSelect.style.display = "none";
    }
    if (engine !== "ollama") {
        const hint = document.getElementById("ollama-status");
        if (hint) hint.textContent = "";
    }
}

async function loadOllamaModels(preferredModel = null) {
    const modelSelect = document.getElementById("select-active-model");
    const hint = document.getElementById("ollama-status");
    try {
        const d = await apiJson("/api/ollama/status");
        if (document.getElementById("select-engine").value !== "ollama") return;
        modelSelect.replaceChildren();
        if (!d.running) {
            modelSelect.style.display = "none";
            if (hint) hint.textContent = "O Ollama não está aberto. Instale em ollama.com, abra o programa e baixe um modelo (exemplo: ollama pull qwen2.5:7b). A IA local costuma ser mais fraca que Gemini e NVIDIA em português e humor.";
            return;
        }
        const models = Array.isArray(d.models) ? d.models : [];
        if (!models.length) {
            modelSelect.style.display = "none";
            if (hint) hint.textContent = "O Ollama está aberto, mas sem modelos. Baixe um com: ollama pull qwen2.5:7b";
            return;
        }
        models.forEach(m => {
            const opt = document.createElement("option");
            opt.value = m.value;
            opt.textContent = m.label;
            modelSelect.appendChild(opt);
        });
        if (preferredModel && models.some(m => m.value === preferredModel)) modelSelect.value = preferredModel;
        modelSelect.style.display = "inline-block";
        if (hint) hint.textContent = "IA local: a transcrição não sai do seu PC. Pode demorar bem mais que a nuvem.";
    } catch (e) {
        if (hint) hint.textContent = "Não foi possível consultar o Ollama agora: " + formatApiError(e);
    }
}

