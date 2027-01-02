// Busca nas falas de todas as gravações (E7): uma caixa à parte da busca por nome/jogo da barra lateral.
// Só lê: chama GET /api/library/search e, ao clicar num resultado, abre a gravação e preenche a busca da legenda.
(function () {
    "use strict";

    const MIN_CHARS = 2;
    let dialog = null;
    let requestSeq = 0;

    function formatClock(sec) {
        const total = Math.max(0, Math.floor(Number(sec) || 0));
        const h = Math.floor(total / 3600);
        const m = Math.floor((total % 3600) / 60);
        const s = total % 60;
        const pad = (n) => String(n).padStart(2, "0");
        return `${pad(h)}:${pad(m)}:${pad(s)}`;
    }

    function buildDialog() {
        const el = document.createElement("dialog");
        el.className = "app-dialog modal-card modal-wide";
        el.id = "library-search-modal";
        el.setAttribute("closedby", "any");
        el.setAttribute("aria-labelledby", "library-search-title");

        const header = document.createElement("div");
        header.className = "modal-header";
        const title = document.createElement("h3");
        title.id = "library-search-title";
        title.textContent = "Buscar nas falas";
        const closeBtn = document.createElement("button");
        closeBtn.type = "button";
        closeBtn.className = "btn-close";
        closeBtn.textContent = "Fechar";
        closeBtn.addEventListener("click", () => el.close());
        header.append(title, closeBtn);

        const form = document.createElement("form");
        form.className = "library-search-form";
        const label = document.createElement("label");
        label.className = "sr-only";
        label.htmlFor = "library-search-input";
        label.textContent = "Palavra ou frase dita nas gravações";
        const input = document.createElement("input");
        input.type = "search";
        input.id = "library-search-input";
        input.placeholder = "Palavra ou frase dita nas gravações";
        input.autocomplete = "off";
        input.maxLength = 100;
        const go = document.createElement("button");
        go.type = "submit";
        go.className = "btn-secondary btn-sm";
        go.textContent = "Buscar";
        form.append(label, input, go);

        const status = document.createElement("p");
        status.id = "library-search-status";
        status.setAttribute("role", "status");
        status.textContent = "Digite ao menos 2 letras. Todas as palavras precisam estar na mesma fala.";

        const list = document.createElement("div");
        list.id = "library-search-results";
        list.className = "library-search-results";

        el.append(header, form, status, list);
        document.body.appendChild(el);

        form.addEventListener("submit", (e) => {
            e.preventDefault();
            runSearch(input.value);
        });
        return el;
    }

    async function runSearch(rawQuery) {
        const query = String(rawQuery || "").trim();
        const status = document.getElementById("library-search-status");
        const list = document.getElementById("library-search-results");
        if (query.length < MIN_CHARS) {
            status.textContent = "Digite ao menos 2 letras.";
            list.replaceChildren();
            return;
        }
        const seq = ++requestSeq;
        status.textContent = "Buscando...";
        try {
            const data = await apiJson(`/api/library/search?q=${encodeURIComponent(query)}`);
            if (seq !== requestSeq) return;
            renderResults(data, query);
        } catch (err) {
            if (seq !== requestSeq) return;
            list.replaceChildren();
            status.textContent = (err && err.message) || "Não foi possível buscar agora. Tente de novo.";
        }
    }

    function renderResults(data, query) {
        const status = document.getElementById("library-search-status");
        const list = document.getElementById("library-search-results");
        const results = Array.isArray(data && data.results) ? data.results : [];
        list.replaceChildren();
        if (!results.length) {
            status.textContent = "Nenhuma fala encontrada. Só gravações já transcritas entram na busca.";
            return;
        }
        status.textContent = data.truncated
            ? `Mostrando as primeiras ${results.length} falas. Use mais palavras para refinar.`
            : `${results.length} fala(s) encontrada(s).`;
        for (const item of results) {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "library-search-item";
            const head = document.createElement("strong");
            head.textContent = item.title || item.filename || "Gravação";
            const meta = document.createElement("span");
            meta.textContent = `${formatClock(item.start)}${item.speaker ? " · " + item.speaker : ""}${item.game ? " · " + item.game : ""}`;
            const text = document.createElement("span");
            text.textContent = item.text || "";
            btn.append(head, meta, text);
            btn.addEventListener("click", () => openResult(item, query));
            list.appendChild(btn);
        }
    }

    async function openResult(item, query) {
        if (dialog && dialog.open) dialog.close();
        try {
            if (typeof selectVideo === "function") await selectVideo(item.video_id);
        } catch (_) { /* a própria seleção já avisa o erro */ }
        const box = document.getElementById("transcript-search-input");
        if (box) {
            box.value = query;
            box.dispatchEvent(new Event("input", { bubbles: true }));
        }
    }

    function open() {
        if (!dialog) dialog = buildDialog();
        if (typeof openDialogModal === "function") openDialogModal(dialog);
        else if (!dialog.open) dialog.showModal();
        document.getElementById("library-search-input")?.focus();
    }

    function init() {
        const searchBox = document.querySelector(".sidebar-search");
        if (!searchBox || document.getElementById("btn-library-search")) return;
        const btn = document.createElement("button");
        btn.type = "button";
        btn.id = "btn-library-search";
        btn.className = "btn-secondary btn-sm library-search-open";
        btn.textContent = "Buscar nas falas";
        btn.title = "Procura uma palavra ou frase dita em todas as gravações já transcritas";
        btn.addEventListener("click", open);
        searchBox.insertAdjacentElement("afterend", btn);
    }

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
    else init();
})();
