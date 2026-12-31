// F4: backup e restauração do banco de vozes e do banco de dados.
// Usa window.fetch (já com X-Banido-Token injetado por js/api.js).
(function () {
    "use strict";

    function $(id) { return document.getElementById(id); }

    const KIND_LABEL = { manual: "Manual", auto: "Automático", antes_de_restaurar: "Antes de restaurar", importado: "Importado" };

    function post(url, body) {
        return apiJson(url, "POST", body || {}, { cache: "no-store" });
    }

    let baselineFolder = "";
    let bound = false;
    let pickingFolder = false;
    let previewTrigger = null;

    function clearFolderError() {
        const input = $("backup-folder-input");
        if (input) {
            input.classList.remove("is-invalid");
            input.removeAttribute("aria-invalid");
        }
    }

    function bindDom() {
        if (bound) return;
        const createBtn = $("backup-create");
        if (!createBtn) return;
        bound = true;
        createBtn.addEventListener("click", createBackup);
        $("backup-pick-folder")?.addEventListener("click", pickFolder);
        $("backup-import-btn")?.addEventListener("click", () => $("backup-import-file")?.click());
        $("backup-import-file")?.addEventListener("change", importFile);
        $("backup-folder-input")?.addEventListener("input", () => {
            clearFolderError();
            window.BanidoSettings?.updateDirtyState?.();
        });
    }

    function setMsg(text, isError) {
        const el = $("backup-msg");
        if (!el) return;
        el.textContent = text || "";
        el.classList.toggle("is-error", Boolean(isError));
    }

    async function load() {
        bindDom();
        const previewBox = $("backup-preview");
        previewTrigger = null;
        if (previewBox) previewBox.style.display = "none";
        clearFolderError();
        setMsg("");
        await refresh();
    }

    async function refresh() {
        try {
            const st = await apiJson("/api/backup/status", "GET", undefined, { cache: "no-store" });
            baselineFolder = st.folder || "";
            const input = $("backup-folder-input");
            if (input) input.value = baselineFolder;
            const pickBtn = $("backup-pick-folder");
            if (pickBtn) pickBtn.hidden = !st.can_pick_folder;
            const privacy = $("backup-privacy");
            if (privacy) privacy.textContent = st.privacy_notice || "";
            renderList(st.backups || []);
        } catch (e) {
            const list = $("backup-list");
            if (list) list.textContent = "Não foi possível ler os backups: " + formatApiError(e);
        }
        window.BanidoSettings?.updateDirtyState?.();
    }

    function getDirtyCount() {
        const input = $("backup-folder-input");
        if (!input) return 0;
        return input.value.trim() !== baselineFolder.trim() ? 1 : 0;
    }

    function reset() {
        const input = $("backup-folder-input");
        if (input) input.value = baselineFolder;
        clearFolderError();
        setMsg("");
    }

    function renderList(items) {
        const box = $("backup-list");
        if (!items.length) {
            box.innerHTML = "<em>Nenhum backup ainda. Clique em “Fazer backup agora”.</em>";
            return;
        }
        box.innerHTML = `<div class="ui-table-wrap" tabindex="0" role="region" aria-label="Lista de backups"><table class="ui-table">
            <thead><tr><th scope="col">Data</th><th scope="col">Tipo</th><th scope="col">Tamanho</th><th scope="col"><span class="sr-only">Ações</span></th></tr></thead>
            <tbody>${items.map(b => `
                <tr data-name="${escapeHtml(b.name)}">
                    <td>${escapeHtml(b.modified)}</td><td>${escapeHtml(KIND_LABEL[b.kind] || b.kind)}</td><td>${escapeHtml(b.size_mb)} MB</td>
                    <td class="ui-cell-actions">
                        <button type="button" class="btn-secondary btn-sm" data-act="download">Baixar</button>
                        <button type="button" class="btn-secondary btn-sm" data-act="restore">Restaurar...</button>
                    </td>
                </tr>`).join("")}</tbody></table></div>`;
        box.querySelectorAll("button[data-act]").forEach(btn => {
            const name = btn.closest("tr").dataset.name;
            btn.addEventListener("click", () => (btn.dataset.act === "download" ? download(name, btn) : preview(name, btn)));
        });
    }

    async function pickFolder() {
        if (pickingFolder) {
            setMsg("Já existe uma janela de seleção de pasta aberta. Feche ou conclua a janela atual.", true);
            return;
        }
        const btn = $("backup-pick-folder");
        const input = $("backup-folder-input");
        const label = btn ? btn.textContent : "Escolher pasta...";
        pickingFolder = true;
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Aguardando...";
        }
        setMsg("Uma janela de pastas foi aberta. Se não aparecer, procure por ela na barra de tarefas.");
        try {
            const res = await apiJson(
                "/api/env-settings/pick-folder?title=" + encodeURIComponent("Escolha a pasta dos backups"),
                "POST"
            );
            if (res.folder && input) {
                input.value = res.folder;
                clearFolderError();
                window.BanidoSettings?.updateDirtyState?.();
            }
            setMsg("");
        } catch (e) {
            setMsg(formatApiError(e), true);
        } finally {
            pickingFolder = false;
            if (btn) {
                btn.disabled = false;
                btn.textContent = label;
            }
        }
    }

    async function createBackup() {
        const btn = $("backup-create");
        btn.disabled = true;
        setMsg("Criando backup...");
        try {
            const r = await post("/api/backup/create");
            setMsg(`Backup criado: ${r.name} (${r.size_mb} MB).`);
            await refresh();
        } catch (e) {
            setMsg("Não foi possível criar o backup: " + formatApiError(e), true);
        } finally {
            btn.disabled = false;
        }
    }

    async function saveFolder() {
        const input = $("backup-folder-input");
        if (!input) return { ok: true };
        clearFolderError();
        try {
            const r = await post("/api/backup/folder", { folder: input.value });
            baselineFolder = r.folder || "";
            input.value = baselineFolder;
            setMsg("Pasta salva: " + baselineFolder);
            renderList(r.backups || []);
            return { ok: true };
        } catch (e) {
            input.classList.add("is-invalid");
            input.setAttribute("aria-invalid", "true");
            const msg = formatApiError(e);
            setMsg(msg, true);
            return { ok: false, message: msg };
        }
    }

    async function download(name, triggerBtn) {
        await withButtonBusy(triggerBtn, async () => {
            try {
                const res = await fetch("/api/backup/download", {
                    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }),
                });
                if (!res.ok) {
                    throw await apiErrorFromResponse(res);
                }
                const url = URL.createObjectURL(await res.blob());
                const a = document.createElement("a");
                a.href = url;
                a.download = name;
                document.body.appendChild(a);
                a.click();
                a.remove();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
            } catch (e) {
                setMsg("Não foi possível baixar: " + formatApiError(e), true);
            }
        }, { label: "Baixando..." });
    }

    async function importFile() {
        const input = $("backup-import-file");
        const file = input.files && input.files[0];
        input.value = "";
        if (!file) return;
        await withButtonBusy($("backup-import-btn"), async () => {
            setMsg(`Importando ${file.name}...`);
            try {
                const info = await apiJson("/api/backup/import", "POST", file, { cache: "no-store", headers: { "Content-Type": "application/zip" } });
                setMsg("Backup importado e verificado. Confira o resumo abaixo antes de restaurar.");
                await refresh();
                showPreview(info, $("backup-import-btn"));
            } catch (e) {
                setMsg("Não foi possível importar: " + formatApiError(e), true);
            }
        }, { label: "Importando..." });
    }

    async function preview(name, triggerBtn) {
        await withButtonBusy(triggerBtn, async () => {
            setMsg("Verificando o backup...");
            try {
                const info = await post("/api/backup/preview", { name });
                setMsg("");
                showPreview(info, triggerBtn);
            } catch (e) {
                setMsg("Backup com problema: " + formatApiError(e), true);
            }
        }, { label: "Verificando..." });
    }

    function hidePreview(fallbacks = [], options = {}) {
        const box = $("backup-preview");
        if (!box) return;
        if (typeof removeOrHideWithFocus === "function") {
            removeOrHideWithFocus(box, {
                mutate: (el) => { el.style.display = "none"; },
                useSiblings: false,
                fallbacks,
                preventScroll: true,
                ...options,
            });
        } else {
            box.style.display = "none";
        }
    }

    function showPreview(info, triggerEl = null) {
        const box = $("backup-preview");
        previewTrigger = triggerEl || (document.activeElement && document.activeElement !== document.body ? document.activeElement : null);
        const vozes = (info.vozes || []).length ? info.vozes.map(escapeHtml).join(", ") : "nenhuma";
        box.style.display = "block";
        box.innerHTML = `
            <strong>Restaurar o backup de ${escapeHtml(info.criado_em)}?</strong>
            <ul class="ui-list-indent">
                <li>Vozes no backup: ${vozes} (${Number(info.arquivos_de_voz) || 0} arquivo(s); ${Number(info.arquivos_de_voz_que_serao_substituidos) || 0} serão substituídos).</li>
                <li>Vídeos no banco do backup: ${Number(info.videos_no_backup) || 0}.</li>
                <li>${escapeHtml(info.aviso)}</li>
            </ul>
            <button type="button" id="backup-confirm-restore" class="btn-primary">Sim, restaurar este backup</button>
            <button type="button" id="backup-cancel-restore" class="btn-secondary">Cancelar</button>`;
        $("backup-cancel-restore").addEventListener("click", () => {
            const trigger = previewTrigger;
            previewTrigger = null;
            hidePreview([trigger, "#backup-list button", "#backup-create"]);
        });
        $("backup-confirm-restore").addEventListener("click", () => restore(info.name));
    }

    async function restartAfterRestore(btn) {
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Reiniciando...";
        }
        try {
            const res = await apiJson("/api/update/restart", "POST");
            if (!res.restart_supported) {
                setMsg(res.message || "Feche e abra o Banido Studio de novo pelo atalho para usar o banco restaurado.");
                return;
            }
            setMsg("Reiniciando o Banido Studio para aplicar o banco restaurado... (alguns segundos)");
            waitForServerAndReload(120000, () => {
                setMsg("O programa não voltou a tempo. Abra o Banido Studio de novo pelo atalho.", true);
            });
        } catch (e) {
            if (btn) {
                btn.disabled = false;
                btn.textContent = "Reiniciar agora";
            }
            setMsg("Não foi possível reiniciar: " + formatApiError(e), true);
        }
    }

    function showRestoreRestartMsg(safetyBackup) {
        const el = $("backup-msg");
        if (!el) return;
        el.classList.remove("is-error");
        el.textContent = "";
        const text = document.createTextNode(
            `Restauração concluída. O estado anterior foi guardado em ${safetyBackup}. Reinicie o Banido Studio para usar o banco restaurado. `
        );
        const restartBtn = document.createElement("button");
        restartBtn.type = "button";
        restartBtn.id = "backup-restart-now";
        restartBtn.className = "btn-primary btn-sm";
        restartBtn.textContent = "Reiniciar agora";
        restartBtn.addEventListener("click", () => restartAfterRestore(restartBtn));
        el.appendChild(text);
        el.appendChild(restartBtn);
    }

    async function restore(name) {
        const previewBox = $("backup-preview");
        const hadFocus = Boolean(previewBox && document.activeElement && previewBox.contains(document.activeElement));
        const btn = $("backup-confirm-restore");
        btn.disabled = true;
        setMsg("Restaurando...");
        try {
            const r = await post("/api/backup/restore", { name });
            if (r.restart_supported) {
                showRestoreRestartMsg(r.backup_de_seguranca);
            } else {
                setMsg(`Restauração concluída. O estado anterior foi guardado em ${r.backup_de_seguranca}. Feche e abra o Banido Studio de novo pelo atalho para usar o banco restaurado.`);
            }
            await refresh();
            previewTrigger = null;
            hidePreview(
                ["#backup-restart-now", "#backup-list button", "#backup-create"],
                { focusWasInside: hadFocus || Boolean(previewBox && document.activeElement && previewBox.contains(document.activeElement)) },
            );
        } catch (e) {
            btn.disabled = false;
            setMsg("Não foi possível restaurar: " + formatApiError(e), true);
        }
    }

    window.BanidoBackupSettings = {
        load,
        getDirtyCount,
        hasChanges: () => getDirtyCount() > 0,
        reset,
        saveFolder,
    };

    document.addEventListener("DOMContentLoaded", bindDom);
})();
