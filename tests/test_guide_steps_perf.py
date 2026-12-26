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
