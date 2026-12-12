"""Folder names (`<year>-<venue>-<title>`), topic matching and duplicate detection."""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Tuple

TITLE_MAX = 60
# Characters forbidden by file systems, plus those that break Obsidian wikilinks.
BAD_CHARS = re.compile(r'[/\\:*?"<>|#^\[\]\x00-\x1f]')
STOPWORDS = {"of", "and", "the", "on", "for", "in", "a", "an", "to"}
VENUES: Dict[str, str] = json.loads(
    (Path(__file__).parent / "data" / "venues.json").read_text(encoding="utf-8")
)


def sanitize(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text))
    return re.sub(r"\s+", " ", BAD_CHARS.sub(" ", text)).strip(" .")


def truncate(text: str, limit: int = TITLE_MAX) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    if " " in cut[limit // 2 :]:
        cut = cut.rsplit(" ", 1)[0]
    return cut.strip(" .,-")


def year_of(item: Dict[str, Any]) -> str:
    parts = (item.get("issued") or {}).get("date-parts") or []
    if parts and parts[0] and parts[0][0]:
        return str(parts[0][0])
    return "n.d."


def venue_of(item: Dict[str, Any], extra: Dict[str, str] = None) -> Tuple[str, bool]:
    """Return (venue, is_certain).

    Priority: Short Title (if it is not just the title cut short), journal
    abbreviation, alias table, initials of the full name, arXiv.
    """
    short = sanitize(item.get("title-short") or "")
    title = sanitize(item.get("title") or "")
    if short and not (title and title.lower().startswith(short.lower()[:20])):
        return truncate(short, 24), True

    abbrev = sanitize(item.get("journalAbbreviation") or "")
    if abbrev:
        return truncate(abbrev, 24), True

    aliases = {**(extra or {}), **{k: v for k, v in VENUES.items() if k not in (extra or {})}}
    for key in ("container-title", "event-title", "publisher"):
        value = sanitize(item.get(key) or "")
        if not value:
            continue
        low = value.lower()
        for needle, code in aliases.items():
            if needle in low:
                return code, True
        words = [w for w in value.split() if w.lower() not in STOPWORDS and w[0].isalnum()]
        # A one-word name ("Sensors") must not collapse to a single letter.
        if len(words) < 2:
            return truncate(words[0] if words else value, 24), False
        initials = "".join(w[0] for w in words).upper()
        return (initials[:8] or truncate(value, 24)), False

    if "arxiv" in f"{item.get('URL') or ''} {item.get('DOI') or ''}".lower():
        return "arXiv", True
    return "UNK", False


def folder_name(item: Dict[str, Any], extra: Dict[str, str] = None) -> Tuple[str, bool]:
    venue, sure = venue_of(item, extra)
    title = truncate(sanitize(item.get("title") or "untitled"))
    return sanitize(f"{year_of(item)}-{venue}-{title}"), sure


def unique_dir(base: Path) -> Path:
    if not base.exists():
        return base
    for n in range(2, 100):
        candidate = base.with_name(f"{base.name}-{n}")
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"cannot find a free folder name for {base.name}")


def match_topics(tags: List[str], known: List[str], aliases: Dict[str, str]) -> Tuple[List[str], List[str]]:
    """Exact, then case-insensitive, then alias. Unknown tags never create topics."""
    lower = {k.lower(): k for k in known}
    matched, dropped = [], []
    for tag in tags:
        t = tag.strip()
        hit = t if t in known else lower.get(t.lower())
        if not hit and aliases.get(t.lower()) in known:
            hit = aliases[t.lower()]
        if not hit:
            dropped.append(tag)
        elif hit not in matched:
            matched.append(hit)
    return matched, dropped


def topics_from_title(title: str, known: List[str]) -> List[str]:
    """A topic whose whole name appears in the title. Short names are skipped."""

    def norm(s):
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()

    haystack = f" {norm(title)} "
    return [k for k in known if len(k) > 3 and norm(k) and f" {norm(k)} " in haystack]


def normalized_title(title: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(title or "").lower())


def dedup_keys(item: Dict[str, Any]) -> List[str]:
    """Zotero duplicates get different citekeys, so compare DOI and title+year."""
    keys = []
    doi = str(item.get("DOI") or "").strip().lower()
    if doi:
        keys.append(f"doi:{doi}")
    title = normalized_title(item.get("title"))
    if title:
        keys.append(f"ty:{title[:80]}|{year_of(item)}")
    return keys
