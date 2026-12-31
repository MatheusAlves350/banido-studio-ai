"""Testes de regressão em Node para o observador de etapas e idempotência de renderSteps (guide.js).

Valida:
- restrição de alvos e filtros do MutationObserver em setupSteps (sem subtree em #video-workspace)
- proteção defensiva ignorando mutações cujo alvo pertença a #flow-steps
- idempotência de renderSteps (zero escritas em classList, aria-current, disabled e #tab-count-vozes quando o estado não muda)
- zero leituras de offsetParent durante o cálculo das etapas
- ausência de novo agendamento ocioso após renderSteps
- transições corretas das etapas 1 a 4 e navegação por clique nos botões .flow-step
"""

import json
import subprocess
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _run_node(script: str) -> dict:
    res = subprocess.run(
        ["node"],
        input=script,
        encoding="utf-8",
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Node falhou ({res.returncode}):\n{res.stderr}"
    lines = [line for line in res.stdout.splitlines() if line.strip()]
    return json.loads(lines[-1])


_GUIDE_HARNESS_JS = r"""
function createGuideHarness() {
    const stats = {
        offsetParentReads: 0,
        classListAddCalls: 0,
        classListRemoveCalls: 0,
        classListToggleCalls: 0,
        setAttributeCalls: 0,
        disabledWrites: 0,
        countTextWrites: 0,
        scheduledTimers: 0,
        observerCalls: [],
        scrollCalls: [],
        focusCalls: [],
    };

    const observers = [];

    class FakeMutationObserver {
        constructor(callback) {
            this.callback = callback;
            this.observations = [];
            observers.push(this);
        }
        observe(target, options) {
            this.observations.push({ target, options: { ...options } });
            stats.observerCalls.push({
                targetId: target && target.id ? target.id : null,
                options: { ...options },
            });
        }
        disconnect() {
            this.observations = [];
        }
    }

    function notifyMutation(target, type, attributeName) {
        const record = { target, type, attributeName: attributeName || null };
        for (const obs of observers) {
            for (const item of obs.observations) {
                const sameTarget = item.target === target;
                const insideSubtree = Boolean(item.options.subtree) && item.target.contains(target);
                if (!sameTarget && !insideSubtree) continue;
                if (type === "attributes") {
                    if (!item.options.attributes) continue;
                    const filter = item.options.attributeFilter;
                    if (Array.isArray(filter) && !filter.includes(attributeName)) continue;
                    obs.callback([record], obs);
                    break;
                }
                if (type === "childList" && item.options.childList) {
                    obs.callback([record], obs);
                    break;
                }
            }
        }
    }

    class FakeNode {
        constructor(tagName, id = "") {
            this.tagName = tagName.toUpperCase();
            this.id = id;
            this._classes = new Set();
            this.dataset = {};
            this.attributes = {};
            this.children = [];
            this.parentNode = null;
            this.hidden = false;
            this._disabled = false;
            this._textContent = "";
            this.value = "";
            this._listeners = {};
            const self = this;

            this.style = new Proxy({}, {
                set(obj, prop, val) {
                    obj[prop] = val;
                    notifyMutation(self, "attributes", "style");
                    return true;
                },
            });

            this.classList = {
                contains(cls) {
                    return self._classes.has(cls);
                },
                add(...clsList) {
                    stats.classListAddCalls += 1;
                    for (const c of clsList) self._classes.add(c);
                    notifyMutation(self, "attributes", "class");
                },
                remove(...clsList) {
                    stats.classListRemoveCalls += 1;
                    for (const c of clsList) self._classes.delete(c);
                    notifyMutation(self, "attributes", "class");
                },
                toggle(cls, force) {
                    stats.classListToggleCalls += 1;
                    const shouldAdd = force === undefined ? !self._classes.has(cls) : Boolean(force);
                    if (shouldAdd) self._classes.add(cls);
                    else self._classes.delete(cls);
                    notifyMutation(self, "attributes", "class");
                    return shouldAdd;
                },
            };
        }

        get offsetParent() {
            stats.offsetParentReads += 1;
            return this.style.display === "none" ? null : {};
        }

        get disabled() {
            return this._disabled;
        }
        set disabled(val) {
            stats.disabledWrites += 1;
            this._disabled = Boolean(val);
        }

        get textContent() {
            return this._textContent;
        }
        set textContent(val) {
            if (this.id === "tab-count-vozes") stats.countTextWrites += 1;
            this._textContent = String(val ?? "");
        }

        setAttribute(name, val) {
            stats.setAttributeCalls += 1;
            this.attributes[name] = String(val);
            notifyMutation(this, "attributes", name);
        }
        getAttribute(name) {
            return Object.prototype.hasOwnProperty.call(this.attributes, name) ? this.attributes[name] : null;
        }
        hasAttribute(name) {
            return Object.prototype.hasOwnProperty.call(this.attributes, name);
        }

        appendChild(child) {
            child.parentNode = this;
            this.children.push(child);
            notifyMutation(this, "childList");
            return child;
        }

        replaceChildren(...nodes) {
            for (const c of this.children) c.parentNode = null;
            this.children = [];
            for (const n of nodes) {
                n.parentNode = this;
                this.children.push(n);
            }
            notifyMutation(this, "childList");
        }

        contains(node) {
            let cur = node;
            while (cur) {
                if (cur === this) return true;
                cur = cur.parentNode;
            }
            return false;
        }

        matches(sel) {
            if (sel.startsWith(".")) return this._classes.has(sel.slice(1));
            return false;
        }

        querySelectorAll(sel) {
            const out = [];
            const visit = (node) => {
                for (const c of node.children) {
                    if (c.matches(sel)) out.push(c);
                    visit(c);
                }
            };
            visit(this);
            return out;
        }

        addEventListener(type, fn) {
            if (!this._listeners[type]) this._listeners[type] = [];
            this._listeners[type].push(fn);
        }

        dispatchEvent(ev) {
            const fns = this._listeners[ev.type] || [];
            for (const fn of fns) fn(ev);
        }

        focus() {
            stats.focusCalls.push(this.id);
        }

        scrollIntoView() {}
    }

    const byId = new Map();
    const reg = (tag, id, cls = []) => {
        const el = new FakeNode(tag, id);
        for (const c of cls) el._classes.add(c);
        if (id) byId.set(id, el);
        return el;
    };

    const ws = reg("div", "video-workspace", ["video-workspace"]);
    ws.style.display = "none";

    const nav = reg("nav", "flow-steps", ["flow-steps"]);
    const stepConfigs = [
        { step: "1", target: "step-setup" },
        { step: "2", target: "step-setup" },
        { step: "3", tab: "tab-vozes" },
        { step: "4", tab: "tab-publicar" },
    ];
    const stepButtons = stepConfigs.map((cfg) => {
        const b = reg("button", "", ["flow-step"]);
        b.dataset.step = cfg.step;
        if (cfg.target) b.dataset.target = cfg.target;
        if (cfg.tab) b.dataset.tab = cfg.tab;
        nav.appendChild(b);
        return b;
    });
    ws.appendChild(nav);

    const stepSetup = reg("section", "step-setup");
    const quickGamesChips = reg("div", "quick-games-chips");
    const gameInput = reg("input", "custom-game-input");
    stepSetup.appendChild(quickGamesChips);
    stepSetup.appendChild(gameInput);
    ws.appendChild(stepSetup);

    const progress = reg("div", "progress-container");
    progress.style.display = "none";
    ws.appendChild(progress);

    const results = reg("div", "results-container");
    results.style.display = "none";
    const tabsEl = reg("div", "tabs-wrap", ["tabs"]);
    const tabCountVozes = reg("span", "tab-count-vozes");
    tabsEl.appendChild(tabCountVozes);
    const speakersGrid = reg("div", "speakers-grid");
    results.appendChild(tabsEl);
    results.appendChild(speakersGrid);
    ws.appendChild(results);

    // Zera estatísticas geradas durante a montagem inicial do DOM fake
    stats.classListAddCalls = 0;
    stats.classListRemoveCalls = 0;
    stats.classListToggleCalls = 0;
    stats.setAttributeCalls = 0;
    stats.disabledWrites = 0;
    stats.countTextWrites = 0;
    stats.offsetParentReads = 0;

    let nextTimerId = 1;
    const pendingTimers = new Map();
    global.setTimeout = (fn, ms) => {
        stats.scheduledTimers += 1;
        const id = nextTimerId++;
        pendingTimers.set(id, { fn, ms });
        return id;
    };
    global.clearTimeout = (id) => {
        pendingTimers.delete(id);
    };

    function flushTimers() {
        let ran = 0;
        while (pendingTimers.size > 0) {
            const batch = Array.from(pendingTimers.entries());
            pendingTimers.clear();
            for (const [, item] of batch) {
                item.fn();
                ran += 1;
            }
            if (ran > 20) break;
        }
        return ran;
    }

    const docListeners = {};
    global.MutationObserver = FakeMutationObserver;
    global.HTMLElement = { prototype: {} };
    global.CustomEvent = function CustomEvent(type, init) {
        return { type, detail: init && init.detail };
    };
    global.window = {};
    global.fetch = async () => ({ ok: true, json: async () => ({ items: [], errors: 0 }) });
    global.scrollIntoViewRespectingMotion = (el, opts) => {
        stats.scrollCalls.push({ id: el && el.id ? el.id : null, opts });
    };
    global.document = {
        getElementById(id) {
            return byId.get(id) || null;
        },
        querySelector(sel) {
            if (sel === ".tabs") return tabsEl;
            return null;
        },
        querySelectorAll() {
            return [];
        },
        createElement(tag) {
            return new FakeNode(tag);
        },
        addEventListener(type, fn) {
            if (!docListeners[type]) docListeners[type] = [];
            docListeners[type].push(fn);
        },
    };

    function triggerDomReady() {
        for (const fn of docListeners.DOMContentLoaded || []) fn();
    }

    function resetCounters() {
        stats.offsetParentReads = 0;
        stats.classListAddCalls = 0;
        stats.classListRemoveCalls = 0;
        stats.classListToggleCalls = 0;
        stats.setAttributeCalls = 0;
        stats.disabledWrites = 0;
        stats.countTextWrites = 0;
        stats.scheduledTimers = 0;
    }

    function snapshotSteps() {
        return stepButtons.map((b) => ({
            step: b.dataset.step,
            classes: Array.from(b._classes).sort(),
            ariaCurrent: b.getAttribute("aria-current"),
            disabled: b.disabled,
        }));
    }

    return {
        FakeNode,
        stats,
        observers,
        pendingTimers,
        flushTimers,
        triggerDomReady,
        resetCounters,
        snapshotSteps,
        notifyMutation,
        els: {
            ws,
            nav,
            stepButtons,
            stepSetup,
            quickGamesChips,
            gameInput,
            progress,
            results,
            speakersGrid,
            tabCountVozes,
        },
    };
}
"""


def test_guide_steps_observer_isolation_idempotency_and_transitions():
    guide_js = (STATIC_DIR / "guide.js").read_text(encoding="utf-8")
    script = (
        _GUIDE_HARNESS_JS
        + "\nconst h = createGuideHarness();\n"
        + guide_js
        + r"""
        h.triggerDomReady();

        const initialObserverCalls = h.stats.observerCalls.slice();
        const initialPendingTimers = h.pendingTimers.size;
        const initialOffsetParentReads = h.stats.offsetParentReads;
        const initialSnapshot = h.snapshotSteps();

        // 1. Estado ocioso: nenhuma mutação em #flow-steps deve agendar novo ciclo
        h.resetCounters();
        const obs = h.observers[0];
        obs.callback([{ target: h.els.stepButtons[0], type: "attributes", attributeName: "class" }], obs);
        obs.callback([{ target: h.els.nav, type: "attributes", attributeName: "class" }], obs);
        const idleAfterFlowStepsMutation = {
            scheduledTimers: h.stats.scheduledTimers,
            pendingTimers: h.pendingTimers.size,
        };

        // 2. Mutações irrelevantes dentro de #video-workspace não devem disparar o observador
        const unrelated = new h.FakeNode("div", "unrelated-box");
        h.els.stepSetup.appendChild(unrelated);
        unrelated.style.display = "none";
        unrelated.classList.add("foo");
        const idleAfterUnrelatedMutation = {
            scheduledTimers: h.stats.scheduledTimers,
            pendingTimers: h.pendingTimers.size,
        };

        // 3. Reexecução de renderSteps sem mudança de estado deve ser 100% idempotente (0 escritas no DOM)
        h.resetCounters();
        h.els.ws.style.display = "none";
        const ranOnSameState = h.flushTimers();
        const sameStateWrites = {
            ran: ranOnSameState,
            offsetParentReads: h.stats.offsetParentReads,
            classListAddCalls: h.stats.classListAddCalls,
            classListRemoveCalls: h.stats.classListRemoveCalls,
            classListToggleCalls: h.stats.classListToggleCalls,
            setAttributeCalls: h.stats.setAttributeCalls,
            disabledWrites: h.stats.disabledWrites,
            countTextWrites: h.stats.countTextWrites,
            pendingTimers: h.pendingTimers.size,
        };

        // 4. Transição: workspace visível + digitar jogo -> etapa 1 is-done, etapa 2 is-current
        h.resetCounters();
        h.els.ws.style.display = "block";
        h.els.gameInput.value = "CS2";
        h.els.gameInput.dispatchEvent({ type: "input" });
        h.flushTimers();
        const afterGameInput = {
            steps: h.snapshotSteps(),
            offsetParentReads: h.stats.offsetParentReads,
            pendingTimers: h.pendingTimers.size,
        };

        // 5. Transição via chip rápido em #quick-games-chips
        h.els.gameInput.value = "";
        const chip = new h.FakeNode("button", "chip-1");
        h.els.quickGamesChips.appendChild(chip);
        h.flushTimers();
        const afterChipEmpty = h.snapshotSteps();
        h.els.gameInput.value = "Valorant";
        chip.classList.add("active");
        h.flushTimers();
        const afterChipActive = h.snapshotSteps();

        // 6. Transição: #progress-container visível -> etapa 2 is-running e is-current
        h.els.progress.style.display = "block";
        h.flushTimers();
        const afterProgress = h.snapshotSteps();

        // 7. Transição: #results-container visível + vozes pendentes em #speakers-grid
        h.els.progress.style.display = "none";
        h.els.results.style.display = "block";
        const card1 = new h.FakeNode("div");
        const sug1 = new h.FakeNode("span");
        sug1._classes.add("speaker-suggestion");
        card1.appendChild(sug1);
        const card2 = new h.FakeNode("div");
        const sug2 = new h.FakeNode("span");
        sug2._classes.add("speaker-suggestion");
        card2.appendChild(sug2);
        h.els.speakersGrid.replaceChildren(card1, card2);
        h.flushTimers();
        const afterResultsWithPendingVoices = {
            steps: h.snapshotSteps(),
            countText: h.els.tabCountVozes.textContent,
            pendingTimers: h.pendingTimers.size,
        };

        // 8. Reexecução ociosa com resultados visíveis (0 escritas no DOM e 0 offsetParent)
        h.resetCounters();
        h.els.results.style.display = "block";
        h.flushTimers();
        const idempotentResultsWrites = {
            offsetParentReads: h.stats.offsetParentReads,
            classListAddCalls: h.stats.classListAddCalls,
            classListRemoveCalls: h.stats.classListRemoveCalls,
            classListToggleCalls: h.stats.classListToggleCalls,
            setAttributeCalls: h.stats.setAttributeCalls,
            disabledWrites: h.stats.disabledWrites,
            countTextWrites: h.stats.countTextWrites,
            pendingTimers: h.pendingTimers.size,
        };

        // 9. Confirmar todas as vozes -> etapa 3 is-done, etapa 4 is-current, contador vazio
        h.els.speakersGrid.replaceChildren(new h.FakeNode("div"));
        h.flushTimers();
        const afterVoicesConfirmed = {
            steps: h.snapshotSteps(),
            countText: h.els.tabCountVozes.textContent,
        };

        // 10. Ocultar #video-workspace mesmo com #results-container block -> etapas 3 e 4 voltam a locked
        h.els.ws.style.display = "none";
        h.flushTimers();
        const afterWorkspaceHidden = h.snapshotSteps();

        // 11. Cliques de navegação nos botões .flow-step continuam funcionando
        h.els.stepButtons[0].dispatchEvent({ type: "click" });
        const navAfterClickStep1 = {
            scrollCalls: h.stats.scrollCalls.slice(),
            focusCalls: h.stats.focusCalls.slice(),
        };

        console.log(JSON.stringify({
            initialObserverCalls,
            initialPendingTimers,
            initialOffsetParentReads,
            initialSnapshot,
            idleAfterFlowStepsMutation,
            idleAfterUnrelatedMutation,
            sameStateWrites,
            afterGameInput,
            afterChipEmpty,
            afterChipActive,
            afterProgress,
            afterResultsWithPendingVoices,
            idempotentResultsWrites,
            afterVoicesConfirmed,
            afterWorkspaceHidden,
            navAfterClickStep1,
        }));
        """
    )
    out = _run_node(script)

    # Verifica configuração exata dos alvos observados
    assert out["initialObserverCalls"] == [
        {"targetId": "video-workspace", "options": {"attributes": True, "attributeFilter": ["style"]}},
        {"targetId": "progress-container", "options": {"attributes": True, "attributeFilter": ["style"]}},
        {"targetId": "results-container", "options": {"attributes": True, "attributeFilter": ["style"]}},
        {"targetId": "speakers-grid", "options": {"childList": True}},
        {
            "targetId": "quick-games-chips",
            "options": {
                "childList": True,
                "subtree": True,
                "attributes": True,
                "attributeFilter": ["class"],
            },
        },
    ]
    assert out["initialPendingTimers"] == 0
    assert out["initialOffsetParentReads"] == 0

    # Estado inicial oculto: etapa 1 atual, etapas 3 e 4 bloqueadas
    assert out["initialSnapshot"] == [
        {"step": "1", "classes": ["flow-step", "is-current"], "ariaCurrent": "step", "disabled": False},
        {"step": "2", "classes": ["flow-step"], "ariaCurrent": "false", "disabled": False},
        {"step": "3", "classes": ["flow-step", "is-locked"], "ariaCurrent": "false", "disabled": True},
        {"step": "4", "classes": ["flow-step", "is-locked"], "ariaCurrent": "false", "disabled": True},
    ]

    # Proteção contra ciclos em #flow-steps e isolamento de mutações irrelevantes
    assert out["idleAfterFlowStepsMutation"] == {"scheduledTimers": 0, "pendingTimers": 0}
    assert out["idleAfterUnrelatedMutation"] == {"scheduledTimers": 0, "pendingTimers": 0}

    # Idempotência no estado oculto: zero escritas no DOM e zero leituras de offsetParent
    assert out["sameStateWrites"] == {
        "ran": 1,
        "offsetParentReads": 0,
        "classListAddCalls": 0,
        "classListRemoveCalls": 0,
        "classListToggleCalls": 0,
        "setAttributeCalls": 0,
        "disabledWrites": 0,
        "countTextWrites": 0,
        "pendingTimers": 0,
    }

    # Etapa 1 concluída ao digitar jogo
    assert out["afterGameInput"]["offsetParentReads"] == 0
    assert out["afterGameInput"]["pendingTimers"] == 0
    assert out["afterGameInput"]["steps"][0]["classes"] == ["flow-step", "is-done"]
    assert out["afterGameInput"]["steps"][1]["classes"] == ["flow-step", "is-current"]

    # Chips de jogo rápido atualizam etapa 1
    assert out["afterChipEmpty"][0]["classes"] == ["flow-step", "is-current"]
    assert out["afterChipActive"][0]["classes"] == ["flow-step", "is-done"]

    # #progress-container visível marca etapa 2 como is-running e is-current
    assert out["afterProgress"][0]["classes"] == ["flow-step", "is-done"]
    assert out["afterProgress"][1]["classes"] == ["flow-step", "is-current", "is-running"]
    assert out["afterProgress"][2]["disabled"] is True

    # #results-container visível + 2 vozes pendentes desbloqueia etapas 3 e 4 e exibe contador "2"
    assert out["afterResultsWithPendingVoices"]["countText"] == "2"
    assert out["afterResultsWithPendingVoices"]["pendingTimers"] == 0
    assert out["afterResultsWithPendingVoices"]["steps"] == [
        {"step": "1", "classes": ["flow-step", "is-done"], "ariaCurrent": "false", "disabled": False},
        {"step": "2", "classes": ["flow-step", "is-done"], "ariaCurrent": "false", "disabled": False},
        {"step": "3", "classes": ["flow-step", "is-current"], "ariaCurrent": "step", "disabled": False},
        {"step": "4", "classes": ["flow-step"], "ariaCurrent": "false", "disabled": False},
    ]

    # Idempotência no estado com resultados visíveis
    assert out["idempotentResultsWrites"] == {
        "offsetParentReads": 0,
        "classListAddCalls": 0,
        "classListRemoveCalls": 0,
        "classListToggleCalls": 0,
        "setAttributeCalls": 0,
        "disabledWrites": 0,
        "countTextWrites": 0,
        "pendingTimers": 0,
    }

    # Sem vozes pendentes -> etapa 3 is-done, etapa 4 is-current, contador vazio
    assert out["afterVoicesConfirmed"]["countText"] == ""
    assert out["afterVoicesConfirmed"]["steps"][2]["classes"] == ["flow-step", "is-done"]
    assert out["afterVoicesConfirmed"]["steps"][3]["classes"] == ["flow-step", "is-current"]

    # Workspace oculto bloqueia etapas 3 e 4 mesmo com results-container em block
    assert out["afterWorkspaceHidden"][2]["disabled"] is True
    assert out["afterWorkspaceHidden"][3]["disabled"] is True

    # Clique no passo 1 rola até step-setup e foca custom-game-input
    assert out["navAfterClickStep1"]["scrollCalls"] == [{"id": "step-setup", "opts": {"block": "start"}}]
    assert out["navAfterClickStep1"]["focusCalls"] == ["custom-game-input"]


def test_completed_video_opens_next_actionable_tab_and_preserves_manual_tab():
    guide_js = (STATIC_DIR / "guide.js").read_text(encoding="utf-8")
    pacote_js = (STATIC_DIR / "pacote.js").read_text(encoding="utf-8")
    videos_js = (STATIC_DIR / "js" / "videos.js").read_text(encoding="utf-8")

    script = (
        r"""
        const docListeners = {};
        const tabChangeEvents = [];
        const byId = new Map();

        class MiniNode {
            constructor(tag, id = "") {
                this.tagName = tag.toUpperCase();
                this.id = id;
                this.children = [];
                this.parentNode = null;
                this._classes = new Set();
                this.dataset = {};
                this.attributes = {};
                this.style = {};
                this.hidden = false;
                this.disabled = false;
                this.tabIndex = 0;
                this.value = "";
                this.textContent = "";
                this.innerText = "";
                this.innerHTML = "";
                this.src = "";
                this._listeners = {};
                const self = this;
                this.classList = {
                    contains(c) { return self._classes.has(c); },
                    add(...cs) { cs.forEach(c => self._classes.add(c)); },
                    remove(...cs) { cs.forEach(c => self._classes.delete(c)); },
                    toggle(c, force) {
                        const on = force === undefined ? !self._classes.has(c) : Boolean(force);
                        if (on) self._classes.add(c);
                        else self._classes.delete(c);
                        return on;
                    },
                };
            }
            setAttribute(k, v) { this.attributes[k] = String(v); }
            getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null; }
            hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); }
            removeAttribute(k) { delete this.attributes[k]; }
            appendChild(child) {
                child.parentNode = this;
                this.children.push(child);
                return child;
            }
            replaceChildren(...nodes) {
                this.children.forEach(c => { c.parentNode = null; });
                this.children = [];
                nodes.forEach(n => this.appendChild(n));
            }
            contains(node) {
                let cur = node;
                while (cur) {
                    if (cur === this) return true;
                    cur = cur.parentNode;
                }
                return false;
            }
            matches(sel) {
                if (sel.startsWith(".")) return this._classes.has(sel.slice(1));
                return false;
            }
            closest(sel) {
                let cur = this;
                while (cur) {
                    if (cur.matches(sel)) return cur;
                    cur = cur.parentNode;
                }
                return null;
            }
            querySelector(sel) {
                if (sel === "input") return new MiniNode("input");
                return this.querySelectorAll(sel)[0] || null;
            }
            querySelectorAll(sel) {
                const out = [];
                const visit = (node) => {
                    for (const c of node.children) {
                        if (c.matches(sel)) out.push(c);
                        visit(c);
                    }
                };
                visit(this);
                return out;
            }
            addEventListener(type, fn) {
                if (!this._listeners[type]) this._listeners[type] = [];
                this._listeners[type].push(fn);
            }
            dispatchEvent(ev) {
                if (!ev.target) ev.target = this;
                ev.currentTarget = this;
                for (const fn of this._listeners[ev.type] || []) fn(ev);
                if (ev.bubbles) {
                    if (this.parentNode) {
                        this.parentNode.dispatchEvent(ev);
                    } else {
                        for (const fn of docListeners[ev.type] || []) fn(ev);
                    }
                }
            }
            scrollIntoView() {}
            focus() {}
        }

        const reg = (tag, id, cls = []) => {
            const el = new MiniNode(tag, id);
            cls.forEach(c => el._classes.add(c));
            if (id) byId.set(id, el);
            return el;
        };

        // Elementos mínimos da página
        reg("div", "empty-state");
        const ws = reg("div", "video-workspace", ["video-workspace"]);
        ws.style.display = "none";

        const videoList = reg("div", "video-list");
        const videoItem = reg("div", "video-item-1", ["video-item"]);
        videoList.appendChild(videoItem);

        const nav = reg("nav", "flow-steps", ["flow-steps"]);
        const stepButtons = [
            { step: "1", target: "step-setup" },
            { step: "2", target: "step-setup" },
            { step: "3", tab: "tab-vozes" },
            { step: "4", tab: "tab-publicar" },
        ].map(cfg => {
            const b = reg("button", "", ["flow-step"]);
            b.dataset.step = cfg.step;
            if (cfg.target) b.dataset.target = cfg.target;
            if (cfg.tab) b.dataset.tab = cfg.tab;
            nav.appendChild(b);
            return b;
        });
        ws.appendChild(nav);

        reg("input", "custom-game-input");
        reg("div", "active-video-header");
        reg("div", "normalize-on-process-hint");
        reg("button", "btn-remove-audio-backup");
        reg("div", "progress-msg");
        reg("div", "progress-pct");
        reg("progress", "progress-bar");
        reg("div", "progress-meta");
        reg("button", "btn-resume-paused");
        const progress = reg("div", "progress-container");
        progress.style.display = "none";
        const errorContainer = reg("div", "error-container");
        errorContainer.style.display = "none";
        const results = reg("div", "results-container");
        results.style.display = "none";
        reg("button", "btn-start-process");
        reg("button", "btn-normalize-audio");
        reg("button", "btn-reanalyze-ai");
        reg("button", "btn-reset-process");
        reg("div", "console-card");
        reg("pre", "console-output");
        reg("span", "console-job-badge");
        reg("input", "chk-autoscroll");
        reg("button", "btn-summary-view-log");
        reg("div", "ai-warning-box");
        reg("div", "ai-warning-text");
        reg("div", "games-summary-card");
        reg("span", "detected-main-game");
        reg("span", "detected-other-games-wrap");
        reg("span", "detected-other-games-list");
        reg("img", "mosaic-img");
        reg("div", "title-options-list");
        reg("input", "custom-title-input");
        reg("textarea", "pack-desc");
        reg("textarea", "pack-tags");
        reg("textarea", "pack-chapters");
        reg("span", "pack-title-count");
        reg("span", "pack-desc-count");
        reg("span", "pack-tags-count");
        reg("span", "pack-chapters-count");
        reg("div", "pack-empty");

        const tabsWrap = reg("div", "tabs-wrap", ["tabs"]);
        const tabIds = [
            ["tab-btn-titulo", "tab-titulo"],
            ["tab-btn-vozes", "tab-vozes"],
            ["tab-btn-momentos", "tab-momentos"],
            ["tab-btn-publicar", "tab-publicar"],
            ["tab-btn-transcricao", "tab-transcricao"],
            ["tab-btn-avancado", "tab-avancado"],
        ];
        const tabButtons = [];
        const tabPanels = {};
        for (const [btnId, panelId] of tabIds) {
            const btn = reg("button", btnId, ["tab"]);
            btn.setAttribute("role", "tab");
            btn.setAttribute("aria-controls", panelId);
            btn.setAttribute("aria-selected", panelId === "tab-titulo" ? "true" : "false");
            if (panelId === "tab-vozes") {
                const countSpan = reg("span", "tab-count-vozes", ["tab-count"]);
                btn.appendChild(countSpan);
            }
            tabsWrap.appendChild(btn);
            tabButtons.push(btn);

            const panel = reg("div", panelId, ["tab-panel"]);
            panel.setAttribute("role", "tabpanel");
            panel.hidden = panelId === "tab-titulo" ? false : "until-found";
            results.appendChild(panel);
            tabPanels[panelId] = panel;
        }
        const speakersGrid = reg("div", "speakers-grid");
        tabPanels["tab-vozes"].appendChild(speakersGrid);
        results.appendChild(tabsWrap);
        ws.appendChild(progress);
        ws.appendChild(results);

        global.MutationObserver = class {
            observe() {}
            disconnect() {}
        };
        global.HTMLElement = { prototype: {} };
        global.CustomEvent = function CustomEvent(type, init = {}) {
            return { type, bubbles: Boolean(init.bubbles), detail: init.detail };
        };
        global.Event = function Event(type, init = {}) {
            return { type, bubbles: Boolean(init.bubbles) };
        };
        global.window = global;
        global.scrollIntoViewRespectingMotion = () => {};
        global.setTimeout = () => 1;
        global.clearTimeout = () => {};
        global.document = {
            hidden: false,
            getElementById(id) { return byId.get(id) || null; },
            querySelector(sel) {
                if (sel === ".tabs") return tabsWrap;
                return null;
            },
            querySelectorAll(sel) {
                if (sel === '.tabs [role="tab"]') return tabButtons;
                return [];
            },
            createElement(tag) { return new MiniNode(tag); },
            addEventListener(type, fn) {
                if (!docListeners[type]) docListeners[type] = [];
                docListeners[type].push(fn);
            },
        };

        // Globais esperados por videos.js e pacote.js
        global.allVideos = [];
        global.activeVideoId = null;
        global.pollInterval = null;
        global.lastRawLogText = "";
        global.activeKnownFriends = [];
        global.transcriptEdits = {};
        global.STATUS_LABELS = { completed: "Concluído", processing: "Processando", error: "Erro", unprocessed: "Novo" };
        global.escapeHtml = (s) => String(s ?? "");
        global.describeRecording = (f) => ({ title: f, when: "" });
        global.revokeAllPreviewUrls = () => {};
        global.syncActiveVideoListSelection = () => {};
        global.syncGameSelectorInput = (g) => { byId.get("custom-game-input").value = g || ""; };
        global.updateVideoListRowById = () => {};
        global.applyWorkspaceLayoutForStatus = () => {};
        global.reportLoadError = () => {};
        global.createRadioActionRow = () => ({ row: document.createElement("div"), radio: document.createElement("input"), actionsContainer: document.createElement("div") });
        global.setConsoleExpanded = () => {};
        global.formatConsoleJobBadge = () => "";
        global.formatDuration = () => "0s";
        global.pollServerStatus = () => {};
        global.loadGameHistory = () => {};
        global.refreshTokenEstimate = () => {};
        global.renderHighlights = () => {};
        global.renderChapters = () => {};
        global.renderTopics = () => {};
        global.showGlossarySuggestions = () => {};
        global.setupTranscriptExplorer = () => {};
        global.updateStatusBadge = (el, opts) => { el.textContent = opts.text || ""; };
        global.renderSpeakers = (videoId, data) => {
            const count = Number(data && data.pending_voice_count) || 0;
            const cards = [];
            for (let i = 0; i < count; i += 1) {
                const card = new MiniNode("div");
                const badge = new MiniNode("span");
                badge._classes.add("speaker-suggestion");
                card.appendChild(badge);
                cards.push(card);
            }
            speakersGrid.replaceChildren(...cards);
        };

        const videosById = {
            1: {
                id: 1,
                filename: "video_com_vozes.mkv",
                status: "completed",
                size_gb: 2.5,
                game_name: "Overwatch 2",
                data: {
                    pending_voice_count: 2,
                    title_options: ["Ranqueada caótica com a galera"],
                    youtube_description: "Descrição vídeo 1",
                    youtube_tags_csv: "overwatch,ranked",
                    chapters: [{ timestamp: "00:00:00", title: "Início" }],
                },
            },
            2: {
                id: 2,
                filename: "video_sem_vozes.mkv",
                status: "completed",
                size_gb: 1.8,
                game_name: "Valorant",
                data: {
                    pending_voice_count: 0,
                    title_options: ["Treino Ascent perfeito"],
                    youtube_description: "Descrição vídeo 2",
                    youtube_tags_csv: "valorant,ascent",
                    chapters: [
                        { timestamp: "00:00:00", title: "Aquecimento" },
                        { timestamp: "00:10:00", title: "Partida" },
                        { timestamp: "00:25:00", title: "Clutch final" },
                    ],
                },
            },
            3: {
                id: 3,
                filename: "video_processando_vozes.mkv",
                status: "processing",
                size_gb: 3.1,
                game_name: "CS2",
                data: {
                    pending_voice_count: 1,
                    title_options: ["Mirage no limite"],
                    youtube_description: "Descrição vídeo 3",
                    youtube_tags_csv: "cs2,mirage",
                    chapters: [],
                },
            },
            4: {
                id: 4,
                filename: "video_processando_pronto.mkv",
                status: "processing",
                size_gb: 2.0,
                game_name: "Podcast",
                data: {
                    pending_voice_count: 0,
                    title_options: ["Episódio 14"],
                    youtube_description: "Descrição vídeo 4",
                    youtube_tags_csv: "podcast,ep14",
                    chapters: [{ timestamp: "00:00:00", title: "Abertura" }],
                },
            },
        };

        global.apiJson = async (url) => {
            const logMatch = url.match(/^\/api\/logs\/video\/(\d+)/);
            if (logMatch) return { has_job: false };
            const vidMatch = url.match(/^\/api\/video\/(\d+)/);
            if (vidMatch) {
                const v = videosById[Number(vidMatch[1])];
                return JSON.parse(JSON.stringify(v));
            }
            throw new Error("Unexpected URL: " + url);
        };
        """
        + "\n"
        + guide_js
        + "\n"
        + pacote_js
        + "\n"
        + videos_js
        + r"""
        document.addEventListener("guide:tabchange", (e) => {
            tabChangeEvents.push(e.detail && e.detail.panelId);
        });

        for (const fn of docListeners.DOMContentLoaded || []) fn();

        function activeTabSnapshot() {
            const selected = tabButtons.find(b => b.getAttribute("aria-selected") === "true");
            const currentStep = stepButtons.find(b => b.classList.contains("is-current"));
            return {
                tabId: selected ? selected.getAttribute("aria-controls") : null,
                vozesAriaSelected: byId.get("tab-btn-vozes").getAttribute("aria-selected"),
                vozesHidden: byId.get("tab-vozes").hidden,
                publicarAriaSelected: byId.get("tab-btn-publicar").getAttribute("aria-selected"),
                publicarHidden: byId.get("tab-publicar").hidden,
                tituloHidden: byId.get("tab-titulo").hidden,
                countVozes: byId.get("tab-count-vozes").textContent,
                currentStep: currentStep ? currentStep.dataset.step : null,
                packDesc: byId.get("pack-desc").value,
                packTags: byId.get("pack-tags").value,
                packTitleCount: byId.get("pack-title-count").textContent,
            };
        }

        (async () => {
            // 1. Vídeo concluído com vozes pendentes -> abre tab-vozes
            tabChangeEvents.length = 0;
            await selectVideo(1);
            const afterVideoWithVoices = {
                snap: activeTabSnapshot(),
                events: tabChangeEvents.slice(),
            };

            // 2. Clicar em .video-item na barra lateral não força mais tab-titulo
            tabChangeEvents.length = 0;
            videoItem.dispatchEvent({ type: "click", bubbles: true });
            const afterSidebarClickOnly = {
                tabId: activeTabSnapshot().tabId,
                events: tabChangeEvents.slice(),
            };

            // 3. Trocar manualmente para Resumo e re-renderizar o mesmo vídeo (ex.: confirmar 1 voz) preserva Resumo
            byId.get("tab-btn-titulo").dispatchEvent({ type: "click" });
            videosById[1].data.pending_voice_count = 1;
            await fetchVideoDetails(1, true);
            const afterSameVideoRefresh = activeTabSnapshot();

            // 4. Trocar manualmente para Legenda e chamar selectVideo(1) no mesmo vídeo (ex.: applyRename) preserva Legenda
            byId.get("tab-btn-transcricao").dispatchEvent({ type: "click" });
            await selectVideo(1);
            const afterSameVideoReselect = activeTabSnapshot();

            // 5. Trocar para vídeo concluído sem vozes pendentes -> abre tab-publicar e sincroniza pacote.js
            tabChangeEvents.length = 0;
            await selectVideo(2);
            const afterVideoNoVoices = {
                snap: activeTabSnapshot(),
                events: tabChangeEvents.slice(),
            };

            // 6. Vídeo em processamento conclui na tela com 1 voz pendente -> muda para tab-vozes
            await selectVideo(3);
            byId.get("tab-btn-titulo").dispatchEvent({ type: "click" });
            videosById[3].status = "completed";
            tabChangeEvents.length = 0;
            await fetchVideoDetails(3, false);
            const afterProcessingDoneWithVoices = {
                snap: activeTabSnapshot(),
                events: tabChangeEvents.slice(),
            };

            // 7. Vídeo em processamento conclui na tela sem vozes pendentes -> muda para tab-publicar
            await selectVideo(4);
            videosById[4].status = "completed";
            tabChangeEvents.length = 0;
            await fetchVideoDetails(4, false);
            const afterProcessingDoneNoVoices = {
                snap: activeTabSnapshot(),
                events: tabChangeEvents.slice(),
            };

            console.log(JSON.stringify({
                afterVideoWithVoices,
                afterSidebarClickOnly,
                afterSameVideoRefresh,
                afterSameVideoReselect,
                afterVideoNoVoices,
                afterProcessingDoneWithVoices,
                afterProcessingDoneNoVoices,
            }));
        })().catch((err) => {
            console.error(err);
            process.exit(1);
        });
        """
    )

    out = _run_node(script)

    # 1. Vídeo concluído com 2 vozes pendentes abre Vozes diretamente
    v1 = out["afterVideoWithVoices"]
    assert v1["snap"]["tabId"] == "tab-vozes"
    assert v1["snap"]["vozesAriaSelected"] == "true"
    assert v1["snap"]["vozesHidden"] is False
    assert v1["snap"]["tituloHidden"] == "until-found"
    assert v1["snap"]["countVozes"] == "2"
    assert v1["snap"]["currentStep"] == "3"
    assert v1["events"] == ["tab-vozes"]

    # 2. Clique em .video-item não força mais tab-titulo
    assert out["afterSidebarClickOnly"]["tabId"] == "tab-vozes"
    assert out["afterSidebarClickOnly"]["events"] == []

    # 3. Re-renderização no mesmo vídeo preserva aba escolhida manualmente (Resumo)
    assert out["afterSameVideoRefresh"]["tabId"] == "tab-titulo"
    assert out["afterSameVideoRefresh"]["tituloHidden"] is False

    # 4. Re-selecionar o mesmo vídeo (ex.: após renomear) preserva aba escolhida manualmente (Legenda)
    assert out["afterSameVideoReselect"]["tabId"] == "tab-transcricao"

    # 5. Vídeo concluído sem vozes pendentes abre Publicar e sincroniza o pacote via guide:tabchange
    v2 = out["afterVideoNoVoices"]
    assert v2["snap"]["tabId"] == "tab-publicar"
    assert v2["snap"]["publicarAriaSelected"] == "true"
    assert v2["snap"]["publicarHidden"] is False
    assert v2["snap"]["countVozes"] == ""
    assert v2["snap"]["currentStep"] == "4"
    assert v2["snap"]["packDesc"] == "Descrição vídeo 2"
    assert v2["snap"]["packTags"] == "valorant,ascent"
    assert v2["snap"]["packTitleCount"] == "22 / 100"
    assert v2["events"] == ["tab-publicar"]

    # 6. Transição processing -> completed com vozes pendentes abre Vozes
    v3 = out["afterProcessingDoneWithVoices"]
    assert v3["snap"]["tabId"] == "tab-vozes"
    assert v3["snap"]["countVozes"] == "1"
    assert v3["snap"]["currentStep"] == "3"
    assert v3["events"] == ["tab-vozes"]

    # 7. Transição processing -> completed sem vozes pendentes abre Publicar
    v4 = out["afterProcessingDoneNoVoices"]
    assert v4["snap"]["tabId"] == "tab-publicar"
    assert v4["snap"]["currentStep"] == "4"
    assert v4["snap"]["packDesc"] == "Descrição vídeo 4"
    assert v4["events"] == ["tab-publicar"]
