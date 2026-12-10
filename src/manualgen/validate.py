"""Check manual.json against the extracted evidence before rendering."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import Project
from .extract import load_blocks
from .models import Manual

NUM = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    info: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _norm_num(s: str) -> str:
    s = s.replace(",", ".")
    return s.rstrip("0").rstrip(".") if "." in s else s


def validate(project: Project) -> Report:
    r = Report()
    blocks = load_blocks(project)
    try:
        manual = Manual.model_validate_json(project.manual_file.read_text())
    except FileNotFoundError:
        r.errors.append(f"{project.manual_file} does not exist yet")
        return r
    except Exception as e:  # noqa: BLE001
        r.errors.append(f"manual.json is not valid: {e}")
        return r

    def check_cites(where: str, cites: list[str], required: bool = True) -> list[str]:
        if required and not cites:
            r.errors.append(f"{where}: no source cited")
        texts = []
        for c in cites:
            b = blocks.get(c)
            if b is None:
                r.errors.append(f"{where}: unknown block id {c}")
                continue
            texts.append(" ".join([b.text, b.caption, *b.items, *(" ".join(row) for row in b.rows)]))
        return texts

    unverified = 0
    for ci, ch in enumerate(manual.chapters, 1):
        if ch.intro:
            check_cites(f"Ch{ci} '{ch.title}' intro", ch.intro_cites)
        for si, sec in enumerate(ch.sections, 1):
            for ii, it in enumerate(sec.items, 1):
                where = f"Ch{ci}.{si} '{sec.title}' item {ii} ({it.type})"
                texts = check_cites(where, it.cites)
                unverified += it.unverified
                if it.type == "image":
                    if not it.image or not (project.dir / it.image).exists():
                        r.errors.append(f"{where}: image file missing: {it.image}")
                if it.type == "specs":
                    evidence = " ".join(texts).replace(",", ".")
                    ev_nums = {_norm_num(n) for n in NUM.findall(evidence)}
                    for row in it.rows:
                        if len(row) < 2:
                            r.errors.append(f"{where}: spec row needs [name, value]: {row}")
                            continue
                        missing = [n for n in NUM.findall(row[1]) if _norm_num(n) not in ev_nums]
                        if missing:
                            r.errors.append(
                                f"{where}: spec '{row[0]}: {row[1]}' has value(s) {missing} not found in cited blocks"
                            )
                for c in it.cites:
                    b = blocks.get(c)
                    if b and b.duplicate_of:
                        r.warnings.append(f"{where}: cites duplicate {c} (canonical copy is {b.duplicate_of})")

    for cf in manual.conflicts:
        if len(cf.values) < 2:
            r.warnings.append(f"conflict '{cf.subject}' lists fewer than two values")
        for v in cf.values:
            check_cites(f"conflict '{cf.subject}' value '{v.value}'", v.cites)

    for g in manual.glossary:
        if not g.general_knowledge:
            check_cites(f"glossary '{g.term}'", g.cites)

    covered = {c.topic.strip().lower() for c in manual.chapters if c.topic and c.sections}
    gaps = {g.topic.strip().lower() for g in manual.gaps}
    for topic in project.config.topics:
        t = topic.strip().lower()
        if t not in covered and t not in gaps:
            r.errors.append(f"requested topic '{topic}' has no chapter (set chapter.topic) and is not listed in gaps")

    log = json.loads(project.fetch_log.read_text()) if project.fetch_log.exists() else []
    failed = [x for x in log if not x["ok"]]
    if unverified:
        r.info.append(f"{unverified} item(s) marked unverified (shown with a notice in the PDF)")
    if failed:
        r.info.append(f"{len(failed)} source(s) were inaccessible; listed in the PDF appendix")
    r.info.append(f"{len(manual.conflicts)} conflict(s), {len(manual.gaps)} gap(s), {len(manual.chapters)} chapter(s)")
    return r
