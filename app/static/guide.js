// Guia para iniciantes: diagnóstico de primeiros passos, etapas do vídeo, abas e explicações ("?").
// Não altera a lógica do app.js: só observa o estado da página e organiza a navegação.
(function () {
    "use strict";

    const $ = (id) => document.getElementById(id);

    // ------------------------------------------------------------------
    // Primeiros passos
    // ------------------------------------------------------------------
    const STATUS_TEXT = { ok: "Tudo certo", warn: "Atenção", error: "Precisa resolver" };

    async function loadSetupCheck() {
        const list = $("setup-items");
        const summary = $("setup-summary");
        const btn = $("btn-setup-recheck");
        if (!list) return;
        if (btn) { btn.disabled = true; btn.textContent = "Verificando..."; }
        try {
            const res = await fetch("/api/setup/check", { cache: "no-store" });
            const data = await res.json().catch(() => ({}));
            if (!res.ok) throw new Error(formatApiError(res, data));
            renderSetup(data);
        } catch (e) {
            summary.textContent = "Não foi possível verificar agora. Confira se o Banido Studio está aberto.";
        } finally {
            if (btn) { btn.disabled = false; btn.textContent = "Verificar de novo"; }
        }
    }

    function buildSetupAction(item) {
        if (item.status === "ok" || !item.action) return null;
        const defaultLabels = {
            "open-settings": "Abrir configurações",
            "open-env-settings": "Abrir configurações avançadas",
            "open-installer": "Baixar instalador oficial",
        };
        const label = item.action_label || defaultLabels[item.action] || "Abrir configurações";
        if (item.action === "open-installer") {
            const rawUrl = typeof item.action_url === "string" && /^https:\/\//i.test(item.action_url)
                ? item.action_url
                : "https://github.com/MatheusAlves350/banido-studio-ai/releases/latest";
            const a = document.createElement("a");
            a.className = "btn-secondary btn-sm setup-action";
            a.href = rawUrl;
            a.target = "_blank";
            a.rel = "noopener";
            a.textContent = label;
            return a;
        }
        if (item.action === "open-settings" || item.action === "open-env-settings") {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn-secondary btn-sm setup-action";
            btn.dataset.action = item.action;
            btn.textContent = label;
            btn.addEventListener("click", () => {
                if (item.action === "open-env-settings" && window.BanidoEnvSettings && typeof window.BanidoEnvSettings.open === "function") {
                    window.BanidoEnvSettings.open();
                } else {
                    $("btn-open-settings")?.click();
                }
            });
            return btn;
        }
        return null;
    }

    function renderSetup(data) {
        const list = $("setup-items");
        const summary = $("setup-summary");
        const items = data.items || [];
        const order = { error: 0, warn: 1, ok: 2 };
        const sorted = items.toSorted((a, b) => order[a.status] - order[b.status]);
        const pending = items.filter(i => i.status !== "ok");

        if (data.errors > 0) {
            summary.textContent = data.errors === 1
                ? "Falta 1 coisa para o Banido Studio funcionar. Veja como resolver abaixo."
                : `Faltam ${data.errors} coisas para o Banido Studio funcionar. Veja como resolver abaixo.`;
            summary.className = "setup-summary is-error";
        } else if (pending.length > 0) {
            summary.textContent = "Já dá para usar. Há algumas sugestões para funcionar melhor.";
            summary.className = "setup-summary is-warn";
        } else {
            summary.textContent = "Tudo pronto. Escolha uma gravação na lista para começar.";
            summary.className = "setup-summary is-ok";
        }

        const frag = document.createDocumentFragment();
        sorted.forEach(i => {
            const li = document.createElement("li");
            li.className = `setup-item is-${i.status || "warn"}`;

            const dot = document.createElement("span");
            dot.className = "setup-dot";
            dot.setAttribute("aria-hidden", "true");
            li.appendChild(dot);

            const body = document.createElement("div");
            body.className = "setup-body";

            const titleEl = document.createElement("div");
            titleEl.className = "setup-title";
            const sr = document.createElement("span");
            sr.className = "sr-only";
            sr.textContent = `${STATUS_TEXT[i.status] || ""}: `;
            titleEl.appendChild(sr);
            titleEl.appendChild(document.createTextNode(i.title || ""));
            body.appendChild(titleEl);

            if (i.detail) {
                const detailEl = document.createElement("div");
                detailEl.className = "setup-detail";
                detailEl.textContent = i.detail;
                body.appendChild(detailEl);
            }

            if (i.status !== "ok" && i.fix) {
                const fixEl = document.createElement("div");
                fixEl.className = "setup-fix";
                fixEl.textContent = i.fix;
                body.appendChild(fixEl);
            }

            const actionEl = buildSetupAction(i);
            let techEl = null;
            if (i.status !== "ok" && i.technical) {
                techEl = document.createElement("details");
                techEl.className = "setup-tech";
                const sum = document.createElement("summary");
                sum.textContent = "Ver detalhes técnicos";
                const pre = document.createElement("pre");
                pre.className = "setup-tech-text";
                pre.textContent = i.technical;
                techEl.appendChild(sum);
                techEl.appendChild(pre);
            }

            if (actionEl || techEl) {
                const actionsWrap = document.createElement("div");
                actionsWrap.className = "setup-actions";
                if (actionEl) actionsWrap.appendChild(actionEl);
                if (techEl) actionsWrap.appendChild(techEl);
                body.appendChild(actionsWrap);
            }

            li.appendChild(body);
            frag.appendChild(li);
        });
        list.replaceChildren(frag);
    }

    // ------------------------------------------------------------------
    // Abas de resultados
    // ------------------------------------------------------------------
    function tabs() {
        return Array.from(document.querySelectorAll('.tabs [role="tab"]'));
    }

    function selectTab(panelId, focus = false) {
        let activeTab = null;
        tabs().forEach(t => {
            const on = t.getAttribute("aria-controls") === panelId;
            t.setAttribute("aria-selected", on ? "true" : "false");
            t.tabIndex = on ? 0 : -1;
            const panel = $(t.getAttribute("aria-controls"));
            if (panel) panel.hidden = on ? false : "until-found";
            if (on) {
                activeTab = t;
                t.scrollIntoView({ block: "nearest", inline: "nearest" });
                if (focus) t.focus();
            }
        });
        if (activeTab) {
            activeTab.dispatchEvent(new CustomEvent("guide:tabchange", {
                bubbles: true,
                detail: { panelId, tab: activeTab },
            }));
        }
    }

    function setupTabs() {
        const all = tabs();
        all.forEach((t, idx) => {
            t.addEventListener("click", () => selectTab(t.getAttribute("aria-controls")));
            t.addEventListener("keydown", (e) => {
                let targetIdx = null;
                if (e.key === "ArrowRight") targetIdx = (idx + 1) % all.length;
                else if (e.key === "ArrowLeft") targetIdx = (idx + all.length - 1) % all.length;
                else if (e.key === "Home") targetIdx = 0;
                else if (e.key === "End") targetIdx = all.length - 1;
                if (targetIdx === null) return;
                e.preventDefault();
                selectTab(all[targetIdx].getAttribute("aria-controls"), true);
            });
        });

        const results = $("results-container");
        results?.addEventListener("beforematch", (e) => {
            const panel = e.target.closest?.('.tab-panel[role="tabpanel"]');
            if (panel?.id) selectTab(panel.id);
        });

        selectTab("tab-titulo");
    }

    // ------------------------------------------------------------------
    // Etapas (1 jogo, 2 processar, 3 vozes, 4 publicar)
    // ------------------------------------------------------------------
    function isShown(el) {
        return !!el && el.style.display !== "none" && el.offsetParent !== null;
    }

    function pendingVoices() {
        const grid = $("speakers-grid");
        if (!grid) return 0;
        return grid.querySelectorAll(".speaker-suggestion").length;
    }

    function computeSteps() {
        const game = ($("custom-game-input")?.value || "").trim();
        const processing = isShown($("progress-container"));
        const done = isShown($("results-container"));
        const voices = pendingVoices();

        const state = {
            1: game || done || processing ? "done" : "todo",
            2: done ? "done" : (processing ? "running" : "todo"),
            3: done ? (voices === 0 ? "done" : "todo") : "locked",
            4: done ? "todo" : "locked",
        };
        let current = [1, 2, 3, 4].find(n => state[n] === "todo" || state[n] === "running") || 4;
        return { state, current, voices, done };
    }

    function renderSteps() {
        const nav = $("flow-steps");
        if (!nav) return;
        const { state, current, voices } = computeSteps();
        nav.querySelectorAll(".flow-step").forEach(btn => {
            const n = Number(btn.dataset.step);
            btn.classList.remove("is-done", "is-current", "is-locked", "is-running");
            if (state[n] === "done") btn.classList.add("is-done");
            if (state[n] === "locked") btn.classList.add("is-locked");
            if (state[n] === "running") btn.classList.add("is-running");
            if (n === current) btn.classList.add("is-current");
            btn.setAttribute("aria-current", n === current ? "step" : "false");
            btn.disabled = state[n] === "locked";
        });
        const count = $("tab-count-vozes");
        if (count) count.textContent = voices > 0 ? String(voices) : "";
    }

    function setupSteps() {
        const nav = $("flow-steps");
        if (!nav) return;
        nav.querySelectorAll(".flow-step").forEach(btn => {
            btn.addEventListener("click", () => {
                if (btn.dataset.tab) {
                    selectTab(btn.dataset.tab);
                    scrollIntoViewRespectingMotion(document.querySelector(".tabs"), { block: "start" });
                } else if (btn.dataset.target) {
                    scrollIntoViewRespectingMotion($(btn.dataset.target), { block: "start" });
                    if (btn.dataset.step === "1") $("custom-game-input")?.focus();
                }
            });
        });

        let timer = null;
        const schedule = () => { clearTimeout(timer); timer = setTimeout(renderSteps, 120); };
        const ws = $("video-workspace");
        if (ws) {
            new MutationObserver(schedule).observe(ws, {
                subtree: true, childList: true, attributes: true, attributeFilter: ["style", "class"]
            });
        }
        $("custom-game-input")?.addEventListener("input", schedule);
        renderSteps();
    }

    // Ao trocar de vídeo, volta para a primeira aba
    function setupVideoChangeReset() {
        const list = $("video-list");
        list?.addEventListener("click", (e) => {
            if (e.target.closest(".video-item")) selectTab("tab-titulo");
        });
    }

    // ------------------------------------------------------------------
    // Explicações ("?")
    // ------------------------------------------------------------------
    function setupHelp() {
        const supportsPop = Object.hasOwn(HTMLElement.prototype, "popover");
        const probe = document.createElement("div");
        probe.setAttribute("popover", "hint");
        const supportsHint = supportsPop && probe.popover === "hint";
        const supportsAnchor = typeof CSS !== "undefined" && typeof CSS.supports === "function" && CSS.supports("position-area: block-end");

        const buttons = Array.from(document.querySelectorAll(".help[popovertarget]"));
        buttons.forEach((btn) => {
            if (!btn.hasAttribute("aria-expanded")) btn.setAttribute("aria-expanded", "false");
            const targetId = btn.getAttribute("popovertarget");
            const pop = targetId ? $(targetId) : null;
            if (!pop) return;
            if (!supportsHint && supportsPop && pop.getAttribute("popover") === "hint") {
                pop.setAttribute("popover", "auto");
            }
        });

        function positionHelpFallback(pop, trigger) {
            const r = trigger.getBoundingClientRect();
            const w = Math.min(340, window.innerWidth - 24);
            pop.style.inset = "auto";
            pop.style.margin = "0";
            pop.style.width = `${w}px`;
            pop.style.left = `${Math.max(12, Math.min(r.left - 12, window.innerWidth - w - 12))}px`;
            const estHeight = pop.offsetHeight || 120;
            const spaceBelow = window.innerHeight - r.bottom - 16;
            const top = spaceBelow >= estHeight || r.top < estHeight + 16
                ? Math.min(r.bottom + 8, Math.max(12, window.innerHeight - estHeight - 12))
                : Math.max(12, r.top - estHeight - 8);
            pop.style.top = `${top}px`;
        }

        if (supportsPop) {
            const escId = (id) => (typeof CSS !== "undefined" && typeof CSS.escape === "function" ? CSS.escape(id) : id);
            buttons.forEach((trigger) => {
                const clearEsc = () => { delete trigger.dataset.escDismissed; };
                trigger.addEventListener("pointerdown", clearEsc);
                trigger.addEventListener("mouseleave", clearEsc);
                trigger.addEventListener("blur", clearEsc);
                trigger.addEventListener("keydown", (e) => {
                    if (e.key === "Enter" || e.key === " ") clearEsc();
                });
            });

            document.addEventListener("beforetoggle", (e) => {
                const pop = e.target;
                if (!pop || !pop.classList || !pop.classList.contains("help-popover")) return;
                if (!supportsHint && pop.getAttribute("popover") === "hint") {
                    pop.setAttribute("popover", "auto");
                }
                if (e.newState !== "open") return;
                const trigger = pop.id ? document.querySelector(`[popovertarget="${escId(pop.id)}"]`) : null;
                if (trigger && trigger.dataset.escDismissed === "1") {
                    e.preventDefault();
                    return;
                }
                if (supportsAnchor || !trigger) return;
                positionHelpFallback(pop, trigger);
            }, true);

            document.addEventListener("toggle", (e) => {
                const pop = e.target;
                if (!pop || !pop.classList || !pop.classList.contains("help-popover") || !pop.id) return;
                const open = e.newState === "open";
                const safeId = escId(pop.id);
                document.querySelectorAll(`[popovertarget="${safeId}"], [interestfor="${safeId}"]`).forEach((trigger) => {
                    trigger.setAttribute("aria-expanded", open ? "true" : "false");
                });
            }, true);

            document.addEventListener("keydown", (e) => {
                if (e.key !== "Escape") return;
                const openPops = document.querySelectorAll(".help-popover:popover-open");
                if (!openPops.length) return;
                e.preventDefault();
                openPops.forEach((pop) => {
                    if (pop.id) {
                        const safeId = escId(pop.id);
                        document.querySelectorAll(`[popovertarget="${safeId}"], [interestfor="${safeId}"]`).forEach((trigger) => {
                            trigger.dataset.escDismissed = "1";
                        });
                    }
                    try { pop.hidePopover(); } catch (_) {}
                });
            }, true);
            return;
        }

        // Fallback mínimo caso o navegador não suporte Popover API
        let openPair = null;
        function closeFallback() {
            if (!openPair) return;
            openPair.pop.hidden = true;
            openPair.btn.setAttribute("aria-expanded", "false");
            openPair = null;
        }
        document.querySelectorAll(".help-popover").forEach(p => { p.hidden = true; });
        document.addEventListener("click", (e) => {
            const btn = e.target.closest(".help[popovertarget]");
            if (!btn) {
                if (openPair && !openPair.pop.contains(e.target)) closeFallback();
                return;
            }
            e.preventDefault();
            const pop = $(btn.getAttribute("popovertarget"));
            if (!pop) return;
            if (openPair && openPair.btn === btn) { closeFallback(); return; }
            closeFallback();
            pop.hidden = false;
            positionHelpFallback(pop, btn);
            btn.setAttribute("aria-expanded", "true");
            openPair = { btn, pop };
        });
        document.addEventListener("keydown", (e) => {
            if (e.key === "Escape" && openPair) {
                e.preventDefault();
                closeFallback();
            }
        });
    }

    window.BanidoGuide = { loadSetupCheck };

    document.addEventListener("DOMContentLoaded", () => {
        setupTabs();
        setupSteps();
        setupVideoChangeReset();
        setupHelp();
        loadSetupCheck();
        $("btn-setup-recheck")?.addEventListener("click", loadSetupCheck);
    });
})();
