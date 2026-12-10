# manualgen: hardware user manuals from web sources

A personal tool. In Claude Code, in this folder, ask for a manual (for example "make a manual for the Korg volca beats")
or run `/hardware-manual`. Claude asks you the setup questions, and then:

1. `uv run manualgen scrape <slug>`: polite crawl (robots.txt, scope, rate limit) and extraction.
2. Claude reads `projects/<slug>/digest.md` and writes `manual.json`. Every item cites source block IDs.
3. `uv run manualgen validate <slug>`: rejects uncited content, spec numbers not in the sources, and uncovered topics.
4. `uv run manualgen render <slug>`: writes `output/<Manufacturer>_<Model>_User_Manual.pdf`.

The full workflow is in `.claude/skills/hardware-manual/SKILL.md`, and the design is in `docs/ARCHITECTURE.md`.

Setup: `uv sync`. Rendering uses Playwright's Chromium (`uv run playwright install chromium` if it's missing).
Tests: `uv run pytest` (offline, against a local fake site).
