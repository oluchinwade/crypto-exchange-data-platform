"""Tests for the raw loader: idempotency, validation, schema contracts, re-delivery."""

import json
import shutil
from pathlib import Path

import duckdb
import pytest
import yaml

from generator.__main__ import generate
from loader import load as load_module
from loader.load import Loader, LoadError

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def seeds_template(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("loader_seeds")
    generate(300, 11, out, ROOT / "source_db" / "migrations", "test")
    return out


@pytest.fixture
def seeds(seeds_template, tmp_path) -> Path:
    copy = tmp_path / "seeds"
    shutil.copytree(seeds_template, copy)
    return copy


def table_count(con, table: str) -> int:
    return con.execute(f"select count(*) from raw.{table}").fetchone()[0]


def test_rerunning_a_load_never_duplicates(seeds):
    con = duckdb.connect()
    loader = Loader(con, seeds)
    loader.load_night("batch_001")
    first = table_count(con, "oltp__trades")
    again = loader.load_night("batch_001")
    assert table_count(con, "oltp__trades") == first
    assert again.loaded == [] and len(again.skipped) > 0


def test_every_row_carries_load_metadata(seeds):
    con = duckdb.connect()
    Loader(con, seeds).load_night("batch_001")
    nulls = con.execute(
        "select count(*) from raw.oltp__bank_deposits where _batch_id is null or "
        "_source_file is null or _file_sha256 is null or _loaded_at is null").fetchone()[0]
    assert nulls == 0


def test_a_corrupted_file_rejects_the_whole_batch(seeds):
    path = seeds / "oltp/batch_001/trades.csv"
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[: len(lines) // 2]))  # partial delivery
    con = duckdb.connect()
    loader = Loader(con, seeds)
    with pytest.raises(LoadError, match="checksum"):
        loader.load_night("batch_001")
    tables = con.execute(
        "select count(*) from duckdb_tables() where schema_name = 'raw' "
        "and table_name like 'oltp__%'").fetchone()[0]
    assert tables == 0, "nothing from a rejected batch may be loaded"
    status = con.execute("select distinct status from raw._load_log").fetchall()
    assert status == [("rejected",)]


def test_a_breaking_schema_change_fails_loudly_without_an_approved_rename(seeds, monkeypatch):
    contracts = yaml.safe_load((ROOT / "loader/contracts.yml").read_text())["oltp"]
    contracts["crypto_withdrawals"].pop("approved_renames")
    monkeypatch.setattr(load_module, "CONTRACTS", contracts)
    con = duckdb.connect()
    loader = Loader(con, seeds)
    loader.load_night("batch_001")
    with pytest.raises(LoadError, match="send_address"):
        loader.load_night("batch_002")


def test_approved_rename_and_additive_column_are_loaded_and_logged(seeds):
    con = duckdb.connect()
    loader = Loader(con, seeds)
    loader.load_night("batch_001")
    loader.load_night("batch_002")
    changes = set(con.execute(
        "select raw_table, column_name, change_type from raw._schema_changes").fetchall())
    assert ("oltp__crypto_withdrawals", "destination_address", "renamed") in changes
    assert ("oltp__account_profiles", "marketing_opt_in", "added") in changes


def test_a_redelivered_file_replaces_the_earlier_delivery(seeds):
    con = duckdb.connect()
    loader = Loader(con, seeds)
    loader.load_night("batch_001")
    before = table_count(con, "saas__crm_contacts")
    path = seeds / "saas/crm_contacts.csv"
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[:-10]))  # corrected file, ten fewer contacts
    summary = loader.load_night("batch_001")
    assert table_count(con, "saas__crm_contacts") == before - 10
    assert [r for r, _ in summary.reloaded] == ["saas/crm_contacts.csv"]


def test_control_file_row_counts_are_enforced(seeds):
    control_path = seeds / "oltp/batch_001/_batch.json"
    control = json.loads(control_path.read_text())
    control["files"]["account_transactions.csv"]["rows"] += 1
    control_path.write_text(json.dumps(control))
    con = duckdb.connect()
    with pytest.raises(LoadError, match="control file says"):
        Loader(con, seeds).load_night("batch_001")
    loaded = con.execute(
        "select count(*) from duckdb_tables() where schema_name = 'raw' "
        "and table_name like 'oltp__%'").fetchone()[0]
    assert loaded == 0, "a failed batch must roll back every table, not just one"


def test_a_null_in_a_required_column_rejects_the_night(seeds):
    path = seeds / "oltp/batch_001/trades.csv"
    lines = path.read_text().splitlines(keepends=True)
    cells = lines[1].split(",")
    cells[2] = ""  # price is NOT NULL in the source: an empty value means a corrupt file
    lines[1] = ",".join(cells)
    path.write_text("".join(lines))
    control_path = seeds / "oltp/batch_001/_batch.json"
    control = json.loads(control_path.read_text())
    import hashlib
    control["files"]["trades.csv"]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
    control_path.write_text(json.dumps(control))
    with pytest.raises(LoadError, match="required column 'price'"):
        Loader(duckdb.connect(), seeds).load_night("batch_001")
