"""Read-only access to a running Zotero (Better BibTeX JSON-RPC and the Local API)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from .config import Config

BASE = "http://127.0.0.1:23119"
RPC_URL = f"{BASE}/better-bibtex/json-rpc"
LOCAL_API = f"{BASE}/api/users/0"
HEADERS = {"Zotero-API-Version": "3"}


def rpc(method: str, params: Any) -> Any:
    body = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
    try:
        data = requests.post(RPC_URL, json=body, timeout=30).json()
    except (requests.RequestException, ValueError):
        sys.exit("Cannot reach Zotero. Start it and check that Better BibTeX is installed.")
    if "error" in data:
        raise RuntimeError(f"{method}: {data['error']}")
    return data.get("result")


def search_library() -> List[Dict[str, Any]]:
    """Best effort: union of a few broad searches. The auto-export file is exact."""
    merged: Dict[str, Dict[str, Any]] = {}
    for probe in ("a", "e", "i", "o", "u", "1", "2", "0"):
        try:
            for item in rpc("item.search", [probe]) or []:
                key = item.get("citekey") or item.get("id")
                if key:
                    merged[key] = item
        except RuntimeError as exc:
            print(f"  ! search {probe!r} failed, skipping: {exc}")
    return sorted(merged.values(), key=lambda i: str(i.get("citekey") or ""))


def load_library(cfg: Config) -> List[Dict[str, Any]]:
    if cfg.export_file:
        if not cfg.export_file.is_file():
            sys.exit(f"export_file not found: {cfg.export_file}")
        data = json.loads(cfg.export_file.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else data.get("items", [])
    return search_library()


def _all(endpoint: str) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    while True:
        resp = requests.get(
            f"{LOCAL_API}/{endpoint}",
            params={"limit": 100, "start": len(rows)},
            headers=HEADERS,
            timeout=20,
        )
        resp.raise_for_status()
        page = resp.json()
        rows.extend(page)
        if len(page) < 100:
            return rows


def load_meta() -> Dict[str, Dict[str, Any]]:
    """citekey -> {tags, collections, key}. Empty if the Local API is off.

    Tags and item keys are not part of CSL JSON, so they need the Local API.
    """
    try:
        items = _all("items")
        collections = {
            c["data"]["key"]: c["data"]["name"] for c in _all("collections") if c.get("data")
        }
    except (requests.RequestException, ValueError, KeyError):
        return {}
    by_key: Dict[str, Dict[str, Any]] = {}
    for row in items:
        data = row.get("data", {})
        key = data.get("key")
        if not key or data.get("parentItem"):
            continue  # attachments and child notes
        by_key[key] = {
            "key": key,
            "tags": [t["tag"] for t in data.get("tags", []) if t.get("tag")],
            "collections": [collections[c] for c in data.get("collections", []) if c in collections],
        }
    if not by_key:
        return {}
    mapping = rpc("item.citationkey", [list(by_key)]) or {}
    return {ck: by_key[k] for k, ck in mapping.items() if k in by_key and ck}


def find_pdf(citekey: str) -> Optional[Path]:
    try:
        attachments = rpc("item.attachments", [citekey]) or []
    except RuntimeError:
        return None
    for att in attachments:
        path = att.get("path") or ""
        if path.lower().endswith(".pdf") and Path(path).is_file():
            return Path(path)
    return None
