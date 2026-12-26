// Fila de vários vídeos e processamento noturno (E3).
// Usa window.fetch (o programa já injeta o token X-Banido-Token) e as variáveis globais do painel (allVideos).
(function () {
    "use strict";

    let snap = null;
    let pollTimer = null;
    let pollStarted = false;
    let refreshInFlight = null;
    const STATE_LABEL = { waiting: "Aguardando", running: "Em andamento", done: "Concluído", failed: "Falhou" };

    function $(id) { return document.getElementById(id); }

    function isModalOpen() {
        return Boolean($("fila-modal")?.open);
    }

    function currentPollDelay() {
        return isModalOpen() ? 3000 : 15000;
    }

    function clearPollTimer() {
        if (pollTimer) {
            clearTimeout(pollTimer);
            pollTimer = null;
        }
    }

    function schedulePoll(delayMs = currentPollDelay()) {
        clearPollTimer();
        if (!pollStarted || (typeof document !== "undefined" && document.hidden)) return;
        pollTimer = setTimeout(runPollTick, delayMs);
    }

    function title(filename) {
        return typeof describeRecording === "function" ? describeRecording(filename).title : filename;
    }

    function whenText(video) {
        return typeof describeRecording === "function" ? describeRecording(video.filename).when : "";
    }

    function buildModal() {
        if ($("fila-modal")) return;
        const modal = document.createElement("dialog");
        modal.className = "app-dialog modal-card setup-card fila-card";
        modal.id = "fila-modal";
        modal.setAttribute("closedby", "closerequest");
        modal.setAttribute("aria-labelledby", "fila-title");
        modal.innerHTML = `
            <div class="modal-header">
                <h3 id="fila-title">Fila de vários vídeos</h3>
                <button id="fila-close" class="btn-close" type="button" aria-label="Fechar">Fechar</button>
            </div>
            <div class="modal-body">
                <p class="setup-intro">Marque as gravações, escolha quando começar e deixe o programa trabalhar. Ele processa um vídeo por vez. Se um falhar, ele segue para o próximo e anota o motivo.</p>

                <div id="fila-power-banner" class="fila-power" hidden></div>

                <h4>1. Escolha as gravações</h4>
                <div class="fila-tools">
                    <button type="button" id="fila-pick-pending" class="btn-secondary btn-sm">Marcar as não processadas</button>
                    <button type="button" id="fila-pick-none" class="btn-secondary btn-sm">Desmarcar tudo</button>
                </div>
                <div id="fila-videos" class="fila-videos"></div>

                <fieldset class="fila-fieldset" aria-describedby="fila-start-hint">
                    <legend class="fila-legend">2. Quando começar</legend>
                    <label class="check-row"><input type="radio" name="fila-start" value="now" checked aria-describedby="fila-start-hint"> <span>Agora</span></label>
                    <div class="fila-start-at-row">
                        <label class="check-row"><input type="radio" name="fila-start" value="at" aria-describedby="fila-start-hint"> <span>À noite</span></label>
                        <div id="fila-time-slot"></div>
                    </div>
                    <small id="fila-start-hint" class="field-hint">O relógio do PC é a referência. Se o horário já passou hoje, começa amanhã.</small>
                </fieldset>

                <div id="fila-after-slot"></div>

                <p class="setup-intro ui-mt">A fila usa a mesma IA, o mesmo modelo e as mesmas opções de volume e falas que estão na tela principal.</p>
                <p id="fila-feedback" class="setup-feedback" hidden></p>

                <h4>Fila atual</h4>
                <div id="fila-start-info" class="fila-start-info" hidden></div>
                <div id="fila-items" class="fila-items"></div>
                <div class="fila-tools">
                    <button type="button" id="fila-toggle-pause" class="btn-secondary btn-sm" hidden>Pausar fila</button>
                    <button type="button" id="fila-start-now" class="btn-secondary btn-sm" hidden>Começar agora</button>
                    <button type="button" id="fila-clear" class="btn-secondary btn-sm">Limpar concluídos e falhas</button>
                    <button type="button" id="fila-cancel" class="btn-secondary btn-sm">Tirar da fila o que não começou</button>
                </div>
            </div>
            <div class="modal-footer">
                <button type="button" id="fila-add" class="btn-primary">Adicionar à fila</button>
            </div>`;
        document.body.appendChild(modal);

        const timeInput = document.createElement("input");
        timeInput.type = "time";
        timeInput.id = "fila-time";
        timeInput.value = "23:00";
        const timeField = createLabeledField({
            id: "fila-time",
            label: "Horário",
            control: timeInput,
            describedBy: "fila-start-hint",
            wrapperClass: "fila-time-field",
        });
        modal.querySelector("#fila-time-slot").replaceWith(timeField.wrapper);

        const afterSelect = document.createElement("select");
        afterSelect.id = "fila-after";
        [
            ["none", "Não fazer nada (o PC continua ligado)"],
            ["sleep", "Suspender o PC"],
            ["shutdown", "Desligar o PC"],
        ].forEach(([val, text]) => {
            const opt = document.createElement("option");
            opt.value = val;
            opt.textContent = text;
            afterSelect.appendChild(opt);
        });
        const afterField = createLabeledField({
            id: "fila-after",
            label: "3. Quando terminar",
            control: afterSelect,
            hint: "Antes de suspender ou desligar, o programa avisa e espera 1 minuto. Dá para cancelar nesse prazo.",
            hintId: "fila-after-hint",
            wrapperClass: "fila-after-field",
        });
        modal.querySelector("#fila-after-slot").replaceWith(afterField.wrapper);

        $("fila-close").addEventListener("click", close);
        $("fila-add").addEventListener("click", addToQueue);
        $("fila-clear").addEventListener("click", () => act("/api/queue/clear"));
        $("fila-cancel").addEventListener("click", async () => {
            if (await confirmDialog({
                title: "Cancelar itens da fila",
                message: "Tirar da fila tudo o que ainda não começou? O vídeo em andamento continua até o fim.",
                confirmLabel: "Tirar da fila",
                danger: true,
            })) {
                act("/api/queue/cancel");
            }
        });
        $("fila-toggle-pause").addEventListener("click", async () => {
            const wasPaused = Boolean(snap?.paused);
            const ok = await act(wasPaused ? "/api/queue/resume" : "/api/queue/pause");
            if (ok && typeof announceStatus === "function") {
                announceStatus(wasPaused ? "Fila retomada." : "Fila pausada.");
            }
        });
        $("fila-start-now").addEventListener("click", () => act("/api/queue/start-now"));
        $("fila-pick-pending").addEventListener("click", () => pick(v => v.status === "unprocessed" || v.status === "error"));
        $("fila-pick-none").addEventListener("click", () => pick(() => false));
        $("fila-time").addEventListener("focus", () => { document.querySelector('input[name="fila-start"][value="at"]').checked = true; });
        $("fila-items").addEventListener("click", ev => {
            const moveBtn = ev.target.closest("[data-move-id]");
            if (moveBtn && !moveBtn.disabled) {
                moveItem(moveBtn.dataset.moveId, moveBtn.dataset.moveDir);
                return;
            }
            const btn = ev.target.closest("[data-remove]");
            if (btn) act(`/api/queue/remove/${btn.dataset.remove}`);
        });
        $("fila-power-banner").addEventListener("click", ev => {
            if (ev.target.closest("button")) act("/api/queue/cancel-power");
        });
        modal.addEventListener("close", () => {
            schedulePoll(currentPollDelay());
        });
    }

    function pick(rule) {
        document.querySelectorAll("#fila-videos input[type=checkbox]").forEach(cb => {
            const v = (typeof allVideos !== "undefined" ? allVideos : []).find(x => String(x.id) === cb.value);
            cb.checked = Boolean(v && rule(v));
        });
    }

    let lastVideosSig = null;
    let lastQueueHtml = null;
    let lastPowerText = null;

    function renderVideos() {
        const queued = new Set((snap?.items || []).filter(i => i.status === "waiting" || i.status === "running").map(i => i.video_id));
        const list = (typeof allVideos !== "undefined" ? allVideos : []).filter(v => v.status !== "processing" && !queued.has(v.id));
        const box = $("fila-videos");
        if (!box) return;
        const sig = list.map(v => `${v.id}\0${v.filename}\0${v.status}`).join("\n");
        if (sig === lastVideosSig) return;
        lastVideosSig = sig;
        const checked = new Set(Array.from(box.querySelectorAll("input:checked")).map(cb => cb.value));
        if (!list.length) {
            box.innerHTML = `<p class="fila-empty">Nenhuma gravação livre para a fila agora.</p>`;
            return;
        }
        const labels = { unprocessed: "Não processado", completed: "Pronto", error: "Erro" };
        box.innerHTML = list.map(v => `
            <label class="fila-video">
                <input type="checkbox" value="${escapeHtml(v.id)}"${checked.has(String(v.id)) ? " checked" : ""}>
                <span class="fila-video-name">${escapeHtml(title(v.filename))}<small>${escapeHtml(whenText(v))}</small></span>
                <span class="fila-video-status">${escapeHtml(labels[v.status] || v.status)}</span>
            </label>`).join("");
    }

    function renderQueue() {
        const items = snap?.items || [];
        const box = $("fila-items");
        if (!box) return;
        const waitingIds = items.filter(i => i.status === "waiting").map(i => i.id);
        const nextHtml = !items.length
            ? `<p class="fila-empty">A fila está vazia.</p>`
            : items.map(i => {
                const itemName = title(i.filename || ("Vídeo " + i.video_id));
                const erro = i.status === "failed" && i.error_friendly ? `<small class="fila-error">${escapeHtml(i.error_friendly)}</small>` : "";
                const waitIdx = i.status === "waiting" ? waitingIds.indexOf(i.id) : -1;
                const isFirstWaiting = waitIdx === 0;
                const isLastWaiting = waitIdx === waitingIds.length - 1;
                const tirar = i.status === "waiting"
                    ? `<div class="fila-item-actions"><button type="button" class="btn-secondary fila-move-btn" data-move-id="${escapeHtml(i.id)}" data-move-dir="up" aria-label="Subir ${escapeHtml(itemName)} na fila"${isFirstWaiting ? " disabled" : ""}>Subir</button><button type="button" class="btn-secondary fila-move-btn" data-move-id="${escapeHtml(i.id)}" data-move-dir="down" aria-label="Descer ${escapeHtml(itemName)} na fila"${isLastWaiting ? " disabled" : ""}>Descer</button><button type="button" class="btn-link" data-remove="${escapeHtml(i.id)}" aria-label="Tirar ${escapeHtml(itemName)} da fila">Tirar</button></div>`
                    : "";
                return `<div class="fila-item is-${escapeHtml(i.status)}">
                    <span class="fila-item-name">${escapeHtml(itemName)}${erro}</span>
                    <span class="fila-item-state">${escapeHtml(STATE_LABEL[i.status] || i.status)}</span>${tirar}
                </div>`;
            }).join("");
        if (nextHtml !== lastQueueHtml) {
            lastQueueHtml = nextHtml;
            box.innerHTML = nextHtml;
        }
        const s = snap?.settings || {};
        const waiting = waitingIds.length > 0;
        const running = items.some(i => i.status === "running");
        const paused = Boolean(snap?.paused);
        const parts = [];
        if (paused && waiting) {
            parts.push(
                running
                    ? "Fila pausada. O vídeo atual termina normalmente e o próximo só começa quando você retomar."
                    : "Fila pausada. O próximo vídeo só começa quando você retomar."
            );
        }
        if (waiting && s.start_at) {
            if (typeof s.start_at === "string" && s.start_at.includes(" ")) {
                const [dia, hora] = s.start_at.split(" ");
                const [a, m, d] = dia.split("-");
                parts.push(
                    (a && m && d)
                        ? `Começa em ${d}/${m}/${a} às ${hora} (hora do PC).`
                        : `Começa em ${s.start_at} (hora do PC).`
                );
            } else {
                parts.push(`Começa em ${s.start_at} (hora do PC).`);
            }
        }
        const after = { sleep: "suspender", shutdown: "desligar" }[s.after];
        if (after && (waiting || running)) {
            parts.push(`Quando terminar, o PC vai ${after}.`);
        }
        const info = $("fila-start-info");
        info.hidden = parts.length === 0;
        info.textContent = parts.join(" ");
        info.classList.toggle("is-paused", paused && waiting);

        const pauseBtn = $("fila-toggle-pause");
        if (pauseBtn) {
            pauseBtn.hidden = !(waiting || paused);
            pauseBtn.textContent = paused ? "Retomar fila" : "Pausar fila";
            pauseBtn.className = paused ? "btn-primary btn-sm" : "btn-secondary btn-sm";
        }
        $("fila-start-now").hidden = !(waiting && s.start_at && !paused);
    }

    function renderPower() {
        const pend = snap?.pending_power;
        const text = pend ? `O PC vai ${pend.action === "shutdown" ? "desligar" : "suspender"} em ${pend.seconds_left} s.` : "";
        const inModalEl = $("fila-power-banner");
        if (inModalEl) {
            if (!pend) {
                inModalEl.hidden = true;
                lastPowerText = "";
            } else {
                inModalEl.hidden = false;
                if (text !== lastPowerText) {
                    lastPowerText = text;
                    inModalEl.innerHTML = `<span>${escapeHtml(text)}</span><button type="button" class="btn-secondary btn-sm">Cancelar</button>`;
                }
            }
        }
        if (typeof showToast === "function" && typeof dismissToast === "function") {
            if (!pend || $("fila-modal")?.open) {
                dismissToast("fila-power-global");
            } else {
                showToast(text, {
                    id: "fila-power-global",
                    kind: "error",
                    persistent: true,
                    actionLabel: "Cancelar",
                    onAction: () => act("/api/queue/cancel-power"),
                    silentUpdate: Boolean(document.getElementById("fila-power-global")),
                });
            }
        }
    }

    function updateButton() {
        const btn = $("btn-open-fila");
        if (!btn) return;
        const items = snap?.items || [];
        const n = items.filter(i => i.status === "waiting" || i.status === "running").length;
        const hasWaiting = items.some(i => i.status === "waiting");
        const paused = Boolean(snap?.paused && hasWaiting);
        if (!n) {
            btn.textContent = "Fila de vídeos";
        } else if (paused) {
            btn.textContent = `Fila de vídeos (${n} · pausada)`;
        } else {
            btn.textContent = `Fila de vídeos (${n})`;
        }
    }

    function render() {
        updateButton();
        renderPower();
        if ($("fila-modal")?.open) {
            renderVideos();
            renderQueue();
        }
    }

    function refresh() {
        if (refreshInFlight) return refreshInFlight;
        refreshInFlight = (async () => {
            try {
                snap = await apiJson("/api/queue");
                if (typeof dismissToast === "function") dismissToast("load-error-queue");
                render();
            } catch (e) {
                if ($("fila-modal")?.open) {
                    showInlineFeedback("fila-feedback", "Não consegui atualizar a fila: " + formatApiError(e), "error");
                } else if (typeof reportLoadError === "function") {
                    reportLoadError("queue", "a fila de vídeos", refresh);
                }
            }
            finally {
                refreshInFlight = null;
            }
        })();
        return refreshInFlight;
    }

    async function runPollTick() {
        clearPollTimer();
        if (!pollStarted || (typeof document !== "undefined" && document.hidden)) return;
        try {
            await refresh();
        } finally {
            schedulePoll(currentPollDelay());
        }
    }

    async function act(path, body) {
        try {
            snap = await apiJson(path, "POST", body);
            showInlineFeedback("fila-feedback", "");
            render();
            return true;
        } catch (e) {
            showInlineFeedback("fila-feedback", formatApiError(e), "error");
            return false;
        }
    }

    async function moveItem(itemId, direction) {
        const ok = await act(`/api/queue/move/${itemId}`, { direction });
        if (!ok) return;
        const box = $("fila-items");
        if (!box) return;
        const idEsc = String(itemId);
        const opposite = direction === "up" ? "down" : "up";
        const target =
            box.querySelector(`[data-move-id="${idEsc}"][data-move-dir="${direction}"]:not(:disabled)`) ||
            box.querySelector(`[data-move-id="${idEsc}"][data-move-dir="${opposite}"]:not(:disabled)`) ||
            box.querySelector(`[data-remove="${idEsc}"]`);
        if (target && typeof target.focus === "function") {
            target.focus();
        }
        if (typeof announceStatus === "function") {
            announceStatus(direction === "up" ? "Vídeo movido para cima na fila." : "Vídeo movido para baixo na fila.");
        }
    }

    async function addToQueue() {
        const ids = Array.from(document.querySelectorAll("#fila-videos input:checked")).map(cb => Number(cb.value));
        if (!ids.length) { showInlineFeedback("fila-feedback", "Marque pelo menos uma gravação.", "error"); return; }
        const at = document.querySelector('input[name="fila-start"]:checked')?.value === "at";
        const after = $("fila-after").value;
        let confirmPower = Boolean(snap?.settings?.power_confirmed);
        if (after !== "none" && !confirmPower) {
            const nome = after === "shutdown" ? "DESLIGAR" : "SUSPENDER";
            confirmPower = await confirmDialog({
                title: "Confirmar ação ao terminar a fila",
                message: `Quando a fila terminar, o programa vai ${nome} o PC, com aviso de 1 minuto para cancelar.\n\nSalve o que estiver aberto em outros programas. Confirmar?`,
                confirmLabel: "Confirmar",
                danger: true,
            });
            if (!confirmPower) return;
        }
        const separateTracks = typeof getSeparateTracksRequestValue === "function"
            ? getSeparateTracksRequestValue()
            : null;
        const body = {
            video_ids: ids,
            engine: $("select-engine")?.value || "gemini",
            custom_model: $("select-active-model")?.value || "",
            normalize_audio: Boolean($("chk-normalize-on-process")?.checked),
            separate_tracks: separateTracks,
            start_time: at ? ($("fila-time").value || "23:00") : "",
            after: after,
            confirm_power: confirmPower,
        };
        $("fila-add").disabled = true;
        try {
            const res = await apiJson("/api/queue/add", "POST", body);
            snap = res;
            const pulados = (res.skipped || []).length;
            showInlineFeedback("fila-feedback", `${res.added.length} gravação(ões) na fila.` + (pulados ? ` ${pulados} ficou(aram) de fora (já estavam na fila ou em processamento).` : ""), "ok");
            if (typeof loadVideos === "function") loadVideos(false);
            render();
        } catch (e) {
            showInlineFeedback("fila-feedback", formatApiError(e), "error");
        } finally {
            $("fila-add").disabled = false;
        }
    }

    async function open() {
        buildModal();
        clearPollTimer();
        await refresh();
        openDialogModal($("fila-modal"));
        render();
        schedulePoll(currentPollDelay());
    }

    function close() {
        closeDialog($("fila-modal"));
        schedulePoll(currentPollDelay());
    }

    function addOpenButton() {
        const host = $("btn-open-history");
        if (!host || $("btn-open-fila")) return;
        const btn = document.createElement("button");
        btn.id = "btn-open-fila";
        btn.type = "button";
        btn.className = host.className;
        btn.textContent = "Fila de vídeos";
        btn.title = "Processar várias gravações em sequência, inclusive à noite";
        btn.addEventListener("click", open);
        host.parentNode.insertBefore(btn, host.nextSibling);
    }

    if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
        document.addEventListener("visibilitychange", () => {
            if (!pollStarted) return;
            if (document.hidden) {
                clearPollTimer();
            } else {
                runPollTick();
            }
        });

        document.addEventListener("DOMContentLoaded", () => {
            addOpenButton();
            pollStarted = true;
            if (!document.hidden) {
                runPollTick();
            }
        });
    }
})();
