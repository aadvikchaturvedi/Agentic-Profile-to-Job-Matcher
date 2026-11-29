import pytest


def test_security_headers(client):
    h = client.get("/api/new/health/live").headers
    assert h["x-content-type-options"] == "nosniff"
    assert h["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in h["content-security-policy"]


@pytest.mark.parametrize("origin,ok", [
    ("http://localhost:3000", True),
    ("https://evil.example", False),
    ("chrome-extension://abc", False),
    ("", False),
])
def test_cors(client, origin, ok):
    res = client.options("/api/new/runs", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "X-Client-Id",
    })
    assert res.headers.get("access-control-allow-origin") == (origin if ok else None)
    assert "access-control-allow-credentials" not in res.headers


@pytest.mark.parametrize("max_pages", [0, 11])
def test_max_pages_is_bounded(client, alice, max_pages):
    res = client.post("/api/new/runs", headers=alice,
                      json={"url": "https://example.com", "max_pages": max_pages})
    assert res.status_code == 422
