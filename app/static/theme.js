// Tema da interface: escuro (padrão), claro ou o mesmo do Windows.
// Carregado no <head> para a tela já abrir no tema certo, sem piscar.
(function () {
    const KEY = "banido_theme";
    const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: light)") : null;

    function stored() {
        try {
            const v = localStorage.getItem(KEY);
            return v === "light" || v === "auto" ? v : "dark";
        } catch (_) {
            return "dark";
        }
    }

    function apply(pref) {
        const light = pref === "light" || (pref === "auto" && media && media.matches);
        document.documentElement.dataset.theme = light ? "light" : "dark";
        const meta = document.querySelector('meta[name="color-scheme"]');
        if (meta) meta.content = light ? "light" : "dark";
    }

    apply(stored());
    if (media && media.addEventListener) {
        media.addEventListener("change", () => apply(stored()));
    }

    document.addEventListener("DOMContentLoaded", () => {
        const select = document.getElementById("select-theme");
        if (!select) return;
        select.value = stored();
        select.addEventListener("change", () => {
            try { localStorage.setItem(KEY, select.value); } catch (_) { /* armazenamento local indisponível */ }
            apply(select.value);
        });
    });
})();
