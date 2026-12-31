// Conferir o OBS (E5): mostra como o OBS está, deixa escolher e editar, mostra o que vai mudar e só aplica com confirmação.
// Usa window.fetch (o programa já injeta o token X-Banido-Token).
(function () {
    "use strict";

    let state = null;
    let previewTimer = null;
    let feedbackKind = "";
    let clearFeedbackOnPreview = false;
    let previewHadError = false;

    function $(id) { return document.getElementById(id); }

    function setFeedback(message, kind = "info") {
        feedbackKind = message ? kind : "";
        showInlineFeedback("obs-feedback", message, kind);
    }

    const OBS_RUNNING_WARN_TEXT = "O OBS está aberto. Você pode escolher e ver o que mudaria, mas para aplicar é preciso fechar o OBS. O que aparece aqui é o último estado que o OBS salvou.";

    function updateRunningWarn() {
        const warn = $("obs-running-warn");
        if (!warn) return;
        const textEl = typeof warn.querySelector === "function" ? warn.querySelector("p") : null;
        if (typeof revealLiveRegion === "function") {
            if (state?.obs_running) {
                revealLiveRegion(warn, () => {
                    if (textEl) textEl.textContent = OBS_RUNNING_WARN_TEXT;
                }, {
                    role: "alert",
                    clear: () => { if (textEl) textEl.textContent = ""; },
                });
            } else {
                revealLiveRegion(warn, null, {
                    role: "alert",
                    clear: () => { if (textEl) textEl.textContent = ""; },
                });
            }
        } else {
            warn.hidden = !state?.obs_running;
        }
    }

    function tracksText(t) {
        if (!t || !t.length) return "nenhuma";
        return t.length === 1 ? `faixa ${t[0]}` : `faixas ${t.slice(0, -1).join(", ")} e ${t[t.length - 1]}`;
    }

    function buildModal() {
        if ($("obs-modal")) return;
        const modal = document.createElement("dialog");
        modal.className = "app-dialog modal-card setup-card obs-card";
        modal.id = "obs-modal";
        modal.setAttribute("closedby", "closerequest");
        modal.setAttribute("aria-labelledby", "obs-title");
        modal.innerHTML = `
            <div class="modal-header">
                <h3 id="obs-title">Conferir o OBS</h3>
                <button id="obs-close" class="btn-close" type="button" aria-label="Fechar">Fechar</button>
            </div>
            <div class="modal-body">
                <p class="setup-intro">Aqui você vê como o áudio do OBS está configurado e escolhe o que mudar. <strong>Nada muda no OBS até você clicar em Aplicar</strong>, e antes disso o programa guarda uma cópia de segurança. Dá para desfazer depois.</p>
                <div id="obs-body"></div>
                <p id="obs-feedback" class="setup-feedback" role="status" aria-atomic="true" hidden></p>
            </div>
            <div class="modal-footer setup-footer">
                <button type="button" id="obs-undo" class="btn-secondary" hidden>Desfazer a última alteração</button>
                <span class="obs-footer-right">
                    <button type="button" id="obs-cancel" class="btn-secondary">Fechar sem aplicar</button>
                    <button type="button" id="obs-apply" class="btn-primary">Aplicar no OBS</button>
                </span>
            </div>`;
        document.body.appendChild(modal);
        $("obs-close").addEventListener("click", close);
        $("obs-cancel").addEventListener("click", close);
        $("obs-apply").addEventListener("click", apply);
        $("obs-undo").addEventListener("click", undo);
        $("obs-body").addEventListener("change", () => schedulePreview(true));
    }

    function choice() {
        const roles = {};
        document.querySelectorAll("#obs-body select[data-key]").forEach(s => { roles[s.dataset.key] = s.value; });
        return {
            layout: document.querySelector('#obs-body input[name="obs-layout"]:checked')?.value || "6",
            roles,
            add_filters: Boolean($("obs-filters")?.checked),
        };
    }

    let previewSeq = 0;
    const escSel = (v) => (typeof CSS !== "undefined" && typeof CSS.escape === "function" ? CSS.escape(v) : String(v).replace(/["\\]/g, "\\$&"));

    function renderBody() {
        const body = $("obs-body");
        if (!state.found) {
            body.innerHTML = `<p class="obs-warn">${escapeHtml(state.message)}</p>`;
            return;
        }
        const layouts = state.layouts.map(l => `
            <label class="obs-layout"><input type="radio" name="obs-layout" value="${escapeHtml(l.id)}"${l.id === state.default_layout ? " checked" : ""}>
                <span><strong>${escapeHtml(l.label)}</strong><small>${escapeHtml(l.help)}</small></span></label>`).join("");
        const rows = state.sources.map(s => `
            <tr>
                <td>${escapeHtml(s.name)}</td>
                <td>${escapeHtml(tracksText(s.tracks_now))}</td>
                <td><select data-key="${escapeHtml(s.key)}" aria-label="Função de ${escapeHtml(s.name)}">
                    ${state.roles.map(r => `<option value="${escapeHtml(r.id)}"${r.id === s.role ? " selected" : ""}>${escapeHtml(r.label)}</option>`).join("")}
                </select></td>
                <td class="obs-new" data-new-for="${escapeHtml(s.key)}">-</td>
            </tr>`).join("");
        body.innerHTML = `
            <p class="obs-scene">Configuração lida: <code>${escapeHtml(state.scene_name)}</code>${state.profile_name ? ` · Perfil ativo: <code>${escapeHtml(state.profile_name)}</code>` : ""}</p>
            <div id="obs-running-warn" class="obs-warn" role="alert" aria-atomic="true"${state.obs_running ? "" : " hidden"}>
                <p>O OBS está aberto. Você pode escolher e ver o que mudaria, mas para aplicar é preciso fechar o OBS. O que aparece aqui é o último estado que o OBS salvou.</p>
                <button type="button" id="obs-recheck" class="btn-secondary btn-sm">Verificar de novo</button>
            </div>
            <p id="obs-mode-warn" class="obs-warn" role="status" aria-atomic="true"${state.simple_mode_warning ? "" : " hidden"}>${escapeHtml(state.simple_mode_warning || "")}</p>
            <h4>1. Quantas faixas de áudio gravar</h4>
            <div class="obs-layouts">${layouts}</div>
            <h4>2. O que é cada fonte de áudio</h4>
            <p class="obs-help">Escolha a função de cada fonte. O programa coloca cada uma na faixa certa. Em “Não mexer nesta fonte” nada é alterado.</p>
            <div class="obs-table-wrap"><table class="obs-table">
                <thead><tr><th scope="col">Fonte no OBS</th><th scope="col">Faixas hoje</th><th scope="col">Função</th><th scope="col">Ficará em</th></tr></thead>
                <tbody>${rows}</tbody></table></div>
            <h4>3. Melhorar a voz</h4>
            <label class="check-row"><input type="checkbox" id="obs-filters" checked>
                <span>Acrescentar compressor e limitador no seu microfone e no Discord (recomendado). Filtros que você já tem são mantidos.</span></label>
            <h4>O que vai mudar</h4>
            <div id="obs-diff" class="obs-diff" role="status" aria-atomic="true">Calculando...</div>`;
        const recheckBtn = $("obs-recheck");
        if (recheckBtn) recheckBtn.addEventListener("click", recheckObs);
        schedulePreview(false);
    }

    function schedulePreview(clearFeedback = false) {
        clearTimeout(previewTimer);
        if (clearFeedback) clearFeedbackOnPreview = true;
        previewSeq += 1;
        const applyBtn = $("obs-apply");
        if (applyBtn) applyBtn.disabled = true;
        previewTimer = setTimeout(runPreview, 150);
    }

    async function runPreview() {
        if (!state?.found) return;
        const seq = ++previewSeq;
        const applyBtn = $("obs-apply");
        if (applyBtn) applyBtn.disabled = true;
        try {
            const res = await apiJson("/api/obs/preview", "POST", choice());
            if (seq !== previewSeq || !state?.found) return;
            if (typeof res.obs_running === "boolean") {
                state.obs_running = res.obs_running;
                updateRunningWarn();
            }
            document.querySelectorAll("#obs-body [data-new-for]").forEach(td => { td.textContent = "não muda"; });
            res.plan.forEach(p => {
                const td = document.querySelector(`#obs-body [data-new-for="${escSel(p.key)}"]`);
                if (td) td.textContent = tracksText(p.tracks_new);
            });
            const modeWarn = $("obs-mode-warn");
            if (modeWarn) {
                const modeMsg = res.simple_mode_warning || "";
                if (typeof revealLiveRegion === "function") {
                    revealLiveRegion(modeWarn, modeMsg, { role: "status" });
                } else {
                    modeWarn.textContent = modeMsg;
                    modeWarn.hidden = !modeMsg;
                }
            }
            const box = $("obs-diff");
            if (!res.diff.length) {
                box.textContent = "Nada a mudar: o OBS já está assim.";
            } else {
                box.innerHTML = "<ul>" + res.diff.map(d =>
                    `<li><strong>${escapeHtml(d.name)}</strong> (${escapeHtml(d.role_label)}): ${d.changes.map(escapeHtml).join("; ")}.</li>`).join("") + "</ul>";
            }
            if (applyBtn) applyBtn.disabled = !res.diff.length || Boolean(state.obs_running);
            if (clearFeedbackOnPreview || previewHadError) {
                clearFeedbackOnPreview = false;
                previewHadError = false;
                setFeedback("");
            }
        } catch (e) {
            if (seq !== previewSeq) return;
            if (applyBtn) applyBtn.disabled = true;
            previewHadError = true;
            setFeedback(formatApiError(e), "error");
        }
    }

    async function recheckObs() {
        const recheckBtn = $("obs-recheck");
        if (recheckBtn) recheckBtn.disabled = true;
        try {
            const fresh = await apiJson("/api/obs/state");
            if (!fresh.found) {
                state = fresh;
                renderBody();
                $("obs-undo").hidden = !state.can_undo;
                $("obs-apply").hidden = !state.found;
                return;
            }
            if (!state) state = fresh;
            state.obs_running = Boolean(fresh.obs_running);
            state.base_hash = fresh.base_hash;
            state.can_undo = Boolean(fresh.can_undo);
            $("obs-undo").hidden = !state.can_undo;
            updateRunningWarn();
            if (feedbackKind === "error") clearFeedbackOnPreview = true;
            clearTimeout(previewTimer);
            await runPreview();
        } catch (e) {
            previewHadError = true;
            setFeedback(formatApiError(e), "error");
        } finally {
            if (recheckBtn) recheckBtn.disabled = false;
        }
    }

    async function apply() {
        if (!(await confirmDialog({
            title: "Aplicar mudanças no OBS",
            message: "Aplicar estas mudanças no OBS? O programa guarda uma cópia de segurança antes.",
            confirmLabel: "Aplicar",
        }))) return;
        $("obs-apply").disabled = true;
        previewHadError = false;
        setFeedback("Aplicando...", "info");
        try {
            const res = await apiJson("/api/obs/apply", "POST", { ...choice(), base_hash: state.base_hash, confirm: true });
            setFeedback(res.message + (res.changed ? " Abra o OBS para conferir." : ""), "ok");
            await load();
        } catch (e) {
            setFeedback(formatApiError(e), "error");
            $("obs-apply").disabled = false;
        }
    }

    async function undo() {
        if (!(await confirmDialog({
            title: "Desfazer alteração no OBS",
            message: "Voltar o OBS para a última cópia de segurança?",
            confirmLabel: "Voltar cópia",
            danger: true,
        }))) return;
        try {
            const res = await apiJson("/api/obs/undo", "POST", { confirm: true });
            previewHadError = false;
            await load();
            setFeedback(res.message, "ok");
        } catch (e) {
            setFeedback(formatApiError(e), "error");
        }
    }

    async function load() {
        previewSeq += 1;
        clearTimeout(previewTimer);
        clearFeedbackOnPreview = false;
        $("obs-apply").disabled = true;
        try {
            state = await apiJson("/api/obs/state");
        } catch (e) {
            state = { found: false, message: formatApiError(e), roles: [], layouts: [], sources: [] };
        }
        renderBody();
        $("obs-undo").hidden = !state.can_undo;
        $("obs-apply").hidden = !state.found;
    }

    async function open() {
        buildModal();
        previewHadError = false;
        clearFeedbackOnPreview = false;
        setFeedback("");
        openDialogModal($("obs-modal"));
        $("obs-body").textContent = "Lendo a configuração do OBS...";
        await load();
    }

    function close() {
        previewSeq += 1;
        clearTimeout(previewTimer);
        closeDialog($("obs-modal"));
    }

    function addOpenButton() {
        if ($("btn-open-obs")) return;
        const slot = $("sidebar-tool-slot-obs") || $("sidebar-tools-menu");
        if (slot) {
            const btn = document.createElement("button");
            btn.id = "btn-open-obs";
            btn.type = "button";
            btn.className = "sidebar-tool-item";
            btn.setAttribute("role", "menuitem");
            btn.textContent = "Conferir o OBS";
            btn.title = "Ver e ajustar as faixas de áudio do OBS, sem mexer em nada até você confirmar";
            btn.addEventListener("click", open);
            slot.appendChild(btn);
            return;
        }
        const host = $("btn-open-fila") || $("btn-open-history");
        if (!host) return;
        const btn = document.createElement("button");
        btn.id = "btn-open-obs";
        btn.type = "button";
        btn.className = host.className;
        btn.textContent = "Conferir o OBS";
        btn.title = "Ver e ajustar as faixas de áudio do OBS, sem mexer em nada até você confirmar";
        btn.addEventListener("click", open);
        host.parentNode.insertBefore(btn, host.nextSibling);
    }

    document.addEventListener("DOMContentLoaded", addOpenButton);
})();
