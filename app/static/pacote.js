// Pacote de publicação (E2): título, descrição, tags e capítulos em blocos editáveis, cada um com botão de copiar.
// A publicação continua manual: nada é enviado para APIs externas do YouTube.
(function () {
    "use strict";

    const LIMITS = { title: 100, desc: 5000, tags: 500 };
    let savedPack = { desc: "", tags: "", chapters: "" };
    let overridesActive = { youtube_description: false, youtube_tags_csv: false, chapters: false };
    let hasLoadedData = false;
    let isSaving = false;
    let justSaved = false;
    let availableTemplates = [];
    let defaultTemplateId = "";
    let isApplyingTemplate = false;

    function $(id) { return document.getElementById(id); }
    function fmt(n) { return Number(n).toLocaleString("pt-BR"); }

    function formatChapters(chapters) {
        return (Array.isArray(chapters) ? chapters : [])
            .map(c => `${c.timestamp || c.time || "00:00:00"} - ${c.title || c.name || "Capítulo"}`)
            .join("\n");
    }

    function currentTitle() {
        return ($("custom-title-input")?.value || "").trim();
    }

    function currentDesc() {
        const el = $("pack-desc");
        return el ? el.value : savedPack.desc;
    }

    function currentTags() {
        const el = $("pack-tags");
        return el ? el.value : savedPack.tags;
    }

    function currentChapters() {
        const el = $("pack-chapters");
        return el ? el.value : savedPack.chapters;
    }

    function countChapterLines(text) {
        return String(text || "")
            .split(/\r?\n/)
            .map(line => line.trim())
            .filter(Boolean).length;
    }

    function values() {
        return {
            title: currentTitle(),
            desc: currentDesc(),
            tags: currentTags(),
            chapters: currentChapters(),
        };
    }

    function isFieldDirty(field) {
        if (field === "desc") return currentDesc() !== savedPack.desc;
        if (field === "tags") return currentTags() !== savedPack.tags;
        if (field === "chapters") return currentChapters() !== savedPack.chapters;
        return false;
    }

    function isDirty() {
        return isFieldDirty("desc") || isFieldDirty("tags") || isFieldDirty("chapters");
    }

    function hasAnyOverride() {
        return Boolean(
            overridesActive.youtube_description ||
            overridesActive.youtube_tags_csv ||
            overridesActive.chapters
        );
    }

    function badge(id, len, limit, unit) {
        const el = $(id);
        if (!el) return;
        const text = `${fmt(len)} / ${fmt(limit)}${unit || ""}`;
        let status = "";
        let statusLabel = "";
        if (len > limit) {
            status = "error";
            statusLabel = "Acima do limite";
        } else if (len >= limit * 0.9) {
            status = "warn";
            statusLabel = "Quase no limite";
        }
        updateStatusBadge(el, { status, text, statusLabel });
    }

    function updateEditState() {
        const descEdited = $("pack-desc-edited");
        if (descEdited) descEdited.hidden = !(overridesActive.youtube_description || isFieldDirty("desc"));
        const tagsEdited = $("pack-tags-edited");
        if (tagsEdited) tagsEdited.hidden = !(overridesActive.youtube_tags_csv || isFieldDirty("tags"));
        const chaptersEdited = $("pack-chapters-edited");
        if (chaptersEdited) chaptersEdited.hidden = !(overridesActive.chapters || isFieldDirty("chapters"));

        const dirty = isDirty();
        const custom = hasAnyOverride();
        const statusEl = $("pack-save-status");
        if (statusEl) {
            let nextText = "";
            let nextClass = "pack-save-status";
            if (!hasLoadedData) {
                nextText = "";
                nextClass = "pack-save-status";
            } else if (isSaving) {
                nextText = "Salvando...";
                nextClass = "pack-save-status is-saving";
            } else if (dirty) {
                nextText = "Alterações não salvas";
                nextClass = "pack-save-status is-dirty";
            } else if (justSaved) {
                nextText = "Salvo";
                nextClass = "pack-save-status is-saved";
            } else if (custom) {
                nextText = "Personalizado";
                nextClass = "pack-save-status is-custom";
            } else {
                nextText = "Salvo";
                nextClass = "pack-save-status is-saved";
            }
            statusEl.className = nextClass;
            if (typeof revealLiveRegion === "function") {
                revealLiveRegion(statusEl, nextText, { role: "status" });
            } else {
                statusEl.hidden = !nextText;
                statusEl.textContent = nextText;
            }
        }

        const saveBtn = $("btn-pack-save");
        if (saveBtn) saveBtn.disabled = !hasLoadedData || isSaving || !dirty;
        const resetBtn = $("btn-pack-reset");
        if (resetBtn) resetBtn.disabled = !hasLoadedData || isSaving || (!dirty && !custom);
        const applyTplBtn = $("btn-pack-apply-template");
        const tplSelect = $("pack-desc-template-select");
        if (applyTplBtn) {
            applyTplBtn.disabled = !hasLoadedData || isSaving || isApplyingTemplate || !availableTemplates.length;
        }
        if (tplSelect) {
            tplSelect.disabled = !availableTemplates.length || isApplyingTemplate;
        }
    }

    function refreshCountersAndState() {
        const v = values();
        badge("pack-title-count", v.title.length, LIMITS.title);
        badge("pack-desc-count", v.desc.length, LIMITS.desc);
        badge("pack-tags-count", v.tags.length, LIMITS.tags);
        const n = countChapterLines(v.chapters);
        const ch = $("pack-chapters-count");
        if (ch) {
            const text = `${n} capítulo${n === 1 ? "" : "s"}`;
            const needsMin = n > 0 && n < 3;
            updateStatusBadge(ch, {
                status: needsMin ? "warn" : "",
                text,
                statusLabel: needsMin ? "Mínimo 3" : "",
            });
        }
        const emptyEl = $("pack-empty");
        if (emptyEl) emptyEl.hidden = Boolean(v.title || v.desc || v.tags || n);
        updateEditState();
    }

    function syncFieldsFromSaved() {
        const descEl = $("pack-desc");
        if (descEl) descEl.value = savedPack.desc;
        const tagsEl = $("pack-tags");
        if (tagsEl) tagsEl.value = savedPack.tags;
        const chaptersEl = $("pack-chapters");
        if (chaptersEl) chaptersEl.value = savedPack.chapters;
        refreshCountersAndState();
    }

    function onEditableInput() {
        justSaved = false;
        refreshCountersAndState();
        if (typeof scheduleMetadataValidation === "function") {
            scheduleMetadataValidation();
        }
    }

    async function savePublishOverrides() {
        const videoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
        if (!videoId || isSaving || typeof apiJson !== "function") return;

        const payload = {};
        if (isFieldDirty("desc") || overridesActive.youtube_description) {
            payload.youtube_description = currentDesc();
        }
        if (isFieldDirty("tags") || overridesActive.youtube_tags_csv) {
            payload.youtube_tags_csv = currentTags();
        }
        if (isFieldDirty("chapters") || overridesActive.chapters) {
            payload.chapters_text = currentChapters();
        }
        if (!Object.keys(payload).length) return;

        isSaving = true;
        updateEditState();
        try {
            const res = await apiJson(`/api/video/${videoId}/youtube-metadata`, {
                method: "PATCH",
                body: payload,
            });
            savedPack = {
                desc: typeof res.youtube_description === "string" ? res.youtube_description : currentDesc(),
                tags: typeof res.youtube_tags_csv === "string" ? res.youtube_tags_csv : currentTags(),
                chapters: Array.isArray(res.chapters) ? formatChapters(res.chapters) : currentChapters(),
            };
            overridesActive = {
                youtube_description: Boolean(res.youtube_overrides_active?.youtube_description),
                youtube_tags_csv: Boolean(res.youtube_overrides_active?.youtube_tags_csv),
                chapters: Boolean(res.youtube_overrides_active?.chapters),
            };
            justSaved = true;
            syncFieldsFromSaved();
            if (typeof renderChapters === "function" && Array.isArray(res.chapters)) {
                renderChapters(res.chapters);
            }
            if (typeof refreshMetadataValidation === "function") {
                refreshMetadataValidation(videoId);
            }
            if (typeof showToast === "function") {
                showToast("Alterações salvas.", { kind: "ok" });
            }
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            if (typeof showToast === "function") {
                showToast("Não foi possível salvar as alterações: " + msg, { kind: "error" });
            }
        } finally {
            isSaving = false;
            updateEditState();
        }
    }

    async function resetPublishOverrides() {
        const videoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
        if (!videoId || isSaving) return;

        if (!hasAnyOverride()) {
            justSaved = false;
            syncFieldsFromSaved();
            if (typeof refreshMetadataValidation === "function") {
                refreshMetadataValidation(videoId);
            }
            if (typeof showToast === "function") {
                showToast("Alterações não salvas descartadas.", { kind: "info" });
            }
            return;
        }

        if (typeof apiJson !== "function") return;
        isSaving = true;
        updateEditState();
        try {
            const res = await apiJson(`/api/video/${videoId}/youtube-metadata`, {
                method: "DELETE",
            });
            savedPack = {
                desc: typeof res.youtube_description === "string" ? res.youtube_description : "",
                tags: typeof res.youtube_tags_csv === "string" ? res.youtube_tags_csv : "",
                chapters: formatChapters(res.chapters || []),
            };
            overridesActive = {
                youtube_description: false,
                youtube_tags_csv: false,
                chapters: false,
            };
            justSaved = false;
            syncFieldsFromSaved();
            if (typeof renderChapters === "function" && Array.isArray(res.chapters)) {
                renderChapters(res.chapters);
            }
            if (typeof refreshMetadataValidation === "function") {
                refreshMetadataValidation(videoId);
            }
            if (typeof showToast === "function") {
                showToast("Padrão da IA restaurado.", { kind: "ok" });
            }
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            if (typeof showToast === "function") {
                showToast("Não foi possível restaurar o padrão da IA: " + msg, { kind: "error" });
            }
        } finally {
            isSaving = false;
            updateEditState();
        }
    }

    async function copyText(text, button, label) {
        if (typeof copyWithFeedback === "function") {
            await copyWithFeedback(button, text, {
                okLabel: label || "Copiado!",
                emptyLabel: "Nada para copiar",
                failLabel: "Falha ao copiar",
            });
            return;
        }
        if (!text) {
            flash(button, "Nada para copiar");
            return;
        }
        try {
            await navigator.clipboard.writeText(text);
        } catch (_) {
            const area = document.createElement("textarea");
            area.value = text;
            document.body.appendChild(area);
            area.select();
            try { document.execCommand("copy"); } catch { /* fallback de cópia sem suporte */ }
            area.remove();
        }
        flash(button, label || "Copiado!");
    }

    function flash(button, text) {
        if (!button) return;
        const original = button.dataset.original || button.textContent;
        button.dataset.original = original;
        button.textContent = text;
        clearTimeout(button._t);
        button._t = setTimeout(() => { button.textContent = original; }, 1800);
    }

    // Ordem do formulário do YouTube Studio: título, descrição, tags.
    function allText() {
        const v = values();
        const partes = [];
        if (v.title) partes.push(`TÍTULO\n${v.title}`);
        if (v.desc) partes.push(`DESCRIÇÃO\n${v.desc}`);
        if (v.tags) partes.push(`TAGS\n${v.tags}`);
        return partes.join("\n\n");
    }

    // Chamada por videos.js quando um vídeo pronto é exibido.
    window.renderPublishPack = function (data) {
        savedPack = {
            desc: (data && data.youtube_description) || "",
            tags: (data && data.youtube_tags_csv) || "",
            chapters: formatChapters(data && data.chapters),
        };
        const active = (data && data.youtube_overrides_active) || {};
        overridesActive = {
            youtube_description: Boolean(active.youtube_description),
            youtube_tags_csv: Boolean(active.youtube_tags_csv),
            chapters: Boolean(active.chapters),
        };
        hasLoadedData = Boolean(
            data && (
                savedPack.desc ||
                savedPack.tags ||
                savedPack.chapters ||
                (Array.isArray(data.title_options) && data.title_options.length > 0)
            )
        );
        justSaved = false;
        syncFieldsFromSaved();
    };

    // Chamada por transcript_edit.js: atualiza só a descrição se não houver sobrescrita manual ativa.
    window.updatePublishPackDescription = function (desc) {
        if (overridesActive.youtube_description || isFieldDirty("desc")) {
            return;
        }
        savedPack.desc = typeof desc === "string" ? desc : "";
        const descEl = $("pack-desc");
        if (descEl) descEl.value = savedPack.desc;
        refreshCountersAndState();
    };

    // Expõe o rascunho atual para validação ao vivo e cópia de capítulos.
    window.getPublishPackDraft = function () {
        return values();
    };

    function populateTemplateSelect(profiles, defaultId) {
        availableTemplates = Array.isArray(profiles) ? profiles : [];
        defaultTemplateId = String(defaultId || (availableTemplates[0]?.id || ""));
        const select = $("pack-desc-template-select");
        if (!select) return;
        const previousVal = select.value;
        select.textContent = "";
        availableTemplates.forEach(prof => {
            const opt = document.createElement("option");
            opt.value = prof.id;
            opt.textContent = prof.id === defaultTemplateId ? `${prof.name} (Padrão)` : prof.name;
            select.appendChild(opt);
        });
        if (previousVal && availableTemplates.some(p => p.id === previousVal)) {
            select.value = previousVal;
        } else if (defaultTemplateId) {
            select.value = defaultTemplateId;
        }
        updateEditState();
    }

    async function loadAvailableTemplates() {
        if (typeof apiJson !== "function") return;
        try {
            const data = await apiJson("/api/description-templates");
            populateTemplateSelect(data.profiles || [], data.default_template_id || "");
        } catch (err) {
            console.error("Erro ao carregar modelos de descrição:", err);
        }
    }

    async function applySelectedDescriptionTemplate() {
        const videoId = typeof activeVideoId !== "undefined" ? activeVideoId : null;
        const select = $("pack-desc-template-select");
        const templateId = select ? select.value : "";
        if (!videoId || !templateId || isSaving || isApplyingTemplate || typeof apiJson !== "function") return;

        if (overridesActive.youtube_description || isFieldDirty("desc")) {
            if (typeof confirmDialog === "function") {
                const confirmed = await confirmDialog({
                    title: "Substituir descrição editada?",
                    message: "A descrição deste vídeo possui edições manuais. Deseja substituir o texto atual pelo modelo selecionado?",
                    confirmLabel: "Aplicar modelo",
                    cancelLabel: "Cancelar",
                    danger: true,
                });
                if (!confirmed) return;
            }
        }

        isApplyingTemplate = true;
        updateEditState();
        try {
            const res = await apiJson(`/api/video/${videoId}/apply-description-template`, {
                method: "POST",
                body: { template_id: templateId },
            });
            savedPack.desc = typeof res.youtube_description === "string" ? res.youtube_description : savedPack.desc;
            if (res.youtube_overrides_active) {
                overridesActive = {
                    youtube_description: Boolean(res.youtube_overrides_active.youtube_description),
                    youtube_tags_csv: Boolean(res.youtube_overrides_active.youtube_tags_csv),
                    chapters: Boolean(res.youtube_overrides_active.chapters),
                };
            }
            justSaved = true;
            syncFieldsFromSaved();
            if (typeof refreshMetadataValidation === "function") {
                refreshMetadataValidation(videoId);
            }
            if (typeof showToast === "function") {
                const tplName = res.template_name ? ` "${res.template_name}"` : "";
                showToast(`Modelo${tplName} aplicado à descrição.`, { kind: "ok" });
            }
        } catch (err) {
            const msg = typeof formatApiError === "function" ? formatApiError(err) : String(err);
            if (typeof showToast === "function") {
                showToast("Não foi possível aplicar o modelo: " + msg, { kind: "error" });
            }
        } finally {
            isApplyingTemplate = false;
            updateEditState();
        }
    }

    document.addEventListener("DOMContentLoaded", () => {
        $("pack-copy-all")?.addEventListener("click", e => copyText(allText(), e.currentTarget, "Tudo copiado!"));
        $("btn-pack-save")?.addEventListener("click", savePublishOverrides);
        $("btn-pack-reset")?.addEventListener("click", resetPublishOverrides);
        $("btn-pack-apply-template")?.addEventListener("click", applySelectedDescriptionTemplate);
        $("btn-pack-manage-templates")?.addEventListener("click", () => {
            window.BanidoSettings?.open?.("templates");
        });
        document.querySelectorAll("[data-pack-copy]").forEach(btn => {
            if (btn.id === "btn-copy-chapters") return;
            btn.addEventListener("click", () => copyText(values()[btn.dataset.packCopy], btn));
        });
        $("custom-title-input")?.addEventListener("input", refreshCountersAndState);
        $("pack-desc")?.addEventListener("input", onEditableInput);
        $("pack-tags")?.addEventListener("input", onEditableInput);
        $("pack-chapters")?.addEventListener("input", onEditableInput);
        document.addEventListener("banido:description-templates-changed", (e) => {
            populateTemplateSelect(e.detail?.profiles || [], e.detail?.default_template_id || "");
        });
        // O título pode ter sido trocado na outra aba: atualiza ao abrir esta.
        document.addEventListener("guide:tabchange", (e) => {
            if (e.detail?.panelId === "tab-publicar") {
                refreshCountersAndState();
                if (!availableTemplates.length) loadAvailableTemplates();
            }
        });
        loadAvailableTemplates();
    });
})();
