// Conferir o OBS (E5): mostra como o OBS está, deixa escolher e editar, mostra o que vai mudar e só aplica com confirmação.
// Usa window.fetch (o programa já injeta o token X-Banido-Token).
(function () {
    "use strict";

    let state = null;
    let previewTimer = null;

    function $(id) { return document.getElementById(id); }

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
                <p id="obs-feedback" class="setup-feedback" hidden></p>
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
        $("obs-body").addEventListener("change", schedulePreview);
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
        const aviso = state.obs_running
            ? `<p class="obs-warn">O OBS está aberto. Você pode escolher e ver o que mudaria, mas para aplicar é preciso fechar o OBS. O que aparece aqui é o último estado que o OBS salvou.</p>`
            : "";
        body.innerHTML = `
            <p class="obs-scene">Configuração lida: <code>${escapeHtml(state.scene_name)}</code>${state.profile_name ? ` · Perfil ativo: <code>${escapeHtml(state.profile_name)}</code>` : ""}</p>
            ${aviso}
            <p id="obs-mode-warn" class="obs-warn"${state.simple_mode_warning ? "" : " hidden"}>${escapeHtml(state.simple_mode_warning || "")}</p>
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
            <div id="obs-diff" class="obs-diff">Calculando...</div>`;
        schedulePreview();
    }

    function schedulePreview() {
        clearTimeout(previewTimer);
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
            document.querySelectorAll("#obs-body [data-new-for]").forEach(td => { td.textContent = "não muda"; });
            res.plan.forEach(p => {
                const td = document.querySelector(`#obs-body [data-new-for="${escSel(p.key)}"]`);
                if (td) td.textContent = tracksText(p.tracks_new);
            });
            const modeWarn = $("obs-mode-warn");
            if (modeWarn) {
                modeWarn.textContent = res.simple_mode_warning || "";
                modeWarn.hidden = !res.simple_mode_warning;
            }
            const box = $("obs-diff");
            if (!res.diff.length) {
                box.textContent = "Nada a mudar: o OBS já está assim.";
            } else {
                box.innerHTML = "<ul>" + res.diff.map(d =>
                    `<li><strong>${escapeHtml(d.name)}</strong> (${escapeHtml(d.role_label)}): ${d.changes.map(escapeHtml).join("; ")}.</li>`).join("") + "</ul>";
            }
            if (applyBtn) applyBtn.disabled = !res.diff.length || state.obs_running;
            showInlineFeedback("obs-feedback", "");
        } catch (e) {
            if (seq !== previewSeq) return;
            if (applyBtn) applyBtn.disabled = true;
            showInlineFeedback("obs-feedback", formatApiError(e), "error");
        }
    }

    async function apply() {
        if (!(await confirmDialog({
            title: "Aplicar mudanças no OBS",
            message: "Aplicar estas mudanças no OBS? O programa guarda uma cópia de segurança antes.",
            confirmLabel: "Aplicar",
        }))) return;
        $("obs-apply").disabled = true;
        showInlineFeedback("obs-feedback", "Aplicando...", "info");
        try {
            const res = await apiJson("/api/obs/apply", "POST", { ...choice(), base_hash: state.base_hash, confirm: true });
            showInlineFeedback("obs-feedback", res.message + (res.changed ? " Abra o OBS para conferir." : ""), "ok");
            await load();
        } catch (e) {
            showInlineFeedback("obs-feedback", formatApiError(e), "error");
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
            await load();
            showInlineFeedback("obs-feedback", res.message, "ok");
        } catch (e) {
            showInlineFeedback("obs-feedback", formatApiError(e), "error");
        }
    }

    async function load() {
        previewSeq += 1;
        clearTimeout(previewTimer);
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
        showInlineFeedback("obs-feedback", "");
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
        const host = $("btn-open-fila") || $("btn-open-history");
        if (!host || $("btn-open-obs")) return;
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
