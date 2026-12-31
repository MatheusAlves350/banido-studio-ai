// Atualizações pelo GitHub: aviso de nova versão, lista de novidades e atualização em 1 clique.
// Funciona para instalações com Git (commits) e para quem instalou pelo BanidoStudio-Setup.exe (releases).
// Usa window.fetch (já com o token X-Banido-Token injetado por app.js).
(function () {
    "use strict";

    const state = {
        info: null,
        pollTimer: null,
        polling: false,
        pollInFlight: false,
        pollErrors: 0,
        pollToken: 0,
        reconnectWarnTimer: null,
        reconnecting: false,
        reconnectWarnShown: false,
        loading: false,
        refreshPromise: null,
        applying: false,
        dismissedSha: null,
    };
    const RECONNECT_WARN_MS = 2 * 60 * 1000;
    const POLL_INTERVAL_MS = 1500;
    const MAX_POLL_ERRORS = 5;
    const PERIODIC_REFRESH_MS = 6 * 60 * 60 * 1000;

    function fmtDate(iso) {
        if (!iso) return "";
        const d = new Date(iso);
        if (Number.isNaN(d.getTime())) return iso;
        return d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit", year: "numeric" }) +
            " " + d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
    }

    function plural(n, one, many) {
        return `${n} ${n === 1 ? one : many}`;
    }

    // ---------- DOM ----------
    function dismissKey(info) {
        if (!info) return null;
        if (info.commits && info.commits[0] && info.commits[0].sha) return String(info.commits[0].sha);
        if (info.latest_version) return `v:${info.latest_version}`;
        if (info.release_url) return `url:${info.release_url}`;
        return info.update_available ? "available" : null;
    }

    function buildDom() {
        const versionHost = document.getElementById("sidebar-footer-version") || document.querySelector(".sidebar-footer");
        if (versionHost && !document.getElementById("upd-version-btn")) {
            const btn = document.createElement("button");
            btn.id = "upd-version-btn";
            btn.className = "upd-version-btn";
            btn.type = "button";
            btn.title = "Ver versão instalada e atualizações";
            btn.innerHTML = `<span class="upd-version-label">Versão</span><span id="upd-version-sha">...</span><span id="upd-version-dot" class="upd-dot" hidden></span>`;
            btn.addEventListener("click", openModal);
            versionHost.appendChild(btn);
        }

        const main = document.querySelector(".main-content");
        if (main && !document.getElementById("upd-banner")) {
            const banner = document.createElement("div");
            banner.id = "upd-banner";
            banner.className = "upd-banner";
            banner.hidden = true;
            banner.setAttribute("role", "status");
            banner.setAttribute("aria-atomic", "true");
            banner.innerHTML = `
                <div class="upd-banner-text">
                    <strong>Nova versão disponível.</strong>
                    <span id="upd-banner-detail"></span>
                </div>
                <div class="upd-banner-actions">
                    <button type="button" class="btn-primary btn-sm" id="upd-banner-open">Ver novidades e atualizar</button>
                    <button type="button" class="btn-secondary btn-sm" id="upd-banner-dismiss" title="Lembrar depois">Agora não</button>
                </div>`;
            main.insertBefore(banner, main.firstChild);
            banner.querySelector("#upd-banner-open").addEventListener("click", openModal);
            banner.querySelector("#upd-banner-dismiss").addEventListener("click", () => {
                const key = dismissKey(state.info);
                state.dismissedSha = key;
                if (key) {
                    try { localStorage.setItem("banido-upd-dismissed", key); } catch (_) { /* armazenamento local indisponível */ }
                }
                const hideDismissed = () => {
                    if (typeof removeOrHideWithFocus === "function") {
                        removeOrHideWithFocus(banner, {
                            mode: "hide",
                            useSiblings: false,
                            fallbacks: ["#btn-toggle-sidebar", "#content-panel"],
                            preventScroll: true,
                        });
                    } else {
                        banner.hidden = true;
                    }
                };
                if (typeof revealLiveRegion === "function") {
                    const titleEl = banner.querySelector("strong");
                    const detailEl = document.getElementById("upd-banner-detail");
                    revealLiveRegion(banner, null, {
                        role: "status",
                        onHide: hideDismissed,
                        clear: () => {
                            if (titleEl) titleEl.textContent = "";
                            if (detailEl) detailEl.textContent = "";
                        },
                    });
                } else {
                    hideDismissed();
                }
            });
        }

        if (!document.getElementById("upd-modal")) {
            const modal = document.createElement("dialog");
            modal.id = "upd-modal";
            modal.className = "app-dialog modal-card";
            modal.setAttribute("closedby", "any");
            modal.setAttribute("aria-labelledby", "upd-modal-title");
            modal.innerHTML = `
                <div class="modal-header">
                    <h3 id="upd-modal-title">Atualizações</h3>
                    <button type="button" class="btn-close" id="upd-close" aria-label="Fechar">Fechar</button>
                </div>
                <div class="modal-body">
                    <dl class="upd-facts">
                        <div><dt>Versão instalada</dt><dd id="upd-local"></dd></div>
                        <div><dt>Página oficial</dt><dd><a id="upd-repo-link" target="_blank" rel="noopener"></a></dd></div>
                        <div><dt>Última verificação</dt><dd id="upd-checked"></dd></div>
                    </dl>
                    <p id="upd-summary" class="upd-summary" role="status" aria-atomic="true"></p>
                    <div id="upd-commits-wrap" hidden>
                        <h4>O que mudou</h4>
                        <ul id="upd-commits" class="upd-commits"></ul>
                        <div id="upd-changes-wrap" hidden>
                            <h4>Lista das mudanças</h4>
                            <ul id="upd-changes" class="upd-changes"></ul>
                            <p class="upd-note-link"><a id="upd-release-link" target="_blank" rel="noopener">Ver a lista completa de novidades</a></p>
                        </div>
                        <p id="upd-deps-note" class="upd-note" hidden>Esta atualização instala componentes adicionais do programa (pode levar alguns minutos).</p>
                    </div>
                    <div id="upd-progress-wrap" hidden>
                        <h4>Andamento</h4>
                        <pre id="upd-progress-log" class="upd-log"></pre>
                    </div>
                    <p id="upd-feedback" class="upd-feedback inline-feedback" role="status" hidden></p>
                </div>
                <div class="modal-footer">
                    <button type="button" class="btn-secondary" id="upd-check">Verificar agora</button>
                    <span class="upd-spacer"></span>
                    <button type="button" class="btn-primary" id="upd-apply" hidden>Atualizar agora</button>
                    <button type="button" class="btn-primary" id="upd-restart" hidden>Reiniciar para concluir</button>
                </div>`;
            document.body.appendChild(modal);
            modal.querySelector("#upd-close").addEventListener("click", closeModal);
            modal.querySelector("#upd-check").addEventListener("click", () => refresh(true));
            modal.querySelector("#upd-apply").addEventListener("click", applyUpdate);
            modal.querySelector("#upd-restart").addEventListener("click", restartServer);
        }
    }

    function openModal() {
        openDialogModal(document.getElementById("upd-modal"));
        render();
        refresh(false);
    }

    function closeModal() {
        closeDialog(document.getElementById("upd-modal"));
    }

    // ---------- Render ----------
    function renderLoadingModal() {
        const localEl = document.getElementById("upd-local");
        if (localEl) localEl.textContent = "Verificando...";
        const link = document.getElementById("upd-repo-link");
        if (link) {
            link.removeAttribute("href");
            link.textContent = "Carregando...";
        }
        const checkedEl = document.getElementById("upd-checked");
        if (checkedEl) checkedEl.textContent = "Verificando agora...";
        const summary = document.getElementById("upd-summary");
        if (summary) {
            summary.className = "upd-summary";
            summary.textContent = "Verificando atualizações disponíveis...";
        }
        const commitsWrap = document.getElementById("upd-commits-wrap");
        if (commitsWrap) commitsWrap.hidden = true;
        const progWrap = document.getElementById("upd-progress-wrap");
        if (progWrap) progWrap.hidden = true;
        const applyBtn = document.getElementById("upd-apply");
        if (applyBtn) {
            applyBtn.hidden = true;
            applyBtn.disabled = true;
        }
        const restartBtn = document.getElementById("upd-restart");
        if (restartBtn) restartBtn.hidden = true;
        const checkBtn = document.getElementById("upd-check");
        if (checkBtn) {
            checkBtn.disabled = true;
            checkBtn.textContent = "Verificando...";
        }
    }

    function render() {
        const info = state.info;
        const modal = document.getElementById("upd-modal");
        if (!info) {
            if (modal?.open) renderLoadingModal();
            return;
        }
        const local = info.local || {};
        const apply = info.apply || {};
        const installed = local.mode === "installed";
        const depsRestart = apply.state === "done" && Boolean(apply.deps_pending_restart) && !apply.installer_started;
        const reconnecting = Boolean(state.reconnecting) || depsRestart || (apply.state === "done" && Boolean(apply.installer_started));

        const shaEl = document.getElementById("upd-version-sha");
        if (shaEl) shaEl.textContent = installed ? `v${local.version}` : (local.mode === "zip" ? "Manual" : (local.sha || "?"));
        const dot = document.getElementById("upd-version-dot");
        if (dot) dot.hidden = !info.update_available;

        // Banner
        const banner = document.getElementById("upd-banner");
        if (banner) {
            const newest = dismissKey(info);
            let dismissed = state.dismissedSha;
            try { dismissed = dismissed || localStorage.getItem("banido-upd-dismissed"); } catch (_) { /* armazenamento local indisponível */ }
            const show = info.update_available && apply.state !== "done" && !reconnecting && newest !== dismissed;
            const shouldHide = !show && apply.state !== "done" && !reconnecting;
            const titleEl = banner.querySelector("strong");
            const detail = document.getElementById("upd-banner-detail");
            const hideBanner = () => {
                if (typeof removeOrHideWithFocus === "function") {
                    removeOrHideWithFocus(banner, {
                        mode: "hide",
                        useSiblings: false,
                        fallbacks: ["#btn-toggle-sidebar", "#content-panel"],
                        preventScroll: true,
                    });
                } else {
                    banner.hidden = true;
                }
            };
            const clearBannerText = () => {
                if (titleEl) titleEl.textContent = "";
                if (detail) detail.textContent = "";
            };
            if (shouldHide) {
                if (typeof revealLiveRegion === "function") {
                    revealLiveRegion(banner, null, {
                        role: "status",
                        onHide: hideBanner,
                        clear: clearBannerText,
                    });
                } else {
                    hideBanner();
                }
            } else {
                let nextTitle = "Nova versão disponível.";
                // null mantém o texto atual (aviso de demora na reconexão).
                let nextDetail = "";
                if (reconnecting) {
                    nextTitle = depsRestart ? "Atualizando dependências..." : "Atualizando...";
                    if (state.reconnectWarnShown) {
                        nextDetail = null;
                    } else {
                        nextDetail = depsRestart
                            ? "O servidor vai fechar para instalar os novos componentes e reabrir este painel sozinho em alguns minutos."
                            : "O instalador foi aberto. Este painel vai reabrir sozinho quando terminar; não feche a janela do instalador.";
                    }
                } else if (apply.state === "done") {
                    nextTitle = "Atualização baixada.";
                    nextDetail = "Reinicie o Banido Studio para começar a usar a nova versão.";
                } else if (show) {
                    nextDetail = installed
                        ? `Versão ${info.latest_version || ""} pronta para instalar.`
                        : `${plural(info.behind, "melhoria", "melhorias")} desde a sua versão.`;
                }
                const writeBannerText = () => {
                    if (titleEl) titleEl.textContent = nextTitle;
                    if (detail && nextDetail !== null) detail.textContent = nextDetail;
                };
                if (typeof revealLiveRegion === "function") {
                    revealLiveRegion(banner, writeBannerText, {
                        role: "status",
                        clear: clearBannerText,
                    });
                } else {
                    banner.hidden = false;
                    writeBannerText();
                }
            }
        }

        // Modal
        if (!modal || !modal.open) return;
        document.getElementById("upd-local").textContent = installed
            ? `Versão ${local.version} (instalada pelo instalador)`
            : (local.mode === "zip"
                ? "Instalação manual (sem atualização automática)"
                : `${local.subject || "Versão de desenvolvimento"} (${fmtDate(local.date)})`);
        const link = document.getElementById("upd-repo-link");
        const rawUrl = (installed && info.release_url) || (local.mode === "zip" && info.releases_url) || info.repo_url || "";
        if (typeof rawUrl === "string" && /^https:\/\//i.test(rawUrl)) {
            link.href = rawUrl;
        } else {
            link.removeAttribute("href");
        }
        link.textContent = (local.mode === "zip" && info.releases_url) ? `${info.repo || ""} (Downloads)` : (info.repo || "");
        document.getElementById("upd-checked").textContent = info.checked_at || "";

        const summary = document.getElementById("upd-summary");
        summary.className = "upd-summary";
        if (info.error) {
            summary.textContent = info.error;
            summary.classList.add("is-error");
        } else if (info.update_available) {
            const titulo = installed
                ? `Nova versão disponível: ${info.latest_version || ""}`
                : plural(info.behind, "atualização disponível", "atualizações disponíveis");
            summary.textContent = info.can_apply
                ? `${titulo}. Seus vídeos, transcrições e configurações não são afetados.`
                : `${titulo}, mas não dá para aplicar automaticamente: ${info.reason}`;
            if (!info.can_apply) summary.classList.add("is-warn");
        } else {
            summary.textContent = info.reason || "Você já está na versão mais recente.";
            summary.classList.add("is-ok");
        }

        const commitsWrap = document.getElementById("upd-commits-wrap");
        const list = document.getElementById("upd-commits");
        const commits = info.commits || [];
        commitsWrap.hidden = commits.length === 0;
        list.innerHTML = commits.map(c => `
            <li><span class="upd-commit-subject">${escapeHtml(c.subject)}</span>
            <span class="upd-commit-meta">${escapeHtml(c.sha)} · ${escapeHtml(fmtDate(c.date))}</span></li>`).join("");
        const changes = info.changes || [];
        const changesWrap = document.getElementById("upd-changes-wrap");
        changesWrap.hidden = changes.length === 0;
        document.getElementById("upd-changes").innerHTML = changes.map(c => `<li>${escapeHtml(c)}</li>`).join("");
        const relLink = document.getElementById("upd-release-link");
        if (info.release_url) { relLink.href = info.release_url; } else { relLink.removeAttribute("href"); }
        document.getElementById("upd-deps-note").hidden = !info.requirements_changed;

        const progWrap = document.getElementById("upd-progress-wrap");
        const logEl = document.getElementById("upd-progress-log");
        progWrap.hidden = !apply.state || apply.state === "idle";
        logEl.textContent = (apply.log || []).join("\n");
        logEl.scrollTop = logEl.scrollHeight;

        const busy = apply.state === "running" || Boolean(state.applying) || reconnecting;
        const applyBtn = document.getElementById("upd-apply");
        applyBtn.hidden = !(info.update_available && info.can_apply) || apply.state === "done" || reconnecting;
        applyBtn.disabled = busy;
        applyBtn.textContent = busy ? "Atualizando..." : "Atualizar agora";
        document.getElementById("upd-restart").hidden = apply.state !== "done" || reconnecting;
        const checkBtn = document.getElementById("upd-check");
        checkBtn.disabled = busy || Boolean(state.loading);
        checkBtn.textContent = state.loading ? "Verificando..." : "Verificar agora";
    }

    // ---------- Ações ----------
    function isNetworkError(err) {
        if (!err) return false;
        if (err.isNetworkError === true) return true;
        if (typeof err.status === "number" && err.status > 0) return false;
        if (err.status === 0) return true;
        const msg = typeof err.message === "string" ? err.message : "";
        return err.name === "TypeError" || /failed to fetch|networkerror|load failed|fetch failed|network request failed/i.test(msg);
    }

    function stopPollProgress() {
        state.polling = false;
        state.pollToken += 1;
        if (state.pollTimer !== null) {
            clearTimeout(state.pollTimer);
            state.pollTimer = null;
        }
    }

    function startInstallerReconnect(feedbackMsg = "", isDepsRestart = false) {
        if (state.reconnecting) return;
        state.reconnecting = true;
        state.reconnectWarnShown = false;
        stopPollProgress();
        render();
        if (feedbackMsg) {
            setUpdFeedback(feedbackMsg, "info");
        }
        clearTimeout(state.reconnectWarnTimer);
        state.reconnectWarnTimer = setTimeout(() => {
            state.reconnectWarnShown = true;
            const warnMsg = isDepsRestart
                ? "A instalação das dependências está demorando mais que o normal. Confira a janela do programa ou o arquivo pip_update.log na pasta de logs se o servidor não voltar."
                : "A atualização está demorando mais que o normal. Se o instalador tiver fechado ou exibido erro, consulte instalacao.log na pasta do Banido Studio (geralmente %LOCALAPPDATA%\\BanidoStudio\\instalacao.log) e reabra o programa pelo atalho da Área de Trabalho.";
            const detail = document.getElementById("upd-banner-detail");
            if (detail) detail.textContent = warnMsg;
            setUpdFeedback(warnMsg, "warn");
        }, RECONNECT_WARN_MS);
        // O servidor vai fechar; o instalador reabre o painel. Espera até 15 min (downloads grandes).
        waitForServerAndReload(15 * 60 * 1000, () => {
            clearTimeout(state.reconnectWarnTimer);
            state.reconnectWarnTimer = null;
            state.reconnecting = false;
            state.reconnectWarnShown = false;
            setUpdFeedback(
                isDepsRestart
                    ? "O servidor não voltou a tempo após atualizar as dependências. Verifique a janela do programa ou pip_update.log na pasta de logs e abra o Banido Studio novamente."
                    : "O servidor não voltou a tempo. Consulte instalacao.log na pasta do Banido Studio e abra o programa de novo pelo atalho da Área de Trabalho.",
                "error",
            );
            render();
        });
    }

    async function refresh(force) {
        if (state.reconnecting) return;
        if (state.refreshPromise) return state.refreshPromise;
        state.loading = true;
        render();
        const run = (async () => {
            try {
                state.info = force ? await apiJson("/api/update/check", "POST") : await apiJson("/api/update/status");
                if (state.info.apply && state.info.apply.state === "done" && state.info.apply.installer_started) {
                    startInstallerReconnect();
                } else if (state.info.apply && state.info.apply.state === "done" && state.info.apply.deps_pending_restart) {
                    startInstallerReconnect("", true);
                } else if (state.info.apply && state.info.apply.state === "running" && !state.polling) {
                    pollProgress();
                }
            } catch (e) {
                state.info = { ...(state.info || {}), error: `Não foi possível verificar: ${formatApiError(e)}` };
            } finally {
                state.loading = false;
                state.refreshPromise = null;
                render();
            }
        })();
        state.refreshPromise = run;
        return run;
    }

    function setUpdFeedback(msg, kind = "error") {
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback("upd-feedback", msg, kind);
        }
        if (msg && !document.getElementById("upd-modal")?.open && typeof showToast === "function") {
            const toastKind = kind === "warn" || kind === "info" || kind === "ok" ? kind : "error";
            showToast(msg, { kind: toastKind, persistent: true });
        }
    }

    async function applyUpdate() {
        if (state.applying || state.reconnecting) return;
        setUpdFeedback("");
        const installed = state.info && state.info.local && state.info.local.mode === "installed";
        const msg = installed
            ? "Baixar e instalar a nova versão agora?\n\nO painel vai fechar e reabrir sozinho quando o instalador terminar (alguns minutos). Seus dados e configurações são mantidos.\n\nO servidor precisa estar sem nenhum vídeo em processamento."
            : "Baixar e instalar a nova versão agora?\n\nO servidor precisa estar sem nenhum vídeo em processamento.";
        if (!(await confirmDialog({
            title: "Instalar atualização",
            message: msg,
            confirmLabel: "Atualizar agora",
        }))) return;
        const btn = document.getElementById("upd-apply");
        state.applying = true;
        if (btn) { btn.disabled = true; btn.textContent = "Atualizando..."; }
        try {
            const res = await apiJson("/api/update/apply", "POST");
            state.info = { ...(state.info || {}), apply: res.apply };
            state.applying = false;
            render();
            pollProgress();
        } catch (e) {
            state.applying = false;
            setUpdFeedback(formatApiError(e), "error");
            render();
        }
    }

    function schedulePollProgress(delayMs = POLL_INTERVAL_MS) {
        if (!state.polling || state.reconnecting) return;
        if (state.pollTimer !== null) {
            clearTimeout(state.pollTimer);
            state.pollTimer = null;
        }
        const token = state.pollToken;
        state.pollTimer = setTimeout(() => {
            state.pollTimer = null;
            runPollProgressTick(token);
        }, delayMs);
    }

    async function runPollProgressTick(token) {
        if (!state.polling || state.reconnecting || state.pollInFlight || token !== state.pollToken) return;
        state.pollInFlight = true;
        try {
            const apply = await apiJson("/api/update/progress");
            if (!state.polling || token !== state.pollToken) return;
            state.pollErrors = 0;
            state.info = { ...(state.info || {}), apply };
            if (apply.state !== "running") {
                stopPollProgress();
                if (apply.state === "done" && (apply.installer_started || apply.deps_pending_restart)) {
                    // O servidor vai fechar e voltar sozinho (instalador ou dependências pelo inicializador).
                    startInstallerReconnect("", Boolean(apply.deps_pending_restart && !apply.installer_started));
                    return;
                }
                await refresh(false);
                if (apply.state === "error") setUpdFeedback(`A atualização falhou: ${apply.error || "veja o andamento"}`, "error");
                return;
            }
            render();
            schedulePollProgress(POLL_INTERVAL_MS);
        } catch (e) {
            if (!state.polling || token !== state.pollToken) return;
            state.pollErrors += 1;
            if (state.pollErrors >= MAX_POLL_ERRORS) {
                stopPollProgress();
                const installed = state.info?.local?.mode === "installed";
                if (installed && isNetworkError(e)) {
                    startInstallerReconnect("O servidor foi fechado para concluir a atualização. Aguardando o instalador reabrir o Banido Studio...");
                    return;
                }
                setUpdFeedback(`Não foi possível acompanhar o andamento: ${formatApiError(e)}`, "error");
                const applyBtn = document.getElementById("upd-apply");
                if (applyBtn) { applyBtn.disabled = false; applyBtn.textContent = "Atualizar agora"; }
                const checkBtn = document.getElementById("upd-check");
                if (checkBtn) checkBtn.disabled = false;
                return;
            }
            schedulePollProgress(POLL_INTERVAL_MS);
        } finally {
            state.pollInFlight = false;
        }
    }

    function pollProgress() {
        if (state.reconnecting) return;
        stopPollProgress();
        state.polling = true;
        state.pollErrors = 0;
        schedulePollProgress(POLL_INTERVAL_MS);
    }

    function schedulePeriodicRefresh() {
        setTimeout(() => {
            refresh(false).finally(schedulePeriodicRefresh);
        }, PERIODIC_REFRESH_MS);
    }

    async function restartServer() {
        setUpdFeedback("");
        try {
            const res = await apiJson("/api/update/restart", "POST");
            if (!res.restart_supported) {
                setUpdFeedback(res.message, "warn");
                return;
            }
            const btn = document.getElementById("upd-restart");
            btn.disabled = true;
            btn.textContent = "Reiniciando...";
            waitForServerAndReload(120000, () => {
                setUpdFeedback("O servidor não voltou a tempo. Abra o Banido Studio de novo pelo atalho da Área de Trabalho.", "error");
            });
        } catch (e) {
            setUpdFeedback(formatApiError(e), "error");
        }
    }

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && state.polling && !state.reconnecting && !state.pollInFlight) {
            if (state.pollTimer !== null) {
                clearTimeout(state.pollTimer);
                state.pollTimer = null;
            }
            runPollProgressTick(state.pollToken);
        }
    });

    document.addEventListener("DOMContentLoaded", () => {
        buildDom();
        // Primeira verificação um pouco depois do carregamento, para não competir com a lista de vídeos
        setTimeout(() => {
            if (!state.info && !state.loading) refresh(false);
        }, 2500);
        // Revalida a cada 6 h com a página aberta (o servidor ainda mantém cache de 10 min)
        schedulePeriodicRefresh();
    });
})();
