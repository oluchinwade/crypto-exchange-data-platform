"""Tests for the seed generator.

These prove the seeds are trustworthy before anything is built on them: the same seed
gives the same files, money is never written as a float, every deliberate problem exists,
and wallet balances reconcile exactly to deposits, withdrawals, trades and fees.
"""

import csv
import hashlib
import json
import re
import zlib
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from generator.__main__ import generate

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = ROOT / "source_db" / "migrations"
DECIMAL_TEXT = re.compile(r"^-?\d+(\.\d+)?$")


@pytest.fixture(scope="session")
def seeds(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("seeds")
    generate(1000, 20261211, out, MIGRATIONS, "test")
    return out


@pytest.fixture(scope="session")
def manifest(seeds) -> dict:
    return json.loads((seeds / "_manifest.json").read_text())


def read(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def tree_hash(folder: Path) -> str:
    h = hashlib.sha256()
    for f in sorted(p for p in folder.rglob("*") if p.is_file()):
        h.update(str(f.relative_to(folder)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()


def test_same_seed_gives_identical_files(tmp_path):
    generate(300, 42, tmp_path / "a", MIGRATIONS, "test")
    generate(300, 42, tmp_path / "b", MIGRATIONS, "test")
    assert tree_hash(tmp_path / "a") == tree_hash(tmp_path / "b")


def test_different_seed_gives_different_files(tmp_path):
    generate(300, 1, tmp_path / "a", MIGRATIONS, "test")
    generate(300, 2, tmp_path / "b", MIGRATIONS, "test")
    assert tree_hash(tmp_path / "a") != tree_hash(tmp_path / "b")


def test_control_files_match_the_data(seeds):
    for batch in ("batch_001", "batch_002"):
        control = json.loads((seeds / "oltp" / batch / "_batch.json").read_text())
        for name, meta in control["files"].items():
            path = seeds / "oltp" / batch / name
            assert len(read(path)) == meta["rows"], f"{batch}/{name} row count"
            assert hashlib.sha256(path.read_bytes()).hexdigest() == meta["sha256"]


EXPECTED_PROBLEMS = {
    ("cdc_replay_duplicate", "oltp/trades"),
    ("clock_skew_updated_at", "oltp/orders"),
    ("duplicate_rows_in_extract", "oltp/account_profiles"),
    ("late_update", "oltp/account_profiles"),
    ("late_update", "oltp/kyc_checks"),
    ("late_update", "oltp/internal_transfers"),
    ("trade_busted_in_ledger", "oltp/trades"),
    ("soft_delete", "oltp/account_profiles"),
    ("soft_delete", "oltp/accounts"),
    ("hard_delete_cdc", "oltp/bank_deposits"),
    ("hard_delete_no_signal", "oltp/kyc_checks"),
    ("updated_at_not_bumped", "oltp/balance_snapshots"),
    ("null_required_field", "oltp/account_profiles"),
    ("null_required_field", "oltp/bank_deposits"),
    ("timezone_mix_legacy_offset", "oltp/account_profiles"),
    ("schema_change_rename", "oltp/crypto_withdrawals"),
    ("schema_change_add_column", "oltp/account_profiles"),
    ("snapshot_change", "oltp/fee_tiers"),
    ("unknown_lookup_id", "oltp/account_transactions"),
    ("ledger_soft_delete", "oltp/account_transactions"),
    ("ledger_json_missing_key", "oltp/account_transactions"),
    ("ledger_raw_json_mismatch", "oltp/account_transactions"),
    ("impossible_lifecycle_state", "oltp/crypto_withdrawals"),
    ("late_event", "events"),
    ("duplicate_event", "events"),
    ("price_feed_outage", "market/prices"),
    ("fx_weekend_gap", "market/fx_rates"),
    ("settlement_missing", "partner_share/settlements"),
    ("settlement_amount_mismatch", "partner_share/settlements"),
    ("settlement_orphan", "partner_share/settlements"),
    ("crm_email_case", "saas/crm_contacts"),
    ("crm_missing_customer_id", "saas/crm_contacts"),
}
DESCRIPTIVE_ONLY = {"schema_change_rename", "schema_change_add_column", "snapshot_change",
                    "fx_weekend_gap"}


def test_every_deliberate_problem_is_present(manifest):
    found = {(p["id"], p["source"]): p for p in manifest["problems"]}
    missing = EXPECTED_PROBLEMS - set(found)
    assert not missing, f"problems not generated: {sorted(missing)}"
    for key, problem in found.items():
        if key[0] not in DESCRIPTIVE_ONLY and key in EXPECTED_PROBLEMS:
            assert problem["count"] > 0, f"{key} has no example rows"


def test_problem_keys_point_at_real_rows(seeds, manifest):
    found = {(p["id"], p["source"]): p for p in manifest["problems"]}
    b1 = {r["profile_id"] for r in read(seeds / "oltp/batch_001/account_profiles.csv")}
    for pid in found[("duplicate_rows_in_extract", "oltp/account_profiles")]["keys"]:
        assert str(pid) in b1
    trades_b2 = read(seeds / "oltp/batch_002/trades.csv")
    lsns_b1 = {r["_lsn"] for r in read(seeds / "oltp/batch_001/trades.csv")}
    replayed = {r["_lsn"] for r in trades_b2} & lsns_b1
    assert len(replayed) == found[("cdc_replay_duplicate", "oltp/trades")]["count"]
    deleted = {r["bank_deposit_id"] for r in read(seeds / "oltp/batch_002/bank_deposits.csv")
               if r["_op"] == "delete"}
    assert {str(k) for k in found[("hard_delete_cdc", "oltp/bank_deposits")]["keys"]} == deleted


MONEY_COLUMNS = {
    "bank_deposits.csv": ["amount"], "bank_withdrawals.csv": ["amount"],
    "crypto_deposits.csv": ["amount"], "crypto_withdrawals.csv": ["amount", "fee_amount"],
    "internal_transfers.csv": ["amount", "total_reversed_amount"],
    "trades.csv": ["quantity", "price", "maker_fee", "taker_fee", "maker_reward"],
    "orders.csv": ["quantity", "filled_quantity"],
    "balance_snapshots.csv": ["available_amount", "reserved_amount", "withdraw_reserved_amount"],
    "onramp_partner_deposits.csv": ["receive_amount", "fee_amount"],
}


def test_money_is_plain_decimal_text_never_float_notation(seeds):
    for batch in ("batch_001", "batch_002"):
        for name, cols in MONEY_COLUMNS.items():
            for row in read(seeds / "oltp" / batch / name):
                for col in cols:
                    assert DECIMAL_TEXT.match(row[col]), f"{batch}/{name}.{col}={row[col]!r}"
        for row in read(seeds / "oltp" / batch / "account_transactions.csv"):
            for col in ("credit_value", "debit_value", "fee_value"):
                assert row[col] == "" or DECIMAL_TEXT.match(row[col])


def latest_cdc(seeds: Path, table: str, pk: str) -> dict[str, dict]:
    """Current state of a CDC table: dedupe on _lsn, keep the highest _lsn per key,
    drop rows whose latest change is a delete. The same logic staging will use."""
    seen, latest = set(), {}
    for batch in ("batch_001", "batch_002"):
        for row in read(seeds / "oltp" / batch / f"{table}.csv"):
            if row["_lsn"] in seen:
                continue
            seen.add(row["_lsn"])
            prev = latest.get(row[pk])
            if prev is None or int(row["_lsn"]) > int(prev["_lsn"]):
                latest[row[pk]] = row
    return {k: v for k, v in latest.items() if v["_op"] != "delete"}


def ledger_balances(seeds: Path) -> dict:
    rows = read(seeds / "oltp/batch_001/currencies.csv")
    currencies = {r["currency_id"]: r["symbol"] for r in rows}
    out: dict = defaultdict(Decimal)
    for t in latest_cdc(seeds, "account_transactions", "transaction_id").values():
        if t["deleted_at"]:
            continue
        for side, sign in (("credit", 1), ("debit", -1), ("fee", -1)):
            if t[f"{side}_currency_id"]:
                out[(t["account_id"], currencies[t[f"{side}_currency_id"]])] += (
                    sign * Decimal(t[f"{side}_value"]))
    return out


def test_balances_reconcile_to_the_ledger(seeds):
    ledger = ledger_balances(seeds)
    snaps = {}
    for b in read(seeds / "oltp/batch_002/balance_snapshots.csv"):
        parts = [Decimal(b[c]) for c in ("available_amount", "reserved_amount",
                                         "withdraw_reserved_amount")]
        assert all(p >= 0 for p in parts), f"negative balance bucket in {b}"
        snaps[(b["account_id"], b["currency"])] = sum(parts)
    breaks = {k: (v, snaps.get(k)) for k, v in ledger.items() if snaps.get(k, 0) != v}
    assert not breaks, f"{len(breaks)} balances do not reconcile, e.g. {list(breaks.items())[:3]}"


def test_every_completed_movement_has_its_ledger_entry(seeds):
    refs = defaultdict(list)
    for t in latest_cdc(seeds, "account_transactions", "transaction_id").values():
        refs[t["internal_reference"]].append(t)
    for table, pk, prefix, done in [
        ("bank_deposits", "bank_deposit_id", "bank_deposit", lambda r: r["status"] == "completed"),
        ("bank_withdrawals", "bank_withdrawal_id", "bank_withdrawal",
         lambda r: r["status"] == "completed"),
        ("crypto_deposits", "crypto_deposit_id", "crypto_deposit",
         lambda r: r["balance_updated"] == "true"),
        ("crypto_withdrawals", "crypto_withdrawal_id", "crypto_withdrawal",
         lambda r: r["completed"] == "true"),
    ]:
        for row in latest_cdc(seeds, table, pk).values():
            entries = refs.get(f"{prefix}:{row[pk]}", [])
            assert bool(entries) == done(row), f"{table} {row[pk]}: ledger mismatch"
            if entries:
                value = entries[0]["credit_value"] or entries[0]["debit_value"]
                assert Decimal(value) == Decimal(row["amount"])
    for trade in latest_cdc(seeds, "trades", "trade_id").values():
        legs = [t for t in refs[f"trade:{trade['trade_id']}"]
                if t["transaction_type_id"] == "5"]
        assert len(legs) == 2, f"trade {trade['trade_id']} should have two ledger legs"


def test_schema_change_only_in_batch_2(seeds):
    w1 = read(seeds / "oltp/batch_001/crypto_withdrawals.csv")[0]
    w2 = read(seeds / "oltp/batch_002/crypto_withdrawals.csv")[0]
    assert "send_address" in w1 and "destination_address" not in w1
    assert "destination_address" in w2 and "send_address" not in w2
    c1 = read(seeds / "oltp/batch_001/account_profiles.csv")[0]
    c2 = read(seeds / "oltp/batch_002/account_profiles.csv")[0]
    assert "marketing_opt_in" not in c1 and "marketing_opt_in" in c2


def test_flyway_history_matches_migration_files(seeds):
    files = {p.name: p for p in MIGRATIONS.glob("V*__*.sql")}
    h1 = read(seeds / "oltp/batch_001/flyway_schema_history.csv")
    h2 = read(seeds / "oltp/batch_002/flyway_schema_history.csv")
    assert len(h1) == 9 and len(h2) == 11
    for row in h2:
        crc = zlib.crc32(files[row["script"]].read_bytes())
        signed = crc - (1 << 32) if crc >= 1 << 31 else crc
        assert int(row["checksum"]) == signed


def test_hard_deleted_kyc_checks_vanish_without_a_signal(seeds, manifest):
    deleted = next(p for p in manifest["problems"]
                   if p["id"] == "hard_delete_no_signal")["keys"]
    keys_b1 = {r["check_id"] for r in read(seeds / "oltp/batch_001/kyc_checks_keys.csv")}
    keys_b2 = {r["check_id"] for r in read(seeds / "oltp/batch_002/kyc_checks_keys.csv")}
    for k in deleted:
        assert str(k) in keys_b1 and str(k) not in keys_b2


def gaps(times: list[datetime]) -> list[timedelta]:
    times = sorted(times)
    return [b - a for a, b in zip(times, times[1:], strict=False)]


def test_market_feeds_produce_every_freshness_bucket(seeds):
    """Conversions are tagged present, hour, day or stale by the age of the rate used.
    The feeds must contain gaps of every size, or the tags cannot be demonstrated."""
    btc = [datetime.fromtimestamp(int(r["open_time"]), UTC)
           for r in read(seeds / "market/prices.csv") if r["asset_code"] == "BTC"]
    g = gaps(btc)
    assert min(g) == timedelta(minutes=5)
    assert any(timedelta(minutes=5) < x <= timedelta(hours=1) for x in g)
    assert any(timedelta(hours=1) < x <= timedelta(days=1) for x in g)
    assert any(x > timedelta(days=1) for x in g)
    usd = [datetime.fromisoformat(r["rate_hour"].replace("Z", "+00:00"))
           for r in read(seeds / "market/fx_rates.csv") if r["quote_currency"] == "USD"]
    assert any(x > timedelta(days=1) for x in gaps(usd)), "expected weekend FX gaps"
