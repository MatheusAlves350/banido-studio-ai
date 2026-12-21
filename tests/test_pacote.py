"""Item E2: o pacote de publicação existe na interface e usa só o que o programa já gera."""
import re
from pathlib import Path

ESTATICOS = Path(__file__).resolve().parent.parent / "app" / "static"


def _html():
    return (ESTATICOS / "index.html").read_text(encoding="utf-8")


def test_aba_do_pacote_esta_ligada_ao_painel_e_a_etapa_publicar():
    html = _html()
    assert 'id="tab-btn-publicar" aria-controls="tab-publicar"' in html
    assert 'id="tab-publicar"' in html
    assert re.search(r'data-step="4" data-tab="tab-publicar"', html)


def test_cada_bloco_tem_botao_de_copiar_e_ha_copiar_tudo():
    html = _html()
    for chave in ("title", "desc", "tags", "chapters"):
        assert f'data-pack-copy="{chave}"' in html
    assert 'id="pack-copy-all"' in html


def test_script_carregado_depois_dos_scripts_do_painel_e_sem_envio_de_dados():
    html = _html()
    assert html.index("/static/js/settings.js") < html.index("/static/pacote.js")
    js = (ESTATICOS / "pacote.js").read_text(encoding="utf-8")
    assert "renderPublishPack" in js
    # publicação é manual: o pacote não chama a rede
    assert "fetch(" not in js and "XMLHttpRequest" not in js
    # ordem do YouTube Studio
    assert js.index("TÍTULO") < js.index("DESCRIÇÃO") < js.index("TAGS")


def test_videos_js_entrega_os_dados_ao_pacote():
    assert "renderPublishPack" in (ESTATICOS / "js" / "videos.js").read_text(encoding="utf-8")


def test_lista_de_abas_tem_seis_abas_sem_tab_youtube():
    html = _html()
    tablist = re.search(r'<div class="tabs"[^>]*>(.*?)</div>', html, re.S)
    assert tablist is not None
    tabs = re.findall(r'role="tab"[^>]*id="([^"]+)"[^>]*>(.*?)</button>', tablist.group(1), re.S)
    ids = [t[0] for t in tabs]
    labels = [re.sub(r"<[^>]+>", "", t[1]).strip() for t in tabs]
    assert ids == [
        "tab-btn-titulo",
        "tab-btn-vozes",
        "tab-btn-momentos",
        "tab-btn-publicar",
        "tab-btn-transcricao",
        "tab-btn-avancado",
    ]
    assert labels == ["Resumo", "Vozes", "Melhores momentos", "Publicar", "Legenda", "Avançado"]
    assert 'id="tab-youtube"' not in html
    assert 'id="tab-btn-youtube"' not in html


def test_tab_publicar_consolida_titulo_validacao_capitulos_e_miniaturas():
    html = _html()
    start = html.index('id="tab-publicar"')
    end = html.index('id="tab-transcricao"')
    panel = html[start:end]
    for elemento_id in (
        "pack-copy-all",
        "yt-validation",
        "title-options-list",
        "custom-title-input",
        "btn-apply-rename",
        "pack-title-count",
        "pack-desc",
        "pack-desc-count",
        "pack-tags",
        "pack-tags-count",
        "pack-chapters",
        "pack-chapters-count",
        "btn-copy-chapters",
        "btn-save-chapters-txt",
        "thumbnail-card",
        "btn-suggest-thumbnails",
    ):
        assert f'id="{elemento_id}"' in panel, f"Elemento ausente em tab-publicar: {elemento_id}"


def test_sem_ids_orfaos_da_antiga_aba_youtube():
    orfaos = ("tab-youtube", "tab-btn-youtube", "yt-description-box", "yt-desc-char-count", "btn-copy-yt-desc", "btn-copy-yt-tags")
    arquivos = [
        ESTATICOS / "index.html",
        ESTATICOS / "pacote.js",
        ESTATICOS / "tour.js",
        ESTATICOS / "js" / "videos.js",
        ESTATICOS / "js" / "events.js",
        ESTATICOS / "js" / "transcript_edit.js",
    ]
    for arq in arquivos:
        conteudo = arq.read_text(encoding="utf-8")
        for orfao in orfaos:
            assert orfao not in conteudo, f"Referência órfã '{orfao}' encontrada em {arq.name}"

