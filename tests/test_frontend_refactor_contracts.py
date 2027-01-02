"""Contratos comportamentais e estruturais das funções decompostas do frontend.

Cobre:
- Métricas de tamanho (< 60 linhas) e aninhamento (<= 3) das funções orquestradoras
  em events.js, clip_preview.js e videos.js.
- Persistência declarativa dos 4 checkboxes e handlers de capítulos em events.js.
- Controle de sequência (loadSeq), revogação de Object URLs e fechamento em clip_preview.js.
- Ciclo de polling (pollInterval/pollInFlight), recarga completa e estados em videos.js.
"""

import json
import re
import subprocess
from pathlib import Path

JS_DIR = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


def _run_node(script: str) -> dict:
    proc = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert proc.returncode == 0, f"Node falhou:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _extract_function_source(src: str, func_name: str) -> str:
    match = re.search(rf"^(?:async\s+)?function\s+{re.escape(func_name)}\b", src, flags=re.M)
    assert match is not None, f"Função {func_name} não encontrada"
    start = match.start()
    paren_start = src.index("(", match.end())
    p_depth = 0
    in_str: str | None = None
    j = paren_start
    while j < len(src):
        ch = src[j]
        if in_str:
            if ch == "\\":
                j += 2
                continue
            if ch == in_str:
                in_str = None
        else:
            if ch in ("'", '"', "`"):
                in_str = ch
            elif ch == "(":
                p_depth += 1
            elif ch == ")":
                p_depth -= 1
                if p_depth == 0:
                    break
        j += 1
    brace_start = src.index("{", j + 1)
    depth = 0
    in_str = None
    i = brace_start
    while i < len(src):
        ch = src[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
        else:
            if ch in ("'", '"', "`"):
                in_str = ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return src[start : i + 1]
        i += 1
    raise AssertionError(f"Chave de fechamento não encontrada para {func_name}")


def _max_block_nesting(func_src: str) -> int:
    brace_start = func_src.index("{")
    depth = 0
    max_depth = 0
    in_str: str | None = None
    i = brace_start
    while i < len(func_src):
        ch = func_src[i]
        if in_str:
            if ch == "\\":
                i += 2
                continue
            if ch == in_str:
                in_str = None
        else:
            if ch in ("'", '"', "`"):
                in_str = ch
            elif ch == "{":
                depth += 1
                max_depth = max(max_depth, depth - 1)
            elif ch == "}":
                depth -= 1
        i += 1
    return max_depth


def test_funcoes_orquestradoras_respeitam_limite_de_linhas_e_aninhamento():
    alvos = [
        ("events.js", "setupEventListeners"),
        ("clip_preview.js", "openClipPreview"),
        ("videos.js", "fetchVideoDetails"),
    ]
    for filename, func_name in alvos:
        src = (JS_DIR / filename).read_text(encoding="utf-8")
        body = _extract_function_source(src, func_name)
        lines = len(body.splitlines())
        nesting = _max_block_nesting(body)
        assert lines < 60, f"{filename}:{func_name} tem {lines} linhas (limite < 60)"
        assert nesting <= 3, f"{filename}:{func_name} tem aninhamento {nesting} (limite <= 3)"


def test_events_checkboxes_persistidos_e_handlers_de_capitulos():
    events_js = (JS_DIR / "events.js").read_text(encoding="utf-8")
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    script = (
        r"""
        global.window = global;
        const listeners = new Map();
        const elements = new Map();
        const makeEl = (id) => ({
            id,
            value: "",
            checked: id === "chk-separate-tracks",
            type: "password",
            style: {},
            textContent: "",
            innerText: "",
            classList: {
                _s: new Set(),
                toggle(c, f) { if (f) this._s.add(c); else this._s.delete(c); },
                contains(c) { return this._s.has(c); },
            },
            setAttribute() {},
            addEventListener(type, fn) {
                if (!listeners.has(id)) listeners.set(id, {});
                listeners.get(id)[type] = fn;
            },
        });
        global.document = {
            getElementById(id) {
                if (!elements.has(id)) elements.set(id, makeEl(id));
                return elements.get(id);
            },
        };
        const store = new Map([
            ["banido_normalize_on_process", "1"],
            ["banido_exact_cut", "0"],
        ]);
        global.localStorage = {
            getItem: (k) => (store.has(k) ? store.get(k) : null),
            setItem: (k, v) => { store.set(k, String(v)); },
        };
        for (const fn of [
            "setupBatchCutBar", "loadVideos", "filterVideos", "highlightMatchingGameChip",
            "saveVideoGameAndContext", "exportManualCut", "previewManualCut",
            "renderTranscriptResults", "scheduleTranscriptSearchRender",
            "updateActiveModelDropdown", "rebuildVoiceBank", "openVoiceCleanupModal",
            "closeVoiceCleanupModal", "refreshVoiceCleanupPreview", "executeFriendVoiceCleanup",
            "startProcessing", "normalizeVideoAudio", "removeVideoAudioBackup",
            "resumePausedProcessing", "toggleBatchAudioNormalize", "reanalyzeAiOnly",
            "resetProcessing", "clearSavedApiKey", "scrollIntoViewRespectingMotion",
            "applyRename", "embedChaptersIntoMkv", "copyClaudePrompt", "importClaudeResponse",
            "openHistoryModal", "loadHistoryList", "closeDialog", "loadSettings",
            "openDialogModal", "saveSettings", "testGoogleKey", "testNvidiaKey",
        ]) {
            global[fn] = () => {};
        }
        const sessionStore = new Map();
        global.sessionStorage = {
            getItem: (k) => (sessionStore.has(k) ? sessionStore.get(k) : null),
            setItem: (k, v) => { sessionStore.set(k, String(v)); },
            removeItem: (k) => { sessionStore.delete(k); },
        };
        global.activeVideoId = 42;
        const copied = [];
        const toasts = [];
        global.copyWithFeedback = async (btn, text, opts) => { copied.push({ text, opts }); };
        global.showToast = (msg, opts) => { toasts.push({ msg, opts }); };
        global.fetch = async (url, init = {}) => {
            if (url === "/api/chapters/text/42") {
                return { ok: true, status: 200, json: async () => ({ text: "00:00 Intro", warning: "curto" }) };
            }
            if (url === "/api/chapters/export/42" && init.method === "POST") {
                return { ok: true, status: 200, json: async () => ({ path: "/tmp/cap.txt", warning: "" }) };
            }
            return { ok: false, status: 500, json: async () => ({ detail: "erro" }) };
        };
        """
        + "\n"
        + api_js
        + "\n"
        + events_js
        + r"""
        (async () => {
            setupEventListeners();
            const initialChecked = {
                norm: document.getElementById("chk-normalize-on-process").checked,
                sep: document.getElementById("chk-separate-tracks").checked,
                keep: document.getElementById("chk-keep-all-tracks").checked,
                exact: document.getElementById("chk-exact-cut").checked,
            };

            document.getElementById("chk-separate-tracks").checked = false;
            listeners.get("chk-separate-tracks").change();
            document.getElementById("chk-keep-all-tracks").checked = true;
            listeners.get("chk-keep-all-tracks").change();

            await listeners.get("btn-copy-chapters").click({ currentTarget: document.getElementById("btn-copy-chapters") });
            await listeners.get("btn-save-chapters-txt").click();

            console.log(JSON.stringify({
                initialChecked,
                savedSep: sessionStore.get("banido_separate_tracks_override"),
                savedKeep: store.get("banido_keep_all_tracks"),
                copied,
                toasts,
            }));
        })();
        """
    )
    out = _run_node(script)
    assert out["initialChecked"] == {"norm": True, "sep": True, "keep": False, "exact": False}
    assert out["savedSep"] == "0"
    assert out["savedKeep"] == "1"
    assert out["copied"] == [
        {"text": "00:00 Intro", "opts": {"okLabel": "Capítulos copiados!", "extraNote": "Atenção: curto"}}
    ]
    assert out["toasts"] == [{"msg": "Arquivo salvo em: /tmp/cap.txt", "opts": {"kind": "ok", "persistent": True}}]


def test_clip_preview_loadseq_descarta_resposta_antiga_e_libera_video():
    clip_preview_js = (JS_DIR / "clip_preview.js").read_text(encoding="utf-8")
    script = (
        r"""
        class FakeEl {
            constructor(tag) {
                this.tagName = tag.toUpperCase();
                this.children = [];
                this.attrs = {};
                this.style = {};
                this.listeners = {};
                this.className = "";
                this.textContent = "";
                this.disabled = false;
                this.open = false;
                this.src = "";
                this.currentTime = 0;
                this.duration = 20;
                this.removed = false;
            }
            setAttribute(k, v) { this.attrs[k] = String(v); }
            addEventListener(type, fn) {
                (this.listeners[type] ||= []).push(fn);
            }
            dispatch(type) {
                (this.listeners[type] || []).forEach(fn => fn());
            }
            append(...items) { this.children.push(...items); }
            appendChild(item) { this.children.push(item); return item; }
            prepend(item) { this.children.unshift(item); }
            replaceChildren(...items) { this.children = [...items]; }
            remove() { this.removed = true; }
            play() { return Promise.resolve(); }
            pause() {}
            load() {}
            removeAttribute(k) { delete this.attrs[k]; if (k === "src") this.src = ""; }
        }
        const bodyChildren = [];
        global.document = {
            createElement: (tag) => new FakeEl(tag),
            body: { appendChild: (el) => { bodyChildren.push(el); return el; } },
        };
        global.openDialogModal = (dlg) => { dlg.open = true; };
        global.closeDialog = (dlg) => { dlg.open = false; dlg.dispatch("close"); };
        global.formatSecondsToHHMMSS = (s) => `00:${String(Math.floor(s)).padStart(2, "0")}`;
        global.activeSegments = [{ start: 10, end: 15, speaker: "Host", text: "teste" }];

        const pendingFetches = [];
        global.fetch = (url) => new Promise((resolve) => {
            pendingFetches.push({
                url,
                resolveOk: () => resolve({ ok: true, status: 206, headers: { get: () => null } }),
            });
        });
        """
        + "\n"
        + clip_preview_js
        + r"""
        (async () => {
            let applied = null;
            openClipPreview({
                videoId: 7,
                title: "Jogada",
                startSec: 10,
                endSec: 20,
                totalDurationSec: 100,
                onApply: (a, b) => { applied = [a, b]; },
            });
            const dlg = bodyChildren[0];
            const modalBody = dlg.children[1];
            const video = modalBody.children[0];
            const loadRow = modalBody.children.find(el => el.className.includes("clip-preview-load-row"));
            const btnTestStart = loadRow.children[0];

            // Dispara uma segunda prévia antes da primeira responder
            btnTestStart.dispatch("click");
            // Responde a segunda (mais recente) primeiro
            pendingFetches[1].resolveOk();
            await new Promise(r => setImmediate(r));
            const srcAfterSecond = video.src;

            // Agora responde a primeira (obsoleta) — deve ser ignorada
            pendingFetches[0].resolveOk();
            await new Promise(r => setImmediate(r));
            const srcAfterStaleFirst = video.src;

            // Fecha o dialog: deve soltar o vídeo e remover o dialog
            const footer = dlg.children[2];
            const btnApply = footer.children.find(el => el.textContent === "Usar estes tempos");
            btnApply.dispatch("click");

            console.log(JSON.stringify({
                fetchCount: pendingFetches.length,
                srcAfterSecond,
                srcAfterStaleFirst,
                srcAfterClose: video.src,
                applied,
                removed: dlg.removed,
            }));
        })();
        """
    )
    out = _run_node(script)
    assert out["fetchCount"] == 2
    assert out["srcAfterSecond"] == "/api/video/preview/7?start=5.00&end=15.00"
    assert out["srcAfterStaleFirst"] == out["srcAfterSecond"]
    assert out["srcAfterClose"] == ""
    assert out["applied"] == [10, 20]
    assert out["removed"] is True


def test_videos_fetch_video_details_polling_e_transicao_de_estados():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    api_js = (JS_DIR / "api.js").read_text(encoding="utf-8")
    script = (
        r"""
        global.window = global;
        const elements = new Map();
        const makeEl = (id) => ({
            id,
            style: {},
            innerHTML: "",
            innerText: "",
            className: "",
            disabled: false,
            value: 0,
            attrs: {},
            setAttribute(k, v) { this.attrs[k] = String(v); },
            removeAttribute(k) { delete this.attrs[k]; },
        });
        global.document = {
            getElementById(id) {
                if (!elements.has(id)) elements.set(id, makeEl(id));
                return elements.get(id);
            },
        };
        global.STATUS_LABELS = {
            processing: "Processando",
            completed: "Pronto",
            error: "Erro",
            unprocessed: "Novo",
        };
        global.allVideos = [{ id: 10, filename: "2026-01-01 10-00-00.mkv", status: "unprocessed", size_gb: 1.5 }];
        global.activeVideoId = 10;
        global.pollInterval = null;

        const calls = {
            updatedRow: [],
            syncedGame: 0,
            completedRendered: 0,
            friendlyErrors: [],
            logsFetched: 0,
            serverPolled: 0,
            gameHistoryLoaded: 0,
            intervalMs: [],
            fetchUrls: [],
        };
        let activeIntervalFn = null;
        global.setTimeout = (fn, ms) => {
            calls.intervalMs.push(ms);
            activeIntervalFn = fn;
            return calls.intervalMs.length;
        };
        global.clearTimeout = () => {
            activeIntervalFn = null;
        };
        global.updateVideoListRowById = (id) => { calls.updatedRow.push(id); };
        global.syncGameSelectorInput = () => { calls.syncedGame += 1; };
        global.pollServerStatus = () => { calls.serverPolled += 1; };
        global.loadGameHistory = () => { calls.gameHistoryLoaded += 1; };

        let nextPayload = null;
        global.fetch = async (url) => {
            calls.fetchUrls.push(url);
            if (url.startsWith("/api/video/logs/")) {
                calls.logsFetched += 1;
                return { ok: true, json: async () => ({ log_text: "" }) };
            }
            return { ok: true, json: async () => nextPayload };
        };
        """
        + "\n"
        + api_js
        + "\n"
        + utils_js
        + "\n"
        + videos_js
        + r"""
        renderCompletedVideo = () => { calls.completedRendered += 1; };
        showFriendlyError = (title) => { calls.friendlyErrors.push(title); };

        (async () => {
            // 1. Estado processing inicia pollInterval de 1500ms
            nextPayload = {
                id: 10, filename: "2026-01-01 10-00-00.mkv", status: "processing",
                size_gb: 1.5, progress_pct: 0.5, progress_msg: "Transcrevendo...",
                audio_normalized: false,
            };
            await fetchVideoDetails(10, true);
            const hasIntervalDuringProcessing = pollInterval !== null;

            // 2. Tick do polling recebe completed com includeData=false -> recarrega com includeData=true e limpa pollInterval
            nextPayload = {
                id: 10, filename: "2026-01-01 10-00-00.mkv", status: "completed",
                size_gb: 1.5, audio_normalized: true, data: {},
            };
            await activeIntervalFn();
            for (let i = 0; i < 20; i++) await new Promise(r => setImmediate(r));

            // 3. Estado error
            nextPayload = { id: 10, filename: "2026-01-01 10-00-00.mkv", status: "error", size_gb: 1.5 };
            await fetchVideoDetails(10, true);

            // 4. Estado unprocessed interrompido
            nextPayload = {
                id: 10, filename: "2026-01-01 10-00-00.mkv", status: "unprocessed",
                size_gb: 1.5, progress_msg: "Processo interrompido pelo usuário",
            };
            await fetchVideoDetails(10, true);

            console.log(JSON.stringify({
                hasIntervalDuringProcessing,
                pollIntervalAfterCompleted: pollInterval,
                calls,
            }));
        })();
        """
    )
    out = _run_node(script)
    assert out["hasIntervalDuringProcessing"] is True
    assert out["pollIntervalAfterCompleted"] is None
    assert out["calls"]["intervalMs"] == [1500]
    assert out["calls"]["completedRendered"] == 1
    assert out["calls"]["serverPolled"] == 1
    assert out["calls"]["gameHistoryLoaded"] == 1
    assert out["calls"]["friendlyErrors"] == [
        "O processamento falhou:",
        "O processamento anterior foi interrompido:",
    ]
    assert "/api/video/10?include_data=0" in out["calls"]["fetchUrls"]
    assert out["calls"]["fetchUrls"].count("/api/video/10?include_data=1") >= 2


def test_utils_dialogos_usam_auxiliares_privados_sem_duplicar_light_dismiss():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")

    # setupDialogLightDismiss deve ser definida uma vez e chamada apenas em openDialogModal
    ocorrencias_light_dismiss = re.findall(r"\bsetupDialogLightDismiss\s*\(", utils_js)
    assert len(ocorrencias_light_dismiss) == 2, (
        f"Esperadas apenas a definição e a chamada em openDialogModal; "
        f"encontradas {len(ocorrencias_light_dismiss)} ocorrências de setupDialogLightDismiss("
    )
    open_modal_src = _extract_function_source(utils_js, "openDialogModal")
    assert "setupDialogLightDismiss(dialog)" in open_modal_src

    managed_src = _extract_function_source(utils_js, "_openManagedDialog")
    form_src = _extract_function_source(utils_js, "_openFormDialog")
    assert "openDialogModal(dialog)" in managed_src
    assert 'removeEventListener("close"' in managed_src
    assert "_openManagedDialog(" in form_src
    assert 'dialog.returnValue === "confirm"' in form_src
    assert 'dialog.returnValue = ""' in form_src

    for fn_name in ("confirmDialog", "promptDialog", "selectDialog"):
        fn_src = _extract_function_source(utils_js, fn_name)
        assert "_openFormDialog(" in fn_src, f"{fn_name} deve delegar para _openFormDialog"
        assert "setupDialogLightDismiss(" not in fn_src, f"{fn_name} não deve chamar setupDialogLightDismiss"

    summary_src = _extract_function_source(utils_js, "showSummaryDialog")
    assert "_openManagedDialog(" in summary_src, "showSummaryDialog deve delegar para _openManagedDialog"
    assert "setupDialogLightDismiss(" not in summary_src, "showSummaryDialog não deve chamar setupDialogLightDismiss"


def test_utils_dialogos_ciclo_de_vida_foco_reuso_e_return_value():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    script = (
        r"""
        global.window = {
            CSS: { supports: () => false },
        };
        global.HTMLDialogElement = class HTMLDialogElement {};
        global.setTimeout = () => 1;
        global.flushToastQueue = () => {};

        const byId = new Map();
        class FakeEl {
            constructor(tag) {
                this.tagName = String(tag).toUpperCase();
                this._id = "";
                this.className = "";
                this.textContent = "";
                this.value = "";
                this.placeholder = "";
                this.type = "";
                this.hidden = false;
                this.open = false;
                this.returnValue = "";
                this.dataset = {};
                this.attributes = {};
                this.children = [];
                this.parentElement = null;
                this.isConnected = false;
                this.listeners = {};
                this.focusCalls = 0;
                this.selectCalls = 0;
                this.showModalCalls = 0;
                this.closeCalls = 0;
            }
            get id() { return this._id; }
            set id(val) {
                if (this._id && byId.get(this._id) === this) byId.delete(this._id);
                this._id = String(val || "");
                if (this._id && this.isConnected) byId.set(this._id, this);
            }
            _markConnected(flag) {
                this.isConnected = flag;
                if (this._id) {
                    if (flag) byId.set(this._id, this);
                    else if (byId.get(this._id) === this) byId.delete(this._id);
                }
                for (const c of this.children) c._markConnected(flag);
            }
            appendChild(child) {
                child.parentElement = this;
                this.children.push(child);
                if (this.isConnected) child._markConnected(true);
                if (this.tagName === "SELECT" && this.children.length === 1 && !this.value) {
                    this.value = child.value;
                }
                return child;
            }
            replaceChildren(...items) {
                for (const c of this.children) {
                    c.parentElement = null;
                    c._markConnected(false);
                }
                this.children = [];
                if (this.tagName === "SELECT") this.value = "";
                for (const item of items) {
                    if (item) this.appendChild(item);
                }
            }
            setAttribute(k, v) {
                this.attributes[k] = String(v);
                if (k === "id") this.id = v;
            }
            getAttribute(k) {
                return Object.hasOwn(this.attributes, k) ? this.attributes[k] : null;
            }
            hasAttribute(k) {
                return Object.hasOwn(this.attributes, k);
            }
            removeAttribute(k) {
                delete this.attributes[k];
            }
            addEventListener(type, fn) {
                (this.listeners[type] ||= []).push(fn);
            }
            removeEventListener(type, fn) {
                if (!this.listeners[type]) return;
                this.listeners[type] = this.listeners[type].filter((f) => f !== fn);
            }
            dispatch(type, ev = {}) {
                for (const fn of [...(this.listeners[type] || [])]) fn(ev);
            }
            getAnimations() { return []; }
            showModal() {
                this.showModalCalls++;
                this.open = true;
            }
            close(val) {
                if (val !== undefined) this.returnValue = String(val);
                this.closeCalls++;
                this.open = false;
                this.dispatch("close");
            }
            click() {
                this.dispatch("click");
            }
            focus() {
                this.focusCalls++;
                document.activeElement = this;
            }
            select() {
                this.selectCalls++;
            }
        }

        const body = new FakeEl("body");
        body.isConnected = true;
        global.document = {
            body,
            activeElement: body,
            createElement: (tag) => new FakeEl(tag),
            getElementById: (id) => byId.get(id) || null,
        };
        """
        + "\n"
        + utils_js
        + r"""
        (async () => {
            // 1. confirmDialog: perigo, autofocus no cancelar, confirmação, reuso e cancelamento
            const pConfirm1 = confirmDialog({
                title: "Excluir vídeo",
                message: "Confirma exclusão?",
                confirmLabel: "Excluir",
                cancelLabel: "Voltar",
                danger: true,
            });
            const confirmDlg = document.getElementById("app-confirm-dialog");
            const confirmDangerClass = document.getElementById("app-confirm-ok").className;
            const confirmCancelAutofocus = document.getElementById("app-confirm-cancel").hasAttribute("autofocus");
            const confirmClosedBy = confirmDlg.getAttribute("closedby");
            const confirmLabelledBy = confirmDlg.getAttribute("aria-labelledby");
            const confirmInitFlag = confirmDlg.dataset.dialogInit;
            confirmDlg.close("confirm");
            const confirmRes1 = await pConfirm1;
            const confirmReturnAfter1 = confirmDlg.returnValue;
            const confirmCloseListenersAfter1 = (confirmDlg.listeners.close || []).length;

            const pConfirm2 = confirmDialog({ title: "Reprocessar", message: "Prosseguir?", danger: false });
            const confirmDlgReused = document.getElementById("app-confirm-dialog") === confirmDlg;
            const confirmNormalClass = document.getElementById("app-confirm-ok").className;
            confirmDlg.close("cancel");
            const confirmRes2 = await pConfirm2;

            // 2. promptDialog: mensagem vazia oculta, foco + select, trim e cancelamento
            const pPrompt1 = promptDialog({
                title: "Renomear voz",
                message: "",
                label: "Novo nome",
                defaultValue: "  Matheus  ",
                placeholder: "Digite o nome",
            });
            const promptDlg = document.getElementById("app-prompt-dialog");
            const promptInput = document.getElementById("app-prompt-input");
            const promptMsgHidden = document.getElementById("app-prompt-msg").hidden;
            const promptFocused = document.activeElement === promptInput && promptInput.focusCalls === 1;
            const promptSelected = promptInput.selectCalls === 1;
            promptInput.value = "  Matheus Alves  ";
            promptDlg.close("confirm");
            const promptRes1 = await pPrompt1;
            const promptReturnAfter1 = promptDlg.returnValue;

            const pPrompt2 = promptDialog({ title: "Renomear voz", message: "Escolha outro nome" });
            const promptDlgReused = document.getElementById("app-prompt-dialog") === promptDlg;
            const promptMsgVisible = !document.getElementById("app-prompt-msg").hidden;
            promptDlg.close("");
            const promptRes2 = await pPrompt2;

            // 3. selectDialog: opções string e objeto, foco no select, confirmação e cancelamento
            const pSelect1 = selectDialog({
                title: "Mesclar voz",
                message: "Escolha o destino",
                label: "Perfil",
                options: ["Host", { value: "amigo-1", label: "Amigo 1" }],
            });
            const selectDlg = document.getElementById("app-select-dialog");
            const selectEl = document.getElementById("app-select-control");
            const selectFocused = document.activeElement === selectEl && selectEl.focusCalls === 1;
            const selectOptions = selectEl.children.map((o) => ({ value: o.value, text: o.textContent }));
            selectEl.value = "amigo-1";
            selectDlg.close("confirm");
            const selectRes1 = await pSelect1;
            const selectReturnAfter1 = selectDlg.returnValue;

            const pSelect2 = selectDialog({ title: "Mesclar voz", options: ["Host"] });
            const selectDlgReused = document.getElementById("app-select-dialog") === selectDlg;
            selectDlg.close("cancel");
            const selectRes2 = await pSelect2;

            // 4. showSummaryDialog: lista/nota visíveis e ocultas, fechar por X e por OK, reuso
            const pSum1 = showSummaryDialog({
                title: "Concluído",
                summary: "2 itens processados",
                items: ["Item A", "Item B"],
                footerNote: "Atenção ao rodapé",
                closeLabel: "Entendi",
            });
            const sumDlg = document.getElementById("app-summary-dialog");
            const sumListCount = document.getElementById("app-summary-list").children.length;
            const sumListVisible = !document.getElementById("app-summary-list").hidden;
            const sumNoteVisible = !document.getElementById("app-summary-note").hidden;
            const sumOkAutofocus = document.getElementById("app-summary-ok").hasAttribute("autofocus");
            document.getElementById("app-summary-close-x").click();
            await pSum1;

            const pSum2 = showSummaryDialog({
                title: "Sem itens",
                summary: "Nada a exibir",
                items: [],
                footerNote: "",
            });
            const sumDlgReused = document.getElementById("app-summary-dialog") === sumDlg;
            const sumListHidden = document.getElementById("app-summary-list").hidden;
            const sumNoteHidden = document.getElementById("app-summary-note").hidden;
            document.getElementById("app-summary-ok").click();
            await pSum2;

            console.log(JSON.stringify({
                confirm: {
                    dangerClass: confirmDangerClass,
                    normalClass: confirmNormalClass,
                    cancelAutofocus: confirmCancelAutofocus,
                    closedBy: confirmClosedBy,
                    labelledBy: confirmLabelledBy,
                    initFlag: confirmInitFlag,
                    res1: confirmRes1,
                    res2: confirmRes2,
                    returnAfter1: confirmReturnAfter1,
                    closeListenersAfter1: confirmCloseListenersAfter1,
                    reused: confirmDlgReused,
                },
                prompt: {
                    msgHidden: promptMsgHidden,
                    msgVisible: promptMsgVisible,
                    focused: promptFocused,
                    selected: promptSelected,
                    res1: promptRes1,
                    res2: promptRes2,
                    returnAfter1: promptReturnAfter1,
                    reused: promptDlgReused,
                },
                select: {
                    focused: selectFocused,
                    options: selectOptions,
                    res1: selectRes1,
                    res2: selectRes2,
                    returnAfter1: selectReturnAfter1,
                    reused: selectDlgReused,
                },
                summary: {
                    listCount: sumListCount,
                    listVisible: sumListVisible,
                    noteVisible: sumNoteVisible,
                    okAutofocus: sumOkAutofocus,
                    listHidden: sumListHidden,
                    noteHidden: sumNoteHidden,
                    reused: sumDlgReused,
                },
                totalDialogsInBody: body.children.filter((el) => el.tagName === "DIALOG").length,
            }));
        })();
        """
    )
    out = _run_node(script)

    assert out["totalDialogsInBody"] == 4
    assert out["confirm"] == {
        "dangerClass": "btn-danger",
        "normalClass": "btn-primary",
        "cancelAutofocus": True,
        "closedBy": "any",
        "labelledBy": "app-confirm-title",
        "initFlag": "1",
        "res1": True,
        "res2": False,
        "returnAfter1": "",
        "closeListenersAfter1": 1,  # apenas o listener permanente toastFlushBound de openDialogModal
        "reused": True,
    }
    assert out["prompt"] == {
        "msgHidden": True,
        "msgVisible": True,
        "focused": True,
        "selected": True,
        "res1": "Matheus Alves",
        "res2": None,
        "returnAfter1": "",
        "reused": True,
    }
    assert out["select"] == {
        "focused": True,
        "options": [
            {"value": "Host", "text": "Host"},
            {"value": "amigo-1", "text": "Amigo 1"},
        ],
        "res1": "amigo-1",
        "res2": None,
        "returnAfter1": "",
        "reused": True,
    }
    assert out["summary"] == {
        "listCount": 2,
        "listVisible": True,
        "noteVisible": True,
        "okAutofocus": True,
        "listHidden": True,
        "noteHidden": True,
        "reused": True,
    }
