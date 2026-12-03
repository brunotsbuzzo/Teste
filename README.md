# Teste



"""
Scraper de fichas técnicas do Carros na Web (carrosnaweb.com.br) com Playwright.
Coleta todas as versões com ano-modelo 2026 ou 2027.

Instalação:
    pip install playwright
    playwright install chromium

Uso:
    python scraper_carrosnaweb.py              # roda tudo
    python scraper_carrosnaweb.py --headed     # abre o navegador visível (ajuda contra bloqueio)
    python scraper_carrosnaweb.py --marcas Fiat Toyota   # só algumas marcas

Saída:
    fichas_2026_2027.json  e  fichas_2026_2027.csv
    progresso.json (permite retomar se cair no meio)

Respeite os termos de uso do site: o script já usa pausas entre requisições.
"""

import argparse
import asyncio
import csv
import json
import random
import re
from pathlib import Path
from urllib.parse import urljoin

from playwright.async_api import async_playwright, TimeoutError as PWTimeout

BASE = "https://www.carrosnaweb.com.br/"
ANOS_ALVO = {"2026", "2027"}
PAUSA = (1.5, 3.5)          # segundos entre páginas (aleatório)
TIMEOUT = 45_000
SAIDA_JSON = Path("fichas_2026_2027.json")
SAIDA_CSV = Path("fichas_2026_2027.csv")
PROGRESSO = Path("progresso.json")

RE_FABRICANTE = re.compile(r"catalogo\.asp\?fabricante=", re.I)
RE_MODELO = re.compile(r"(catalogomodelo|m_modelo|modelo)\.asp\?", re.I)
RE_FICHA = re.compile(r"fichadetalhe\.asp\?codigo=(\d+)", re.I)
RE_ANO = re.compile(r"\b(20\d{2})\b")


async def pausa():
    await asyncio.sleep(random.uniform(*PAUSA))


async def abrir(page, url, tentativas=3):
    """Navega com retry. Retorna True se carregou."""
    for i in range(1, tentativas + 1):
        try:
            resp = await page.goto(url, wait_until="domcontentloaded", timeout=TIMEOUT)
            if resp and resp.status in (403, 429, 503):
                print(f"  ! HTTP {resp.status} em {url} (tentativa {i}); aguardando...")
                await asyncio.sleep(15 * i)
                continue
            await pausa()
            return True
        except PWTimeout:
            print(f"  ! timeout em {url} (tentativa {i})")
            await asyncio.sleep(5 * i)
    return False


async def links(page, regex):
    """Coleta (texto, url absoluta) de todos os <a> cujo href casa com o regex."""
    itens = await page.eval_on_selector_all(
        "a[href]", "els => els.map(e => [e.innerText.trim(), e.getAttribute('href')])"
    )
    vistos, out = set(), []
    for texto, href in itens:
        if href and regex.search(href):
            url = urljoin(page.url, href)
            if url not in vistos:
                vistos.add(url)
                out.append((texto, url))
    return out


def eh_ano_alvo(texto):
    return bool(set(RE_ANO.findall(texto or "")) & ANOS_ALVO)


async def extrair_ficha(page, url):
    """Lê a ficha: linhas de tabela com 2 células (rótulo | valor)."""
    dados = await page.evaluate(
        """() => {
            const out = {};
            document.querySelectorAll('tr').forEach(tr => {
                const tds = tr.querySelectorAll('td');
                if (tds.length === 2) {
                    const k = tds[0].innerText.replace(/\\s+/g, ' ').trim().replace(/:$/, '');
                    const v = tds[1].innerText.replace(/\\s+/g, ' ').trim();
                    if (k && v && k.length < 60 && !(k in out)) out[k] = v;
                }
            });
            return out;
        }"""
    )
    titulo = (await page.title()) or ""
    h = await page.query_selector("h1, .titulo, font[size='4'], b")
    nome = (await h.inner_text()).strip() if h else titulo
    return {"url": url, "codigo": RE_FICHA.search(url).group(1), "nome": nome, **dados}


async def main(args):
    prog = json.loads(PROGRESSO.read_text("utf-8")) if PROGRESSO.exists() else {"feitos": [], "fichas": []}
    feitos = set(prog["feitos"])
    fichas = prog["fichas"]

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=not args.headed)
        ctx = await browser.new_context(
            user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"),
            locale="pt-BR",
            viewport={"width": 1366, "height": 900},
        )
        # Bloqueia imagens/fontes/anúncios: acelera e reduz timeouts
        await ctx.route(re.compile(r".*\.(png|jpe?g|gif|webp|svg|woff2?|ttf)(\?.*)?$"), lambda r: r.abort())
        await ctx.route(re.compile(r".*(googlesyndication|doubleclick|adservice|google-analytics).*"),
                        lambda r: r.abort())
        page = await ctx.new_page()

        # 1) Fabricantes
        if not await abrir(page, BASE):
            raise SystemExit("Não consegui abrir a página inicial (bloqueio?). Tente --headed.")
        fabricantes = await links(page, RE_FABRICANTE)
        if args.marcas:
            alvo = {m.lower() for m in args.marcas}
            fabricantes = [f for f in fabricantes if f[0].lower() in alvo or
                           any(m in f[1].lower() for m in alvo)]
        print(f"{len(fabricantes)} fabricantes")

        for nome_fab, url_fab in fabricantes:
            print(f"\n== {nome_fab}")
            if not await abrir(page, url_fab):
                continue

            # 2) Modelos do fabricante (e fichas que já aparecem direto na página)
            modelos = await links(page, RE_MODELO)
            fichas_pagina = await links(page, RE_FICHA)

            candidatos = [(t, u) for t, u in fichas_pagina if eh_ano_alvo(t)]
            for nome_mod, url_mod in modelos:
                if not await abrir(page, url_mod):
                    continue
                for t, u in await links(page, RE_FICHA):
                    # Filtra pelo texto do link; se o link não tiver ano, entra e confere depois
                    if eh_ano_alvo(t) or not RE_ANO.search(t or ""):
                        candidatos.append((t, u))

            # 3) Fichas
            for texto, url in dict((u, (t, u)) for t, u in candidatos).values():
                cod = RE_FICHA.search(url).group(1)
                if cod in feitos:
                    continue
                if not await abrir(page, url):
                    continue
                ficha = await extrair_ficha(page, url)
                texto_total = " ".join([texto, ficha.get("nome", "")] +
                                       [v for k, v in ficha.items() if "ano" in k.lower()])
                feitos.add(cod)
                if eh_ano_alvo(texto_total):
                    ficha["fabricante"] = nome_fab
                    fichas.append(ficha)
                    print(f"  + {ficha['nome'][:70]}")
                PROGRESSO.write_text(json.dumps({"feitos": sorted(feitos), "fichas": fichas},
                                                ensure_ascii=False), "utf-8")

        await browser.close()

    # 4) Exporta
    SAIDA_JSON.write_text(json.dumps(fichas, ensure_ascii=False, indent=2), "utf-8")
    colunas = ["fabricante", "nome", "codigo", "url"]
    colunas += sorted({k for f in fichas for k in f} - set(colunas))
    with SAIDA_CSV.open("w", newline="", encoding="utf-8-sig") as fp:
        w = csv.DictWriter(fp, fieldnames=colunas, delimiter=";")
        w.writeheader()
        w.writerows(fichas)
    print(f"\n{len(fichas)} fichas salvas em {SAIDA_JSON} e {SAIDA_CSV}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true", help="abre o navegador visível")
    ap.add_argument("--marcas", nargs="*", help="filtra fabricantes (ex.: Fiat Toyota)")
    asyncio.run(main(ap.parse_args()))
