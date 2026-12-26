// Proteção CSRF automática: envia o token de sessão em todas as chamadas /api/ e /logout
const BANIDO_API_TOKEN = (typeof document !== "undefined" && typeof document.querySelector === "function")
    ? (document.querySelector('meta[name="banido-token"]')?.getAttribute("content") || "")
    : "";
const _nativeFetch = (typeof window !== "undefined" && typeof window.fetch === "function")
    ? window.fetch.bind(window)
    : null;
if (_nativeFetch) {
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
}

const API_NETWORK_ERROR_MSG = "Não foi possível falar com o servidor local. Confira se o programa está aberto e tente de novo.";

class ApiError extends Error {
    constructor(message, { status = 0, errorInfo = null, errors = null, data = {}, isNetworkError = false } = {}) {
        super(message || "Algo deu errado. Tente de novo.");
        this.name = "ApiError";
        this.status = status;
        this.detail = this.message;
        this.errorInfo = errorInfo;
        this.errors = errors;
        this.data = data;
        this.isNetworkError = Boolean(isNetworkError);
    }
}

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

function _extractApiDetail(data, status) {
    if (data && typeof data === "object") {
        if (typeof data.detail === "string" && data.detail.trim()) {
            return data.detail.trim();
        }
        if (data.error_info && typeof data.error_info === "object") {
            const parts = [data.error_info.what, data.error_info.todo].filter(p => typeof p === "string" && p.trim());
            if (parts.length) return parts.join(" ");
        }
        if (typeof data.error === "string" && data.error.trim()) {
            return data.error.trim();
        }
    }
    return status ? formatHttpStatus(status) : "Algo deu errado. Tente de novo.";
}

async function apiErrorFromResponse(res) {
    let data = {};
    try {
        data = await res.json();
    } catch (_) { /* falha ignorada */ }
    const detail = _extractApiDetail(data, res.status);
    return new ApiError(detail, {
        status: res.status,
        errorInfo: (data && data.error_info) || null,
        errors: (data && data.errors) || null,
        data: data || {},
    });
}

function formatFetchError(err) {
    const msg = typeof err === "string" ? err : ((err && err.message) || "");
    if (!msg || /failed to fetch|networkerror|load failed|fetch failed|network request failed/i.test(msg)) {
        return API_NETWORK_ERROR_MSG;
    }
    return msg;
}

function formatApiError(err, fallback = "Algo deu errado. Tente de novo.") {
    if (!err) return fallback;
    // Forma (resposta ou status, corpo JSON), usada por chamadas que leem a resposta direto.
    if (typeof err === "object" && !(err instanceof Error) && "status" in err) {
        const body = fallback && typeof fallback === "object" ? fallback : {};
        const detail = String(body.detail || body.error || "").trim();
        if (detail && !/^(?:HTTP|Erro)\s+\d{3}$/i.test(detail)) return detail;
        return formatHttpStatus(err.status);
    }
    if (typeof err === "string") {
        const cleaned = err.replace(/^Error:\s*/i, "").trim();
        return cleaned || fallback;
    }
    if (err instanceof ApiError) {
        const todo = (err.errorInfo && typeof err.errorInfo.todo === "string") ? err.errorInfo.todo.trim() : "";
        if (typeof err.detail === "string" && err.detail.trim()) {
            const detail = err.detail.trim();
            if (todo && !detail.includes(todo)) {
                return `${detail} ${todo}`;
            }
            return detail;
        }
        if (err.errorInfo && typeof err.errorInfo.what === "string" && err.errorInfo.what.trim()) {
            return [err.errorInfo.what, todo].filter(Boolean).join(" ").trim();
        }
        return fallback;
    }
    if (err.data && typeof err.data.detail === "string" && err.data.detail.trim()) {
        return err.data.detail.trim();
    }
    const msg = typeof err.message === "string" ? err.message.trim() : "";
    if (
        err.isNetworkError ||
        err.name === "TypeError" && /failed to fetch|networkerror|load failed|fetch/i.test(msg) ||
        /failed to fetch|networkerror|load failed/i.test(msg)
    ) {
        return API_NETWORK_ERROR_MSG;
    }
    if (msg) return msg.replace(/^Error:\s*/i, "").trim() || fallback;
    return fallback;
}

async function _apiRequest(path, methodOrInit = "GET", body = undefined, options = {}) {
    let baseOpts;
    let method;
    let payload;
    if (methodOrInit && typeof methodOrInit === "object") {
        baseOpts = methodOrInit;
        method = baseOpts.method || "GET";
        payload = baseOpts.body;
    } else {
        baseOpts = options && typeof options === "object" ? options : {};
        method = methodOrInit || baseOpts.method || "GET";
        payload = body !== undefined ? body : baseOpts.body;
    }

    const opts = { ...baseOpts, method };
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
            const headersObj = {};
            if (opts.headers) {
                if (typeof Headers !== "undefined" && opts.headers instanceof Headers) {
                    opts.headers.forEach((v, k) => { headersObj[k] = v; });
                } else {
                    Object.assign(headersObj, opts.headers);
                }
            }
            const hasCt = Object.keys(headersObj).some((k) => k.toLowerCase() === "content-type");
            if (!hasCt) {
                headersObj["Content-Type"] = "application/json";
            }
            opts.headers = headersObj;
            opts.body = JSON.stringify(payload);
        }
    }

    const fetchFn = (typeof window !== "undefined" && typeof window.fetch === "function")
        ? window.fetch.bind(window)
        : fetch;

    let res;
    try {
        res = await fetchFn(path, opts);
    } catch (_) {
        throw new ApiError(API_NETWORK_ERROR_MSG, { status: 0, isNetworkError: true });
    }

    if (!res.ok) {
        throw await apiErrorFromResponse(res);
    }

    return res;
}

async function apiJson(path, methodOrInit = "GET", body = undefined, options = {}) {
    const res = await _apiRequest(path, methodOrInit, body, options);
    let data = {};
    try { data = await res.json(); } catch (_) { /* falha ignorada */ }
    return data;
}

async function apiBlob(path, methodOrInit = "GET", body = undefined, options = {}) {
    const res = await _apiRequest(path, methodOrInit, body, options);
    const blob = await res.blob();
    return {
        blob,
        response: res,
        headers: res.headers || null,
        contentDisposition: res.headers && typeof res.headers.get === "function"
            ? (res.headers.get("Content-Disposition") || "")
            : "",
    };
}

