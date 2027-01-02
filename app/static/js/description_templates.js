// =========================================================================
// MODELOS DE DESCRIÇÃO DO YOUTUBE (perfis reutilizáveis com marcadores)
// =========================================================================
(function () {
    "use strict";

    const DEFAULT_PLACEHOLDERS = [
        { key: "resumo", token: "{{resumo}}", label: "Resumo", description: "Resumo da sessão gerado pela IA" },
        { key: "integrantes", token: "{{integrantes}}", label: "Integrantes", description: "Lista de participantes" },
        { key: "jogos", token: "{{jogos}}", label: "Jogos", description: "Jogo principal e outros jogos" },
        { key: "capitulos", token: "{{capitulos}}", label: "Capítulos", description: "Capítulos com horários" },
        { key: "assuntos", token: "{{assuntos}}", label: "Assuntos", description: "Bloco de assuntos da call" },
        { key: "melhores_momentos", token: "{{melhores_momentos}}", label: "Melhores momentos", description: "Destaques com horários" },
        { key: "ficha_tecnica", token: "{{ficha_tecnica}}", label: "Ficha técnica", description: "PC, OBS Studio e IA" },
        { key: "tags", token: "{{tags}}", label: "Tags", description: "Bloco de tags para o YouTube" },
    ];

    const KNOWN_KEYS = new Set(DEFAULT_PLACEHOLDERS.map(p => p.key));
    const PLACEHOLDER_RE = /\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g;

    let _profiles = [];
    let _defaultId = "";
    let _maxProfiles = 20;
    let _maxChars = 4000;
    let _youtubeMaxChars = 5000;
    let _placeholders = DEFAULT_PLACEHOLDERS.slice();
    let _sampleBlocks = {};

    let _selectedId = "";
    let _isCreatingNew = false;
    let _baseline = { name: "", body: "" };
    let _isBusy = false;
    let _initialized = false;

    function $(id) {
        return document.getElementById(id);
    }

    function fmtNum(n) {
        return Number(n || 0).toLocaleString("pt-BR");
    }

    function findUnknownPlaceholders(text) {
        const src = String(text || "");
        const unknown = [];
        const seen = new Set();
        PLACEHOLDER_RE.lastIndex = 0;
        let m = PLACEHOLDER_RE.exec(src);
        while (m !== null) {
            const rawKey = m[1].trim();
            const key = rawKey.toLowerCase();
            if (!KNOWN_KEYS.has(key)) {
                const token = `{{${rawKey}}}`;
                if (!seen.has(token)) {
                    seen.add(token);
                    unknown.push(token);
                }
            }
            m = PLACEHOLDER_RE.exec(src);
        }
        return unknown;
    }

    function renderPreviewText(templateBody) {
        const raw = String(templateBody || "").replace(/\r\n/g, "\n").replace(/\r/g, "\n");
        const rendered = raw.replace(PLACEHOLDER_RE, (_, rawKey) => {
            const key = String(rawKey || "").trim().toLowerCase();
            if (KNOWN_KEYS.has(key)) {
                return String(_sampleBlocks[key] || "");
            }
            return "";
        });
        return rendered
            .split("\n")
            .map(line => line.replace(/[ \t]+$/g, ""))
            .join("\n")
            .replace(/\n{3,}/g, "\n\n")
            .trim();
    }

    function notifyTemplatesChanged() {
        document.dispatchEvent(
            new CustomEvent("banido:description-templates-changed", {
                detail: {
                    profiles: _profiles.slice(),
                    default_template_id: _defaultId,
                },
            })
        );
    }

    function showTplFeedback(message, kind) {
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback("desc-tpl-feedback", message || "", kind || "info");
            return;
        }
        const el = $("desc-tpl-feedback");
        if (!el) return;
        el.textContent = message || "";
        el.hidden = !message;
    }

    function getCurrentDraft() {
        return {
            name: $("desc-tpl-name")?.value || "",
            body: $("desc-tpl-body")?.value || "",
        };
    }

    function isDraftDirty() {
        if (!_initialized && !_profiles.length) return false;
        const draft = getCurrentDraft();
        if (_isCreatingNew) {
            return Boolean(draft.name.trim() || draft.body.trim());
        }
        return draft.name !== _baseline.name || draft.body !== _baseline.body;
    }

    function updateEditorMeta() {
        const bodyEl = $("desc-tpl-body");
        const bodyVal = bodyEl ? bodyEl.value : "";

        const bodyCountEl = $("desc-tpl-body-count");
        if (bodyCountEl) {
            const len = bodyVal.length;
            const text = `${fmtNum(len)} / ${fmtNum(_maxChars)}`;
            if (typeof updateStatusBadge === "function") {
                updateStatusBadge(bodyCountEl, {
                    status: len > _maxChars ? "error" : len >= _maxChars * 0.9 ? "warn" : "",
                    text,
                    statusLabel: len > _maxChars ? "Acima do limite" : "",
                });
            } else {
                bodyCountEl.textContent = text;
            }
        }

        const unknown = findUnknownPlaceholders(bodyVal);
        const warnEl = $("desc-tpl-warning");
        if (warnEl) {
            if (unknown.length > 0) {
                warnEl.textContent = `Marcadores desconhecidos (${unknown.join(", ")}): eles não geram erro, mas serão removidos ao montar a descrição.`;
                warnEl.hidden = false;
            } else {
                warnEl.textContent = "";
                warnEl.hidden = true;
            }
        }

        const previewText = renderPreviewText(bodyVal);
        const previewEl = $("desc-tpl-preview");
        if (previewEl) {
            previewEl.textContent = previewText || "Digite ou insira marcadores acima para visualizar o resultado.";
        }
        const previewCountEl = $("desc-tpl-preview-count");
        if (previewCountEl) {
            const pLen = previewText.length;
            const pText = `${fmtNum(pLen)} / ${fmtNum(_youtubeMaxChars)}`;
            if (typeof updateStatusBadge === "function") {
                updateStatusBadge(previewCountEl, {
                    status: pLen > _youtubeMaxChars ? "warn" : "",
                    text: pText,
                    statusLabel: pLen > _youtubeMaxChars ? "Será truncado em 5.000" : "",
                });
            } else {
                previewCountEl.textContent = pText;
            }
        }

        const selected = _profiles.find(p => p.id === _selectedId) || null;
        const setDefaultBtn = $("btn-desc-tpl-set-default");
        if (setDefaultBtn) {
            const alreadyDefault = Boolean(selected && selected.id === _defaultId);
            setDefaultBtn.disabled = _isBusy || _isCreatingNew || !selected || alreadyDefault;
            setDefaultBtn.textContent = alreadyDefault ? "Modelo padrão atual" : "Definir como padrão";
        }

        const deleteBtn = $("btn-desc-tpl-delete");
        if (deleteBtn) {
            deleteBtn.disabled = _isBusy || _isCreatingNew || !selected || _profiles.length <= 1;
            deleteBtn.title = _profiles.length <= 1 ? "É preciso manter pelo menos um modelo salvo." : "";
        }

        const saveBtn = $("btn-desc-tpl-save");
        if (saveBtn) {
            saveBtn.disabled = _isBusy;
            saveBtn.textContent = _isCreatingNew ? "Criar modelo" : "Salvar modelo";
        }

        const newBtn = $("btn-desc-tpl-new");
        if (newBtn) {
            newBtn.disabled = _isBusy || _profiles.length >= _maxProfiles;
        }

        const countHint = $("desc-tpl-count-hint");
        if (countHint) {
            countHint.textContent = `${_profiles.length} de ${_maxProfiles} modelos salvos. O modelo marcado como Padrão é usado nos novos vídeos.`;
        }

        window.BanidoSettings?.updateDirtyState?.();
    }

    function renderChips() {
        const container = $("desc-tpl-chips");
        if (!container) return;
        container.textContent = "";
        _placeholders.forEach(item => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "desc-tpl-chip";
            btn.dataset.token = item.token;
            btn.title = item.description || item.label || item.token;
            btn.textContent = item.token;
            btn.addEventListener("click", () => insertPlaceholderAtCursor(item.token));
            container.appendChild(btn);
        });
    }

    function insertPlaceholderAtCursor(token) {
        const textarea = $("desc-tpl-body");
        if (!textarea) return;
        const start = typeof textarea.selectionStart === "number" ? textarea.selectionStart : textarea.value.length;
        const end = typeof textarea.selectionEnd === "number" ? textarea.selectionEnd : textarea.value.length;
        const current = textarea.value;
        const nextVal = current.slice(0, start) + token + current.slice(end);
        textarea.value = nextVal;
        textarea.focus();
        const cursorPos = start + token.length;
        textarea.selectionStart = cursorPos;
        textarea.selectionEnd = cursorPos;
        updateEditorMeta();
    }

    function renderProfileList() {
        const listEl = $("desc-tpl-list");
        if (!listEl) return;
        listEl.textContent = "";

        _profiles.forEach(profile => {
            const isSelected = !_isCreatingNew && profile.id === _selectedId;
            const isDefault = profile.id === _defaultId;

            const row = document.createElement("button");
            row.type = "button";
            row.className = `desc-tpl-row${isSelected ? " is-selected" : ""}`;
            row.setAttribute("role", "option");
            row.setAttribute("aria-selected", isSelected ? "true" : "false");
            row.dataset.templateId = profile.id;

            const nameSpan = document.createElement("span");
            nameSpan.className = "desc-tpl-row-name";
            nameSpan.textContent = profile.name;
            row.appendChild(nameSpan);

            const badgesWrap = document.createElement("span");
            badgesWrap.className = "desc-tpl-row-badges";
            if (isDefault) {
                const defBadge = document.createElement("span");
                defBadge.className = "desc-tpl-badge is-default";
                defBadge.textContent = "Padrão";
                badgesWrap.appendChild(defBadge);
            }
            if (isSelected) {
                const selBadge = document.createElement("span");
                selBadge.className = "desc-tpl-badge is-selected";
                selBadge.textContent = "Selecionado";
                badgesWrap.appendChild(selBadge);
            }
            row.appendChild(badgesWrap);

            row.addEventListener("click", () => selectProfile(profile.id));
            listEl.appendChild(row);
        });

        if (_isCreatingNew) {
            const draftRow = document.createElement("div");
            draftRow.className = "desc-tpl-row is-selected is-draft";
            const label = document.createElement("span");
            label.className = "desc-tpl-row-name";
            label.textContent = "Novo modelo (não salvo)";
            draftRow.appendChild(label);
            listEl.appendChild(draftRow);
        }
    }

    function applyProfileToForm(profile) {
        const nameEl = $("desc-tpl-name");
        const bodyEl = $("desc-tpl-body");
        if (nameEl) nameEl.value = profile ? profile.name : "";
        if (bodyEl) bodyEl.value = profile ? profile.body : "";
        _baseline = {
            name: profile ? profile.name : "",
            body: profile ? profile.body : "",
        };
        renderProfileList();
        updateEditorMeta();
    }

    async function selectProfile(profileId) {
        if (!_isCreatingNew && profileId === _selectedId) return;
        if (isDraftDirty() && typeof confirmDialog === "function") {
            const ok = await confirmDialog({
                title: "Descartar alterações do modelo?",
                message: "Você tem edições não salvas neste modelo. Deseja descartar e abrir o outro perfil?",
                confirmLabel: "Descartar e trocar",
                cancelLabel: "Continuar editando",
                danger: true,
            });
            if (!ok) return;
        }
        _isCreatingNew = false;
        _selectedId = profileId;
        showTplFeedback("");
        const prof = _profiles.find(p => p.id === profileId) || _profiles[0] || null;
        if (prof) _selectedId = prof.id;
        applyProfileToForm(prof);
    }

    async function startNewProfile() {
        if (_profiles.length >= _maxProfiles) {
            showTplFeedback(`Limite máximo de ${_maxProfiles} modelos atingido.`, "error");
            return;
        }
        if (isDraftDirty() && typeof confirmDialog === "function") {
            const ok = await confirmDialog({
                title: "Descartar alterações do modelo?",
                message: "Você tem edições não salvas neste modelo. Deseja descartar e criar um novo perfil?",
                confirmLabel: "Descartar e criar",
                cancelLabel: "Continuar editando",
                danger: true,
            });
            if (!ok) return;
        }
        _isCreatingNew = true;
        showTplFeedback("");
        applyProfileToForm({
            name: "",
            body: "{{resumo}}\n\n{{capitulos}}\n\n",
        });
        _baseline = { name: "", body: "" };
        updateEditorMeta();
        $("desc-tpl-name")?.focus();
    }

    function applyServerPayload(data, preferredId) {
        _profiles = Array.isArray(data.profiles) ? data.profiles : [];
        _defaultId = String(data.default_template_id || (_profiles[0]?.id || ""));
        _maxProfiles = Number(data.max_profiles || 20);
        _maxChars = Number(data.max_chars || 4000);
        _youtubeMaxChars = Number(data.youtube_max_chars || 5000);
        if (Array.isArray(data.placeholders) && data.placeholders.length) {
            _placeholders = data.placeholders;
        }
        if (data.sample_blocks && typeof data.sample_blocks === "object") {
            _sampleBlocks = data.sample_blocks;
        }

        renderChips();
        const targetId = preferredId || _selectedId || _defaultId;
        const found = _profiles.find(p => p.id === targetId) || _profiles[0] || null;
        _isCreatingNew = false;
        _selectedId = found ? found.id : "";
        applyProfileToForm(found);
        notifyTemplatesChanged();
    }

    async function loadTemplates() {
        initHandlers();
        try {
            const data = await apiJson("/api/description-templates");
            applyServerPayload(data, _selectedId || data.default_template_id);
            showTplFeedback("");
            return data;
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            showTplFeedback("Erro ao carregar modelos de descrição: " + msg, "error");
            return null;
        }
    }

    async function saveCurrentProfile() {
        const draft = getCurrentDraft();
        const cleanName = draft.name.trim();
        const cleanBody = draft.body;
        if (!cleanName) {
            showTplFeedback("Informe um nome para o modelo de descrição.", "error");
            $("desc-tpl-name")?.focus();
            return { ok: false, message: "Informe um nome para o modelo de descrição." };
        }
        if (!cleanBody.trim()) {
            showTplFeedback("O texto do modelo de descrição não pode ficar vazio.", "error");
            $("desc-tpl-body")?.focus();
            return { ok: false, message: "O texto do modelo de descrição não pode ficar vazio." };
        }
        if (cleanBody.length > _maxChars) {
            const msg = `O texto do modelo excede o limite de ${fmtNum(_maxChars)} caracteres.`;
            showTplFeedback(msg, "error");
            return { ok: false, message: msg };
        }

        _isBusy = true;
        updateEditorMeta();
        try {
            let res;
            if (_isCreatingNew || !_selectedId) {
                res = await apiJson("/api/description-templates", {
                    method: "POST",
                    body: { name: cleanName, body: cleanBody, set_as_default: false },
                });
            } else {
                res = await apiJson(`/api/description-templates/${encodeURIComponent(_selectedId)}`, {
                    method: "PUT",
                    body: { name: cleanName, body: cleanBody },
                });
            }

            const savedId = res.profile?.id || _selectedId;
            applyServerPayload(res, savedId);

            if (Array.isArray(res.warnings) && res.warnings.length > 0) {
                showTplFeedback(`Modelo salvo com aviso: ${res.warnings.join(" ")}`, "info");
            } else {
                showTplFeedback("Modelo salvo com sucesso.", "ok");
            }
            return { ok: true, warnings: res.warnings || [] };
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            showTplFeedback("Erro ao salvar modelo: " + msg, "error");
            return { ok: false, message: msg };
        } finally {
            _isBusy = false;
            updateEditorMeta();
        }
    }

    async function setSelectedAsDefault() {
        if (_isCreatingNew || !_selectedId || _selectedId === _defaultId) return;
        _isBusy = true;
        updateEditorMeta();
        try {
            const res = await apiJson(`/api/description-templates/${encodeURIComponent(_selectedId)}`, {
                method: "PUT",
                body: { set_as_default: true },
            });
            applyServerPayload(res, _selectedId);
            showTplFeedback("Modelo definido como padrão para novos vídeos.", "ok");
            if (typeof showToast === "function") {
                showToast("Modelo padrão de descrição atualizado.", { kind: "ok" });
            }
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            showTplFeedback("Não foi possível definir como padrão: " + msg, "error");
        } finally {
            _isBusy = false;
            updateEditorMeta();
        }
    }

    async function deleteSelectedProfile() {
        if (_isCreatingNew || !_selectedId || _profiles.length <= 1) return;
        const prof = _profiles.find(p => p.id === _selectedId);
        if (!prof) return;

        if (typeof confirmDialog === "function") {
            const ok = await confirmDialog({
                title: "Excluir modelo de descrição",
                message: `Deseja excluir o modelo "${prof.name}"? Esta ação não altera vídeos já salvos.`,
                confirmLabel: "Excluir",
                cancelLabel: "Cancelar",
                danger: true,
            });
            if (!ok) return;
        }

        _isBusy = true;
        updateEditorMeta();
        try {
            const res = await apiJson(`/api/description-templates/${encodeURIComponent(_selectedId)}`, {
                method: "DELETE",
            });
            applyServerPayload(res, res.default_template_id);
            showTplFeedback("Modelo excluído.", "ok");
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            showTplFeedback("Não foi possível excluir o modelo: " + msg, "error");
        } finally {
            _isBusy = false;
            updateEditorMeta();
        }
    }

    function resetDraft() {
        _isCreatingNew = false;
        const found = _profiles.find(p => p.id === _selectedId) || _profiles[0] || null;
        if (found) _selectedId = found.id;
        applyProfileToForm(found);
        showTplFeedback("");
    }

    function initHandlers() {
        if (_initialized) return;
        _initialized = true;
        $("btn-desc-tpl-new")?.addEventListener("click", startNewProfile);
        $("btn-desc-tpl-save")?.addEventListener("click", saveCurrentProfile);
        $("btn-desc-tpl-set-default")?.addEventListener("click", setSelectedAsDefault);
        $("btn-desc-tpl-delete")?.addEventListener("click", deleteSelectedProfile);
        $("desc-tpl-name")?.addEventListener("input", () => {
            showTplFeedback("");
            updateEditorMeta();
        });
        $("desc-tpl-body")?.addEventListener("input", () => {
            showTplFeedback("");
            updateEditorMeta();
        });
    }

    window.BanidoDescriptionTemplatesSettings = {
        load: loadTemplates,
        getDirtyCount: () => (isDraftDirty() ? 1 : 0),
        hasChanges: () => isDraftDirty(),
        reset: resetDraft,
        save: saveCurrentProfile,
        getProfiles: () => ({
            profiles: _profiles.slice(),
            default_template_id: _defaultId,
        }),
    };
})();
