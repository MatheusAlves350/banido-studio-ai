"""Testes de persistência, atualização parcial e validação em tempo real da aba Publicar."""

import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, database, main
from app.ai.youtube import parse_chapters_text

STATIC_DIR = Path(__file__).resolve().parent.parent / "app" / "static"


def _seed_completed_video(tmp_path: Path, *, legacy: bool = False) -> tuple[int, Path]:
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True, exist_ok=True)
    mkv = obs_dir / "2026-12-20 20-00-00.mkv"
    mkv.write_bytes(b"fake-mkv-content" * 200)
    srt = mkv.with_suffix(".srt")
    srt.write_text("1\n00:00:00,000 --> 00:00:04,000\nMatheus: Olá pessoal\n", encoding="utf-8")

    conn = database.get_connection()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, game_name, srt_path)
        VALUES (?, ?, 1.2, 3200, 600.0, 1700000000.0, 'completed', 'GTA V', ?)
        """,
        (mkv.name, str(mkv), str(srt)),
    )
    video_id = int(c.lastrowid)
    conn.commit()
    conn.close()

    ai_data = {
        "main_game": "GTA V",
        "session_summary": "Tentamos um golpe no GTA V e tudo deu errado em 10 segundos.",
        "title_options": [
            "GTA V - Como planejamos o golpe e tudo deu errado",
            "GTA V - O plano deu errado em 10 segundos!",
            "GTA V - O plano mais rápido que já falhou",
        ],
        "chapters": [
            {"timestamp": "00:00:00", "title": "Abertura"},
            {"timestamp": "00:02:15", "title": "Preparando o plano"},
            {"timestamp": "00:05:40", "title": "Tudo deu errado"},
        ],
        "topics": [{"timestamp": "00:02:15", "topic": "O golpe", "tags": ["golpe", "plano errado"]}],
        "highlights": [],
        "segments": [{"start": 0.0, "end": 4.0, "speaker": "Matheus", "text": "Olá pessoal"}],
        "video_info": {"width": 3840, "height": 2160, "fps": 60.0},
    }
    if not legacy:
        ai_data["youtube_tags_csv"] = "GTA V, golpe, plano errado, Grupo Banido"
        ai_data["youtube_description"] = (
            "🎮 Tentamos um golpe no GTA V e tudo deu errado em 10 segundos.\n\n00:00:00 - Abertura"
        )

    database.save_video_result(
        video_id=video_id,
        game_name="GTA V",
        duration=600.0,
        mosaic_path="",
        srt_path=str(srt),
        ai_data=ai_data,
    )
    return video_id, mkv


def _setup_isolated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    obs_dir = tmp_path / "obs"
    obs_dir.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "banido_test.db"
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(database, "DB_PATH", db_path)
    database.init_db()
    return TestClient(main.app, headers={"X-Banido-Token": main.API_AUTH_TOKEN})


def test_parse_chapters_text_aceita_hhmmss_e_mmss_e_rejeita_linha_malformada():
    parsed = parse_chapters_text("0:00 - Abertura\n\n02:15 – Preparação\n01:05:40 - Final")
    assert parsed == [
        {"timestamp": "00:00:00", "title": "Abertura"},
        {"timestamp": "00:02:15", "title": "Preparação"},
        {"timestamp": "01:05:40", "title": "Final"},
    ]
    assert parse_chapters_text("") == []

    with pytest.raises(ValueError, match="Linha 2"):
        parse_chapters_text("00:00:00 - Abertura\nlinha sem horario")

    with pytest.raises(ValueError, match="Linha 1"):
        parse_chapters_text("00:75:00 - Horário impossível")


def test_patch_publish_metadata_persiste_recarrega_exporta_e_restaura_original(tmp_path, monkeypatch):
    client = _setup_isolated_app(tmp_path, monkeypatch)
    video_id, mkv = _seed_completed_video(tmp_path)

    initial = client.get(f"/api/video/{video_id}").json()
    orig_desc = initial["data"]["youtube_description"]
    orig_tags = initial["data"]["youtube_tags_csv"]
    orig_chapters = initial["data"]["chapters"]
    orig_first_title = initial["data"]["title_options"][0]

    # 1. Linha de capítulo malformada retorna 400 claro sem corromper banco
    bad = client.patch(
        f"/api/video/{video_id}/publish-metadata",
        json={"chapters_text": "00:00:00 - Abertura\nsem timestamp aqui"},
    )
    assert bad.status_code == 400
    assert "Linha 2" in bad.json()["detail"]

    # 2. Salvar título escolhido, descrição, tags e capítulos editados
    custom_title = "GTA V - O plano deu errado em 10 segundos!"
    custom_desc = "Tentamos um golpe no GTA V e tudo deu errado em 10 segundos.\nDescrição editada manualmente."
    custom_tags = "GTA V, golpe, banido studio"
    custom_chapters = "00:00:00 - Intro editada\n00:01:30 - Plano novo\n00:04:00 - Caos total"

    res = client.patch(
        f"/api/video/{video_id}/publish-metadata",
        json={
            "title": custom_title,
            "youtube_description": custom_desc,
            "youtube_tags_csv": custom_tags,
            "chapters_text": custom_chapters,
        },
    )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["chosen_title"] == custom_title
    assert body["youtube_description"] == custom_desc
    assert body["youtube_tags_csv"] == custom_tags
    assert body["chapters_text"] == custom_chapters

    # 3. Recarregar o vídeo preserva todos os metadados editados
    reloaded = client.get(f"/api/video/{video_id}").json()
    assert reloaded["chosen_title"] == custom_title
    assert reloaded["data"]["youtube_description"] == custom_desc
    assert reloaded["data"]["youtube_tags_csv"] == custom_tags
    assert [c["title"] for c in reloaded["data"]["chapters"]] == ["Intro editada", "Plano novo", "Caos total"]

    # 4. Exportar capítulos em .txt grava no disco os capítulos editados e salvos
    exp = client.post(f"/api/chapters/export/{video_id}")
    assert exp.status_code == 200
    txt_path = mkv.with_name(f"{mkv.stem} - capitulos.txt")
    assert txt_path.exists()
    assert txt_path.read_text(encoding="utf-8").strip() == custom_chapters

    # 5. Restaurar original recupera o conteúdo gerado pela IA
    restored = client.patch(
        f"/api/video/{video_id}/publish-metadata",
        json={"restore_original": True},
    )
    assert restored.status_code == 200
    rbody = restored.json()
    assert rbody["restored"] is True
    assert rbody["chosen_title"] == orig_first_title
    assert rbody["youtube_description"] == orig_desc
    assert rbody["youtube_tags_csv"] == orig_tags
    assert rbody["chapters"] == orig_chapters


def test_restore_original_funciona_em_video_legado_sem_snapshot(tmp_path, monkeypatch):
    client = _setup_isolated_app(tmp_path, monkeypatch)
    video_id, _ = _seed_completed_video(tmp_path, legacy=True)

    res = client.patch(f"/api/video/{video_id}/publish-metadata", json={"restore_original": True})
    assert res.status_code == 200
    body = res.json()
    assert body["restored"] is True
    assert body["chosen_title"] == "GTA V - Como planejamos o golpe e tudo deu errado"
    assert "GTA V" in body["youtube_tags_csv"]
    assert "Tentamos um golpe" in body["youtube_description"]


def test_post_validate_metadata_valida_rascunho_em_tempo_real_e_get_continua_compativel(tmp_path, monkeypatch):
    client = _setup_isolated_app(tmp_path, monkeypatch)
    video_id, _ = _seed_completed_video(tmp_path)

    # GET compatível
    get_res = client.get(f"/api/validate-metadata/{video_id}?title=GTA%20V%20-%20Teste")
    assert get_res.status_code == 200
    assert get_res.json()["ok"] is True

    # POST com rascunho contendo descrição > 5000, tags repetidas e capítulo fora de 00:00:00
    bad_res = client.post(
        f"/api/validate-metadata/{video_id}",
        json={
            "title": "GTA V - Teste",
            "youtube_description": "x" * 5005,
            "youtube_tags_csv": "GTA V, gta v",
            "chapters_text": "00:00:10 - Atrasado\n00:01:00 - Meio",
        },
    )
    assert bad_res.status_code == 200
    bad_data = bad_res.json()
    assert bad_data["ok"] is False
    fields = {i["field"] for i in bad_data["issues"]}
    assert {"descricao", "tags", "capitulos"}.issubset(fields)

    # POST com linha malformada nos capítulos devolve erro claro no validador (HTTP 200)
    syntax_res = client.post(
        f"/api/validate-metadata/{video_id}",
        json={
            "title": "GTA V - Teste",
            "youtube_description": "Tentamos um golpe no GTA V e tudo deu errado em 10 segundos.",
            "youtube_tags_csv": "GTA V, Discord",
            "chapters_text": "00:00:00 - Abertura\nlinha quebrada",
        },
    )
    assert syntax_res.status_code == 200
    syntax_data = syntax_res.json()
    assert syntax_data["ok"] is False
    assert any("Linha 2" in i["message"] for i in syntax_data["issues"] if i["field"] == "capitulos")

    # POST corrigido zera todos os alertas
    ok_res = client.post(
        f"/api/validate-metadata/{video_id}",
        json={
            "title": "GTA V - Plano perfeito",
            "youtube_description": "Tentamos um golpe no GTA V e tudo deu errado em 10 segundos.",
            "youtube_tags_csv": "GTA V, Discord",
            "chapters_text": "00:00:00 - Abertura\n00:01:00 - Meio\n00:02:00 - Fim",
        },
    )
    assert ok_res.status_code == 200
    assert ok_res.json() == {"ok": True, "issues": []}


def test_edicao_de_transcricao_preserva_descricao_editada_manualmente(tmp_path, monkeypatch):
    client = _setup_isolated_app(tmp_path, monkeypatch)
    video_id, _ = _seed_completed_video(tmp_path)

    custom_desc = "Descrição manual que não deve ser sobrescrita pela legenda."
    patch_res = client.patch(
        f"/api/video/{video_id}/publish-metadata",
        json={"youtube_description": custom_desc},
    )
    assert patch_res.status_code == 200

    edit_res = client.post(
        f"/api/video/{video_id}/transcript/edit",
        json={"index": 0, "start": 0.0, "text": "Olá pessoal editado"},
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["youtube_description"] == custom_desc

    reloaded = client.get(f"/api/video/{video_id}").json()
    assert reloaded["data"]["youtube_description"] == custom_desc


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


def test_frontend_partial_updates_rename_regenerate_e_pacote():
    processing_js = (STATIC_DIR / "js" / "processing.js").read_text(encoding="utf-8")
    titles_js = (STATIC_DIR / "js" / "titles.js").read_text(encoding="utf-8")
    pacote_js = (STATIC_DIR / "pacote.js").read_text(encoding="utf-8")
    script = (
        r"""
        global.window = global;
        const docListeners = {};
        class FakeEl {
            constructor(id, tag = "div") {
                this.id = id;
                this.tagName = tag.toUpperCase();
                this.value = "";
                this.textContent = "";
                this.innerText = "";
                this.disabled = false;
                this.hidden = false;
                this.checked = false;
                this.dataset = {};
                this.style = {};
                this.children = [];
                this.listeners = {};
                this.className = "";
            }
            addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
            dispatchEvent(ev) {
                const target = ev.currentTarget || this;
                for (const fn of this.listeners[ev.type] || []) fn({ ...ev, currentTarget: target, target });
                return true;
            }
            appendChild(c) { this.children.push(c); return c; }
            replaceChildren(...items) { this.children = [...items]; }
            focus() {}
            querySelector(sel) {
                if (sel === 'input[type="radio"]') return this.children.find(c => c.tagName === "INPUT") || null;
                if (sel === ".title-option-text") return this.children.find(c => c.className === "title-option-text") || null;
                return null;
            }
            querySelectorAll(sel) {
                if (sel === ".title-option-item") return this.children;
                return [];
            }
        }
        const els = new Map();
        const getEl = (id, tag = "div") => {
            if (!els.has(id)) els.set(id, new FakeEl(id, tag));
            return els.get(id);
        };
        const titleList = getEl("title-options-list");
        const options = ["Opção 1", "Opção 2", "Opção 3"];
        options.forEach((opt, idx) => {
            const item = new FakeEl(`opt-${idx}`, "label");
            item.className = "title-option-item";
            const radio = new FakeEl(`radio-${idx}`, "input");
            radio.value = opt;
            radio.checked = idx === 2;
            const span = new FakeEl(`text-${idx}`, "span");
            span.className = "title-option-text";
            span.textContent = opt;
            item.appendChild(radio);
            item.appendChild(span);
            titleList.appendChild(item);
        });
        getEl("custom-title-input", "input").value = "Opção 3";
        getEl("pack-desc", "textarea");
        getEl("pack-tags", "textarea");
        getEl("pack-chapters", "textarea");
        getEl("select-engine", "select").value = "gemini";
        getEl("btn-apply-rename", "button").textContent = "Renomear arquivo";
        getEl("btn-save-publish", "button");
        getEl("btn-restore-publish-original", "button");
        getEl("pack-save-status", "span");
        getEl("pack-copy-all", "button");

        global.Event = class Event { constructor(type) { this.type = type; } };
        global.document = {
            getElementById: (id) => getEl(id),
            createElement: (tag) => new FakeEl("", tag),
            createTextNode: (txt) => ({ nodeType: 3, textContent: txt }),
            querySelectorAll: (sel) => {
                if (sel === '#title-options-list input[name="title-option"]') {
                    return titleList.children.map(c => c.querySelector('input[type="radio"]'));
                }
                return [];
            },
            addEventListener: (t, fn) => { (docListeners[t] ||= []).push(fn); },
        };

        global.activeVideoId = 7;
        global.studioConfig = { obs_dir: "/tmp/obs" };
        global.allVideos = [{ id: 7, filename: "old.mkv", game_name: "GTA V", chosen_title: "", data: { title_options: [...options] } }];
        const calls = { selectVideo: 0, resetBatch: 0, fetchDetails: 0, updatedRows: [], headerRendered: 0, disabledDuringRename: false };
        global.selectVideo = async () => { calls.selectVideo++; };
        global.resetBatchCutState = () => { calls.resetBatch++; };
        global.fetchVideoDetails = async () => { calls.fetchDetails++; };
        global.updateVideoListRowById = (id) => { calls.updatedRows.push(id); };
        global._renderActiveVideoHeader = () => { calls.headerRendered++; };
        global.loadGameHistory = async () => {};
        global.showInlineFeedback = () => {};
        global.showToast = () => {};
        global.formatApiError = (e) => String(e);
        global.updateStatusBadge = (el, { text }) => { el.textContent = text; };
        global.apiJson = async (url) => {
            if (url === "/api/rename/7") {
                calls.disabledDuringRename = getEl("btn-apply-rename").disabled;
                return { success: true, new_name: "2026-12-20 - GTA V - Opção 3.mkv", new_path: "/tmp/obs/2026-12-20 - GTA V - Opção 3.mkv" };
            }
            if (url === "/api/titles/regenerate/7") {
                return { success: true, title: "Opção 1 mais curta", title_options: ["Opção 1 mais curta", "Opção 2", "Opção 3"] };
            }
            throw new Error("unexpected url " + url);
        };
        """
        + "\n"
        + processing_js
        + "\n"
        + titles_js
        + "\n"
        + pacote_js
        + r"""
        (async () => {
            for (const fn of docListeners["DOMContentLoaded"] || []) fn();
            window.renderPublishPack({
                youtube_description: "Desc inicial",
                youtube_tags_csv: "GTA V",
                chapters: [{ timestamp: "00:00:00", title: "Abertura" }],
            }, { chosenTitle: "Opção 3" });

            // 1. Renomear mantém título e não chama selectVideo/resetBatchCutState
            await applyRename();
            const afterRename = {
                titleInput: getEl("custom-title-input").value,
                chosenTitle: allVideos[0].chosen_title,
                filename: allVideos[0].filename,
                btnDisabledAfter: getEl("btn-apply-rename").disabled,
                disabledDuringRename: calls.disabledDuringRename,
                selectVideoCalls: calls.selectVideo,
                resetBatchCalls: calls.resetBatch,
                updatedRows: calls.updatedRows,
                headerRendered: calls.headerRendered,
            };

            // 2. Regenerar índice 0 enquanto índice 2 está selecionado preserva índice 2
            await regenerateTitle(0, "shorter", new FakeEl("btn-short", "button"));
            const afterRegenOther = {
                titleInput: getEl("custom-title-input").value,
                radio0Value: titleList.children[0].querySelector('input[type="radio"]').value,
                radio2Checked: titleList.children[2].querySelector('input[type="radio"]').checked,
                fetchDetailsCalls: calls.fetchDetails,
            };

            // 3. Editar descrição manualmente marca pendente e bloqueia sobrescrita silenciosa por transcript_edit
            getEl("pack-desc").value = "Desc editada manualmente";
            getEl("pack-desc").dispatchEvent(new Event("input"));
            const dirtyBeforeTranscript = window.hasUnsavedPublishChanges();
            window.updatePublishPackDescription("Desc vinda da transcrição");
            const descAfterTranscript = getEl("pack-desc").value;

            console.log(JSON.stringify({
                afterRename,
                afterRegenOther,
                dirtyBeforeTranscript,
                descAfterTranscript,
                statusText: getEl("pack-save-status").textContent,
                saveBtnDisabled: getEl("btn-save-publish").disabled,
            }));
        })();
        """
    )
    out = _run_node(script)
    assert out["afterRename"]["titleInput"] == "Opção 3"
    assert out["afterRename"]["chosenTitle"] == "Opção 3"
    assert out["afterRename"]["filename"] == "2026-12-20 - GTA V - Opção 3.mkv"
    assert out["afterRename"]["disabledDuringRename"] is True
    assert out["afterRename"]["btnDisabledAfter"] is False
    assert out["afterRename"]["selectVideoCalls"] == 0
    assert out["afterRename"]["resetBatchCalls"] == 0
    assert out["afterRename"]["updatedRows"] == [7]
    assert out["afterRename"]["headerRendered"] == 1

    assert out["afterRegenOther"]["titleInput"] == "Opção 3"
    assert out["afterRegenOther"]["radio0Value"] == "Opção 1 mais curta"
    assert out["afterRegenOther"]["radio2Checked"] is True
    assert out["afterRegenOther"]["fetchDetailsCalls"] == 0

    assert out["dirtyBeforeTranscript"] is True
    assert out["descAfterTranscript"] == "Desc editada manualmente"
    assert out["statusText"] == "Alterações pendentes"
    assert out["saveBtnDisabled"] is False
