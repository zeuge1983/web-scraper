"""Render manual.json to a PDF with headless Chromium (Playwright) + PyMuPDF.

Two passes: the first render tells us on which page each heading lands, the
second fills those numbers into the table of contents. The title page is
rendered separately (no header/footer) and prepended. PDF bookmarks are added.
"""

from __future__ import annotations

import html
import json
from datetime import date
from pathlib import Path

import pymupdf
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import OUTPUT_DIR, Project
from .extract import load_blocks, load_sources
from .models import Manual

TEMPLATES = Path(__file__).parent / "templates"


def _toc(manual: Manual) -> list[dict]:
    toc = [{"id": "about", "label": "About this manual", "level": 1}]
    for ci, ch in enumerate(manual.chapters, 1):
        toc.append({"id": f"ch{ci}", "label": f"{ci}  {ch.title}", "level": 1})
        for si, sec in enumerate(ch.sections, 1):
            toc.append({"id": f"ch{ci}s{si}", "label": f"{ci}.{si}  {sec.title}", "level": 2})
    toc += [
        {"id": "conflicts", "label": "A  Conflicting information", "level": 1},
        {"id": "missing", "label": "B  Missing information", "level": 1},
        {"id": "inaccessible", "label": "C  Inaccessible sources", "level": 1},
    ]
    if manual.glossary:
        toc.append({"id": "glossary", "label": "D  Glossary", "level": 1})
    toc.append({"id": "references", "label": f"{'E' if manual.glossary else 'D'}  References", "level": 1})
    return toc


def _header(device_label: str) -> str:
    style = "font-family:Helvetica,Arial,sans-serif;font-size:8px;color:#64748b;width:100%;margin:0 20mm;"
    return (f'<div style="{style}display:flex;justify-content:space-between;border-bottom:0.5px solid #cbd5e1;'
            f'padding-bottom:2px"><span>{html.escape(device_label)}</span><span>User Manual</span></div>')


def _footer() -> str:
    style = "font-family:Helvetica,Arial,sans-serif;font-size:8px;color:#64748b;width:100%;margin:0 20mm;"
    return (f'<div style="{style}display:flex;justify-content:space-between">'
            '<span>Unofficial compilation from online sources</span>'
            '<span>Page <span class="pageNumber"></span> of <span class="totalPages"></span></span></div>')


def _page_of_anchors(pdf: bytes, ids: list[str]) -> dict[str, int]:
    """Find the page of each anchor via the TOC's internal links in the first render."""
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pages: dict[str, int] = {}
    links = []
    for page in doc:
        for ln in page.get_links():
            if ln.get("kind") in (pymupdf.LINK_GOTO, pymupdf.LINK_NAMED):
                links.append(ln)
        if len(links) >= len(ids):
            break
    # the TOC links come first, in TOC order
    for anchor, ln in zip(ids, links):
        target = ln.get("page")
        if target is None and ln.get("nameddest"):
            target = doc.resolve_names().get(ln["nameddest"], {}).get("page")
        if target is not None and target >= 0:
            pages[anchor] = target + 1
    return pages


def render(project: Project, out: Path | None = None, log=print) -> Path:
    from playwright.sync_api import sync_playwright

    manual = Manual.model_validate_json(project.manual_file.read_text())
    sources = load_sources(project)
    blocks = load_blocks(project)
    dev = project.config.device
    fetch_log = json.loads(project.fetch_log.read_text()) if project.fetch_log.exists() else []
    failed = [f for f in fetch_log if not f["ok"]]
    official_count = sum(s.official for s in sources)
    src_ids = {s.id for s in sources}

    def cite_sources(ids: list[str]) -> list[str]:
        out_ids: list[str] = []
        for i in ids:
            sid = blocks[i].source_id if i in blocks else i.split("-")[0]
            if sid in src_ids and sid not in out_ids:
                out_ids.append(sid)
        return sorted(out_ids)

    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(["j2", "html"]))
    css = (TEMPLATES / "manual.css").read_text()
    title = f"{dev.manufacturer} {dev.model} User Manual"
    toc = _toc(manual)
    ctx = dict(manual=manual, device=dev, sources=sources, failed=failed, official_count=official_count,
               generated=date.today().isoformat(), css=css, title=title, toc=toc, cite_sources=cite_sources,
               cover_image=manual.cover_image)

    build = project.dir / "build"
    build.mkdir(exist_ok=True)
    out = out or project.pdf_path
    out.parent.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()

        def pdf_of(html_text: str, name: str, header: bool) -> bytes:
            f = project.dir / f"build/{name}.html"
            # images are referenced relative to the project dir
            f.write_text(html_text.replace("<head>", f'<head><base href="{project.dir.as_uri()}/">', 1))
            page.goto(f.as_uri(), wait_until="load")
            opts = dict(format="A4", print_background=True, prefer_css_page_size=True)
            if header:
                opts |= dict(display_header_footer=True, header_template=_header(f"{dev.manufacturer} {dev.model}"),
                             footer_template=_footer())
            return page.pdf(**opts)

        title_pdf = pdf_of(env.get_template("title.html.j2").render(**ctx), "title", header=False)
        body_tpl = env.get_template("manual.html.j2")
        first = pdf_of(body_tpl.render(**ctx, pages={e["id"]: "00" for e in toc}), "body", header=True)
        pages = _page_of_anchors(first, [e["id"] for e in toc])
        missing = [e["label"] for e in toc if e["id"] not in pages]
        if missing:
            log(f"warning: no page number found for {len(missing)} TOC entries")
        body = pdf_of(body_tpl.render(**ctx, pages=pages), "body", header=True)
        browser.close()

    doc = pymupdf.open(stream=title_pdf, filetype="pdf")
    doc.insert_pdf(pymupdf.open(stream=body, filetype="pdf"))
    offset = len(pymupdf.open(stream=title_pdf, filetype="pdf"))
    doc.set_toc([[e["level"], e["label"].replace("  ", " "), pages[e["id"]] + offset]
                 for e in toc if e["id"] in pages])
    doc.set_metadata({"title": title, "subject": f"User manual for {dev.name}",
                      "creator": "manualgen", "producer": "manualgen (Chromium + PyMuPDF)"})
    doc.save(out, garbage=3, deflate=True)
    log(f"PDF written: {out} ({len(doc)} pages)")
    return out


__all__ = ["render", "OUTPUT_DIR"]
