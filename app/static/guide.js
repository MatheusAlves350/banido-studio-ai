// Guia para iniciantes: diagnóstico de primeiros passos, etapas do vídeo, abas e explicações ("?").
// Não altera a lógica do app.js: só observa o estado da página e organiza a navegação.
(function () {
    "use strict";

    const $ = (id) => document.getElementById(id);

    // ------------------------------------------------------------------
    // Primeiros passos
    // ------------------------------------------------------------------
    function setSetupCheckVisible(visible) {
        const section = $("setup-check") || document.querySelector(".setup-check");
        if (section) section.hidden = !visible;
    }

    async function loadSetupCheck() {
        const inlineCard = $("setup-inline-card");
        if (inlineCard && !inlineCard.hidden) return;
        const list = $("setup-items");
        const summary = $("setup-summary");
        const btn = $("btn-setup-recheck");
        if (!list) return;
        setSetupCheckVisible(true);
        if (btn) { btn.disabled = true; btn.textContent = "Verificando..."; }
        try {
            const data = await apiJson("/api/setup/check", { cache: "no-store" });
            renderSetup(data);
        } catch (e) {
            summary.textContent = "Não foi possível verificar agora: " + formatApiError(e, "O servidor está aberto?");
        } finally {
            if (btn) { btn.disabled = false; btn.textContent = "Verificar de novo"; }
        }
    }

    function buildSetupAction(item) {
        if (item.status === "ok" || !item.action) return null;
        const defaultLabels = {
            "open-settings": "Abrir configurações",
            "open-env-settings": "Abrir Pastas e Transcrição",
            "open-setup-folder": "Escolher pasta",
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
        if (item.action === "open-setup-folder") {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn-secondary btn-sm setup-action";
            btn.dataset.action = item.action;
            btn.textContent = label;
            btn.addEventListener("click", () => {
                if (typeof window.BanidoSetup?.open === "function") {
                    window.BanidoSetup.open();
                } else if (typeof window.BanidoSettings?.open === "function") {
                    window.BanidoSettings.open("env");
                } else {
                    $("btn-open-settings")?.click();
                }
            });
            return btn;
        }
        if (item.action === "open-settings" || item.action === "open-env-settings") {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn-secondary btn-sm setup-action";
            btn.dataset.action = item.action;
            btn.textContent = label;
            btn.addEventListener("click", () => {
                const targetTab = item.action === "open-env-settings" ? "env" : "general";
                if (typeof window.BanidoSettings?.open === "function") {
                    window.BanidoSettings.open(targetTab);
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
        const sorted = items.toSorted((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9));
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

        const nodes = sorted.map((i) => {
            const status = i.status === "ok" || i.status === "warn" || i.status === "error" ? i.status : "warn";
            const li = document.createElement("li");
            li.className = `setup-item is-${status}`;

            const body = document.createElement("div");
            body.className = "setup-body";

            const indicator = createStatusIndicator(status, { className: "setup-status" });
            if (indicator) body.appendChild(indicator);

            const titleEl = document.createElement("div");
            titleEl.className = "setup-title";
            titleEl.textContent = i.title || "";
            body.appendChild(titleEl);

            if (i.detail) {
                const detailEl = document.createElement("div");
                detailEl.className = "setup-detail";
                detailEl.textContent = i.detail;
                body.appendChild(detailEl);
            }

            if (status !== "ok" && i.fix) {
                const fixEl = document.createElement("div");
                fixEl.className = "setup-fix";
                fixEl.textContent = i.fix;
                body.appendChild(fixEl);
            }

            const actionEl = buildSetupAction(i);
            let techEl = null;
            if (status !== "ok" && i.technical) {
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
            return li;
        });

        list.replaceChildren(...nodes);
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

        window.selectResultTab = selectTab;
        selectTab("tab-titulo");
    }

    // ------------------------------------------------------------------
    // Etapas (1 jogo, 2 processar, 3 vozes, 4 publicar)
    // ------------------------------------------------------------------
    function isShown(el) {
        return !!el && !el.hidden && el.style.display !== "none";
    }

    function pendingVoices() {
        const grid = $("speakers-grid");
        if (!grid) return 0;
        return grid.querySelectorAll(".speaker-suggestion").length;
    }

    function computeSteps() {
        const workspaceVisible = isShown($("video-workspace"));
        const game = ($("custom-game-input")?.value || "").trim();
        const processing = workspaceVisible && isShown($("progress-container"));
        const done = workspaceVisible && isShown($("results-container"));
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

    function syncClass(el, cls, expected) {
        const shouldHave = Boolean(expected);
        if (el.classList.contains(cls) !== shouldHave) {
            el.classList.toggle(cls, shouldHave);
        }
    }

    function renderSteps() {
        const nav = $("flow-steps");
        if (!nav) return;
        const { state, current, voices } = computeSteps();
        nav.querySelectorAll(".flow-step").forEach(btn => {
            const n = Number(btn.dataset.step);
            syncClass(btn, "is-done", state[n] === "done");
            syncClass(btn, "is-locked", state[n] === "locked");
            syncClass(btn, "is-running", state[n] === "running");
            syncClass(btn, "is-current", n === current);

            const nextAria = n === current ? "step" : "false";
            if (btn.getAttribute("aria-current") !== nextAria) {
                btn.setAttribute("aria-current", nextAria);
            }

            const nextDisabled = state[n] === "locked";
            if (btn.disabled !== nextDisabled) {
                btn.disabled = nextDisabled;
            }
        });
        const count = $("tab-count-vozes");
        if (count) {
            const nextCount = voices > 0 ? String(voices) : "";
            if (count.textContent !== nextCount) {
                count.textContent = nextCount;
            }
        }
    }

    function selectNextActionableTab() {
        const { current, done } = computeSteps();
        if (!done) return null;
        const targetTab = current === 3 ? "tab-vozes" : "tab-publicar";
        renderSteps();
        selectTab(targetTab);
        return targetTab;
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
                    if (btn.dataset.target === "step-setup" && typeof setSetupExpanded === "function") {
                        setSetupExpanded(true);
                    }
                    scrollIntoViewRespectingMotion($(btn.dataset.target), { block: "start" });
                    if (btn.dataset.step === "1") $("custom-game-input")?.focus();
                }
            });
        });

        let timer = null;
        const schedule = () => { clearTimeout(timer); timer = setTimeout(renderSteps, 120); };
        const isInsideFlowSteps = (node) => !!node && (node === nav || (typeof nav.contains === "function" && nav.contains(node)));
        const onMutations = (records) => {
            if (!Array.isArray(records) || !records.some((r) => !isInsideFlowSteps(r.target))) return;
            schedule();
        };

        const observer = new MutationObserver(onMutations);
        const styleObsConfig = { attributes: true, attributeFilter: ["style"] };
        [$("video-workspace"), $("progress-container"), $("results-container")].forEach((el) => {
            if (el) observer.observe(el, styleObsConfig);
        });

        const speakersGrid = $("speakers-grid");
        if (speakersGrid) {
            observer.observe(speakersGrid, { childList: true });
        }

        const quickGamesChips = $("quick-games-chips");
        if (quickGamesChips) {
            observer.observe(quickGamesChips, {
                childList: true,
                subtree: true,
                attributes: true,
                attributeFilter: ["class"],
            });
        }

        $("custom-game-input")?.addEventListener("input", schedule);
        renderSteps();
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
                    try { pop.hidePopover(); } catch (_) { /* popover já fechado */ }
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

    window.BanidoGuide = { loadSetupCheck, setSetupCheckVisible, selectNextActionableTab };

    document.addEventListener("DOMContentLoaded", () => {
        setupTabs();
        setupSteps();
        setupHelp();
        $("btn-setup-recheck")?.addEventListener("click", loadSetupCheck);
    });
})();
