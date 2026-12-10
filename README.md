# manualgen: hardware user manuals from web sources

manualgen turns scattered online documentation for a hardware device (synths, Eurorack modules,
audio gear and so on) into one structured, cited PDF user manual. It is meant for devices whose
original manual is missing or that only have a web page as documentation.

**The work is split in two.** Claude Code is the brain: it interviews you, reads what was
collected, organises it into chapters and writes clear English. The `manualgen` Python CLI does the
mechanical work: polite crawling, content extraction, validation and PDF rendering. The two are
tied together by a Claude Code skill, `/hardware-manual`, in `.claude/skills/hardware-manual/`.

Accuracy beats completeness. Every statement in the manual must cite the source block it came from,
and anything the sources don't say is listed as a gap instead of being made up.

---

## 1. Prerequisites

- **macOS or Linux** with a terminal. This was developed on macOS.
- **[uv](https://docs.astral.sh/uv/)**, the Python package manager: `brew install uv` or
  `curl -LsSf https://astral.sh/uv/install.sh | sh`. uv downloads Python 3.13 for you if needed;
  `.python-version` pins it.
- **Chromium for Playwright**, used to render the PDF and, optionally, JavaScript-heavy pages.
  It's installed in step 2 below. Nothing else needs a system install; there's no pango or WeasyPrint.
- **[Claude Code](https://docs.claude.com/en/docs/claude-code)**: the CLI, the desktop app or an IDE
  extension. Claude Code does the interview and the writing, so you don't need a separate API key.

## 2. Setup

```bash
git clone https://github.com/zeuge1983/web-scraper.git
cd web-scraper
uv sync                                  # creates .venv with all dependencies
uv run playwright install chromium       # browser used for PDF rendering
uv run manualgen --help                  # check that the CLI works
uv run pytest                            # optional: offline test suite
```

## 3. Setting up Claude Code

The skill lives in the repository at `.claude/skills/hardware-manual/SKILL.md`. Claude Code loads
project skills automatically **when it is started in this folder**:

```bash
cd web-scraper
claude
```

or open the folder in the Claude desktop app's Code tab or in your IDE. Then type `/hardware-manual`
(optionally followed by a URL), or just ask, for example "make a manual for the Korg volca beats".
Claude picks the skill up from its description.

Run Claude Code from the repo root. The skill runs `uv run manualgen ...` there and reads and writes
`projects/<slug>/`. To use it from another folder, either start Claude Code in this repo, or copy
`.claude/skills/hardware-manual/` to `~/.claude/skills/` and tell Claude where the repo is. Every
command must still run from the repo root.

Claude will ask permission for shell commands like `uv run manualgen scrape ...` and for web
access, unless you allow them in your Claude Code permission settings.

## 4. Making a manual: step by step

### Step 1: interview (Claude, in chat)

Claude asks, in order:

1. **Device:** name, manufacturer, exact model, and revision or firmware if relevant.
2. **URLs:** one or more pages to start from.
3. **Link discovery:** follow relevant links (manuals, FAQ, support, tutorials)? How deep (default 2)
   and how many pages at most (default 40)?
4. **Scope:** only the given domains (`seed-domains`), also the manufacturer's domains
   (`official-and-seed`), or any relevant site (`any`)? Which domains are the **official** ones?
5. **Topics:** by default setup, controls, operation, features/configuration,
   connections/compatibility, troubleshooting, specs, maintenance/tips. Add or remove as you like.
6. **Include/exclude:** anything specific to cover or to leave out.

Claude then writes `projects/<slug>/project.yaml`; the slug is `manufacturer-model` in lowercase
with dashes. You can also write it yourself:

```yaml
device: {name: "Volca Beats", manufacturer: "Korg", model: "Volca Beats"}
urls: ["https://www.korg.com/us/products/dj/volca_beats/"]
official_domains: ["korg.com"]
discovery: {enabled: true, max_depth: 2, max_pages: 40, follow_pdfs: true}
scope: official-and-seed       # seed-domains | official-and-seed | any
extra_allowed_domains: []
topics: ["Setup and installation", "Controls and their functions", "Troubleshooting"]
include_notes: ""
exclude_notes: ""
js_render: auto                # never | auto | always (public pages only)
request_delay: 1.5             # seconds between requests to the same host
# Files you downloaded yourself (e.g. a PDF manual behind a login):
local_files: [{path: "~/Downloads/volca_beats_manual.pdf", official: true, origin_url: "https://..."}]
```

### Step 2: collect (CLI)

```bash
uv run manualgen scrape <slug>     # = crawl + extract
uv run manualgen status <slug>     # what has been collected so far
```

- `crawl` fetches the seed URLs and, if discovery is on, relevant links within scope. It writes
  `cache/` and `fetch_log.json`.
- `extract` pulls the main content, tables, images and linked PDFs into `sources.json`,
  `blocks.jsonl`, `images/` and a readable `digest.md`, where every block has an ID like `[S01-b0004]`.
  Each source is labelled OFFICIAL or third-party.

Claude reports every page it could not fetch and why (robots.txt, 403, login wall and so on). If key
sources are missing, give it other URLs or a file you downloaded yourself (`local_files`) and run
`scrape` again.

### Step 3: write (Claude)

Claude reads `digest.md` and writes `projects/<slug>/manual.json` (schema: `Manual` in
`src/manualgen/models.py`). It groups the content into chapters, rewrites fragments into clear
sentences and numbered steps, and records:

- `cites`: block IDs behind every item. Official sources are preferred.
- `conflicts`: the same fact with different values in different sources, each value with its cite.
- `gaps`: requested topics or details that no source covers.
- `unverified: true`: an interpretation the sources don't state outright. It's shown in a dashed
  "interpretation" box.
- `glossary`: terms; `general_knowledge: true` marks definitions not taken from the sources.

### Step 4: validate and render (CLI)

```bash
uv run manualgen validate <slug>   # fix every ERROR, then run it again
uv run manualgen render <slug>     # validates, then writes the PDF
uv run manualgen render <slug> --force   # render even if validation fails (drafts only)
```

The PDF goes to `output/<Manufacturer>_<Model>_User_Manual.pdf`. It has a title page, a table of
contents with page numbers, PDF bookmarks, headers and footers, chapters with source markers, and
appendices for conflicts, gaps, inaccessible sources, the glossary and references.

### Updating a manual later

Edit `project.yaml` (new URLs, topics) and run `scrape` again, or edit `manual.json` by hand, then
run `validate` and `render`. `project.yaml`, `blocks.jsonl`, `sources.json` and `manual.json` are
the reproducible record. Or ask Claude: "update the volca beats manual with this FAQ page".

### All CLI commands

| Command | What it does |
|---|---|
| `uv run manualgen crawl <slug>` | Fetch seed URLs (+ discovered links); writes `fetch_log.json` |
| `uv run manualgen extract <slug>` | Extract blocks; writes `sources.json`, `blocks.jsonl`, `digest.md`, `images/` |
| `uv run manualgen scrape <slug>` | `crawl` + `extract` |
| `uv run manualgen status <slug>` | Summary of what has been collected |
| `uv run manualgen validate <slug>` | Check citations, spec values and topic coverage |
| `uv run manualgen render <slug> [--force]` | Validate, then render the PDF into `output/` |
| `uv run manualgen version` | Print the version |

`<slug>` is a folder name under `projects/`, or a path to a project folder.

## 5. Where things go

```
projects/<slug>/project.yaml     your answers (input)
projects/<slug>/cache/           raw fetched pages (local cache)
projects/<slug>/fetch_log.json   every URL tried, with status and reason if skipped
projects/<slug>/sources.json     sources, official vs third-party
projects/<slug>/blocks.jsonl     extracted content blocks (the knowledge base)
projects/<slug>/digest.md        readable view of all blocks, for Claude
projects/<slug>/images/          images kept from the sources
projects/<slug>/manual.json      the manual Claude wrote, with citations
output/<Manufacturer>_<Model>_User_Manual.pdf
```

`projects/*` and `output/` are git-ignored: they contain third-party content, so they stay on
your machine.

## 6. Accuracy and politeness rules

What the tooling enforces:

- **Citations required.** `validate` rejects any item without a cite, or one citing an unknown block.
- **Spec values checked.** Every number in a `specs` row must appear in the cited source blocks.
- **Topic coverage.** Every requested topic needs a chapter or an entry in `gaps`.
- **robots.txt respected.** Disallowed URLs are skipped and logged. A site that returns 401/403 for
  `robots.txt` is treated as fully disallowed. A site with no robots.txt (404) is treated as
  allowing everything, per RFC 9309. Any `Crawl-delay` is honoured, together with `request_delay`.
- **No bypassing.** Login walls, paywalls (HTTP 402), CAPTCHAs and anti-bot pages are detected,
  recorded as inaccessible and listed in the PDF. They are never worked around. Use `local_files`
  for documents you downloaded yourself.
- **Scope.** The crawler stays within the chosen `scope`.
- **Duplicates.** Near-identical blocks are marked, and the official or earliest copy is kept.

What the skill tells Claude to do: never invent specs, controls or steps; keep the technical
meaning, values and order of operations exactly; flag conflicts and outdated (older firmware)
information; separate manufacturer information from third-party information.

## 7. Tests

```bash
uv run pytest
```

Tests run offline. `tests/test_pipeline.py` runs crawl → extract → validate against a local fake
manufacturer site, and `tests/test_recall.py` covers recovery of content the main extractor drops.

## 8. Troubleshooting

| Problem | Fix |
|---|---|
| `Executable doesn't exist ... chromium` when rendering | `uv run playwright install chromium` |
| `/hardware-manual` not offered in Claude Code | Start Claude Code in the repo root (where `.claude/` is); restart it after cloning |
| A page is "disallowed by robots.txt" / "login wall" | Expected; the tool won't bypass it. Download the document yourself and add it under `local_files` |
| A page's content is empty or partial | It's probably rendered by JavaScript: set `js_render: always` (public pages only) and run `scrape` again |
| `validate` says a spec value isn't in the cited blocks | Copy the value exactly as the source writes it, or cite the right block |
| `validate` says a topic has no chapter | Set `"topic"` on a chapter to the exact topic name, or add it to `gaps` |
| Need a PDF despite validation errors | `uv run manualgen render <slug> --force` (drafts only) |

More detail: `docs/ARCHITECTURE.md` (design) and `.claude/skills/hardware-manual/SKILL.md` (workflow).
