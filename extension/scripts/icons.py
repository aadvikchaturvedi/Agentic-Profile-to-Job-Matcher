"""Renders scripts/icon.svg to the PNG sizes Chrome needs."""
import pathlib
from playwright.sync_api import sync_playwright

here = pathlib.Path(__file__).parent
svg = (here / "icon.svg").read_text()
with sync_playwright() as p:
    b = p.chromium.launch()
    for n in (16, 32, 48, 128):
        page = b.new_page(viewport={"width": n, "height": n})
        page.set_content(f"<style>*{{margin:0}}svg{{display:block;width:{n}px;height:{n}px}}</style>{svg}")
        page.screenshot(path=here.parent / f"public/icons/icon-{n}.png", omit_background=True)
    b.close()
