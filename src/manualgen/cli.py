"""Command line: manualgen crawl|extract|scrape|status|validate|render PROJECT."""

from __future__ import annotations

import json

import typer

from . import __version__
from .config import Project

app = typer.Typer(add_completion=False, no_args_is_help=True,
                  help="Compile hardware user manuals from web sources. PROJECT is a folder under projects/ or a path.")


@app.command()
def crawl(project: str):
    """Fetch seed URLs (+ discovered links) politely; writes fetch_log.json."""
    from .crawl import crawl as do_crawl

    p = Project(project)
    recs = do_crawl(p)
    ok = sum(r.ok for r in recs)
    typer.echo(f"\n{ok} fetched, {len(recs) - ok} inaccessible/skipped. Log: {p.fetch_log}")


@app.command()
def extract(project: str):
    """Extract content blocks; writes sources.json, blocks.jsonl, digest.md, images/."""
    from .extract import Extractor

    p = Project(project)
    sources, blocks = Extractor(p).run()
    dups = sum(1 for b in blocks if b.duplicate_of)
    typer.echo(f"\n{len(sources)} sources, {len(blocks)} blocks ({dups} duplicates). Read: {p.digest_file}")


@app.command()
def scrape(project: str):
    """crawl + extract."""
    crawl(project)
    extract(project)


@app.command()
def status(project: str):
    """Summarize what has been collected so far."""
    p = Project(project)
    if p.fetch_log.exists():
        log = json.loads(p.fetch_log.read_text())
        typer.echo(f"Fetched {sum(x['ok'] for x in log)}/{len(log)} URLs")
        for x in log:
            if not x["ok"]:
                typer.echo(f"  ✗ {x['url']}: {x['reason']}")
    for f in (p.sources_file, p.blocks_file, p.digest_file, p.manual_file):
        typer.echo(f"{'✓' if f.exists() else '·'} {f.name}")


@app.command()
def validate(project: str):
    """Check manual.json: citations, spec values, topic coverage."""
    from .validate import validate as do_validate

    r = do_validate(Project(project))
    for m in r.errors:
        typer.secho(f"ERROR   {m}", fg="red")
    for m in r.warnings:
        typer.secho(f"WARNING {m}", fg="yellow")
    for m in r.info:
        typer.echo(f"INFO    {m}")
    typer.echo("OK" if r.ok else f"{len(r.errors)} error(s)")
    raise typer.Exit(0 if r.ok else 1)


@app.command()
def render(project: str, force: bool = typer.Option(False, help="Render even if validation fails")):
    """Validate, then render the PDF into output/."""
    from .render import render as do_render
    from .validate import validate as do_validate

    p = Project(project)
    r = do_validate(p)
    if not r.ok and not force:
        for m in r.errors:
            typer.secho(f"ERROR   {m}", fg="red")
        typer.echo("Validation failed; fix manual.json or use --force.")
        raise typer.Exit(1)
    do_render(p)


@app.command()
def version():
    typer.echo(__version__)


def main():
    app()
