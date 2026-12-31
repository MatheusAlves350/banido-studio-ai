// Relatório de diagnóstico e envio seguro de logs para análise de bugs.
// Usa window.fetch (já com X-Banido-Token injetado por app.js).
(function () {
    "use strict";

    const state = {
        jobId: null,
        videoId: null,
        report: null,
        ready: false,
        requestSeq: 0,
        abortController: null,
    };

    function $(id) { return document.getElementById(id); }

    function setExportButtonsEnabled(enabled) {
        const disabled = !enabled;
        for (const id of ["diag-copy-btn", "diag-download-btn", "diag-github-btn"]) {
            const btn = $(id);
            if (btn) btn.disabled = disabled;
        }
    }

    function isReportReady() {
        return Boolean(state.ready && state.report);
    }

    function cancelPendingReport() {
        state.requestSeq += 1;
        if (state.abortController) {
            state.abortController.abort();
            state.abortController = null;
        }
    }

    function buildDom() {
        // Botão no banner de erro (quando um processamento falha)
        const errBtn = $("btn-show-log-from-err");
        if (errBtn && !$("btn-report-bug-from-err")) {
            const b = document.createElement("button");
            b.id = "btn-report-bug-from-err";
            b.type = "button";
            b.className = "btn-secondary";
            b.textContent = "Relatar um problema";
            b.addEventListener("click", () => openModal({ videoId: typeof activeVideoId !== "undefined" ? activeVideoId : null }));
            errBtn.parentElement.insertBefore(b, errBtn.nextSibling);
        }

        // Botão no cabeçalho do modal de Histórico de Logs
        const copyHistBtn = $("btn-copy-history-log");
        if (copyHistBtn && !$("btn-report-bug-from-history")) {
            const b = document.createElement("button");
            b.id = "btn-report-bug-from-history";
            b.type = "button";
            b.className = "btn-secondary btn-sm";
            b.textContent = "Relatar um problema";
            b.title = "Gerar relatório sem dados pessoais desta execução para enviar ao suporte";
            b.addEventListener("click", () => openModal({ jobId: typeof activeHistoryJobId !== "undefined" ? activeHistoryJobId : null }));
            copyHistBtn.parentElement.insertBefore(b, copyHistBtn);
        }

        // Botão no menu de ferramentas da barra lateral (com fallback para o rodapé legado)
        const toolsSlot = $("sidebar-tool-slot-diagnostics") || $("sidebar-tools-menu");
        if (toolsSlot && !$("btn-open-diagnostics")) {
            const b = document.createElement("button");
            b.id = "btn-open-diagnostics";
            b.type = "button";
            b.className = "sidebar-tool-item";
            b.setAttribute("role", "menuitem");
            b.textContent = "Relatar um problema";
            b.addEventListener("click", () => openModal({ videoId: typeof activeVideoId !== "undefined" ? activeVideoId : null }));
            toolsSlot.appendChild(b);
        } else {
            const footer = document.querySelector(".sidebar-footer");
            if (footer && !$("btn-open-diagnostics")) {
                const b = document.createElement("button");
                b.id = "btn-open-diagnostics";
                b.type = "button";
                b.className = "btn-settings";
                b.textContent = "Relatar um problema";
                b.addEventListener("click", () => openModal({ videoId: typeof activeVideoId !== "undefined" ? activeVideoId : null }));
                const updBtn = $("upd-version-btn");
                if (updBtn) footer.insertBefore(b, updBtn);
                else footer.appendChild(b);
            }
        }

        if (!$("diag-modal")) {
            const modal = document.createElement("dialog");
            modal.id = "diag-modal";
            modal.className = "app-dialog modal-card modal-wide";
            modal.style.maxWidth = "780px";
            modal.setAttribute("closedby", "any");
            modal.setAttribute("aria-labelledby", "diag-title");
            modal.innerHTML = `
                <div class="modal-header">
                    <h3 id="diag-title">Relatório de diagnóstico</h3>
                    <button type="button" id="diag-close" class="btn-close" aria-label="Fechar">Fechar</button>
                </div>
                <div class="modal-body">
                    <div id="diag-privacy-box" class="diag-privacy-box">
                        <strong>Aviso de privacidade:</strong>
                        <span id="diag-privacy-text">Chaves de acesso, senhas e caminhos pessoais do computador são removidos automaticamente. Revise o conteúdo abaixo antes de enviar e apague qualquer informação pessoal que não queira compartilhar.</span>
                    </div>
                    <div class="diag-options">
                        <label class="diag-option">
                            <input type="checkbox" id="diag-strip-transcripts" checked>
                            <span>Ocultar falas da legenda — recomendado</span>
                        </label>
                        <label class="diag-option">
                            <input type="checkbox" id="diag-redact-filenames">
                            <span>Ocultar nomes dos arquivos de vídeo e legenda</span>
                        </label>
                    </div>
                    <textarea id="diag-report-text" rows="15" class="diag-report-text" aria-label="Relatório de diagnóstico"></textarea>
                    <p id="diag-feedback" class="inline-feedback" role="status" hidden></p>
                </div>
                <div class="modal-footer diag-footer">
                    <small id="diag-zip-info" class="diag-zip-info">O arquivo .zip inclui a execução selecionada e os registros das últimas 24 horas, além do diagnóstico do computador, da versão instalada e do histórico recente. Nenhum vídeo ou chave de acesso é incluído.</small>
                    <button type="button" id="diag-zip-btn" class="btn-primary">Gerar relatório de problema (.zip)</button>
                    <button type="button" id="diag-download-btn" class="btn-secondary" disabled>Baixar .txt sem dados pessoais</button>
                    <button type="button" id="diag-copy-btn" class="btn-secondary" disabled>Copiar relatório</button>
                    <button type="button" id="diag-github-btn" class="btn-primary" disabled>Enviar relato pelo GitHub</button>
                </div>`;
            document.body.appendChild(modal);

            modal.addEventListener("close", cancelPendingReport);
            $("diag-close").addEventListener("click", closeModal);
            $("diag-strip-transcripts").addEventListener("change", fetchReport);
            $("diag-redact-filenames").addEventListener("change", fetchReport);
            $("diag-copy-btn").addEventListener("click", copyReport);
            $("diag-download-btn").addEventListener("click", downloadReport);
            $("diag-zip-btn").addEventListener("click", downloadZip);
            $("diag-github-btn").addEventListener("click", openGithubIssue);
        }
    }

    function openModal(opts = {}) {
        cancelPendingReport();
        state.jobId = opts.jobId || null;
        state.videoId = opts.videoId || null;
        state.report = null;
        state.ready = false;
        setExportButtonsEnabled(false);
        if (typeof showInlineFeedback === "function") showInlineFeedback("diag-feedback", "");
        const modal = $("diag-modal");
        if (modal) openDialogModal(modal);
        fetchReport();
    }

    function closeModal() {
        cancelPendingReport();
        const modal = $("diag-modal");
        if (modal) closeDialog(modal);
    }

    async function fetchReport() {
        const box = $("diag-report-text");
        if (!box) return;
        cancelPendingReport();
        const reqSeq = state.requestSeq;
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        state.abortController = controller;
        state.report = null;
        state.ready = false;
        setExportButtonsEnabled(false);
        box.value = "Preparando relatório sem dados pessoais...";

        const params = new URLSearchParams();
        if (state.jobId) params.set("job_id", String(state.jobId));
        else if (state.videoId) params.set("video_id", String(state.videoId));
        params.set("strip_transcripts", $("diag-strip-transcripts").checked ? "true" : "false");
        params.set("redact_filenames", $("diag-redact-filenames").checked ? "true" : "false");

        try {
            const fetchOpts = { cache: "no-store" };
            if (controller) fetchOpts.signal = controller.signal;
            const data = await apiJson(`/api/diagnostics/report?${params.toString()}`, fetchOpts);
            if (reqSeq !== state.requestSeq || controller?.signal.aborted) {
                return;
            }
            state.abortController = null;
            state.report = data;
            state.ready = true;
            if (data.privacy_notice) $("diag-privacy-text").textContent = data.privacy_notice;
            box.value = data.report_markdown || "";
            setExportButtonsEnabled(true);
        } catch (e) {
            if (reqSeq !== state.requestSeq || controller?.signal.aborted) {
                return;
            }
            state.abortController = null;
            state.report = null;
            state.ready = false;
            setExportButtonsEnabled(false);
            box.value = `Não foi possível gerar o relatório: ${formatApiError(e)}`;
        }
    }

    async function copyReport() {
        if (!isReportReady()) return;
        const txt = $("diag-report-text").value || "";
        const btn = $("diag-copy-btn");
        const ok = typeof copyWithFeedback === "function"
            ? await copyWithFeedback(btn, txt, { okLabel: "Copiado!", failLabel: "Falha ao copiar" })
            : false;
        if (typeof showInlineFeedback === "function") {
            if (ok) {
                showInlineFeedback("diag-feedback", "Relatório copiado! Você pode colar no GitHub ou no Discord.", "ok");
            } else {
                showInlineFeedback("diag-feedback", "Não foi possível copiar automaticamente. Selecione o texto e pressione Ctrl+C.", "error");
            }
        }
    }

    function downloadReport() {
        if (!isReportReady()) return;
        const txt = $("diag-report-text").value || "";
        const blob = new Blob([txt], { type: "text/plain;charset=utf-8" });
        const url = URL.createObjectURL(blob);
        const a = document.createElement("a");
        const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
        a.href = url;
        a.download = `banido-studio-diagnostico-${stamp}.txt`;
        document.body.appendChild(a);
        a.click();
        a.remove();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback(
                "diag-feedback",
                "Arquivo .txt baixado! Você pode anexar esse arquivo ao enviar o relato.",
                "ok",
            );
        }
    }

    async function downloadZip() {
        const btn = $("diag-zip-btn");
        const original = btn.textContent;
        btn.disabled = true;
        btn.textContent = "Gerando...";
        if (typeof showInlineFeedback === "function") showInlineFeedback("diag-feedback", "");
        const params = new URLSearchParams();
        if (state.jobId) params.set("job_id", String(state.jobId));
        else if (state.videoId) params.set("video_id", String(state.videoId));
        const query = params.toString();
        const packageUrl = query ? `/api/diagnostics/package?${query}` : "/api/diagnostics/package";
        try {
            const res = await fetch(packageUrl, { cache: "no-store" });
            if (!res.ok) {
                throw await apiErrorFromResponse(res);
            }
            const blob = await res.blob();
            const match = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") || "");
            const url = URL.createObjectURL(blob);
            const a = document.createElement("a");
            a.href = url;
            a.download = match ? match[1] : "banido-relatorio.zip";
            document.body.appendChild(a);
            a.click();
            a.remove();
            setTimeout(() => URL.revokeObjectURL(url), 1000);
            if (typeof showInlineFeedback === "function") {
                showInlineFeedback(
                    "diag-feedback",
                    "Pacote .zip baixado! Você pode enviar esse arquivo ao pedir ajuda.",
                    "ok",
                );
            }
        } catch (e) {
            if (typeof showInlineFeedback === "function") {
                showInlineFeedback("diag-feedback", "Não foi possível gerar o relatório: " + formatApiError(e), "error");
            }
        } finally {
            btn.disabled = false;
            btn.textContent = original;
        }
    }

    function openGithubIssue() {
        if (!isReportReady()) return;
        const txt = $("diag-report-text").value || "";
        const title = (state.report && state.report.issue_title) || "Relatório de bug / diagnóstico";
        let repoUrl = "https://github.com/MatheusAlves350/banido-studio-ai/issues/new";
        if (state.report && state.report.github_issue_url) {
            repoUrl = state.report.github_issue_url.split("?")[0];
        }
        let body = txt;
        if (body.length > 5200) {
            body = body.slice(0, 5000) + "\n```\n\n*(Log truncado por limite de URL — anexe o arquivo .txt baixado pelo painel se necessário.)*";
        }
        const params = new URLSearchParams({ title, labels: "bug", body });
        window.open(`${repoUrl}?${params.toString()}`, "_blank", "noopener");
    }

    document.addEventListener("DOMContentLoaded", buildDom);
})();
