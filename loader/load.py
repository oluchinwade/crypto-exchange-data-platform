"""Load seed files into the raw layer of the warehouse.

Rules every load follows:

* Land everything as text, plus load metadata (_batch_id, _source_file, _file_sha256,
  _row_number, _loaded_at, _load_id). Types are applied in staging, so an upstream type
  change can never break a load.
* Validate before loading. OLTP files must match their control file (row count and
  SHA-256) and their schema contract. If any file in a batch fails, nothing from that
  batch is loaded: the tables in one extract must stay consistent with each other.
* Idempotent. A file already loaded with the same checksum is skipped. A file re-delivered
  with different content replaces the rows from the earlier delivery. Re-running a load
  never duplicates data.
* Every attempt is written to raw._load_log, and every schema change to raw._schema_changes.
"""

import csv
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import yaml

from privacy.erase import reapply_all

CONTRACTS = yaml.safe_load((Path(__file__).parent / "contracts.yml").read_text())["oltp"]

# Event files are landed per received day: each night loads the days it has not seen.
# Market data, partner share and CRM arrive with the first night in this demo.
EVENT_WINDOWS = {"batch_001": ("0000-00-00", "2026-11-30"),
                 "batch_002": ("2026-11-30", "2026-12-01")}


class LoadError(RuntimeError):
    pass


@dataclass
class Summary:
    batch_id: str
    loaded: list = field(default_factory=list)
    skipped: list = field(default_factory=list)
    reloaded: list = field(default_factory=list)
    schema_changes: list = field(default_factory=list)
    erasures_reapplied: int = 0

    def rows(self) -> int:
        return sum(n for _, n in self.loaded + self.reloaded)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def q(value: str) -> str:
    """Quote a string literal for SQL."""
    return "'" + str(value).replace("'", "''") + "'"


def header(path: Path) -> list[str]:
    with path.open(newline="", encoding="utf-8") as fh:
        return next(csv.reader(fh))


class Loader:
    def __init__(self, con: duckdb.DuckDBPyConnection, seeds_dir: Path):
        self.con = con
        self.seeds = seeds_dir
        self._ensure_metadata_tables()

    def _ensure_metadata_tables(self) -> None:
        self.con.execute("create schema if not exists raw")
        self.con.execute("""
            create table if not exists raw._load_log (
                load_id varchar, batch_id varchar, raw_table varchar, file_path varchar,
                file_sha256 varchar, rows_expected bigint, rows_loaded bigint,
                status varchar, reason varchar, loaded_at timestamptz default current_timestamp
            )""")
        self.con.execute("""
            create table if not exists raw._batches (
                batch_id varchar primary key, source_system varchar,
                window_start timestamptz, extracted_through timestamptz,
                extract_completed_at timestamptz,
                loaded_at timestamptz default current_timestamp
            )""")
        self.con.execute("""
            create table if not exists raw._schema_changes (
                batch_id varchar, raw_table varchar, column_name varchar,
                change_type varchar, detail varchar,
                detected_at timestamptz default current_timestamp
            )""")

    # ------------------------------------------------------------ batches
    def load_night(self, batch_id: str) -> Summary:
        summary = Summary(batch_id)
        self._load_oltp(batch_id, summary)
        for path, table, kind in self._other_files(batch_id):
            self._load_file(table, path, kind, batch_id, summary)
        # Erasures are re-applied after every load, so a reloaded file can never bring
        # an erased customer's personal data back.
        summary.erasures_reapplied = reapply_all(self.con)
        return summary

    def _other_files(self, batch_id: str):
        lo, hi = EVENT_WINDOWS[batch_id]
        for p in sorted((self.seeds / "events").glob("received_date=*/events.jsonl")):
            received = p.parent.name.split("=", 1)[1]
            if lo <= received < hi:
                yield p, "events__product_events", "jsonl"
        first = batch_id == "batch_001"
        if first:
            yield self.seeds / "market/prices.csv", "market__prices", "csv"
            yield self.seeds / "market/fx_rates.csv", "market__fx_rates", "csv"
            yield self.seeds / "saas/crm_contacts.csv", "saas__crm_contacts", "csv"
            for p in sorted((self.seeds / "partner_share/settlements").glob("*/*.parquet")):
                yield p, "partner__settlements", "parquet"

    # --------------------------------------------------------------- OLTP
    def _load_oltp(self, batch_id: str, summary: Summary) -> None:
        folder = self.seeds / "oltp" / batch_id
        control_path = folder / "_batch.json"
        if not control_path.exists():
            raise LoadError(f"{batch_id}: control file _batch.json is missing")
        control = json.loads(control_path.read_text())

        problems, changes = [], []
        for name, meta in control["files"].items():
            path = folder / name
            if not path.exists():
                problems.append(f"{name}: listed in the control file but missing")
                continue
            if sha256(path) != meta["sha256"]:
                problems.append(f"{name}: checksum does not match the control file "
                                "(partial or corrupted delivery)")
                continue
            table = name.removesuffix(".csv")
            cols = header(path)
            contract_problems = self._check_contract(table, cols, batch_id, changes)
            problems += contract_problems or self._check_required(table, path, cols)
        if problems:
            for msg in problems:
                self._log(batch_id, None, str(folder), None, None, 0, "rejected", msg)
            raise LoadError(f"{batch_id} rejected, nothing loaded:\n  " + "\n  ".join(problems))

        # One transaction for the whole extract: all tables land together or none do.
        self.con.begin()
        try:
            for name, meta in control["files"].items():
                table = "oltp__" + name.removesuffix(".csv")
                self._load_file(table, folder / name, "csv", batch_id, summary,
                                expected_rows=meta["rows"], own_transaction=False)
            for change in changes:
                self._record_schema_change(*change)
            self.con.execute(
                "insert or ignore into raw._batches (batch_id, source_system, window_start, "
                "extracted_through, extract_completed_at) values (?, ?, ?, ?, ?)",
                [batch_id, control["source_system"], control["window_start"],
                 control["extracted_through"], control["extract_completed_at"]])
            self.con.commit()
        except Exception as exc:
            self.con.rollback()
            self._log(batch_id, None, str(folder), None, None, 0, "rejected", str(exc))
            raise
        summary.schema_changes.extend(changes)

    def _check_required(self, table, path: Path, cols: list[str]) -> list[str]:
        """Columns that are NOT NULL in the source database can only be empty in the file
        if the extract is corrupt (for example, shifted columns)."""
        contract = CONTRACTS[table]
        renames = contract.get("approved_renames", {})
        required = [renames.get(c, c) if c not in cols else c for c in contract.get("required", [])]
        required = [c for c in required if c in cols]
        if not required:
            return []
        checks = ", ".join(f'count(*) filter (where "{c}" is null or "{c}" = \'\') as "{c}"'
                           for c in required)
        cur = self.con.execute(f"select {checks} from {self._reader('csv', path)}")
        counts = dict(zip([d[0] for d in cur.description], cur.fetchone(), strict=True))
        return [f"{table}: {n} null values in required column '{c}' (corrupt extract)"
                for c, n in counts.items() if n]

    def _check_contract(self, table, cols, batch_id, changes) -> list[str]:
        contract = CONTRACTS.get(table)
        if contract is None:
            return [f"{table}: no schema contract. Add one to loader/contracts.yml first."]
        expected = contract["columns"]
        renames = contract.get("approved_renames", {})
        problems = []
        for col in expected:
            if col in cols:
                continue
            new = renames.get(col)
            if new and new in cols:
                changes.append((batch_id, f"oltp__{table}", new, "renamed",
                                f"{col} renamed to {new} (approved rename)"))
            else:
                problems.append(f"{table}: contracted column '{col}' is missing. Breaking "
                                "change: review the schema change alert, then update the "
                                "contract.")
        for col in cols:
            if col not in expected and col not in renames.values():
                changes.append((batch_id, f"oltp__{table}", col, "added",
                                "new column not in the contract (additive, loaded)"))
        return problems

    # -------------------------------------------------------------- files
    def _reader(self, kind: str, path: Path) -> str:
        if kind == "csv":
            return (f"read_csv({q(path)}, all_varchar = true, header = true, "
                    "auto_detect = true)")
        if kind == "jsonl":
            return f"(select json as payload from read_ndjson_objects({q(path)}))"
        if kind == "parquet":
            return f"read_parquet({q(path)}, hive_partitioning = false)"
        raise ValueError(kind)

    def _load_file(self, table, path: Path, kind, batch_id, summary: Summary,
                   expected_rows: int | None = None, own_transaction: bool = True) -> None:
        rel = path.relative_to(self.seeds).as_posix()
        digest = sha256(path)
        prior = self.con.execute(
            "select file_sha256 from raw._load_log where file_path = ? "
            "and status in ('loaded', 'reloaded') order by loaded_at desc limit 1",
            [rel]).fetchone()
        if prior and prior[0] == digest:
            self._log(batch_id, table, rel, digest, expected_rows, 0, "skipped",
                      "already loaded with the same checksum")
            summary.skipped.append(rel)
            return

        load_id = str(uuid.uuid4())
        source = (f"select src.*, {q(batch_id)} as _batch_id, {q(rel)} as _source_file, "
                  f"{q(digest)} as _file_sha256, row_number() over () as _row_number, "
                  f"current_timestamp as _loaded_at, {q(load_id)} as _load_id "
                  f"from {self._reader(kind, path)} src")
        if own_transaction:
            self.con.begin()
        try:
            self.con.execute(f"create table if not exists raw.{table} as {source} limit 0")
            self._add_new_columns(table, source)
            status = "loaded"
            if prior:
                self.con.execute(f"delete from raw.{table} where _source_file = ?", [rel])
                status = "reloaded"
            self.con.execute(f"insert into raw.{table} by name {source}")
            loaded = self.con.execute(
                f"select count(*) from raw.{table} where _load_id = ?", [load_id]).fetchone()[0]
            if expected_rows is not None and loaded != expected_rows:
                raise LoadError(f"{rel}: loaded {loaded} rows, control file says "
                                f"{expected_rows}")
            self._log(batch_id, table, rel, digest, expected_rows, loaded, status, None,
                      load_id)
            if own_transaction:
                self.con.commit()
        except Exception:
            if own_transaction:
                self.con.rollback()
            raise
        (summary.reloaded if status == "reloaded" else summary.loaded).append((rel, loaded))

    def _add_new_columns(self, table: str, source: str) -> None:
        """Schema evolution: a column the raw table has not seen is added as text."""
        existing = {r[0] for r in self.con.execute(
            "select column_name from information_schema.columns "
            "where table_schema = 'raw' and table_name = ?", [table]).fetchall()}
        incoming = [d[0] for d in self.con.execute(f"{source} limit 0").description]
        for col in incoming:
            if col not in existing:
                self.con.execute(f'alter table raw.{table} add column "{col}" varchar')

    def _record_schema_change(self, batch_id, table, column, change_type, detail) -> None:
        exists = self.con.execute(
            "select 1 from raw._schema_changes where raw_table = ? and column_name = ? "
            "and change_type = ?", [table, column, change_type]).fetchone()
        if not exists:
            self.con.execute(
                "insert into raw._schema_changes (batch_id, raw_table, column_name, "
                "change_type, detail) values (?, ?, ?, ?, ?)",
                [batch_id, table, column, change_type, detail])

    def _log(self, batch_id, table, path, digest, expected, loaded, status, reason,
             load_id=None) -> None:
        self.con.execute(
            "insert into raw._load_log (load_id, batch_id, raw_table, file_path, "
            "file_sha256, rows_expected, rows_loaded, status, reason) "
            "values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [load_id or str(uuid.uuid4()), batch_id, table, path, digest, expected, loaded,
             status, reason])
