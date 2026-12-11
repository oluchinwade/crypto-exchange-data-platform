"""How values are written to files.

Different source systems write the same value in different ways. This module keeps each
system's habits in one place, because the timezone and number formats are themselves
deliberate data problems the platform has to handle.
"""

import csv
import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")


def decimal_text(d: Decimal) -> str:
    """Plain decimal text, never scientific notation (str(Decimal('1E-8')) is '1E-8')."""
    return format(d, "f")


def ts_postgres(t: datetime) -> str:
    """Postgres text output for timestamptz in a UTC session: '2026-09-03 10:15:22.123456+00'."""
    return t.strftime("%Y-%m-%d %H:%M:%S.%f") + "+00"


def ts_london_offset(t: datetime) -> str:
    """Legacy service: local London time with an explicit offset, seconds precision."""
    return t.astimezone(LONDON).replace(microsecond=0).isoformat()


def ts_london_naive(t: datetime) -> str:
    """KYC vendor: local London time with no offset at all (ambiguous around clock changes)."""
    return t.astimezone(LONDON).strftime("%Y-%m-%d %H:%M:%S")


def ts_utc_naive(t: datetime) -> str:
    """A DATETIME column: UTC wall-clock time with no zone (by the application's
    convention). Looks exactly like the KYC vendor's London time, which is the trap."""
    return t.strftime("%Y-%m-%d %H:%M:%S")


def ts_iso_z(t: datetime) -> str:
    """Debezium-style ISO 8601 in UTC with a Z suffix."""
    return t.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def cell(value, ts_format=ts_postgres) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "t" if value else "f"  # Postgres CSV output for booleans
    if isinstance(value, Decimal):
        return decimal_text(value)
    if isinstance(value, datetime):
        return ts_format(value)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def write_csv(path: Path, columns: list[str], rows: list[list[str]]) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
    return {"rows": len(rows), "sha256": sha256(path)}


def write_jsonl(path: Path, records: list[dict]) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, separators=(",", ":"), ensure_ascii=False) + "\n")
    return {"rows": len(records), "sha256": sha256(path)}


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
