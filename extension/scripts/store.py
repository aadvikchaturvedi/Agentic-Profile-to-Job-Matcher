"""Makes the store images in store/. Run `npm run build` first.

Uses an invented resume and an invented job page, so no real person, company or
site appears. The page reader needs site access here because a toolbar click
can't be automated; the shipped build does not have it.
"""
import base64
import http.server
import json
import pathlib
import shutil
import tempfile
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).parent.parent
OUT = ROOT / "store"
CV = b"""Alex Example
Senior Software Engineer, Example Works | 2017 - 2024
Skills: Python, Django, Docker, PostgreSQL, AWS, React, TypeScript, Git, Agile"""
JOBS = [
    ("Senior Python Engineer", "Northwind Labs", "Remote", "$130,000 - $165,000", "Build APIs with Python, Django, PostgreSQL, Docker and AWS. 5+ years."),
    ("Full Stack Developer", "Bluefield Health", "Hybrid, Austin", "$115,000 - $140,000", "React, TypeScript, Python, Docker and GraphQL. Agile team."),
    ("Platform Engineer", "Cedar Systems", "Remote", "$140,000 - $170,000", "Kubernetes, Terraform, AWS, Docker, Python and Prometheus."),
    ("Data Engineer", "Harbor Analytics", "Boston", "$125,000 - $150,000", "Python, SQL, Airflow, Spark and Snowflake. 4+ years."),
    ("Marketing Manager", "Juniper Goods", "On-site, Denver", "$85,000 - $105,000", "SEO, content marketing, Google Analytics, HubSpot and email marketing."),
]
PAGE = """<!doctype html><meta charset=utf-8><title>Open roles</title><style>
body{font:16px system-ui;margin:0;background:#f1f5f9;color:#0f172a}header{background:#0f766e;color:#fff;padding:22px 40px;font-size:22px;font-weight:700}
ul{list-style:none;padding:0;margin:24px 40px;display:grid;gap:14px}li{background:#fff;border-radius:12px;padding:16px 20px;box-shadow:0 1px 3px #0002}
h2{margin:0 0 4px;font-size:18px}p{margin:3px 0;color:#475569;font-size:14px}a{color:#0f766e}</style><header>Example Job Board</header><ul>""" + "".join(
    f'<li><h2>{t}</h2><p class="company">{c}</p><p class="location">{l}</p><p class="salary">{s}</p><p>{d}</p><a href="/j/{i}">View role</a></li>'
    for i, (t, c, l, s, d) in enumerate(JOBS)) + "</ul>"


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(PAGE.encode())

    def log_message(self, *a):
        pass


server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=server.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{server.server_address[1]}/"
OUT.mkdir(exist_ok=True)

with tempfile.TemporaryDirectory() as tmp, sync_playwright() as p:
    ext = pathlib.Path(tmp) / "ext"
    shutil.copytree(ROOT / "dist", ext)
    m = json.loads((ext / "manifest.json").read_text())
    m["host_permissions"] = ["http://127.0.0.1/*"]
    (ext / "manifest.json").write_text(json.dumps(m))
    ctx = p.chromium.launch_persistent_context(f"{tmp}/p", channel="chromium", device_scale_factor=1,
        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
    sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
    panel = ctx.new_page()
    panel.set_viewport_size({"width": 400, "height": 800})
    panel.goto(f"chrome-extension://{sw.url.split('/')[2]}/sidepanel.html")
    panel.get_by_role("button", name="Get started").wait_for()
    tab = ctx.new_page()
    tab.set_viewport_size({"width": 880, "height": 800})
    tab.goto(URL)
    left = {"light": tab.screenshot()}
    canvas = p.chromium.launch()

    def shot(name, scheme="light"):
        panel.wait_for_timeout(300)
        panel.evaluate("document.activeElement.blur()")
        uri = lambda b: "data:image/png;base64," + base64.b64encode(b).decode()
        page = canvas.new_page(viewport={"width": 1280, "height": 800})
        page.set_content(f'<style>*{{margin:0}}body{{display:flex}}img{{display:block}}img+img{{border-left:1px solid #94a3b8;width:399px}}</style><img src="{uri(left["light"])}"><img src="{uri(panel.screenshot())}">')
        page.screenshot(path=OUT / f"{name}.png")
        page.close()

    shot("screenshot-1-welcome")
    panel.set_input_files("input[type=file]", {"name": "alex-resume.txt", "mimeType": "", "buffer": CV})
    panel.locator(".ok").wait_for()
    panel.get_by_role("button", name="Get started").click()
    # The address must not show the local test server.
    sw.evaluate("""async u => { const t = (await chrome.tabs.query({})).find(t => t.url === u);
        await chrome.storage.session.set({scanRequest: {id: '1', tabId: t.id, windowId: t.windowId}}); }""", tab.url)
    panel.locator(".card").first.wait_for()
    panel.evaluate("document.querySelector('.results-title').textContent = '5 jobs on jobs.example.com'")
    panel.evaluate("scrollTo(0, 0)")
    shot("screenshot-2-results")
    panel.locator(".card").nth(1).get_by_role("button", name="Why this score").click()
    panel.locator(".card").nth(1).evaluate("e => scrollTo(0, e.offsetTop - 80)")
    shot("screenshot-3-why")
    panel.get_by_role("button", name="Settings").click()
    panel.evaluate("scrollTo(0, 0)")
    shot("screenshot-4-settings")
    panel.emulate_media(color_scheme="dark")
    panel.get_by_role("button", name="Jobs").click()
    panel.evaluate("document.querySelector('.results-title').textContent = '5 jobs on jobs.example.com'")
    shot("screenshot-5-dark")
    ctx.close()

    icon = (ROOT / "scripts/icon.svg").read_text()
    tile = canvas.new_page(viewport={"width": 440, "height": 280})
    tile.set_content(f"""<style>*{{margin:0;box-sizing:border-box}}body{{height:280px;background:#312e81;color:#fff;font-family:system-ui;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:14px}}
        svg{{width:92px;height:92px}}h1{{font-size:34px}}p{{font-size:18px;color:#c7d2fe}}</style>{icon}<h1>Job Extract</h1><p>See which jobs fit your resume</p>""")
    tile.screenshot(path=OUT / "promo-440x280.png")
    canvas.close()
server.shutdown()
print(*sorted(f.name for f in OUT.glob("*.png")), sep="\n")
