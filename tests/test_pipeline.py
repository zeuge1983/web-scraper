"""End-to-end test against a local fake manufacturer site (no internet needed)."""

from __future__ import annotations

import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pymupdf
import pytest
import yaml
from PIL import Image

from manualgen.config import Project
from manualgen.crawl import crawl
from manualgen.extract import Extractor
from manualgen.validate import validate

LOREM = "The unit is designed for studio and live use and should be handled with care at all times. "


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (400, 240), (40, 80, 160)).save(buf, "PNG")
    return buf.getvalue()


def _pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Quick Start Guide", fontsize=22)
    page.insert_text((72, 120), "Connect the supplied 9V DC adapter to the DC IN jack.", fontsize=11)
    page.insert_text((72, 140), "Turn the VOLUME knob fully counter-clockwise before power on.", fontsize=11)
    return doc.tobytes()


PAGES = {
    "/robots.txt": ("text/plain", b"User-agent: *\nDisallow: /private/\n"),
    "/": ("text/html", f"""<html><head><title>Acme SynthBox X1</title></head><body>
        <nav><a href="/shop/cart">Cart</a></nav><main><h1>Acme SynthBox X1</h1>
        <p>{LOREM * 3}</p>
        <a href="/support/x1-manual.html">X1 user manual</a>
        <a href="/support/faq.html">FAQ</a>
        <a href="/private/secret-manual.html">Secret manual</a>
        <a href="/support/forbidden-manual.html">Locked manual</a>
        <a href="/docs/x1-quickstart.pdf">Quick start PDF</a>
        <a href="/careers">Careers</a></main></body></html>""".encode()),
    "/support/x1-manual.html": ("text/html", f"""<html><head><title>X1 Manual</title></head><body><main>
        <h1>SynthBox X1 Manual</h1><h2>Power</h2>
        <p>Connect the supplied 9V DC adapter to the DC IN jack on the rear panel. {LOREM}</p>
        <figure><img src="/img/panel.png" alt="Rear panel of the X1"></figure>
        <h2>Specifications</h2>
        <table><tr><th>Item</th><th>Value</th></tr><tr><td>Power</td><td>9V DC, 500 mA</td></tr>
        <tr><td>Weight</td><td>1.2 kg</td></tr></table></main></body></html>""".encode()),
    "/support/faq.html": ("text/html", f"""<html><head><title>X1 FAQ</title></head><body><main>
        <h1>FAQ</h1><h2>No sound</h2><p>If there is no sound, check that the VOLUME knob is turned up and
        the headphone cable is fully inserted. {LOREM}</p><p>The X1 weighs 1.3 kg. {LOREM}</p></main></body></html>""".encode()),
    "/private/secret-manual.html": ("text/html", b"<html><body>should never be fetched</body></html>"),
    "/img/panel.png": ("image/png", _png()),
    "/docs/x1-quickstart.pdf": ("application/pdf", _pdf()),
}


class Handler(BaseHTTPRequestHandler):
    hits: list[str] = []

    def do_GET(self):  # noqa: N802
        Handler.hits.append(self.path)
        if self.path == "/support/forbidden-manual.html":
            self.send_response(403)
            self.end_headers()
            return
        if self.path not in PAGES:
            self.send_response(404)
            self.end_headers()
            return
        ctype, body = PAGES[self.path]
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture()
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{srv.server_port}"
    srv.shutdown()


def test_pipeline(site, tmp_path):
    (tmp_path / "project.yaml").write_text(yaml.safe_dump({
        "device": {"name": "SynthBox X1", "manufacturer": "Acme", "model": "X1"},
        "urls": [site + "/"],
        "official_domains": ["127.0.0.1"],
        "discovery": {"enabled": True, "max_depth": 1, "max_pages": 10},
        "js_render": "never",
        "request_delay": 0,
        "topics": ["Setup and installation", "Technical specifications", "Troubleshooting"],
    }))
    p = Project(tmp_path)

    recs = crawl(p, log=lambda *_: None)
    by_path = {r.url.replace(site, ""): r for r in recs}
    assert by_path["/"].ok
    assert by_path["/support/x1-manual.html"].ok
    assert by_path["/docs/x1-quickstart.pdf"].ok
    assert "robots" in by_path["/private/secret-manual.html"].reason
    assert "403" in by_path["/support/forbidden-manual.html"].reason
    assert "/private/secret-manual.html" not in Handler.hits
    assert "/shop/cart" not in by_path and "/careers" not in by_path

    sources, blocks = Extractor(p, log=lambda *_: None).run()
    assert all(s.official for s in sources)
    assert any(b.kind == "table" for b in blocks)
    assert any(b.kind == "image" for b in blocks)
    pdf_src = next(s for s in sources if s.kind == "pdf")
    assert any("9V DC" in b.text for b in blocks if b.source_id == pdf_src.id)
    digest = p.digest_file.read_text()
    assert "TABLE:" in digest and "IMAGE images/" in digest

    table = next(b for b in blocks if b.kind == "table")
    image = next(b for b in blocks if b.kind == "image")
    para = next(b for b in blocks if "DC IN" in b.text and b.kind == "paragraph")
    faq = next(b for b in blocks if "no sound" in b.text.lower())
    weight_faq = next(b for b in blocks if "1.3 kg" in b.text)

    manual = {
        "chapters": [
            {"title": "Getting started", "topic": "Setup and installation", "sections": [
                {"title": "Power", "items": [
                    {"type": "steps", "items": ["Connect the 9V DC adapter to DC IN."], "cites": [para.id]},
                    {"type": "image", "image": image.image, "text": "Rear panel", "cites": [image.id]},
                ]}]},
            {"title": "Specifications", "topic": "Technical specifications", "sections": [
                {"title": "Specs", "items": [
                    {"type": "specs", "rows": [["Power", "9V DC, 500 mA"], ["Weight", "1.2 kg"]], "cites": [table.id]},
                ]}]},
        ],
        "gaps": [],
        "conflicts": [{"subject": "Weight", "values": [
            {"value": "1.2 kg", "cites": [table.id]}, {"value": "1.3 kg", "cites": [weight_faq.id]}],
            "resolution": "Manufacturer manual value used"}],
    }
    p.manual_file.write_text(json.dumps(manual))
    r = validate(p)
    # Troubleshooting has neither a chapter nor a gap entry
    assert any("Troubleshooting" in e for e in r.errors)

    manual["chapters"].append({"title": "Troubleshooting", "topic": "Troubleshooting", "sections": [
        {"title": "No sound", "items": [{"type": "paragraph", "text": "Check the volume.", "cites": [faq.id]}]}]})
    manual["chapters"][1]["sections"][0]["items"][0]["rows"].append(["Battery life", "8 hours"])
    p.manual_file.write_text(json.dumps(manual))
    r = validate(p)
    assert any("Battery life" in e for e in r.errors), r.errors  # invented spec is caught

    manual["chapters"][1]["sections"][0]["items"][0]["rows"].pop()
    manual["chapters"][0]["sections"][0]["items"].append({"type": "paragraph", "text": "No source."})
    p.manual_file.write_text(json.dumps(manual))
    assert any("no source cited" in e for e in validate(p).errors)

    manual["chapters"][0]["sections"][0]["items"].pop()
    p.manual_file.write_text(json.dumps(manual))
    r = validate(p)
    assert r.ok, r.errors

    from manualgen.render import render

    out = render(p, out=tmp_path / "out.pdf", log=lambda *_: None)
    doc = pymupdf.open(out)
    text = "".join(pg.get_text() for pg in doc)
    assert "SynthBox X1" in doc[0].get_text()
    assert "Contents" in text and "References" in text and "Inaccessible sources" in text
    assert "Page 1 of" in text
    toc = doc.get_toc()
    assert len(toc) >= 6 and all(entry[2] >= 2 for entry in toc)
    # TOC page numbers were filled in (no placeholder "00" left)
    assert " 00\n" not in doc[1].get_text()
