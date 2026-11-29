from urllib.parse import urlsplit


def _text(value: object, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _http_url(value: object) -> str:
    url = _text(value, 2000)
    try:
        return url if urlsplit(url).scheme in ("http", "https") else ""
    except ValueError:
        return ""


def clean_page_jobs(result: object) -> list[dict]:
    """Keep only known fields of known types and sizes from the page reader."""
    jobs = result.get("jobs") if isinstance(result, dict) else None
    if not isinstance(jobs, list):
        return []
    cleaned = []
    for j in jobs[:100]:
        if not isinstance(j, dict) or not _text(j.get("title"), 200):
            continue
        cleaned.append({
            "title": _text(j.get("title"), 200),
            "company": _text(j.get("company"), 200),
            "location_raw": _text(j.get("location"), 200),
            "salary_text": _text(j.get("salary"), 200),
            "text_snippet": _text(j.get("text"), 6000),
            "link": _http_url(j.get("url")),
        })
    return cleaned
