// Avisos ao terminar (E4): link do Discord, aviso de teste e faixa na tela quando um processamento acaba.
// Usa window.fetch (o programa já injeta o token X-Banido-Token).
(function () {
    "use strict";

    function $(id) { return document.getElementById(id); }

    let lastState = null;

    function clearWebhookError() {
        const input = $("input-discord-webhook");
        if (input) {
            input.classList.remove("is-invalid");
            input.removeAttribute("aria-invalid");
        }
    }

    function showState(st) {
        lastState = st || { has_discord_webhook: false, discord_webhook_masked: "" };
        const input = $("input-discord-webhook");
        const fb = $("discord-webhook-feedback");
        const clear = $("btn-clear-discord-webhook");
        if (!input || !fb) return;
        input.value = "";
        clearWebhookError();
        if (lastState.has_discord_webhook) {
            input.placeholder = `Link salvo (${lastState.discord_webhook_masked}). Cole outro para trocar`;
            fb.innerHTML = `<span class="text-ok">Link salvo.</span> Os avisos também vão para o Discord.`;
            if (clear) clear.style.display = "inline-block";
        } else {
            input.placeholder = "https://discord.com/api/webhooks/...";
            fb.textContent = "No Discord: Editar canal, Integrações, Webhooks, Novo webhook, Copiar URL.";
            if (clear) clear.style.display = "none";
        }
    }

    async function loadState() {
        try {
            showState(await apiJson("/api/notify"));
        } catch (e) {
            const fb = $("discord-webhook-feedback");
            if (fb) fb.innerHTML = `<span class="text-error">${escapeHtml(formatApiError(e))}</span>`;
        }
        window.BanidoSettings?.updateDirtyState?.();
    }

    function getDirtyCount() {
        const input = $("input-discord-webhook");
        return input && input.value.trim() ? 1 : 0;
    }

    function resetState() {
        if (lastState) {
            showState(lastState);
        } else {
            const input = $("input-discord-webhook");
            if (input) input.value = "";
            clearWebhookError();
        }
    }

    async function saveWebhook() {
        const input = $("input-discord-webhook");
        const fb = $("discord-webhook-feedback");
        if (!input) return { ok: true };
        const url = input.value.trim();
        if (!url) return { ok: true };
        clearWebhookError();
        try {
            showState(await apiJson("/api/notify/webhook", "POST", { url }));
            return { ok: true };
        } catch (e) {
            input.classList.add("is-invalid");
            input.setAttribute("aria-invalid", "true");
            if (fb) fb.innerHTML = `<span class="text-error">${escapeHtml(formatApiError(e))}</span>`;
            return { ok: false, message: formatApiError(e) };
        }
    }

    async function clearWebhook() {
        const ok = await confirmDialog({
            title: "Remover link do Discord",
            message: "Remover o link do Discord? Os avisos do Windows continuam.",
            confirmLabel: "Remover",
            danger: true,
        });
        if (!ok) return;
        await withButtonBusy($("btn-clear-discord-webhook"), async () => {
            try {
                showState(await apiJson("/api/notify/webhook", "POST", { clear: true }));
                window.BanidoSettings?.updateDirtyState?.();
            } catch (e) {
                $("discord-webhook-feedback").innerHTML = `<span class="text-error">${escapeHtml(formatApiError(e))}</span>`;
            }
        }, { label: "Removendo..." });
    }

    function formatWindowsTestStatus(r) {
        const status = r.windows_status || (r.windows ? "sent" : "unsupported");
        if (status === "sent") return "aviso do Windows enviado";
        if (status === "error") {
            const detalhe = typeof r.windows_error === "string" ? r.windows_error.trim().replace(/\.+$/, "") : "";
            return detalhe
                ? `falha ao enviar aviso do Windows: ${detalhe}`
                : "não foi possível enviar o aviso do Windows";
        }
        return "o aviso do Windows só funciona no Windows";
    }

    async function sendTest() {
        await withButtonBusy($("btn-test-notify"), async () => {
            const fb = $("notify-test-feedback");
            if (!fb) return;
            const input = $("input-discord-webhook");
            const url = input ? input.value.trim() : "";
            clearWebhookError();
            fb.textContent = "Enviando...";
            try {
                const r = await apiJson("/api/notify/test", "POST", url ? { url } : undefined);
                const partes = [formatWindowsTestStatus(r)];
                if (r.discord_configured) {
                    if (r.discord) {
                        const unsaved = r.discord_unsaved === true || (r.discord_unsaved === undefined && Boolean(url));
                        partes.push(
                            unsaved
                                ? "Discord enviado (clique em Salvar alterações para guardar o link)"
                                : "Discord enviado"
                        );
                    } else {
                        partes.push("o Discord não recebeu (confira o link)");
                    }
                }
                const msg = `${partes.join("; ")}.`;
                const hasError = r.windows_status === "error" || (r.discord_configured && !r.discord);
                if (hasError) {
                    fb.innerHTML = `<span class="text-error">${escapeHtml(msg)}</span>`;
                } else {
                    fb.textContent = msg;
                }
            } catch (e) {
                if (input && url && e && e.status === 400) {
                    input.classList.add("is-invalid");
                    input.setAttribute("aria-invalid", "true");
                }
                fb.innerHTML = `<span class="text-error">${escapeHtml(formatApiError(e))}</span>`;
            }
        }, { label: "Enviando..." });
    }

    // Faixa na tela quando um processamento termina (o mesmo aviso, para quem não vê o balão do Windows).
    let wasBusy = false;
    async function handleStatusUpdate(st) {
        if (!st || typeof st !== "object") return;
        const busy = (st.active_count || 0) > 0;
        const justFinished = wasBusy && !busy;
        wasBusy = busy;
        if (justFinished) {
            try {
                const h = await apiJson("/api/history?limit=1");
                if (typeof dismissToast === "function") dismissToast("load-error-job-end");
                const j = (h.jobs || [])[0];
                if (j && j.status === "completed") banner(`Processamento concluído: ${j.filename}`, "ok");
                else if (j && j.status === "error") banner(`O processamento falhou: ${j.filename}. ${j.error_friendly || ""}`, "error");
            } catch (e) {
                console.error("Erro ao consultar resultado do processamento:", e);
                if (typeof reportLoadError === "function") {
                    reportLoadError("job-end", "o resultado do processamento", () => {
                        wasBusy = true;
                        handleStatusUpdate({ active_count: 0 });
                    });
                }
            }
        }
    }

    if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
        window.addEventListener("banido:status", (ev) => {
            handleStatusUpdate(ev && ev.detail);
        });
    }

    function banner(text, kind) {
        if (typeof showToast === "function") {
            showToast(text, {
                id: "job-end-banner",
                kind: kind === "error" ? "error" : "ok",
                persistent: true,
            });
            return;
        }
        let el = $("job-end-banner");
        const previousFocus = document.activeElement && document.activeElement !== document.body && (!el || !el.contains(document.activeElement))
            ? document.activeElement
            : null;
        if (!el) {
            el = document.createElement("div");
            el.id = "job-end-banner";
            el.className = "job-end-banner";
            el.setAttribute("role", "status");
            document.body.appendChild(el);
        }
        el.className = "job-end-banner is-" + kind;
        el.innerHTML = `<span>${escapeHtml(text)}</span><button type="button" aria-label="Fechar">Fechar</button>`;
        el.querySelector("button").addEventListener("click", () => {
            if (typeof removeOrHideWithFocus === "function") {
                removeOrHideWithFocus(el, {
                    mode: "remove",
                    useSiblings: false,
                    fallbacks: [previousFocus, "#content-panel"],
                    preventScroll: true,
                });
            } else {
                el.remove();
                if (previousFocus && previousFocus.isConnected && typeof previousFocus.focus === "function") {
                    previousFocus.focus({ preventScroll: true });
                } else {
                    document.getElementById("content-panel")?.focus({ preventScroll: true });
                }
            }
        });
    }

    window.BanidoNotifySettings = {
        load: loadState,
        getDirtyCount,
        hasChanges: () => getDirtyCount() > 0,
        reset: resetState,
        save: saveWebhook,
        clearError: clearWebhookError,
    };

    document.addEventListener("DOMContentLoaded", () => {
        $("input-discord-webhook")?.addEventListener("input", () => {
            clearWebhookError();
            window.BanidoSettings?.updateDirtyState?.();
        });
        $("btn-clear-discord-webhook")?.addEventListener("click", clearWebhook);
        $("btn-test-notify")?.addEventListener("click", sendTest);
    });
})();
