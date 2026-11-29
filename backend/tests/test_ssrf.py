import http.server
import threading

import pytest

from new import safe_proxy
from new.agents.scraper import ScraperAgent


@pytest.mark.parametrize("url", [
    "file:///etc/passwd", "ftp://example.com", "javascript:alert(1)", "http://",
    "http://localhost:8000", "http://127.0.0.1", "http://2130706433", "http://0.0.0.0",
    "http://169.254.169.254/latest/meta-data", "http://10.0.0.1", "http://192.168.1.1",
    "http://100.64.0.1", "http://[::1]", "http://[fdaa::3]", "http://[::ffff:127.0.0.1]",
    "http://[64:ff9b::7f00:1]", "http://user:pw@example.com", "http://example.com:99999",
])
def test_unsafe_urls_rejected(client, alice, url):
    assert client.post("/api/new/runs", headers=alice, json={"url": url}).status_code == 400


@pytest.mark.parametrize("ip,public", [
    ("1.1.1.1", True), ("2606:4700:4700::1111", True),
    ("127.0.0.1", False), ("224.0.0.1", False), ("::127.0.0.1", False),
    ("fec0::1", False), ("::ffff:0:7f00:1", False), ("64:ff9b::a9fe:a9fe", False),
    ("2001:0:1::", False), ("::ffff:1.1.1.1", True), ("2002:7f00:1::", False),
])
def test_is_public_ip(ip, public):
    assert safe_proxy.is_public_ip(ip) is public


async def test_mixed_dns_answers_are_refused(monkeypatch):
    import asyncio

    async def fake(*a, **k):
        return [(0, 0, 0, "", ("1.1.1.1", 80)), (0, 0, 0, "", ("127.0.0.1", 80))]

    monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", fake)
    assert await safe_proxy.resolve_public("rebind.example", 80) == []


async def test_browser_cannot_reach_loopback_by_redirect_or_subresource(monkeypatch):
    """Real Chromium: only the 'public' host may be fetched, however it asks."""
    hits: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(f"{self.headers['Host'].split(':')[0]}{self.path}")
            port = self.server.server_address[1]
            if self.path == "/redirect":
                self.send_response(302)
                self.send_header("Location", f"http://127.0.0.1:{port}/secret")
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(
                f'<img src="http://127.0.0.1:{port}/secret">'
                f'<img src="http://localhost:{port}/secret">hello'.encode())

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    real = safe_proxy.resolve_public

    async def fake(host, p):
        return ["127.0.0.1"] if host == "public.example" else await real(host, p)

    monkeypatch.setattr(safe_proxy, "resolve_public", fake)
    scraper = ScraperAgent()
    try:
        html, _ = await scraper._scrape_page(f"http://public.example:{port}/page")
        assert html and "hello" in html
        html, _ = await scraper._scrape_page(f"http://public.example:{port}/redirect")
        assert not html or "hello" not in html
    finally:
        await scraper.cleanup()
        server.shutdown()
    assert "public.example/page" in hits and "public.example/redirect" in hits
    assert all(h.startswith("public.example/") for h in hits), hits
