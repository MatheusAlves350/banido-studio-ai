// Assistente de primeira configuração: pergunta o essencial na primeira abertura e grava o .env.
// Usa window.fetch (já com o token X-Banido-Token injetado por app.js).
(function () {
    "use strict";

    let info = null;
    let pickingFolder = false;
    let pendingInlineFocusRestore = false;

    const SETUP_TEXTS = {
        intro: "Responda o essencial para o Banido Studio funcionar do seu jeito. Tudo pode ser mudado depois.",
        obsHelp: "É a pasta onde o OBS salva os vídeos (.mkv). O programa lista e processa o que estiver nela.",
        hostHelp: "Nome do dono do microfone (Faixa 2). Aparece nas transcrições e nos títulos.",
        keyHelpBeforeLink: "Gera títulos, capítulos e descrição. É grátis em ",
        keyHelpLinkLabel: "aistudio.google.com",
        keyHelpAfterLink: ". Sem a chave, você ainda pode usar o Claude Web.",
    };

    function $(id) { return document.getElementById(id); }

    function getCtx(prefix, mode) {
        return {
            mode,
            obs: $(`${prefix}-obs`),
            pick: $(`${prefix}-pick`),
            host: $(`${prefix}-host`),
            group: $(`${prefix}-group`),
            key: $(`${prefix}-key`),
            feedback: $(`${prefix}-feedback`),
            skip: $(`${prefix}-skip`),
            save: $(`${prefix}-save`),
        };
    }

    function buildModal() {
        if ($("setup-modal")) return;
        const modal = document.createElement("dialog");
        modal.className = "app-dialog modal-card setup-card";
        modal.id = "setup-modal";
        modal.setAttribute("closedby", "closerequest");
        modal.setAttribute("aria-labelledby", "setup-title");
        modal.innerHTML = `
            <div class="modal-header">
                <h3 id="setup-title">Configuração inicial</h3>
                <button id="setup-close" class="btn-close" type="button" aria-label="Fechar">Fechar</button>
            </div>
            <div class="modal-body">
                <p class="setup-intro">${escapeHtml(SETUP_TEXTS.intro)}</p>

                <div class="form-group">
                    <label for="setup-obs"><strong>Pasta das gravações do OBS</strong></label>
                    <div class="setup-row">
                        <input type="text" id="setup-obs" placeholder="Ex.: E:\\Videos\\OBS" autocomplete="off">
                        <button type="button" id="setup-pick" class="btn-secondary ui-nowrap">Escolher pasta...</button>
                    </div>
                    <small>${escapeHtml(SETUP_TEXTS.obsHelp)}</small>
                </div>

                <div class="form-group setup-sep">
                    <label for="setup-host"><strong>Seu nome nas falas</strong></label>
                    <input type="text" id="setup-host" maxlength="60" placeholder="Ex.: Matheus" autocomplete="${escapeHtml(resolveAutocompleteToken("name"))}">
                    <small>${escapeHtml(SETUP_TEXTS.hostHelp)}</small>
                </div>

                <div class="form-group setup-sep">
                    <label for="setup-group"><strong>Nome do canal ou do grupo</strong></label>
                    <input type="text" id="setup-group" maxlength="60" placeholder="Ex.: Banido Studio">
                </div>

                <div class="form-group setup-sep">
                    <label for="setup-key"><strong>Chave do Google Gemini</strong> <span class="setup-optional">(opcional)</span></label>
                    <input type="password" id="setup-key" placeholder="AIzaSy..." autocomplete="off">
                    <small>${escapeHtml(SETUP_TEXTS.keyHelpBeforeLink)}<a href="https://aistudio.google.com" target="_blank" rel="noopener">${escapeHtml(SETUP_TEXTS.keyHelpLinkLabel)}</a>${escapeHtml(SETUP_TEXTS.keyHelpAfterLink)}</small>
                </div>

                <p id="setup-feedback" class="setup-feedback" role="status" hidden></p>
            </div>
            <div class="modal-footer setup-footer">
                <button type="button" id="setup-skip" class="btn-secondary">Pular por enquanto</button>
                <button type="button" id="setup-save" class="btn-primary">Salvar e continuar</button>
            </div>`;
        document.body.appendChild(modal);
        const ctx = getCtx("setup", "modal");
        $("setup-close").addEventListener("click", close);
        ctx.skip.addEventListener("click", () => skip(ctx));
        ctx.save.addEventListener("click", () => save(ctx));
        ctx.pick.addEventListener("click", () => pickFolder(ctx));
    }

    function buildInlineCard() {
        const card = $("setup-inline-card");
        if (!card || $("setup-inline-form")) return;
        card.innerHTML = `
            <h3 id="setup-inline-title">Configuração inicial</h3>
            <form id="setup-inline-form" class="setup-inline-form">
                <div class="form-group">
                    <label for="setup-inline-obs">Pasta das gravações do OBS</label>
                    <div class="setup-row">
                        <input type="text" id="setup-inline-obs" placeholder="Ex.: E:\\Videos\\OBS" autocomplete="off">
                        <button type="button" id="setup-inline-pick" class="btn-secondary ui-nowrap">Escolher pasta...</button>
                    </div>
                    <small>${escapeHtml(SETUP_TEXTS.obsHelp)}</small>
                </div>

                <div class="form-group">
                    <label for="setup-inline-host">Seu nome nas falas</label>
                    <input type="text" id="setup-inline-host" maxlength="60" placeholder="Ex.: Matheus" autocomplete="${escapeHtml(resolveAutocompleteToken("name"))}">
                    <small>${escapeHtml(SETUP_TEXTS.hostHelp)}</small>
                </div>

                <div class="form-group">
                    <label for="setup-inline-group">Nome do canal ou do grupo</label>
                    <input type="text" id="setup-inline-group" maxlength="60" placeholder="Ex.: Banido Studio">
                </div>

                <div class="form-group">
                    <label for="setup-inline-key">Chave do Google Gemini <span class="setup-optional">(opcional)</span></label>
                    <input type="password" id="setup-inline-key" placeholder="AIzaSy..." autocomplete="off">
                    <small>${escapeHtml(SETUP_TEXTS.keyHelpBeforeLink)}<a href="https://aistudio.google.com" target="_blank" rel="noopener">${escapeHtml(SETUP_TEXTS.keyHelpLinkLabel)}</a>${escapeHtml(SETUP_TEXTS.keyHelpAfterLink)}</small>
                </div>

                <p id="setup-inline-feedback" class="setup-feedback" role="status" hidden></p>

                <div class="setup-inline-footer">
                    <button type="button" id="setup-inline-skip" class="btn-secondary">Pular por enquanto</button>
                    <button type="submit" id="setup-inline-save" class="btn-primary">Salvar e continuar</button>
                </div>
            </form>`;
        const ctx = getCtx("setup-inline", "inline");
        $("setup-inline-form").addEventListener("submit", (ev) => {
            ev.preventDefault();
            save(ctx);
        });
        ctx.skip.addEventListener("click", () => skip(ctx));
        ctx.pick.addEventListener("click", () => pickFolder(ctx));
    }

    function populateFields(ctx) {
        ctx.obs.value = info.obs_dir || "";
        ctx.host.value = info.host_name || "";
        ctx.group.value = info.group_name || "";
        ctx.key.value = "";
        ctx.key.placeholder = info.has_google_api_key ? "Já existe uma chave salva (deixe vazio para manter)" : "AIzaSy...";
        ctx.pick.hidden = !info.can_pick_folder;
        ctx.save.disabled = false;
        ctx.save.hidden = false;
        showInlineFeedback(ctx.feedback, "");
    }

    function setReadinessCheckVisible(visible) {
        if (window.BanidoGuide && typeof window.BanidoGuide.setSetupCheckVisible === "function") {
            window.BanidoGuide.setSetupCheckVisible(visible);
        } else {
            const section = $("setup-check") || document.querySelector(".setup-check");
            if (section) section.hidden = !visible;
        }
    }

    function showInlineSetup() {
        const card = $("setup-inline-card");
        if (!card || !info) return;
        buildInlineCard();
        populateFields(getCtx("setup-inline", "inline"));
        const emptyState = $("empty-state");
        const welcomeLead = $("welcome-lead");
        const inlineLead = $("setup-inline-lead");
        const howSteps = $("how-steps");
        if (emptyState) emptyState.classList.add("is-setup-active");
        if (welcomeLead) welcomeLead.hidden = true;
        if (inlineLead) {
            inlineLead.textContent = SETUP_TEXTS.intro;
            inlineLead.hidden = false;
        }
        if (howSteps) howSteps.hidden = true;
        setReadinessCheckVisible(false);
        card.hidden = false;
    }

    function showWorkflowOverview() {
        const card = $("setup-inline-card");
        const emptyState = $("empty-state");
        const welcomeLead = $("welcome-lead");
        const inlineLead = $("setup-inline-lead");
        const howSteps = $("how-steps");
        const shouldRestoreFocus = pendingInlineFocusRestore;
        pendingInlineFocusRestore = false;
        const revealOverview = () => {
            if (emptyState) emptyState.classList.remove("is-setup-active");
            if (inlineLead) inlineLead.hidden = true;
            if (welcomeLead) welcomeLead.hidden = false;
            if (howSteps) howSteps.hidden = false;
            setReadinessCheckVisible(true);
        };
        if (card) {
            if (typeof removeOrHideWithFocus === "function") {
                removeOrHideWithFocus(card, {
                    mode: "hide",
                    useSiblings: false,
                    focusWasInside: shouldRestoreFocus ? true : undefined,
                    afterMutate: revealOverview,
                    fallbacks: ["#btn-setup-recheck", "#content-panel"],
                    preventScroll: true,
                });
            } else {
                card.hidden = true;
                revealOverview();
            }
        } else {
            revealOverview();
        }
    }

    function refreshReadinessCheck() {
        if (window.BanidoGuide && typeof window.BanidoGuide.loadSetupCheck === "function") {
            window.BanidoGuide.loadSetupCheck();
        } else {
            $("btn-setup-recheck")?.click();
        }
    }

    async function open() {
        if (!info) {
            await load();
        }
        buildModal();
        if (info) {
            populateFields(getCtx("setup", "modal"));
        }
        openDialogModal($("setup-modal"));
        $("setup-obs")?.focus?.();
    }

    function close() {
        const modal = $("setup-modal");
        if (modal) closeDialog(modal);
    }

    async function pickFolder(ctx) {
        if (pickingFolder) {
            showInlineFeedback(ctx.feedback, "Já existe uma janela de seleção de pasta aberta. Feche ou conclua a janela atual.", "error");
            return;
        }
        const btn = ctx.pick;
        pickingFolder = true;
        btn.disabled = true;
        btn.textContent = "Aguardando...";
        showInlineFeedback(ctx.feedback, "Uma janela de pastas foi aberta. Se não aparecer, procure por ela na barra de tarefas.", "info");
        try {
            const res = await apiJson("/api/setup/pick-folder", "POST");
            if (res.folder) ctx.obs.value = res.folder;
            showInlineFeedback(ctx.feedback, "");
        } catch (e) {
            showInlineFeedback(ctx.feedback, formatApiError(e), "error");
        } finally {
            pickingFolder = false;
            btn.disabled = false;
            btn.textContent = "Escolher pasta...";
        }
    }

    async function skip(ctx) {
        const card = $("setup-inline-card");
        const hadInlineFocus = ctx.mode === "inline" && Boolean(card && document.activeElement && card.contains(document.activeElement));
        if (ctx.skip) ctx.skip.disabled = true;
        try {
            await apiJson("/api/setup", "POST", { skip: true });
        } catch (e) {
            if (typeof showToast === "function") {
                showToast("Não foi possível salvar a opção de pular o assistente: " + formatApiError(e), { kind: "warn" });
            }
        }
        if (ctx.skip) ctx.skip.disabled = false;
        if (info) info.needs_setup = false;
        if (ctx.mode === "modal") close();
        refreshReadinessCheck();
        pendingInlineFocusRestore = hadInlineFocus;
        showWorkflowOverview();
    }

    async function save(ctx, createMissingFolders = false) {
        const allowCreate = createMissingFolders === true;
        const card = $("setup-inline-card");
        const hadInlineFocus = ctx.mode === "inline" && Boolean(card && document.activeElement && card.contains(document.activeElement));
        const btn = ctx.save;
        btn.disabled = true;
        showInlineFeedback(ctx.feedback, "Salvando...", "info");
        try {
            const keyValue = ctx.key.value;
            const res = await apiJson("/api/setup", "POST", {
                obs_dir: ctx.obs.value,
                host_name: ctx.host.value,
                group_name: ctx.group.value,
                google_api_key: keyValue,
                create_missing_folders: allowCreate,
            });
            if (!res.restart_needed) {
                if (info) {
                    info.needs_setup = false;
                    if (keyValue && keyValue.trim()) info.has_google_api_key = true;
                }
                showInlineFeedback(ctx.feedback, "Configuração salva.", "ok");
                if (ctx.mode === "modal") close();
                if (typeof showToast === "function") {
                    showToast("Configuração salva.", { kind: "ok" });
                }
                refreshReadinessCheck();
                pendingInlineFocusRestore = hadInlineFocus;
                showWorkflowOverview();
                if (typeof loadSettings === "function") loadSettings(true);
                if (typeof loadVideos === "function") loadVideos(true);
                btn.disabled = false;
                return;
            }
            if (res.restart_supported) {
                showInlineFeedback(ctx.feedback, "Configuração salva. Reiniciando o programa para aplicar... (alguns segundos)", "ok");
                await apiJson("/api/update/restart", "POST");
                waitForServerAndReload(120000, () => {
                    showInlineFeedback(ctx.feedback, "O programa não voltou a tempo. Abra o Banido Studio de novo pelo atalho.", "error");
                });
            } else {
                showInlineFeedback(ctx.feedback, "Configuração salva. Feche esta janela do programa e abra o Banido Studio de novo pelo atalho para aplicar.", "ok");
                btn.hidden = true;
            }
        } catch (e) {
            if (!allowCreate && e.data && e.data.can_create_missing_folders) {
                const folders = (e.data.missing_folders || []).join("\n");
                const confirmed = await confirmDialog({
                    title: "Criar pasta inexistente?",
                    message: `A pasta abaixo ainda não existe:\n\n${folders}\n\nVerifique se o caminho foi digitado corretamente. Deseja criar essa pasta agora?`,
                    confirmLabel: "Criar pasta e salvar",
                    cancelLabel: "Corrigir caminho",
                });
                if (confirmed) {
                    return save(ctx, true);
                }
            }
            showInlineFeedback(ctx.feedback, formatApiError(e), "error");
            btn.disabled = false;
        }
    }

    async function load() {
        try {
            info = await apiJson("/api/setup");
        } catch (_) {
            return null;
        }
        return info;
    }

    window.BanidoSetup = {
        open,
        close,
    };

    document.addEventListener("DOMContentLoaded", async () => {
        await load();
        if (info && info.needs_setup) {
            showInlineSetup();
        } else {
            showWorkflowOverview();
            refreshReadinessCheck();
        }
    });
})();
