"""Zotero -> one folder per paper.

PDFs are copied, so Zotero keeps its own file and neither side can break the
other. Note bodies are never overwritten.
"""
from __future__ import annotations

import json
import os
import shutil
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Tuple

from . import notes, zotero
from .config import Config
from .naming import (
    dedup_keys,
    folder_name,
    match_topics,
    normalized_title,
    topics_from_title,
    unique_dir,
    year_of,
)

Items = List[Dict[str, Any]]
Meta = Dict[str, Dict[str, Any]]


def citekey_of(item: Dict[str, Any]) -> str:
    return str(item.get("citekey") or item.get("id") or "")


def copy_pdf(src: Path, dst: Path) -> bool:
    """Copy via a temporary name so that a failed copy leaves nothing behind.

    Cloud-only files (OneDrive, iCloud) can fail halfway and leave an empty
    file that later runs would mistake for a finished PDF.
    """
    tmp = dst.with_name(f".{dst.name}.part")
    try:
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        return True
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        print(f"  ! PDF copy failed ({exc.strerror}), will retry next run: {src}")
        return False


def seen_file(cfg: Config) -> Path:
    return cfg.state_dir / "seen.json"


def load_seen(cfg: Config) -> set:
    path = seen_file(cfg)
    return set(json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else set()


def save_seen(cfg: Config, seen: set) -> None:
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    seen_file(cfg).write_text(json.dumps(sorted(seen), indent=1) + "\n", encoding="utf-8")


def reconnect(cfg: Config, items: Items, meta: Meta, dry_run: bool) -> int:
    """A paper removed from Zotero and added again gets a new citekey. Relink its note.

    Only when the old citekey is gone and exactly one candidate matches.
    """
    live = {citekey_of(i): i for i in items if citekey_of(i)}
    found = list(notes.papers(cfg))
    taken = {str(fm.get("citekey") or "") for _, fm, _ in found}
    plans: List[Tuple[Path, Dict, str, str]] = []
    for path, fm, text in found:
        if str(fm.get("citekey") or "") in live:
            continue
        doi = str(fm.get("doi") or "").strip().lower()
        title = normalized_title(fm.get("title"))
        candidates = []
        for ck, item in live.items():
            other = str(item.get("DOI") or "").strip().lower()
            if doi and other and doi != other:
                continue
            same_title = (
                title
                and title == normalized_title(item.get("title"))
                and str(fm.get("year")) == year_of(item)
            )
            if (doi and doi == other) or same_title:
                candidates.append(ck)
        if len(candidates) == 1 and candidates[0] not in taken and meta.get(candidates[0], {}).get("key"):
            plans.append((path, fm, text, candidates[0]))

    targets = [p[3] for p in plans]
    count = 0
    for path, fm, text, ck in plans:
        if targets.count(ck) != 1:
            continue
        print(f"  relink {fm.get('citekey')} -> {ck}")
        count += 1
        if dry_run:
            continue
        changes = notes.bibliographic(cfg, live[ck], meta[ck]["key"])
        changes.update(citekey=ck, updated=date.today().isoformat())
        for key, value in changes.items():
            text = notes.set_value(text, key, value)
        path.write_text(text, encoding="utf-8")
    return count


def create(cfg: Config, items: Items, meta: Meta, seen: set, dry_run: bool) -> Dict[str, int]:
    already, dupes = set(), {}
    for path, fm, _ in notes.papers(cfg):
        already.add(str(fm.get("citekey")))
        for key in dedup_keys(notes.stub(fm)):
            dupes.setdefault(key, path.parent.name)

    stats = {"created": 0, "skipped": 0, "duplicates": 0, "no_pdf": 0}
    for item in items:
        ck = citekey_of(item)
        if not ck or ck in seen or ck in already:
            stats["skipped"] += 1
            continue
        hit = next((dupes[k] for k in dedup_keys(item) if k in dupes), None)
        if hit:
            print(f"  = duplicate, skipped: {ck} (already in {hit})")
            seen.add(ck)
            stats["duplicates"] += 1
            continue

        name, venue_sure = folder_name(item, cfg.venue_aliases)
        info = meta.get(ck, {})
        tags = list(info.get("tags", [])) + list(info.get("collections", []))
        topics, unknown = match_topics(tags, cfg.topics, cfg.topic_aliases)
        # Without tags from Zotero, leave topics empty so a later run can fill them.
        if meta:
            topics += [t for t in topics_from_title(str(item.get("title") or ""), cfg.topics) if t not in topics]

        source = zotero.find_pdf(ck)
        flags = [] if venue_sure else ["venue guessed"]
        if not source:
            flags.append("no PDF")
        if unknown and cfg.topics:
            flags.append(f"unknown tags {unknown}")
        print(f"  + {name}" + (f"  [{'; '.join(flags)}]" if flags else ""))
        stats["created"] += 1
        if dry_run:
            for key in dedup_keys(item):
                dupes.setdefault(key, name)
            continue

        folder = unique_dir(cfg.papers / name)
        folder.mkdir(parents=True)
        # A folder without a note would be recreated as `-2`, `-3`, ... on every run.
        try:
            pdf = f"{folder.name}.pdf" if source else ""
            if source and not copy_pdf(source, folder / pdf):
                pdf = ""
            stats["no_pdf"] += not pdf
            (folder / "summary.md").write_text(
                notes.build(cfg, item, topics, pdf, info.get("key", "")), encoding="utf-8"
            )
        except BaseException:
            shutil.rmtree(folder, ignore_errors=True)
            raise
        for key in dedup_keys(item):
            dupes.setdefault(key, folder.name)
        seen.add(ck)
    return stats


def backfill_pdfs(cfg: Config, items: Items, dry_run: bool) -> int:
    """Fill in PDFs that arrived later, possibly on another copy of the same paper."""
    by_key: Dict[str, List[str]] = {}
    for item in items:
        for key in dedup_keys(item):
            by_key.setdefault(key, []).append(citekey_of(item))
    count = 0
    for path, fm, text in notes.papers(cfg):
        current = str(fm.get("pdf") or "").strip()
        if current and (path.parent / current).is_file():
            continue
        candidates = [str(fm.get("citekey") or "")]
        for key in dedup_keys(notes.stub(fm)):
            candidates += [c for c in by_key.get(key, []) if c not in candidates]
        source = next((p for c in candidates if c and (p := zotero.find_pdf(c))), None)
        if not source:
            continue
        target = f"{path.parent.name}.pdf"
        print(f"  pdf    {path.parent.name[:60]}")
        if not dry_run:
            if not copy_pdf(source, path.parent / target):
                continue
            path.write_text(notes.set_value(text, "pdf", target), encoding="utf-8")
        count += 1
    return count


def backfill_topics(cfg: Config, meta: Meta, dry_run: bool) -> int:
    """Fill empty `topics` only, so topics you removed by hand stay removed."""
    if not cfg.topics or not meta:
        return 0
    count = 0
    for path, fm, text in notes.papers(cfg):
        if fm.get("topics"):
            continue
        info = meta.get(str(fm.get("citekey") or ""), {})
        tags = list(info.get("tags", [])) + list(info.get("collections", []))
        topics, _ = match_topics(tags, cfg.topics, cfg.topic_aliases)
        topics += [t for t in topics_from_title(str(fm.get("title") or ""), cfg.topics) if t not in topics]
        if not topics:
            continue
        print(f"  topics {path.parent.name[:45]} -> {topics}")
        count += 1
        if not dry_run:
            path.write_text(notes.set_value(text, "topics", topics), encoding="utf-8")
    return count


def find_orphans(cfg: Config, items: Items) -> List[Path]:
    live = {citekey_of(i) for i in items}
    live_keys = {k for i in items for k in dedup_keys(i)}
    return [
        path.parent
        for path, fm, _ in notes.papers(cfg)
        if str(fm.get("citekey") or "") not in live
        and not any(k in live_keys for k in dedup_keys(notes.stub(fm)))
    ]


def prune(cfg: Config, items: Items, dry_run: bool, force: bool = False) -> int:
    """Move papers that left Zotero into `_removed/`. Never deletes."""
    orphans = find_orphans(cfg, items)
    if not orphans:
        return 0
    total = sum(1 for _ in notes.papers(cfg))
    # A half-written export would make the whole library look deleted.
    suspicious = not items or len(orphans) >= total or (total >= 6 and len(orphans) > total / 2)
    if suspicious and not force:
        print(f"  ! {len(orphans)} of {total} papers look removed. Stopping; use --force if that is right.")
        return 0
    for folder in orphans:
        print(f"  removed {folder.name[:60]}")
        if dry_run:
            continue
        cfg.removed.mkdir(parents=True, exist_ok=True)
        target = unique_dir(cfg.removed / folder.name)
        shutil.move(str(folder), str(target))
        note = target / "summary.md"
        text = notes.set_value(note.read_text(encoding="utf-8"), "zotero_removed", date.today().isoformat())
        note.write_text(text, encoding="utf-8")
    return len(orphans)


def run(cfg: Config, dry_run: bool, everything: bool, do_prune: bool, force: bool) -> int:
    items = zotero.load_library(cfg)
    meta = zotero.load_meta()
    print(f"{len(items)} items in the library")
    if not meta:
        print("! Zotero Local API is off: tags are not read.\n"
              "  Zotero > Settings > Advanced > Allow other applications on this computer...")
    if not dry_run:
        cfg.papers.mkdir(parents=True, exist_ok=True)
    reconnect(cfg, items, meta, dry_run)
    seen = set() if everything else load_seen(cfg)
    stats = create(cfg, items, meta, seen, dry_run)
    if do_prune:
        prune(cfg, items, dry_run, force)
    else:
        orphans = find_orphans(cfg, items)
        if orphans:
            print(f"  {len(orphans)} paper(s) left Zotero. `--prune` moves them to _removed/.")
    stats["pdfs_added"] = backfill_pdfs(cfg, items, dry_run)
    stats["topics_added"] = backfill_topics(cfg, meta, dry_run)
    if not dry_run:
        save_seen(cfg, seen | load_seen(cfg))
    print(("dry run, nothing written: " if dry_run else "done: ")
          + ", ".join(f"{k.replace('_', ' ')} {v}" for k, v in stats.items()))
    return 0
