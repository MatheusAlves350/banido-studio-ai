"""Testes automatizados dos helpers ARIA em utils.js e cabeçalhos acessíveis de tabela.

Cobre WCAG 2.2 SC 1.3.1 (Info and Relationships) e SC 3.3.1 (Error Identification):
- Helpers reutilizáveis de aria-describedby e estado de erro em app/static/js/utils.js.
- Vínculo determinístico de ajuda e erro em app/static/env-settings.js.
- Cabeçalhos semânticos com scope="col" e texto acessível via .sr-only em app/static/backup.js
  e padronização com scope="col" em app/static/obs.js.
"""

import functools
import http.server
import json
import subprocess
import threading
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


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


def test_contrato_helpers_aria_e_cabecalhos_de_tabela():
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    env_js = (STATIC_DIR / "env-settings.js").read_text(encoding="utf-8")
    backup_js = (STATIC_DIR / "backup.js").read_text(encoding="utf-8")
    obs_js = (STATIC_DIR / "obs.js").read_text(encoding="utf-8")

    # Ordem de carregamento: utils.js disponível antes de env-settings.js, backup.js e obs.js
    assert html.index("/static/js/utils.js") < html.index("/static/env-settings.js")
    assert html.index("/static/js/utils.js") < html.index("/static/backup.js")
    assert html.index("/static/js/utils.js") < html.index("/static/obs.js")

    # Helpers compartilhados em utils.js
    for fn in (
        "function addDescribedBy(",
        "function removeDescribedBy(",
        "function setFieldError(",
        "function clearFieldErrorState(",
    ):
        assert fn in utils_js

    # env-settings.js usa os helpers compartilhados e gera IDs determinísticos sem role="alert" por campo
    assert "setFieldError(" in env_js
    assert "clearFieldErrorState(" in env_js
    assert 'id="env-${key}-help"' in env_js
    assert 'id="env-${key}-error"' in env_js
    assert 'aria-describedby="${id}-help"' in env_js
    assert 'role="alert"' not in env_js

    # backup.js e obs.js padronizam scope="col" e eliminam <th> vazio
    assert (
        '<thead><tr><th scope="col">Data</th><th scope="col">Tipo</th><th scope="col">Tamanho</th>'
        '<th scope="col"><span class="sr-only">Ações</span></th></tr></thead>' in backup_js
    )
    assert (
        '<thead><tr><th scope="col">Fonte no OBS</th><th scope="col">Faixas hoje</th>'
        '<th scope="col">Função</th><th scope="col">Ficará em</th></tr></thead>' in obs_js
    )


def test_helpers_aria_em_utils_js_via_node():
    utils_js = (STATIC_DIR / "js" / "utils.js").read_text(encoding="utf-8")
    script = (
        r"""
        class FakeEl {
            constructor(tag, id = "") {
                this.tagName = tag.toUpperCase();
                this.id = id;
                this.attrs = {};
                this.children = [];
                this.className = "";
                this.textContent = "";
                this.hidden = false;
                this._classes = new Set();
                this.classList = {
                    add: (...c) => c.forEach(x => this._classes.add(x)),
                    remove: (...c) => c.forEach(x => this._classes.delete(x)),
                    contains: (c) => this._classes.has(c),
                };
            }
            setAttribute(k, v) { this.attrs[k] = String(v); }
            getAttribute(k) { return Object.hasOwn(this.attrs, k) ? this.attrs[k] : null; }
            hasAttribute(k) { return Object.hasOwn(this.attrs, k); }
            removeAttribute(k) { delete this.attrs[k]; }
            appendChild(c) { this.children.push(c); return c; }
        }
        global.document = {
            createElement: (tag) => new FakeEl(tag),
            getElementById: () => null,
        };
        """
        + "\n"
        + utils_js
        + r"""
        // 1. addDescribedBy / removeDescribedBy preservam IDs existentes e deduplicam
        const ctrlWithHelp = new FakeEl("input", "env-TEMP");
        ctrlWithHelp.setAttribute("aria-describedby", "env-TEMP-help");
        const errWithHelp = new FakeEl("small", "env-TEMP-error");
        errWithHelp.hidden = true;

        setFieldError(ctrlWithHelp, errWithHelp, "Valor fora do intervalo");
        const afterSetWithHelp = {
            invalidClass: ctrlWithHelp.classList.contains("is-invalid"),
            ariaInvalid: ctrlWithHelp.getAttribute("aria-invalid"),
            describedBy: ctrlWithHelp.getAttribute("aria-describedby"),
            errText: errWithHelp.textContent,
            errHidden: errWithHelp.hidden,
        };

        // Reaplicar o mesmo erro não duplica token em aria-describedby
        setFieldError(ctrlWithHelp, errWithHelp, "Outro erro");
        const describedByAfterDuplicate = ctrlWithHelp.getAttribute("aria-describedby");

        // Limpar preserva o ID de ajuda
        clearFieldErrorState(ctrlWithHelp, errWithHelp);
        const afterClearWithHelp = {
            invalidClass: ctrlWithHelp.classList.contains("is-invalid"),
            ariaInvalid: ctrlWithHelp.getAttribute("aria-invalid"),
            describedBy: ctrlWithHelp.getAttribute("aria-describedby"),
            errText: errWithHelp.textContent,
            errHidden: errWithHelp.hidden,
        };

        // 2. Campo sem texto de ajuda remove aria-describedby ao limpar erro
        const ctrlNoHelp = new FakeEl("input", "env-NOHELP");
        const errNoHelp = new FakeEl("small", "env-NOHELP-error");
        errNoHelp.hidden = true;

        setFieldError(ctrlNoHelp, errNoHelp, "Obrigatório");
        const describedByNoHelpErr = ctrlNoHelp.getAttribute("aria-describedby");

        // setFieldError com mensagem vazia limpa estado
        setFieldError(ctrlNoHelp, errNoHelp, "");
        const afterEmptySetNoHelp = {
            invalidClass: ctrlNoHelp.classList.contains("is-invalid"),
            ariaInvalid: ctrlNoHelp.getAttribute("aria-invalid"),
            hasDescribedBy: ctrlNoHelp.hasAttribute("aria-describedby"),
            errHidden: errNoHelp.hidden,
        };

        // 3. createLabeledField reaproveita addDescribedBy sem perder IDs prévios
        const rawInput = new FakeEl("input");
        rawInput.setAttribute("aria-describedby", "pre-existing");
        const built = createLabeledField({
            id: "demo-field",
            label: "Campo",
            control: rawInput,
            hint: "Texto de ajuda",
            describedBy: ["extra-1", "pre-existing"],
        });

        console.log(JSON.stringify({
            afterSetWithHelp,
            describedByAfterDuplicate,
            afterClearWithHelp,
            describedByNoHelpErr,
            afterEmptySetNoHelp,
            labeledDescribedBy: built.control.getAttribute("aria-describedby"),
            labeledHintId: built.hint.id,
        }));
        """
    )
    out = _run_node(script)

    assert out["afterSetWithHelp"] == {
        "invalidClass": True,
        "ariaInvalid": "true",
        "describedBy": "env-TEMP-help env-TEMP-error",
        "errText": "Valor fora do intervalo",
        "errHidden": False,
    }
    assert out["describedByAfterDuplicate"] == "env-TEMP-help env-TEMP-error"
    assert out["afterClearWithHelp"] == {
        "invalidClass": False,
        "ariaInvalid": None,
        "describedBy": "env-TEMP-help",
        "errText": "",
        "errHidden": True,
    }
    assert out["describedByNoHelpErr"] == "env-NOHELP-error"
    assert out["afterEmptySetNoHelp"] == {
        "invalidClass": False,
        "ariaInvalid": None,
        "hasDescribedBy": False,
        "errHidden": True,
    }
    assert out["labeledDescribedBy"] == "pre-existing extra-1 demo-field-hint"
    assert out["labeledHintId"] == "demo-field-hint"


def _iniciar_servidor_estatico_completo():
    env_payload = {
        "can_pick_folder": False,
        "fields": [
            {
                "key": "BANIDO_OBS_DIR",
                "label": "Pasta de gravações do OBS",
                "kind": "folder",
                "group": "Pastas",
                "advanced": False,
                "help": "Pasta onde o OBS salva os arquivos .mkv.",
            },
            {
                "key": "BANIDO_HOST_NAME",
                "label": "Nome do apresentador",
                "kind": "text",
                "group": "Identidade",
                "advanced": False,
                "help": "",
            },
            {
                "key": "BANIDO_AI_TEMPERATURE",
                "label": "Temperatura da IA",
                "kind": "number",
                "group": "Opções avançadas",
                "advanced": True,
                "minimum": 0,
                "maximum": 2,
                "integer": False,
                "help": "Controla a criatividade das respostas (0 a 2).",
            },
        ],
        "values": {
            "BANIDO_OBS_DIR": "C:\\Videos",
            "BANIDO_HOST_NAME": "Matheus",
            "BANIDO_AI_TEMPERATURE": "0.7",
        },
    }
    backup_payload = {
        "folder": "D:\\Backups\\BanidoStudio",
        "privacy_notice": "As chaves de API nunca são incluídas.",
        "backups": [
            {
                "name": "banido-backup-2026-12-26.zip",
                "modified": "26/12/2026 10:00",
                "kind": "manual",
                "size_mb": "4.2",
            },
            {
                "name": "banido-backup-2026-12-19.zip",
                "modified": "19/12/2026 09:30",
                "kind": "auto",
                "size_mb": "3.9",
            },
        ],
    }
    obs_state_payload = {
        "found": True,
        "obs_running": False,
        "scene_name": "Cenas_Principal",
        "profile_name": "Gravacao",
        "base_hash": "abc123",
        "can_undo": False,
        "default_layout": "6",
        "layouts": [
            {"id": "6", "label": "6 faixas", "help": "Mix + 5 faixas separadas"},
        ],
        "roles": [
            {"id": "mic", "label": "Microfone"},
            {"id": "discord", "label": "Discord"},
        ],
        "sources": [
            {"key": "mic_1", "name": "Mic/Aux", "tracks_now": [1, 2], "role": "mic"},
            {"key": "disc_1", "name": "Discord", "tracks_now": [1, 3], "role": "discord"},
        ],
    }
    obs_preview_payload = {
        "plan": [
            {"key": "mic_1", "tracks_new": [1, 2]},
            {"key": "disc_1", "tracks_new": [1, 3]},
        ],
        "diff": [],
        "simple_mode_warning": "",
    }

    class Handler(http.server.SimpleHTTPRequestHandler):
        def _send_json(self, status: int, data: dict):
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            caminho = self.path.split("?", 1)[0]
            if caminho == "/":
                self.path = "/index.html"
                return super().do_GET()
            if caminho.startswith("/static/"):
                self.path = caminho[len("/static") :]
                return super().do_GET()
            if caminho == "/api/setup/check":
                return self._send_json(200, {"items": [], "errors": 0})
            if caminho == "/api/setup":
                return self._send_json(200, {"needs_setup": False})
            if caminho == "/api/env-settings":
                return self._send_json(200, env_payload)
            if caminho == "/api/backup/status":
                return self._send_json(200, backup_payload)
            if caminho == "/api/obs/state":
                return self._send_json(200, obs_state_payload)
            if caminho.startswith("/api/"):
                return self._send_json(200, {})
            self.send_error(404)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            caminho = self.path.split("?", 1)[0]
            if caminho == "/api/env-settings":
                payload = json.loads(raw.decode("utf-8"))
                vals = payload.get("values", {})
                errors = {}
                if not str(vals.get("BANIDO_HOST_NAME", "")).strip():
                    errors["BANIDO_HOST_NAME"] = "Informe o nome do apresentador."
                try:
                    temp = float(vals.get("BANIDO_AI_TEMPERATURE", "0.7"))
                    if temp < 0 or temp > 2:
                        errors["BANIDO_AI_TEMPERATURE"] = "Use um valor entre 0 e 2."
                except ValueError:
                    errors["BANIDO_AI_TEMPERATURE"] = "Informe um número válido."
                if errors:
                    return self._send_json(400, {"detail": "Corrija os campos inválidos.", "errors": errors})
                return self._send_json(200, {"ok": True, "restart_needed": False, "restart_supported": False})
            if caminho == "/api/obs/preview":
                return self._send_json(200, obs_preview_payload)
            return self._send_json(200, {})

        def log_message(self, format, *args):  # noqa: A002
            pass

    handler = functools.partial(Handler, directory=str(STATIC_DIR))
    servidor = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=servidor.serve_forever, daemon=True)
    thread.start()
    return servidor, thread


def test_fluxo_erro_env_settings_e_tabelas_backup_obs_no_navegador():
    playwright_sync = pytest.importorskip("playwright.sync_api")

    servidor, thread = _iniciar_servidor_estatico_completo()
    porta = servidor.server_address[1]
    try:
        with playwright_sync.sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"Chromium do Playwright indisponível: {exc}")
            try:
                page = browser.new_page(viewport={"width": 1280, "height": 900})
                page.add_init_script(
                    """() => {
                        window.localStorage.setItem("banido_tour_visto", "1");
                        window.localStorage.setItem(
                            "banido_dicas_vistas",
                            JSON.stringify(["inicio", "processar", "vozes", "publicar"])
                        );
                    }"""
                )
                page.goto(f"http://127.0.0.1:{porta}/", wait_until="networkidle")

                for theme in ("dark", "light"):
                    page.evaluate(f'() => document.documentElement.setAttribute("data-theme", "{theme}")')

                    # 1. Carregar Configurações Avançadas e validar estado inicial de ajuda e erro
                    page.evaluate(
                        """async () => {
                            const dlg = document.getElementById("settings-modal");
                            if (!dlg.open) dlg.showModal();
                            document.getElementById("settings-tab-btn-env").click();
                            await window.BanidoEnvSettings.load();
                        }"""
                    )

                    initial = page.evaluate(
                        """() => {
                            const temp = document.getElementById("env-BANIDO_AI_TEMPERATURE");
                            const tempHelp = document.getElementById("env-BANIDO_AI_TEMPERATURE-help");
                            const tempErr = document.getElementById("env-BANIDO_AI_TEMPERATURE-error");
                            const host = document.getElementById("env-BANIDO_HOST_NAME");
                            const hostErr = document.getElementById("env-BANIDO_HOST_NAME-error");
                            const roleAlerts = document.querySelectorAll("#env-body .env-field-error[role='alert']").length;
                            return {
                                tempDescribedBy: temp.getAttribute("aria-describedby"),
                                tempHelpExists: Boolean(tempHelp),
                                tempErrHidden: tempErr.hidden,
                                hostDescribedBy: host.getAttribute("aria-describedby"),
                                hostErrExists: Boolean(hostErr),
                                roleAlerts,
                            };
                        }"""
                    )
                    assert initial == {
                        "tempDescribedBy": "env-BANIDO_AI_TEMPERATURE-help",
                        "tempHelpExists": True,
                        "tempErrHidden": True,
                        "hostDescribedBy": None,
                        "hostErrExists": True,
                        "roleAlerts": 0,
                    }

                    # 2. Disparar erros múltiplos e validar vínculo aria-invalid + aria-describedby
                    after_errors = page.evaluate(
                        """async () => {
                            document.getElementById("env-BANIDO_HOST_NAME").value = "";
                            document.getElementById("env-BANIDO_AI_TEMPERATURE").value = "9.5";
                            await window.BanidoEnvSettings.save();
                            const temp = document.getElementById("env-BANIDO_AI_TEMPERATURE");
                            const tempErr = document.getElementById("env-BANIDO_AI_TEMPERATURE-error");
                            const host = document.getElementById("env-BANIDO_HOST_NAME");
                            const hostErr = document.getElementById("env-BANIDO_HOST_NAME-error");
                            const details = temp.closest("details.env-group");
                            return {
                                activeId: document.activeElement?.id || null,
                                detailsOpen: Boolean(details?.open),
                                tempAriaInvalid: temp.getAttribute("aria-invalid"),
                                tempDescribedBy: temp.getAttribute("aria-describedby"),
                                tempErrText: tempErr.textContent,
                                tempErrHidden: tempErr.hidden,
                                hostAriaInvalid: host.getAttribute("aria-invalid"),
                                hostDescribedBy: host.getAttribute("aria-describedby"),
                                hostErrText: hostErr.textContent,
                                hostErrHidden: hostErr.hidden,
                                feedbackText: document.getElementById("env-feedback").textContent,
                            };
                        }"""
                    )
                    assert after_errors["activeId"] == "env-BANIDO_HOST_NAME"
                    assert after_errors["detailsOpen"] is True
                    assert after_errors["tempAriaInvalid"] == "true"
                    assert after_errors["tempDescribedBy"] == (
                        "env-BANIDO_AI_TEMPERATURE-help env-BANIDO_AI_TEMPERATURE-error"
                    )
                    assert after_errors["tempErrText"] == "Use um valor entre 0 e 2."
                    assert after_errors["tempErrHidden"] is False
                    assert after_errors["hostAriaInvalid"] == "true"
                    assert after_errors["hostDescribedBy"] == "env-BANIDO_HOST_NAME-error"
                    assert after_errors["hostErrText"] == "Informe o nome do apresentador."
                    assert after_errors["hostErrHidden"] is False
                    assert "2 campos" in after_errors["feedbackText"]

                    # 3. Editar cada campo limpa erro e preserva apenas o ID de ajuda quando existir
                    after_edit = page.evaluate(
                        """() => {
                            const temp = document.getElementById("env-BANIDO_AI_TEMPERATURE");
                            temp.value = "0.8";
                            temp.dispatchEvent(new Event("input", { bubbles: true }));
                            const host = document.getElementById("env-BANIDO_HOST_NAME");
                            host.value = "Matheus";
                            host.dispatchEvent(new Event("input", { bubbles: true }));
                            return {
                                tempAriaInvalid: temp.getAttribute("aria-invalid"),
                                tempDescribedBy: temp.getAttribute("aria-describedby"),
                                tempErrHidden: document.getElementById("env-BANIDO_AI_TEMPERATURE-error").hidden,
                                hostAriaInvalid: host.getAttribute("aria-invalid"),
                                hostDescribedBy: host.getAttribute("aria-describedby"),
                                hostErrHidden: document.getElementById("env-BANIDO_HOST_NAME-error").hidden,
                            };
                        }"""
                    )
                    assert after_edit == {
                        "tempAriaInvalid": None,
                        "tempDescribedBy": "env-BANIDO_AI_TEMPERATURE-help",
                        "tempErrHidden": True,
                        "hostAriaInvalid": None,
                        "hostDescribedBy": None,
                        "hostErrHidden": True,
                    }

                    # 4. Tabela de backups: 4 <th> com scope="col" e quarto <th> acessível via .sr-only
                    page.evaluate(
                        """async () => {
                            document.getElementById("settings-tab-btn-backup").click();
                            await window.BanidoBackupSettings.load();
                        }"""
                    )
                    backup_headers = page.evaluate(
                        """() => Array.from(document.querySelectorAll("#backup-list table thead th")).map(th => ({
                            scope: th.getAttribute("scope"),
                            text: th.textContent.trim(),
                            hasSrOnly: Boolean(th.querySelector(".sr-only")),
                        }))"""
                    )
                    assert backup_headers == [
                        {"scope": "col", "text": "Data", "hasSrOnly": False},
                        {"scope": "col", "text": "Tipo", "hasSrOnly": False},
                        {"scope": "col", "text": "Tamanho", "hasSrOnly": False},
                        {"scope": "col", "text": "Ações", "hasSrOnly": True},
                    ]

                    # Fechar modal de configurações antes de abrir o modal do OBS
                    page.evaluate('() => document.getElementById("settings-modal").close()')

                    # 5. Tabela do modal do OBS: 4 <th> com scope="col"
                    page.click("#btn-sidebar-tools")
                    page.click("#btn-open-obs")
                    page.wait_for_selector("#obs-body table.obs-table thead th")
                    obs_headers = page.evaluate(
                        """() => Array.from(document.querySelectorAll("#obs-body table.obs-table thead th")).map(th => ({
                            scope: th.getAttribute("scope"),
                            text: th.textContent.trim(),
                        }))"""
                    )
                    assert obs_headers == [
                        {"scope": "col", "text": "Fonte no OBS"},
                        {"scope": "col", "text": "Faixas hoje"},
                        {"scope": "col", "text": "Função"},
                        {"scope": "col", "text": "Ficará em"},
                    ]
                    page.click("#obs-close")
            finally:
                browser.close()
    finally:
        servidor.shutdown()
        servidor.server_close()
        thread.join(timeout=2)
