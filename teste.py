# diag.py
import asyncio, re
from playwright.async_api import async_playwright

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=False)
        pg = await b.new_page(locale="pt-BR")
        await pg.goto("https://www.carrosnaweb.com.br/", wait_until="domcontentloaded", timeout=60000)
        await pg.wait_for_timeout(5000)
        print("URL:", pg.url)
        print("TITULO:", await pg.title())
        await pg.screenshot(path="home.png", full_page=True)
        open("home.html", "w", encoding="utf-8").write(await pg.content())
        hrefs = await pg.eval_on_selector_all("a[href]", "e => e.map(a => a.getAttribute('href'))")
        print("TOTAL LINKS:", len(hrefs))
        for h in sorted(set(hrefs))[:80]:
            print("  ", h)
        sels = await pg.eval_on_selector_all("select", "e => e.map(s => [s.name, s.options.length, [...s.options].slice(0,5).map(o => o.value + '=' + o.text)])")
        print("SELECTS:", sels)
        await b.close()

asyncio.run(main())