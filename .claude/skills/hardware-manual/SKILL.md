---
name: hardware-manual
description: Build a PDF user manual for a hardware device (musical instruments, audio gear) from web sources. Use when the user asks to create, update or re-render a device manual, or starts a new scraping task in this repo.
---

# Hardware manual workflow

You (Claude Code) run the interview and do all reading, organizing and writing. The `manualgen`
CLI does the mechanical work: polite crawling, extraction, validation and PDF rendering.
Run every command from the repo root with `uv run manualgen <command> <slug>`.

**Accuracy beats completeness.** Never invent specifications, controls, features or steps. Every
statement in the manual must come from a cited block. If something isn't in the sources, list it
as a gap.

## 1. Interview (in chat)

Ask these in order. Ask follow-ups when an answer is vague. Don't skip any.
1. **Device:** name, manufacturer, exact model (and any revision or variant).
2. **URLs:** one or more pages to start from.
3. **Link discovery:** follow relevant links (manuals, FAQ, support, tutorials, knowledge base)? How deep (default 2) and how many pages at most (default 40)?
4. **Scope:** only the given domains (`seed-domains`), also the manufacturer domains (`official-and-seed`), or any relevant site (`any`)? Which domains are the **official manufacturer** domains? Ask this one explicitly.
5. **Topics:** offer the default list (setup, controls, operation, features/configuration, connections/compatibility, troubleshooting, specs, maintenance/tips) and let them add or remove topics.
6. **Include/exclude:** anything specific to cover or leave out.

Then write `projects/<slug>/project.yaml` (the slug is manufacturer-model, lowercase, with dashes), show it, and go on
unless they object:

```yaml
device: {name: "...", manufacturer: "...", model: "..."}
urls: ["https://..."]
official_domains: ["maker.com"]
discovery: {enabled: true, max_depth: 2, max_pages: 40, follow_pdfs: true}
scope: seed-domains            # seed-domains | official-and-seed | any
extra_allowed_domains: []
topics: ["Setup and installation", ...]
include_notes: ""
exclude_notes: ""
js_render: auto                # never | auto | always (only for public pages)
request_delay: 1.5
```

## 2. Collect

```
uv run manualgen scrape <slug>      # crawl + extract
uv run manualgen status <slug>
```
Report how many pages were fetched and **every inaccessible page with its reason**: robots.txt,
403, login wall and so on. Never try to work around a block, a login, a paywall or a CAPTCHA. If key
sources failed, ask whether the user can provide other URLs or a file they downloaded themselves (PDF/HTML).
Add such files under `local_files` in project.yaml and run `scrape` again:
`local_files: [{path: "~/Downloads/x1_manual.pdf", official: true, origin_url: "https://maker.com/x1.pdf"}]`

If the user's own browser access is needed for a page, say so. Don't fetch it some other way.

## 3. Read and plan

Read `projects/<slug>/digest.md`. It lists every block as `[S01-b0001] ...`, with an OFFICIAL or
third-party label per source. For large digests, read it in parts. Then decide on:
- Chapters per requested topic, in an order a new owner would read them: overview, setup, controls, operation,
  features, connections, troubleshooting, maintenance, specs.
- **Conflicts:** the same fact with different values in different sources. Use the official value in the text, and
  list all values with cites in `conflicts`.
- **Gaps:** requested topics or sub-topics with no evidence go in `gaps`. Be specific, for example "No information on MIDI
  implementation was found".
- **Outdated:** older firmware or revision info goes in a note or warning with the version named.

## 4. Write `projects/<slug>/manual.json`

Schema: `src/manualgen/models.py` (`Manual`). Shape:

```json
{
  "subtitle": "User Manual",
  "summary": "One paragraph on what the device is (cited facts only).",
  "cover_image": "images/<file>.jpg",
  "chapters": [
    {"title": "Getting Started", "topic": "Setup and installation",
     "intro": "...", "intro_cites": ["S01-b0003"],
     "sections": [
       {"title": "Connecting power", "items": [
         {"type": "steps", "items": ["...", "..."], "cites": ["S02-b0014"]},
         {"type": "warning", "text": "...", "cites": ["S02-b0015"]},
         {"type": "image", "image": "images/abc.jpg", "text": "Rear panel", "cites": ["S01-b0020"]}
       ]}
     ]}
  ],
  "conflicts": [{"subject": "Weight", "values": [{"value": "1.2 kg", "cites": ["S01-b0040"]},
                {"value": "1.3 kg", "cites": ["S04-b0007"]}], "resolution": "Manufacturer value used"}],
  "gaps": [{"topic": "Maintenance and tips", "detail": "No cleaning or care instructions found."}],
  "glossary": [{"term": "CV", "definition": "...", "cites": ["S03-b0002"]}]
}
```

Item types: `paragraph`, `steps`, `list`, `table` (`header` + `rows`), `specs` (rows `[name, value]`),
`image`, `note`, `tip`, `warning`.

Writing rules:
- Plain, clear English for a non-expert. Turn fragmented source text into proper sentences and
  numbered steps, **keeping the technical meaning exactly**: same values, same order of operations, same cautions.
- `cites` holds the block IDs that support the item. Prefer official blocks, and add third-party ones when they contribute.
- Copy spec values exactly as the source states them. The validator checks that every number appears in the cited blocks.
- If you're connecting dots the sources don't state outright, set `"unverified": true`. The PDF
  shows it in a dashed "interpretation" box. Use this sparingly.
- Glossary definitions that come from general knowledge and not the sources need `"general_knowledge": true`.
- Every requested topic needs either a chapter with `"topic": "<exact topic name>"` or an entry in `gaps`.
- Use only images that exist in the digest. Caption them from the source's alt text or context.
- Respect `include_notes` / `exclude_notes` from project.yaml.

## 5. Validate and render

```
uv run manualgen validate <slug>    # fix every ERROR, then run it again
uv run manualgen render <slug>      # writes output/<Manufacturer>_<Model>_User_Manual.pdf
```
Open a few pages of the PDF to check the layout. For example, rasterize them with pymupdf into the scratchpad and look at them.

## 6. Report

Tell the user the PDF path, the page count, the number of sources (official versus third-party), the inaccessible sources, the
conflicts and the gaps. Updating later means editing `project.yaml` or `manual.json` and running the steps again.
`blocks.jsonl`, `sources.json` and `manual.json` are the reproducible record.
