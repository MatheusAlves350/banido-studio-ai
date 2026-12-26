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
            const privacy = $("backup-privacy");
            if (privacy) privacy.textContent = st.privacy_notice || "";
            renderList(st.backups || []);
        } catch (e) {
            const list = $("backup-list");
            if (list) list.textContent = "Não foi possível ler os backups: " + e.message;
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
        box.innerHTML = `<table class="ui-table">
            <thead><tr><th>Data</th><th>Tipo</th><th>Tamanho</th><th></th></tr></thead>
            <tbody>${items.map(b => `
                <tr data-name="${escapeHtml(b.name)}">
                    <td>${escapeHtml(b.modified)}</td><td>${escapeHtml(KIND_LABEL[b.kind] || b.kind)}</td><td>${escapeHtml(b.size_mb)} MB</td>
                    <td class="ui-cell-actions">
                        <button type="button" class="btn-secondary btn-sm" data-act="download">Baixar</button>
                        <button type="button" class="btn-secondary btn-sm" data-act="restore">Restaurar...</button>
                    </td>
                </tr>`).join("")}</tbody></table>`;
        box.querySelectorAll("button[data-act]").forEach(btn => {
            const name = btn.closest("tr").dataset.name;
            btn.addEventListener("click", () => (btn.dataset.act === "download" ? download(name, btn) : preview(name, btn)));
        });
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
            setMsg("Não foi possível criar o backup: " + e.message, true);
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
            setMsg(e.message, true);
            return { ok: false, message: e.message };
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
                showPreview(info);
            } catch (e) {
                setMsg("Não foi possível importar: " + e.message, true);
            }
        }, { label: "Importando..." });
    }

    async function preview(name, triggerBtn) {
        await withButtonBusy(triggerBtn, async () => {
            setMsg("Verificando o backup...");
            try {
                const info = await post("/api/backup/preview", { name });
                setMsg("");
                showPreview(info);
            } catch (e) {
                setMsg("Backup com problema: " + e.message, true);
            }
        }, { label: "Verificando..." });
    }

    function showPreview(info) {
        const box = $("backup-preview");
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
        $("backup-cancel-restore").addEventListener("click", () => { box.style.display = "none"; });
        $("backup-confirm-restore").addEventListener("click", () => restore(info.name));
    }

    async function restore(name) {
        const btn = $("backup-confirm-restore");
        btn.disabled = true;
        setMsg("Restaurando...");
        try {
            const r = await post("/api/backup/restore", { name });
            $("backup-preview").style.display = "none";
            setMsg(`Restauração concluída. O estado anterior foi guardado em ${r.backup_de_seguranca}. Feche e abra o Banido Studio de novo para usar o banco restaurado.`);
            await refresh();
        } catch (e) {
            btn.disabled = false;
            setMsg("Não foi possível restaurar: " + e.message, true);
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
