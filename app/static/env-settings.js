// Configurações avançadas: edita as opções do arquivo .env sem abrir o arquivo.
// Usa window.fetch (já com o token X-Banido-Token injetado pelo programa).
(function () {
    "use strict";

    let info = null;
    let pickingFolder = false;

    function $(id) { return document.getElementById(id); }

    function controlHtml(f, value) {
        const key = escapeHtml(f.key);
        const id = "env-" + key;
        if (f.kind === "choice") {
            const opts = f.options.map(([v, l]) => `<option value="${escapeHtml(v)}"${v === value ? " selected" : ""}>${escapeHtml(l)}</option>`).join("");
            return `<select id="${id}" data-key="${key}"${f.help ? ` aria-describedby="${id}-help"` : ""}>${opts}</select>`;
        }
        if (f.kind === "bool") {
            return `<select id="${id}" data-key="${key}"${f.help ? ` aria-describedby="${id}-help"` : ""}>
                <option value="1"${value === "1" ? " selected" : ""}>Ligado</option>
                <option value="0"${value === "0" ? " selected" : ""}>Desligado</option></select>`;
        }
        if (f.kind === "number") {
            const step = f.integer ? "1" : "any";
            return `<input type="number" id="${id}" data-key="${key}" value="${escapeHtml(value)}" min="${escapeHtml(f.minimum)}" max="${escapeHtml(f.maximum)}" step="${escapeHtml(step)}" inputmode="${f.integer ? "numeric" : "decimal"}" autocomplete="off"${f.help ? ` aria-describedby="${id}-help"` : ""}>`;
        }
        const ph = f.default ? ` placeholder="${escapeHtml(f.default)}"` : "";
        const input = `<input type="text" id="${id}" data-key="${key}" value="${escapeHtml(value)}"${ph} autocomplete="${escapeHtml(resolveAutocompleteToken(f.kind === "folder" ? "off" : f.autocomplete))}"${f.help ? ` aria-describedby="${id}-help"` : ""}>`;
        if (f.kind === "folder") {
            const pick = info.can_pick_folder
                ? `<button type="button" class="btn-secondary env-pick" data-target="${id}" data-title="${escapeHtml(f.label)}">Escolher pasta...</button>` : "";
            return `<div class="setup-row">${input}${pick}</div>`;
        }
        return input;
    }

    function fieldHtml(f, value) {
        const key = escapeHtml(f.key);
        const help = f.help ? `<small id="env-${key}-help">${escapeHtml(f.help)}</small>` : "";
        const opt = f.optional ? ` <span class="setup-optional">(opcional)</span>` : "";
        return `<div class="form-group env-field"><label for="env-${key}"><strong>${escapeHtml(f.label)}</strong>${opt}</label>${controlHtml(f, value)}<small id="env-${key}-error" class="env-field-error" data-error-for="${key}" hidden></small>${help}</div>`;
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
                return `<details class="env-group"><summary>${escapeHtml(g.name)}</summary>${inner}</details>`;
            }
            return `<section class="env-group"><h4>${escapeHtml(g.name)}</h4>${inner}</section>`;
        }).join("");
    }

    let eventsBound = false;

    function bindBodyEvents() {
        const body = $("env-body");
        if (!body || eventsBound) return;
        eventsBound = true;
        body.addEventListener("click", (ev) => {
            const btn = ev.target.closest(".env-pick");
            if (btn) pickFolder(btn);
        });
        const onEdit = (ev) => {
            const el = ev.target.closest("[data-key]");
            if (el) {
                clearFieldError(el.dataset.key);
                window.BanidoSettings?.updateDirtyState?.();
            }
        };
        body.addEventListener("input", onEdit);
        body.addEventListener("change", onEdit);
    }

    function findFieldErrorEl(key) {
        if (!key) return null;
        return $("env-" + key + "-error")
            || Array.from(document.querySelectorAll("#env-body .env-field-error")).find(el => el.dataset.errorFor === key)
            || null;
    }

    function clearFieldError(key) {
        const errorEl = findFieldErrorEl(key);
        let clearedControl = false;
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            if (el.dataset.key === key) {
                clearFieldErrorState(el, errorEl);
                clearedControl = true;
            }
        });
        if (!clearedControl && errorEl) {
            clearFieldErrorState(null, errorEl);
        }
    }

    function clearFieldErrors() {
        const handledErrors = new Set();
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            const errorEl = findFieldErrorEl(el.dataset.key);
            clearFieldErrorState(el, errorEl);
            if (errorEl) handledErrors.add(errorEl);
        });
        document.querySelectorAll("#env-body .env-field-error").forEach(el => {
            if (!handledErrors.has(el)) {
                clearFieldErrorState(null, el);
            }
        });
    }

    function showFieldErrors(errors) {
        clearFieldErrors();
        const keys = Object.keys(errors || {});
        let firstInput = null;
        const handledErrors = new Set();
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            const key = el.dataset.key;
            const msg = errors[key];
            if (!msg) return;
            const errorEl = findFieldErrorEl(key);
            setFieldError(el, errorEl, msg);
            if (errorEl) handledErrors.add(errorEl);
            const group = el.closest("details.env-group");
            if (group) group.open = true;
            if (!firstInput) firstInput = el;
        });
        document.querySelectorAll("#env-body .env-field-error").forEach(el => {
            if (handledErrors.has(el)) return;
            const msg = errors[el.dataset.errorFor];
            if (!msg) return;
            setFieldError(null, el, msg);
        });
        if (firstInput) {
            scrollIntoViewRespectingMotion(firstInput, { block: "center" });
            firstInput.focus({ preventScroll: true });
        }
        return keys.length;
    }

    async function load() {
        const body = $("env-body");
        if (!body) return;
        bindBodyEvents();
        try {
            info = await apiJson("/api/env-settings");
            body.innerHTML = bodyHtml();
            showInlineFeedback("env-feedback", "");
        } catch (e) {
            body.textContent = "Não foi possível carregar as opções de pastas e transcrição.";
            showInlineFeedback("env-feedback", formatApiError(e), "error");
        }
        window.BanidoSettings?.updateDirtyState?.();
    }

    async function pickFolder(btn) {
        if (pickingFolder) {
            showInlineFeedback("env-feedback", "Já existe uma janela de seleção de pasta aberta. Feche ou conclua a janela atual.", "error");
            return;
        }
        const input = $(btn.dataset.target);
        const label = btn.textContent;
        const allPickButtons = Array.from(document.querySelectorAll("#env-body .env-pick"));
        pickingFolder = true;
        allPickButtons.forEach(el => { el.disabled = true; });
        btn.textContent = "Aguardando...";
        showInlineFeedback("env-feedback", "Uma janela de pastas foi aberta. Se não aparecer, procure por ela na barra de tarefas.", "info");
        try {
            const res = await apiJson("/api/env-settings/pick-folder?title=" + encodeURIComponent(btn.dataset.title || "Escolha a pasta"), "POST");
            if (res.folder) {
                input.value = res.folder;
                if (input.dataset.key) clearFieldError(input.dataset.key);
                window.BanidoSettings?.updateDirtyState?.();
            }
            showInlineFeedback("env-feedback", "");
        } catch (e) {
            showInlineFeedback("env-feedback", formatApiError(e), "error");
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

    function getDirtyCount() {
        if (!info || !info.values) return 0;
        let count = 0;
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            const baseline = info.values[el.dataset.key] || "";
            if (el.value !== baseline) count += 1;
        });
        return count;
    }

    function reset() {
        if (!info || !info.values) return;
        document.querySelectorAll("#env-body [data-key]").forEach(el => {
            el.value = info.values[el.dataset.key] || "";
        });
        clearFieldErrors();
        showInlineFeedback("env-feedback", "");
    }

    async function save(createMissingFolders = false) {
        if (!info) return { ok: true, restart_needed: false, restart_supported: false };
        const allowCreate = createMissingFolders === true;
        clearFieldErrors();
        showInlineFeedback("env-feedback", "Salvando...", "info");
        try {
            const values = collect();
            const res = await apiJson("/api/env-settings", "POST", {
                values,
                create_missing_folders: allowCreate,
            });
            info.values = { ...info.values, ...values };
            showInlineFeedback("env-feedback", "");
            return {
                ok: true,
                restart_needed: Boolean(res.restart_needed),
                restart_supported: Boolean(res.restart_supported),
            };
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
                const msg = n === 1 ? "Corrija o campo destacado acima." : `Corrija os ${n} campos destacados acima.`;
                showInlineFeedback("env-feedback", msg, "error");
                return { ok: false, message: msg };
            }
            showInlineFeedback("env-feedback", formatApiError(e), "error");
            return { ok: false, message: formatApiError(e) };
        }
    }

    window.BanidoEnvSettings = {
        load,
        getDirtyCount,
        hasChanges: () => getDirtyCount() > 0,
        reset,
        save,
        clearFieldErrors,
    };

    document.addEventListener("DOMContentLoaded", bindBodyEvents);
})();
