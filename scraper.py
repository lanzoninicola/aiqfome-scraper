"""
AiqFome Scraper v2 - Pato Branco
Playwright para carregar JS + BeautifulSoup para parsear.

Uso:
    python3 scraper_v2.py [N_restaurantes]

Exemplos:
    python3 scraper_v2.py 3    # testa com 3 restaurantes
    python3 scraper_v2.py      # todos
"""
import re
import json
import sys
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup

CIDADE_URL = "https://aiqfome.com/PR/pato-branco"
FILTROS_CATEGORIA = []  # ex: ["pizza", "Pizza"] para filtrar. Vazio = todos
IGNORAR_SECOES = ["bebida", "bebidas", "refrigerante", "suco", "água", "cerveja", "drink"]

# Padrão regex para identificar seção de combo (palavra inteira, case-insensitive)
_RE_COMBO = re.compile(r"\bcombo\b", re.IGNORECASE)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
}


def limpar(tag) -> str:
    """Texto limpo de uma tag BS4 ou string."""
    if tag is None:
        return ""
    t = tag if isinstance(tag, str) else tag.get_text()
    return " ".join(t.split())


def extrair_mapa_tamanhos(secao_li) -> dict:
    """
    Retorna {1: "Broto", 2: "Grande", ...} via classe tam-N dos botões de tamanho.
    A chave numérica bate exatamente com as classes tam-N usadas nos preços dos itens.
    Fallback por posição (1-indexed) caso as classes não existam.
    """
    mapa = {}
    for i, div in enumerate(secao_li.select(".tamanho-itens"), start=1):
        label = limpar(div)
        if not label:
            continue
        classes = " ".join(div.get("class", []))
        m = re.search(r"tam-(\d+)", classes)
        chave = int(m.group(1)) if m else i
        mapa[chave] = label
    return mapa


def extrair_precos_item(produto_li, mapa_tamanhos: dict) -> dict:
    """
    Retorna { "Broto": {"preco": "R$ 72,00", "preco_original": "R$ 90,00"}, ... }
    Usa a classe tam-N do bloco de preço para resolver o label via mapa_tamanhos.
    """
    precos = {}
    blocos = produto_li.select("span[class*='distancia-precos']")

    for i, bloco in enumerate(blocos):
        classes = " ".join(bloco.get("class", []))
        m = re.search(r"tam-(\d+)", classes)
        if m:
            label = mapa_tamanhos.get(int(m.group(1)), f"Tamanho {m.group(1)}")
        else:
            label = f"Tamanho {i+1}"

        # Preço final (pode ser promocional)
        link = bloco.select_one("a.medium-large-font")
        preco = limpar(link) if link else limpar(bloco.select_one("a") or bloco)

        # Preço original riscado
        del_tag = bloco.select_one("del")
        preco_original = limpar(del_tag) if del_tag else None
        if preco_original and preco_original.lower().startswith("de "):
            preco_original = preco_original[3:]

        precos[label] = {
            "preco": preco,
            "preco_original": preco_original,
        }

    return precos


def extrair_itens_secao(secao_li, mapa_tamanhos: dict) -> list:
    """Extrai todos os produtos de uma seção."""
    itens = []
    for produto in secao_li.select("li.margin-bottom"):
        nome_tag = produto.select_one("h3")
        if not nome_tag:
            continue
        nome = limpar(nome_tag)

        # Descrição: <p class="item-description">
        desc_tag = produto.select_one("p.item-description")
        descricao = limpar(desc_tag) if desc_tag else None

        precos = extrair_precos_item(produto, mapa_tamanhos)

        itens.append({
            "nome": nome,
            "descricao": descricao,
            "precos_por_tamanho": precos,
        })
    return itens


def parsear_cardapio(html: str, url: str) -> dict:
    """Recebe HTML completo e retorna cardápio estruturado."""
    soup = BeautifulSoup(html, "lxml")

    resultado = {
        "nome": "",
        "url": url,
        "categorias": [],
        "combos": [],
    }

    h1 = soup.select_one("h1")
    if h1:
        resultado["nome"] = limpar(h1)

    for h2 in soup.select("h2.categoria-title"):
        nome_secao = limpar(h2)

        nome_lower = nome_secao.lower()
        eh_combo = bool(_RE_COMBO.search(nome_secao))

        # Ignora seções de bebida puras — mas não combos que mencionam bebida no nome
        if not eh_combo and any(p in nome_lower for p in IGNORAR_SECOES):
            continue

        secao_li = h2.find_parent("li")
        if not secao_li:
            continue

        mapa_tamanhos = extrair_mapa_tamanhos(secao_li)

        # Horário da seção (ex: "18:00 - 23:00")
        horario = None
        for small in secao_li.select("small.break"):
            t = limpar(small)
            if re.match(r"\d{2}:\d{2}\s*-\s*\d{2}:\d{2}", t):
                horario = t
                break

        itens = extrair_itens_secao(secao_li, mapa_tamanhos)

        secao_data = {
            "categoria": nome_secao,
            "tamanhos_disponiveis": list(mapa_tamanhos.values()),
            "itens": itens,
        }
        if horario:
            secao_data["horario"] = horario

        if eh_combo:
            resultado["combos"].append({
                "categoria": nome_secao,
                "tamanhos_disponiveis": list(mapa_tamanhos.values()),
                "itens": itens,
            })
        else:
            resultado["categorias"].append(secao_data)

    return resultado


def _extrair_restaurantes_do_html(soup, vistos: set, filtros: list) -> list:
    """Parseia <a> com slug de restaurante dentro de um BeautifulSoup já carregado."""
    encontrados = []
    # Aceita hrefs absolutos ou relativos contendo a cidade
    cidade_slug = CIDADE_URL.split("aiqfome.com")[-1]  # ex: /PR/pato-branco
    for a in soup.select(f"a[href*='{cidade_slug}/']"):
        href = a.get("href", "")
        partes = href.rstrip("/").split("/")
        # href relativo: ['', 'PR', 'pato-branco', 'slug'] → 4 partes
        # href absoluto: ['https:', '', 'aiqfome.com', 'PR', 'pato-branco', 'slug'] → 6 partes
        min_partes = 4 if not href.startswith("http") else 6
        if len(partes) < min_partes:
            continue
        slug = partes[-1]
        if not slug or slug == cidade_slug.split("/")[-1]:
            continue  # evitar link de volta para a própria cidade

        url = href if href.startswith("http") else f"https://aiqfome.com{href}"
        # Normalizar para domínio principal (remover subdomínios como edivaldo.)
        url = re.sub(r"https://[^/]+\.aiqfome\.com", "https://aiqfome.com", url)

        if url in vistos:
            continue
        vistos.add(url)

        nome = slug.replace("-", " ").title()

        if filtros:
            texto = limpar(a)
            if not any(f.lower() in texto.lower() for f in filtros):
                continue

        encontrados.append({"nome": nome, "url": url})
    return encontrados


def obter_lista_restaurantes(page, max_n) -> list:
    print(f"🌐 Carregando lista: {CIDADE_URL}")

    # Interceptar respostas de rede que retornem slugs de restaurantes (API JSON)
    slugs_via_api: list[dict] = []

    def _on_response(response):
        url = response.url
        if "aiqfome.com" in url and any(k in url for k in ["/restaurante", "/lista", "/cidade", "slug"]):
            try:
                data = response.json()
                # Procurar slugs em qualquer nível do JSON
                raw = json.dumps(data)
                for m in re.finditer(r'"slug"\s*:\s*"([a-z0-9\-]+)"', raw):
                    slug = m.group(1)
                    u = f"https://aiqfome.com/PR/pato-branco/{slug}"
                    if not any(r["url"] == u for r in slugs_via_api):
                        slugs_via_api.append({"nome": slug.replace("-", " ").title(), "url": u})
            except Exception:
                pass

    page.on("response", _on_response)

    page.goto(CIDADE_URL, wait_until="domcontentloaded", timeout=60000)

    # Scroll progressivo para forçar lazy-load / infinite scroll
    print("  📜 Fazendo scroll para carregar todos os restaurantes...")
    prev_count = -1
    vistos: set = set()
    restaurantes: list = []

    for tentativa in range(20):  # até ~20 scrolls
        page.wait_for_timeout(1500)

        html = page.content()
        soup = BeautifulSoup(html, "lxml")
        novos = _extrair_restaurantes_do_html(soup, vistos, FILTROS_CATEGORIA)
        restaurantes.extend(novos)

        total_agora = len(restaurantes)
        if total_agora == prev_count:
            break  # nada novo carregado → chegou ao fim
        prev_count = total_agora
        print(f"  ... {total_agora} restaurantes (scroll {tentativa + 1})")

        # Rolar até o fim da página
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    # Complementar com slugs capturados via API (se houver e não duplicar)
    urls_html = {r["url"] for r in restaurantes}
    for r in slugs_via_api:
        if r["url"] not in urls_html:
            restaurantes.append(r)
            urls_html.add(r["url"])

    page.remove_listener("response", _on_response)

    if not restaurantes:
        print("  ⚠️  Nenhum restaurante encontrado via HTML/scroll.")
        print("  💡 Tente salvar o HTML da página de listagem e inspecionar manualmente.")

    if max_n:
        restaurantes = restaurantes[:max_n]

    print(f"✅ {len(restaurantes)} restaurantes encontrados")
    return restaurantes


def extrair_cardapio_restaurante(page, restaurante: dict) -> dict:
    url = restaurante["url"]
    print(f"  🍕 {restaurante['nome']}  →  {url}")
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        html = page.content()
        cardapio = parsear_cardapio(html, url)
        cardapio["nome"] = cardapio["nome"] or restaurante["nome"]

        total = sum(len(c["itens"]) for c in cardapio["categorias"])
        print(f"     → {len(cardapio['categorias'])} categorias | {total} itens | {len(cardapio['combos'])} combos")
        return cardapio
    except Exception as e:
        print(f"     ⚠️  Erro: {e}")
        return {"nome": restaurante["nome"], "url": url, "erro": str(e), "categorias": [], "combos": []}


def main():
    max_n = int(sys.argv[1]) if len(sys.argv) > 1 else None

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(extra_http_headers=HEADERS)

        restaurantes = obter_lista_restaurantes(page, max_n)

        # Diagnóstico: se não encontrou nada, salvar HTML da listagem para inspeção
        if not restaurantes:
            print("\n🔍 Salvando HTML da listagem para diagnóstico...")
            page.goto(CIDADE_URL, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(4000)
            page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
            page.wait_for_timeout(2000)
            dump_path = Path("debug_listagem.html")
            dump_path.write_text(page.content(), encoding="utf-8")
            print(f"   → Salvo em: {dump_path}")
            print("   Abra esse arquivo no browser e inspecione a estrutura dos links.")
            browser.close()
            return

        restaurantes = obter_lista_restaurantes(page, max_n)

        resultados = []
        for i, rest in enumerate(restaurantes, 1):
            print(f"\n[{i}/{len(restaurantes)}]")
            resultados.append(extrair_cardapio_restaurante(page, rest))

        browser.close()

    agora = datetime.now().strftime("%Y%m%d_%H%M")
    saida = Path(f"aiqfome_patobranco_{agora}.json")
    with open(saida, "w", encoding="utf-8") as f:
        json.dump({
            "metadata": {
                "cidade": "Pato Branco - PR",
                "fonte": CIDADE_URL,
                "data_coleta": datetime.now().isoformat(),
                "total_restaurantes": len(resultados),
            },
            "restaurantes": resultados,
        }, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Salvo em: {saida}")


if __name__ == "__main__":
    main()