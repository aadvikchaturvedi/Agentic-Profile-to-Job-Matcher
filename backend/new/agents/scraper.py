from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import TYPE_CHECKING, Optional
from urllib.parse import urlparse, urljoin
from loguru import logger
from new.agents.base import BaseAgent, LLMClient, EventCallback
from new.rate_limiter import DomainRateLimiter
from new.config import settings
from new.page_jobs import clean_page_jobs
from new.safe_proxy import is_safe_url, start_proxy

if TYPE_CHECKING:
    from playwright.async_api import Browser, BrowserContext, Page, Playwright


_EXTRACTOR = (Path(__file__).parent.parent / "page_extractor.js").read_text()


class ScraperAgent(BaseAgent):
    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        on_event: Optional[EventCallback] = None,
        rate_limiter: Optional[DomainRateLimiter] = None,
    ):
        super().__init__("scraper", llm_client, on_event)
        self.rate_limiter = rate_limiter or DomainRateLimiter(
            settings.rate_limit_per_domain
        )
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._context: Optional[BrowserContext] = None
        self._proxy: Optional[asyncio.Server] = None
        self._page_jobs: dict[str, list[dict]] = {}

    async def _ensure_browser(self) -> BrowserContext:
        if self._context is None:
            from playwright.async_api import async_playwright

            self._proxy, proxy_url = await start_proxy()
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=settings.playwright_headless,
                # "<-loopback>" stops Chromium skipping the proxy for localhost.
                proxy={"server": proxy_url, "bypass": "<-loopback>"},
                args=["--force-webrtc-ip-handling-policy=disable_non_proxied_udp"],
            )
            self._context = await self._browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Safari/537.36"
                ),
                service_workers="block",
            )
        return self._context

    async def _extract_links(self, html: str, base_url: str) -> list[str]:
        links = set()
        for m in re.finditer(r'href=["\'](.*?)["\']', html, re.IGNORECASE):
            href = m.group(1)
            full = urljoin(base_url, href)
            if full.startswith(("http://", "https://")):
                links.add(full)
        return list(links)

    async def _scrape_page(self, url: str) -> tuple[Optional[str], Optional[str]]:
        """Scrape a single page.

        Returns ``(content, final_url)`` on success. On any failure
        (Playwright timeout, network error, etc.) logs URL + error and
        returns ``(None, None)`` without raising so the agent pipeline
        can degrade gracefully.
        """
        if not await is_safe_url(url):
            logger.warning("[AGENT:ScraperAgent] refused non-public url")
            return None, None
        await self.rate_limiter.wait(url)
        context = await self._ensure_browser()
        page = await context.new_page()
        try:
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await asyncio.sleep(1)
            self._page_jobs[url] = await self._read_jobs(page)
            content = await page.content()
            return content, page.url
        except Exception as e:
            logger.error(
                "[AGENT:ScraperAgent] _scrape_page failed for url={}: {}: {}",
                url,
                type(e).__name__,
                e,
            )
            return None, None
        finally:
            await page.close()

    async def _read_jobs(self, page: Page) -> list[dict]:
        """Jobs as the rendered page shows them. The page controls this code's
        surroundings, so the result is untrusted and cleaned."""
        for wait in (0, 3):  # script-built lists can take a moment to appear
            await asyncio.sleep(wait)
            try:
                result = await asyncio.wait_for(page.evaluate(_EXTRACTOR), 15)
                jobs = clean_page_jobs(result)
            except Exception as e:
                logger.warning("[AGENT:ScraperAgent] page reader failed: {}", type(e).__name__)
                return []
            if jobs:
                return jobs
        return []

    async def _find_pagination_urls(self, html: str, base_url: str) -> list[str]:
        parsed = urlparse(base_url)
        page_urls = set()
        for m in re.finditer(
            r'href=["\']([^"\']*?)["\']', html, re.IGNORECASE
        ):
            href = m.group(1)
            full = urljoin(base_url, href)
            if (
                full.startswith((f"{parsed.scheme}://{parsed.netloc}",))
                and parsed.netloc
            ):
                full = full.split("#")[0]
                # Further pages of results only: following every /jobs link
                # wasted the page limit on sign-in and posting forms.
                if re.search(r"[?&](?:page|p|pg)=\d+|/page/\d+", full, re.I) and full != base_url:
                    page_urls.add(full)
        return sorted(page_urls, key=lambda u: (int((re.findall(r"\d+", u) or ["0"])[-1][:9]), u))

    async def run(self, context: dict) -> dict:
        run_id = context.get("run_id", "?")
        url = context.get("url", "")
        max_pages = context.get("max_pages", 3)
        logger.info("[AGENT:ScraperAgent] run() ENTERED for run_id={}", run_id)
        if not url:
            logger.warning("ScraperAgent: no URL provided")
            await self.emit("failed", "No URL provided")
            return {"pages": [], "error": "No URL provided"}

        await self.emit("started", f"Starting scraper for {url}")
        pages: list[dict] = []
        errors: list[str] = []

        try:
            content, final_url = await self._scrape_page(url)
            if content is None or final_url is None:
                error_msg = f"Failed to scrape {url}"
                logger.error("[AGENT:ScraperAgent] {}", error_msg)
                await self.emit("failed", error_msg[:100])
                return {"pages": pages, "error": error_msg}
            title_match = re.search(r"<title>(.*?)</title>", content, re.DOTALL | re.IGNORECASE)
            title = title_match.group(1).strip() if title_match else final_url
            pages.append({"url": final_url, "html": content, "page_num": 1, "title": title, "jobs": self._page_jobs.pop(url, [])})
            await self.emit(
                "progress",
                f"Scraped page 1: {title[:80]}",
            )

            if max_pages > 1:
                pagination_urls = await self._find_pagination_urls(content, url)
                seen = {final_url}
                # ``max_pages - 1`` caps the slice so pagination can never
                # loop infinitely even if ``_find_pagination_urls`` returns
                # many URLs or duplicates.
                for i, page_url in enumerate(pagination_urls[: max_pages - 1], start=2):
                    if page_url in seen:
                        continue
                    seen.add(page_url)
                    p_content, p_final = await self._scrape_page(page_url)
                    if p_content is None or p_final is None:
                        errors.append(f"Page {i}: scrape failed")
                        await self.emit(
                            "progress",
                            f"Failed page {i}: scrape failed",
                        )
                        continue
                    p_title_match = re.search(
                        r"<title>(.*?)</title>", p_content, re.DOTALL | re.IGNORECASE
                    )
                    p_title = p_title_match.group(1).strip() if p_title_match else p_final
                    pages.append(
                        {
                            "url": p_final,
                            "html": p_content,
                            "page_num": i,
                            "title": p_title,
                            "jobs": self._page_jobs.pop(page_url, []),
                        }
                    )
                    await self.emit(
                        "progress",
                        f"Scraped page {i}: {p_title[:80]}",
                    )

            await self.emit(
                "completed",
                f"Scraped {len(pages)} page(s), {len(errors)} error(s)",
            )
            return {"pages": pages, "errors": errors, "domain": urlparse(url).hostname or url}

        except Exception as e:
            logger.exception(
                "[AGENT:ScraperAgent] unexpected error in run() for url={}: {}",
                url,
                e,
            )
            await self.emit("failed", f"Scraper error: {str(e)[:100]}")
            return {"pages": pages, "error": str(e)}

    async def cleanup(self):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        if self._proxy:
            self._proxy.close()
