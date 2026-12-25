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

const HTTP_STATUS_MESSAGES = {
    0: "Não foi possível falar com o Banido Studio. Confira se o programa está aberto e tente de novo.",
    400: "O pedido não pôde ser entendido. Confira os dados preenchidos e tente de novo.",
    401: "Acesso não autorizado. Recarregue a página ou abra o Banido Studio novamente.",
    403: "Sua sessão expirou ou o acesso foi recusado. Recarregue a página e tente de novo.",
    404: "Não encontramos o item pedido. Atualize a lista e tente de novo.",
    408: "A operação demorou demais para responder. Tente de novo em instantes.",
    409: "Já existe outra operação parecida em andamento. Aguarde terminar e tente de novo.",
    413: "O arquivo enviado é grande demais. Tente com um arquivo menor.",
    422: "Algum campo foi preenchido em formato inválido. Revise os dados e tente de novo.",
    429: "Muitos pedidos em pouco tempo. Espere alguns instantes e tente de novo.",
    500: "Ocorreu um erro interno no Banido Studio. Tente de novo; se continuar, clique em “Relatar um problema”.",
    502: "O servidor não respondeu como esperado. Espere alguns segundos e tente de novo.",
    503: "O serviço está temporariamente indisponível. Espere um pouco e tente de novo.",
    504: "O servidor demorou demais para responder. Tente de novo em instantes.",
};

function formatHttpStatus(status) {
    const code = Number(status);
    if (Number.isFinite(code) && Object.prototype.hasOwnProperty.call(HTTP_STATUS_MESSAGES, code)) {
        return HTTP_STATUS_MESSAGES[code];
    }
    if (Number.isFinite(code) && code >= 400 && code < 500) {
        return "Não foi possível concluir o pedido. Revise os dados e tente de novo.";
    }
    if (Number.isFinite(code) && code >= 500) {
        return "O servidor encontrou um problema inesperado. Tente de novo em instantes.";
    }
    return "Não foi possível concluir a operação. Tente de novo.";
}

function formatFetchError(err) {
    if (!err) return HTTP_STATUS_MESSAGES[0];
    const msg = typeof err === "string" ? err : (err.message || "");
    if (
        !msg ||
        /failed to fetch|networkerror|load failed|fetch failed|network request failed/i.test(msg)
    ) {
        return HTTP_STATUS_MESSAGES[0];
    }
    return msg;
}

function formatApiError(resOrStatus, data = null) {
    const detail = data && typeof data === "object"
        ? (typeof data.detail === "string" ? data.detail.trim() : (typeof data.error === "string" ? data.error.trim() : ""))
        : "";
    if (detail && !/^(?:HTTP|Erro)\s+\d{3}$/i.test(detail)) {
        return detail;
    }
    const status = resOrStatus && typeof resOrStatus === "object" && "status" in resOrStatus
        ? resOrStatus.status
        : resOrStatus;
    return formatHttpStatus(status);
}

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
    let res;
    try {
        res = await window.fetch(path, opts);
    } catch (e) {
        const err = new Error(formatFetchError(e));
        err.status = 0;
        err.cause = e;
        throw err;
    }
    let data = {};
    try { data = await res.json(); } catch (_) {}
    if (!res.ok) {
        const err = new Error(formatApiError(res, data));
        err.errors = (data && data.errors) || null;
        err.status = res.status;
        err.data = data;
        throw err;
    }
    return data;
}

