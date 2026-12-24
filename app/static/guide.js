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
            const res = await fetch("/api/setup/check", { cache: "no-store" });
            const data = await res.json();
            if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
            renderSetup(data);
        } catch (e) {
            summary.textContent = "Não foi possível verificar agora. O servidor está aberto?";
        } finally {
            if (btn) { btn.disabled = false; btn.textContent = "Verificar de novo"; }
        }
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

            if (status !== "ok" && i.action === "open-settings") {
                const actionBtn = document.createElement("button");
                actionBtn.type = "button";
                actionBtn.className = "btn-secondary btn-sm setup-action";
                actionBtn.dataset.action = "open-settings";
                actionBtn.textContent = "Abrir configurações";
                actionBtn.addEventListener("click", () => $("btn-open-settings")?.click());
                body.appendChild(actionBtn);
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

    window.BanidoGuide = { loadSetupCheck, setSetupCheckVisible };

    document.addEventListener("DOMContentLoaded", () => {
        setupTabs();
        setupSteps();
        setupVideoChangeReset();
        setupHelp();
        $("btn-setup-recheck")?.addEventListener("click", loadSetupCheck);
    });
})();
