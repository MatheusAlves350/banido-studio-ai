"""Testes de regressão em Node e benchmark da barra lateral (500 gravações).

Valida:
- cache limitado e reutilização de Intl.DateTimeFormat em describeRecording (utils.js)
- agrupamento em DocumentFragment, delegação de clique e fallbacks em renderVideoList (videos.js)
- atualizações no local em selectVideo, fetchVideoDetails e polling em lote sem replaceChildren
- debounce de 150ms no campo #video-search (events.js)
- benchmark comparativo antes vs. depois com 500 gravações
"""

import json
import subprocess
from pathlib import Path

import pytest

JS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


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


# Harness leve de DOM em Node para exercitar videos.js sem dependências externas.
_MINI_DOM_JS = r"""
function createClassList(el) {
    return {
        _set() {
            return new Set(String(el._className || "").split(/\s+/).filter(Boolean));
        },
        _save(s) {
            el._className = Array.from(s).join(" ");
        },
        contains(cls) {
            return this._set().has(cls);
        },
        add(cls) {
            const s = this._set();
            s.add(cls);
            this._save(s);
        },
        remove(cls) {
            const s = this._set();
            s.delete(cls);
            this._save(s);
        },
        toggle(cls, force) {
            const s = this._set();
            const shouldAdd = force === undefined ? !s.has(cls) : Boolean(force);
            if (shouldAdd) s.add(cls);
            else s.delete(cls);
            this._save(s);
            return shouldAdd;
        },
    };
}

function unescapeHtmlEntities(str) {
    return String(str || "")
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/&lt;/g, "<")
        .replace(/&gt;/g, ">")
        .replace(/&amp;/g, "&");
}

function createMiniDom() {
    const stats = {
        createElementCalls: 0,
        createFragmentCalls: 0,
        replaceChildrenCalls: 0,
        replaceChildrenWithFragment: 0,
        listAppendChildCalls: 0,
        itemInnerHtmlWrites: 0,
        listClickListenerAdds: 0,
        itemClickListenerAdds: 0,
    };

    class MiniNode {
        constructor(tagName) {
            this.tagName = tagName.toUpperCase();
            this._className = "";
            this.classList = createClassList(this);
            this.dataset = {};
            this.attributes = {};
            this.style = {};
            this.children = [];
            this.parentNode = null;
            this.title = "";
            this.type = "";
            this.value = "";
            this.scrollTop = 0;
            this._textContent = "";
            this._innerHTML = "";
            this._listeners = {};
        }

        get className() {
            return this._className;
        }
        set className(val) {
            this._className = String(val || "");
        }

        get textContent() {
            return this._textContent;
        }
        set textContent(val) {
            this._textContent = String(val ?? "");
        }

        get innerText() {
            return this._textContent;
        }
        set innerText(val) {
            this._textContent = String(val ?? "");
        }

        get firstElementChild() {
            return this.children[0] || null;
        }

        get innerHTML() {
            return this._innerHTML;
        }
        set innerHTML(html) {
            this._innerHTML = String(html || "");
            if (this.classList.contains("video-item")) {
                stats.itemInnerHtmlWrites += 1;
                this._parseVideoItemHtml(this._innerHTML);
            } else if (this.id === "video-list" && this._innerHTML.includes("video-list-empty")) {
                const empty = new MiniNode("div");
                empty.className = "video-list-empty";
                empty.textContent = this._innerHTML;
                empty.parentNode = this;
                this.children = [empty];
            }
        }

        _parseVideoItemHtml(html) {
            this.children = [];
            const titleMatch = html.match(/<span class="video-item-title" title="([^"]*)">([\s\S]*?)<\/span>/);
            const titleEl = new MiniNode("span");
            titleEl.className = "video-item-title";
            if (titleMatch) {
                titleEl.title = unescapeHtmlEntities(titleMatch[1]);
                titleEl.textContent = unescapeHtmlEntities(titleMatch[2]);
            }
            this.appendChild(titleEl);

            const metaEl = new MiniNode("span");
            metaEl.className = "video-item-meta";
            const whenMatch = html.match(/<span class="video-item-meta">\s*<span>([\s\S]*?)<\/span>/);
            const whenEl = new MiniNode("span");
            if (whenMatch) whenEl.textContent = unescapeHtmlEntities(whenMatch[1]);
            metaEl.appendChild(whenEl);

            const badgeMatch = html.match(/<span class="(status-badge [^"]*)">([\s\S]*?)<\/span>/);
            const badgeEl = new MiniNode("span");
            if (badgeMatch) {
                badgeEl.className = badgeMatch[1];
                badgeEl.textContent = unescapeHtmlEntities(badgeMatch[2]);
            }
            metaEl.appendChild(badgeEl);
            this.appendChild(metaEl);

            const subEl = new MiniNode("span");
            subEl.className = "video-item-sub";
            const sizeMatch = html.match(/<span class="video-item-sub"><span>([\s\S]*?)<\/span>/);
            const sizeEl = new MiniNode("span");
            if (sizeMatch) sizeEl.textContent = unescapeHtmlEntities(sizeMatch[1]);
            subEl.appendChild(sizeEl);

            const flagMatch = html.match(/<span class="meta-flag" title="([^"]*)">([\s\S]*?)<\/span>/);
            if (flagMatch) {
                const flagEl = new MiniNode("span");
                flagEl.className = "meta-flag";
                flagEl.title = unescapeHtmlEntities(flagMatch[1]);
                flagEl.textContent = unescapeHtmlEntities(flagMatch[2]);
                subEl.appendChild(flagEl);
            }
            this.appendChild(subEl);
        }

        setAttribute(k, v) {
            this.attributes[k] = String(v);
        }
        getAttribute(k) {
            return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null;
        }
        hasAttribute(k) {
            return Object.prototype.hasOwnProperty.call(this.attributes, k);
        }
        removeAttribute(k) {
            delete this.attributes[k];
        }

        appendChild(child) {
            if (this.id === "video-list") {
                stats.listAppendChildCalls += 1;
            }
            if (child && child.isFragment) {
                const moved = child.children.slice();
                child.children = [];
                for (const c of moved) {
                    c.parentNode = this;
                    this.children.push(c);
                }
                return child;
            }
            if (child.parentNode && child.parentNode !== this) {
                const idx = child.parentNode.children.indexOf(child);
                if (idx >= 0) child.parentNode.children.splice(idx, 1);
            }
            child.parentNode = this;
            this.children.push(child);
            return child;
        }

        remove() {
            if (!this.parentNode) return;
            const idx = this.parentNode.children.indexOf(this);
            if (idx >= 0) this.parentNode.children.splice(idx, 1);
            this.parentNode = null;
        }

        replaceChildren(...nodes) {
            if (this.id === "video-list") {
                stats.replaceChildrenCalls += 1;
                if (nodes.length === 1 && nodes[0] && nodes[0].isFragment) {
                    stats.replaceChildrenWithFragment += 1;
                }
            }
            for (const c of this.children) c.parentNode = null;
            this.children = [];
            for (const n of nodes) {
                if (n && n.isFragment) {
                    const moved = n.children.slice();
                    n.children = [];
                    for (const c of moved) {
                        c.parentNode = this;
                        this.children.push(c);
                    }
                } else if (n) {
                    n.parentNode = this;
                    this.children.push(n);
                }
            }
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
            if (sel === ".video-item[data-video-id]") {
                return this.classList.contains("video-item") && this.dataset.videoId !== undefined;
            }
            if (sel.startsWith(".")) {
                return this.classList.contains(sel.slice(1));
            }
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
            for (const c of this.children) {
                if (c.matches(sel)) return c;
                const found = c.querySelector(sel);
                if (found) return found;
            }
            return null;
        }

        addEventListener(type, fn) {
            if (type === "click") {
                if (this.id === "video-list") stats.listClickListenerAdds += 1;
                if (this.classList.contains("video-item")) stats.itemClickListenerAdds += 1;
            }
            if (!this._listeners[type]) this._listeners[type] = [];
            this._listeners[type].push(fn);
        }

        dispatchEvent(ev) {
            let cur = this;
            const eventObj = { target: this, currentTarget: this, ...ev };
            while (cur) {
                eventObj.currentTarget = cur;
                const fns = cur._listeners[eventObj.type] || [];
                for (const fn of fns) fn(eventObj);
                cur = cur.parentNode;
            }
        }
    }

    const elementsById = new Map();
    function ensureEl(id, tag = "div") {
        if (!elementsById.has(id)) {
            const el = new MiniNode(tag);
            el.id = id;
            elementsById.set(id, el);
        }
        return elementsById.get(id);
    }

    const document = {
        getElementById(id) {
            return ensureEl(id);
        },
        createElement(tag) {
            stats.createElementCalls += 1;
            return new MiniNode(tag);
        },
        createDocumentFragment() {
            stats.createFragmentCalls += 1;
            const frag = new MiniNode("#fragment");
            frag.isFragment = true;
            return frag;
        },
        querySelectorAll() {
            return [];
        },
    };

    return { document, stats, ensureEl, MiniNode };
}
"""


def test_describe_recording_cache_and_bounds():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    script = (
        utils_js
        + r"""
        const sample1 = "2026-11-20 21-14-03 - Overwatch 2 - Título.mkv";
        const sample2 = "2026-09-13 18-13-46.mkv";
        const sample3 = "arquivo_sem_data.mkv";

        const expectedDate = new Date(2026, 10, 20, 21, 14);
        const expectedWeekday = expectedDate.toLocaleDateString("pt-BR", { weekday: "short" });

        let formatCalls = 0;
        const origFormat = _recordingWeekdayFormatter.format.bind(_recordingWeekdayFormatter);
        Object.defineProperty(_recordingWeekdayFormatter, "format", {
            configurable: true,
            value: (d) => {
                formatCalls += 1;
                return origFormat(d);
            },
        });

        const r1 = describeRecording(sample1);
        const r1Again = describeRecording(sample1);
        const r2 = describeRecording(sample2);
        const r3 = describeRecording(sample3);
        const r3Again = describeRecording(sample3);
        const callsAfterSamples = formatCalls;

        for (let i = 0; i < _DESCRIBE_RECORDING_CACHE_MAX + 50; i++) {
            describeRecording(`2026-01-01 10-00-00 - Video ${i}.mkv`);
        }

        console.log(JSON.stringify({
            r1,
            sameRef1: r1 === r1Again,
            r2,
            r3,
            sameRef3: r3 === r3Again,
            expectedWhen: `${expectedWeekday} 20/11/2026 às 21:14`,
            callsAfterSamples,
            cacheSize: _describeRecordingCache.size,
            cacheMax: _DESCRIBE_RECORDING_CACHE_MAX,
        }));
        """
    )
    out = _run_node(script)
    assert out["r1"]["title"] == "Overwatch 2 - Título"
    assert out["r1"]["when"] == out["expectedWhen"]
    assert out["sameRef1"] is True
    assert out["r2"]["title"] == "2026-09-13 18-13-46.mkv"
    assert out["r3"] == {"title": "arquivo_sem_data.mkv", "when": ""}
    assert out["sameRef3"] is True
    # Apenas sample1 e sample2 formatam data; repetição de sample1 usa cache e sample3 não tem data
    assert out["callsAfterSamples"] == 2
    assert out["cacheSize"] == out["cacheMax"]


def test_sidebar_document_fragment_delegation_and_fallbacks():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    script = (
        _MINI_DOM_JS
        + "\nconst { document, stats, ensureEl } = createMiniDom();\n"
        + "global.document = document;\n"
        + "let allVideos = [];\n"
        + "let activeVideoId = null;\n"
        + "let pollInterval = null;\n"
        + "let lastRawLogText = '';\n"
        + "let studioConfig = { obs_dir: './obs' };\n"
        + "function revokeAllPreviewUrls() {}\n"
        + utils_js
        + "\n"
        + videos_js
        + r"""
        const selectedCalls = [];
        selectVideo = async function(id) {
            selectedCalls.push({ id, type: typeof id });
        };

        allVideos = [
            { id: 101, filename: "2026-11-20 21-14-03 - CS2 - Ace.mkv", status: "unprocessed", size_gb: 2.1, audio_normalized: false },
            { id: "rec-2", filename: "2026-11-21 19-00-00 - Valorant - Clutch.mkv", status: "completed", size_gb: 1.5, audio_normalized: true },
        ];

        const list = ensureEl("video-list");
        list.scrollTop = 120;
        renderVideoList(allVideos);

        const initialStats = { ...stats };
        const initialIds = list.children.map(c => c.dataset.videoId);
        const preservedScroll = list.scrollTop;

        // Dispara clique em filho interno (título) de ID numérico e de ID string
        list.children[0].querySelector(".video-item-title").dispatchEvent({ type: "click" });
        list.children[1].querySelector(".video-item-title").dispatchEvent({ type: "click" });

        // Reordenação deve acionar fallback com DocumentFragment
        renderVideoList([allVideos[1], allVideos[0]]);
        const afterReorderReplace = stats.replaceChildrenCalls;
        const afterReorderIds = list.children.map(c => c.dataset.videoId);

        // Adição deve acionar fallback
        const v3 = { id: 303, filename: "2026-11-22 20-00-00 - LoL.mkv", status: "error", size_gb: 0.8, audio_normalized: false };
        allVideos.push(v3);
        renderVideoList(allVideos);
        const afterAddReplace = stats.replaceChildrenCalls;

        // Remoção/filtro deve acionar fallback
        renderVideoList([allVideos[0]]);
        const afterFilterReplace = stats.replaceChildrenCalls;

        // Transição preenchido -> vazio -> preenchido
        renderVideoList([]);
        const emptyClass = list.children[0] ? list.children[0].className : "";
        renderVideoList([allVideos[0]]);
        const afterRepopulateIds = list.children.map(c => c.dataset.videoId);

        console.log(JSON.stringify({
            initialStats,
            initialIds,
            preservedScroll,
            selectedCalls,
            afterReorderReplace,
            afterReorderIds,
            afterAddReplace,
            afterFilterReplace,
            emptyClass,
            afterRepopulateIds,
            finalListenerCount: stats.listClickListenerAdds,
            finalPerItemListeners: stats.itemClickListenerAdds,
        }));
        """
    )
    out = _run_node(script)
    assert out["initialStats"]["createFragmentCalls"] == 1
    assert out["initialStats"]["replaceChildrenCalls"] == 1
    assert out["initialStats"]["replaceChildrenWithFragment"] == 1
    assert out["initialStats"]["listAppendChildCalls"] == 0
    assert out["initialStats"]["listClickListenerAdds"] == 1
    assert out["initialStats"]["itemClickListenerAdds"] == 0
    assert out["initialIds"] == ["101", "rec-2"]
    assert out["preservedScroll"] == 120
    assert out["selectedCalls"] == [
        {"id": 101, "type": "number"},
        {"id": "rec-2", "type": "string"},
    ]
    assert out["afterReorderReplace"] == 2
    assert out["afterReorderIds"] == ["rec-2", "101"]
    assert out["afterAddReplace"] == 3
    assert out["afterFilterReplace"] == 4
    assert out["emptyClass"] == "video-list-empty"
    assert out["afterRepopulateIds"] == ["101"]
    assert out["finalListenerCount"] == 1
    assert out["finalPerItemListeners"] == 0


def test_sidebar_in_place_updates_for_selection_and_polling():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    script = (
        _MINI_DOM_JS
        + "\nconst { document, stats, ensureEl } = createMiniDom();\n"
        + "if (!document.querySelector) document.querySelector = () => null;\n"
        + "global.document = document;\n"
        + "global.window = global;\n"
        + "if (typeof global.fetch !== 'function') global.fetch = async () => ({ ok: true, json: async () => ({}) });\n"
        + "let allVideos = [];\n"
        + "let activeVideoId = null;\n"
        + "let pollInterval = null;\n"
        + "let lastRawLogText = '';\n"
        + "let studioConfig = { obs_dir: './obs' };\n"
        + "function revokeAllPreviewUrls() {}\n"
        + "function pollServerStatus() {}\n"
        + "function loadGameHistory() {}\n"
        + "function renderCompletedVideo() {}\n"
        + utils_js
        + "\n"
        + (JS_DIR / "api.js").read_text(encoding="utf-8")
        + "\n"
        + videos_js
        + r"""
        (async () => {
            allVideos = [
                { id: 1, filename: "2026-11-20 20-00-00 - Jogo A.mkv", status: "unprocessed", size_gb: 1.2, audio_normalized: false },
                { id: 2, filename: "2026-11-20 21-00-00 - Jogo B.mkv", status: "unprocessed", size_gb: 2.0, audio_normalized: false },
                { id: 3, filename: "2026-11-20 22-00-00 - Jogo C.mkv", status: "unprocessed", size_gb: 3.0, audio_normalized: false },
            ];
            const list = ensureEl("video-list");
            renderVideoList(allVideos);
            list.scrollTop = 88;

            const row0Ref = list.children[0];
            const row1Ref = list.children[1];
            const row2Ref = list.children[2];

            // Zera contadores após renderização inicial
            stats.replaceChildrenCalls = 0;
            stats.itemInnerHtmlWrites = 0;

            // Mock de fetch para selectVideo / fetchVideoDetails / fetchVideoLogs
            let detailPayload = {
                id: 2,
                filename: "2026-11-20 21-00-00 - Jogo B.mkv",
                status: "processing",
                progress_pct: 0.42,
                size_gb: 2.5,
                audio_normalized: true,
                progress_msg: "Transcrevendo...",
            };
            global.fetch = async (url) => {
                if (url.startsWith("/api/video/")) {
                    return { ok: true, json: async () => ({ ...detailPayload }) };
                }
                if (url.startsWith("/api/logs/video/")) {
                    return { ok: true, json: async () => ({ has_job: false }) };
                }
                return { ok: true, json: async () => ({}) };
            };

            // 1. selectVideo(1) seguido de selectVideo(2) sem replaceChildren
            await selectVideo(1);
            const row0ActiveAfterFirst = row0Ref.classList.contains("active");
            await selectVideo(2);
            if (pollInterval) {
                clearInterval(pollInterval);
                pollInterval = null;
            }

            const afterSelect = {
                replaceCalls: stats.replaceChildrenCalls,
                innerHtmlWrites: stats.itemInnerHtmlWrites,
                sameNodeRefs: list.children[0] === row0Ref && list.children[1] === row1Ref && list.children[2] === row2Ref,
                row0Active: row0Ref.classList.contains("active"),
                row0Aria: row0Ref.getAttribute("aria-current"),
                row1Active: row1Ref.classList.contains("active"),
                row1Aria: row1Ref.getAttribute("aria-current"),
                row1BadgeCls: row1Ref.querySelector(".status-badge").className,
                row1BadgeText: row1Ref.querySelector(".status-badge").textContent,
                row1SizeText: row1Ref.querySelector(".video-item-sub").firstElementChild.textContent,
                row1HasVolFlag: Boolean(row1Ref.querySelector(".meta-flag")),
            };

            // 2. Polling leve de fetchVideoDetails atualizando progresso no local
            detailPayload = { ...detailPayload, progress_pct: 0.87, audio_normalized: false };
            await fetchVideoDetails(2, false);
            if (pollInterval) {
                clearInterval(pollInterval);
                pollInterval = null;
            }
            const afterDetailPoll = {
                replaceCalls: stats.replaceChildrenCalls,
                innerHtmlWrites: stats.itemInnerHtmlWrites,
                row1BadgeText: row1Ref.querySelector(".status-badge").textContent,
                row1HasVolFlag: Boolean(row1Ref.querySelector(".meta-flag")),
            };

            // 3. Polling em lote de 3s via renderVideoList com mesma ordem de IDs
            const batchPolled = allVideos.map(v =>
                v.id === 3 ? { ...v, status: "completed", audio_normalized: true, size_gb: 3.1 } : { ...v }
            );
            renderVideoList(batchPolled);
            const afterBatchPoll = {
                replaceCalls: stats.replaceChildrenCalls,
                innerHtmlWrites: stats.itemInnerHtmlWrites,
                scrollTop: list.scrollTop,
                row2BadgeCls: row2Ref.querySelector(".status-badge").className,
                row2BadgeText: row2Ref.querySelector(".status-badge").textContent,
                row2SizeText: row2Ref.querySelector(".video-item-sub").firstElementChild.textContent,
                row2HasVolFlag: Boolean(row2Ref.querySelector(".meta-flag")),
            };

            console.log(JSON.stringify({
                row0ActiveAfterFirst,
                afterSelect,
                afterDetailPoll,
                afterBatchPoll,
            }));
        })();
        """
    )
    out = _run_node(script)
    assert out["row0ActiveAfterFirst"] is True
    assert out["afterSelect"] == {
        "replaceCalls": 0,
        "innerHtmlWrites": 0,
        "sameNodeRefs": True,
        "row0Active": False,
        "row0Aria": None,
        "row1Active": True,
        "row1Aria": "true",
        "row1BadgeCls": "status-badge status-processing",
        "row1BadgeText": "42%",
        "row1SizeText": "2.5 GB",
        "row1HasVolFlag": True,
    }
    assert out["afterDetailPoll"] == {
        "replaceCalls": 0,
        "innerHtmlWrites": 0,
        "row1BadgeText": "87%",
        "row1HasVolFlag": False,
    }
    assert out["afterBatchPoll"] == {
        "replaceCalls": 0,
        "innerHtmlWrites": 0,
        "scrollTop": 88,
        "row2BadgeCls": "status-badge status-completed",
        "row2BadgeText": "Pronto",
        "row2SizeText": "3.1 GB",
        "row2HasVolFlag": True,
    }


def test_video_search_input_debounced_150ms():
    events_js = (JS_DIR / "events.js").read_text(encoding="utf-8")
    script = (
        r"""
        const listeners = new Map();
        const stubEl = (id) => ({
            id,
            value: "",
            checked: false,
            style: {},
            classList: {
                _set: new Set(),
                toggle(c, f) { if (f) this._set.add(c); else this._set.delete(c); },
                contains(c) { return this._set.has(c); },
            },
            setAttribute() {},
            addEventListener(type, fn) {
                if (!listeners.has(id)) listeners.set(id, {});
                listeners.get(id)[type] = fn;
            },
        });
        const elements = new Map();
        global.document = {
            getElementById(id) {
                if (!elements.has(id)) elements.set(id, stubEl(id));
                return elements.get(id);
            },
        };
        function setupBatchCutBar() {}
        function loadVideos() {}
        function exportManualCut() {}
        function previewManualCut() {}
        function renderTranscriptResults() {}
        function scheduleTranscriptSearchRender() {}
        function rebuildVoiceBank() {}
        function openVoiceCleanupModal() {}
        function closeVoiceCleanupModal() {}
        function executeFriendVoiceCleanup() {}
        function startProcessing() {}
        function normalizeVideoAudio() {}
        function removeVideoAudioBackup() {}
        function resumePausedProcessing() {}
        function toggleBatchAudioNormalize() {}
        function reanalyzeAiOnly() {}
        function resetProcessing() {}
        function applyRename() {}
        function embedChaptersIntoMkv() {}
        function copyClaudePrompt() {}
        function importClaudeResponse() {}
        function openHistoryModal() {}
        function saveSettings() {}
        let filterCalls = 0;
        function filterVideos() { filterCalls += 1; }

        let nextTimerId = 1;
        const activeTimers = new Map();
        const delays = [];
        let clearCalls = 0;
        global.setTimeout = (fn, ms) => {
            const id = nextTimerId++;
            delays.push(ms);
            activeTimers.set(id, fn);
            return id;
        };
        global.clearTimeout = (id) => {
            if (id !== null && id !== undefined) clearCalls += 1;
            activeTimers.delete(id);
        };
        """
        + "\n"
        + events_js
        + r"""
        setupEventListeners();
        const onInput = listeners.get("video-search").input;
        for (const ch of ["c", "cs", "cs2", "cs2 ", "cs2 ace"]) {
            document.getElementById("video-search").value = ch;
            onInput();
        }
        const callsBeforeTimer = filterCalls;
        const pendingTimers = activeTimers.size;
        for (const fn of activeTimers.values()) fn();
        const callsAfterTimer = filterCalls;

        console.log(JSON.stringify({
            callsBeforeTimer,
            pendingTimers,
            callsAfterTimer,
            delays,
            clearCalls,
        }));
        """
    )
    out = _run_node(script)
    assert out["callsBeforeTimer"] == 0
    assert out["pendingTimers"] == 1
    assert out["callsAfterTimer"] == 1
    assert out["delays"] == [150, 150, 150, 150, 150]
    assert out["clearCalls"] == 4


@pytest.mark.benchmark
def test_sidebar_500_recordings_before_after_benchmark():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    script = (
        _MINI_DOM_JS
        + r"""
        const { performance } = require("perf_hooks");

        function makeVideos(count) {
            const out = [];
            for (let i = 0; i < count; i++) {
                const day = String((i % 28) + 1).padStart(2, "0");
                const hr = String(i % 24).padStart(2, "0");
                const min = String(i % 60).padStart(2, "0");
                out.push({
                    id: i + 1,
                    filename: `2026-11-${day} ${hr}-${min}-00 - Jogo ${(i % 10) + 1} - Partida ${i + 1}.mkv`,
                    status: i % 5 === 0 ? "completed" : "unprocessed",
                    progress_pct: 0,
                    size_gb: Number(((i % 7) + 1.2).toFixed(1)),
                    audio_normalized: i % 3 === 0,
                });
            }
            return out;
        }

        // --- ANTES (implementação legada sem cache, sem DocumentFragment e sem atualização no local) ---
        function runBeforeBenchmark(videos, ticks) {
            const { document, stats } = createMiniDom();
            const STATUS_LABELS_LEGACY = {
                unprocessed: "Não processado",
                processing: "Processando",
                completed: "Pronto",
                error: "Erro",
            };
            let activeId = 1;
            const escapeHtmlLegacy = (str) => String(str || "")
                .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
            const describeLegacy = (filename) => {
                const raw = String(filename || "");
                const name = raw.replace(/\.mkv$/i, "");
                const m = name.match(/^(\d{4})-(\d{2})-(\d{2})[ _](\d{2})-(\d{2})(?:-(\d{2}))?(?:\s*-\s*(.+))?$/);
                if (!m) return { title: raw || name, when: "" };
                const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]), Number(m[4]), Number(m[5]));
                const weekday = d.toLocaleDateString("pt-BR", { weekday: "short" });
                const when = `${weekday} ${m[3]}/${m[2]}/${m[1]} às ${m[4]}:${m[5]}`;
                return { title: m[7] ? m[7] : (raw || name), when };
            };
            const renderLegacy = (items) => {
                const list = document.getElementById("video-list");
                const prevScroll = list.scrollTop;
                list.replaceChildren();
                items.forEach(v => {
                    const item = document.createElement("button");
                    item.type = "button";
                    const isActive = activeId === v.id;
                    item.className = `video-item ${isActive ? "active" : ""}`;
                    if (isActive) item.setAttribute("aria-current", "true");
                    let statusBadge = `<span class="status-badge status-unprocessed">${STATUS_LABELS_LEGACY.unprocessed}</span>`;
                    if (v.status === "processing") {
                        statusBadge = `<span class="status-badge status-processing">${Math.round((v.progress_pct || 0) * 100)}%</span>`;
                    } else if (v.status === "completed") {
                        statusBadge = `<span class="status-badge status-completed">${STATUS_LABELS_LEGACY.completed}</span>`;
                    } else if (v.status === "error") {
                        statusBadge = `<span class="status-badge status-error">${STATUS_LABELS_LEGACY.error}</span>`;
                    }
                    const rec = describeLegacy(v.filename);
                    const audioNormTag = v.audio_normalized ? `<span class="meta-flag" title="Volume ajustado para o YouTube">volume ok</span>` : "";
                    item.innerHTML = `
                        <span class="video-item-title" title="${escapeHtmlLegacy(v.filename)}">${escapeHtmlLegacy(rec.title)}</span>
                        <span class="video-item-meta">
                            <span>${escapeHtmlLegacy(rec.when || v.filename)}</span>
                            ${statusBadge}
                        </span>
                        <span class="video-item-sub"><span>${Number(v.size_gb) || 0} GB</span>${audioNormTag}</span>
                    `;
                    item.addEventListener("click", () => { activeId = v.id; });
                    list.appendChild(item);
                });
                list.scrollTop = prevScroll;
            };

            const t0 = performance.now();
            renderLegacy(videos);
            for (let t = 0; t < ticks; t++) {
                videos[0].status = "processing";
                videos[0].progress_pct = (t + 1) / ticks;
                renderLegacy(videos);
                if (t % 2 === 0) {
                    videos[(t % 50) + 1].audio_normalized = true;
                    renderLegacy(videos);
                }
                activeId = (t % 5) + 1;
                renderLegacy(videos);
            }
            const elapsedMs = performance.now() - t0;
            return { elapsedMs, ...stats };
        }
        """
        + "\n"
        + "const { document, stats } = createMiniDom();\n"
        + "global.document = document;\n"
        + "let allVideos = [];\n"
        + "let activeVideoId = 1;\n"
        + "let pollInterval = null;\n"
        + "let lastRawLogText = '';\n"
        + "let studioConfig = { obs_dir: './obs' };\n"
        + "function revokeAllPreviewUrls() {}\n"
        + utils_js
        + "\n"
        + videos_js
        + r"""
        const TICKS = 20;
        const before = runBeforeBenchmark(makeVideos(500), TICKS);

        allVideos = makeVideos(500);
        const t0 = performance.now();
        renderVideoList(allVideos);
        for (let t = 0; t < TICKS; t++) {
            allVideos[0].status = "processing";
            allVideos[0].progress_pct = (t + 1) / TICKS;
            updateVideoListRowById(allVideos[0].id);
            if (t % 2 === 0) {
                allVideos[(t % 50) + 1].audio_normalized = true;
                renderVideoList(allVideos);
            }
            const prev = activeVideoId;
            activeVideoId = (t % 5) + 1;
            syncActiveVideoListSelection(prev, activeVideoId);
        }
        const afterElapsedMs = performance.now() - t0;
        const after = { elapsedMs: afterElapsedMs, ...stats };

        console.log(JSON.stringify({ before, after }));
        """
    )
    out = _run_node(script)
    before = out["before"]
    after = out["after"]

    assert before["replaceChildrenCalls"] == 51
    assert after["replaceChildrenCalls"] == 1
    assert after["replaceChildrenWithFragment"] == 1
    assert after["listAppendChildCalls"] == 0
    assert before["itemInnerHtmlWrites"] == 51 * 500
    assert after["itemInnerHtmlWrites"] == 500
    assert before["itemClickListenerAdds"] == 51 * 500
    assert after["itemClickListenerAdds"] == 0
    assert after["listClickListenerAdds"] == 1
    assert after["elapsedMs"] < before["elapsedMs"]
