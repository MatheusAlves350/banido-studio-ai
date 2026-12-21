// Configurações avançadas: edita as opções do arquivo .env sem abrir o arquivo.
// Usa window.fetch (já com o token X-Banido-Token injetado pelo programa).
(function () {
    "use strict";

    let info = null;
    let pickingFolder = false;

    async function api(path, method = "GET", body) {
        const opts = { method };
        if (body !== undefined) {
            opts.headers = { "Content-Type": "application/json" };
            opts.body = JSON.stringify(body);
        }
        const res = await fetch(path, opts);
        let data = {};
        try { data = await res.json(); } catch (_) {}
        if (!res.ok) {
            const err = new Error(data.detail || `Erro ${res.status}`);
            err.status = res.status;
            err.errors = data.errors || null;
            err.data = data;
            throw err;
        }
        return data;
    }

    function $(id) { return document.getElementById(id); }
    function esc(s) {
        return String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
    }

    function controlHtml(f, value) {
        const key = esc(f.key);
        const id = "env-" + key;
        if (f.kind === "choice") {
            const opts = f.options.map(([v, l]) => `<option value="${esc(v)}"${v === value ? " selected" : ""}>${esc(l)}</option>`).join("");
            return `<select id="${id}" data-key="${key}">${opts}</select>`;
        }
        if (f.kind === "bool") {
            return `<select id="${id}" data-key="${key}">
                <option value="1"${value === "1" ? " selected" : ""}>Ligado</option>
                <option value="0"${value === "0" ? " selected" : ""}>Desligado</option></select>`;
        }
        if (f.kind === "number") {
            const step = f.integer ? "1" : "any";
            return `<input type="number" id="${id}" data-key="${key}" value="${esc(value)}" min="${esc(f.minimum)}" max="${esc(f.maximum)}" step="${esc(step)}" inputmode="${f.integer ? "numeric" : "decimal"}" autocomplete="off">`;
        }
        const ph = f.default ? ` placeholder="${esc(f.default)}"` : "";
        const input = `<input type="text" id="${id}" data-key="${key}" value="${esc(value)}"${ph} autocomplete="off">`;
        if (f.kind === "folder") {
            const pick = info.can_pick_folder
                ? `<button type="button" class="btn-secondary env-pick" data-target="${id}" data-title="${esc(f.label)}">Escolher pasta...</button>` : "";
            return `<div class="setup-row">${input}${pick}</div>`;
        }
        return input;
    }

    function fieldHtml(f, value) {
        const key = esc(f.key);
        const help = f.help ? `<small>${esc(f.help)}</small>` : "";
        const opt = f.optional ? ` <span class="setup-optional">(opcional)</span>` : "";
        return `<div class="form-group env-field"><label for="env-${key}"><strong>${esc(f.label)}</strong>${opt}</label>${controlHtml(f, value)}<small class="env-field-error" data-error-for="${key}" role="alert" hidden></small>${help}</div>`;
    }

    function bodyHtml() {
        const groups = [];
        info.fields.forEach(f => {
            let g = groups.find(x => x.name === f.group);
            if (!g) { g = { name: f.group, advanced: f.advanced, fields: [] }; groups.push(g); }
            g.fields.push(f);
        });
        return groups.map(g => {
            const inner = g.fields.map(f => fieldHtml(f, info.values[f.key] || "")).join("");
            if (g.advanced) {
                return `<details class="env-group"><summary>${esc(g.name)}</summary>${inner}</details>`;
            }
            return `<section class="env-group"><h4>${esc(g.name)}</h4>${inner}</section>`;
        }).join("");
    }

    function buildModal() {
        if ($("env-modal")) return;
        const modal = document.createElement("dialog");
        modal.className = "app-dialog modal-card setup-card env-card";
        modal.id = "env-modal";
        modal.setAttribute("closedby", "closerequest");
        modal.setAttribute("aria-labelledby", "env-title");
        modal.innerHTML = `
            <div class="modal-header">
                <h3 id="env-title">Configurações avançadas</h3>
                <button id="env-close" class="btn-close" type="button" aria-label="Fechar">✕</button>
            </div>
            <div class="modal-body">
                <p class="setup-intro">Aqui você muda o jeito que o programa trabalha. Se não tiver certeza, deixe como está: os valores atuais já funcionam. As chaves de API ficam na tela de Configurações.</p>
                <div id="env-body"></div>
                <p id="env-feedback" class="setup-feedback" hidden></p>
            </div>
            <div class="modal-footer setup-footer">
                <button type="button" id="env-cancel" class="btn-secondary">Cancelar</button>
                <button type="button" id="env-save" class="btn-primary">Salvar e reiniciar</button>
            </div>`;
        document.body.appendChild(modal);
        $("env-close").addEventListener("click", close);
        $("env-cancel").addEventListener("click", close);
        $("env-save").addEventListener("click", save);
        $("env-body").addEventListener("click", (ev) => {
            const btn = ev.target.closest(".env-pick");
            if (btn) pickFolder(btn);
        });
        const onEdit = (ev) => {
            const el = ev.target.closest("[data-key]");
            if (el) clearFieldError(el.dataset.key);
        };
        $("env-body").addEventListener("input", onEdit);
        $("env-body").addEventListener("change", onEdit);
    }

    function clearFieldError(key) {
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            if (el.dataset.key === key) {
                el.classList.remove("is-invalid");
                el.removeAttribute("aria-invalid");
            }
        });
        document.querySelectorAll("#env-body .env-field-error").forEach(el => {
            if (el.dataset.errorFor === key) {
                el.textContent = "";
                el.hidden = true;
            }
        });
    }

    function clearFieldErrors() {
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            el.classList.remove("is-invalid");
            el.removeAttribute("aria-invalid");
        });
        document.querySelectorAll("#env-body .env-field-error").forEach(el => {
            el.textContent = "";
            el.hidden = true;
        });
    }

    function showFieldErrors(errors) {
        clearFieldErrors();
        const keys = Object.keys(errors || {});
        let firstInput = null;
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            const msg = errors[el.dataset.key];
            if (!msg) return;
            el.classList.add("is-invalid");
            el.setAttribute("aria-invalid", "true");
            const group = el.closest("details.env-group");
            if (group) group.open = true;
            if (!firstInput) firstInput = el;
        });
        document.querySelectorAll("#env-body .env-field-error").forEach(el => {
            const msg = errors[el.dataset.errorFor];
            if (!msg) return;
            el.textContent = msg;
            el.hidden = false;
        });
        if (firstInput) {
            firstInput.scrollIntoView({ block: "center", behavior: "smooth" });
            firstInput.focus({ preventScroll: true });
        }
        return keys.length;
    }

    function feedback(text, kind) {
        const el = $("env-feedback");
        el.hidden = !text;
        el.textContent = text || "";
        el.className = "setup-feedback" + (kind ? " is-" + kind : "");
    }

    function close() {
        const modal = $("env-modal");
        if (modal) closeDialog(modal);
    }

    async function open() {
        try {
            info = await api("/api/env-settings");
        } catch (e) {
            showToast("Não consegui carregar as configurações: " + e.message, { kind: "error" });
            return;
        }
        buildModal();
        $("env-body").innerHTML = bodyHtml();
        $("env-save").hidden = false;
        $("env-save").disabled = false;
        feedback("");
        openDialogModal($("env-modal"));
    }

    async function pickFolder(btn) {
        if (pickingFolder) {
            feedback("Já existe uma janela de seleção de pasta aberta. Feche ou conclua a janela atual.", "error");
            return;
        }
        const input = $(btn.dataset.target);
        const label = btn.textContent;
        const allPickButtons = Array.from(document.querySelectorAll("#env-body .env-pick"));
        pickingFolder = true;
        allPickButtons.forEach(el => { el.disabled = true; });
        btn.textContent = "Aguardando...";
        feedback("Uma janela de pastas foi aberta. Se não aparecer, procure por ela na barra de tarefas.", "info");
        try {
            const res = await api("/api/env-settings/pick-folder?title=" + encodeURIComponent(btn.dataset.title || "Escolha a pasta"), "POST");
            if (res.folder) {
                input.value = res.folder;
                if (input.dataset.key) clearFieldError(input.dataset.key);
            }
            feedback("");
        } catch (e) {
            feedback(e.message, "error");
        } finally {
            pickingFolder = false;
            allPickButtons.forEach(el => { el.disabled = false; });
            btn.textContent = label;
        }
    }

    function collect() {
        const values = {};
        document.querySelectorAll("#env-body [data-key]").forEach(el => { values[el.dataset.key] = el.value; });
        return values;
    }

    function waitForServerAndReload(timeoutMs) {
        let wentDown = false;
        const started = Date.now();
        const timer = setInterval(async () => {
            try {
                const r = await fetch("/api/status", { cache: "no-store" });
                if ((r.ok || r.status === 401 || r.status === 403) && (wentDown || Date.now() - started > 6000)) {
                    clearInterval(timer);
                    location.reload();
                }
            } catch (_) {
                wentDown = true;
            }
            if (Date.now() - started > timeoutMs) {
                clearInterval(timer);
                feedback("O programa não voltou a tempo. Abra o Banido Studio de novo pelo atalho.", "error");
            }
        }, 1000);
    }

    async function save(createMissingFolders = false) {
        const allowCreate = createMissingFolders === true;
        const btn = $("env-save");
        btn.disabled = true;
        clearFieldErrors();
        feedback("Salvando...", "info");
        try {
            const res = await api("/api/env-settings", "POST", {
                values: collect(),
                create_missing_folders: allowCreate,
            });
            if (!res.restart_needed) {
                feedback("Nada mudou. Nenhuma alteração foi salva.", "ok");
                btn.disabled = false;
                return;
            }
            if (res.restart_supported) {
                feedback("Configurações salvas. Reiniciando o programa para aplicar... (alguns segundos)", "ok");
                await api("/api/update/restart", "POST");
                waitForServerAndReload(120000);
            } else {
                feedback("Configurações salvas. Feche a janela do programa e abra o Banido Studio de novo pelo atalho para aplicar.", "ok");
                btn.hidden = true;
            }
        } catch (e) {
            if (!allowCreate && e.data && e.data.can_create_missing_folders) {
                const list = e.data.missing_folders || [];
                const plural = list.length > 1;
                const confirmed = await confirmDialog({
                    title: plural ? "Criar pastas inexistentes?" : "Criar pasta inexistente?",
                    message: `${plural ? "As pastas abaixo ainda não existem" : "A pasta abaixo ainda não existe"}:\n\n${list.join("\n")}\n\nVerifique se o caminho foi digitado corretamente. Deseja criar ${plural ? "essas pastas" : "essa pasta"} agora?`,
                    confirmLabel: plural ? "Criar pastas e salvar" : "Criar pasta e salvar",
                    cancelLabel: "Corrigir caminho",
                });
                if (confirmed) {
                    return save(true);
                }
            }
            if (e.errors && Object.keys(e.errors).length > 0) {
                const n = showFieldErrors(e.errors);
                feedback(n === 1 ? "Corrija o campo destacado acima." : `Corrija os ${n} campos destacados acima.`, "error");
            } else {
                feedback(e.message, "error");
            }
            btn.disabled = false;
        }
    }

    // Botão dentro do modal de Configurações.
    function addOpenButton() {
        const host = $("instance-paths-info");
        if (!host || $("env-open")) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "env-open";
        btn.className = "btn-secondary";
        btn.style.marginTop = "10px";
        btn.style.marginRight = "8px";
        btn.textContent = "Configurações avançadas";
        btn.addEventListener("click", () => {
            const settings = $("settings-modal");
            if (settings?.open) {
                if (typeof closeDialog === "function") closeDialog(settings);
                else settings.close();
            }
            open();
        });
        host.parentNode.insertBefore(btn, host.nextSibling);
    }

    document.addEventListener("DOMContentLoaded", addOpenButton);
})();
