"""Parse migration SQL into the tables and columns it changes, and classify each change.

Breaking changes (a rename, a drop, a type change) break queries that select the old
shape. Additive changes (a new nullable column, a new table) do not. The classification
decides whether the alert asks for action before the next load or is just information.
"""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

from common.settings import DBT_DIR

PATTERNS = [
    ("create_table", re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?(\w+)", re.I), False),
    ("rename_column", re.compile(
        r"alter\s+table\s+(\w+)\s+rename\s+column\s+(\w+)\s+to\s+(\w+)", re.I), True),
    ("drop_column", re.compile(r"alter\s+table\s+(\w+)\s+drop\s+column\s+(\w+)", re.I), True),
    ("change_type", re.compile(
        r"alter\s+table\s+(\w+)\s+alter\s+column\s+(\w+)\s+(?:set\s+data\s+)?type", re.I), True),
    ("set_not_null", re.compile(
        r"alter\s+table\s+(\w+)\s+alter\s+column\s+(\w+)\s+set\s+not\s+null", re.I), True),
    ("add_column", re.compile(r"alter\s+table\s+(\w+)\s+add\s+column\s+(\w+)", re.I), False),
    ("rename_table", re.compile(r"alter\s+table\s+(\w+)\s+rename\s+to\s+(\w+)", re.I), True),
    ("drop_table", re.compile(r"drop\s+table\s+(?:if\s+exists\s+)?(\w+)", re.I), True),
]


@dataclass
class Change:
    kind: str
    table: str
    column: str | None
    detail: str
    breaking: bool


def strip_comments(sql: str) -> str:
    sql = re.sub(r"--[^\n]*", "", sql)
    return re.sub(r"/\*.*?\*/", "", sql, flags=re.S)


def parse(sql: str) -> list[Change]:
    changes = []
    for statement in strip_comments(sql).split(";"):
        for kind, pattern, breaking in PATTERNS:
            m = pattern.search(statement)
            if not m:
                continue
            table = m.group(1).lower()
            column = m.group(2).lower() if m.lastindex and m.lastindex >= 2 else None
            if kind == "rename_column":
                detail = f"{m.group(2)} renamed to {m.group(3)}"
            elif kind == "add_column":
                not_null = re.search(r"not\s+null", statement, re.I) and not re.search(
                    r"default", statement, re.I)
                breaking = bool(not_null)
                suffix = " (NOT NULL without default)" if not_null else ""
                detail = f"new column {column}{suffix}"
            elif kind == "rename_table":
                detail, column = f"table renamed to {m.group(2)}", None
            else:
                detail = kind.replace("_", " ") + (f" {column}" if column else "")
            changes.append(Change(kind, table, column, detail, breaking))
            break
    return changes


def load_manifest() -> dict:
    path = DBT_DIR / "target" / "manifest.json"
    if not path.exists():
        raise SystemExit("dbt/target/manifest.json not found: run `dbt parse` first")
    return json.loads(path.read_text())


def downstream(manifest: dict, table: str) -> dict:
    """Map a source table to its dbt source node and every model, test and exposure that
    depends on it, using dbt's own lineage graph."""
    source_ids = [uid for uid, s in manifest["sources"].items()
                  if s["identifier"] in (f"oltp__{table}", table)]
    seen, frontier = set(), list(source_ids)
    while frontier:
        node = frontier.pop()
        for child in manifest["child_map"].get(node, []):
            if child not in seen:
                seen.add(child)
                frontier.append(child)
    models = sorted(manifest["nodes"][n]["name"] for n in seen
                    if n.startswith(("model.", "snapshot.")))
    exposures = sorted(manifest["exposures"][n]["name"] for n in seen if n.startswith("exposure."))
    tests = sum(1 for n in seen if n.startswith("test."))
    return {"sources": [manifest["sources"][s]["source_name"] + "." + manifest["sources"][s]["name"]
                        for s in source_ids],
            "models": models, "exposures": exposures, "tests": tests}


def describe(path: Path) -> list[dict]:
    return [asdict(c) for c in parse(path.read_text())]
