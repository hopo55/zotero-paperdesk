"""Reading and writing `summary.md` notes."""
from __future__ import annotations

import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterator, List, Tuple

import yaml

from .config import Config
from .naming import venue_of, year_of

FRONTMATTER_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n", re.DOTALL)
DEFAULT_TEMPLATE = Path(__file__).parent / "data" / "note.md"


def read(path: Path) -> Tuple[Dict[str, Any], str]:
    """(frontmatter, full text). Frontmatter is {} when missing or unreadable."""
    text = path.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError:
        return {}, text
    return (data if isinstance(data, dict) else {}), text


def papers(cfg: Config, removed: bool = False) -> Iterator[Tuple[Path, Dict[str, Any], str]]:
    """Paper notes, either the live ones or the ones under `_removed/`."""
    for path in sorted(cfg.papers.rglob("summary.md")):
        if (cfg.removed in path.parents) != removed:
            continue
        fm, text = read(path)
        if fm.get("type") == "paper":
            yield path, fm, text


def set_value(text: str, key: str, value: Any) -> str:
    """Replace one frontmatter entry (including a list block) and keep everything else."""
    match = FRONTMATTER_RE.match(text)
    if not match:
        return text
    body = match.group(1)
    new = yaml.safe_dump({key: value}, allow_unicode=True, sort_keys=False, width=1000).rstrip("\n")
    block = re.compile(rf"^{re.escape(key)}\s*:[^\n]*(?:\n[ \t]*-[^\n]*|\n[ \t]+[^\n]*)*", re.MULTILINE)
    if block.search(body):
        body = block.sub(lambda _: new, body, count=1)
    else:
        body = body.rstrip() + "\n" + new
    return f"---\n{body}\n---\n" + text[match.end() :]


def stub(fm: Dict[str, Any]) -> Dict[str, Any]:
    """A note's frontmatter shaped like a CSL item, for duplicate detection."""
    year = fm.get("year")
    return {
        "DOI": fm.get("doi"),
        "title": fm.get("title"),
        "issued": {"date-parts": [[year]]} if year else {},
    }


def authors_of(item: Dict[str, Any]) -> List[str]:
    out = []
    for a in item.get("author") or []:
        name = a.get("literal") or ", ".join(x for x in (a.get("family"), a.get("given")) if x)
        if name:
            out.append(name)
    return out


def zotero_uri(item: Dict[str, Any], item_key: str = "") -> str:
    if not item_key:
        raw = str(item.get("id") or "")
        item_key = raw.rsplit("/items/", 1)[-1] if "/items/" in raw else ""
    return f"zotero://select/library/items/{item_key}" if item_key else ""


def bibliographic(cfg: Config, item: Dict[str, Any], item_key: str) -> Dict[str, Any]:
    year = year_of(item)
    return {
        "title": str(item.get("title") or "untitled"),
        "authors": authors_of(item),
        "venue": venue_of(item, cfg.venue_aliases)[0],
        "year": int(year) if year.isdigit() else None,
        "doi": item.get("DOI") or "",
        "url": item.get("URL") or "",
        "zotero": zotero_uri(item, item_key),
    }


def build(cfg: Config, item: Dict[str, Any], topics: List[str], pdf: str, item_key: str = "") -> str:
    """Fill the template's frontmatter and keep its body."""
    template = cfg.note_template or DEFAULT_TEMPLATE
    raw = template.read_text(encoding="utf-8")
    match = FRONTMATTER_RE.match(raw)
    if not match:
        sys.exit(f"{template} has no frontmatter")
    title = str(item.get("title") or "untitled")
    today = date.today().isoformat()
    # Quoted placeholders would otherwise break when the title contains quotes.
    head = match.group(1).replace("{{date}}", today).replace('"{{title}}"', "''")
    fm = yaml.safe_load(head) or {}
    fm.update(bibliographic(cfg, item, item_key))
    fm.update(
        type="paper",
        citekey=item.get("citekey") or item.get("id") or "",
        topics=topics,
        status=cfg.statuses[0],
        pdf=pdf,
        created=today,
        updated=today,
        notion_id="",
    )
    body = raw[match.end() :].replace("{{title}}", title).replace("{{date}}", today)
    if pdf:
        body = body.replace(f"# {title}", f"# {title}\n\nPDF: [[{pdf}]]", 1)
    head = yaml.safe_dump(fm, allow_unicode=True, sort_keys=False)
    return f"---\n{head}---\n{body}"
