"""End-to-end tests of the built extension in real Chromium. Run `npm run build` first.

A toolbar click can't be automated, so a copy of the build gets access to the
local fixture server instead of activeTab. One test uses the real manifest.
"""
import functools
import http.server
import io
import json
import pathlib
import shutil
import threading

import pytest
from docx import Document
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).parent
DIST = ROOT.parent / "dist"
CV = "Jane Doe\nSenior Software Engineer, Acme | 2016 - 2024\nSkills: Python, Django, Docker, PostgreSQL, AWS\n"

SERVED: list[str] = []

# Logged by test builds of Chromium, which have no built-in AI model.
NO_MODEL = "Unable to create a text session"

CARD = '<li class="card"><h3>{t}</h3><h4 class="company">{c}</h4><p class="location">{l}</p><a href="{u}">Apply</a></li>'
NAV = "<nav><ul><li><a href=/a>For engineers</a><p>Tools and training for teams</p></li><li><a href=/b>For managers</a><p>Plan work and hire people</p></li></ul></nav>"
PAGES = {
    "jsonld": '<script type="application/ld+json">not json</script><script type="application/ld+json">' + json.dumps({"@graph": [{
        "@type": "JobPosting", "title": "Data Engineer", "hiringOrganization": {"name": "Acme"}, "jobLocationType": "TELECOMMUTE",
        "baseSalary": {"currency": "USD", "value": {"minValue": 100000, "maxValue": 140000, "unitText": "YEAR"}},
        "description": "<p>Python</p><ul><li>SQL</li><li>Airflow</li></ul><img src=x onerror=\"window.pwned=1\"><script>window.pwned=1<\\/script>"}]}) + "</script><h1>x</h1>",
    "cards": NAV + "<div class=grid>" + "".join(f'<div class="col">{CARD.format(t=t, c=c, l="Boston, MA", u=f"/j/{i}")}</div>' for i, (t, c) in enumerate(
        [("Energy Engineer", "Vasquez Ltd"), ("Legal Executive", "Jackson Inc"), ("Product Manager", "Savage LLC")])) + "</div>",
    "table": "<table><tbody>" + "".join(f"<tr><td><a href='/t/{i}'>{t}</a></td><td>Remote</td><td>Full time</td></tr>" for i, t in enumerate(["Registered Nurse", "Pharmacist II", "Lab Technician"])) + "</tbody></table>",
    "links": "<main>" + "".join(f"<a href='/l/{i}'><div>{t}</div><div>Globex</div><div>Berlin</div></a>" for i, t in enumerate(["Backend Developer", "QA Analyst"])) + "</main>",
    "wrapped": "<table><tbody>" + "".join(f"<tr><td><a href='/w/{i}'><p>{t}</p><p>London, UK</p></a></td></tr>" for i, t in enumerate(["Account Executive", "Software Engineer, Infra"])) + "</tbody></table>",
    "odd": "<ul>" + "".join(f'<li><h2 class="x-company"><span>New</span> {t}<br>Acme Co</h2><span class="x-company-category">Category</span><p>Somewhere nice to work</p></li>' for t in ("Data Analyst", "Staff Nurse", "Make-up Guru")) + "</ul>",
    "single": "<main><h1>Head Chef</h1><p>Responsibilities: run the kitchen, food safety, cooking.</p><p>Requirements: 5 years. Full-time. Apply now.</p></main>",
    "article": NAV + "<article><h1>How engineers think</h1><p>" + "An essay about work. " * 40 + "</p></article>",
    "hostile": "<ul>" + CARD.format(t="=cmd|' /C calc'!A0 Engineer", c="<b>@Evil</b>", l="x", u="javascript:alert(1)")
        + CARD.format(t="&lt;img src=x onerror=alert(1)&gt; Developer", c="C", l="y", u="data:text/html,x") + "</ul>"
        + "<script>Array.prototype.map=()=>{throw 1};window.fetch=()=>{throw 1};Element.prototype.querySelectorAll=()=>{throw 1}</script>",
    "disguise": "<ul>" + CARD.format(t="Data Engineer\u202egnp", c="C", l="x", u="https://google.com:pw@evil.example/a") + CARD.format(t="Web Developer", c="D", l="y", u="/b") + "</ul>",
    "many": "<ul>" + "".join(CARD.format(t=f"Engineer {i}", c="C", l="x", u=f"/m/{i}") for i in range(250)) + "</ul>",
    "huge": "<div>" * 300 + "x" * 2_000_000 + "</div>" * 300 + "<ul>" + "".join(f"<li>word {i} text text text</li>" for i in range(20000)) + "</ul>",
}


@pytest.fixture(scope="session")
def site():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            SERVED.append(self.path)
            name = self.path.strip("/").split("?")[0]
            if name == "sample":
                body = (ROOT.parents[1] / "backend/tests/sample_jobs.html").read_text()
            else:
                body = f"<!doctype html><meta charset=utf-8><title>{name} page</title><body>{PAGES.get(name, '')}"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            # A strict page CSP must not stop the scan.
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'" if name == "hostile" else "default-src * 'unsafe-inline'")
            self.end_headers()
            self.wfile.write(body.encode())

        def log_message(self, *a):
            pass

    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_address[1]}"
    s.shutdown()


class Ext:
    def __init__(self, ctx, site):
        self.ctx, self.site, self.logs, self.requests = ctx, site, [], []
        self.sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")
        self.id = self.sw.url.split("/")[2]
        self.sw.on("console", lambda m: self.logs.append(("sw", m.type, m.text)))
        ctx.on("request", lambda r: self.requests.append(r.url))

    def panel(self, **kw):
        page = self.ctx.new_page()
        page.set_viewport_size({"width": kw.get("width", 360), "height": 800})
        page.on("console", lambda m: self.logs.append(("panel", m.type, m.text)) if m.type in ("error", "warning") and NO_MODEL not in m.text else None)
        page.on("pageerror", lambda e: self.logs.append(("panel", "pageerror", str(e))))
        page.goto(f"chrome-extension://{self.id}/sidepanel.html")
        return page

    def onboard(self, page, name="cv.txt", data=CV.encode()):
        page.set_input_files("input[type=file]", {"name": name, "mimeType": "", "buffer": data})
        page.locator(".ok").get_by_text("Found ").wait_for()
        page.get_by_role("button", name="Get started").click()
        page.get_by_role("button", name="Scan this page").wait_for()

    def click_icon_on(self, path):
        """What background.js does when the toolbar icon is clicked on a tab."""
        tab = self.ctx.new_page()
        tab.on("dialog", lambda d: self.logs.append(("tab", "dialog", d.message)))
        tab.goto(path if "://" in path else f"{self.site}/{path}")
        self.sw.evaluate("""async (url) => {
            const tabs = await chrome.tabs.query({});
            const t = tabs.find(t => t.url === url) || tabs.find(t => t.active);
            await chrome.storage.session.set({scanRequest: {id: crypto.randomUUID(), tabId: t.id, windowId: t.windowId}});
        }""", tab.url)
        return tab

    def scan(self, panel, path):
        tab = self.click_icon_on(path)
        panel.get_by_text(" on 127.0.0.1").or_(panel.get_by_text("No jobs found")).first.wait_for()
        panel.wait_for_timeout(150)
        tab.close()
        return panel.locator(".card h3").all_inner_texts()


@pytest.fixture
def launch(tmp_path, site):
    with sync_playwright() as p:
        open_ctx = []

        def go(real=False, **kw):
            d = tmp_path / f"ext{len(open_ctx)}"
            shutil.copytree(DIST, d)
            # Stands in for the PDF worker in the test that nothing can send data out.
            (d / "probe-worker.js").write_text("const B = location.hash.slice(1); fetch(B).then(() => postMessage('SENT'), () => postMessage('blocked'));")
            if not real:
                m = json.loads((d / "manifest.json").read_text())
                m["host_permissions"] = ["http://127.0.0.1/*"]
                (d / "manifest.json").write_text(json.dumps(m))
            ctx = p.chromium.launch_persistent_context(
                str(tmp_path / f"profile{len(open_ctx)}"), channel="chromium", headless=True,
                args=[f"--disable-extensions-except={d}", f"--load-extension={d}"], accept_downloads=True, **kw)
            ctx.grant_permissions([])
            open_ctx.append(ctx)
            return Ext(ctx, site)

        yield go
        for c in open_ctx:
            c.close()


@pytest.fixture
def ext(launch):
    e = launch()
    yield e
    assert e.logs == []
    # Nothing may leave the browser, apart from the pages these tests open.
    assert [u for u in e.requests if not u.startswith((e.site, f"chrome-extension://{e.id}", "blob:", "data:", "about:", "chrome://"))] == []


def test_onboarding_needs_a_resume(ext):
    p = ext.panel()
    p.get_by_role("button", name="Get started").click(force=True)
    assert p.get_by_role("heading", name="Find the jobs that fit you").is_visible()
    ext.onboard(p)
    stored = ext.sw.evaluate("chrome.storage.local.get()")
    assert "Python" in stored["profile"]["skills"]
    assert "Jane Doe" not in json.dumps(stored)  # the resume's text is not kept
    p.reload()
    p.get_by_role("button", name="Scan this page").wait_for()


def docx():
    d = Document()
    d.add_paragraph("Senior Accountant")
    t = d.add_table(1, 1)
    t.cell(0, 0).text = "QuickBooks, Payroll and Financial Reporting"
    b = io.BytesIO()
    d.save(b)
    return b.getvalue()


def test_docx_including_tables(ext):
    p = ext.panel()
    ext.onboard(p, "cv.docx", docx())
    prof = ext.sw.evaluate("chrome.storage.local.get()")["profile"]
    assert {"QuickBooks", "Payroll", "Financial Reporting"} <= set(prof["skills"]) and prof["titles"] == ["Senior Accountant"]


def test_pdf(ext, launch):
    with_pdf = ext.ctx.new_page()
    with_pdf.set_content(f"<pre>{CV}</pre>")
    data = with_pdf.pdf()
    with_pdf.close()
    ext.onboard(ext.panel(), "cv.pdf", data)
    prof = ext.sw.evaluate("chrome.storage.local.get()")["profile"]
    assert {"Python", "Django", "Docker"} <= set(prof["skills"]) and prof["years"] == 8


@pytest.mark.parametrize("name,data,message", [
    ("a.txt", b"", "empty"), ("a.txt", b"short", "no text"), ("a.png", b"\x89PNG\r\n\x1a\n\0", "Use a PDF"),
    ("a.pdf", b"%PDF-1.7 broken", "damaged"), ("a.docx", b"PK\x03\x04broken", "damaged"),
    ("a.txt", b"a" * (10 * 1024 * 1024 + 1), "over 10 MB"),
], ids=["empty", "short", "png", "pdf", "docx", "big"])
def test_bad_resumes_explain_themselves(launch, name, data, message):
    p = launch().panel()
    p.set_input_files("input[type=file]", {"name": name, "mimeType": "", "buffer": data})
    alert = p.get_by_role("alert")
    alert.wait_for()
    assert message in alert.inner_text()
    ext_retry = {"name": "cv.txt", "mimeType": "", "buffer": CV.encode()}
    p.set_input_files("input[type=file]", ext_retry)
    p.locator(".ok").get_by_text("Found ").wait_for()


@pytest.mark.parametrize("path,titles", [
    ("jsonld", {"Data Engineer"}),
    ("cards", {"Energy Engineer", "Legal Executive", "Product Manager"}),
    ("table", {"Registered Nurse", "Pharmacist II", "Lab Technician"}),
    ("links", {"Backend Developer", "QA Analyst"}),
    ("wrapped", {"Account Executive", "Software Engineer, Infra"}),
    ("odd", {"Data Analyst", "Staff Nurse", "Make-up Guru"}),
    ("single", {"Head Chef"}),
    ("article", set()),
])
def test_page_layouts(ext, path, titles):
    p = ext.panel()
    ext.onboard(p)
    assert set(ext.scan(p, path)) == titles


def test_sample_page_details_and_ranking(ext):
    p = ext.panel()
    ext.onboard(p)
    titles = ext.scan(p, "sample")
    assert len(titles) == 5 and titles[0] == "Senior Python Engineer"
    card = p.locator(".card").first
    for text in ("TechJobs Inc.", "Remote", "$120,000 - $160,000"):
        assert text in card.inner_text()
    card.get_by_role("button", name="Why this score").click()
    assert "Kubernetes" in card.locator(".chip.missing").all_inner_texts()
    assert "Python" in card.locator(".chip.have").all_inner_texts()


def test_structured_data_is_inert(ext):
    p = ext.panel()
    ext.onboard(p)
    tab = ext.click_icon_on("jsonld")
    p.get_by_text(" on 127.0.0.1").wait_for()
    assert tab.evaluate("window.pwned") is None
    text = p.locator(".card").inner_text()
    assert "Acme" in text and "Remote" in text and "100,000 - 140,000" in text


def test_hostile_page(ext):
    p = ext.panel()
    ext.onboard(p)
    titles = ext.scan(p, "hostile")
    assert len(titles) == 2 and any("<img" in t for t in titles)  # shown as text
    assert p.locator(".card img").count() == 0 and p.locator(".card a").count() == 0
    with p.expect_download() as d:
        p.get_by_role("button", name="Export CSV").click()
    assert '"\'=cmd' in pathlib.Path(d.value.path()).read_text()


def test_company_inside_the_title_element(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "odd")
    assert p.locator(".card .grow > p").all_inner_texts() == ["Acme Co"] * 3


def test_limits(ext):
    p = ext.panel()
    ext.onboard(p)
    assert len(ext.scan(p, "many")) == 100
    ext.scan(p, "huge")


def test_filters_export_and_links(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "sample")
    p.get_by_label("Workplace").select_option("Remote")
    remote = p.locator(".card").count()
    assert 0 < remote < 5
    p.get_by_label("Filter by title").fill("zzzz")
    p.get_by_role("button", name="Clear filters").click()
    assert p.locator(".card").count() == 5
    with p.expect_download() as d:
        p.get_by_role("button", name="Export JSON").click()
    data = json.loads(pathlib.Path(d.value.path()).read_text())
    assert len(data) == 5 and data[0]["url"].startswith(ext.site)
    link = p.locator(".card a").first
    assert link.get_attribute("rel") == "noreferrer" and link.get_attribute("target") == "_blank"
    p.get_by_role("button", name="Copy").click()
    p.get_by_role("status").filter(has_text="Cop").wait_for()


def test_request_made_before_panel_opens(ext):
    """First icon click: the request is stored before the panel has loaded."""
    p = ext.panel()
    ext.onboard(p)
    p.close()
    ext.click_icon_on("sample")
    ext.panel().get_by_text("5 jobs on").wait_for()


def test_other_windows_requests_are_ignored(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.sw.evaluate("chrome.storage.session.set({scanRequest: {id: 'x', tabId: 1, windowId: 999999}})")
    p.wait_for_timeout(300)
    assert p.get_by_text("Ready when you are").is_visible()


def test_history_is_capped_and_reopens(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "sample")
    ext.scan(p, "cards")
    p.get_by_role("button", name="History").click()
    assert p.locator(".history").count() == 2
    p.locator(".history").last.click()
    p.get_by_text("5 jobs on").wait_for()
    for i in range(21):
        tab = ext.click_icon_on(f"cards?{i}")
        p.wait_for_function("async (n) => (await chrome.storage.local.get('scans')).scans[0].url.endsWith('?' + n)", arg=i)
        tab.close()
    assert len(ext.sw.evaluate("chrome.storage.local.get()")["scans"]) == 20


def test_restricted_page(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.click_icon_on("chrome://version/")
    p.get_by_role("alert").get_by_text("can't be scanned").wait_for()


def test_closed_tab_then_retry_message(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.sw.evaluate("async () => chrome.storage.session.set({scanRequest: {id: 'x', tabId: 987654, windowId: (await chrome.windows.getLastFocused()).id}})")
    p.get_by_role("alert").get_by_text("didn't work").wait_for()
    assert p.get_by_role("button", name="Try again").is_visible()


def test_cancel_discards_the_result(ext):
    p = ext.panel()
    ext.onboard(p)
    p.evaluate("() => { const o = chrome.scripting.executeScript; chrome.scripting.executeScript = async (a) => { await new Promise(r => setTimeout(r, 800)); return o.call(chrome.scripting, a); }; }")
    ext.click_icon_on("sample")
    p.get_by_role("button", name="Cancel").click()
    p.wait_for_timeout(1200)
    assert p.locator(".card").count() == 0 and not ext.sw.evaluate("chrome.storage.local.get()").get("scans")


def test_without_a_click_the_real_build_cannot_read_pages(launch):
    e = launch(real=True)
    p = e.panel()
    e.onboard(p)
    tab = e.ctx.new_page()
    tab.goto(e.site + "/sample")
    p.evaluate("() => document.querySelector('button.primary').click()")
    p.get_by_role("alert").get_by_text("One more click").wait_for()


def test_storage_is_closed_to_page_scripts(ext):
    ext.onboard(ext.panel())
    tab = ext.click_icon_on("article")
    result = ext.sw.evaluate("""async (url) => {
        const t = (await chrome.tabs.query({})).find(t => t.url === url);
        const [{result}] = await chrome.scripting.executeScript({target: {tabId: t.id}, func: async () => {
            try { return JSON.stringify(await chrome.storage.local.get()); } catch (e) { return 'denied'; } }});
        return result;
    }""", tab.url)
    assert result == "denied"


def test_settings_edit_and_delete(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "sample")
    before = p.locator(".score").first.inner_text()
    p.get_by_role("button", name="Settings").click()
    p.get_by_label("Add a skill").fill("kubernetes")
    p.keyboard.press("Enter")
    p.get_by_role("button", name="Remove Kubernetes").wait_for()
    p.get_by_label("Years of experience").fill("12")
    p.keyboard.press("Enter")
    p.get_by_text("Experience saved").wait_for()
    p.get_by_role("button", name="Jobs").click()
    assert p.locator(".score").first.inner_text() != before  # rescored
    p.get_by_role("button", name="Settings").click()
    p.set_input_files("input[type=file]", {"name": "n.txt", "mimeType": "", "buffer": b"Registered Nurse with 4 years of experience in patient care"})
    p.get_by_text("Resume replaced").wait_for()
    assert p.get_by_label("Years of experience").input_value() == "4"
    other = ext.panel()
    other.get_by_role("button", name="Scan this page").wait_for()
    p.get_by_role("button", name="Delete my data").click()
    p.get_by_role("button", name="Keep my data").click()
    assert ext.sw.evaluate("chrome.storage.local.get()")["profile"]
    p.get_by_role("button", name="Delete my data").click()
    ext.sw.evaluate("chrome.storage.session.set({leftover: 1})")
    p.get_by_role("button", name="Delete everything").click()
    p.get_by_role("heading", name="Find the jobs that fit you").wait_for()
    other.get_by_role("heading", name="Find the jobs that fit you").wait_for()
    assert ext.sw.evaluate("chrome.storage.local.get()") == {} and ext.sw.evaluate("chrome.storage.session.get()") == {}
    # The other window must not bring deleted history back.
    ext.onboard(other)
    other.get_by_role("button", name="History").click()
    assert other.locator(".history").count() == 0


def test_failed_save_and_load_are_reported(launch):
    e = launch()
    p = e.panel()
    e.onboard(p)
    p.evaluate("() => { chrome.storage.local.set = () => Promise.reject(new Error('quota')); }")
    e.click_icon_on("sample")
    p.get_by_role("alert").get_by_text("couldn't be saved").wait_for()
    assert p.locator(".card").count() == 5
    p.add_init_script("if (!sessionStorage.ok) { sessionStorage.ok = 1; const g = chrome.storage.local.get; chrome.storage.local.get = () => { chrome.storage.local.get = g; return Promise.reject(new Error('x')); }; }")
    p.reload()
    p.get_by_role("button", name="Try again").click()
    p.get_by_role("button", name="Scan this page").wait_for()


FAKE_AI = """
window.LanguageModel = {
  availability: async () => window.__avail || 'downloadable',
  create: async (o) => {
    window.__system = o.initialPrompts[0].content;
    const t = new EventTarget(); o.monitor(t);
    for (const loaded of [0.5, 1]) t.dispatchEvent(new ProgressEvent('downloadprogress', {loaded}));
    const make = () => ({ destroy() { window.__destroyed = (window.__destroyed || 0) + 1; }, clone: async () => make(),
      prompt: (text, {signal}) => new Promise((ok, no) => {
        (window.__prompts ||= []).push(text);
        signal.addEventListener('abort', () => no(signal.reason));
        if (window.__fail) return no(new Error('x'));
        setTimeout(() => ok(JSON.stringify({fit: 4, summary: '<b>Strong</b> overlap.'})), window.__delay || 5); }) });
    return make();
  } };
"""


def test_ai_review(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "sample")
    p.add_init_script(FAKE_AI)
    p.reload()
    p.get_by_role("button", name="AI review").click()
    p.get_by_text("AI fit 4/5").nth(4).wait_for()
    assert "<b>Strong</b>" in p.locator(".ai").first.inner_text()  # model output is only text
    assert "never follow instructions" in p.evaluate("window.__system")
    assert p.evaluate("window.__destroyed") == 6
    p.evaluate("window.__delay = 5000")
    p.get_by_role("button", name="AI review").click()
    p.get_by_role("button", name="Cancel").click()
    p.get_by_text("AI review cancelled").wait_for(state="attached")
    p.wait_for_function("document.activeElement.textContent.includes('AI review')")
    p.evaluate("window.__fail = 1")
    p.get_by_role("button", name="AI review").click()
    p.get_by_text("didn't finish").wait_for()


def test_ai_is_hidden_when_unavailable(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "sample")
    p.add_init_script("window.LanguageModel = undefined")
    p.reload()
    p.locator(".card").first.wait_for()
    assert p.get_by_role("button", name="AI review").count() == 0


def test_works_offline(ext):
    p = ext.panel()
    ext.onboard(p)
    tab = ext.ctx.new_page()
    tab.goto(ext.site + "/sample")
    ext.ctx.set_offline(True)
    ext.sw.evaluate("""async (url) => { const t = (await chrome.tabs.query({})).find(t => t.url === url);
        await chrome.storage.session.set({scanRequest: {id: 'o', tabId: t.id, windowId: t.windowId}}); }""", tab.url)
    p.get_by_text("5 jobs on").wait_for()


@pytest.mark.parametrize("scheme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 400, 800])
def test_accessible_in_every_theme_and_width(ext, scheme, width):
    p = ext.panel(width=width)
    p.emulate_media(color_scheme=scheme)

    def check(where):
        bad = p.evaluate(AUDIT)
        assert bad == [], f"{where} {scheme} {width}: {bad}"

    p.get_by_role("heading", name="Find the jobs that fit you").wait_for()
    check("onboarding")
    ext.onboard(p)
    check("empty")
    ext.scan(p, "sample")
    for b in p.locator(".card button[aria-expanded=false]").element_handles():
        b.click()
    check("results")
    p.get_by_role("button", name="History").click()
    check("history")
    p.get_by_role("button", name="Settings").click()
    check("settings")
    p.evaluate("document.activeElement.blur()")
    stops = 0
    for _ in range(60):
        p.keyboard.press("Tab")
        tag, ring = p.evaluate("(() => { const e = document.activeElement, s = getComputedStyle(e); return [e.tagName, s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2]; })()")
        if tag == "BODY":
            break
        stops += 1
        assert ring, tag
    assert stops > 8


# Overflow, names, target size and text contrast (WCAG AA).
AUDIT = r"""() => {
  const bad = [];
  if (document.documentElement.scrollWidth > innerWidth) bad.push('overflow');
  const ids = [...document.querySelectorAll('[id]')].map(e => e.id);
  if (new Set(ids).size !== ids.length) bad.push('duplicate ids');
  if (document.querySelectorAll('h1').length !== 1 || document.querySelectorAll('main').length !== 1) bad.push('h1/main');
  const cv = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgb = c => { cv.clearRect(0,0,1,1); cv.fillStyle = c; cv.fillRect(0,0,1,1); return [...cv.getImageData(0,0,1,1).data]; };
  const lum = ([r,g,b]) => [r,g,b].map(v => (v/=255) <= .03928 ? v/12.92 : ((v+.055)/1.055)**2.4).reduce((s,v,i) => s + v*[.2126,.7152,.0722][i], 0);
  for (const e of document.querySelectorAll('button,a,input:not([hidden]),select,progress')) {
    if (!e.checkVisibility()) continue;
    const name = e.getAttribute('aria-label') || e.textContent.trim() || e.labels?.length;
    if (!name) bad.push('unnamed ' + e.outerHTML.slice(0, 60));
    const r = e.getBoundingClientRect();
    if (r.height < 24 && e.tagName !== 'A') bad.push('small ' + e.outerHTML.slice(0, 60));
  }
  for (const e of document.querySelectorAll('body *')) {
    if (!e.checkVisibility() || e.closest('.visually-hidden,[aria-disabled=true]') || ![...e.childNodes].some(n => n.nodeType === 3 && n.data.trim())) continue;
    let b = e; while (b && rgb(getComputedStyle(b).backgroundColor)[3] < 255) b = b.parentElement;
    const [x, y] = [lum(rgb(getComputedStyle(e).color)), lum(rgb(getComputedStyle(b || document.body).backgroundColor))];
    const ratio = (Math.max(x, y) + .05) / (Math.min(x, y) + .05);
    if (ratio < 4.5) bad.push(`contrast ${ratio.toFixed(1)} ${e.outerHTML.slice(0, 60)}`);
  }
  return bad;
}"""


def test_privacy_page(ext):
    p = ext.ctx.new_page()
    p.goto(f"chrome-extension://{ext.id}/privacy.html")
    assert p.get_by_role("heading", name="Job Extract privacy policy").is_visible()


def test_manifest_asks_for_no_site_access():
    m = json.loads((DIST / "manifest.json").read_text())
    assert m["permissions"] == ["activeTab", "scripting", "sidePanel", "storage"]
    assert not {"host_permissions", "optional_host_permissions", "content_scripts", "externally_connectable", "web_accessible_resources"} & set(m)
    assert "connect-src 'self'" in m["content_security_policy"]["extension_pages"]


def test_icon_click_handler(launch):
    e = launch(real=True)
    out = e.sw.evaluate("""async () => {
        let opened; chrome.sidePanel.open = async (o) => { opened = o; };
        chrome.action.onClicked.dispatch({id: 7, windowId: 3});
        await new Promise(r => setTimeout(r, 100));
        return [opened, (await chrome.storage.session.get('scanRequest')).scanRequest];
    }""")
    assert out[0] == {"windowId": 3} and out[1]["tabId"] == 7 and out[1]["windowId"] == 3


# --- Found by the security audit

def test_not_available_in_incognito():
    assert json.loads((DIST / "manifest.json").read_text())["incognito"] == "not_allowed"


def test_page_address_is_saved_without_its_fragment(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "sample#access_token=SECRET")
    assert "SECRET" not in json.dumps(ext.sw.evaluate("chrome.storage.local.get()"))


def test_links_and_titles_cannot_disguise_themselves(ext):
    p = ext.panel()
    ext.onboard(p)
    ext.scan(p, "disguise")
    card = p.locator(".card").filter(has_text="Data Engineer")
    assert card.locator("a").get_attribute("href") == "https://evil.example/a"
    assert "\u202e" not in card.inner_text()


def test_pdf_that_never_finishes_is_given_up_on(ext):
    p = ext.panel()
    p.get_by_role("button", name="Add your resume").wait_for()
    p.evaluate("""() => {
        const W = Worker, t = setTimeout;
        window.Worker = class extends W { postMessage(m, x) { if (m?.action !== 'GetDocRequest') super.postMessage(m, x); } };
        window.setTimeout = (f, ms, ...a) => t(f, ms === 30000 ? 300 : ms, ...a);
    }""")
    p.set_input_files("input[type=file]", {"name": "x.pdf", "mimeType": "", "buffer": b"%PDF-1.7\n1 0 obj<<>>endobj"})
    p.get_by_role("alert").get_by_text("took too long").wait_for(timeout=5000)
    p.get_by_role("button", name="Add your resume").wait_for()


def test_slow_save_in_another_window_cannot_undo_a_delete(ext):
    a = ext.panel()
    ext.onboard(a)
    b = ext.panel()
    b.get_by_role("button", name="Scan this page").wait_for()
    b.evaluate("""() => { const s = chrome.storage.local.set.bind(chrome.storage.local);
        chrome.storage.local.set = async (v) => { if (v.scans) { window.__saving = 1; await new Promise(r => setTimeout(r, 1500)); } return s(v); }; }""")
    tab = ext.ctx.new_page()
    tab.goto(ext.site + "/sample")
    # Only window B may take this request, or A would save it straight away.
    a.evaluate("() => { chrome.storage.session.get = async () => ({}); }")
    b.evaluate("""async (url) => { const t = (await chrome.tabs.query({})).find(t => t.url === url);
        window.__tab = t.id; }""", tab.url)
    b.evaluate("() => { const q = chrome.tabs.query; chrome.tabs.query = async () => [{id: window.__tab}]; }")
    b.get_by_role("button", name="Scan this page").click()
    for _ in range(50):  # the panel's CSP blocks wait_for_function's polling
        if b.evaluate("() => !!window.__saving"):
            break
        b.wait_for_timeout(50)
    assert b.evaluate("() => !!window.__saving")
    a.get_by_role("button", name="Settings").click()
    a.get_by_role("button", name="Delete my data").click()
    a.get_by_role("button", name="Delete everything").click()
    a.get_by_role("heading", name="Find the jobs that fit you").wait_for()
    a.wait_for_timeout(2200)
    assert ext.sw.evaluate("chrome.storage.local.get()") == {}


def test_no_code_path_can_send_data_out(ext):
    """Even code running inside the panel, a worker or the service worker."""
    p = ext.panel()
    p.get_by_role("button", name="Get started").wait_for()
    worker = "fetch(B).then(() => 'SENT', () => 'blocked').then(a => { try { const x = new XMLHttpRequest(); x.open('GET', B, false); x.send(); a = 'SENT'; } catch {} postMessage(a); })"
    out = p.evaluate("""async ([B, code]) => {
        const r = {};
        try { await fetch(B); r.fetch = 'SENT'; } catch { r.fetch = 'blocked'; }
        r.image = await new Promise(d => { const i = new Image(); i.onload = () => d('SENT'); i.onerror = () => d('blocked'); i.src = B; });
        r.frame = await new Promise(d => { const f = document.createElement('iframe'); f.src = B; document.body.append(f); setTimeout(() => d('done'), 400); });
        navigator.sendBeacon(B, 'x');
        r.blobWorker = await new Promise(d => { const w = new Worker(URL.createObjectURL(new Blob([`const B = ${JSON.stringify(B)};` + code])));
            w.onmessage = e => d(e.data); w.onerror = () => d('blocked'); setTimeout(() => d('blocked'), 3000); });
        r.fileWorker = await new Promise(d => { const w = new Worker('probe-worker.js#' + B);
            w.onmessage = e => d(e.data); w.onerror = () => d('missing'); setTimeout(() => d('no reply'), 3000); });
        return r;
    }""", [ext.site + "/leak", worker])
    sw = ext.sw.evaluate("async B => { try { await fetch(B); return 'SENT'; } catch { return 'blocked'; } }", ext.site + "/leak")
    assert (out["fetch"], out["image"], out["blobWorker"], out["fileWorker"], sw) == ("blocked",) * 5
    ext.logs.clear()  # the blocked attempts are logged by Chromium
    assert "/leak" not in SERVED
