// Tour inicial de quatro passos e dicas contextuais (E8).
// Os textos ficam todos em TEXTOS, no começo do arquivo, para serem revisados e trocados com facilidade.
// O que já foi visto fica no navegador (localStorage): só guarda "visto" ou "não visto", nenhum dado pessoal.
(function () {
    "use strict";

    const TEXTOS = {
        tourTitulo: "Como funciona, em 4 passos",
        passos: [
            { alvo: "sidebar-obs-label", alvoInicio: "how-step-1", titulo: "Coloque as gravações na pasta do OBS",
              texto: "As gravações que o OBS salva aparecem sozinhas na lista à esquerda. Se alguma não aparecer, clique em “Atualizar lista”." },
            { alvo: "step-setup", alvoInicio: "how-step-2", titulo: "Escolha o jogo e clique em Processar",
              texto: "Escolha uma gravação, diga qual jogo foi e clique em Processar. Pode deixar rodando e usar o PC para outras coisas." },
            { alvo: "flow-steps", alvoInicio: "how-step-3", titulo: "Confirme os nomes das vozes",
              texto: "Ouça cada trecho e diga quem está falando. Na próxima gravação o programa reconhece sozinho." },
            { alvo: "flow-steps", alvoInicio: "how-step-4", titulo: "Copie o texto para o YouTube",
              texto: "Na aba “Publicar” estão o título, a descrição, as tags, os capítulos e a miniatura, tudo pronto para copiar." },
        ],
        botoes: { proximo: "Próximo", voltar: "Voltar", pular: "Pular o tour", fim: "Entendi, vamos começar", dica: "Entendi" },
        contador: (n, total) => `Passo ${n} de ${total}`,
        reabrir: "Mostrar o tour de novo",
    };

    // Uma dica por tela. "tela" é descoberta por telaAtual() abaixo.
    const DICAS = {
        processar: "Dica: depois de clicar em Processar, você pode fechar esta tela. O processamento continua e o programa avisa quando terminar.",
        vozes: "Dica: confirme o nome de cada voz só uma vez. Nas próximas gravações o programa já reconhece essa pessoa.",
        publicar: "Dica: use “Copiar tudo” e cole no YouTube Studio. A publicação é feita por você; o programa não envia nada.",
    };

    const K_TOUR = "banido_tour_visto";
    const K_DICAS = "banido_dicas_vistas";

    function $(id) { return document.getElementById(id); }

    // O navegador pode bloquear o armazenamento: nesse caso o tour só não "lembra", e tudo continua funcionando.
    function lerLS(chave, padrao) {
        try {
            const v = window.localStorage.getItem(chave);
            return v == null ? padrao : v;
        } catch (_) { return padrao; }
    }
    function gravarLS(chave, valor) {
        try { window.localStorage.setItem(chave, valor); } catch (_) { /* armazenamento local indisponível */ }
    }
    function dicasVistas() {
        try { return JSON.parse(lerLS(K_DICAS, "[]")) || []; } catch (_) { return []; }
    }

    let passo = 0;
    let passosAtivos = [];
    let tourAberto = false;
    let dicaAtual = null;
    let anchorTargetEl = null;
    let verificarTimer = null;
    let focoAnterior = null;

    function supportsPop() {
        return typeof HTMLElement !== "undefined" && Object.hasOwn(HTMLElement.prototype, "popover");
    }

    function supportsAnchorPos() {
        return typeof CSS !== "undefined" && typeof CSS.supports === "function" && CSS.supports("position-area: block-end");
    }

    function visivel(el) {
        return !!el && el.offsetParent !== null && el.style.display !== "none" && !el.hidden;
    }

    function haModalAberto() {
        return Boolean(document.querySelector("dialog:modal"));
    }

    function haHelpPopoverAberto() {
        if (supportsPop()) {
            try {
                return Boolean(document.querySelector(".help-popover:popover-open"));
            } catch (_) {
                return false;
            }
        }
        return Boolean(document.querySelector(".help-popover:not([hidden])"));
    }

    function focaveisNoCard(card) {
        if (!card) return [];
        const selector = 'button:not([disabled]), a[href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
        const isVisible = typeof _isFocusableVisible === "function" ? _isFocusableVisible : visivel;
        return Array.from(card.querySelectorAll(selector)).filter((el) => isVisible(el));
    }

    function onCardKeydown(e) {
        if (!tourAberto || e.key !== "Tab") return;
        if (e.defaultPrevented || haModalAberto() || haHelpPopoverAberto()) return;
        const focaveis = focaveisNoCard(e.currentTarget);
        if (!focaveis.length) return;
        const primeiro = focaveis[0];
        const ultimo = focaveis[focaveis.length - 1];
        const ativo = document.activeElement;
        if (e.shiftKey) {
            if (ativo === primeiro || !focaveis.includes(ativo)) {
                e.preventDefault();
                ultimo.focus();
            }
        } else if (ativo === ultimo || !focaveis.includes(ativo)) {
            e.preventDefault();
            primeiro.focus();
        }
    }

    function limparDestaque() {
        document.querySelectorAll(".tour-destaque").forEach(e => { e.classList.remove("tour-destaque"); });
        if (anchorTargetEl) {
            anchorTargetEl.style.removeProperty("anchor-name");
            anchorTargetEl = null;
        }
    }

    function setupInicialAtivo() {
        return visivel($("setup-inline-card")) || (!visivel($("video-workspace")) && !visivel($("how-steps")));
    }

    function resolverAlvo(id) {
        if (!id) return null;
        const primary = $(id);
        if (visivel(primary)) return primary;
        if (id === "sidebar-obs-label") {
            const toggleBtn = $("btn-toggle-sidebar");
            if (visivel(toggleBtn)) return toggleBtn;
        }
        return null;
    }

    function resolverAlvoPasso(p) {
        if (!p) return null;
        return resolverAlvo(p.alvo) || (!visivel($("video-workspace")) ? resolverAlvo(p.alvoInicio) : null);
    }

    function passosVisiveis() {
        if (setupInicialAtivo()) return [];
        return TEXTOS.passos.filter(p => resolverAlvoPasso(p) !== null);
    }

    function destacarEPosicionar(alvo, card) {
        limparDestaque();
        const el = typeof alvo === "string" ? resolverAlvo(alvo) : resolverAlvoPasso(alvo);
        if (el) {
            el.classList.add("tour-destaque");
            if (typeof scrollIntoViewRespectingMotion === "function") {
                scrollIntoViewRespectingMotion(el, { block: "nearest" });
            } else {
                const reduced = Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches);
                el.scrollIntoView({ block: "nearest", behavior: reduced ? "auto" : "smooth" });
            }
        }
        if (card) {
            if (el && supportsAnchorPos()) {
                el.style.setProperty("anchor-name", "--tour-target");
                anchorTargetEl = el;
                const rect = el.getBoundingClientRect();
                card.dataset.tourPos = rect.left < window.innerWidth * 0.35 ? "right" : "bottom";
                card.classList.add("tour-anchored");
            } else {
                delete card.dataset.tourPos;
                card.classList.remove("tour-anchored");
            }
        }
        if (typeof layoutToastStack === "function") layoutToastStack();
    }

    function fecharTour(marcarVisto) {
        tourAberto = false;
        passosAtivos = [];
        limparDestaque();
        const card = $("tour-card");
        const focoEstavaNoCard = Boolean(card && card.contains(document.activeElement));
        const destinoFoco = focoAnterior;
        focoAnterior = null;
        if (card) {
            if (supportsPop() && card.matches(":popover-open")) {
                try { card.hidePopover(); } catch (_) { /* popover já fechado */ }
            }
            card.remove();
        }
        if (marcarVisto) gravarLS(K_TOUR, "1");
        if (focoEstavaNoCard && !haModalAberto()) {
            const candidatos = [destinoFoco, $("btn-tour-de-novo"), $("btn-sidebar-tools")];
            const alvoFoco = candidatos.find(
                el => el && el.isConnected && visivel(el) && typeof el.focus === "function"
            );
            if (alvoFoco) {
                alvoFoco.focus();
            }
        }
        if (typeof layoutToastStack === "function") layoutToastStack();
    }

    function mostrarPasso({ moveFocus = true } = {}) {
        const total = passosAtivos.length;
        const p = passosAtivos[passo];
        if (!p) {
            fecharTour(false);
            return;
        }
        let card = $("tour-card");
        if (!card) {
            card = document.createElement("dialog");
            card.id = "tour-card";
            card.className = "tour-card";
            card.setAttribute("aria-labelledby", "tour-step-title");
            if (supportsPop()) {
                card.setAttribute("popover", "manual");
                card.addEventListener("toggle", (ev) => {
                    if (ev.newState === "closed" && tourAberto) fecharTour(true);
                });
            } else {
                card.setAttribute("open", "");
            }
            card.addEventListener("keydown", onCardKeydown);
            document.body.appendChild(card);
        }
        const ultimo = passo === total - 1;
        const hideAttrs = supportsPop() ? ' popovertarget="tour-card" popovertargetaction="hide"' : "";
        card.innerHTML = `
            <div class="tour-topo"><strong>${escapeHtml(TEXTOS.tourTitulo)}</strong><span>${escapeHtml(TEXTOS.contador(passo + 1, total))}</span></div>
            <h4 id="tour-step-title" tabindex="-1">${escapeHtml(p.titulo)}</h4>
            <p>${escapeHtml(p.texto)}</p>
            <div class="tour-acoes">
                <button type="button" class="btn-link" data-tour="pular"${hideAttrs}>${escapeHtml(TEXTOS.botoes.pular)}</button>
                <span>
                    ${passo > 0 ? `<button type="button" class="btn-secondary btn-sm" data-tour="voltar">${escapeHtml(TEXTOS.botoes.voltar)}</button>` : ""}
                    <button type="button" class="btn-primary btn-sm" data-tour="${ultimo ? "fim" : "proximo"}"${ultimo ? hideAttrs : ""}>${escapeHtml(ultimo ? TEXTOS.botoes.fim : TEXTOS.botoes.proximo)}</button>
                </span>
            </div>`;
        if (supportsPop() && !card.matches(":popover-open")) {
            try { card.showPopover(); } catch (_) { /* fallback sem suporte a popover */ }
        }
        destacarEPosicionar(p, card);
        if (moveFocus) {
            card.querySelector("#tour-step-title")?.focus();
        }
    }

    function abrirTour({ moveFocus = true } = {}) {
        if (setupInicialAtivo()) return;
        const ativos = passosVisiveis();
        if (!ativos.length) return;
        const ativo = document.activeElement;
        focoAnterior = ativo && ativo !== document.body && ativo !== document.documentElement && !$("tour-card")?.contains(ativo)
            ? ativo
            : null;
        removerDica();
        passosAtivos = ativos;
        tourAberto = true;
        passo = 0;
        mostrarPasso({ moveFocus });
    }

    function onTourClick(ev) {
        const b = ev.target.closest("[data-tour]");
        if (!b) return;
        const acao = b.dataset.tour;
        if (acao === "proximo") { passo = Math.min(passo + 1, passosAtivos.length - 1); mostrarPasso({ moveFocus: true }); }
        else if (acao === "voltar") { passo = Math.max(passo - 1, 0); mostrarPasso({ moveFocus: true }); }
        else { fecharTour(true); }
    }

    // ------------------------------------------------------------ dicas

    function telaAtual() {
        if (!visivel($("video-workspace"))) return null;
        if (visivel($("tab-publicar"))) return "publicar";
        if (visivel($("tab-vozes"))) return "vozes";
        if (visivel($("step-setup")) && !visivel($("results-container"))) return "processar";
        return null;
    }

    function removerDica() {
        const card = $("dica-card");
        const tela = dicaAtual || telaAtual();
        dicaAtual = null;
        if (card) {
            if (typeof removeOrHideWithFocus === "function") {
                removeOrHideWithFocus(card, {
                    mode: "remove",
                    useSiblings: false,
                    fallbacks: [
                        '.tab[role="tab"][aria-selected="true"]',
                        () => {
                            const panelId = tela === "publicar"
                                ? "tab-publicar"
                                : tela === "vozes"
                                    ? "tab-vozes"
                                    : tela === "processar"
                                        ? "step-setup"
                                        : null;
                            const panel = panelId ? $(panelId) : null;
                            return panel
                                ? panel.querySelector("button:not([disabled]):not([hidden]), input:not([disabled]):not([hidden]), select:not([disabled]):not([hidden]), textarea:not([disabled]):not([hidden])")
                                : null;
                        },
                        "#content-panel",
                    ],
                    preventScroll: true,
                });
            } else {
                card.remove();
            }
        }
        if (typeof layoutToastStack === "function") layoutToastStack();
    }

    function mostrarDica(tela) {
        dicaAtual = tela;
        const card = document.createElement("div");
        card.id = "dica-card";
        card.className = "tour-card tour-dica";
        card.setAttribute("role", "status");
        card.innerHTML = `<p>${escapeHtml(DICAS[tela])}</p>
            <div class="tour-acoes"><span></span><button type="button" class="btn-secondary btn-sm">${escapeHtml(TEXTOS.botoes.dica)}</button></div>`;
        card.querySelector("button").addEventListener("click", () => {
            const vistas = dicasVistas();
            if (!vistas.includes(tela)) vistas.push(tela);
            gravarLS(K_DICAS, JSON.stringify(vistas));
            removerDica();
        });
        document.body.appendChild(card);
        if (typeof layoutToastStack === "function") layoutToastStack();
    }

    function verificar() {
        if (tourAberto || haModalAberto()) return;
        const tela = telaAtual();
        if (dicaAtual && dicaAtual !== tela) removerDica();
        if (!tela || dicaAtual || !DICAS[tela] || dicasVistas().includes(tela)) return;
        mostrarDica(tela);
    }

    function agendarVerificar() {
        clearTimeout(verificarTimer);
        verificarTimer = setTimeout(verificar, 150);
    }

    function sincronizarBotaoReabrir() {
        const btn = $("btn-tour-de-novo");
        if (!btn) return;
        const bloqueado = setupInicialAtivo();
        btn.disabled = bloqueado;
        btn.title = bloqueado ? "Conclua ou pule a configuração inicial para abrir o tour." : "";
    }

    function reiniciar() {
        if (setupInicialAtivo()) return;
        gravarLS(K_TOUR, "");
        gravarLS(K_DICAS, "[]");
        removerDica();
        abrirTour({ moveFocus: true });
    }

    function botaoReabrir() {
        if ($("btn-tour-de-novo")) return;
        const slot = $("sidebar-tool-slot-tour") || $("sidebar-tools-menu");
        if (slot) {
            const btn = document.createElement("button");
            btn.id = "btn-tour-de-novo";
            btn.type = "button";
            btn.className = "sidebar-tool-item";
            btn.setAttribute("role", "menuitem");
            btn.textContent = TEXTOS.reabrir;
            btn.addEventListener("click", reiniciar);
            slot.appendChild(btn);
            sincronizarBotaoReabrir();
            return;
        }
        const host = $("btn-open-obs") || $("btn-open-fila") || $("btn-open-history");
        if (!host) return;
        const btn = document.createElement("button");
        btn.id = "btn-tour-de-novo";
        btn.type = "button";
        btn.className = host.className;
        btn.textContent = TEXTOS.reabrir;
        btn.addEventListener("click", reiniciar);
        host.parentNode.insertBefore(btn, host.nextSibling);
        sincronizarBotaoReabrir();
    }

    // Para os testes e para quem quiser abrir o tour por outro botão.
    window.BanidoTour = { abrir: reiniciar, textos: TEXTOS, dicas: DICAS };

    document.addEventListener("DOMContentLoaded", () => {
        document.addEventListener("click", e => { if ($("tour-card")?.contains(e.target)) onTourClick(e); });
        document.addEventListener("keydown", (e) => {
            if (!tourAberto || e.key !== "Escape") return;
            if (e.defaultPrevented || haModalAberto() || haHelpPopoverAberto()) return;
            e.preventDefault();
            fecharTour(true);
        });
        botaoReabrir();

        const obsConfig = { attributes: true, attributeFilter: ["style", "hidden", "class"] };
        const obs = new MutationObserver((records) => {
            sincronizarBotaoReabrir();
            if (tourAberto && setupInicialAtivo()) {
                fecharTour(false);
            } else if (tourAberto && passosAtivos[passo] && $("tour-card") && records.some(r => r.target === $("app-layout"))) {
                destacarEPosicionar(passosAtivos[passo], $("tour-card"));
            }
            agendarVerificar();
        });
        [$("empty-state"), $("setup-inline-card"), $("how-steps"), $("video-workspace"), $("step-setup"), $("results-container"), $("app-layout")].forEach((el) => {
            if (el) obs.observe(el, obsConfig);
        });
        document.querySelector(".tabs")?.addEventListener("click", agendarVerificar);
        $("video-list")?.addEventListener("click", agendarVerificar);
        $("btn-toggle-sidebar")?.addEventListener("click", () => {
            setTimeout(() => {
                if (tourAberto && passosAtivos[passo] && $("tour-card")) {
                    destacarEPosicionar(passosAtivos[passo], $("tour-card"));
                }
            }, 40);
        });
    });
})();
