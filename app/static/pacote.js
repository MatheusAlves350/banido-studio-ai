// Pacote de publicação (E2): título, descrição, tags e capítulos em blocos, cada um com botão de copiar.
// A publicação continua manual: nada é enviado a lugar nenhum.
(function () {
    "use strict";

    const LIMITS = { title: 100, desc: 5000, tags: 500 };
    let pack = { desc: "", tags: "", chapters: [] };
    let saved = { title: "", desc: "", tags: "", chapters: "" };
    let isSaving = false;

    function $(id) { return document.getElementById(id); }
    function fmt(n) { return Number(n).toLocaleString("pt-BR"); }

    function chaptersTextFromList(list) {
        return (list || [])
            .map(c => `${c.timestamp || c.time || "00:00:00"} - ${c.title || c.name || "Capítulo"}`)
            .join("\n");
    }

    function countChapterLines(text) {
        return String(text || "")
            .split(/\r?\n/)
            .filter(line => line.trim().length > 0)
            .length;
    }

    function currentTitle() {
        return ($("custom-title-input")?.value || "").trim();
    }

    function values() {
        const descEl = $("pack-desc");
        const tagsEl = $("pack-tags");
        const chaptersEl = $("pack-chapters");
        return {
            title: currentTitle(),
            desc: descEl ? descEl.value : pack.desc,
            tags: tagsEl ? tagsEl.value : pack.tags,
            chapters: chaptersEl ? chaptersEl.value : chaptersTextFromList(pack.chapters),
        };
    }

    function isDirty() {
        const v = values();
        return (
            v.title !== saved.title ||
            v.desc !== saved.desc ||
            v.tags !== saved.tags ||
            v.chapters !== saved.chapters
        );
    }

    function syncTitleRadios(titleVal) {
        const clean = String(titleVal || "").trim();
        document.querySelectorAll('#title-options-list input[name="title-option"]').forEach(radio => {
            radio.checked = Boolean(clean) && String(radio.value || "").trim() === clean;
        });
    }

    function updateSaveStatusUI(customText) {
        const badgeEl = $("pack-save-status");
        const saveBtn = $("btn-save-publish");
        const restoreBtn = $("btn-restore-publish-original");
        const dirty = isDirty();
        if (saveBtn) saveBtn.disabled = isSaving || !dirty;
        if (restoreBtn) restoreBtn.disabled = isSaving;
        if (!badgeEl) return;
        const status = isSaving ? "accent" : (dirty ? "warn" : "ok");
        const text = customText || (isSaving ? "Salvando..." : (dirty ? "Alterações pendentes" : "Salvo no vídeo"));
        if (typeof updateStatusBadge === "function") {
            updateStatusBadge(badgeEl, { status, text });
        } else {
            badgeEl.textContent = text;
        }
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

    function refresh() {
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
        updateSaveStatusUI();
    }

    function syncFieldsToDom(v) {
        const descEl = $("pack-desc");
        if (descEl) descEl.value = v.desc;
        const tagsEl = $("pack-tags");
        if (tagsEl) tagsEl.value = v.tags;
        const chaptersEl = $("pack-chapters");
        if (chaptersEl) chaptersEl.value = v.chapters;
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
    window.renderPublishPack = function (data, opts) {
        const chaptersList = (data && data.chapters) || [];
        const chaptersStr = chaptersTextFromList(chaptersList);
        const titleStr = opts && typeof opts.chosenTitle === "string"
            ? opts.chosenTitle.trim()
            : currentTitle();
        pack = {
            desc: (data && data.youtube_description) || "",
            tags: (data && data.youtube_tags_csv) || "",
            chapters: chaptersList,
        };
        saved = {
            title: titleStr,
            desc: pack.desc,
            tags: pack.tags,
            chapters: chaptersStr,
        };
        isSaving = false;
        syncFieldsToDom({ desc: pack.desc, tags: pack.tags, chapters: chaptersStr });
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback("pack-save-feedback", "");
        }
        refresh();
    };

    // Chamada por transcript_edit.js: atualiza só a descrição se não houver edição manual não salva.
    window.updatePublishPackDescription = function (desc) {
        const nextDesc = typeof desc === "string" ? desc : "";
        const descEl = $("pack-desc");
        const hasUnsavedDescEdit = Boolean(descEl && descEl.value !== saved.desc);
        if (hasUnsavedDescEdit) {
            return;
        }
        pack.desc = nextDesc;
        saved.desc = nextDesc;
        if (descEl) descEl.value = nextDesc;
        refresh();
    };

    window.getPublishPackDraft = function () {
        return values();
    };

    window.hasUnsavedPublishChanges = function () {
        return isDirty();
    };

    window.syncSavedPublishTitle = function (title) {
        saved.title = String(title || "").trim();
        refresh();
    };

    window.setPublishPackSaving = function (saving, statusText) {
        isSaving = Boolean(saving);
        updateSaveStatusUI(statusText);
    };

    window.markPublishPackSaved = function (payload) {
        const nextTitle = typeof payload?.chosen_title === "string" ? payload.chosen_title.trim() : currentTitle();
        const nextDesc = typeof payload?.youtube_description === "string" ? payload.youtube_description : values().desc;
        const nextTags = typeof payload?.youtube_tags_csv === "string" ? payload.youtube_tags_csv : values().tags;
        const nextChapters = Array.isArray(payload?.chapters) ? payload.chapters : pack.chapters;
        const nextChaptersText = typeof payload?.chapters_text === "string"
            ? payload.chapters_text
            : chaptersTextFromList(nextChapters);

        pack = { desc: nextDesc, tags: nextTags, chapters: nextChapters };
        saved = { title: nextTitle, desc: nextDesc, tags: nextTags, chapters: nextChaptersText };
        isSaving = false;

        const titleEl = $("custom-title-input");
        if (titleEl && typeof payload?.chosen_title === "string") {
            titleEl.value = nextTitle;
            syncTitleRadios(nextTitle);
        }
        syncFieldsToDom({ desc: nextDesc, tags: nextTags, chapters: nextChaptersText });
        refresh();
    };

    document.addEventListener("DOMContentLoaded", () => {
        $("pack-copy-all")?.addEventListener("click", e => copyText(allText(), e.currentTarget, "Tudo copiado!"));
        document.querySelectorAll("[data-pack-copy]").forEach(btn => {
            if (btn.id === "btn-copy-chapters") return;
            btn.addEventListener("click", () => copyText(values()[btn.dataset.packCopy], btn));
        });
        $("custom-title-input")?.addEventListener("input", (e) => {
            syncTitleRadios(e.currentTarget.value);
            refresh();
        });
        $("pack-desc")?.addEventListener("input", refresh);
        $("pack-tags")?.addEventListener("input", refresh);
        $("pack-chapters")?.addEventListener("input", refresh);
        // O título pode ter sido trocado na outra aba: atualiza ao abrir esta.
        document.addEventListener("guide:tabchange", (e) => {
            if (e.detail?.panelId === "tab-publicar") refresh();
        });
    });
})();
