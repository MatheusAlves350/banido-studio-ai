let allVideos = [];
let activeVideoId = null;
let pollInterval = null;
let statusHeartbeat = null;
let activeHistoryJobId = null;
let lastRawLogText = "";
let isBatchAudioRunning = false;
let wasBatchAudioRunning = false;
let gameHistory = [];
let activeSegments = [];
let activeKnownFriends = [];
let activePreviewUrls = [];
let separateTracksServerDefault = null;
let studioConfig = {
    host_name: "Host",
    group_name: "Banido Studio",
    base_dir: "data",
    obs_dir: "obs_recordings",
    clips_dir: "Cortes",
    voice_bank_dir: "vozes_amigos",
    temp_dir: "temp",
    gpu: ""
};

function revokeAllPreviewUrls() {
    if (typeof resetTranscriptAudioPlayer === "function") {
        resetTranscriptAudioPlayer();
    }
    while (activePreviewUrls.length > 0) {
        const u = activePreviewUrls.pop();
        try {
            URL.revokeObjectURL(u);
        } catch (_) { /* URL já revogada */ }
    }
}

// Listas preenchidas por GET /api/models/{provider} (fonte única no servidor: app/model_catalog.py).
let GOOGLE_MODELS = [];
let NVIDIA_MODELS = [];

function fillModelSelect(select, models, selected) {
    if (!select) return;
    select.replaceChildren();
    models.forEach(m => {
        const opt = document.createElement("option");
        opt.value = m.value;
        opt.textContent = m.label;
        select.appendChild(opt);
    });
    if (models.length) {
        select.value = models.some(m => m.value === selected) ? selected : models[0].value;
    }
}

async function loadModelCatalog(refresh = false) {
    const q = refresh ? "?refresh=true" : "";
    const [g, n] = await Promise.all([
        apiJson(`/api/models/gemini${q}`).catch((e) => { console.error("Erro ao carregar modelos Gemini:", e); return null; }),
        apiJson(`/api/models/nvidia${q}`).catch((e) => { console.error("Erro ao carregar modelos NVIDIA:", e); return null; })
    ]);
    if (!g && !n && typeof reportLoadError === "function") {
        reportLoadError("models", "a lista de modelos de IA", () => loadModelCatalog(true));
    } else if ((g || n) && typeof dismissToast === "function") {
        dismissToast("load-error-models");
    }
    if (g && Array.isArray(g.models)) GOOGLE_MODELS = g.models;
    if (n && Array.isArray(n.models)) NVIDIA_MODELS = n.models;
    fillModelSelect(document.getElementById("select-google-default-model"), GOOGLE_MODELS);
    fillModelSelect(document.getElementById("select-nvidia-default-model"), NVIDIA_MODELS);
}

let statusHeartbeatActive = false;

function stopStatusHeartbeat() {
    if (statusHeartbeat) {
        clearTimeout(statusHeartbeat);
        statusHeartbeat = null;
    }
}

function scheduleStatusHeartbeat(delayMs = 3000) {
    stopStatusHeartbeat();
    if (!statusHeartbeatActive || (typeof document !== "undefined" && document.hidden)) return;
    statusHeartbeat = setTimeout(runStatusHeartbeat, delayMs);
}

async function runStatusHeartbeat() {
    stopStatusHeartbeat();
    if (!statusHeartbeatActive || (typeof document !== "undefined" && document.hidden)) return;
    try {
        await pollServerStatus();
    } finally {
        scheduleStatusHeartbeat(3000);
    }
}

if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    document.addEventListener("visibilitychange", () => {
        if (!statusHeartbeatActive) return;
        if (document.hidden) {
            stopStatusHeartbeat();
        } else {
            runStatusHeartbeat();
        }
    });

    document.addEventListener("DOMContentLoaded", () => {
        setupEventListeners();
        loadSettings(true);
        loadGameHistory();
        loadVideos(true);
        if (typeof syncActiveBatchCut === "function") {
            syncActiveBatchCut();
        }
        statusHeartbeatActive = true;
        if (!document.hidden) {
            runStatusHeartbeat();
        }
    });
}

