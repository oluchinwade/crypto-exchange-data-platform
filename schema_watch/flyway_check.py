"""Flyway path: alert when the source database has new or edited migrations.

Reads the source's flyway_schema_history (here, from the latest nightly extract in the raw
layer), compares it with the last version this check saw, and for every new migration
reports what it changes, whether that is breaking, and which dbt models, tests and
exposures sit downstream. An applied migration whose checksum changed is also an alert:
someone edited history.

Alerts go to Slack when SLACK_WEBHOOK_URL is set, and always to the log and to
ops.schema_change_alerts (shown on the data health page).

    uv run python -m schema_watch.flyway_check [--fail-on-breaking]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request

import duckdb

from common.settings import ROOT, warehouse_path

from .migrations import downstream, load_manifest, parse

MIGRATIONS = ROOT / "source_db" / "migrations"


def ensure_tables(con) -> None:
    con.execute("create schema if not exists ops")
    con.execute("""create table if not exists ops.flyway_seen (
        version integer primary key, script varchar, checksum bigint,
        first_seen_at timestamptz default current_timestamp)""")
    con.execute("""create table if not exists ops.schema_change_alerts (
        detected_at timestamptz default current_timestamp, version integer, script varchar,
        severity varchar, summary varchar, details json)""")


def current_history(con) -> list[tuple]:
    exists = con.execute("select count(*) from information_schema.tables where "
                         "table_schema = 'raw' and table_name = 'oltp__flyway_schema_history'"
                         ).fetchone()[0]
    if not exists:
        return []
    return con.execute("""
        select cast(version as integer), script, cast(checksum as bigint)
        from raw.oltp__flyway_schema_history
        where _batch_id = (select max(_batch_id) from raw.oltp__flyway_schema_history)
          and success = 't'
        order by 1""").fetchall()


def check(con, manifest: dict | None = None) -> list[dict]:
    ensure_tables(con)
    history = current_history(con)
    seen = {v: (s, c) for v, s, c in con.execute(
        "select version, script, checksum from ops.flyway_seen").fetchall()}
    if not seen:
        for v, s, c in history:
            con.execute("insert into ops.flyway_seen (version, script, checksum) values (?, ?, ?)",
                        [v, s, c])
        top = max((v for v, _, _ in history), default=None)
        print(f"Schema watch: baseline recorded at V{top} ({len(history)} migrations).")
        return []

    manifest = manifest or load_manifest()
    alerts = []
    for version, script, checksum in history:
        if version in seen:
            if seen[version][1] != checksum:
                alerts.append({"version": version, "script": script, "severity": "breaking",
                               "summary": f"V{version} was edited after it was applied "
                                          "(checksum changed)", "changes": []})
            continue
        path = MIGRATIONS / script
        changes = parse(path.read_text()) if path.exists() else []
        enriched = []
        for ch in changes:
            enriched.append({"kind": ch.kind, "table": ch.table, "column": ch.column,
                             "detail": ch.detail, "breaking": ch.breaking,
                             **downstream(manifest, ch.table)})
        breaking = any(c["breaking"] for c in enriched) or not path.exists()
        tables = sorted({c["table"] for c in enriched})
        summary = (f"V{version} {script}: " + "; ".join(c["detail"] for c in enriched)
                   if enriched else f"V{version} {script}: migration file not found in repo")
        alerts.append({"version": version, "script": script,
                       "severity": "breaking" if breaking else "additive",
                       "summary": summary, "tables": tables, "changes": enriched})
        con.execute("insert into ops.flyway_seen (version, script, checksum) values (?, ?, ?)",
                    [version, script, checksum])

    for a in alerts:
        con.execute("insert into ops.schema_change_alerts (version, script, severity, summary, "
                    "details) values (?, ?, ?, ?, ?)",
                    [a["version"], a["script"], a["severity"], a["summary"], json.dumps(a)])
        notify(a)
    if not alerts:
        print("Schema watch: no new migrations.")
    return alerts


def format_alert(a: dict) -> str:
    icon = ":rotating_light:" if a["severity"] == "breaking" else ":information_source:"
    lines = [f"{icon} *Source schema change ({a['severity']})*: {a['summary']}"]
    for c in a.get("changes", []):
        models = ", ".join(c["models"][:8]) + (" ..." if len(c["models"]) > 8 else "")
        lines.append(f"  - {c['table']}.{c['column'] or ''}: {c['detail']}. "
                     f"Downstream: {len(c['models'])} models ({models}), {c['tests']} tests"
                     + (f", exposures: {', '.join(c['exposures'])}" if c["exposures"] else ""))
    if a["severity"] == "breaking":
        lines.append("  Action: review, then add an approved rename or contract change in "
                     "loader/contracts.yml before the next load.")
    return "\n".join(lines)


def notify(alert: dict) -> None:
    text = format_alert(alert)
    print(text)
    url = os.environ.get("SLACK_WEBHOOK_URL")
    if url:
        req = urllib.request.Request(url, data=json.dumps({"text": text}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)  # noqa: S310 (URL comes from our own config)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--fail-on-breaking", action="store_true")
    args = p.parse_args()
    con = duckdb.connect(str(warehouse_path()))
    alerts = check(con)
    con.close()
    if args.fail_on_breaking and any(a["severity"] == "breaking" for a in alerts):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
