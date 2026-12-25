// =========================================================================
// HISTÓRICO DE EXECUÇÕES E LOGS
// =========================================================================

const HISTORY_STATUS_LABELS = Object.assign(Object.create(null), {
    running: "Em andamento",
    completed: "Concluído",
    error: "Erro",
    cancelled: "Cancelado",
    interrupted: "Interrompido",
});

async function openHistoryModal() {
    openDialogModal(document.getElementById("history-modal"));
    await loadHistoryList(true);
}

async function loadHistoryList(autoSelectFirst = false) {
    const pane = document.getElementById("history-list-pane");
    try {
        const res = await fetch("/api/history?limit=60");
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(formatApiError(res, data));
        const jobs = data.jobs || [];

        if (jobs.length === 0) {
            pane.innerHTML = `<div class="ui-empty-note ui-empty-center">Nenhuma execução registrada no histórico ainda.</div>`;
            document.getElementById("history-log-viewer").innerHTML = "Nenhum processamento registrado.";
            return;
        }

        pane.replaceChildren();
        const badgeStyle = Object.assign(Object.create(null), {
            running: `<span class="status-badge status-processing">Em andamento</span>`,
            completed: `<span class="status-badge status-completed">Concluído</span>`,
            error: `<span class="status-badge status-error">Erro</span>`,
            cancelled: `<span class="status-badge status-warn">Cancelado</span>`,
            interrupted: `<span class="status-badge status-unprocessed">Interrompido</span>`
        });

        jobs.forEach(j => {
            const card = document.createElement("button");
            card.type = "button";
            const isActive = activeHistoryJobId === j.id;
            card.className = `history-item ${isActive ? "active" : ""}`;
            if (isActive) card.setAttribute("aria-current", "true");
            card.dataset.jobId = String(j.id);
            const fallbackStatus = HISTORY_STATUS_LABELS[j.status] || "Desconhecido";
            card.innerHTML = `
                <span class="history-item-top">
                    <span class="history-job-id">Execução #${Number(j.id) || 0}</span>
                    ${badgeStyle[j.status] || escapeHtml(fallbackStatus)}
                </span>
                <span class="history-item-file" title="${escapeHtml(j.filename)}">${escapeHtml(j.filename)}</span>
                <span class="history-item-sub">
                    ${escapeHtml(j.started_at || "")}, duração ${formatDuration(j.elapsed_sec)}<br>
                    IA: ${escapeHtml(j.engine)} (${escapeHtml(j.model || "padrão")})<br>
                    <span class="history-item-msg${j.status === 'error' ? ' is-error' : ''}">
                        ${escapeHtml((j.error_friendly || j.error_detail || j.last_step || "").slice(0, 110))}
                    </span>
                </span>
            `;
            card.addEventListener("click", () => selectHistoryJob(j.id));
            pane.appendChild(card);
        });

        if (autoSelectFirst && (!activeHistoryJobId || !jobs.some(j => j.id === activeHistoryJobId))) {
            selectHistoryJob(jobs[0].id);
        } else if (activeHistoryJobId) {
            selectHistoryJob(activeHistoryJobId);
        }
    } catch (e) {
        pane.innerHTML = `<div class="ui-error-note">Erro ao carregar histórico: ${escapeHtml(String(e.message || e))}</div>`;
    }
}

async function selectHistoryJob(jobId) {
    activeHistoryJobId = jobId;
    document.querySelectorAll("#history-list-pane .history-item").forEach(el => {
        const isActive = el.dataset.jobId === String(jobId);
        el.classList.toggle("active", isActive);
        if (isActive) el.setAttribute("aria-current", "true");
        else el.removeAttribute("aria-current");
    });
    const viewer = document.getElementById("history-log-viewer");
    const headerTitle = document.getElementById("history-selected-title");
    headerTitle.innerText = `Carregando detalhes da execução #${jobId}...`;

    try {
        const res = await fetch(`/api/logs/job/${jobId}?tail=1000`);
        if (activeHistoryJobId !== jobId) return;
        const d = await res.json().catch(() => ({}));
        if (activeHistoryJobId !== jobId) return;
        if (!res.ok) throw new Error(formatApiError(res, d));
        const j = d.job;
        const statusLabel = HISTORY_STATUS_LABELS[j.status] || "Desconhecido";
        headerTitle.innerText = `Execução #${j.id} — ${j.filename} (${statusLabel} • ${formatDuration(j.elapsed_sec)})`;
        viewer.innerHTML = colorizeLogHtml(d.log_text || "(Arquivo de log vazio)");
        viewer.scrollTop = viewer.scrollHeight;
    } catch (e) {
        if (activeHistoryJobId === jobId) {
            viewer.innerText = "Erro ao abrir log: " + (e.message || e);
        }
    }
}

