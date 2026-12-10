// Estimativa de tokens antes de enviar à IA (B10): texto curto com cor (verde, amarelo, vermelho).
const TOKEN_LEVEL_TEXT = {
    ok: "dentro do limite",
    atencao: "perto do limite",
    estoura: "pode passar do limite"
};

function formatTokenCount(n) {
    return Number(n || 0).toLocaleString("pt-BR");
}

async function refreshTokenEstimate() {
    const box = document.getElementById("ai-token-estimate");
    if (!box) return;
    if (!activeVideoId) {
        box.textContent = "";
        return;
    }
    const engine = document.getElementById("select-engine").value || "gemini";
    const modelSel = document.getElementById("select-active-model");
    const model = modelSel ? modelSel.value : "";
    const videoId = activeVideoId;
    try {
        const res = await fetch(`/api/ai/estimate/${videoId}?engine=${encodeURIComponent(engine)}&model=${encodeURIComponent(model)}`);
        if (videoId !== activeVideoId) return;
        if (!res.ok) {
            box.textContent = "";
            return;
        }
        const d = await res.json();
        const pct = Math.round((d.total_tokens / d.limit_tokens) * 100);
        box.className = `field-hint token-estimate token-${d.level}`;
        box.textContent =
            `Envio estimado: cerca de ${formatTokenCount(d.total_tokens)} tokens (${pct}% do limite de ${formatTokenCount(d.limit_tokens)}), ${TOKEN_LEVEL_TEXT[d.level] || ""}. Valor aproximado.` +
            (d.suggestion ? ` ${d.suggestion}` : "");
    } catch (_) {
        box.textContent = "";
    }
}

// Antes de enviar à IA: se a estimativa passa do limite do modelo, pergunta se quer mesmo enviar (#128).
// Sem transcrição salva ainda (primeiro processamento) ou se a estimativa falhar, segue sem perguntar.
async function confirmTokenLimitIfNeeded(videoId, engine, model) {
    if (!videoId || engine === "manual_claude") return true;
    let d;
    try {
        const res = await fetch(`/api/ai/estimate/${videoId}?engine=${encodeURIComponent(engine || "gemini")}&model=${encodeURIComponent(model || "")}`);
        if (!res.ok) return true;
        d = await res.json();
    } catch (_) {
        return true;
    }
    if (!d || d.level !== "estoura") return true;
    const nome = model || engine;
    return confirmDialog({
        title: "Transcrição grande para este modelo",
        message:
            `O envio fica em cerca de ${formatTokenCount(d.total_tokens)} tokens, e o limite de ${nome} é de cerca de ${formatTokenCount(d.limit_tokens)}.\n\n` +
            `A IA pode recusar o pedido depois de você esperar. Para sessões longas, escolha um modelo com limite maior (o Gemini aceita cerca de 1 milhão).\n\n` +
            `A conta é aproximada. Se quiser tentar assim mesmo, clique em Enviar mesmo assim.`,
        confirmLabel: "Enviar mesmo assim",
        cancelLabel: "Trocar o modelo",
    });
}

document.addEventListener("DOMContentLoaded", () => {
    const engineSel = document.getElementById("select-engine");
    const modelSel = document.getElementById("select-active-model");
    if (engineSel) engineSel.addEventListener("change", () => setTimeout(refreshTokenEstimate, 300));
    if (modelSel) modelSel.addEventListener("change", refreshTokenEstimate);
});
