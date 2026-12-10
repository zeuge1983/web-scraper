"""Project configuration (project.yaml) and project paths."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

import yaml
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2]
PROJECTS_DIR = ROOT / "projects"
OUTPUT_DIR = ROOT / "output"

DEFAULT_TOPICS = [
    "Setup and installation",
    "Controls and their functions",
    "Operating instructions",
    "Features and configuration",
    "Connections and compatibility",
    "Troubleshooting",
    "Technical specifications",
    "Maintenance and tips",
]


class Device(BaseModel):
    name: str
    manufacturer: str
    model: str


class Discovery(BaseModel):
    enabled: bool = True
    max_depth: int = 2
    max_pages: int = 40
    follow_pdfs: bool = True


class LocalFile(BaseModel):
    """A document the user supplies directly (e.g. a downloaded PDF manual)."""

    path: str
    official: bool = False
    origin_url: str = ""  # where it was originally published, if known


class ProjectConfig(BaseModel):
    device: Device
    urls: list[str]
    official_domains: list[str] = Field(
        default_factory=list,
        description="Domains treated as manufacturer (official) sources.",
    )
    discovery: Discovery = Field(default_factory=Discovery)
    scope: Literal["seed-domains", "official-and-seed", "any"] = "seed-domains"
    extra_allowed_domains: list[str] = Field(default_factory=list)
    local_files: list[LocalFile] = Field(default_factory=list)
    topics: list[str] = Field(default_factory=lambda: list(DEFAULT_TOPICS))
    include_notes: str = ""
    exclude_notes: str = ""
    js_render: Literal["never", "auto", "always"] = "auto"
    request_delay: float = 1.5
    user_agent: str = "manualgen/0.1 (personal documentation compiler; respects robots.txt)"
    language: str = "en"

    # ---- helpers -------------------------------------------------------
    @property
    def seed_domains(self) -> set[str]:
        return {host_of(u) for u in self.urls}

    def is_official(self, url: str) -> bool:
        host = host_of(url)
        return any(host == d or host.endswith("." + d) for d in map(normalize_domain, self.official_domains))

    def in_scope(self, url: str) -> bool:
        if self.scope == "any":
            return True
        host = host_of(url)
        allowed = set(self.seed_domains) | {normalize_domain(d) for d in self.extra_allowed_domains}
        if self.scope == "official-and-seed":
            allowed |= {normalize_domain(d) for d in self.official_domains}
        return any(host == d or host.endswith("." + d) for d in allowed)


def normalize_domain(d: str) -> str:
    d = d.strip().lower()
    if "://" in d:
        d = urlparse(d).hostname or ""
    d = d.split("/")[0].split(":")[0]
    return d.removeprefix("www.")


def host_of(url: str) -> str:
    return normalize_domain(urlparse(url).hostname or "")


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


class Project:
    """Filesystem layout for one device project."""

    def __init__(self, path: Path | str):
        p = Path(path)
        if p.name == "project.yaml":
            p = p.parent
        if not p.is_absolute() and not p.exists():
            p = PROJECTS_DIR / p
        self.dir = p.resolve()
        self.config = ProjectConfig.model_validate(yaml.safe_load((self.dir / "project.yaml").read_text()))

    @property
    def cache_dir(self) -> Path:
        return self.dir / "cache"

    @property
    def images_dir(self) -> Path:
        return self.dir / "images"

    @property
    def fetch_log(self) -> Path:
        return self.dir / "fetch_log.json"

    @property
    def sources_file(self) -> Path:
        return self.dir / "sources.json"

    @property
    def blocks_file(self) -> Path:
        return self.dir / "blocks.jsonl"

    @property
    def digest_file(self) -> Path:
        return self.dir / "digest.md"

    @property
    def manual_file(self) -> Path:
        return self.dir / "manual.json"

    @property
    def pdf_path(self) -> Path:
        d = self.config.device
        name = re.sub(r"[^A-Za-z0-9]+", "_", f"{d.manufacturer} {d.model} User Manual").strip("_")
        return OUTPUT_DIR / f"{name}.pdf"
