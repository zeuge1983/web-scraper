"""Turn cached pages/PDFs into source-tagged content blocks."""

from __future__ import annotations

import hashlib
import io
import json
import re
import statistics
import xml.etree.ElementTree as ET

import trafilatura
from selectolax.lexbor import LexborHTMLParser as HTMLParser
from PIL import Image
from rapidfuzz import fuzz

from .config import Project
from .fetch import Fetcher
from .models import Block, FetchRecord, Source

MIN_IMG_SIDE = 120
MAX_IMG_SIDE = 1600


class Extractor:
    def __init__(self, project: Project, log=print):
        self.p = project
        self.log = log
        self.fetcher = Fetcher(project.config, project.cache_dir / "images")
        self.p.images_dir.mkdir(parents=True, exist_ok=True)
        self.image_failures: list[dict] = []

    # --------------------------------------------------------------- run
    def run(self) -> tuple[list[Source], list[Block]]:
        records = [FetchRecord(**r) for r in json.loads(self.p.fetch_log.read_text())]
        sources: list[Source] = []
        blocks: list[Block] = []
        n = 0
        try:
            for rec in records:
                if not rec.ok or not rec.cache_path:
                    continue
                n += 1
                sid = f"S{n:02d}"
                path = self.p.dir / rec.cache_path
                url = rec.final_url or rec.url
                src = Source(id=sid, url=url, official=rec.official if rec.official is not None else self.p.config.is_official(url), fetched_at=rec.fetched_at)
                if path.suffix == ".pdf":
                    src.kind = "pdf"
                    title, bl = self.from_pdf(path.read_bytes(), sid)
                else:
                    title, bl = self.from_html(path.read_text(errors="replace"), url, sid)
                src.title = title or url
                src.block_count = len(bl)
                sources.append(src)
                blocks.extend(bl)
                self.log(f"{sid} {len(bl):4d} blocks  {'OFFICIAL ' if src.official else 'third-party'}  {url}")
        finally:
            self.fetcher.close()
        mark_duplicates(blocks, {s.id: s for s in sources})
        self.save(sources, blocks)
        return sources, blocks

    # -------------------------------------------------------------- html
    def from_html(self, html: str, url: str, sid: str) -> tuple[str, list[Block]]:
        xml = trafilatura.extract(
            html, url=url, output_format="xml", include_tables=True, include_images=True,
            include_links=False, favor_recall=True, with_metadata=True,
        )
        if not xml:
            return "", []
        root = ET.fromstring(xml)
        title = root.get("title", "")
        main = root.find("main")
        out: list[Block] = []
        section = ""

        def add(**kw):
            out.append(Block(id=f"{sid}-b{len(out) + 1:04d}", source_id=sid, section=section, **kw))

        parents = {c: par for par in main.iter() for c in par} if main is not None else {}

        def top_level(el) -> bool:
            par = parents.get(el)
            return par is None or par.tag not in ("item", "cell", "list")

        for el in main.iter() if main is not None else []:
            tag = el.tag
            if tag == "head":
                text = _text(el)
                if text:
                    lvl = int((el.get("rend") or "h2")[-1]) if (el.get("rend") or "").startswith("h") else 2
                    section = text
                    add(kind="heading", text=text, level=lvl)
            elif tag == "p" and top_level(el):
                text = _text(el)
                if len(text) > 1:
                    add(kind="paragraph", text=text)
            elif tag == "list" and top_level(el):
                items = [_text(i) for i in el.findall("item") if _text(i)]
                if items:
                    add(kind="list", items=items, text="\n".join(items))
            elif tag == "table":
                rows = [[_text(c) for c in r.findall("cell")] for r in el.findall("row")]
                rows = [r for r in rows if any(r)]
                if rows:
                    add(kind="table", rows=rows, text="\n".join(" | ".join(r) for r in rows))
            elif tag == "graphic":
                src = el.get("src")
                if src:
                    img = self.save_image(src, referer=url)
                    if img:
                        add(kind="image", image=img, caption=el.get("alt") or el.get("title") or "")
        section = ""
        for kw in recall_blocks(html, out):
            section = kw.pop("section")
            add(**kw)
        return title, out

    # --------------------------------------------------------------- pdf
    def from_pdf(self, data: bytes, sid: str) -> tuple[str, list[Block]]:
        import pymupdf

        out: list[Block] = []
        doc = pymupdf.open(stream=data, filetype="pdf")
        title = (doc.metadata or {}).get("title", "")
        sizes = []
        for page in doc:
            for b in page.get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    for sp in line["spans"]:
                        if sp["text"].strip():
                            sizes.append(round(sp["size"], 1))
        body = statistics.median(sizes) if sizes else 10
        section = ""
        for pno, page in enumerate(doc, start=1):
            table_rects = []
            try:
                for t in page.find_tables().tables:
                    rows = [[(c or "").strip() for c in r] for r in t.extract()]
                    rows = [r for r in rows if any(r)]
                    if len(rows) >= 2:
                        table_rects.append(pymupdf.Rect(t.bbox))
                        out.append(Block(id=f"{sid}-b{len(out) + 1:04d}", source_id=sid, kind="table",
                                         rows=rows, text="\n".join(" | ".join(r) for r in rows),
                                         page=pno, section=section))
            except Exception:  # noqa: BLE001 - table detection is best effort
                pass
            for b in page.get_text("dict")["blocks"]:
                if b.get("type") != 0:
                    continue
                if any(pymupdf.Rect(b["bbox"]).intersects(r) for r in table_rects):
                    continue
                spans = [sp for line in b["lines"] for sp in line["spans"] if sp["text"].strip()]
                if not spans:
                    continue
                text = " ".join(" ".join(sp["text"] for sp in line["spans"]).strip() for line in b["lines"]).strip()
                text = " ".join(text.split())
                if not text or text.isdigit():
                    continue
                size = max(sp["size"] for sp in spans)
                bold = all("bold" in sp["font"].lower() for sp in spans)
                if (size >= body * 1.25 or (bold and size >= body)) and len(text) < 120:
                    section = text
                    lvl = 1 if size >= body * 1.7 else 2
                    out.append(Block(id=f"{sid}-b{len(out) + 1:04d}", source_id=sid, kind="heading",
                                     text=text, level=lvl, page=pno, section=section))
                else:
                    out.append(Block(id=f"{sid}-b{len(out) + 1:04d}", source_id=sid, kind="paragraph",
                                     text=text, page=pno, section=section))
            for info in page.get_images(full=True):
                try:
                    pix = pymupdf.Pixmap(doc, info[0])
                    if pix.n - pix.alpha >= 4:
                        pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
                    rel = self._store_image(pix.tobytes("png"))
                except Exception:  # noqa: BLE001
                    continue
                if rel:
                    out.append(Block(id=f"{sid}-b{len(out) + 1:04d}", source_id=sid, kind="image",
                                     image=rel, caption=f"Figure from PDF page {pno}", page=pno, section=section))
        return title, out

    # ------------------------------------------------------------ images
    def save_image(self, url: str, referer: str) -> str | None:
        if url.startswith("data:"):
            return None
        res = self.fetcher.fetch(url)
        if not res.ok or not (res.content_type.startswith("image/") or res.content):
            self.image_failures.append({"url": url, "page": referer, "reason": res.reason or res.content_type})
            return None
        return self._store_image(res.content)

    def _store_image(self, data: bytes) -> str | None:
        try:
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception:  # noqa: BLE001 - svg/unsupported formats
            return None
        if min(im.size) < MIN_IMG_SIDE:
            return None
        if max(im.size) > MAX_IMG_SIDE:
            im.thumbnail((MAX_IMG_SIDE, MAX_IMG_SIDE))
        has_alpha = im.mode in ("RGBA", "LA", "P")
        im = im.convert("RGBA" if has_alpha else "RGB")
        buf = io.BytesIO()
        fmt, ext = ("PNG", ".png") if has_alpha else ("JPEG", ".jpg")
        im.save(buf, fmt, **({"quality": 88} if fmt == "JPEG" else {}))
        name = hashlib.sha1(buf.getvalue()).hexdigest()[:16] + ext
        path = self.p.images_dir / name
        if not path.exists():
            path.write_bytes(buf.getvalue())
        return f"images/{name}"

    # -------------------------------------------------------------- save
    def save(self, sources: list[Source], blocks: list[Block]) -> None:
        self.p.sources_file.write_text(json.dumps(
            {"sources": [s.model_dump() for s in sources], "image_failures": self.image_failures}, indent=2))
        with self.p.blocks_file.open("w") as f:
            for b in blocks:
                f.write(b.model_dump_json(exclude_defaults=True) + "\n")
        write_digest(self.p, sources, blocks)


RECALL_MIN_CHARS = 40
ICON_NOTE_PREFIX = "[Icon images without alt text"
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", t.lower())


def recall_blocks(html: str, extracted: list[Block]) -> list[dict]:
    """Second pass over the raw HTML for what trafilatura silently drops.

    * text paragraphs/list items it discarded (e.g. link-dense sections), and
    * runs of alt-less icon images directly before a text block (e.g. switch-position
      graphics), recorded as a textual note naming the image files in order.
    Each result is a Block kwargs dict with an extra ``section`` key.
    """
    have = _norm(" ".join(b.text for b in extracted if b.text))
    tree = HTMLParser(html)
    body = tree.body
    if body is None:
        return []
    for bad in body.css("script, style, nav, header, footer, noscript"):
        bad.decompose()
    res: list[dict] = []
    section = ""
    for node in body.traverse():
        tag = node.tag
        if tag in _HEADINGS:
            section = " ".join(node.text(separator=" ").split()) or section
            continue
        if tag not in ("p", "li"):
            continue
        text = " ".join(node.text(separator=" ").split())
        if len(text) < RECALL_MIN_CHARS:
            continue
        icons = _icon_run_before(node)
        if icons:
            res.append({"kind": "paragraph", "section": section, "text":
                        f"{ICON_NOTE_PREFIX}, in page order, shown before the entry beginning \"{text[:60]}\": "
                        + ", ".join(icons) + "]"})
        if _norm(text) and _norm(text) not in have:
            res.append({"kind": "paragraph", "section": section, "text": f"[recovered] {text}"})
    return res


def _icon_run_before(node) -> list[str]:
    prev = node.prev
    while prev is not None and prev.tag == "-text" and not (prev.text() or "").strip():
        prev = prev.prev
    if prev is None or prev.tag == "-text":
        return []
    imgs = [prev] if prev.tag == "img" else prev.css("img")
    if not imgs or (prev.tag != "img" and " ".join(prev.text().split())):
        return []
    if any((i.attributes.get("alt") or "").strip() for i in imgs):
        return []
    return [(i.attributes.get("src") or "?").rsplit("/", 1)[-1] for i in imgs]


def _text(el) -> str:
    return " ".join("".join(el.itertext()).split())


def mark_duplicates(blocks: list[Block], sources: dict[str, Source]) -> None:
    """Mark near-identical text blocks; the official / earlier copy is kept as canonical."""
    textual = [b for b in blocks if b.kind in ("paragraph", "list", "table") and len(b.text) >= 40
               and not b.text.startswith(ICON_NOTE_PREFIX)]  # icon notes differ only in file names
    textual.sort(key=lambda b: (not sources[b.source_id].official, b.id))
    kept: list[Block] = []
    seen_images: dict[str, str] = {}
    for b in textual:
        for k in kept:
            if k.source_id == b.source_id and k.text != b.text:
                continue
            if abs(len(k.text) - len(b.text)) / max(len(k.text), len(b.text)) > 0.3:
                continue
            if fuzz.ratio(k.text, b.text) >= 92:
                b.duplicate_of = k.id
                break
        else:
            kept.append(b)
    for b in blocks:
        if b.kind == "image" and b.image:
            if b.image in seen_images:
                b.duplicate_of = seen_images[b.image]
            else:
                seen_images[b.image] = b.id


def write_digest(p: Project, sources: list[Source], blocks: list[Block]) -> None:
    """Human/Claude-readable view of all blocks, grouped by source."""
    by_src: dict[str, list[Block]] = {}
    for b in blocks:
        by_src.setdefault(b.source_id, []).append(b)
    lines = [f"# Extracted content: {p.config.device.manufacturer} {p.config.device.model}", "",
             "Cite blocks by their [ID]. Duplicates are omitted (see blocks.jsonl).", ""]
    for s in sources:
        lines += [f"## {s.id}: {s.title}", f"{s.url}  ({'OFFICIAL' if s.official else 'third-party'}, {s.kind})", ""]
        for b in by_src.get(s.id, []):
            if b.duplicate_of:
                continue
            pg = f" p.{b.page}" if b.page else ""
            if b.kind == "heading":
                lines.append(f"[{b.id}]{pg} {'#' * min((b.level or 2) + 2, 6)} {b.text}")
            elif b.kind == "list":
                lines.append(f"[{b.id}]{pg} LIST:")
                lines += [f"  - {i}" for i in b.items]
            elif b.kind == "table":
                lines.append(f"[{b.id}]{pg} TABLE:")
                lines += ["  | " + " | ".join(r) + " |" for r in b.rows]
            elif b.kind == "image":
                lines.append(f"[{b.id}]{pg} IMAGE {b.image} — {b.caption or '(no caption)'}")
            else:
                lines.append(f"[{b.id}]{pg} {b.text}")
        lines.append("")
    p.digest_file.write_text("\n".join(lines))


def load_blocks(p: Project) -> dict[str, Block]:
    out = {}
    for line in p.blocks_file.read_text().splitlines():
        if line.strip():
            b = Block.model_validate_json(line)
            out[b.id] = b
    return out


def load_sources(p: Project) -> list[Source]:
    return [Source(**s) for s in json.loads(p.sources_file.read_text())["sources"]]
