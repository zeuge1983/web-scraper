# Web-to-PDF Hardware Manual Generator: Architecture

Revised 2026-12-10: personal tool, no UI, no separate API key.
**Claude Code is the brain; small Python scripts do the mechanical work.**

## Who does what

| Step | Done by | Output |
|---|---|---|
| 1. Interview (device, URLs, discovery, scope, topics, include/exclude) | Claude Code, in chat (`/hardware-manual` skill) | `projects/<slug>/project.yaml` |
| 2. Crawl: robots.txt, scope, rate limit, cache, optional link discovery | `manualgen crawl` | `cache/`, `fetch_log.json` |
| 3. Extract: main content, tables, images, linked PDFs | `manualgen extract` | `sources.json`, `blocks.jsonl`, `images/` |
| 4. Organize + write: topics, dedupe, conflicts, gaps, clear English | Claude Code, reading `blocks.jsonl` | `manual.json` (every paragraph cites block IDs) |
| 5. Validate: citations exist, spec values appear in cited sources, gaps/fetch failures reported | `manualgen validate` | errors to fix, or OK |
| 6. Render PDF | `manualgen render` | `output/<Manufacturer>_<Model>_User_Manual.pdf` |

`project.yaml`, `blocks.jsonl` and `manual.json` are the reproducible intermediate format:
re-run any step on its own, or edit `manual.json` by hand and re-render.

## Stack (Python 3.13, uv)

- `httpx`: fetching; `protego`: robots.txt; `playwright` (opt-in per URL/run) for public JS-rendered pages.
- `trafilatura` + `selectolax`: main content, link discovery; `pymupdf`: linked PDF manuals.
- `Pillow`: images (dedupe by hash, convert); `rapidfuzz`: near-duplicate blocks.
- `pydantic` + `pyyaml`: data models; `jinja2`: HTML template.
- **PDF**: Chromium via Playwright prints the HTML (headers/footers with page X of Y),
  then a second pass fills TOC page numbers from the first render and `pymupdf` adds PDF bookmarks.
  (WeasyPrint would need `brew install pango`; this avoids any system install.)

## Rules the tooling enforces

- robots.txt is honored, one request at a time per host with delay, honest User-Agent.
- 401/403/429, login walls, paywalls and CAPTCHAs are logged as inaccessible and never bypassed.
- Every fetch attempt is logged; inaccessible sources appear in the manual's appendix.
- Each block carries source URL, title, fetch time and official/third-party flag.
- `validate` rejects paragraphs without citations and unknown block IDs; spec values that don't
  appear in their cited blocks are flagged.
- Requested topics with no evidence must be listed as gaps; conflicts are shown side by side.

## Layout

```
.claude/skills/hardware-manual/SKILL.md   # the workflow Claude Code follows
src/manualgen/  cli.py config.py models.py fetch.py discover.py extract.py validate.py render.py templates/
projects/<slug>/  project.yaml cache/ fetch_log.json sources.json blocks.jsonl images/ manual.json
output/
tests/
```
