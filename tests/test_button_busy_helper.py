"""Testes automatizados do helper withButtonBusy e da trava de botões nos 6 módulos.

Cobre:
- Contrato de withButtonBusy em app/static/js/utils.js (trava, bloqueio de reentrada,
  restauração em sucesso/erro, botões desconectados e re-renderização de estado).
- Travamento e restauração nos fluxos assíncronos de processing.js, speakers.js,
  settings.js, transcript_edit.js, backup.js e avisos.js.
- Regras CSS de button[aria-busy="true"] nos temas padrão e alto contraste.
"""

import json
import re
import subprocess
from pathlib import Path

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"
JS_DIR = STATIC_DIR / "js"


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


_BASE_MOCK_JS = r"""
function makeEl(id, text = "") {
    const attrs = new Map();
    const listeners = new Map();
    const classSet = new Set();
    return {
        id,
        value: "",
        checked: false,
        disabled: false,
        isConnected: true,
        textContent: text,
        innerText: text,
        innerHTML: "",
        style: {},
        dataset: {},
        files: [],
        children: [],
        classList: {
            add(...cs) { cs.forEach((c) => classSet.add(c)); },
            remove(...cs) { cs.forEach((c) => classSet.delete(c)); },
            toggle(c, f) { if (f === undefined ? !classSet.has(c) : f) classSet.add(c); else classSet.delete(c); },
            contains(c) { return classSet.has(c); },
        },
        setAttribute(k, v) { attrs.set(k, String(v)); },
        getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
        removeAttribute(k) { attrs.delete(k); },
        hasAttribute(k) { return attrs.has(k); },
        addEventListener(ev, fn) {
            if (!listeners.has(ev)) listeners.set(ev, []);
            listeners.get(ev).push(fn);
        },
        dispatch(ev, payload = {}) {
            const list = listeners.get(ev) || [];
            return Promise.all(list.map((fn) => fn(payload)));
        },
        focus() {},
        click() {},
        remove() { this.isConnected = false; },
        replaceChildren() {},
        querySelector() { return null; },
        querySelectorAll() { return []; },
        closest() { return null; },
    };
}
"""


def test_with_button_busy_contrato_core():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    script = (
        _BASE_MOCK_JS
        + "\n"
        + r"""
        const elements = new Map();
        const primary = makeEl("btn-primary-test", "Testar");
        const related = makeEl("btn-related-test", "Outro");
        const removedBtn = makeEl("btn-removed", "Salvar");
        elements.set(primary.id, primary);
        elements.set(related.id, related);
        elements.set(removedBtn.id, removedBtn);
        global.document = {
            getElementById(id) { return elements.get(id) || null; },
            querySelector(sel) {
                if (sel && sel.startsWith("#")) return elements.get(sel.slice(1)) || null;
                return null;
            },
        };
        """
        + "\n"
        + utils_js
        + "\n"
        + r"""
        (async () => {
            let calls = 0;
            let release;
            const p1 = withButtonBusy("#btn-primary-test", async () => {
                calls += 1;
                await new Promise((r) => { release = r; });
                return "ok";
            }, { label: "Testando...", relatedButtons: ["#btn-related-test"] });

            const busyState = {
                primaryDisabled: primary.disabled,
                primaryAriaBusy: primary.getAttribute("aria-busy"),
                primaryText: primary.textContent,
                relatedDisabled: related.disabled,
                relatedAriaBusy: related.getAttribute("aria-busy"),
                relatedText: related.textContent,
            };

            // Chamada reentrante durante promessa pendente deve ser ignorada
            const p2 = withButtonBusy("#btn-primary-test", async () => {
                calls += 1;
                return "dup";
            }, { label: "Testando...", relatedButtons: ["#btn-related-test"] });
            const p3 = withButtonBusy("#btn-related-test", async () => {
                calls += 1;
                return "dup-related";
            }, { label: "Outro..." });

            const reentrantResults = [await p2, await p3];
            release();
            const firstResult = await p1;

            const restoredAfterSuccess = {
                primaryDisabled: primary.disabled,
                primaryAriaBusy: primary.getAttribute("aria-busy"),
                primaryText: primary.textContent,
                relatedDisabled: related.disabled,
                relatedAriaBusy: related.getAttribute("aria-busy"),
            };

            // Erro deve restaurar estado imediatamente
            let caught = false;
            try {
                await withButtonBusy(primary, async () => {
                    throw new Error("falha de rede");
                }, { label: "Testando..." });
            } catch (_) {
                caught = true;
            }
            const restoredAfterError = {
                caught,
                primaryDisabled: primary.disabled,
                primaryAriaBusy: primary.getAttribute("aria-busy"),
                primaryText: primary.textContent,
            };

            // Botão removido do DOM durante execução não deve lançar erro nem restaurar texto
            await withButtonBusy(removedBtn, async () => {
                removedBtn.remove();
            }, { label: "Salvando..." });

            // Respeita shouldRestoreDisabled=false quando re-render mantém travado
            await withButtonBusy(primary, async () => {
                primary.disabled = true;
                primary.textContent = "Processando...";
            }, { label: "Iniciando...", shouldRestoreDisabled: () => false });

            console.log(JSON.stringify({
                calls,
                firstResult,
                reentrantResults,
                busyState,
                restoredAfterSuccess,
                restoredAfterError,
                removedStillDisconnected: removedBtn.isConnected === false,
                keptDisabledAfterRerender: primary.disabled === true && primary.textContent === "Processando...",
            }));
        })();
        """
    )
    res = _run_node(script)
    assert res["calls"] == 1
    assert res["firstResult"] == "ok"
    assert res["reentrantResults"] == [None, None]
    assert res["busyState"] == {
        "primaryDisabled": True,
        "primaryAriaBusy": "true",
        "primaryText": "Testando...",
        "relatedDisabled": True,
        "relatedAriaBusy": "true",
        "relatedText": "Outro",
    }
    assert res["restoredAfterSuccess"] == {
        "primaryDisabled": False,
        "primaryAriaBusy": None,
        "primaryText": "Testar",
        "relatedDisabled": False,
        "relatedAriaBusy": None,
    }
    assert res["restoredAfterError"] == {
        "caught": True,
        "primaryDisabled": False,
        "primaryAriaBusy": None,
        "primaryText": "Testar",
    }
    assert res["removedStillDisconnected"] is True
    assert res["keptDisabledAfterRerender"] is True


def test_settings_e_avisos_travam_e_restauram_botoes():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    settings_js = (JS_DIR / "settings.js").read_text(encoding="utf-8")
    avisos_js = (STATIC_DIR / "avisos.js").read_text(encoding="utf-8")
    script = (
        _BASE_MOCK_JS
        + "\n"
        + r"""
        const elements = new Map();
        for (const [id, text] of [
            ["btn-test-google-key", "Testar"],
            ["btn-clear-google-key", "Remover"],
            ["btn-test-nvidia-key", "Testar"],
            ["btn-clear-nvidia-key", "Remover"],
            ["input-google-key", ""],
            ["input-nvidia-key", ""],
            ["select-google-default-model", ""],
            ["select-nvidia-default-model", ""],
            ["select-engine", ""],
            ["google-key-feedback", ""],
            ["nvidia-key-feedback", ""],
            ["settings-global-feedback", ""],
            ["input-discord-webhook", ""],
            ["discord-webhook-feedback", ""],
            ["btn-clear-discord-webhook", "Remover"],
            ["btn-test-notify", "Enviar aviso de teste"],
            ["notify-test-feedback", ""],
            ["btn-open-settings", "Configurações"],
        ]) {
            elements.set(id, makeEl(id, text));
        }
        elements.get("select-google-default-model").value = "gemini-2.5-flash";
        elements.get("select-nvidia-default-model").value = "llama";
        elements.get("select-engine").value = "gemini";

        let domReadyCb = null;
        global.window = {
            addEventListener() {},
            BanidoSettings: { updateDirtyState() {} },
        };
        global.document = {
            getElementById(id) { return elements.get(id) || null; },
            querySelector(sel) { return sel && sel.startsWith("#") ? elements.get(sel.slice(1)) || null : null; },
            addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domReadyCb = fn; },
        };
        global.formatApiError = (e) => e.message || String(e);
        global.loadModelCatalog = async () => {};
        global.loadSettings = async () => {};
        global.updateActiveModelDropdown = () => {};
        global.updateSettingsDirtyState = () => {};

        let confirmResult = false;
        global.confirmDialog = async () => confirmResult;

        const apiCalls = [];
        let pendingResolve = null;
        let failNext = false;
        global.apiJson = (url, opts) => {
            apiCalls.push(url);
            if (failNext) {
                failNext = false;
                return Promise.reject(new Error("timeout"));
            }
            return new Promise((resolve) => {
                pendingResolve = resolve;
            });
        };
        """
        + "\n"
        + utils_js
        + "\n"
        + settings_js
        + "\n"
        + avisos_js
        + "\n"
        + r"""
        (async () => {
            domReadyCb();

            // 1. Clique duplo em testGoogleKey dispara apenas 1 chamada
            const pGoogle1 = testGoogleKey(true);
            const googleWhileBusy = {
                disabled: elements.get("btn-test-google-key").disabled,
                busy: elements.get("btn-test-google-key").getAttribute("aria-busy"),
                text: elements.get("btn-test-google-key").textContent,
            };
            const pGoogle2 = testGoogleKey(true);
            await pGoogle2;
            const callsDuringGoogle = apiCalls.filter((u) => u === "/api/test-google-key").length;
            pendingResolve({ success: true, model: "gemini-2.5-flash" });
            await pGoogle1;
            const googleAfter = {
                disabled: elements.get("btn-test-google-key").disabled,
                busy: elements.get("btn-test-google-key").getAttribute("aria-busy"),
                text: elements.get("btn-test-google-key").textContent,
            };

            // 2. Erro em testNvidiaKey restaura o botão
            failNext = true;
            await testNvidiaKey(true);
            const nvidiaAfterErr = {
                disabled: elements.get("btn-test-nvidia-key").disabled,
                busy: elements.get("btn-test-nvidia-key").getAttribute("aria-busy"),
                text: elements.get("btn-test-nvidia-key").textContent,
            };

            // 3. Cancelar diálogo em clearSavedApiKey não trava botão
            confirmResult = false;
            await clearSavedApiKey("google");
            const clearAfterCancel = {
                disabled: elements.get("btn-clear-google-key").disabled,
                text: elements.get("btn-clear-google-key").textContent,
                apiCalled: apiCalls.includes("/api/settings"),
            };

            // 4. avisos.js: cancelar clearWebhook não trava botão; sendTest trava e bloqueia reentrada
            confirmResult = false;
            await elements.get("btn-clear-discord-webhook").dispatch("click");
            const webhookAfterCancel = {
                disabled: elements.get("btn-clear-discord-webhook").disabled,
                text: elements.get("btn-clear-discord-webhook").textContent,
            };

            const pNotify1 = elements.get("btn-test-notify").dispatch("click");
            const notifyWhileBusy = {
                disabled: elements.get("btn-test-notify").disabled,
                busy: elements.get("btn-test-notify").getAttribute("aria-busy"),
                text: elements.get("btn-test-notify").textContent,
            };
            await elements.get("btn-test-notify").dispatch("click");
            const notifyCalls = apiCalls.filter((u) => u === "/api/notify/test").length;
            pendingResolve({ windows: true, discord_configured: false });
            await pNotify1;
            const notifyAfter = {
                disabled: elements.get("btn-test-notify").disabled,
                busy: elements.get("btn-test-notify").getAttribute("aria-busy"),
                text: elements.get("btn-test-notify").textContent,
            };

            console.log(JSON.stringify({
                googleWhileBusy,
                callsDuringGoogle,
                googleAfter,
                nvidiaAfterErr,
                clearAfterCancel,
                webhookAfterCancel,
                notifyWhileBusy,
                notifyCalls,
                notifyAfter,
            }));
        })();
        """
    )
    res = _run_node(script)
    assert res["googleWhileBusy"] == {"disabled": True, "busy": "true", "text": "Testando..."}
    assert res["callsDuringGoogle"] == 1
    assert res["googleAfter"] == {"disabled": False, "busy": None, "text": "Testar"}
    assert res["nvidiaAfterErr"] == {"disabled": False, "busy": None, "text": "Testar"}
    assert res["clearAfterCancel"] == {"disabled": False, "text": "Remover", "apiCalled": False}
    assert res["webhookAfterCancel"] == {"disabled": False, "text": "Remover"}
    assert res["notifyWhileBusy"] == {"disabled": True, "busy": "true", "text": "Enviando..."}
    assert res["notifyCalls"] == 1
    assert res["notifyAfter"] == {"disabled": False, "busy": None, "text": "Enviar aviso de teste"}


def test_processing_grupo_trava_ate_fetch_video_details_e_restaura_no_erro():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    processing_js = (JS_DIR / "processing.js").read_text(encoding="utf-8")
    script = (
        _BASE_MOCK_JS
        + "\n"
        + r"""
        const elements = new Map();
        const btnIds = [
            ["btn-start-process", "Processar vídeo"],
            ["btn-retry-now", "Tentar de novo"],
            ["btn-normalize-audio", "Ajustar volume deste vídeo"],
            ["btn-reanalyze-ai", "Gerar títulos de novo"],
            ["btn-summary-reanalyze-ai", "Gerar títulos de novo"],
            ["btn-retry-ai-only", "Tentar a IA de novo"],
            ["btn-reset-process", "Reiniciar"],
            ["btn-retry-process", "Limpar status"],
            ["btn-normalize-batch", "Ajustar volume de todas"],
            ["btn-apply-rename", "Renomear arquivo"],
            ["btn-import-claude-response", "2. Aplicar resposta"],
            ["custom-game-input", ""],
            ["session-context-input", ""],
            ["select-engine", ""],
            ["select-active-model", ""],
            ["chk-normalize-on-process", ""],
            ["custom-title-input", ""],
            ["claude-response-input", ""],
            ["rename-feedback", ""],
            ["claude-import-feedback", ""],
        ];
        for (const [id, text] of btnIds) elements.set(id, makeEl(id, text));
        elements.get("select-engine").value = "gemini";
        elements.get("select-active-model").value = "gemini-2.5-flash";

        global.document = {
            getElementById(id) { return elements.get(id) || null; },
            querySelector(sel) { return sel && sel.startsWith("#") ? elements.get(sel.slice(1)) || null : null; },
        };
        global.activeVideoId = 42;
        global.allVideos = [{ id: 42, filename: "clip.mkv", status: "unprocessed", audio_normalized: false, size_gb: 1.5 }];
        global.studioConfig = { obs_dir: "C:\\OBS" };
        global.isBatchAudioRunning = false;
        global.lastRawLogText = "";
        global.logsLoadedForVideoId = null;
        global.formatApiError = (e) => e.message || String(e);
        global.showToast = () => {};
        global.loadGameHistory = () => {};
        global.fetchVideoLogs = async () => {};
        global.pollServerStatus = () => {};
        global.stopVideoPolling = () => {};
        global.loadVideos = async () => {};
        global.selectVideo = async () => {};
        global.openHistoryModal = () => {};
        global.confirmTokenLimitIfNeeded = async () => true;
        let confirmResult = false;
        global.confirmDialog = async () => confirmResult;

        global.fetchVideoDetails = async () => {
            // Simula _renderProcessingState mantendo btn-start-process e btn-normalize-audio travados
            const bStart = elements.get("btn-start-process");
            const bNorm = elements.get("btn-normalize-audio");
            bStart.disabled = true;
            bStart.textContent = "Processando...";
            bStart.innerText = "Processando...";
            bNorm.disabled = true;
        };

        const apiCalls = [];
        let pendingResolve = null;
        let rejectNext = false;
        global.apiJson = (url) => {
            apiCalls.push(url);
            if (rejectNext) {
                rejectNext = false;
                return Promise.reject(new Error("servidor fora"));
            }
            return new Promise((resolve) => { pendingResolve = resolve; });
        };
        """
        + "\n"
        + utils_js
        + "\n"
        + processing_js
        + "\n"
        + r"""
        (async () => {
            // 1. Clique em #btn-retry-now trava o grupo inteiro e bloqueia reentrada em #btn-start-process e #btn-reanalyze-ai
            const pStart = startProcessing({ currentTarget: elements.get("btn-retry-now") });
            await Promise.resolve();
            const groupWhileBusy = [
                "btn-start-process", "btn-retry-now", "btn-normalize-audio",
                "btn-reanalyze-ai", "btn-summary-reanalyze-ai", "btn-retry-ai-only"
            ].every((id) => elements.get(id).disabled && elements.get(id).getAttribute("aria-busy") === "true");
            const retryNowLabel = elements.get("btn-retry-now").textContent;

            // Cliques concorrentes devem ser ignorados
            await startProcessing({ currentTarget: elements.get("btn-start-process") });
            await reanalyzeAiOnly({ currentTarget: elements.get("btn-summary-reanalyze-ai") });
            const callsWhileBusy = apiCalls.length;

            pendingResolve({});
            await pStart;

            // Após fetchVideoDetails, btn-start-process e btn-normalize-audio permanecem travados pelo estado "processing"
            const afterSuccess = {
                startDisabled: elements.get("btn-start-process").disabled,
                startText: elements.get("btn-start-process").textContent,
                normDisabled: elements.get("btn-normalize-audio").disabled,
                retryNowRestored: !elements.get("btn-retry-now").disabled && elements.get("btn-retry-now").textContent === "Tentar de novo",
            };

            // 2. Erro em reanalyzeAiOnly restaura todos os botões (inclusive start e normalize)
            elements.get("btn-start-process").disabled = false;
            elements.get("btn-start-process").textContent = "Processar vídeo";
            elements.get("btn-normalize-audio").disabled = false;
            rejectNext = true;
            await reanalyzeAiOnly({ currentTarget: elements.get("btn-retry-ai-only") });
            const afterError = {
                retryAiDisabled: elements.get("btn-retry-ai-only").disabled,
                retryAiText: elements.get("btn-retry-ai-only").textContent,
                startDisabled: elements.get("btn-start-process").disabled,
                normDisabled: elements.get("btn-normalize-audio").disabled,
            };

            // 3. Validação local vazia em applyRename / importClaudeResponse nunca trava botão
            elements.get("custom-title-input").value = "   ";
            await applyRename();
            elements.get("claude-response-input").value = "";
            await importClaudeResponse();
            const afterValidationFail = {
                renameDisabled: elements.get("btn-apply-rename").disabled,
                claudeDisabled: elements.get("btn-import-claude-response").disabled,
            };

            // 4. Cancelar confirmação em normalizeVideoAudio nunca trava botão
            confirmResult = false;
            await normalizeVideoAudio();
            const normAfterCancel = elements.get("btn-normalize-audio").disabled;

            console.log(JSON.stringify({
                groupWhileBusy,
                retryNowLabel,
                callsWhileBusy,
                afterSuccess,
                afterError,
                afterValidationFail,
                normAfterCancel,
            }));
        })();
        """
    )
    res = _run_node(script)
    assert res["groupWhileBusy"] is True
    assert res["retryNowLabel"] == "Iniciando..."
    assert res["callsWhileBusy"] == 1
    assert res["afterSuccess"] == {
        "startDisabled": True,
        "startText": "Processando...",
        "normDisabled": True,
        "retryNowRestored": True,
    }
    assert res["afterError"] == {
        "retryAiDisabled": False,
        "retryAiText": "Tentar a IA de novo",
        "startDisabled": False,
        "normDisabled": False,
    }
    assert res["afterValidationFail"] == {"renameDisabled": False, "claudeDisabled": False}
    assert res["normAfterCancel"] is False


def test_speakers_transcript_edit_e_backup_travam_e_restauram():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    speakers_js = (JS_DIR / "speakers.js").read_text(encoding="utf-8")
    transcript_edit_js = (JS_DIR / "transcript_edit.js").read_text(encoding="utf-8")
    backup_js = (STATIC_DIR / "backup.js").read_text(encoding="utf-8")
    script = (
        _BASE_MOCK_JS
        + "\n"
        + r"""
        const elements = new Map();
        for (const [id, text] of [
            ["btn-rename-voice-profile", "Renomear"],
            ["btn-merge-voice-profile", "Mesclar"],
            ["btn-delete-voice-profile", "Excluir perfil"],
            ["voice-cleanup-feedback", ""],
            ["backup-create", "Fazer backup agora"],
            ["backup-import-btn", "Importar backup de um arquivo .zip..."],
            ["backup-import-file", ""],
            ["backup-folder-input", ""],
            ["backup-msg", ""],
            ["backup-list", ""],
            ["backup-preview", ""],
            ["backup-privacy", ""],
        ]) {
            elements.set(id, makeEl(id, text));
        }

        let domReadyCb = null;
        global.window = {
            BanidoSettings: { updateDirtyState() {} },
        };
        global.document = {
            getElementById(id) { return elements.get(id) || null; },
            querySelector(sel) { return sel && sel.startsWith("#") ? elements.get(sel.slice(1)) || null : null; },
            addEventListener(ev, fn) { if (ev === "DOMContentLoaded") domReadyCb = fn; },
            createElement(tag) {
                const el = makeEl("", "");
                el.tagName = tag.toUpperCase();
                return el;
            },
        };
        global.formatApiError = (e) => e.message || String(e);
        global.formatSecondsToHHMMSS = () => "00:00:05";
        global.activeVideoId = 7;
        global.allVideos = [];
        global.activeSegments = [];
        global.activeKnownFriends = [];
        global.studioConfig = {};
        global.stopVoiceBankSamplePlayback = () => {};
        global.renderVoiceCleanupModal = () => {
            // Simula re-render após excluir último perfil: todos ficam disabled=true
            const rem = (voiceCleanupPlan && voiceCleanupPlan.friends) ? voiceCleanupPlan.friends : [];
            if (!rem.length) {
                elements.get("btn-rename-voice-profile").disabled = true;
                elements.get("btn-merge-voice-profile").disabled = true;
                elements.get("btn-delete-voice-profile").disabled = true;
            }
        };
        global.refreshVoiceCleanupPreview = async () => {};
        global.fetchVideoDetails = async () => {};
        global.renderTranscriptResults = () => {};

        let promptVal = null;
        let confirmVal = false;
        global.promptDialog = async () => promptVal;
        global.selectDialog = async () => null;
        global.confirmDialog = async () => confirmVal;

        const apiCalls = [];
        let pendingResolve = null;
        let rejectNext = false;
        global.apiJson = (url) => {
            apiCalls.push(url);
            if (url === "/api/backup/status") {
                return Promise.resolve({ folder: "/tmp", backups: [] });
            }
            if (rejectNext) {
                rejectNext = false;
                return Promise.reject(new Error("erro simulado"));
            }
            return new Promise((resolve) => { pendingResolve = resolve; });
        };
        """
        + "\n"
        + utils_js
        + "\n"
        + speakers_js
        + "\n"
        + transcript_edit_js
        + "\n"
        + backup_js
        + "\n"
        + r"""
        (async () => {
            domReadyCb();

            // 1. speakers.js: excluir último perfil trava os 3 botões juntos e mantém disabled após re-render
            voiceCleanupSelectedFriend = "Lucas";
            voiceCleanupPlan = { friends: [{ friend: "Lucas", total_wavs: 3 }] };
            confirmVal = false;
            await deleteSelectedVoiceProfile();
            const speakersAfterCancel = elements.get("btn-delete-voice-profile").disabled;

            confirmVal = true;
            const pDel = deleteSelectedVoiceProfile();
            await Promise.resolve();
            const speakersBusy = {
                rename: elements.get("btn-rename-voice-profile").disabled,
                merge: elements.get("btn-merge-voice-profile").disabled,
                del: elements.get("btn-delete-voice-profile").disabled,
                delText: elements.get("btn-delete-voice-profile").textContent,
            };
            // Reentrada ignorada
            await deleteSelectedVoiceProfile();
            const delCalls = apiCalls.filter((u) => u.startsWith("/api/speakers/profiles/")).length;
            pendingResolve({ success: true, plan: { friends: [] } });
            await pDel;
            const speakersAfterEmpty = {
                rename: elements.get("btn-rename-voice-profile").disabled,
                merge: elements.get("btn-merge-voice-profile").disabled,
                del: elements.get("btn-delete-voice-profile").disabled,
                delText: elements.get("btn-delete-voice-profile").textContent,
                delAriaBusy: elements.get("btn-delete-voice-profile").getAttribute("aria-busy"),
            };

            // 2. backup.js: importFile trava #backup-import-btn com "Importando..." e restaura ao concluir
            elements.get("backup-import-file").files = [{ name: "meu_backup.zip" }];
            const pImp = elements.get("backup-import-file").dispatch("change");
            const importWhileBusy = {
                disabled: elements.get("backup-import-btn").disabled,
                busy: elements.get("backup-import-btn").getAttribute("aria-busy"),
                text: elements.get("backup-import-btn").textContent,
            };
            // Segunda tentativa durante upload é ignorada
            elements.get("backup-import-file").files = [{ name: "outro.zip" }];
            await elements.get("backup-import-file").dispatch("change");
            const importCalls = apiCalls.filter((u) => u === "/api/backup/import").length;
            pendingResolve({ name: "meu_backup.zip", criado_em: "hoje", vozes: [], aviso: "" });
            await pImp;
            const importAfter = {
                disabled: elements.get("backup-import-btn").disabled,
                busy: elements.get("backup-import-btn").getAttribute("aria-busy"),
                text: elements.get("backup-import-btn").textContent,
            };

            // 3. transcript_edit.js: save trava Salvar, Cancelar e Voltar ao original e restaura no erro
            const btnSave = makeEl("", "Salvar");
            btnSave.dataset.act = "save";
            const btnCancel = makeEl("", "Cancelar");
            btnCancel.dataset.act = "cancel";
            const btnUndo = makeEl("", "Voltar ao original");
            btnUndo.dataset.act = "undo";
            const area = makeEl("", "");
            const msg = makeEl("", "");
            const speakerSelect = makeEl("", "");
            speakerSelect.appendChild = () => {};
            let editBox = null;
            global.document.createElement = (tag) => {
                const el = makeEl("", "");
                el.tagName = tag.toUpperCase();
                if (tag === "div") {
                    editBox = el;
                    el.querySelector = (sel) => {
                        if (sel === ".transcript-edit-speaker") return speakerSelect;
                        if (sel === "textarea") return area;
                        if (sel === "[data-role=msg]") return msg;
                        return null;
                    };
                    el.querySelectorAll = (sel) => {
                        if (sel === ".transcript-edit-actions button") return [btnSave, btnCancel, btnUndo];
                        return [];
                    };
                }
                return el;
            };
            const textBox = makeEl("", "");
            const actions = makeEl("", "");
            const row = {
                querySelector(sel) {
                    if (sel === ".transcript-row-text") return textBox;
                    if (sel === ".transcript-row-actions") return actions;
                    return null;
                },
                insertBefore() {},
            };
            startTranscriptEdit(row, { start: 5, text: "olá", speaker: "Host" }, 0);
            const pSave = editBox.dispatch("click", { target: btnSave });
            const transcriptBusy = {
                saveDisabled: btnSave.disabled,
                saveText: btnSave.textContent,
                cancelDisabled: btnCancel.disabled,
                undoDisabled: btnUndo.disabled,
            };
            // Clique duplicado em undo durante save é ignorado
            await editBox.dispatch("click", { target: btnUndo });
            const trCalls = apiCalls.filter((u) => u.includes("/transcript/")).length;
            pendingResolve({ text: "olá corrigido", edits: {} });
            await pSave;

            // Erro restaura os três botões
            rejectNext = true;
            await editBox.dispatch("click", { target: btnSave });
            const transcriptAfterErr = {
                saveDisabled: btnSave.disabled,
                saveText: btnSave.textContent,
                cancelDisabled: btnCancel.disabled,
                undoDisabled: btnUndo.disabled,
            };

            console.log(JSON.stringify({
                speakersAfterCancel,
                speakersBusy,
                delCalls,
                speakersAfterEmpty,
                importWhileBusy,
                importCalls,
                importAfter,
                transcriptBusy,
                trCalls,
                transcriptAfterErr,
            }));
        })();
        """
    )
    res = _run_node(script)
    assert res["speakersAfterCancel"] is False
    assert res["speakersBusy"] == {
        "rename": True,
        "merge": True,
        "del": True,
        "delText": "Excluindo...",
    }
    assert res["delCalls"] == 1
    assert res["speakersAfterEmpty"] == {
        "rename": True,
        "merge": True,
        "del": True,
        "delText": "Excluir perfil",
        "delAriaBusy": None,
    }
    assert res["importWhileBusy"] == {
        "disabled": True,
        "busy": "true",
        "text": "Importando...",
    }
    assert res["importCalls"] == 1
    assert res["importAfter"] == {
        "disabled": False,
        "busy": None,
        "text": "Importar backup de um arquivo .zip...",
    }
    assert res["transcriptBusy"] == {
        "saveDisabled": True,
        "saveText": "Salvando...",
        "cancelDisabled": True,
        "undoDisabled": True,
    }
    assert res["trCalls"] == 1
    assert res["transcriptAfterErr"] == {
        "saveDisabled": False,
        "saveText": "Salvar",
        "cancelDisabled": False,
        "undoDisabled": False,
    }


def test_css_estilo_aria_busy_com_cursor_wait_e_alto_contraste():
    css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
    assert 'button[aria-busy="true"]' in css
    busy_block = re.search(r'button\[aria-busy="true"\][^{]*\{([^}]*)\}', css)
    assert busy_block is not None
    assert "cursor: wait" in busy_block.group(1)

    hc_blocks = re.findall(r"@media\s*\(forced-colors:\s*active\)\s*\{(.*?)\n\}", css, flags=re.S)
    assert any('button[aria-busy="true"]' in block for block in hc_blocks), (
        'Regra button[aria-busy="true"] ausente em @media (forced-colors: active)'
    )
