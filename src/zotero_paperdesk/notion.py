"""One-way index: vault -> Notion. Note bodies are never uploaded.

Bibliographic properties are left alone on existing rows (Notero or you may own
them). Only the citekey, path, topics, venue and year are updated.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

import requests

from . import notes
from .config import DEFAULT_PROPERTIES, Config, env_value

API = "https://api.notion.com/v1"
VERSION = "2025-09-03"


class NotionError(RuntimeError):
    pass


class Notion:
    def __init__(self, token: str) -> None:
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"Bearer {token}", "Notion-Version": VERSION})

    def request(self, method: str, path: str, **kwargs: Any) -> Dict[str, Any]:
        response = self.session.request(method, f"{API}{path}", timeout=30, **kwargs)
        if response.status_code >= 400:
            raise NotionError(f"{method} {path} -> {response.status_code}: {response.text[:300]}")
        return response.json()

    def schema(self, ds: str) -> Dict[str, str]:
        props = self.request("GET", f"/data_sources/{ds}").get("properties", {})
        return {name: p.get("type", "") for name, p in props.items()}

    def query(self, ds: str) -> List[Dict[str, Any]]:
        results, body = [], {}
        while True:
            data = self.request("POST", f"/data_sources/{ds}/query", json=body)
            results += data.get("results", [])
            if not data.get("has_more"):
                return results
            body = {"start_cursor": data["next_cursor"]}

    def create(self, ds: str, props: Dict) -> Dict[str, Any]:
        parent = {"type": "data_source_id", "data_source_id": ds}
        return self.request("POST", "/pages", json={"parent": parent, "properties": props})

    def update(self, page: str, **body: Any) -> None:
        self.request("PATCH", f"/pages/{page}", json=body)


def text_of(page: Dict, prop: str) -> str:
    value = page.get("properties", {}).get(prop, {})
    parts = value.get(value.get("type", "rich_text")) or []
    return "".join(p.get("plain_text", "") for p in parts).strip() if isinstance(parts, list) else ""


def rich(value: str) -> Dict:
    return {"rich_text": [{"text": {"content": value}}]}


def connect(cfg: Config):
    """(client, data source id, property names, schema, title property)."""
    ds = cfg.notion.get("papers_data_source")
    token = env_value(cfg, "NOTION_TOKEN")
    if not ds or not token:
        raise NotionError("set notion.papers_data_source in paperdesk.yaml and NOTION_TOKEN")
    client = Notion(token)
    names = {**DEFAULT_PROPERTIES, **(cfg.notion.get("properties") or {})}
    schema = client.schema(ds)
    missing = [f"{names[k]} (text)" for k in ("citekey", "path") if schema.get(names[k]) != "rich_text"]
    if missing:
        raise NotionError("the Notion database needs these properties: " + ", ".join(missing))
    title = next(n for n, t in schema.items() if t == "title")
    return client, ds, names, schema, title


def sync(cfg: Config, dry_run: bool, archive_orphans: bool) -> int:
    client, ds, names, schema, title_prop = connect(cfg)

    def has(key: str, kind: str) -> bool:
        return schema.get(names[key]) == kind

    topic_ids: Dict[str, str] = {}
    topics_ds = cfg.notion.get("topics_data_source")
    if topics_ds and has("topic", "relation"):
        for page in client.query(topics_ds):
            prop = next(n for n, v in page["properties"].items() if v.get("type") == "title")
            topic_ids[text_of(page, prop)] = page["id"]

    rows = client.query(ds)
    by_citekey = {text_of(p, names["citekey"]): p["id"] for p in rows if text_of(p, names["citekey"])}
    row_ids = {p["id"] for p in rows}
    created = updated = 0
    synced = set()  # rows written by this run are never orphans

    for path, fm, text in notes.papers(cfg):
        citekey = str(fm.get("citekey") or "").strip()
        if not citekey:
            print(f"  x {path.parent.name}: no citekey")
            continue
        relative = path.relative_to(cfg.root).as_posix()
        props: Dict[str, Any] = {names["path"]: rich(relative)}
        topics = fm.get("topics") or []
        if topic_ids:
            unknown = [t for t in topics if t not in topic_ids]
            if unknown:
                print(f"  ! {path.parent.name}: topics not in Notion: {unknown}")
            props[names["topic"]] = {"relation": [{"id": topic_ids[t]} for t in topics if t in topic_ids]}
        elif has("topic", "multi_select"):
            props[names["topic"]] = {"multi_select": [{"name": str(t)} for t in topics]}
        if fm.get("venue") and has("venue", "select"):
            props[names["venue"]] = {"select": {"name": str(fm["venue"]).replace(",", " ")}}
        if str(fm.get("year") or "").isdigit() and has("year", "number"):
            props[names["year"]] = {"number": int(fm["year"])}

        # A row the user deleted in Notion is no longer returned by the query.
        page = str(fm.get("notion_id") or "")
        page = page if page in row_ids else by_citekey.get(citekey)
        synced.add(page)
        print(f"  {'update' if page else 'create'} {path.parent.name[:60]}")
        if dry_run:
            continue
        if page:
            client.update(page, properties=props)
            updated += 1
        else:
            props[title_prop] = {"title": [{"text": {"content": str(fm.get("title") or citekey)}}]}
            props[names["citekey"]] = rich(citekey)
            if fm.get("status") and has("status", "select"):
                props[names["status"]] = {"select": {"name": str(fm["status"])}}
            page = client.create(ds, props)["id"]
            created += 1
        if fm.get("notion_id") != page:
            path.write_text(notes.set_value(text, "notion_id", page), encoding="utf-8")

    archived = 0
    # Papers that `import --prune` moved to _removed/.
    for path, fm, text in notes.papers(cfg, removed=True):
        page = by_citekey.get(str(fm.get("citekey") or ""))
        if fm.get("notion_archived") or not page:
            continue
        print(f"  archive {path.parent.name[:60]}")
        archived += 1
        if not dry_run:
            client.update(page, archived=True)
            path.write_text(notes.set_value(text, "notion_archived", date.today().isoformat()), encoding="utf-8")

    if archive_orphans:
        archived += _archive_orphans(cfg, client, [r for r in rows if r["id"] not in synced], names, dry_run)

    print(("dry run, nothing written: " if dry_run else "done: ")
          + f"created {created}, updated {updated}, archived {archived}")
    return 0


def _archive_orphans(cfg: Config, client: Notion, rows: List[Dict], names: Dict, dry_run: bool) -> int:
    """Archive rows whose note is gone. Opt-in, because a wrong --vault would match everything."""
    live = list(notes.papers(cfg))
    if not live:
        print("  ! no paper notes in this vault, not archiving anything")
        return 0
    keys = {str(fm.get("citekey")) for _, fm, _ in live}
    paths = {p.relative_to(cfg.root).as_posix() for p, _, _ in live}
    prefix = cfg.papers.relative_to(cfg.root).as_posix() + "/"
    count = 0
    for page in rows:
        path = text_of(page, names["path"])
        # Rows without a path under the papers folder were not made by this tool.
        if not path.startswith(prefix) or path.startswith(prefix + "_removed/"):
            continue
        if path in paths or text_of(page, names["citekey"]) in keys:
            continue
        print(f"  archive orphan row {path[:60]}")
        count += 1
        if not dry_run:
            client.update(page["id"], archived=True)
    return count
