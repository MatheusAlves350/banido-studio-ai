"""Testes automatizados dos filtros da barra lateral, ordenação e busca por metadados."""

import json
import subprocess
from pathlib import Path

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


_SIDEBAR_DOM_HARNESS = r"""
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

function unescapeHtml(str) {
    return String(str || "")
        .replace(/&quot;/g, '"')
        .replace(/&#39;/g, "'")
        .replace(/&lt;/g, "<")
        .replace(/&gt;/g, ">")
        .replace(/&amp;/g, "&");
}

class NodeEl {
    constructor(tag) {
        this.tagName = tag.toUpperCase();
        this.id = "";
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
        this.hidden = false;
        this.scrollTop = 0;
        this._textContent = "";
        this._innerHTML = "";
        this._listeners = {};
    }

    get className() { return this._className; }
    set className(v) { this._className = String(v || ""); }
    get textContent() { return this._textContent; }
    set textContent(v) { this._textContent = String(v ?? ""); }
    get firstElementChild() { return this.children[0] || null; }

    get innerHTML() { return this._innerHTML; }
    set innerHTML(html) {
        this._innerHTML = String(html || "");
        if (this.id === "video-list" && this._innerHTML.includes("video-list-empty")) {
            this.children = [];
            const box = new NodeEl("div");
            box.className = "video-list-empty";
            const kindMatch = this._innerHTML.match(/data-empty-kind="([^"]+)"/);
            if (kindMatch) box.dataset.emptyKind = kindMatch[1];
            box.textContent = this._innerHTML;
            if (this._innerHTML.includes('id="btn-clear-sidebar-filters"')) {
                const btn = new NodeEl("button");
                btn.id = "btn-clear-sidebar-filters";
                btn.textContent = "Limpar filtros";
                box.appendChild(btn);
            }
            this.appendChild(box);
        } else if (this.classList.contains("video-item")) {
            this._parseVideoItemHtml(this._innerHTML);
        }
    }

    _parseVideoItemHtml(html) {
        this.children = [];
        const titleMatch = html.match(/<span class="video-item-title" title="([^"]*)">([\s\S]*?)<\/span>/);
        const titleEl = new NodeEl("span");
        titleEl.className = "video-item-title";
        if (titleMatch) {
            titleEl.title = unescapeHtml(titleMatch[1]);
            titleEl.textContent = unescapeHtml(titleMatch[2]);
        }
        this.appendChild(titleEl);

        const metaEl = new NodeEl("span");
        metaEl.className = "video-item-meta";
        const whenMatch = html.match(/<span class="video-item-meta">\s*<span>([\s\S]*?)<\/span>/);
        const whenEl = new NodeEl("span");
        if (whenMatch) whenEl.textContent = unescapeHtml(whenMatch[1]);
        metaEl.appendChild(whenEl);
        const badgeMatch = html.match(/<span class="(status-badge [^"]*)">([\s\S]*?)<\/span>/);
        const badgeEl = new NodeEl("span");
        if (badgeMatch) {
            badgeEl.className = badgeMatch[1];
            badgeEl.textContent = unescapeHtml(badgeMatch[2]);
        }
        metaEl.appendChild(badgeEl);
        this.appendChild(metaEl);

        const subEl = new NodeEl("span");
        subEl.className = "video-item-sub";
        const gameMatch = html.match(/<span class="video-item-game" title="([^"]*)">([\s\S]*?)<\/span>/);
        if (gameMatch) {
            const gEl = new NodeEl("span");
            gEl.className = "video-item-game";
            gEl.title = unescapeHtml(gameMatch[1]);
            gEl.textContent = unescapeHtml(gameMatch[2]);
            subEl.appendChild(gEl);
        }
        const durMatch = html.match(/<span class="video-item-duration">([\s\S]*?)<\/span>/);
        if (durMatch) {
            const dEl = new NodeEl("span");
            dEl.className = "video-item-duration";
            dEl.textContent = unescapeHtml(durMatch[1]);
            subEl.appendChild(dEl);
        }
        const sizeMatch = html.match(/<span>([0-9.]+ GB)<\/span>/);
        const sEl = new NodeEl("span");
        if (sizeMatch) sEl.textContent = unescapeHtml(sizeMatch[1]);
        subEl.appendChild(sEl);
        const flagMatch = html.match(/<span class="meta-flag" title="([^"]*)">([\s\S]*?)<\/span>/);
        if (flagMatch) {
            const fEl = new NodeEl("span");
            fEl.className = "meta-flag";
            fEl.title = unescapeHtml(flagMatch[1]);
            fEl.textContent = unescapeHtml(flagMatch[2]);
            subEl.appendChild(fEl);
        }
        this.appendChild(subEl);
    }

    setAttribute(k, v) { this.attributes[k] = String(v); }
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k) ? this.attributes[k] : null; }
    hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); }
    removeAttribute(k) { delete this.attributes[k]; }

    appendChild(child) {
        if (child && child.isFragment) {
            for (const c of child.children.slice()) {
                c.parentNode = this;
                this.children.push(c);
            }
            child.children = [];
            return child;
        }
        child.parentNode = this;
        this.children.push(child);
        return child;
    }

    insertBefore(newChild, refChild) {
        const idx = this.children.indexOf(refChild);
        newChild.parentNode = this;
        if (idx < 0) this.children.push(newChild);
        else this.children.splice(idx, 0, newChild);
        return newChild;
    }

    remove() {
        if (!this.parentNode) return;
        const idx = this.parentNode.children.indexOf(this);
        if (idx >= 0) this.parentNode.children.splice(idx, 1);
        this.parentNode = null;
    }

    replaceChildren(...nodes) {
        for (const c of this.children) c.parentNode = null;
        this.children = [];
        for (const n of nodes) {
            if (n) this.appendChild(n);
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
        if (sel === "#btn-clear-sidebar-filters") return this.id === "btn-clear-sidebar-filters";
        if (sel === ".video-item[data-video-id]") return this.classList.contains("video-item") && this.dataset.videoId !== undefined;
        if (sel === ".filter-pill[data-status]") return this.classList.contains("filter-pill") && this.dataset.status !== undefined;
        if (sel.startsWith(".")) return this.classList.contains(sel.slice(1));
        if (sel.startsWith("#")) return this.id === sel.slice(1);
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

    querySelectorAll(sel) {
        const out = [];
        const walk = (node) => {
            for (const c of node.children) {
                if (c.matches(sel)) out.push(c);
                walk(c);
            }
        };
        walk(this);
        return out;
    }

    addEventListener(type, fn) {
        if (!this._listeners[type]) this._listeners[type] = [];
        this._listeners[type].push(fn);
    }

    dispatchEvent(ev) {
        let cur = this;
        const eventObj = { target: this, currentTarget: this, ...ev };
        while (cur) {
            eventObj.currentTarget = cur;
            for (const fn of (cur._listeners[eventObj.type] || [])) fn(eventObj);
            cur = cur.parentNode;
        }
    }
}

function createSidebarEnv(initialStorage = {}) {
    const store = new Map(Object.entries(initialStorage));
    const localStorage = {
        getItem(k) { return store.has(k) ? store.get(k) : null; },
        setItem(k, v) { store.set(k, String(v)); },
        dump() { return Object.fromEntries(store.entries()); },
    };

    const byId = new Map();
    const reg = (id, tag = "div") => {
        const el = new NodeEl(tag);
        el.id = id;
        byId.set(id, el);
        return el;
    };

    reg("video-search", "input");
    reg("btn-clear-video-search", "button").hidden = true;
    const pillsGroup = reg("video-status-filters", "div");
    for (const st of ["all", "unprocessed", "processing", "completed", "error"]) {
        const pill = new NodeEl("button");
        pill.className = st === "all" ? "filter-pill is-active" : "filter-pill";
        pill.dataset.status = st;
        pill.textContent = st === "all" ? "Todos" : st;
        pillsGroup.appendChild(pill);
    }
    const gameSelect = reg("video-game-filter", "select");
    gameSelect.value = "all";
    const sortSelect = reg("video-sort", "select");
    sortSelect.value = "recent";
    reg("sidebar-video-count", "span");
    reg("video-list", "div");
    reg("custom-game-input", "input");
    reg("session-context-input", "input");
    reg("game-save-status", "span");

    const document = {
        getElementById(id) { return byId.get(id) || null; },
        createElement(tag) { return new NodeEl(tag); },
        createDocumentFragment() {
            const frag = new NodeEl("#fragment");
            frag.isFragment = true;
            return frag;
        },
        querySelectorAll() { return []; },
    };

    return { document, localStorage, byId };
}
"""


def test_metadata_search_filters_sort_and_empty_states():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    script = (
        _SIDEBAR_DOM_HARNESS
        + "\nconst env = createSidebarEnv();\n"
        + "global.document = env.document;\n"
        + "global.localStorage = env.localStorage;\n"
        + "let allVideos = [];\n"
        + "let activeVideoId = null;\n"
        + "let pollInterval = null;\n"
        + "let lastRawLogText = '';\n"
        + "let gameHistory = [];\n"
        + "let studioConfig = { obs_dir: 'C:/OBS/Gravacoes' };\n"
        + "function revokeAllPreviewUrls() {}\n"
        + "function showToast() {}\n"
        + "function reportLoadError() {}\n"
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + videos_js
        + r"""
        setupSidebarFilters();

        const sampleVideos = [
            {
                id: 1,
                filename: "2026-12-10 20-00-00.mkv",
                status: "unprocessed",
                mtime: 1000,
                duration_sec: 1800,
                size_gb: 2.0,
                audio_normalized: false,
                game_name: "Overwatch 2",
                session_context: "Ranqueada em King's Row com revisão épica",
                chosen_title: "",
            },
            {
                id: 2,
                filename: "2026-12-15 21-14-00 - Virada no Overtime.mkv",
                status: "completed",
                mtime: 3000,
                duration_sec: 3420,
                size_gb: 4.8,
                audio_normalized: true,
                game_name: "Overwatch 2",
                session_context: "Ilios com Kaio e Rafa",
                chosen_title: "A virada impossível no overtime!",
            },
            {
                id: 3,
                filename: "2026-12-12 19-30-00.mkv",
                status: "processing",
                progress_pct: 0.62,
                mtime: 2000,
                duration_sec: 4500,
                size_gb: 6.2,
                audio_normalized: false,
                game_name: "Forza Horizon 5",
                session_context: "Corrida noturna",
                chosen_title: "",
            },
            {
                id: 4,
                filename: "2026-12-11 18-00-00 - Teste Áudio.mkv",
                status: "error",
                mtime: 1500,
                duration_sec: 0,
                size_gb: 1.1,
                audio_normalized: false,
                game_name: "",
                session_context: "",
                chosen_title: "",
            },
        ];

        const list = document.getElementById("video-list");
        const countEl = document.getElementById("sidebar-video-count");
        const searchEl = document.getElementById("video-search");
        const gameSelect = document.getElementById("video-game-filter");
        const sortSelect = document.getElementById("video-sort");
        const pillsGroup = document.getElementById("video-status-filters");

        const currentIds = () => list.children.filter(c => c.classList.contains("video-item")).map(c => Number(c.dataset.videoId));

        // 1. Biblioteca vazia exibe aviso do OBS
        allVideos = [];
        populateGameFilterOptions();
        filterVideos();
        const emptyObsHtml = list.innerHTML;
        const emptyObsCount = countEl.textContent;

        // 2. Carrega biblioteca e checa pílulas usando STATUS_LABELS, opções de jogo e linhas enriquecidas
        allVideos = sampleVideos;
        populateGameFilterOptions();
        filterVideos();
        const initialIds = currentIds();
        const initialCount = countEl.textContent;
        const gameOptions = gameSelect.children.map(o => ({ value: o.value, label: o.textContent }));
        const pillLabels = pillsGroup.querySelectorAll(".filter-pill").map(p => p.textContent);

        const rowTop = list.children[0];
        const rowTopMeta = {
            game: rowTop.querySelector(".video-item-game")?.textContent || null,
            duration: rowTop.querySelector(".video-item-duration")?.textContent || null,
            hasVol: Boolean(rowTop.querySelector(".meta-flag")),
        };
        const rowNoDur = list.children.find(c => c.dataset.videoId === "4");
        const rowNoDurMeta = {
            game: rowNoDur.querySelector(".video-item-game")?.textContent || null,
            duration: rowNoDur.querySelector(".video-item-duration")?.textContent || null,
        };

        // 3. Busca insensível a acentos e caixa em session_context, chosen_title, game_name e filename
        searchEl.value = "REVISAO EPICA";
        filterVideos();
        const byContext = currentIds();
        const byContextCount = countEl.textContent;

        searchEl.value = "impossivel";
        filterVideos();
        const byChosenTitle = currentIds();

        searchEl.value = "forza";
        filterVideos();
        const byGameName = currentIds();

        searchEl.value = "teste audio";
        filterVideos();
        const byFilename = currentIds();

        searchEl.value = "";
        filterVideos();

        // 4. Filtro por status (clique na pílula)
        const completedPill = pillsGroup.querySelectorAll(".filter-pill").find(p => p.dataset.status === "completed");
        completedPill.dispatchEvent({ type: "click" });
        const onlyCompleted = currentIds();
        const completedAria = completedPill.getAttribute("aria-pressed");

        // Voltar para Todos
        pillsGroup.querySelectorAll(".filter-pill")[0].dispatchEvent({ type: "click" });

        // 5. Filtro por jogo (específico e Sem jogo)
        gameSelect.value = "Overwatch 2";
        gameSelect.dispatchEvent({ type: "change" });
        const onlyOw = currentIds();

        gameSelect.value = "__none__";
        gameSelect.dispatchEvent({ type: "change" });
        const onlyNoGame = currentIds();

        gameSelect.value = "all";
        gameSelect.dispatchEvent({ type: "change" });

        // 6. Ordenações: oldest, duration_desc, size_desc, name_asc, recent
        sortSelect.value = "oldest";
        sortSelect.dispatchEvent({ type: "change" });
        const sortOldest = currentIds();

        sortSelect.value = "duration_desc";
        sortSelect.dispatchEvent({ type: "change" });
        const sortDuration = currentIds();

        sortSelect.value = "size_desc";
        sortSelect.dispatchEvent({ type: "change" });
        const sortSize = currentIds();

        sortSelect.value = "name_asc";
        sortSelect.dispatchEvent({ type: "change" });
        const sortName = currentIds();

        sortSelect.value = "recent";
        sortSelect.dispatchEvent({ type: "change" });
        const sortRecent = currentIds();

        // 7. Estado sem correspondências com botão Limpar filtros funcional
        searchEl.value = "termo que nao existe";
        filterVideos();
        const noMatchKind = list.children[0]?.dataset?.emptyKind || null;
        const noMatchHasObsPrompt = list.innerHTML.includes("Coloque arquivos .mkv, .mp4, .mov ou .ts");
        const noMatchCount = countEl.textContent;
        const clearBtn = list.querySelector("#btn-clear-sidebar-filters");
        clearBtn.dispatchEvent({ type: "click" });
        const afterClearIds = currentIds();
        const afterClearSearch = searchEl.value;

        console.log(JSON.stringify({
            emptyObsHasPrompt: emptyObsHtml.includes("Coloque arquivos .mkv, .mp4, .mov ou .ts"),
            emptyObsCount,
            initialIds,
            initialCount,
            gameOptions,
            pillLabels,
            rowTopMeta,
            rowNoDurMeta,
            byContext,
            byContextCount,
            byChosenTitle,
            byGameName,
            byFilename,
            onlyCompleted,
            completedAria,
            onlyOw,
            onlyNoGame,
            sortOldest,
            sortDuration,
            sortSize,
            sortName,
            sortRecent,
            noMatchKind,
            noMatchHasObsPrompt,
            noMatchCount,
            afterClearIds,
            afterClearSearch,
        }));
        """
    )
    out = _run_node(script)
    assert out["emptyObsHasPrompt"] is True
    assert out["emptyObsCount"] == "(0)"
    assert out["initialIds"] == [2, 3, 4, 1]
    assert out["initialCount"] == "(4)"
    assert out["gameOptions"] == [
        {"value": "all", "label": "Todos os jogos"},
        {"value": "Forza Horizon 5", "label": "Forza Horizon 5"},
        {"value": "Overwatch 2", "label": "Overwatch 2"},
        {"value": "__none__", "label": "Sem jogo"},
    ]
    assert out["pillLabels"] == ["Todos", "Não processado", "Processando", "Pronto", "Erro"]
    assert out["rowTopMeta"] == {"game": "Overwatch 2", "duration": "57m 00s", "hasVol": True}
    assert out["rowNoDurMeta"] == {"game": None, "duration": None}
    assert out["byContext"] == [1]
    assert out["byContextCount"] == "(1/4)"
    assert out["byChosenTitle"] == [2]
    assert out["byGameName"] == [3]
    assert out["byFilename"] == [4]
    assert out["onlyCompleted"] == [2]
    assert out["completedAria"] == "true"
    assert out["onlyOw"] == [2, 1]
    assert out["onlyNoGame"] == [4]
    assert out["sortOldest"] == [1, 4, 3, 2]
    assert out["sortDuration"] == [3, 2, 1, 4]
    assert out["sortSize"] == [3, 2, 1, 4]
    assert out["sortName"] == [1, 3, 4, 2]
    assert out["sortRecent"] == [2, 3, 4, 1]
    assert out["noMatchKind"] == "no-matches"
    assert out["noMatchHasObsPrompt"] is False
    assert out["noMatchCount"] == "(0/4)"
    assert out["afterClearIds"] == [2, 3, 4, 1]
    assert out["afterClearSearch"] == ""


def test_sidebar_filters_persistence_and_save_game_live_refresh():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    script = (
        _SIDEBAR_DOM_HARNESS
        + r"""
        const env = createSidebarEnv({
            banido_sidebar_status_filter: "unprocessed",
            banido_sidebar_game_filter: "Overwatch 2",
            banido_sidebar_sort: "duration_desc",
        });
        global.document = env.document;
        global.localStorage = env.localStorage;
        let allVideos = [];
        let activeVideoId = 10;
        let pollInterval = null;
        let lastRawLogText = "";
        let gameHistory = [];
        let studioConfig = { obs_dir: "./obs" };
        function revokeAllPreviewUrls() {}
        function showToast() {}
        function reportLoadError() {}
        function renderGameHistoryChips() {}
        """
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + videos_js
        + r"""
        (async () => {
            setupSidebarFilters();

            // Mock de loadVideos e saveVideoGameAndContext
            global.fetch = async (url, opts) => {
                if (url.startsWith("/api/videos")) {
                    return {
                        ok: true,
                        json: async () => ({
                            videos: [
                                { id: 10, filename: "2026-12-10 20-00-00.mkv", status: "unprocessed", mtime: 100, duration_sec: 600, size_gb: 1.0, game_name: "Overwatch 2", session_context: "" },
                                { id: 11, filename: "2026-12-11 20-00-00.mkv", status: "unprocessed", mtime: 200, duration_sec: 1200, size_gb: 2.0, game_name: "Overwatch 2", session_context: "" },
                                { id: 12, filename: "2026-12-12 20-00-00.mkv", status: "completed", mtime: 300, duration_sec: 900, size_gb: 1.5, game_name: "Overwatch 2", session_context: "" },
                            ],
                        }),
                    };
                }
                if (url === "/api/video/10/game") {
                    const body = JSON.parse(opts.body);
                    return {
                        ok: true,
                        json: async () => ({
                            game_name: body.game_name,
                            session_context: body.session_context,
                            games: [],
                        }),
                    };
                }
                return { ok: true, json: async () => ({}) };
            };

            await loadVideos(true);
            const list = document.getElementById("video-list");
            const gameSelect = document.getElementById("video-game-filter");
            const sortSelect = document.getElementById("video-sort");
            const restoredIds = list.children.map(c => Number(c.dataset.videoId));
            const restoredControls = {
                status: sidebarFilterState.status,
                game: gameSelect.value,
                sort: sortSelect.value,
            };

            // Alterar jogo do vídeo 10 para "Valorant" deve atualizar opções de jogo e remover vídeo 10 do filtro Overwatch 2
            document.getElementById("custom-game-input").value = "Valorant";
            document.getElementById("session-context-input").value = "Ascent ranqueada";
            await saveVideoGameAndContext(false);

            const afterSaveGameOptions = gameSelect.children.map(o => o.value);
            const afterSaveIdsUnderOw = list.children.map(c => Number(c.dataset.videoId));

            // Selecionar "Valorant" mostra o vídeo 10 com a tag atualizada
            gameSelect.value = "Valorant";
            gameSelect.dispatchEvent({ type: "change" });
            const underValorantIds = list.children.map(c => Number(c.dataset.videoId));
            const underValorantTag = list.children[0]?.querySelector(".video-item-game")?.textContent || null;

            console.log(JSON.stringify({
                restoredIds,
                restoredControls,
                afterSaveGameOptions,
                afterSaveIdsUnderOw,
                underValorantIds,
                underValorantTag,
                persisted: env.localStorage.dump(),
            }));
        })();
        """
    )
    out = _run_node(script)
    assert out["restoredIds"] == [11, 10]
    assert out["restoredControls"] == {
        "status": "unprocessed",
        "game": "Overwatch 2",
        "sort": "duration_desc",
    }
    assert out["afterSaveGameOptions"] == ["all", "Overwatch 2", "Valorant"]
    assert out["afterSaveIdsUnderOw"] == [11]
    assert out["underValorantIds"] == [10]
    assert out["underValorantTag"] == "Valorant"
    assert out["persisted"] == {
        "banido_sidebar_status_filter": "unprocessed",
        "banido_sidebar_game_filter": "Valorant",
        "banido_sidebar_sort": "duration_desc",
    }
