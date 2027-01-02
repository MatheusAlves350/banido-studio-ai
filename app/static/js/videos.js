let activeVideoStatus = null;
let activeVideoLatestJob = undefined;
let isSetupExpandedForCompleted = false;
let isConsoleExpanded = false;
let logsLoadedForVideoId = null;
let _mosaicsPrefetchedForVideoId = null;
let shouldAutoSelectResultTab = false;

const SIDEBAR_STORAGE_KEYS = {
    status: "banido_sidebar_status_filter",
    game: "banido_sidebar_game_filter",
    sort: "banido_sidebar_sort",
};
const SIDEBAR_VALID_STATUSES = new Set(["all", "unprocessed", "processing", "completed", "error"]);
const SIDEBAR_VALID_SORTS = new Set(["recent", "oldest", "duration_desc", "size_desc", "name_asc"]);
const SIDEBAR_NO_GAME_VALUE = "__none__";

const sidebarFilterState = {
    status: "all",
    game: "all",
    sort: "recent",
    initialized: false,
};

function _readSidebarStorage(key) {
    try {
        return typeof localStorage !== "undefined" ? localStorage.getItem(key) : null;
    } catch (_) {
        return null;
    }
}

function _writeSidebarStorage(key, value) {
    try {
        if (typeof localStorage !== "undefined") {
            localStorage.setItem(key, value);
        }
    } catch (_) { /* falha ignorada */ }
}

function _syncSidebarStatusPillsUI() {
    const group = document.getElementById("video-status-filters");
    if (!group || typeof group.querySelectorAll !== "function") return;
    group.querySelectorAll(".filter-pill").forEach(pill => {
        const statusKey = pill.dataset ? pill.dataset.status : "";
        if (statusKey && statusKey !== "all" && typeof STATUS_LABELS !== "undefined" && STATUS_LABELS[statusKey]) {
            pill.textContent = STATUS_LABELS[statusKey];
        }
        const isActive = statusKey === sidebarFilterState.status;
        pill.classList.toggle("is-active", isActive);
        pill.setAttribute("aria-pressed", isActive ? "true" : "false");
    });
}

function setupSidebarFilters() {
    if (!sidebarFilterState.initialized) {
        const savedStatus = _readSidebarStorage(SIDEBAR_STORAGE_KEYS.status);
        if (savedStatus && SIDEBAR_VALID_STATUSES.has(savedStatus)) {
            sidebarFilterState.status = savedStatus;
        }
        const savedGame = _readSidebarStorage(SIDEBAR_STORAGE_KEYS.game);
        if (savedGame) {
            sidebarFilterState.game = savedGame;
        }
        const savedSort = _readSidebarStorage(SIDEBAR_STORAGE_KEYS.sort);
        if (savedSort && SIDEBAR_VALID_SORTS.has(savedSort)) {
            sidebarFilterState.sort = savedSort;
        }
        sidebarFilterState.initialized = true;
    }

    const statusGroup = document.getElementById("video-status-filters");
    if (statusGroup && statusGroup.dataset && statusGroup.dataset.filtersBound !== "1") {
        statusGroup.dataset.filtersBound = "1";
        statusGroup.addEventListener("click", (e) => {
            const pill = e.target && typeof e.target.closest === "function"
                ? e.target.closest(".filter-pill[data-status]")
                : null;
            if (!pill) return;
            const nextStatus = pill.dataset.status || "all";
            if (!SIDEBAR_VALID_STATUSES.has(nextStatus)) return;
            sidebarFilterState.status = nextStatus;
            _writeSidebarStorage(SIDEBAR_STORAGE_KEYS.status, nextStatus);
            _syncSidebarStatusPillsUI();
            filterVideos();
        });
    }
    _syncSidebarStatusPillsUI();

    const gameSelect = document.getElementById("video-game-filter");
    if (gameSelect && gameSelect.dataset && gameSelect.dataset.filtersBound !== "1") {
        gameSelect.dataset.filtersBound = "1";
        gameSelect.addEventListener("change", () => {
            sidebarFilterState.game = gameSelect.value || "all";
            _writeSidebarStorage(SIDEBAR_STORAGE_KEYS.game, sidebarFilterState.game);
            filterVideos();
        });
    }

    const sortSelect = document.getElementById("video-sort");
    if (sortSelect) {
        sortSelect.value = sidebarFilterState.sort;
        if (sortSelect.dataset && sortSelect.dataset.filtersBound !== "1") {
            sortSelect.dataset.filtersBound = "1";
            sortSelect.addEventListener("change", () => {
                const nextSort = sortSelect.value || "recent";
                sidebarFilterState.sort = SIDEBAR_VALID_SORTS.has(nextSort) ? nextSort : "recent";
                _writeSidebarStorage(SIDEBAR_STORAGE_KEYS.sort, sidebarFilterState.sort);
                filterVideos();
            });
        }
    }
}

function populateGameFilterOptions() {
    const gameSelect = document.getElementById("video-game-filter");
    if (!gameSelect || typeof gameSelect.replaceChildren !== "function") return;

    const distinctByKey = new Map();
    let hasWithoutGame = false;
    for (const v of allVideos) {
        const clean = String(v && v.game_name ? v.game_name : "").trim();
        if (!clean) {
            hasWithoutGame = true;
            continue;
        }
        const key = normalizeSearchText(clean);
        if (key && !distinctByKey.has(key)) {
            distinctByKey.set(key, clean);
        }
    }

    const sortedGames = Array.from(distinctByKey.values()).sort((a, b) =>
        a.localeCompare(b, "pt-BR", { sensitivity: "base" })
    );

    const frag = document.createDocumentFragment();
    const allOpt = document.createElement("option");
    allOpt.value = "all";
    allOpt.textContent = "Todos os jogos";
    frag.appendChild(allOpt);

    sortedGames.forEach(name => {
        const opt = document.createElement("option");
        opt.value = name;
        opt.textContent = name;
        frag.appendChild(opt);
    });

    if (hasWithoutGame) {
        const noneOpt = document.createElement("option");
        noneOpt.value = SIDEBAR_NO_GAME_VALUE;
        noneOpt.textContent = "Sem jogo";
        frag.appendChild(noneOpt);
    }

    gameSelect.replaceChildren(frag);

    const desired = sidebarFilterState.game || "all";
    let matchedValue = "all";
    if (desired === "all") {
        matchedValue = "all";
    } else if (desired === SIDEBAR_NO_GAME_VALUE) {
        matchedValue = hasWithoutGame ? SIDEBAR_NO_GAME_VALUE : "all";
    } else {
        const desiredKey = normalizeSearchText(desired);
        if (distinctByKey.has(desiredKey)) {
            matchedValue = distinctByKey.get(desiredKey);
        }
    }

    if (allVideos.length > 0 && matchedValue !== desired) {
        sidebarFilterState.game = matchedValue;
        _writeSidebarStorage(SIDEBAR_STORAGE_KEYS.game, matchedValue);
    }
    gameSelect.value = matchedValue;
}

function resetSidebarFilters() {
    const searchInput = document.getElementById("video-search");
    if (searchInput) searchInput.value = "";
    const clearBtn = document.getElementById("btn-clear-video-search");
    if (clearBtn) clearBtn.hidden = true;

    sidebarFilterState.status = "all";
    sidebarFilterState.game = "all";
    _writeSidebarStorage(SIDEBAR_STORAGE_KEYS.status, "all");
    _writeSidebarStorage(SIDEBAR_STORAGE_KEYS.game, "all");

    _syncSidebarStatusPillsUI();
    const gameSelect = document.getElementById("video-game-filter");
    if (gameSelect) gameSelect.value = "all";

    filterVideos();
}

function updateSidebarVideoCount(matchedCount, totalCount) {
    const countEl = document.getElementById("sidebar-video-count");
    if (!countEl) return;
    if (totalCount === 0) {
        countEl.textContent = "(0)";
    } else if (matchedCount === totalCount) {
        countEl.textContent = `(${totalCount})`;
    } else {
        countEl.textContent = `(${matchedCount}/${totalCount})`;
    }
}

let _videosLoadFailed = false;
let _videoDetailsLoadFailed = false;
let _videoLogsLoadFailed = false;
let stabilizingVideos = [];
let _stabilizingTimer = null;
let _stabilizingRefreshPending = false;

function _openSetupFolderModal() {
    if (typeof window !== "undefined" && window.BanidoSetup && typeof window.BanidoSetup.open === "function") {
        window.BanidoSetup.open();
        return;
    }
    if (typeof window !== "undefined" && window.BanidoSettings && typeof window.BanidoSettings.open === "function") {
        window.BanidoSettings.open("env");
        return;
    }
    const settingsBtn = document.getElementById("btn-open-settings");
    if (settingsBtn && typeof settingsBtn.click === "function") {
        settingsBtn.click();
    }
}

function _stopStabilizingTimer() {
    if (_stabilizingTimer !== null) {
        if (typeof clearInterval === "function") clearInterval(_stabilizingTimer);
        _stabilizingTimer = null;
    }
}

function _updateStabilizingBannerCountdowns() {
    if (!stabilizingVideos.length) {
        _stopStabilizingTimer();
        return;
    }
    const now = Date.now();
    let anyReady = false;
    const list = document.getElementById("video-list");
    const etaNodes = list && typeof list.querySelectorAll === "function"
        ? list.querySelectorAll(".video-stabilizing-eta[data-ready-at]")
        : [];
    for (let i = 0; i < stabilizingVideos.length; i++) {
        const entry = stabilizingVideos[i];
        const rem = Math.max(0, Math.ceil((entry.readyAt - now) / 1000));
        entry.remaining_sec = rem;
        if (rem <= 0) anyReady = true;
        if (etaNodes[i]) {
            etaNodes[i].textContent = rem > 0 ? `Pronto em ${rem}s` : "Verificando...";
        }
    }
    if (anyReady && !_stabilizingRefreshPending) {
        _stabilizingRefreshPending = true;
        _stopStabilizingTimer();
        loadVideos(true);
    }
}

function _syncStabilizingState(rawItems) {
    const now = Date.now();
    const list = Array.isArray(rawItems) ? rawItems : [];
    stabilizingVideos = list
        .filter((item) => item && typeof item.filename === "string" && item.filename.trim() !== "")
        .map((item) => {
            const rem = Math.max(1, Math.ceil(Number(item.remaining_sec) || 1));
            return {
                filename: item.filename,
                size_gb: Number(item.size_gb) || 0,
                remaining_sec: rem,
                readyAt: now + rem * 1000,
            };
        });
    _stopStabilizingTimer();
    if (stabilizingVideos.length > 0 && typeof setInterval === "function") {
        _stabilizingTimer = setInterval(_updateStabilizingBannerCountdowns, 1000);
    }
}

function _buildStabilizingBanner(items) {
    const box = document.createElement("div");
    box.className = "video-stabilizing-banner";
    box.setAttribute("role", "status");
    box.setAttribute("aria-live", "polite");
    box.dataset.stabilizingBanner = "1";

    const heading = document.createElement("p");
    heading.className = "video-stabilizing-title";
    heading.textContent = items.length === 1
        ? "Aguardando gravação finalizar (1)"
        : `Aguardando gravações finalizarem (${items.length})`;
    box.appendChild(heading);

    const now = Date.now();
    items.forEach((entry) => {
        const row = document.createElement("div");
        row.className = "video-stabilizing-item";

        const nameEl = document.createElement("span");
        nameEl.className = "video-stabilizing-name";
        nameEl.title = entry.filename;
        nameEl.textContent = entry.filename;
        row.appendChild(nameEl);

        const rem = Math.max(0, Math.ceil((entry.readyAt - now) / 1000));
        const etaEl = document.createElement("span");
        etaEl.className = "video-stabilizing-eta";
        etaEl.dataset.readyAt = String(entry.readyAt);
        etaEl.textContent = rem > 0 ? `Pronto em ${rem}s` : "Verificando...";
        row.appendChild(etaEl);

        box.appendChild(row);
    });
    return box;
}

async function loadVideos(sync = true) {
    try {
        const data = await apiJson(`/api/videos?sync=${sync ? "1" : "0"}`);
        if (_videosLoadFailed) {
            _videosLoadFailed = false;
            if (typeof dismissToast === "function") dismissToast("load-error-videos");
        }
        allVideos = data.videos || [];
        if (sync || Array.isArray(data.stabilizing)) {
            _syncStabilizingState(data.stabilizing || []);
        }
        populateGameFilterOptions();
        filterVideos();
    } catch (e) {
        _videosLoadFailed = true;
        console.error("Erro ao carregar vídeos:", e);
        reportLoadError("videos", "a lista de gravações", () => loadVideos(true));
    } finally {
        _stabilizingRefreshPending = false;
    }
}

async function loadGameHistory() {
    try {
        const data = await apiJson("/api/games");
        if (typeof dismissToast === "function") dismissToast("load-error-games");
        gameHistory = data.games || [];
        renderGameHistoryChips();
    } catch (e) {
        if (e && e.status) return;
        console.error("Erro ao carregar histórico de jogos:", e);
        reportLoadError("games", "o histórico de jogos", loadGameHistory);
    }
}

function highlightMatchingGameChip(gameName) {
    const clean = (gameName || "").trim().toLowerCase();
    document.querySelectorAll(".btn-chip-wrap").forEach(wrap => {
        const g = (wrap.dataset.game || "").toLowerCase();
        wrap.classList.toggle("selected", clean !== "" && g === clean);
    });
}

function renderGameHistoryChips() {
    const container = document.getElementById("quick-games-chips");
    const datalist = document.getElementById("games-history-datalist");
    const curVal = (document.getElementById("custom-game-input")?.value || "").trim();

    if (datalist) {
        datalist.replaceChildren();
        gameHistory.forEach(g => {
            const opt = document.createElement("option");
            opt.value = g.name;
            datalist.appendChild(opt);
        });
    }

    if (!container) return;
    const renderChips = () => {
        container.replaceChildren();

        // Mostrar os 8 jogos mais recentes/frequentes como chips de 1 clique (todos ficam no autocomplete)
        gameHistory.slice(0, 8).forEach(g => {
            const wrap = document.createElement("span");
            wrap.className = "btn-chip-wrap";
            wrap.dataset.game = g.name;

            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "btn-chip";
            btn.dataset.game = g.name;
            btn.textContent = g.name;
            btn.title = g.default_context
                ? `Selecionar ${g.name} (Contexto salvo: ${g.default_context})`
                : `Selecionar ${g.name}`;

            btn.addEventListener("click", () => {
                const gameInp = document.getElementById("custom-game-input");
                const ctxInp = document.getElementById("session-context-input");
                gameInp.value = g.name;
                if (g.default_context && !ctxInp.value.trim()) {
                    ctxInp.value = g.default_context;
                }
                highlightMatchingGameChip(g.name);
                saveVideoGameAndContext(false);
            });

            const delBtn = document.createElement("button");
            delBtn.type = "button";
            delBtn.className = "chip-del";
            delBtn.textContent = "×";
            delBtn.title = `Remover "${g.name}" do histórico de recomendações`;
            delBtn.addEventListener("click", async (e) => {
                e.stopPropagation();
                const ok = await confirmDialog({
                    title: "Remover do histórico",
                    message: `Remover "${g.name}" do histórico de jogos recomendados?`,
                    confirmLabel: "Remover",
                    danger: true,
                });
                if (!ok) return;
                await removeGameFromHistory(g.name);
            });

            wrap.appendChild(btn);
            wrap.appendChild(delBtn);
            container.appendChild(wrap);
        });

        highlightMatchingGameChip(curVal);
    };

    if (typeof rebuildListWithFocus === "function") {
        rebuildListWithFocus(container, renderChips, {
            itemSelector: ".btn-chip-wrap",
            getItemKey: (item) => item?.dataset?.game ?? null,
            focusSelector: ".btn-chip",
            fallbacks: ["#custom-game-input", "#content-panel"],
            preventScroll: true,
        });
    } else {
        renderChips();
    }
}

async function removeGameFromHistory(gameName) {
    try {
        const d = await apiJson(`/api/games/${encodeURIComponent(gameName)}`, { method: "DELETE" });
        gameHistory = d.games || [];
        renderGameHistoryChips();
    } catch (e) {
        console.error("Erro ao remover jogo do histórico:", e);
        showToast("Erro ao remover jogo do histórico: " + formatApiError(e), { kind: "error" });
    }
}

async function saveVideoGameAndContext(saveDefaultContext = false) {
    const gameInp = document.getElementById("custom-game-input");
    const ctxInp = document.getElementById("session-context-input");
    const statusEl = document.getElementById("game-save-status");
    const gameVal = (gameInp?.value || "").trim();
    const ctxVal = (ctxInp?.value || "").trim();
    const reqVideoId = activeVideoId;

    const showStatus = (text) => {
        if (!statusEl) return;
        statusEl.textContent = text;
        clearTimeout(statusEl._timer);
        statusEl._timer = setTimeout(() => { statusEl.textContent = ""; }, 2200);
    };

    if (!reqVideoId) {
        if (gameVal) {
            try {
                const d = await apiJson("/api/games", {
                    method: "POST",
                    body: { name: gameVal, default_context: saveDefaultContext ? ctxVal : null }
                });
                gameHistory = d.games || [];
                renderGameHistoryChips();
                showStatus("Salvo");
            } catch (e) {
                console.error("Erro ao salvar jogo:", e);
                showStatus("Erro ao salvar");
                showToast("Erro ao salvar jogo: " + formatApiError(e), { kind: "error" });
            }
        }
        return;
    }

    try {
        const d = await apiJson(`/api/video/${reqVideoId}/game`, {
            method: "POST",
            body: {
                game_name: gameVal,
                session_context: ctxVal,
                save_default_context: Boolean(saveDefaultContext && gameVal && ctxVal)
            }
        });
        const idx = allVideos.findIndex(v => v.id === reqVideoId);
        if (idx !== -1) {
            allVideos[idx].game_name = d.game_name;
            allVideos[idx].session_context = d.session_context;
            populateGameFilterOptions();
            filterVideos();
        }
        if (Array.isArray(d.games)) {
            gameHistory = d.games;
            renderGameHistoryChips();
        }
        if (reqVideoId === activeVideoId) {
            showStatus("Salvo");
            if (activeVideoStatus === "completed") {
                updateSetupSummaryBar(idx !== -1 ? allVideos[idx] : null);
            }
        }
    } catch (e) {
        console.error("Erro ao salvar jogo/contexto:", e);
        if (reqVideoId === activeVideoId) showStatus("Erro ao salvar");
        showToast("Erro ao salvar jogo/contexto: " + formatApiError(e), { kind: "error" });
    }
}

function _videoMatchesSearch(v, normQuery) {
    if (!normQuery) return true;
    return (
        normalizeSearchText(v.filename).includes(normQuery) ||
        normalizeSearchText(v.game_name).includes(normQuery) ||
        normalizeSearchText(v.session_context).includes(normQuery) ||
        normalizeSearchText(v.chosen_title).includes(normQuery)
    );
}

function _sortVideosList(videos, sortMode) {
    const sorted = videos.slice();
    if (sortMode === "oldest") {
        sorted.sort((a, b) => (Number(a.mtime) || 0) - (Number(b.mtime) || 0));
    } else if (sortMode === "duration_desc") {
        sorted.sort((a, b) =>
            (Number(b.duration_sec) || 0) - (Number(a.duration_sec) || 0) ||
            (Number(b.mtime) || 0) - (Number(a.mtime) || 0)
        );
    } else if (sortMode === "size_desc") {
        sorted.sort((a, b) =>
            (Number(b.size_gb) || 0) - (Number(a.size_gb) || 0) ||
            (Number(b.mtime) || 0) - (Number(a.mtime) || 0)
        );
    } else if (sortMode === "name_asc") {
        sorted.sort((a, b) => {
            const titleA = describeRecording(a.filename).title || String(a.filename || "");
            const titleB = describeRecording(b.filename).title || String(b.filename || "");
            return titleA.localeCompare(titleB, "pt-BR", { sensitivity: "base", numeric: true });
        });
    } else {
        sorted.sort((a, b) => (Number(b.mtime) || 0) - (Number(a.mtime) || 0));
    }
    return sorted;
}

function filterVideos() {
    const searchInput = document.getElementById("video-search");
    const q = normalizeSearchText(searchInput ? searchInput.value : "");
    const statusFilter = sidebarFilterState.status || "all";
    const gameFilter = sidebarFilterState.game || "all";
    const gameFilterKey = (gameFilter !== "all" && gameFilter !== SIDEBAR_NO_GAME_VALUE)
        ? normalizeSearchText(gameFilter)
        : "";
    const sortMode = sidebarFilterState.sort || "recent";

    const filtered = allVideos.filter(v => {
        if (statusFilter !== "all" && (v.status || "unprocessed") !== statusFilter) {
            return false;
        }
        if (gameFilter === SIDEBAR_NO_GAME_VALUE) {
            if (String(v.game_name || "").trim() !== "") return false;
        } else if (gameFilterKey) {
            if (normalizeSearchText(v.game_name) !== gameFilterKey) return false;
        }
        return _videoMatchesSearch(v, q);
    });

    const ordered = _sortVideosList(filtered, sortMode);
    renderVideoList(ordered);
}

function _getVideoStatusBadgeInfo(v) {
    if (v.status === "processing") {
        return {
            cls: "status-badge status-processing",
            text: `${Math.round((v.progress_pct || 0) * 100)}%`,
        };
    }
    if (v.status === "completed") {
        return {
            cls: "status-badge status-completed",
            text: STATUS_LABELS.completed,
        };
    }
    if (v.status === "error") {
        return {
            cls: "status-badge status-error",
            text: STATUS_LABELS.error,
        };
    }
    return {
        cls: "status-badge status-unprocessed",
        text: STATUS_LABELS.unprocessed,
    };
}

function _isVideoActive(videoId) {
    return activeVideoId !== null && activeVideoId !== undefined && String(activeVideoId) === String(videoId);
}

function ensureVideoListClickDelegation(list) {
    if (!list || list.dataset.videoClickBound === "1") return;
    list.dataset.videoClickBound = "1";
    list.addEventListener("click", (e) => {
        const clearFiltersBtn = e.target && typeof e.target.closest === "function"
            ? e.target.closest("#btn-clear-sidebar-filters")
            : null;
        if (clearFiltersBtn) {
            resetSidebarFilters();
            return;
        }
        const changeFolderBtn = e.target && typeof e.target.closest === "function"
            ? e.target.closest("#btn-empty-change-folder")
            : null;
        if (changeFolderBtn) {
            _openSetupFolderModal();
            return;
        }
        const item = e.target && typeof e.target.closest === "function"
            ? e.target.closest(".video-item[data-video-id]")
            : null;
        if (!item || (typeof list.contains === "function" && !list.contains(item))) return;
        const clickedId = item.dataset.videoId;
        const matched = allVideos.find(v => String(v.id) === String(clickedId));
        if (matched) {
            selectVideo(matched.id);
        }
    });
}

function _parseVideoPathMeta(filename) {
    const normalized = String(filename || "").replace(/\\/g, "/");
    const lastSlash = normalized.lastIndexOf("/");
    const folder = lastSlash >= 0 ? normalized.slice(0, lastSlash) : "";
    const base = lastSlash >= 0 ? normalized.slice(lastSlash + 1) : normalized;
    const extMatch = base.match(/\.([a-z0-9]+)$/i);
    const ext = extMatch ? extMatch[1].toUpperCase() : "";
    return { folder, ext };
}

function _createVideoListItem(v) {
    const item = document.createElement("button");
    item.type = "button";
    item.dataset.videoId = String(v.id);
    const isActive = _isVideoActive(v.id);
    item.className = `video-item ${isActive ? "active" : ""}`;
    if (isActive) item.setAttribute("aria-current", "true");

    let statusBadge = `<span class="status-badge status-unprocessed">${STATUS_LABELS.unprocessed}</span>`;
    if (v.status === "processing") {
        statusBadge = `<span class="status-badge status-processing">${Math.round((v.progress_pct || 0) * 100)}%</span>`;
    } else if (v.status === "completed") {
        statusBadge = `<span class="status-badge status-completed">${STATUS_LABELS.completed}</span>`;
    } else if (v.status === "error") {
        statusBadge = `<span class="status-badge status-error">${STATUS_LABELS.error}</span>`;
    }

    const rec = describeRecording(v.filename);
    const pathMeta = _parseVideoPathMeta(v.filename);
    const gameName = String(v.game_name || "").trim();
    const durSec = Number(v.duration_sec) || 0;
    const formatExt = pathMeta.ext;
    const folderLabel = pathMeta.folder;
    const audioNormTag = v.audio_normalized ? `<span class="meta-flag" title="Volume ajustado para o YouTube">volume ok</span>` : "";

    item.innerHTML = `
        <span class="video-item-title" title="${escapeHtml(v.filename)}">${escapeHtml(rec.title)}</span>
        <span class="video-item-meta">
            <span>${escapeHtml(rec.when || v.filename)}</span>
            ${statusBadge}
        </span>
        <span class="video-item-sub">${gameName ? `<span class="video-item-game" title="${escapeHtml(gameName)}">${escapeHtml(gameName)}</span>` : ""}${durSec > 0 ? `<span class="video-item-duration">${escapeHtml(formatDuration(durSec))}</span>` : ""}<span>${Number(v.size_gb) || 0} GB</span>${formatExt ? `<span class="video-item-format">${escapeHtml(formatExt)}</span>` : ""}${folderLabel ? `<span class="video-item-folder" title="${escapeHtml(folderLabel)}">${escapeHtml(folderLabel)}</span>` : ""}${audioNormTag}</span>
    `;
    return item;
}

function _findVideoItemSizeEl(subEl) {
    if (!subEl || !subEl.children) return null;
    for (let i = 0; i < subEl.children.length; i++) {
        const child = subEl.children[i];
        if (
            child &&
            child.classList &&
            !child.classList.contains("video-item-game") &&
            !child.classList.contains("video-item-duration") &&
            !child.classList.contains("video-item-format") &&
            !child.classList.contains("video-item-folder") &&
            !child.classList.contains("meta-flag")
        ) {
            return child;
        }
    }
    return subEl.firstElementChild || null;
}

function updateVideoListItem(item, v) {
    if (!item || !v) return;

    const isActive = _isVideoActive(v.id);
    item.classList.toggle("active", isActive);
    if (isActive) {
        if (item.getAttribute("aria-current") !== "true") {
            item.setAttribute("aria-current", "true");
        }
    } else if (item.hasAttribute("aria-current")) {
        item.removeAttribute("aria-current");
    }

    const titleEl = item.querySelector(".video-item-title");
    if (titleEl && titleEl.title !== String(v.filename || "")) {
        const rec = describeRecording(v.filename);
        titleEl.title = String(v.filename || "");
        titleEl.textContent = rec.title;
        const metaEl = item.querySelector(".video-item-meta");
        const whenEl = metaEl ? metaEl.firstElementChild : null;
        if (whenEl) {
            whenEl.textContent = rec.when || v.filename;
        }
    }

    const badge = _getVideoStatusBadgeInfo(v);
    const badgeEl = item.querySelector(".status-badge");
    if (badgeEl) {
        if (badgeEl.className !== badge.cls) {
            badgeEl.className = badge.cls;
        }
        if (badgeEl.textContent !== badge.text) {
            badgeEl.textContent = badge.text;
        }
    }

    const subEl = item.querySelector(".video-item-sub");
    if (subEl) {
        const sizeEl = _findVideoItemSizeEl(subEl);
        const sizeText = `${Number(v.size_gb) || 0} GB`;
        if (sizeEl && sizeEl.textContent !== sizeText) {
            sizeEl.textContent = sizeText;
        }

        const gameName = String(v.game_name || "").trim();
        const gameEl = subEl.querySelector(".video-item-game");
        if (gameName) {
            if (!gameEl) {
                const newGame = document.createElement("span");
                newGame.className = "video-item-game";
                newGame.title = gameName;
                newGame.textContent = gameName;
                if (typeof subEl.insertBefore === "function" && subEl.firstElementChild) {
                    subEl.insertBefore(newGame, subEl.firstElementChild);
                } else {
                    subEl.appendChild(newGame);
                }
            } else {
                if (gameEl.textContent !== gameName) gameEl.textContent = gameName;
                if (gameEl.title !== gameName) gameEl.title = gameName;
            }
        } else if (gameEl) {
            gameEl.remove();
        }

        const durSec = Number(v.duration_sec) || 0;
        const durEl = subEl.querySelector(".video-item-duration");
        if (durSec > 0) {
            const durText = formatDuration(durSec);
            if (!durEl) {
                const newDur = document.createElement("span");
                newDur.className = "video-item-duration";
                newDur.textContent = durText;
                if (typeof subEl.insertBefore === "function" && sizeEl) {
                    subEl.insertBefore(newDur, sizeEl);
                } else {
                    subEl.appendChild(newDur);
                }
            } else if (durEl.textContent !== durText) {
                durEl.textContent = durText;
            }
        } else if (durEl) {
            durEl.remove();
        }

        const flagEl = subEl.querySelector(".meta-flag");
        if (v.audio_normalized) {
            if (!flagEl) {
                const newFlag = document.createElement("span");
                newFlag.className = "meta-flag";
                newFlag.title = "Volume ajustado para o YouTube";
                newFlag.textContent = "volume ok";
                subEl.appendChild(newFlag);
            }
        } else if (flagEl) {
            flagEl.remove();
        }
    }
}

function updateVideoListRowById(videoId) {
    const list = document.getElementById("video-list");
    if (!list) return false;
    const targetId = String(videoId);
    const video = allVideos.find(v => String(v.id) === targetId);
    if (!video) return false;
    const items = list.children;
    for (let i = 0; i < items.length; i++) {
        const el = items[i];
        if (el && el.classList && el.classList.contains("video-item") && el.dataset.videoId === targetId) {
            updateVideoListItem(el, video);
            return true;
        }
    }
    return false;
}

function syncActiveVideoListSelection(prevVideoId, nextVideoId) {
    const list = document.getElementById("video-list");
    if (!list) return;
    const prevIdStr = prevVideoId !== null && prevVideoId !== undefined ? String(prevVideoId) : null;
    const nextIdStr = nextVideoId !== null && nextVideoId !== undefined ? String(nextVideoId) : null;
    const items = list.children;
    for (let i = 0; i < items.length; i++) {
        const el = items[i];
        if (!el || !el.classList || !el.classList.contains("video-item")) continue;
        const rowId = el.dataset.videoId;
        if (rowId !== prevIdStr && rowId !== nextIdStr && !el.classList.contains("active")) continue;
        const video = allVideos.find(v => String(v.id) === rowId);
        if (video) {
            updateVideoListItem(el, video);
        } else {
            const isActive = nextIdStr !== null && rowId === nextIdStr;
            el.classList.toggle("active", isActive);
            if (isActive) el.setAttribute("aria-current", "true");
            else if (el.hasAttribute("aria-current")) el.removeAttribute("aria-current");
        }
    }
}

function renderVideoList(videos) {
    const list = document.getElementById("video-list");
    if (!list) return;
    ensureVideoListClickDelegation(list);
    const matchedCount = Array.isArray(videos) ? videos.length : 0;
    updateSidebarVideoCount(matchedCount, allVideos.length);
    const hasStabilizing = stabilizingVideos.length > 0;

    if (!videos || videos.length === 0) {
        list.replaceChildren();
        if (allVideos.length > 0) {
            list.innerHTML = `
                <div class="video-list-empty" data-empty-kind="no-matches">
                    <strong>Nenhuma gravação corresponde aos filtros</strong>
                    <p>Tente outro termo de busca ou limpe os filtros ativos.</p>
                    <button type="button" id="btn-clear-sidebar-filters" class="btn-secondary btn-sm">Limpar filtros</button>
                </div>
            `;
            if (hasStabilizing && typeof list.insertBefore === "function") {
                list.insertBefore(_buildStabilizingBanner(stabilizingVideos), list.firstElementChild);
            }
            return;
        }
        const rawObsDir = (studioConfig && studioConfig.obs_dir) ? studioConfig.obs_dir : "./data/obs_recordings";
        const obsDir = escapeHtml(rawObsDir);
        list.innerHTML = `
            <div class="video-list-empty">
                <strong>Nenhuma gravação pronta ainda</strong>
                <p>Coloque arquivos .mkv, .mp4, .mov ou .ts (inclusive em subpastas) nesta pasta:</p>
                <code>${obsDir}</code>
                <button type="button" id="btn-empty-change-folder" class="btn-secondary btn-sm">Escolher outra pasta</button>
            </div>
        `;
        if (hasStabilizing && typeof list.insertBefore === "function") {
            list.insertBefore(_buildStabilizingBanner(stabilizingVideos), list.firstElementChild);
        }
        return;
    }

    const existingItems = list.children;
    if (
        !hasStabilizing &&
        existingItems.length === videos.length &&
        videos.every((v, idx) => {
            const el = existingItems[idx];
            return el && el.classList && el.classList.contains("video-item") && el.dataset.videoId === String(v.id);
        })
    ) {
        for (let i = 0; i < videos.length; i++) {
            updateVideoListItem(existingItems[i], videos[i]);
        }
        return;
    }

    const prevScroll = list.scrollTop;
    const fragment = document.createDocumentFragment();
    if (hasStabilizing) {
        fragment.appendChild(_buildStabilizingBanner(stabilizingVideos));
    }
    videos.forEach(v => {
        fragment.appendChild(_createVideoListItem(v));
    });
    list.replaceChildren(fragment);
    list.scrollTop = prevScroll;
}

function syncGameSelectorInput(gameName, sessionContext = "") {
    const inp = document.getElementById("custom-game-input");
    const ctxInp = document.getElementById("session-context-input");
    const clean = (gameName || "").trim();
    if (inp) inp.value = clean;
    if (ctxInp) ctxInp.value = (sessionContext || "").trim();
    highlightMatchingGameChip(clean);
}

function formatConsoleJobBadge(j) {
    const statusMap = {
        running: "Em andamento",
        completed: "Concluído",
        error: "Erro",
        cancelled: "Cancelado",
        interrupted: "Interrompido"
    };
    const stLabel = statusMap[j.status] || "Em execução";
    return `Processamento #${j.id}: ${stLabel}, ${formatDuration(j.elapsed_sec)}, ${j.model || j.engine}`;
}

function updateSetupSummaryBar(v) {
    const metaEl = document.getElementById("setup-summary-meta");
    if (!metaEl) return;
    const gameFromInput = (document.getElementById("custom-game-input")?.value || "").trim();
    const ctxFromInput = (document.getElementById("session-context-input")?.value || "").trim();
    const gameName = ((v && (v.game_name || (v.data && v.data.main_game))) || gameFromInput || "").trim();
    const sessionCtx = ((v && v.session_context) || ctxFromInput || "").trim();
    const parts = [];
    parts.push(gameName ? `Jogo: ${gameName}` : "Jogo não informado");
    if (sessionCtx) {
        parts.push(`Contexto: ${sessionCtx}`);
    }
    const audioNormalized = v ? Boolean(v.audio_normalized) : false;
    parts.push(audioNormalized ? "Volume ajustado" : "Volume original");
    metaEl.textContent = parts.join(" · ");
}

function setSetupExpanded(expanded) {
    const setupSection = document.getElementById("step-setup");
    const formBody = document.getElementById("setup-form-body");
    const toggleBtn = document.getElementById("btn-toggle-setup");
    const isCompleted = activeVideoStatus === "completed";
    const shouldExpand = !isCompleted || Boolean(expanded);
    isSetupExpandedForCompleted = isCompleted ? Boolean(expanded) : false;

    if (setupSection && setupSection.classList) {
        setupSection.classList.toggle("is-collapsed", isCompleted && !shouldExpand);
    }
    if (formBody) {
        formBody.style.display = shouldExpand ? "" : "none";
    }
    if (toggleBtn) {
        toggleBtn.setAttribute("aria-expanded", shouldExpand ? "true" : "false");
        toggleBtn.textContent = shouldExpand ? "Ocultar configuração" : "Reconfigurar";
    }
}

function setConsoleExpanded(expanded) {
    const consoleCard = document.getElementById("console-card");
    const consoleOut = document.getElementById("console-output");
    const toggleBtn = document.getElementById("btn-toggle-console-body");
    const open = Boolean(expanded);
    isConsoleExpanded = open;

    if (consoleCard && consoleCard.classList) {
        consoleCard.classList.toggle("is-collapsed", !open);
    }
    if (consoleOut) {
        consoleOut.style.display = open ? "block" : "none";
    }
    if (toggleBtn) {
        toggleBtn.setAttribute("aria-expanded", open ? "true" : "false");
        toggleBtn.textContent = open ? "Ocultar log" : "Mostrar log";
    }
}

function applyWorkspaceLayoutForStatus(v) {
    const isCompleted = Boolean(v && v.status === "completed");
    const setupSection = document.getElementById("step-setup");
    const summaryBar = document.getElementById("setup-summary-bar");
    const viewLogBtn = document.getElementById("btn-summary-view-log");
    const consoleCard = document.getElementById("console-card");
    const resultsContainer = document.getElementById("results-container");
    const progressContainer = document.getElementById("progress-container");

    if (setupSection && setupSection.classList) {
        setupSection.classList.toggle("has-summary", isCompleted);
    }
    if (summaryBar) {
        summaryBar.style.display = isCompleted ? "" : "none";
    }
    if (isCompleted) {
        updateSetupSummaryBar(v);
        if (viewLogBtn) {
            const hasNoJob = Object.prototype.hasOwnProperty.call(v, "latest_job") && v.latest_job === null;
            viewLogBtn.style.display = hasNoJob ? "none" : "";
        }
        setSetupExpanded(isSetupExpandedForCompleted);
    } else {
        setSetupExpanded(true);
    }

    if (
        consoleCard &&
        resultsContainer &&
        progressContainer &&
        consoleCard.parentNode &&
        typeof consoleCard.parentNode.insertBefore === "function"
    ) {
        if (isCompleted) {
            if (resultsContainer.nextSibling !== consoleCard) {
                consoleCard.parentNode.insertBefore(consoleCard, resultsContainer.nextSibling);
            }
        } else {
            if (progressContainer.nextSibling !== consoleCard) {
                consoleCard.parentNode.insertBefore(consoleCard, progressContainer.nextSibling);
            }
        }
    }
}

async function openTechnicalLog() {
    const consoleCard = document.getElementById("console-card");
    const consoleOut = document.getElementById("console-output");
    if (!consoleCard) return;

    setConsoleExpanded(true);
    if (activeVideoId && logsLoadedForVideoId !== activeVideoId) {
        if (consoleOut) consoleOut.textContent = "Carregando log...";
        await fetchVideoLogs(activeVideoId, { forceLoad: true });
    } else {
        consoleCard.style.display = "block";
    }
    if (consoleCard.style.display !== "none" && typeof scrollIntoViewRespectingMotion === "function") {
        scrollIntoViewRespectingMotion(consoleCard, { block: "start" });
    }
}

let videoPollTargetId = null;
let videoPollInFlight = false;
let videoPollGeneration = 0;

function stopVideoPolling() {
    if (pollInterval) {
        clearTimeout(pollInterval);
        pollInterval = null;
    }
    videoPollTargetId = null;
    videoPollGeneration += 1;
}

function scheduleVideoPoll(videoId, generation, delayMs = 1500) {
    if (pollInterval) {
        clearTimeout(pollInterval);
        pollInterval = null;
    }
    if (
        videoPollTargetId !== videoId ||
        videoId !== activeVideoId ||
        videoPollGeneration !== generation ||
        (typeof document !== "undefined" && document.hidden)
    ) {
        return;
    }
    pollInterval = setTimeout(() => {
        runVideoPollTick(videoId, generation);
    }, delayMs);
}

async function runVideoPollTick(videoId, generation) {
    pollInterval = null;
    if (
        videoPollTargetId !== videoId ||
        videoId !== activeVideoId ||
        videoPollGeneration !== generation ||
        (typeof document !== "undefined" && document.hidden)
    ) {
        return;
    }
    if (videoPollInFlight) return;
    videoPollInFlight = true;
    try {
        await Promise.allSettled([
            fetchVideoDetails(videoId, false),
            fetchVideoLogs(videoId),
        ]);
    } finally {
        videoPollInFlight = false;
        // Reagenda o alvo atual: se o acompanhamento foi parado e reiniciado durante a consulta,
        // o novo ciclo não pode morrer.
        if (videoPollTargetId !== null) scheduleVideoPoll(videoPollTargetId, videoPollGeneration, 1500);
    }
}

function startVideoPolling(videoId) {
    if (videoId !== activeVideoId) return;
    if (videoPollTargetId === videoId && (pollInterval !== null || videoPollInFlight)) {
        return;
    }
    videoPollTargetId = videoId;
    const gen = ++videoPollGeneration;
    scheduleVideoPoll(videoId, gen, 1500);
}

if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", () => {
        if (document.hidden) {
            if (pollInterval) {
                clearTimeout(pollInterval);
                pollInterval = null;
            }
        } else if (videoPollTargetId !== null && videoPollTargetId === activeVideoId) {
            runVideoPollTick(videoPollTargetId, videoPollGeneration);
        }
    });
}

function resetVideoScopedForms() {
    const inputIds = [
        "claude-response-input",
        "manual-cut-start",
        "manual-cut-end",
        "manual-cut-title",
    ];
    for (const id of inputIds) {
        const el = document.getElementById(id);
        if (el) el.value = "";
    }

    const feedbackIds = [
        "claude-import-feedback",
        "manual-cut-feedback",
        "rename-feedback",
    ];
    for (const id of feedbackIds) {
        if (typeof showInlineFeedback === "function") {
            showInlineFeedback(id, "");
        } else {
            const el = document.getElementById(id);
            if (el) {
                el.hidden = true;
                el.textContent = "";
            }
        }
    }

    const titleRegenStatus = document.getElementById("title-regen-status");
    if (titleRegenStatus) titleRegenStatus.textContent = "";

    if (typeof resetCutFilenamePreview === "function") {
        resetCutFilenamePreview();
    } else if (typeof updateCutFilenamePreview === "function") {
        updateCutFilenamePreview("", 0);
    }
}

async function selectVideo(videoId) {
    const prevVideoId = activeVideoId;
    const isVideoChange = String(prevVideoId ?? "") !== String(videoId ?? "");
    activeVideoId = videoId;
    activeVideoStatus = null;
    activeVideoLatestJob = undefined;
    isSetupExpandedForCompleted = false;
    isConsoleExpanded = false;
    logsLoadedForVideoId = null;
    if (isVideoChange) {
        shouldAutoSelectResultTab = true;
        resetVideoScopedForms();
    }
    revokeAllPreviewUrls();
    syncActiveVideoListSelection(prevVideoId, videoId);

    const matched = allVideos.find(v => String(v.id) === String(videoId));
    syncGameSelectorInput(matched ? matched.game_name : "", matched ? matched.session_context : "");

    document.getElementById("empty-state").style.display = "none";
    document.getElementById("video-workspace").style.display = "block";

    stopVideoPolling();
    if (typeof resetBatchCutState === "function") resetBatchCutState();
    if (typeof resetThumbnailState === "function") resetThumbnailState();

    lastRawLogText = "";
    const initialStatus = matched ? matched.status : null;
    const shouldPrefetchLogs = initialStatus === "processing" || initialStatus === "error";
    const shouldPrefetchMosaics = initialStatus === "completed" && typeof refreshMosaicFiles === "function";
    _mosaicsPrefetchedForVideoId = shouldPrefetchMosaics ? videoId : null;

    const initialWave = [fetchVideoDetails(videoId, true)];
    if (typeof refreshTokenEstimate === "function") {
        initialWave.push(refreshTokenEstimate());
    }
    if (shouldPrefetchLogs) {
        initialWave.push(fetchVideoLogs(videoId, { forceLoad: true }));
    }
    if (shouldPrefetchMosaics) {
        initialWave.push(refreshMosaicFiles(videoId));
    }
    await Promise.allSettled(initialWave);
    if (String(_mosaicsPrefetchedForVideoId) === String(videoId)) {
        _mosaicsPrefetchedForVideoId = null;
    }
    if (videoId !== activeVideoId) return;
    if (!shouldPrefetchLogs) {
        await fetchVideoLogs(videoId);
    }
    if (videoId !== activeVideoId) return;
    if (typeof syncActiveBatchCut === "function") syncActiveBatchCut();
}

async function fetchVideoLogs(videoId, options = {}) {
    if (videoId !== activeVideoId) return;
    const forceLoad = Boolean(options && options.forceLoad);
    const consoleCard = document.getElementById("console-card");
    const consoleOut = document.getElementById("console-output");
    const jobBadge = document.getElementById("console-job-badge");
    const autoScrollEl = document.getElementById("chk-autoscroll");
    const autoScroll = Boolean(autoScrollEl && autoScrollEl.checked);
    const viewLogBtn = document.getElementById("btn-summary-view-log");

    const shouldLoadLines = Boolean(
        forceLoad ||
        isConsoleExpanded ||
        activeVideoStatus === "processing" ||
        activeVideoStatus === "error"
    );

    if (!shouldLoadLines && activeVideoStatus === "completed") {
        if (activeVideoLatestJob) {
            if (consoleCard) consoleCard.style.display = "block";
            if (viewLogBtn) viewLogBtn.style.display = "";
            if (jobBadge) jobBadge.innerText = formatConsoleJobBadge(activeVideoLatestJob);
            setConsoleExpanded(false);
            if (consoleOut && logsLoadedForVideoId !== videoId) {
                consoleOut.textContent = "Clique em “Mostrar log” para carregar o log técnico.";
            }
            return;
        }
        if (activeVideoLatestJob === null) {
            if (consoleCard) consoleCard.style.display = "none";
            if (viewLogBtn) viewLogBtn.style.display = "none";
            return;
        }
    }

    try {
        const tailParam = shouldLoadLines ? 250 : 1;
        const d = await apiJson(`/api/logs/video/${videoId}?tail=${tailParam}`);
        if (videoId !== activeVideoId) return;
        if (_videoLogsLoadFailed) {
            _videoLogsLoadFailed = false;
            if (typeof dismissToast === "function") dismissToast("load-error-video-logs");
        }
        if (!d.has_job) {
            if (consoleCard) consoleCard.style.display = "none";
            if (viewLogBtn && activeVideoStatus === "completed") viewLogBtn.style.display = "none";
            return;
        }

        if (consoleCard) consoleCard.style.display = "block";
        if (viewLogBtn && activeVideoStatus === "completed") viewLogBtn.style.display = "";
        if (d.job) {
            activeVideoLatestJob = d.job;
            if (jobBadge) jobBadge.innerText = formatConsoleJobBadge(d.job);
        }

        if (!shouldLoadLines) {
            setConsoleExpanded(false);
            if (consoleOut && logsLoadedForVideoId !== videoId) {
                consoleOut.textContent = "Clique em “Mostrar log” para carregar o log técnico.";
            }
            return;
        }

        const nextLogText = d.log_text || "";
        if (nextLogText !== lastRawLogText || logsLoadedForVideoId !== videoId) {
            lastRawLogText = nextLogText;
            logsLoadedForVideoId = videoId;
            if (consoleOut) {
                consoleOut.innerHTML = colorizeLogHtml(lastRawLogText);
                if (autoScroll) {
                    consoleOut.scrollTop = consoleOut.scrollHeight;
                }
            }
        }
    } catch (e) {
        if (e && e.status) return;
        console.error("Erro ao ler logs:", e);
        if (videoId === activeVideoId) {
            _videoLogsLoadFailed = true;
            reportLoadError("video-logs", "os logs do processamento", () => fetchVideoLogs(videoId));
        }
    }
}

function _syncFetchedVideo(v, includeData) {
    const prevStatus = activeVideoStatus;
    activeVideoStatus = v.status;
    activeVideoLatestJob = Object.prototype.hasOwnProperty.call(v, "latest_job") ? v.latest_job : undefined;
    if (prevStatus === "processing" && v.status === "completed") {
        isSetupExpandedForCompleted = false;
        isConsoleExpanded = false;
        shouldAutoSelectResultTab = true;
    }

    // Sincronizar item na barra lateral sem recarregar tudo
    const idx = allVideos.findIndex(item => String(item.id) === String(v.id));
    if (idx !== -1) {
        allVideos[idx] = { ...allVideos[idx], ...v };
        updateVideoListRowById(v.id);
    }

    if (includeData) {
        syncGameSelectorInput(v.game_name || "", v.session_context || "");
    }
}

function _renderActiveVideoHeader(v) {
    const rec = describeRecording(v.filename);
    const statusCls = { completed: "status-completed", processing: "status-processing", error: "status-error" }[v.status] || "status-unprocessed";
    const facts = [`${Number(v.size_gb) || 0} GB`];
    if (v.srt_path) facts.push("legenda pronta");
    facts.push(v.audio_normalized ? "volume ajustado para o YouTube" : "volume original do OBS");
    if (rec.title !== v.filename) facts.push(`arquivo: ${v.filename}`);
    document.getElementById("active-video-header").innerHTML = `
        <h2 title="${escapeHtml(v.filename)}">${escapeHtml(rec.title)}</h2>
        <div class="active-video-meta">
            <span class="status-badge ${statusCls}">${escapeHtml(STATUS_LABELS[v.status] || v.status)}</span>
            <span>${escapeHtml([rec.when, ...facts].filter(Boolean).join(", "))}</span>
        </div>
    `;

    const normHint = document.getElementById("normalize-on-process-hint");
    if (normHint) {
        normHint.innerHTML = v.audio_normalized
            ? `<span class="text-ok">Este vídeo já está com o volume ajustado. Essa etapa será pulada.</span>`
            : "";
    }

    const btnRemoveBackup = document.getElementById("btn-remove-audio-backup");
    if (btnRemoveBackup) {
        btnRemoveBackup.style.display = (v.audio_normalized && v.status !== "processing") ? "inline-flex" : "none";
    }
}

function _renderProgressDetails(v) {
    const pMsg = v.progress_msg || "Processando...";
    document.getElementById("progress-msg").innerText = pMsg;
    const btnResumePaused = document.getElementById("btn-resume-paused");
    if (btnResumePaused) {
        btnResumePaused.style.display = pMsg.startsWith("⏸️ Pausado") ? "inline-flex" : "none";
    }
    const hasPct = typeof v.progress_pct === "number" && Number.isFinite(v.progress_pct);
    const pct = hasPct ? Math.max(0, Math.min(100, Math.round(v.progress_pct * 100))) : 0;
    document.getElementById("progress-pct").innerText = hasPct ? `${pct}%` : "...";
    const progressBar = document.getElementById("progress-bar");
    if (progressBar) {
        if (hasPct) progressBar.value = pct;
        else progressBar.removeAttribute("value");
    }

    const progressMeta = document.getElementById("progress-meta");
    if (progressMeta) {
        if (v.latest_job) {
            const isPaused = pMsg.startsWith("⏸️ Pausado");
            const etaText = !isPaused && typeof formatEta === "function" ? formatEta(v.latest_job.eta_sec) : "";
            const etaSuffix = etaText ? ` • Restam ${etaText}` : "";
            progressMeta.innerText = `(Execução #${v.latest_job.id} • Tempo: ${formatDuration(v.latest_job.elapsed_sec)}${etaSuffix})`;
        } else {
            progressMeta.innerText = "";
        }
    }
}

function _clearErrorContainer() {
    const titleEl = document.getElementById("error-title");
    const msgEl = document.getElementById("error-msg");
    const todoEl = document.getElementById("error-todo");
    const techEl = document.getElementById("error-tech");
    const techTextEl = document.getElementById("error-tech-text");
    const ctxWrap = document.getElementById("error-contextual-actions");
    if (titleEl) titleEl.innerText = "";
    if (msgEl) msgEl.innerText = "";
    if (todoEl) {
        todoEl.innerText = "";
        todoEl.hidden = true;
    }
    if (techTextEl) techTextEl.innerText = "";
    if (techEl) techEl.hidden = true;
    if (ctxWrap && typeof ctxWrap.replaceChildren === "function") ctxWrap.replaceChildren();
}

function _hideErrorContainer(errorContainer) {
    if (!errorContainer) return;
    if (typeof revealLiveRegion === "function") {
        revealLiveRegion(errorContainer, null, {
            role: "alert",
            hideMode: "display",
            clear: _clearErrorContainer,
        });
    } else {
        errorContainer.style.display = "none";
    }
}

function _showErrorContainer(errorContainer, title, v) {
    if (!errorContainer) return;
    if (typeof revealLiveRegion === "function") {
        revealLiveRegion(errorContainer, () => showFriendlyError(title, v), {
            role: "alert",
            hideMode: "display",
            display: "block",
            clear: _clearErrorContainer,
        });
    } else {
        errorContainer.style.display = "block";
        showFriendlyError(title, v);
    }
}

function _renderProcessingState(v) {
    const progressContainer = document.getElementById("progress-container");
    const resultsContainer = document.getElementById("results-container");
    const errorContainer = document.getElementById("error-container");
    const btnStart = document.getElementById("btn-start-process");
    const btnNormAudio = document.getElementById("btn-normalize-audio");
    const btnReanalyze = document.getElementById("btn-reanalyze-ai");
    const btnReset = document.getElementById("btn-reset-process");

    progressContainer.style.display = "block";
    resultsContainer.style.display = "none";
    _hideErrorContainer(errorContainer);

    btnStart.disabled = true;
    btnStart.innerText = "Processando...";
    if (btnNormAudio) {
        btnNormAudio.disabled = true;
    }
    btnReanalyze.style.display = "none";

    btnReset.style.display = "inline-block";
    btnReset.className = "btn-secondary btn-danger";
    btnReset.innerText = "Cancelar processamento";
    _renderProgressDetails(v);

    // Expandir console automaticamente durante execução
    shouldAutoSelectResultTab = false;
    setConsoleExpanded(true);
}

function _renderIdleButtons(v) {
    const btnStart = document.getElementById("btn-start-process");
    const btnNormAudio = document.getElementById("btn-normalize-audio");
    const btnReset = document.getElementById("btn-reset-process");
    btnStart.disabled = false;
    btnStart.innerText = v.status === "completed" ? "Processar de novo" : "Processar vídeo";
    if (btnNormAudio) {
        if (v.audio_normalized) {
            btnNormAudio.disabled = true;
            btnNormAudio.innerText = "Volume já ajustado";
            btnNormAudio.style.opacity = "0.75";
        } else {
            btnNormAudio.disabled = false;
            btnNormAudio.innerText = "Ajustar volume deste vídeo";
            btnNormAudio.style.opacity = "1";
        }
    }
    btnReset.className = "btn-secondary";
    btnReset.innerText = "Reiniciar";
}

function _renderIdleState(v) {
    const progressContainer = document.getElementById("progress-container");
    const resultsContainer = document.getElementById("results-container");
    const errorContainer = document.getElementById("error-container");
    const btnReanalyze = document.getElementById("btn-reanalyze-ai");
    const btnReset = document.getElementById("btn-reset-process");
    _renderIdleButtons(v);

    if (v.status === "completed") {
        progressContainer.style.display = "none";
        _hideErrorContainer(errorContainer);
        resultsContainer.style.display = "block";
        btnReanalyze.style.display = "inline-block";
        btnReset.style.display = "inline-block";
        setConsoleExpanded(isConsoleExpanded);
        applyWorkspaceLayoutForStatus(v);
        renderCompletedVideo(v);
    } else if (v.status === "error") {
        shouldAutoSelectResultTab = false;
        progressContainer.style.display = "none";
        resultsContainer.style.display = "none";
        btnReanalyze.style.display = v.has_video_data ? "inline-block" : "none";
        btnReset.style.display = "inline-block";
        _showErrorContainer(errorContainer, "O processamento falhou:", v);
        setConsoleExpanded(true);
        applyWorkspaceLayoutForStatus(v);
    } else {
        // unprocessed
        shouldAutoSelectResultTab = false;
        progressContainer.style.display = "none";
        resultsContainer.style.display = "none";
        btnReanalyze.style.display = "none";
        btnReset.style.display = "none";

        if (v.progress_msg && v.progress_msg.includes("interrompido")) {
            _showErrorContainer(errorContainer, "O processamento anterior foi interrompido:", v);
        } else {
            _hideErrorContainer(errorContainer);
        }
        applyWorkspaceLayoutForStatus(v);
    }
}

async function _finishVideoPolling(videoId) {
    if (videoPollTargetId !== null || pollInterval !== null) {
        stopVideoPolling();
        await Promise.allSettled([
            fetchVideoLogs(videoId),
            pollServerStatus(),
            loadGameHistory(),
        ]);
        if (videoId !== activeVideoId) return false;
    }
    return true;
}

async function fetchVideoDetails(videoId, includeData = true) {
    if (videoId !== activeVideoId) return;
    try {
        const v = await apiJson(`/api/video/${videoId}?include_data=${includeData ? "1" : "0"}`);
        if (videoId !== activeVideoId) return;
        if (_videoDetailsLoadFailed) {
            _videoDetailsLoadFailed = false;
            if (typeof dismissToast === "function") dismissToast("load-error-video-details");
        }

        // Se estávamos em polling leve (includeData=false) e o vídeo acabou de concluir, busca os dados completos uma vez
        if (!includeData && v.status === "completed") {
            return fetchVideoDetails(videoId, true);
        }

        _syncFetchedVideo(v, includeData);
        _renderActiveVideoHeader(v);

        if (v.status === "processing") {
            _renderProcessingState(v);
            startVideoPolling(videoId);
            applyWorkspaceLayoutForStatus(v);
        } else {
            if (!(await _finishVideoPolling(videoId))) return;
            _renderIdleState(v);
        }
    } catch (e) {
        if (e && e.status) return;
        console.error("Erro ao obter detalhes:", e);
        if (videoId === activeVideoId) {
            _videoDetailsLoadFailed = true;
            reportLoadError("video-details", "os detalhes do vídeo", () => fetchVideoDetails(videoId, includeData));
        }
    }
}

function renderCompletedVideo(v) {
    const data = v.data || {};
    revokeAllPreviewUrls();

    // Aviso de IA caso o SRT tenha dado certo mas a nuvem tenha falhado
    const warnBox = document.getElementById("ai-warning-box");
    const warnText = document.getElementById("ai-warning-text");
    if (warnBox) {
        if (data.ai_warning) {
            if (typeof revealLiveRegion === "function") {
                revealLiveRegion(warnBox, () => {
                    if (warnText) warnText.innerText = data.ai_warning;
                }, {
                    role: "alert",
                    hideMode: "display",
                    display: "block",
                    clear: () => { if (warnText) warnText.innerText = ""; },
                });
            } else {
                warnBox.style.display = "block";
                if (warnText) warnText.innerText = data.ai_warning;
            }
        } else if (typeof revealLiveRegion === "function") {
            revealLiveRegion(warnBox, null, {
                role: "alert",
                hideMode: "display",
                clear: () => { if (warnText) warnText.innerText = ""; },
            });
        } else {
            warnBox.style.display = "none";
        }
    }

    // Jogos detectados (Jogo Principal + Outros Jogos)
    const gamesCard = document.getElementById("games-summary-card");
    const mainGameEl = document.getElementById("detected-main-game");
    const otherWrap = document.getElementById("detected-other-games-wrap");
    const otherList = document.getElementById("detected-other-games-list");
    const mainGame = (data.main_game || v.game_name || "").trim();
    const otherGames = Array.isArray(data.other_games) ? data.other_games.filter(g => g && g.trim()) : [];
    if (gamesCard && mainGameEl) {
        if (mainGame || otherGames.length > 0) {
            gamesCard.style.display = "block";
            mainGameEl.textContent = mainGame || "Gameplay";
            if (otherWrap && otherList) {
                if (otherGames.length > 0) {
                    otherWrap.style.display = "inline";
                    otherList.innerHTML = otherGames
                        .map(g => `<span class="topic-tag">${escapeHtml(g)}</span>`)
                        .join("");
                } else {
                    otherWrap.style.display = "none";
                    otherList.replaceChildren();
                }
            }
        } else {
            gamesCard.style.display = "none";
        }
    }

    // Mosaico
    const mosaicImg = document.getElementById("mosaic-img");
    if (v.mosaic_path) {
        mosaicImg.src = `${v.mosaic_path}?t=${Math.floor(v.mtime || Date.now())}`;
        mosaicImg.style.display = "block";
    } else {
        mosaicImg.removeAttribute("src");
        mosaicImg.style.display = "none";
    }

    // Títulos
    const titlesList = document.getElementById("title-options-list");
    titlesList.replaceChildren();
    (data.title_options || []).forEach((t, i) => {
        const styleLabel = (typeof TITLE_STYLE_LABELS !== "undefined" && TITLE_STYLE_LABELS[i]) || "";
        const titleText = t == null ? "" : String(t);
        const item = createRadioActionRow({
            idPrefix: "title-option",
            name: "title-option",
            value: titleText,
            checked: i === 0,
            labelText: titleText,
            badgeText: styleLabel,
            badgeClass: "title-style-tag",
            rowClass: "title-option-item",
            textClass: "title-option-text",
            actionsClass: "title-option-actions",
            actions: [
                {
                    label: "Mais curto",
                    className: "btn-secondary btn-sm",
                    title: "Pede à IA uma versão mais curta deste título",
                    ariaLabel: `Mais curto: ${titleText}`,
                    dataset: { titleAction: "shorter", titleIndex: i },
                },
                {
                    label: "Outro tom",
                    className: "btn-secondary btn-sm",
                    title: "Pede à IA um título novo, com outro tom",
                    ariaLabel: `Outro tom: ${titleText}`,
                    dataset: { titleAction: "other_tone", titleIndex: i },
                },
            ],
            onChange: () => {
                const input = document.getElementById("custom-title-input");
                if (input) {
                    input.value = titleText;
                    input.dispatchEvent(new Event("input", { bubbles: true }));
                }
            },
        });
        if (item) {
            titlesList.appendChild(item.row);
        }
    });
    const titleInput = document.getElementById("custom-title-input");
    if (titleInput) {
        titleInput.value = (data.title_options || []).length > 0 ? data.title_options[0] : "";
    }

    const cachedVideo = allVideos.find(item => item.id === v.id);
    if (cachedVideo && data.video_info && typeof data.video_info === "object") {
        cachedVideo.video_info = data.video_info;
    }

    activeKnownFriends = Array.isArray(v.known_friends) ? v.known_friends : [];
    renderSpeakers(v.id, data, activeKnownFriends);
    renderHighlights(v.id, data.highlights || [], v.duration_sec || 0, data.video_info?.fps || 0);
    renderChapters(data.chapters || []);
    renderTopics(data.topics || []);
    transcriptEdits = v.transcript_edits || {};
    showGlossarySuggestions([]);
    setupTranscriptExplorer(data.segments || []);

    if (typeof renderPublishPack === "function") renderPublishPack(data);
    if (typeof refreshMetadataValidation === "function") refreshMetadataValidation(v.id);
    if (typeof refreshMosaicFiles === "function") {
        if (String(_mosaicsPrefetchedForVideoId) === String(v.id)) {
            _mosaicsPrefetchedForVideoId = null;
        } else {
            refreshMosaicFiles(v.id);
        }
    }
    if (typeof renderThumbnails === "function") renderThumbnails(data.thumbnails || { frames: [], texts: [] });
    if (shouldAutoSelectResultTab) {
        shouldAutoSelectResultTab = false;
        if (typeof window !== "undefined" && typeof window.BanidoGuide?.selectNextActionableTab === "function") {
            window.BanidoGuide.selectNextActionableTab();
        }
    }
}

// Mostra o erro em linguagem simples (o que houve + o que fazer) e guarda o texto original em "Detalhes técnicos".
function showFriendlyError(title, v) {
    const info = v.error_info;
    const todo = document.getElementById("error-todo");
    const tech = document.getElementById("error-tech");
    const ctxWrap = document.getElementById("error-contextual-actions");
    const btnRetryNow = document.getElementById("btn-retry-now");
    if (ctxWrap) ctxWrap.replaceChildren();
    if (btnRetryNow) btnRetryNow.className = "btn-primary";
    document.getElementById("error-title").innerText = title;
    if (!info) {
        document.getElementById("error-msg").innerText = v.progress_msg || "Ocorreu um erro durante o processamento.";
        todo.hidden = true;
        tech.hidden = true;
        return;
    }
    document.getElementById("error-msg").innerText = info.what;
    todo.innerText = "O que fazer agora: " + info.todo + (info.report && !info.todo.includes("Relatar um problema") ? " Se não resolver, clique em “Relatar um problema”." : "");
    todo.hidden = false;
    document.getElementById("error-tech-text").innerText = info.technical || v.progress_msg || "";
    tech.hidden = !(info.technical || v.progress_msg);

    if (!ctxWrap) return;
    const code = info.code || "";
    const canReanalyzeAi = Boolean(v && v.has_video_data);

    if (canReanalyzeAi && (code === "limite_ia" || code === "resposta_ia_invalida" || code === "chave_ia_ausente")) {
        const btnAi = document.createElement("button");
        btnAi.type = "button";
        btnAi.id = "btn-err-reanalyze-ai";
        btnAi.className = "btn-primary";
        btnAi.textContent = "Re-analisar só com IA";
        btnAi.addEventListener("click", () => {
            if (typeof reanalyzeAiOnly === "function") reanalyzeAiOnly();
        });
        ctxWrap.appendChild(btnAi);
        if (btnRetryNow) btnRetryNow.className = "btn-secondary";
    }

    if (code === "chave_ia_invalida" || code === "chave_ia_ausente" || code === "limite_ia") {
        const btnSettings = document.createElement("button");
        btnSettings.type = "button";
        btnSettings.id = "btn-err-open-settings";
        btnSettings.className = "btn-secondary";
        btnSettings.textContent = "Abrir configurações";
        btnSettings.addEventListener("click", () => {
            if (typeof window.BanidoSettings?.open === "function") {
                window.BanidoSettings.open("general");
            } else if (typeof openSettingsModal === "function") {
                openSettingsModal("general");
            }
        });
        ctxWrap.appendChild(btnSettings);
    }
}
