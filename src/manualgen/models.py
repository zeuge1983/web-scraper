"""Data models for the intermediate, reproducible format."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


# ---------------------------------------------------------------- crawl
class FetchRecord(BaseModel):
    url: str
    final_url: str | None = None
    status: int | None = None
    ok: bool = False
    reason: str = ""  # why it failed / was skipped
    content_type: str = ""
    cache_path: str | None = None
    fetched_at: str = ""
    via: Literal["seed", "discovered"] = "seed"
    depth: int = 0
    found_on: str | None = None
    js_rendered: bool = False
    official: bool | None = None  # override for user-supplied local files


# -------------------------------------------------------------- extract
class Source(BaseModel):
    id: str  # S01, S02 ...
    url: str
    title: str = ""
    kind: Literal["html", "pdf"] = "html"
    official: bool = False
    fetched_at: str = ""
    block_count: int = 0


class Block(BaseModel):
    id: str  # S01-b0001
    source_id: str
    kind: Literal["heading", "paragraph", "list", "table", "image"]
    text: str = ""
    level: int | None = None  # heading level
    items: list[str] = Field(default_factory=list)  # list items
    rows: list[list[str]] = Field(default_factory=list)  # table rows
    image: str | None = None  # relative path inside project dir
    caption: str = ""
    page: int | None = None  # PDF page number
    section: str = ""  # nearest preceding heading
    duplicate_of: str | None = None


# --------------------------------------------------------------- manual
class Item(BaseModel):
    """One piece of manual content. Every item must cite block IDs."""

    type: Literal["paragraph", "steps", "list", "table", "specs", "image", "note", "warning", "tip"]
    text: str = ""  # paragraph / note / caption / table title
    items: list[str] = Field(default_factory=list)  # steps or bullets
    rows: list[list[str]] = Field(default_factory=list)  # table rows; specs: [name, value]
    header: list[str] = Field(default_factory=list)
    image: str | None = None  # path relative to project dir (e.g. images/abc.png)
    cites: list[str] = Field(default_factory=list)
    unverified: bool = False  # interpretation, not stated verbatim by a source


class Section(BaseModel):
    title: str
    items: list[Item] = Field(default_factory=list)


class Chapter(BaseModel):
    title: str
    topic: str = ""  # which requested topic it covers
    intro: str = ""
    intro_cites: list[str] = Field(default_factory=list)
    sections: list[Section] = Field(default_factory=list)


class ConflictValue(BaseModel):
    value: str
    cites: list[str]


class Conflict(BaseModel):
    subject: str
    values: list[ConflictValue]
    resolution: str = ""  # e.g. "Manufacturer value used in the manual"


class Gap(BaseModel):
    topic: str
    detail: str = "Not found in the sources consulted."


class GlossaryEntry(BaseModel):
    term: str
    definition: str
    cites: list[str] = Field(default_factory=list)
    general_knowledge: bool = False  # explanation not taken from the sources


class Manual(BaseModel):
    title: str = ""
    subtitle: str = ""
    summary: str = ""
    cover_image: str | None = None  # path relative to project dir
    chapters: list[Chapter]
    conflicts: list[Conflict] = Field(default_factory=list)
    gaps: list[Gap] = Field(default_factory=list)
    glossary: list[GlossaryEntry] = Field(default_factory=list)
