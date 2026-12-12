"""`paperdesk` command line."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

import requests

from . import __version__, config, importer, notes, notion, zotero


def init(vault: str) -> int:
    root = Path(vault or ".").expanduser().resolve()
    target = root / config.CONFIG_NAME
    if target.exists():
        print(f"{target} already exists")
        return 1
    root.mkdir(parents=True, exist_ok=True)
    target.write_text(config.EXAMPLE, encoding="utf-8")
    print(f"wrote {target}\nnext: paperdesk check")
    return 0


def check(cfg: config.Config) -> int:
    """Report what works. Changes nothing."""
    ok = True
    try:
        zotero.rpc("item.search", ["zzq"])
        print("ok  Zotero + Better BibTeX")
    except (SystemExit, RuntimeError) as exc:
        print(f"x   {exc}")
        ok = False
    print("ok  Zotero Local API (tags)" if zotero.load_meta()
          else "!   Zotero Local API is off or the library is empty: topics stay empty")
    if cfg.notion.get("papers_data_source"):
        try:
            _, _, names, schema, _ = notion.connect(cfg)
            absent = [names[k] for k in ("topic", "venue", "year", "status") if names[k] not in schema]
            print("ok  Notion" + (f" (optional properties not present: {', '.join(absent)})" if absent else ""))
        except (notion.NotionError, requests.RequestException) as exc:
            print(f"x   Notion: {exc}")
            ok = False
    else:
        print("-   Notion not configured (optional)")
    return 0 if ok else 1


def validate(cfg: config.Config) -> int:
    errors: List[str] = []
    warnings: List[str] = []
    seen = {}
    total = 0
    for path in sorted(cfg.papers.rglob("summary.md")):
        total += 1
        fm, _ = notes.read(path)
        where = path.parent.name
        if fm.get("type") != "paper":
            errors.append(f"{where}: missing or unreadable frontmatter, or type is not 'paper'")
            continue
        citekey = str(fm.get("citekey") or "")
        if not citekey:
            errors.append(f"{where}: no citekey")
        elif citekey in seen and cfg.removed not in path.parents:
            errors.append(f"{where}: citekey {citekey} is also used by {seen[citekey]}")
        elif cfg.removed not in path.parents:
            seen[citekey] = where
        if fm.get("status") and fm["status"] not in cfg.statuses:
            errors.append(f"{where}: status {fm['status']!r} is not one of {cfg.statuses}")
        for topic in fm.get("topics") or []:
            if cfg.topics and topic not in cfg.topics:
                errors.append(f"{where}: unknown topic {topic!r}")
        pdf = str(fm.get("pdf") or "")
        if not pdf:
            warnings.append(f"{where}: no PDF")
        elif not (path.parent / pdf).is_file():
            errors.append(f"{where}: PDF {pdf!r} is missing")
    for line in warnings:
        print(f"  ~ {line}")
    for line in errors:
        print(f"  x {line}")
    print(f"{total} notes, {len(errors)} errors, {len(warnings)} warnings")
    return 1 if errors else 0


def main(argv: List[str] = None) -> int:
    parser = argparse.ArgumentParser(prog="paperdesk", description="One folder per paper, from Zotero.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--vault", help="vault root (default: nearest folder with paperdesk.yaml)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="write paperdesk.yaml")
    sub.add_parser("check", help="test the Zotero and Notion connections")
    imp = sub.add_parser("import", help="create folders for new papers")
    imp.add_argument("--dry-run", action="store_true")
    imp.add_argument("--all", action="store_true", help="also recreate papers you deleted from the vault")
    imp.add_argument("--prune", action="store_true", help="move papers that left Zotero to _removed/")
    imp.add_argument("--force", action="store_true", help="skip the mass-removal safety stop")
    sub.add_parser("validate", help="check the notes")
    syn = sub.add_parser("sync", help="update the Notion index")
    syn.add_argument("--dry-run", action="store_true")
    syn.add_argument("--archive-orphans", action="store_true", help="archive rows whose note is gone")
    args = parser.parse_args(argv)

    if args.command == "init":
        return init(args.vault)
    cfg = config.load(args.vault)
    if args.command == "check":
        return check(cfg)
    if args.command == "import":
        return importer.run(cfg, args.dry_run, args.all, args.prune, args.force)
    if args.command == "validate":
        return validate(cfg)
    try:
        return notion.sync(cfg, args.dry_run, args.archive_orphans)
    except (notion.NotionError, requests.RequestException) as exc:
        print(f"Notion: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
