"""Settings from `paperdesk.yaml` at the vault root."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import yaml

CONFIG_NAME = "paperdesk.yaml"

EXAMPLE = """\
# zotero-paperdesk settings. This file marks the vault root.
papers_dir: papers

# Better BibTeX auto-export ("Better CSL JSON", keep updated). Optional:
# without it the library is read from the running Zotero.
# export_file: library.json

# The first status is given to new papers.
statuses: [to-read, reading, reviewed, on-hold]

# Zotero tags and collection names that match one of these become `topics`.
topics: []
#  - Computer Vision
#  - Continual Learning
topic_aliases: {}
#  lifelong learning: Continual Learning

# Extra venue abbreviations: "substring of the full name": ABBR
venue_aliases: {}

# note_template: templates/paper.md

# Optional Notion index. Put NOTION_TOKEN in the environment or in <vault>/.env
# notion:
#   papers_data_source: ""
#   topics_data_source: ""   # needed only for a Topic relation property
#   properties:              # defaults shown
#     citekey: Citation Key
#     path: Vault Path
#     topic: Topic
#     venue: Venue
#     year: Year
#     status: Status
"""

DEFAULT_PROPERTIES = {
    "citekey": "Citation Key",
    "path": "Vault Path",
    "topic": "Topic",
    "venue": "Venue",
    "year": "Year",
    "status": "Status",
}


@dataclass
class Config:
    root: Path
    papers: Path
    export_file: Optional[Path] = None
    statuses: List[str] = field(default_factory=lambda: ["to-read", "reading", "reviewed", "on-hold"])
    topics: List[str] = field(default_factory=list)
    topic_aliases: Dict[str, str] = field(default_factory=dict)
    venue_aliases: Dict[str, str] = field(default_factory=dict)
    note_template: Optional[Path] = None
    notion: Dict = field(default_factory=dict)

    @property
    def state_dir(self) -> Path:
        return self.root / ".paperdesk"

    @property
    def removed(self) -> Path:
        return self.papers / "_removed"


def find_root(start: Path) -> Optional[Path]:
    start = start.resolve()
    for d in (start, *start.parents):
        if (d / CONFIG_NAME).is_file():
            return d
    return None


def load(vault: Optional[str] = None) -> Config:
    root = Path(vault).expanduser().resolve() if vault else find_root(Path.cwd())
    if root is None or not (root / CONFIG_NAME).is_file():
        sys.exit(f"No {CONFIG_NAME} found. Run `paperdesk init` in your vault, or pass --vault.")
    raw = yaml.safe_load((root / CONFIG_NAME).read_text(encoding="utf-8")) or {}

    def path(value):
        return (root / Path(str(value)).expanduser()) if value else None

    cfg = Config(root=root, papers=path(raw.get("papers_dir") or "papers"))
    cfg.export_file = path(raw.get("export_file"))
    cfg.note_template = path(raw.get("note_template"))
    cfg.statuses = list(raw.get("statuses") or cfg.statuses)
    cfg.topics = list(raw.get("topics") or [])
    cfg.topic_aliases = {str(k).lower(): v for k, v in (raw.get("topic_aliases") or {}).items()}
    cfg.venue_aliases = {str(k).lower(): v for k, v in (raw.get("venue_aliases") or {}).items()}
    cfg.notion = dict(raw.get("notion") or {})
    return cfg


def env_value(cfg: Config, key: str) -> str:
    if os.environ.get(key):
        return os.environ[key]
    env = cfg.root / ".env"
    if env.is_file():
        for line in env.read_text(encoding="utf-8").splitlines():
            name, sep, value = line.strip().partition("=")
            if sep and name.strip() == key:
                return value.strip().strip("\"'")
    return ""
