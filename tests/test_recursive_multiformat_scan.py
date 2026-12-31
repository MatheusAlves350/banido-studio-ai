"""Testes da varredura recursiva multiformato, feedback de estabilização e ações de pasta."""

import json
import os
import subprocess
import time
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "app" / "static"
JS_DIR = STATIC_DIR / "js"


def _run_node(script: str) -> dict:
    proc = subprocess.run(
        ["node"],
        input=script,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )
    return json.loads(proc.stdout.strip())


def test_supported_video_extensions_compartilhada():
    from app import config, game_guard

    assert config.SUPPORTED_VIDEO_EXTENSIONS == (".mkv", ".mp4", ".mov", ".ts")
    assert frozenset(config.SUPPORTED_VIDEO_EXTENSIONS).issubset(game_guard.OBS_RECORDING_EXTENSIONS)


def test_sync_obs_videos_recursivo_multiformato_e_sem_colisao_unique(tmp_path, monkeypatch):
    import app.database as db
    import app.routers.videos as videos_router
    from app.main import app, API_AUTH_TOKEN

    db_path = tmp_path / "recursive.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()

    obs_dir = tmp_path / "obs"
    (obs_dir / "2026-12" / "dia1").mkdir(parents=True)
    (obs_dir / "2026-12" / "dia2").mkdir(parents=True)
    (obs_dir / "cortes").mkdir(parents=True)
    (obs_dir / "live").mkdir(parents=True)
    (obs_dir / ".oculta").mkdir(parents=True)

    old_ts = time.time() - 3600
    valid_paths = [
        obs_dir / "raiz.mkv",
        obs_dir / "2026-12" / "dia1" / "gameplay.mp4",
        obs_dir / "2026-12" / "dia2" / "gameplay.mp4",
        obs_dir / "cortes" / "clipe.mov",
        obs_dir / "live" / "sessao.ts",
    ]
    ignored_paths = [
        obs_dir / ".oculta" / "escondido.mp4",
        obs_dir / "2026-12" / ".oculto.mp4",
        obs_dir / "2026-12" / ".video.chapters_tmp.mp4",
        obs_dir / ".video.audio_norm_tmp.mkv",
        obs_dir / "notas.txt",
        obs_dir / "antigo.avi",
    ]

    for idx, path in enumerate(valid_paths + ignored_paths):
        path.write_bytes(b"video-bytes-" * (100 + idx))
        os.utime(path, (old_ts, old_ts))

    monkeypatch.setattr(videos_router, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(videos_router, "reconcile_worker_processes", lambda: None)

    client = TestClient(app)
    res = client.get("/api/videos?sync=1", headers={"X-Banido-Token": API_AUTH_TOKEN})
    assert res.status_code == 200
    payload = res.json()
    assert payload["stabilizing"] == []
    filenames = sorted(v["filename"] for v in payload["videos"])
    assert filenames == [
        "2026-12/dia1/gameplay.mp4",
        "2026-12/dia2/gameplay.mp4",
        "cortes/clipe.mov",
        "live/sessao.ts",
        "raiz.mkv",
    ]


def test_sync_obs_videos_compatibilidade_retroativa_mkv_raiz(tmp_path, monkeypatch):
    import app.database as db

    db_path = tmp_path / "compat.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()

    obs_dir = tmp_path / "obs"
    obs_dir.mkdir()
    mkv = obs_dir / "2026-01-10 20-00-00.mkv"
    mkv.write_bytes(b"conteudo-mkv" * 200)
    old_ts = time.time() - 3600
    os.utime(mkv, (old_ts, old_ts))

    conn = db.get_connection()
    c = conn.cursor()
    c.execute(
        """
        INSERT INTO videos (filename, file_path, size_gb, file_size_bytes, duration_sec, mtime, status, audio_normalized, is_missing)
        VALUES (?, ?, 1.0, ?, 120.0, ?, 'completed', 1, 0)
        """,
        (mkv.name, str(mkv), mkv.stat().st_size, old_ts),
    )
    vid = c.lastrowid
    c.execute(
        "INSERT INTO video_data (video_id, data_json) VALUES (?, ?)",
        (vid, json.dumps({"main_game": "CS2", "segments": [{"text": "oi"}]})),
    )
    conn.commit()
    conn.close()

    stabilizing = db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)
    assert stabilizing == []

    row = db.get_video_by_id(vid, include_data=True)
    assert row is not None
    assert row["filename"] == "2026-01-10 20-00-00.mkv"
    assert row["status"] == "completed"
    assert row["audio_normalized"] == 1
    assert row["data"]["main_game"] == "CS2"


def test_sync_obs_videos_e_api_retornam_stabilizing_para_arquivos_recentes(tmp_path, monkeypatch):
    import app.database as db
    import app.routers.videos as videos_router
    from app.main import app, API_AUTH_TOKEN

    db_path = tmp_path / "stab.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    db.init_db()

    obs_dir = tmp_path / "obs"
    sub = obs_dir / "2026-12"
    sub.mkdir(parents=True)

    now = time.time()
    ready = obs_dir / "pronto.mkv"
    ready.write_bytes(b"ok" * 500)
    os.utime(ready, (now - 180, now - 180))

    fresh = sub / "2026-12-14 21-10-05.mp4"
    fresh.write_bytes(b"gravando" * 500)
    os.utime(fresh, (now - 20, now - 20))

    monkeypatch.setattr(videos_router, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(videos_router, "reconcile_worker_processes", lambda: None)

    client = TestClient(app)
    res = client.get("/api/videos?sync=1", headers={"X-Banido-Token": API_AUTH_TOKEN})
    assert res.status_code == 200
    payload = res.json()

    assert [v["filename"] for v in payload["videos"]] == ["pronto.mkv"]
    assert len(payload["stabilizing"]) == 1
    entry = payload["stabilizing"][0]
    assert entry["filename"] == "2026-12/2026-12-14 21-10-05.mp4"
    assert 35 <= entry["remaining_sec"] <= 45


def test_setup_check_obs_folder_e_disk_recursivo_multiformato(tmp_path, monkeypatch):
    import app.setup_check as sc

    obs_dir = tmp_path / "obs_vazio"
    obs_dir.mkdir()
    monkeypatch.setattr(sc, "OBS_RECORDINGS_DIR", obs_dir)
    monkeypatch.setattr(sc, "TEMP_DIR", tmp_path)

    empty_item = sc._check_obs_folder()
    assert empty_item["status"] == sc.WARN
    assert empty_item["action"] == "open-setup-folder"
    assert empty_item["action_label"] == "Escolher pasta"
    assert "MP4" in empty_item["fix"]
    assert "MOV" in empty_item["fix"]
    assert "TS" in empty_item["fix"]
    assert "subpastas" in empty_item["fix"]

    nested_mp4 = obs_dir / "2026-12" / "sessao.mp4"
    nested_mp4.parent.mkdir(parents=True)
    nested_mp4.write_bytes(b"0" * 1024)

    ok_item = sc._check_obs_folder()
    assert ok_item["status"] == sc.OK
    assert "1 gravação encontrada" in ok_item["title"]

    # _check_disk também considera arquivos em subpastas de qualquer formato suportado
    monkeypatch.setattr(sc, "_free_gb", lambda p: 1.0 if p == obs_dir else 50.0)
    monkeypatch.setattr(Path, "stat", _fake_stat_for_target(nested_mp4, size=5 * (1024**3)))
    disk_item = sc._check_disk()
    assert disk_item["status"] == sc.WARN
    assert "5 GB" in disk_item["detail"]


def _fake_stat_for_target(target: Path, size: int):
    orig_stat = Path.stat

    class _FakeStat:
        def __init__(self, real):
            self._real = real
            self.st_size = size

        def __getattr__(self, name):
            return getattr(self._real, name)

    def _wrapped(self, *args, **kwargs):
        real = orig_stat(self, *args, **kwargs)
        if self == target:
            return _FakeStat(real)
        return real

    return _wrapped


def test_rename_mkv_and_srt_preserva_extensao_e_subpasta(tmp_path, monkeypatch):
    import app.config as cfg
    import app.database as db
    import app.lossless_media as lm
    import app.routers.media as media_router
    from app.main import app, API_AUTH_TOKEN

    obs_dir = tmp_path / "obs"
    sub = obs_dir / "2026-12"
    sub.mkdir(parents=True)

    for ext in (".mp4", ".mov", ".ts"):
        src = sub / f"2026-12-14 21-10-05{ext}"
        src.write_bytes(b"media")
        srt = src.with_suffix(".srt")
        srt.write_text("1\n00:00:00,000 --> 00:00:01,000\noi\n", encoding="utf-8")

        res = lm.rename_mkv_and_srt(src, title="Jogada Insana", game_name="CS2")
        assert res["success"] is True
        assert res["new_name"].endswith(ext)
        assert Path(res["new_path"]).exists()
        assert Path(res["srt_path"]).exists()

    # Endpoint /api/rename/{id} preserva o prefixo de subpasta no banco
    db_path = tmp_path / "rename.db"
    monkeypatch.setattr(db, "DB_PATH", db_path)
    monkeypatch.setattr(cfg, "OBS_RECORDINGS_DIR", obs_dir)
    db.init_db()

    sub_mp4 = sub / "2026-12-15 19-00-00.mp4"
    sub_mp4.write_bytes(b"mp4-content" * 50)
    old_ts = time.time() - 3600
    os.utime(sub_mp4, (old_ts, old_ts))

    db.sync_obs_videos(obs_dir, min_stable_age_sec=60.0)
    videos = db.get_all_videos()
    target_v = next(v for v in videos if v["filename"] == "2026-12/2026-12-15 19-00-00.mp4")

    monkeypatch.setattr(media_router, "_ensure_not_busy", lambda *a, **k: None)
    client = TestClient(app)
    r = client.post(
        f"/api/rename/{target_v['id']}",
        json={"title": "Final Epico", "game_name": "Valorant"},
        headers={"X-Banido-Token": API_AUTH_TOKEN},
    )
    assert r.status_code == 200
    updated = db.get_video_by_id(target_v["id"], include_data=False)
    assert updated is not None
    assert updated["filename"].startswith("2026-12/")
    assert updated["filename"].endswith(".mp4")


def test_embed_chapters_restringe_mkvpropedit_a_mkv_e_preserva_extensao(tmp_path, monkeypatch):
    import app.lossless_media as lm

    for ext in (".mp4", ".mov"):
        src = tmp_path / f"gravacao{ext}"
        src.write_bytes(b"X" * 4096)

        mkvpropedit_called = []

        def _fail_if_called(calls=mkvpropedit_called):
            calls.append(True)
            return "/usr/bin/mkvpropedit"

        ffmpeg_cmds: list[list[str]] = []

        def _fake_run_silent(cmd, cmds=ffmpeg_cmds, **_kwargs):
            cmds.append(list(cmd))
            out_path = Path(cmd[-1])
            out_path.write_bytes(b"Y" * 4096)
            return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

        monkeypatch.setattr(lm, "find_mkvpropedit", _fail_if_called)
        monkeypatch.setattr(lm, "get_audio_stream_count_and_duration", lambda _p: (2, 120.0))
        monkeypatch.setattr(
            lm,
            "inspect_mkv_audio_norm",
            lambda _p: {
                "audio_streams": 2,
                "video_streams": 1,
                "duration": 120.0,
                "is_normalized": False,
                "norm_tag": "",
                "has_original_backup": False,
                "original_backup_index": None,
                "audio_codecs": ["aac", "aac"],
                "audio_channels": [2, 2],
            },
        )
        monkeypatch.setattr(lm, "run_silent", _fake_run_silent)

        res = lm.embed_chapters_into_mkv(src, [{"timestamp": "00:00:00", "title": "Intro"}], [])
        assert res["success"] is True
        assert mkvpropedit_called == []
        assert len(ffmpeg_cmds) == 1
        assert ffmpeg_cmds[0][-1].endswith(f".chapters_tmp{ext}")
        assert res["filename"] == f"gravacao{ext}"
        assert src.exists()

    # .ts não guarda capítulos (o FFmpeg os descarta em silêncio): recusar em vez de anunciar sucesso
    ts = tmp_path / "gravacao_sem_capitulos.ts"
    ts.write_bytes(b"X" * 4096)
    res_ts = lm.embed_chapters_into_mkv(ts, [{"timestamp": "00:00:00", "title": "Intro"}], [])
    assert res_ts["success"] is False
    assert ts.read_bytes() == b"X" * 4096

    # Temporário truncado para .mp4 é descartado e o original é preservado
    mp4 = tmp_path / "truncado.mp4"
    mp4.write_bytes(b"ORIGINAL" * 512)

    def _fake_truncated_run(cmd, **_kwargs):
        Path(cmd[-1]).write_bytes(b"short")
        return subprocess.CompletedProcess(cmd, 0, stdout=b"", stderr=b"")

    monkeypatch.setattr(lm, "run_silent", _fake_truncated_run)
    res_trunc = lm.embed_chapters_into_mkv(mp4, [{"timestamp": "00:00:00", "title": "Intro"}], [])
    assert res_trunc["success"] is False
    assert mp4.read_bytes() == b"ORIGINAL" * 512
    assert not mp4.with_name(f".{mp4.stem}.chapters_tmp.mp4").exists()


def test_frontend_stabilizing_banner_empty_state_folder_action_e_guide():
    utils_js = (JS_DIR / "utils.js").read_text(encoding="utf-8")
    videos_js = (JS_DIR / "videos.js").read_text(encoding="utf-8")
    guide_js = (STATIC_DIR / "guide.js").read_text(encoding="utf-8")

    script = (
        r"""
        class FakeClassList {
            constructor(el) { this.el = el; this._set = new Set(); }
            _sync(v) { this._set = new Set(String(v || "").split(/\s+/).filter(Boolean)); }
            contains(c) { return this._set.has(c); }
            add(...cs) { cs.forEach(c => this._set.add(c)); this.el._className = [...this._set].join(" "); }
            toggle(c, force) {
                const on = force === undefined ? !this._set.has(c) : Boolean(force);
                if (on) this._set.add(c); else this._set.delete(c);
                this.el._className = [...this._set].join(" ");
                return on;
            }
        }
        class FakeNode {
            constructor(tag) {
                this.tagName = String(tag || "div").toUpperCase();
                this.children = [];
                this.parentNode = null;
                this.dataset = {};
                this.attributes = {};
                this._className = "";
                this.classList = new FakeClassList(this);
                this.id = "";
                this.title = "";
                this.textContent = "";
                this._innerHTML = "";
                this._listeners = {};
                this.scrollTop = 0;
            }
            get className() { return this._className; }
            set className(v) { this._className = String(v || ""); this.classList._sync(this._className); }
            get firstElementChild() { return this.children[0] || null; }
            get innerHTML() { return this._innerHTML; }
            set innerHTML(v) {
                this._innerHTML = String(v || "");
                if (this.id === "video-list" && this._innerHTML.includes("video-list-empty")) {
                    const empty = new FakeNode("div");
                    empty.className = "video-list-empty";
                    empty.textContent = this._innerHTML;
                    if (this._innerHTML.includes('id="btn-empty-change-folder"')) {
                        const btn = new FakeNode("button");
                        btn.id = "btn-empty-change-folder";
                        btn.textContent = "Escolher outra pasta";
                        empty.appendChild(btn);
                    }
                    this.children = [empty];
                    empty.parentNode = this;
                }
            }
            setAttribute(k, v) { this.attributes[k] = String(v); }
            getAttribute(k) { return this.attributes[k] ?? null; }
            hasAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attributes, k); }
            removeAttribute(k) { delete this.attributes[k]; }
            appendChild(c) {
                if (c && c.isFragment) {
                    for (const x of c.children.slice()) { this.appendChild(x); }
                    c.children = [];
                    return c;
                }
                c.parentNode = this;
                this.children.push(c);
                return c;
            }
            insertBefore(c, ref) {
                c.parentNode = this;
                const idx = this.children.indexOf(ref);
                if (idx >= 0) this.children.splice(idx, 0, c);
                else this.children.unshift(c);
                return c;
            }
            replaceChildren(...nodes) {
                this.children = [];
                nodes.forEach(n => this.appendChild(n));
            }
            contains(node) {
                let cur = node;
                while (cur) { if (cur === this) return true; cur = cur.parentNode; }
                return false;
            }
            matches(sel) {
                if (sel.startsWith("#")) return this.id === sel.slice(1);
                if (sel.startsWith(".")) {
                    const m = sel.match(/^\.([a-z0-9_-]+)(?:\[([^\]]+)\])?$/i);
                    if (!m) return false;
                    if (!this.classList.contains(m[1])) return false;
                    if (m[2]) return this.dataset.readyAt !== undefined || this.dataset.videoId !== undefined;
                    return true;
                }
                return false;
            }
            closest(sel) {
                let cur = this;
                while (cur) { if (cur.matches(sel)) return cur; cur = cur.parentNode; }
                return null;
            }
            querySelectorAll(sel) {
                const res = [];
                const walk = (n) => {
                    for (const c of n.children) {
                        if (c.matches(sel)) res.push(c);
                        walk(c);
                    }
                };
                walk(this);
                return res;
            }
            querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
            addEventListener(t, fn) { (this._listeners[t] ||= []).push(fn); }
            dispatchEvent(ev) {
                ev.target = ev.target || this;
                let cur = this;
                while (cur) {
                    for (const fn of (cur._listeners[ev.type] || [])) fn(ev);
                    cur = cur.parentNode;
                }
            }
        }

        const elements = {
            "video-list": Object.assign(new FakeNode("div"), { id: "video-list" }),
            "sidebar-video-count": Object.assign(new FakeNode("span"), { id: "sidebar-video-count" }),
            "setup-items": Object.assign(new FakeNode("ul"), { id: "setup-items" }),
            "setup-summary": Object.assign(new FakeNode("p"), { id: "setup-summary" }),
        };
        global.document = {
            getElementById: (id) => elements[id] || null,
            createElement: (tag) => new FakeNode(tag),
            createElementNS: (_ns, tag) => new FakeNode(tag),
            createDocumentFragment: () => ({ isFragment: true, children: [], appendChild(c) { this.children.push(c); return c; } }),
            querySelector: () => null,
            querySelectorAll: () => [],
            addEventListener: () => {},
        };
        let setupOpenedCount = 0;
        global.window = {
            BanidoSetup: { open() { setupOpenedCount += 1; } },
            BanidoSettings: { open() {} },
        };
        let scheduledIntervalFn = null;
        global.setInterval = (fn) => { scheduledIntervalFn = fn; return 1; };
        global.clearInterval = () => { scheduledIntervalFn = null; };
        let allVideos = [];
        let activeVideoId = null;
        let pollInterval = null;
        let lastRawLogText = "";
        let gameHistory = [];
        let studioConfig = { obs_dir: "obs_recordings" };
        let apiCalls = 0;
        async function apiJson(url) {
            if (url === "/api/setup/check") {
                return {
                    errors: 0,
                    items: [{
                        key: "obs_folder",
                        status: "warn",
                        title: "Nenhuma gravação encontrada na pasta",
                        detail: "Pasta usada: obs_recordings",
                        fix: "Escolha MKV, MP4, MOV ou TS",
                        action: "open-setup-folder",
                        action_label: "Escolher pasta",
                    }],
                };
            }
            apiCalls += 1;
            if (apiCalls === 1) {
                return {
                    videos: [],
                    stabilizing: [{ filename: "2026-12/2026-12-14 21-10-05.mp4", size_gb: 1.2, remaining_sec: 1 }],
                };
            }
            return {
                videos: [{ id: 10, filename: "2026-12/2026-12-14 21-10-05.mp4", size_gb: 1.2, duration_sec: 90, status: "unprocessed" }],
                stabilizing: [],
            };
        }
        function createStatusIndicator() { return null; }
        function formatApiError(e) { return String(e); }
        function revokeAllPreviewUrls() {}
        function showToast() {}
        function reportLoadError() {}
        """
        + "\n"
        + utils_js
        + "\n"
        + videos_js
        + "\n"
        + guide_js
        + r"""
        (async () => {
            const recSub = describeRecording("2026-12/2026-12-14 21-10-05 - CS2 - Ace.mp4");
            await loadVideos(true);
            const list = elements["video-list"];
            const banner = list.querySelector(".video-stabilizing-banner");
            const bannerTitle = banner ? banner.children[0].textContent : "";
            const bannerName = banner ? banner.children[1].children[0].textContent : "";
            const bannerEta = banner ? banner.children[1].children[1].textContent : "";
            const emptyFolderBtn = list.querySelector("#btn-empty-change-folder");
            emptyFolderBtn.dispatchEvent({ type: "click" });
            const setupCountAfterEmptyClick = setupOpenedCount;

            // Simula expiração da contagem regressiva -> auto-refresh
            stabilizingVideos[0].readyAt = Date.now() - 500;
            if (scheduledIntervalFn) scheduledIntervalFn();
            await new Promise(r => setTimeout(r, 10));
            const afterRefreshBanner = list.querySelector(".video-stabilizing-banner");
            const firstItemHtml = list.children[0] ? list.children[0].innerHTML : "";

            // guide.js com open-setup-folder via loadSetupCheck()
            await window.BanidoGuide.loadSetupCheck();
            const setupBtns = elements["setup-items"].querySelectorAll(".setup-action");
            const folderActionBtn = setupBtns[0] || null;
            if (folderActionBtn) folderActionBtn.dispatchEvent({ type: "click" });

            console.log(JSON.stringify({
                recSub,
                bannerTitle,
                bannerName,
                bannerEta,
                hasEmptyFolderBtn: Boolean(emptyFolderBtn),
                setupCountAfterEmptyClick,
                apiCalls,
                afterRefreshHasBanner: Boolean(afterRefreshBanner),
                firstItemHasFormatMp4: firstItemHtml.includes("video-item-format") && firstItemHtml.includes("MP4"),
                firstItemHasFolder: firstItemHtml.includes("video-item-folder") && firstItemHtml.includes("2026-12"),
                guideAction: folderActionBtn ? folderActionBtn.dataset.action : null,
                guideLabel: folderActionBtn ? folderActionBtn.textContent : null,
                setupCountFinal: setupOpenedCount,
            }));
        })();
        """
    )

    out = _run_node(script)
    assert out["recSub"]["title"] == "CS2 - Ace"
    assert out["recSub"]["when"] != ""
    assert out["bannerTitle"] == "Aguardando gravação finalizar (1)"
    assert out["bannerName"] == "2026-12/2026-12-14 21-10-05.mp4"
    assert out["bannerEta"].startswith("Pronto em ")
    assert out["hasEmptyFolderBtn"] is True
    assert out["setupCountAfterEmptyClick"] == 1
    assert out["apiCalls"] == 2
    assert out["afterRefreshHasBanner"] is False
    assert out["firstItemHasFormatMp4"] is True
    assert out["firstItemHasFolder"] is True
    assert out["guideAction"] == "open-setup-folder"
    assert out["guideLabel"] == "Escolher pasta"
    assert out["setupCountFinal"] == 2
