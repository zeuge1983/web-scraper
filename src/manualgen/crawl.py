"""Crawl seed URLs and (optionally) discover relevant linked pages within scope."""

from __future__ import annotations

import heapq
import json
import re
from urllib.parse import urljoin, urlparse

import trafilatura
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from .config import Project
from .fetch import Fetcher, canonical, now_iso
from .models import FetchRecord

POSITIVE = {
    "manual": 5, "user-guide": 5, "userguide": 5, "guide": 3, "support": 4, "faq": 4,
    "documentation": 4, "docs": 3, "help": 2, "spec": 4, "specification": 4, "tech-specs": 4,
    "download": 2, "quick-start": 4, "quickstart": 4, "getting-started": 4, "setup": 3,
    "tutorial": 3, "troubleshoot": 4, "knowledge": 3, "kb": 2, "article": 1, "firmware": 2,
    "owner": 3, "instructions": 4, "how-to": 3, "howto": 3, "connect": 2, "features": 2,
}
NEGATIVE = (
    "cart", "checkout", "login", "signin", "sign-in", "register", "account", "wishlist",
    "privacy", "cookie", "terms", "legal", "imprint", "impressum", "careers", "jobs", "press",
    "news", "facebook.", "twitter.", "x.com", "instagram.", "youtube.", "tiktok.", "linkedin.",
    "pinterest.", "mailto:", "javascript:", "tel:", "/shop", "/store", "/buy", "dealer",
    "newsletter", "subscribe", "/blog/tag", "/search",
)
SKIP_EXT = re.compile(r"\.(zip|exe|dmg|pkg|msi|mp3|wav|mp4|mov|avi|iso|bin|syx|jpg|jpeg|png|gif|svg|webp)$", re.I)


def score_link(url: str, anchor: str, model_terms: list[str]) -> int:
    hay = (url + " " + anchor).lower()
    if any(n in hay for n in NEGATIVE):
        return -100
    s = sum(w for k, w in POSITIVE.items() if k in hay)
    s += sum(6 for t in model_terms if t and t in hay)
    if url.lower().endswith(".pdf"):
        s += 3
    return s


def extract_links(html: str, base: str) -> list[tuple[str, str]]:
    tree = HTMLParser(html)
    for sel in ("nav", "header", "footer"):
        for n in tree.css(sel):
            n.decompose()
    out = []
    for a in tree.css("a[href]"):
        href = a.attributes.get("href") or ""
        if not href or href.startswith("#"):
            continue
        out.append((urljoin(base, href).split("#")[0], a.text(strip=True)[:120]))
    return out


def crawl(project: Project, log=print) -> list[FetchRecord]:
    cfg = project.config
    fetcher = Fetcher(cfg, project.cache_dir)
    model_terms = [t.lower() for t in {cfg.device.model, cfg.device.model.replace(" ", "-"),
                                       cfg.device.model.replace(" ", "")} if len(t) >= 2]
    records: list[FetchRecord] = []
    seen: set[str] = set()
    # priority queue: (-score, order, url, depth, via, found_on)
    queue: list = []
    order = 0
    for u in cfg.urls:
        heapq.heappush(queue, (-1000, order, u, 0, "seed", None))
        order += 1

    discovered_count = 0
    max_pages = cfg.discovery.max_pages
    try:
        while queue:
            _, _, url, depth, via, found_on = heapq.heappop(queue)
            key = canonical(url)
            if key in seen:
                continue
            seen.add(key)
            if via == "discovered":
                if discovered_count >= max_pages:
                    continue
                discovered_count += 1
            rec = FetchRecord(url=url, via=via, depth=depth, found_on=found_on, fetched_at=now_iso())
            res = fetcher.fetch(url)
            html = None
            if res.ok and res.content_type in ("text/html", "application/xhtml+xml"):
                html = res.content.decode(errors="replace")
                need_js = cfg.js_render == "always" or (
                    cfg.js_render == "auto" and len(trafilatura.extract(html) or "") < 300
                )
                if need_js:
                    log(f"  rendering with JS: {url}")
                    js = fetcher.render_js(url)
                    if js.ok:
                        res, html = js, js.content.decode(errors="replace")
            rec.final_url, rec.status, rec.content_type = res.final_url, res.status, res.content_type
            rec.js_rendered = res.js_rendered
            if res.ok:
                suffix = ".pdf" if res.content_type == "application/pdf" or url.lower().endswith(".pdf") else ".html"
                path = fetcher.cache_path(url, suffix)
                path.write_bytes(res.content)
                rec.cache_path = str(path.relative_to(project.dir))
                rec.ok = True
                log(f"✓ [{res.status}] {url}")
            else:
                rec.reason = res.reason
                log(f"✗ {url}: {res.reason}")
            records.append(rec)

            if html and cfg.discovery.enabled and depth < cfg.discovery.max_depth:
                for link, anchor in extract_links(html, res.final_url):
                    if urlparse(link).scheme not in ("http", "https") or SKIP_EXT.search(urlparse(link).path):
                        continue
                    if canonical(link) in seen or not cfg.in_scope(link):
                        continue
                    if link.lower().endswith(".pdf") and not cfg.discovery.follow_pdfs:
                        continue
                    s = score_link(link, anchor, model_terms)
                    if s >= 4:
                        heapq.heappush(queue, (-s, order, link, depth + 1, "discovered", url))
                        order += 1
    finally:
        fetcher.close()

    import shutil
    from pathlib import Path

    for lf in cfg.local_files:
        src = Path(lf.path).expanduser()
        rec = FetchRecord(url=lf.origin_url or src.resolve().as_uri(), via="seed", fetched_at=now_iso(),
                          official=lf.official)
        if src.is_file():
            dest = fetcher.cache_path(str(src.resolve()), src.suffix.lower() or ".html")
            shutil.copyfile(src, dest)
            rec.ok, rec.status = True, 200
            rec.cache_path = str(dest.relative_to(project.dir))
            rec.content_type = "application/pdf" if src.suffix.lower() == ".pdf" else "text/html"
            log(f"✓ [local] {src}")
        else:
            rec.reason = f"local file not found: {src}"
            log(f"✗ {src}: not found")
        records.append(rec)

    project.fetch_log.write_text(json.dumps([r.model_dump() for r in records], indent=2))
    return records
