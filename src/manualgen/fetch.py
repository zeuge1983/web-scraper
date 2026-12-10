"""Polite fetching: robots.txt, per-host delay, disk cache, access-wall detection.

Never bypasses authentication, paywalls, CAPTCHAs or anti-bot protection: such
pages are recorded as inaccessible and skipped.
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

import httpx
from protego import Protego

from .config import ProjectConfig

BLOCK_MARKERS = (
    "captcha",
    "cf-challenge",
    "challenge-platform",
    "are you a robot",
    "verify you are human",
    "access denied",
    "enable javascript and cookies to continue",
)
LOGIN_MARKERS = ("type=\"password\"", "type='password'")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def canonical(url: str) -> str:
    p = urlparse(url)
    return urlunparse((p.scheme.lower(), p.netloc.lower(), p.path or "/", "", p.query, ""))


class FetchResult:
    def __init__(self, url, final_url=None, status=None, content=b"", content_type="", reason="", js=False):
        self.url = url
        self.final_url = final_url or url
        self.status = status
        self.content = content
        self.content_type = content_type
        self.reason = reason
        self.js_rendered = js

    @property
    def ok(self) -> bool:
        return not self.reason and self.status is not None and 200 <= self.status < 300


class Fetcher:
    def __init__(self, config: ProjectConfig, cache_dir: Path):
        self.cfg = config
        self.cache_dir = cache_dir
        cache_dir.mkdir(parents=True, exist_ok=True)
        self.client = httpx.Client(
            headers={"User-Agent": config.user_agent, "Accept-Language": "en;q=1.0, *;q=0.5"},
            follow_redirects=True,
            timeout=httpx.Timeout(30.0),
        )
        self._robots: dict[str, Protego | None] = {}
        self._last_hit: dict[str, float] = {}
        self._browser = None
        self._pw = None

    # ------------------------------------------------------------- robots
    def robots_allows(self, url: str) -> tuple[bool, str]:
        p = urlparse(url)
        origin = f"{p.scheme}://{p.netloc}"
        if origin not in self._robots:
            try:
                self._wait(p.netloc)
                r = self.client.get(origin + "/robots.txt")
                if r.status_code in (401, 403):
                    # RFC 9309: unreachable due to access restriction -> treat as full disallow
                    self._robots[origin] = Protego.parse("User-agent: *\nDisallow: /")
                elif r.status_code >= 400:
                    self._robots[origin] = None  # no robots.txt: everything allowed
                else:
                    self._robots[origin] = Protego.parse(r.text)
            except httpx.HTTPError:
                self._robots[origin] = None
        rp = self._robots[origin]
        if rp is None:
            return True, ""
        if not rp.can_fetch(url, self.cfg.user_agent):
            return False, "disallowed by robots.txt"
        return True, ""

    def crawl_delay(self, netloc: str) -> float:
        rp = self._robots.get(f"https://{netloc}") or self._robots.get(f"http://{netloc}")
        d = rp.crawl_delay(self.cfg.user_agent) if rp else None
        return max(self.cfg.request_delay, float(d or 0))

    def _wait(self, netloc: str) -> None:
        last = self._last_hit.get(netloc)
        if last is not None:
            gap = self.crawl_delay(netloc) - (time.monotonic() - last)
            if gap > 0:
                time.sleep(gap)
        self._last_hit[netloc] = time.monotonic()

    # -------------------------------------------------------------- cache
    def cache_path(self, url: str, suffix: str) -> Path:
        return self.cache_dir / (hashlib.sha1(canonical(url).encode()).hexdigest()[:16] + suffix)

    # -------------------------------------------------------------- fetch
    def fetch(self, url: str, *, binary_ok: bool = True) -> FetchResult:
        allowed, why = self.robots_allows(url)
        if not allowed:
            return FetchResult(url, reason=why)
        netloc = urlparse(url).netloc
        self._wait(netloc)
        try:
            r = self.client.get(url)
        except httpx.HTTPError as e:
            return FetchResult(url, reason=f"network error: {type(e).__name__}: {e}")

        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        res = FetchResult(url, str(r.url), r.status_code, r.content, ctype)
        if r.status_code in (401, 407):
            res.reason = f"HTTP {r.status_code}: authentication required (not bypassed)"
        elif r.status_code == 402:
            res.reason = "HTTP 402: paywall (not bypassed)"
        elif r.status_code == 403:
            res.reason = "HTTP 403: access forbidden / anti-bot protection (not bypassed)"
        elif r.status_code == 429:
            res.reason = "HTTP 429: rate limited by the site (not retried aggressively)"
        elif r.status_code >= 400:
            res.reason = f"HTTP {r.status_code}"
        elif ctype in ("text/html", "application/xhtml+xml"):
            wall = detect_wall(r.text)
            if wall:
                res.reason = wall
        elif not binary_ok:
            res.reason = f"unsupported content type {ctype}"
        return res

    def render_js(self, url: str) -> FetchResult:
        """Render a public page with headless Chromium (robots.txt already checked)."""
        allowed, why = self.robots_allows(url)
        if not allowed:
            return FetchResult(url, reason=why)
        try:
            if self._browser is None:
                from playwright.sync_api import sync_playwright

                self._pw = sync_playwright().start()
                self._browser = self._pw.chromium.launch()
            self._wait(urlparse(url).netloc)
            page = self._browser.new_page(user_agent=self.cfg.user_agent)
            resp = page.goto(url, wait_until="networkidle", timeout=45000)
            html = page.content()
            status = resp.status if resp else None
            final = page.url
            page.close()
        except Exception as e:  # noqa: BLE001 - playwright raises many types
            return FetchResult(url, reason=f"JS render failed: {type(e).__name__}: {e}"[:300])
        res = FetchResult(url, final, status, html.encode(), "text/html", js=True)
        if status and status >= 400:
            res.reason = f"HTTP {status} (rendered)"
        elif wall := detect_wall(html):
            res.reason = wall
        return res

    def close(self) -> None:
        self.client.close()
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()


def detect_wall(html: str) -> str:
    low = html[:200_000].lower()
    body_len = len(low)
    if any(m in low for m in BLOCK_MARKERS) and body_len < 60_000:
        return "anti-bot / CAPTCHA page detected (not bypassed)"
    if any(m in low for m in LOGIN_MARKERS) and ("sign in" in low or "log in" in low) and body_len < 40_000:
        return "login wall detected (not bypassed)"
    return ""


def record_time() -> str:
    return now_iso()
