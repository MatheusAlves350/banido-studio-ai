// Proteção CSRF automática: envia o token de sessão em todas as chamadas /api/ e /logout
const BANIDO_API_TOKEN = document.querySelector('meta[name="banido-token"]')?.getAttribute("content") || "";
const _nativeFetch = window.fetch.bind(window);
window.fetch = function apiFetch(input, init = {}) {
    const url = typeof input === "string" ? input : (input && input.url ? input.url : "");
    if (BANIDO_API_TOKEN && typeof url === "string" && (url.startsWith("/api/") || url === "/logout")) {
        const opts = { ...init };
        const headers = new Headers(opts.headers || {});
        if (!headers.has("X-Banido-Token")) {
            headers.set("X-Banido-Token", BANIDO_API_TOKEN);
        }
        opts.headers = headers;
        return _nativeFetch(input, opts);
    }
    return _nativeFetch(input, init);
};

async function apiJson(path, method = "GET", body = undefined, options = {}) {
    const baseOpts = options && typeof options === "object" ? options : {};
    const opts = { ...baseOpts, method: method || baseOpts.method || "GET" };
    const payload = body !== undefined ? body : opts.body;
    if (payload !== undefined) {
        const isRawBody = (
            (typeof Blob !== "undefined" && payload instanceof Blob) ||
            (typeof FormData !== "undefined" && payload instanceof FormData) ||
            (typeof ArrayBuffer !== "undefined" && payload instanceof ArrayBuffer) ||
            ArrayBuffer.isView(payload) ||
            (typeof URLSearchParams !== "undefined" && payload instanceof URLSearchParams) ||
            typeof payload === "string"
        );
        if (isRawBody) {
            opts.body = payload;
        } else {
            const headers = new Headers(opts.headers || {});
            if (!headers.has("Content-Type")) {
                headers.set("Content-Type", "application/json");
            }
            opts.headers = headers;
            opts.body = JSON.stringify(payload);
        }
    }
    const res = await window.fetch(path, opts);
    let data = {};
    try { data = await res.json(); } catch (_) { /* resposta sem corpo JSON */ }
    if (!res.ok) {
        const err = new Error((data && data.detail) || `Erro ${res.status}`);
        err.errors = (data && data.errors) || null;
        err.status = res.status;
        err.data = data;
        throw err;
    }
    return data;
}

