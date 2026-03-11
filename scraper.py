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
import unicodedata
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright
from bs4 import BeautifulSoup

# URL da cidade — o servidor redireciona para /restaurantes/pato-branco-PR automaticamente
CIDADE_URL = "https://aiqfome.com/PR/pato-branco"

# Categorias que o restaurante deve TER (no card da listagem) para ser incluído.
# Match por substring normalizada (sem acento, lowercase). Basta uma bater.
# Vazio = inclui todos.
CATEGORIAS_ALVO = ["pizza", "calzone"]

# Seções de cardápio a ignorar dentro de cada restaurante
IGNORAR_SECOES = [
    # Bebidas
    "bebida", "refrigerante", "suco", "agua", "cerveja", "drink", "vinho",
    "espumante", "dose", "energetico",
    # Não-pizza
    "hamburguer", "burger", "lanche",
    "paste",        # pastel / pasteis / pastéis
    "esfiha", "esfirra",
    "salgado", "coxinha", "empada",
    "japonesa", "temaki", "sushi",
    "acai",
    "sobremesa", "doce", "bolo", "sorvete",
    "porcao", "porcoes", "petisco", "entrada",
]

# Regex para detectar seção de combo (palavra inteira)
_RE_COMBO = re.compile(r"\bcombo\b", re.IGNORECASE)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
}


# ---------------------------------------------------------------------------
# Utilitários
# ---------------------------------------------------------------------------

def normalizar(texto: str) -> str:
    """Lowercase sem acentos — para comparação robusta."""
    return unicodedata.normalize("NFD", texto.lower()).encode("ascii", "ignore").decode()


def limpar(tag) -> str:
    """Texto limpo de uma tag BS4 ou string."""
    if tag is None:
        return ""
    t = tag if isinstance(tag, str) else tag.get_text()
    return " ".join(t.split())


# ---------------------------------------------------------------------------
# Parsing do cardápio
# ---------------------------------------------------------------------------

def extrair_mapa_tamanhos(secao_li) -> dict:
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
    precos = {}
    for i, bloco in enumerate(produto_li.select("span[class*='distancia-precos']")):
        classes = " ".join(bloco.get("class", []))
        m = re.search(r"tam-(\d+)", classes)
        label = mapa_tamanhos.get(int(m.group(1)), f"Tamanho {m.group(1)}") if m else f"Tamanho {i+1}"

        link = bloco.select_one("a.medium-large-font")
        preco = limpar(link) if link else limpar(bloco.select_one("a") or bloco)

        del_tag = bloco.select_one("del")
        preco_original = limpar(del_tag) if del_tag else None
        if preco_original and preco_original.lower().startswith("de "):
            preco_original = preco_original[3:]

        precos[label] = {"preco": preco, "preco_original": preco_original}
    return precos


def extrair_itens_secao(secao_li, mapa_tamanhos: dict) -> list:
    itens = []
    for produto in secao_li.select("li.margin-bottom"):
        nome_tag = produto.select_one("h3")
        if not nome_tag:
            continue
        desc_tag = produto.select_one("p.item-description")
        itens.append({
            "nome": limpar(nome_tag),
            "descricao": limpar(desc_tag) if desc_tag else None,
            "precos_por_tamanho": extrair_precos_item(produto, mapa_tamanhos),
        })
    return itens


def parsear_cardapio(html: str, url: str) -> dict:
    soup = BeautifulSoup(html, "lxml")
    resultado = {"nome": "", "url": url, "categorias": [], "combos": []}

    h1 = soup.select_one("h1")
    if h1:
        resultado["nome"] = limpar(h1)

    for h2 in soup.select("h2.categoria-title"):
        nome_secao = limpar(h2)
        nome_norm = normalizar(nome_secao)
        eh_combo = bool(_RE_COMBO.search(nome_secao))

        if not eh_combo and any(p in nome_norm for p in IGNORAR_SECOES):
            continue

        secao_li = h2.find_parent("li")
        if not secao_li:
            continue

        mapa_tamanhos = extrair_mapa_tamanhos(secao_li)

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
            resultado["combos"].append(secao_data)
        else:
            resultado["categorias"].append(secao_data)

    return resultado


# ---------------------------------------------------------------------------
# Listagem de restaurantes
# ---------------------------------------------------------------------------

def _categorias_do_card(a_tag) -> str:
    p = a_tag.select_one("p[title]")
    return p.get("title", "") if p else ""


def _incluir_restaurante(cats_raw: str) -> bool:
    if not CATEGORIAS_ALVO:
        return True
    cats_norm = normalizar(cats_raw)
    return any(alvo in cats_norm for alvo in CATEGORIAS_ALVO)


def _extrair_restaurantes_do_html(soup, vistos: set) -> tuple:
    incluidos, excluidos = [], []
    cidade_slug = CIDADE_URL.split("aiqfome.com")[-1]

    for a in soup.select(f"a[href*='{cidade_slug}/']"):
        href = a.get("href", "")
        partes = href.rstrip("/").split("/")
        min_partes = 4 if not href.startswith("http") else 6
        if len(partes) < min_partes:
            continue
        slug = partes[-1]
        if not slug or slug == cidade_slug.split("/")[-1]:
            continue

        url = href if href.startswith("http") else f"https://aiqfome.com{href}"
        url = re.sub(r"https://[^/]+\.aiqfome\.com", "https://aiqfome.com", url)

        if url in vistos:
            continue
        vistos.add(url)

        nome_tag = a.select_one("h2")
        nome = limpar(nome_tag) if nome_tag else slug.replace("-", " ").title()
        cats = _categorias_do_card(a)
        entry = {"nome": nome, "url": url, "categorias_card": cats}

        if _incluir_restaurante(cats):
            incluidos.append(entry)
        else:
            excluidos.append(entry)

    return incluidos, excluidos


def obter_lista_restaurantes(page, max_n) -> tuple:
    print(f"🌐 Carregando lista: {CIDADE_URL}")
    page.goto(CIDADE_URL, wait_until="domcontentloaded", timeout=60000)

    print("  📜 Fazendo scroll para carregar todos os restaurantes...")
    prev_count = -1
    vistos: set = set()
    incluidos: list = []
    excluidos: list = []

    for tentativa in range(20):
        page.wait_for_timeout(1500)

        soup = BeautifulSoup(page.content(), "lxml")
        novos_inc, novos_exc = _extrair_restaurantes_do_html(soup, vistos)
        incluidos.extend(novos_inc)
        excluidos.extend(novos_exc)

        total_agora = len(incluidos) + len(excluidos)
        if total_agora == prev_count:
            break
        prev_count = total_agora
        print(f"  ... {len(incluidos)} incluídos / {len(excluidos)} excluídos (scroll {tentativa + 1})")

        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")

    if not incluidos and not excluidos:
        print("  ⚠️  Nenhum restaurante encontrado.")
        print("  🔍 Salvando HTML para diagnóstico → debug_listagem.html")
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        page.wait_for_timeout(2000)
        Path("debug_listagem.html").write_text(page.content(), encoding="utf-8")

    if max_n:
        incluidos = incluidos[:max_n]

    print(f"✅ {len(incluidos)} para scraping | {len(excluidos)} excluídos por categoria")
    return incluidos, excluidos


# ---------------------------------------------------------------------------
# Scraping de cardápio individual
# ---------------------------------------------------------------------------

def extrair_cardapio_restaurante(page, restaurante: dict) -> dict:
    url = restaurante["url"]
    print(f"  🍕 {restaurante['nome']}  →  {url}")
    try:
        page.goto(url, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(3000)
        cardapio = parsear_cardapio(page.content(), url)
        cardapio["nome"] = cardapio["nome"] or restaurante["nome"]
        cardapio["categorias_card"] = restaurante.get("categorias_card", "")

        total = sum(len(c["itens"]) for c in cardapio["categorias"])
        print(f"     → {len(cardapio['categorias'])} seções | {total} itens | {len(cardapio['combos'])} combos")
        return cardapio
    except Exception as e:
        print(f"     ⚠️  Erro: {e}")
        return {
            "nome": restaurante["nome"],
            "url": url,
            "categorias_card": restaurante.get("categorias_card", ""),
            "erro": str(e),
            "categorias": [],
            "combos": [],
        }


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    max_n = int(sys.argv[1]) if len(sys.argv) > 1 else None

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(extra_http_headers=HEADERS)

        incluidos, excluidos = obter_lista_restaurantes(page, max_n)

        if not incluidos:
            browser.close()
            return

        resultados = []
        for i, rest in enumerate(incluidos, 1):
            print(f"\n[{i}/{len(incluidos)}]")
            resultados.append(extrair_cardapio_restaurante(page, rest))

        browser.close()

    agora = datetime.now().strftime("%Y%m%d_%H%M")
    pasta = Path(__file__).parent / "results"
    pasta.mkdir(exist_ok=True)
    saida = pasta / f"aiqfome_patobranco_{agora}.json"
    with open(saida, "w", encoding="utf-8") as f:
        json.dump({
            "metadata": {
                "cidade": "Pato Branco - PR",
                "fonte": CIDADE_URL,
                "data_coleta": datetime.now().isoformat(),
                "total_incluidos": len(resultados),
                "total_excluidos": len(excluidos),
                "filtro_categorias_alvo": CATEGORIAS_ALVO,
            },
            "restaurantes": resultados,
            "excluidos": [
                {"nome": r["nome"], "url": r["url"], "categorias_card": r["categorias_card"]}
                for r in excluidos
            ],
        }, f, ensure_ascii=False, indent=2)

    print(f"\n✅ Salvo em: {saida}")
    print(f"   {len(resultados)} restaurantes | {len(excluidos)} excluídos registrados no JSON")


if __name__ == "__main__":
    main()