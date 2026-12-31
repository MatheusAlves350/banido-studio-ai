"""Testes de validação de legibilidade de legendas (backend, API e paridade JS)."""

import json
import os
from pathlib import Path
import subprocess
import time

from fastapi.testclient import TestClient

from app.transcription.srt import format_srt_content
from app.transcription.subtitle_checks import (
    ISSUE_CATEGORIES,
    MAX_CPS,
    MAX_DURATION_SEC,
    MAX_LINE_CHARS,
    MAX_TOTAL_CHARS,
    MIN_DURATION_SEC,
    analyze_subtitle_issues,
    check_segment_issues,
    format_srt_segment_text,
)

STATIC_JS = Path(__file__).resolve().parent.parent / "app" / "static" / "js"


def _run_node(script: str) -> dict:
    res = subprocess.run(
        ["node"],
        input=script,
        encoding="utf-8",
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Node falhou (exit {res.returncode}):\n{res.stderr}"
    return json.loads(res.stdout)


def test_detecta_todas_as_cinco_categorias_e_limites():
    segments = [
        # 0: ideal (2.0s, "[Ana]: Tudo certo aqui." = 23 chars -> 11.5 cps)
        {"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "Tudo certo aqui."},
        # 1: cps_high (1.0s, "[Ana]: Precisamos correr muito agora!" = 37 chars -> 37.0 cps)
        {"start": 2.0, "end": 3.0, "speaker": "Ana", "text": "Precisamos correr muito agora!"},
        # 2: line_too_long (5.0s, >42 chars, <=20 cps)
        {
            "start": 3.0,
            "end": 8.0,
            "speaker": "Narrador",
            "text": "Quando a equipe chegou ao laboratório central tudo mudou.",
        },
        # 3: too_short (0.5s < 0.8s; texto curto para não disparar line_too_long)
        {"start": 8.0, "end": 8.5, "speaker": "Ana", "text": "Oi!"},
        # 4: too_long (7.5s > 7.0s)
        {"start": 9.0, "end": 16.5, "speaker": "Beto", "text": "Beleza."},
        # 5: time_overlap (end=19.2 > next.start=18.5)
        {"start": 17.0, "end": 19.2, "speaker": "Ana", "text": "Espera aí."},
        # 6: voice overlap (overlap=True) SEM sobreposição de horários com a próxima
        {"start": 18.5, "end": 21.0, "speaker": "Beto", "text": "Calma.", "overlap": True},
        # 7: multi_speaker SEM sobreposição de horários
        {"start": 21.0, "end": 23.0, "speaker": "Vários", "text": "Bora!", "multi_speaker": True},
    ]

    report = analyze_subtitle_issues(segments)
    assert report["total_segments"] == len(segments)
    assert report["thresholds"] == {
        "max_cps": MAX_CPS,
        "max_line_chars": MAX_LINE_CHARS,
        "max_total_chars": MAX_TOTAL_CHARS,
        "min_duration_sec": MIN_DURATION_SEC,
        "max_duration_sec": MAX_DURATION_SEC,
    }
    assert "0" not in report["issues_by_index"]
    assert report["issues_by_index"]["1"] == ["cps_high"]
    assert report["issues_by_index"]["2"] == ["line_too_long"]
    assert report["issues_by_index"]["3"] == ["too_short"]
    assert report["issues_by_index"]["4"] == ["too_long"]
    assert report["issues_by_index"]["5"] == ["time_overlap"]
    # overlap/multi_speaker de voz não gera time_overlap quando horários não se cruzam
    assert "6" not in report["issues_by_index"]
    assert "7" not in report["issues_by_index"]

    assert report["counts"] == {
        "cps_high": 1,
        "line_too_long": 1,
        "too_short": 1,
        "too_long": 1,
        "time_overlap": 1,
    }
    assert report["total_segments_with_issues"] == 5
    assert report["total_issues"] == 5


def test_limites_exatos_nao_disparam_falso_positivo():
    # Exatamente 0.8s, 16 chars -> 20.0 cps exatos; end == next.start
    seg_a = {"start": 0.0, "end": 0.8, "speaker": "A", "text": "12345678901"}  # "[A]: 12345678901" = 16 chars
    # Exatamente 7.0s, 42 chars -> 6.0 cps
    seg_b = {"start": 0.8, "end": 7.8, "speaker": "Ana", "text": "a" * 35}  # "[Ana]: " (7) + 35 = 42 chars
    res_a = check_segment_issues(seg_a, seg_b)
    res_b = check_segment_issues(seg_b, None)
    assert res_a["issues"] == []
    assert res_a["cps"] == 20.0
    assert res_b["issues"] == []
    assert res_b["max_line_chars"] == 42


def test_consistencia_com_format_srt_content():
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "  Olá mundo  "},
        {"start": 2.0, "end": 4.0, "speaker": "Beto", "text": "Fala simultânea", "overlap": True},
        {"start": 4.0, "end": 6.0, "speaker": "Carlos", "text": "Todos juntos", "multi_speaker": True},
        {"start": 6.0, "end": 8.0, "speaker": "", "text": "Sem nome"},
    ]
    srt = format_srt_content(segments)
    blocks = [b for b in srt.strip().split("\n\n") if b.strip()]
    assert len(blocks) == len(segments)
    for idx, (block, seg) in enumerate(zip(blocks, segments, strict=True)):
        lines = block.splitlines()
        assert lines[0] == str(idx + 1)
        assert lines[2] == format_srt_segment_text(seg)
        checked = check_segment_issues(seg)
        assert checked["display_text"] == lines[2]
        assert checked["chars"] == len(lines[2])


def test_rota_transcript_issues_autenticacao_e_atualizacao_apos_edicao(tmp_path, monkeypatch):
    from app import config
    from app import database as db
    from app import main as m
    from app.transcription import edits as ed
    from app.transcription import glossary

    obs = tmp_path / "obs"
    obs.mkdir()
    monkeypatch.setattr(config, "OBS_RECORDINGS_DIR", obs)
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "issues.db")
    monkeypatch.setattr(db, "SETTINGS_JSON_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ed, "EDITS_DIR", tmp_path / "edicoes")
    monkeypatch.setattr(glossary, "GLOSSARY_PATH", tmp_path / "glossario.txt")
    monkeypatch.setattr("app.routers.transcript.list_known_voice_names", lambda exclude_host=False: [])
    db.init_db()

    mkv = obs / "partida.mkv"
    mkv.write_bytes(b"x")
    os.utime(mkv, (time.time() - 3600, time.time() - 3600))
    db.sync_obs_videos(obs)
    vid = db.get_all_videos()[0]["id"]
    segs = [
        {"start": 0.0, "end": 1.5, "speaker": "Carlos", "text": "Precisamos enviar os arquivos finais antes de sair."},
        {"start": 1.4, "end": 3.5, "speaker": "Ana", "text": "Certo."},
    ]
    db.save_video_result(vid, "CS2", 3.5, "", str(mkv.with_suffix(".srt")), {"segments": segs, "hype_scores": []})

    client = TestClient(m.app)
    headers = {"X-Banido-Token": m.API_AUTH_TOKEN}

    # Sem token deve recusar
    unauth = client.get(f"/api/video/{vid}/transcript/issues")
    assert unauth.status_code in (401, 403)

    # Vídeo inexistente retorna 404
    missing = client.get("/api/video/999999/transcript/issues", headers=headers)
    assert missing.status_code == 404

    # Com token retorna avisos esperados
    resp = client.get(f"/api/video/{vid}/transcript/issues", headers=headers)
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert set(payload["counts"].keys()) == set(ISSUE_CATEGORIES)
    assert payload["issues_by_index"]["0"] == ["cps_high", "line_too_long", "time_overlap"]
    assert "1" not in payload["issues_by_index"]
    assert payload["counts"]["cps_high"] == 1
    assert payload["counts"]["line_too_long"] == 1
    assert payload["counts"]["time_overlap"] == 1

    # Encurta texto via rota de edição e confirma que cps_high e line_too_long somem (mantendo time_overlap)
    edit_resp = client.post(
        f"/api/video/{vid}/transcript/edit",
        json={"index": 0, "start": 0.0, "text": "Vamos enviar."},
        headers=headers,
    )
    assert edit_resp.status_code == 200, edit_resp.text

    after = client.get(f"/api/video/{vid}/transcript/issues", headers=headers).json()
    assert after["issues_by_index"]["0"] == ["time_overlap"]
    assert after["counts"]["cps_high"] == 0
    assert after["counts"]["line_too_long"] == 0
    assert after["counts"]["time_overlap"] == 1


def test_paridade_js_e_navegacao_autoexpansao_e_medidor_ao_vivo():
    segments = [
        {"start": 0.0, "end": 2.0, "speaker": "Ana", "text": "Fala normal."},
        {"start": 2.0, "end": 3.0, "speaker": "Ana", "text": "Texto muito rápido para um segundo apenas!"},
        {
            "start": 3.0,
            "end": 8.0,
            "speaker": "Narrador",
            "text": "Linha bem longa que passa facilmente de quarenta e dois caracteres.",
        },
        {"start": 8.0, "end": 8.4, "speaker": "Ana", "text": "Curta."},
        {"start": 9.0, "end": 17.0, "speaker": "Beto", "text": "Longa."},
        {"start": 17.0, "end": 19.5, "speaker": "Ana", "text": "Sobreposta."},
        {"start": 19.0, "end": 21.0, "speaker": "Beto", "text": "Voz simultânea.", "overlap": True},
        {"start": 21.0, "end": 23.0, "speaker": "Vários", "text": "Todos.", "multi_speaker": True},
    ]
    py_report = analyze_subtitle_issues(segments)

    checks_js = (STATIC_JS / "transcript_checks.js").read_text(encoding="utf-8")
    transcript_js = (STATIC_JS / "transcript.js").read_text(encoding="utf-8")
    edit_js = (STATIC_JS / "transcript_edit.js").read_text(encoding="utf-8")

    script = f"""
const vm = require("vm");

class MockFragment {{
    constructor() {{ this.isFragment = true; this.children = []; }}
    appendChild(child) {{ this.children.push(child); return child; }}
}}

class MockEl {{
    constructor(tag, id = "") {{
        this.tagName = String(tag || "div").toUpperCase();
        this.id = id;
        this.className = "";
        this.textContent = "";
        this._innerHTML = "";
        this.value = "";
        this.checked = false;
        this.disabled = false;
        this.hidden = false;
        this.title = "";
        this.dataset = {{}};
        this.style = {{}};
        this.attributes = {{}};
        this.children = [];
        this.listeners = {{}};
        this.scrolled = 0;
        this._classes = new Set();
        this.classList = {{
            add: (...c) => c.forEach(x => this._classes.add(x)),
            remove: (...c) => c.forEach(x => this._classes.delete(x)),
            contains: (x) => this._classes.has(x),
            toggle: (x, f) => {{
                const next = f === undefined ? !this._classes.has(x) : Boolean(f);
                if (next) this._classes.add(x); else this._classes.delete(x);
                return next;
            }},
        }};
    }}
    set innerHTML(val) {{
        this._innerHTML = String(val);
        if (this._innerHTML.includes("transcript-edit-top")) {{
            this._byRole = {{
                "edit-index": new MockEl("span"),
                "live-metrics": new MockEl("div"),
                "metric-summary": new MockEl("span"),
                "metric-cps": new MockEl("span"),
                "metric-extra": new MockEl("span"),
                "msg": new MockEl("small"),
            }};
            this._speakerSel = new MockEl("select");
            this._textarea = new MockEl("textarea");
        }}
        if (this._innerHTML.includes("transcript-row-text")) {{
            this._rowText = new MockEl("div");
            this._rowBody = new MockEl("span");
            this._rowText.appendChild(this._rowBody);
        }}
    }}
    get innerHTML() {{ return this._innerHTML; }}
    appendChild(child) {{
        if (child && child.isFragment) this.children.push(...child.children);
        else this.children.push(child);
        return child;
    }}
    insertBefore(child) {{ this.children.unshift(child); return child; }}
    replaceChildren(...args) {{
        this.children = [];
        for (const a of args) {{
            if (a && a.isFragment) this.children.push(...a.children);
            else if (a) this.children.push(a);
        }}
    }}
    addEventListener(type, fn) {{
        if (!this.listeners[type]) this.listeners[type] = [];
        this.listeners[type].push(fn);
    }}
    dispatch(type, ev = {{}}) {{
        for (const fn of this.listeners[type] || []) fn(ev);
    }}
    setAttribute(k, v) {{ this.attributes[k] = String(v); }}
    closest() {{ return null; }}
    focus() {{}}
    scrollIntoView() {{ this.scrolled++; }}
    querySelector(sel) {{
        if (sel === ".transcript-row-text") return this._rowText || null;
        if (sel === ".transcript-row-body") return this._rowBody || null;
        if (sel === ".transcript-row-actions") return this.children.find(c => c.className === "transcript-row-actions") || new MockEl("div");
        if (sel === ".transcript-edit-speaker") return this._speakerSel || null;
        if (sel === "textarea") return this._textarea || null;
        const m = sel.match(/^\\[data-role=([^\\]]+)\\]$/);
        if (m && this._byRole) return this._byRole[m[1]] || null;
        return null;
    }}
    querySelectorAll(sel) {{
        if (sel === ".transcript-row") return this.children.filter(c => c.className === "transcript-row");
        return [];
    }}
}}

const els = {{
    "tab-transcricao": new MockEl("div", "tab-transcricao"),
    "transcript-count-badge": new MockEl("span", "transcript-count-badge"),
    "transcript-issues-badge": new MockEl("span", "transcript-issues-badge"),
    "transcript-overlap-badge": new MockEl("span", "transcript-overlap-badge"),
    "transcript-search-input": new MockEl("input", "transcript-search-input"),
    "transcript-speaker-filter": new MockEl("select", "transcript-speaker-filter"),
    "transcript-overlap-only": new MockEl("input", "transcript-overlap-only"),
    "transcript-issues-only": new MockEl("input", "transcript-issues-only"),
    "transcript-issue-category": new MockEl("select", "transcript-issue-category"),
    "btn-transcript-prev-issue": new MockEl("button", "btn-transcript-prev-issue"),
    "btn-transcript-next-issue": new MockEl("button", "btn-transcript-next-issue"),
    "transcript-match-count": new MockEl("span", "transcript-match-count"),
    "transcript-results-list": new MockEl("div", "transcript-results-list"),
    "transcript-pagination": new MockEl("div", "transcript-pagination"),
    "btn-transcript-load-more": new MockEl("button", "btn-transcript-load-more"),
}};

const announcements = [];
const sandbox = {{
    console,
    setTimeout,
    clearTimeout,
    activeVideoId: 1,
    activeSegments: [],
    allVideos: [],
    document: {{
        getElementById: (id) => els[id] || null,
        createElement: (tag) => new MockEl(tag),
        createDocumentFragment: () => new MockFragment(),
        createTextNode: (t) => ({{ textContent: t }}),
    }},
    escapeHtml: (s) => String(s ?? ""),
    formatSecondsToHHMMSS: (s) => String(Number(s || 0).toFixed(1)),
    announceStatus: (msg) => announcements.push(msg),
    scrollIntoViewRespectingMotion: (el) => {{ if (el && el.scrollIntoView) el.scrollIntoView(); }},
}};
vm.createContext(sandbox);
vm.runInContext({json.dumps(checks_js)}, sandbox);
vm.runInContext({json.dumps(transcript_js)}, sandbox);
vm.runInContext({json.dumps(edit_js)}, sandbox);

const paritySegments = {json.dumps(segments)};
const jsReport = sandbox.analyzeTranscriptIssues(paritySegments);

// Teste de auto-expansão além de 150 falas + filtro + F8 / Shift+F8
const longSegments = [];
for (let i = 0; i < 200; i++) {{
    longSegments.push({{
        start: i * 10.0,
        end: i * 10.0 + 2.0,
        speaker: "Ana",
        text: "Fala ok.",
    }});
}}
longSegments[179] = {{
    start: 179 * 10.0,
    end: 179 * 10.0 + 1.0,
    speaker: "Ana",
    text: "Fala muito rápida depois da página inicial!",
}};
longSegments[185] = {{
    start: 185 * 10.0,
    end: 185 * 10.0 + 8.5,
    speaker: "Ana",
    text: "Longa.",
}};

sandbox.setupTranscriptExplorer(longSegments);
const initialRendered = els["transcript-results-list"].children.length;
const badgeText = els["transcript-issues-badge"].textContent;

// Dispara F8 no painel da aba Legenda -> deve expandir paginação e ir para 179
let prevented = false;
els["tab-transcricao"].dispatch("keydown", {{
    key: "F8",
    shiftKey: false,
    ctrlKey: false,
    altKey: false,
    metaKey: false,
    preventDefault: () => {{ prevented = true; }},
}});
const afterFirstF8Count = els["transcript-results-list"].children.length;
const currentRowAfterF8 = els["transcript-results-list"].children.find(r => r.classList.contains("is-issue-current"));

// Dispara Shift+F8 -> deve voltar para o último aviso (185) por wrap-around
els["tab-transcricao"].dispatch("keydown", {{
    key: "F8",
    shiftKey: true,
    ctrlKey: false,
    altKey: false,
    metaKey: false,
    preventDefault: () => {{}},
}});
const currentRowAfterShiftF8 = els["transcript-results-list"].children.find(r => r.classList.contains("is-issue-current"));

// Filtro "Só com problemas"
els["transcript-issues-only"].checked = true;
els["transcript-issues-only"].dispatch("change");
const filteredIssuesOnlyCount = els["transcript-results-list"].children.length;

// Filtro por categoria "too_long"
els["transcript-issue-category"].value = "too_long";
els["transcript-issue-category"].dispatch("change");
const filteredTooLongCount = els["transcript-results-list"].children.length;

// Teste do medidor ao vivo em startTranscriptEdit
els["transcript-issues-only"].checked = false;
els["transcript-issue-category"].value = "";
sandbox.setupTranscriptExplorer(paritySegments);
const fastRow = els["transcript-results-list"].children[1];
sandbox.startTranscriptEdit(fastRow, paritySegments[1], 1);
const editBox = fastRow.children[0];
const initialCpsText = editBox.querySelector("[data-role=metric-cps]").textContent;
const area = editBox.querySelector("textarea");
area.value = "Curto.";
area.dispatch("input");
const updatedSummaryText = editBox.querySelector("[data-role=metric-summary]").textContent;
const updatedCpsText = editBox.querySelector("[data-role=metric-cps]").textContent;

console.log(JSON.stringify({{
    jsReport,
    initialRendered,
    badgeText,
    prevented,
    afterFirstF8Count,
    firstF8Idx: currentRowAfterF8 ? Number(currentRowAfterF8.dataset.segmentIndex) : null,
    firstF8Scrolled: currentRowAfterF8 ? currentRowAfterF8.scrolled : 0,
    shiftF8Idx: currentRowAfterShiftF8 ? Number(currentRowAfterShiftF8.dataset.segmentIndex) : null,
    filteredIssuesOnlyCount,
    filteredTooLongCount,
    initialCpsText,
    updatedSummaryText,
    updatedCpsText,
    announcementsCount: announcements.length,
}}));
"""
    out = _run_node(script)
    assert out["jsReport"]["counts"] == py_report["counts"]
    assert out["jsReport"]["issues_by_index"] == py_report["issues_by_index"]
    assert out["jsReport"]["total_issues"] == py_report["total_issues"]
    assert out["initialRendered"] == 150
    assert out["badgeText"] == "3 avisos"
    assert out["prevented"] is True
    assert out["afterFirstF8Count"] == 200
    assert out["firstF8Idx"] == 179
    assert out["firstF8Scrolled"] >= 1
    assert out["shiftF8Idx"] == 185
    assert out["filteredIssuesOnlyCount"] == 2
    assert out["filteredTooLongCount"] == 1
    assert "acima do ideal" in out["initialCpsText"]
    assert "Duração 1,0 s" in out["updatedSummaryText"]
    assert "(ideal)" in out["updatedCpsText"]
    assert out["announcementsCount"] >= 2
