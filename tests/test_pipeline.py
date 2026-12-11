"""End-to-end tests against the warehouse built by `make demo`.

The seed generator records every deliberate data problem, row by row, in _manifest.json.
These tests read that manifest and prove each problem was handled by the pipeline, then
check the right to erasure, the dashboard, the notebook and the semantic layer.

Run with: make test-pipeline (after make demo).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections import defaultdict
from datetime import UTC, datetime

import duckdb
import pytest
import yaml

from common.settings import DBT_DIR, ROOT, SEEDS_DIR, warehouse_path

pytestmark = pytest.mark.pipeline
SALT = os.environ.get("PII_HASH_SALT", "dev-only-not-a-secret")


@pytest.fixture(scope="module")
def con():
    if not warehouse_path().exists():
        pytest.skip("no warehouse: run `make demo` first")
    c = duckdb.connect(str(warehouse_path()), read_only=True)
    c.execute("set TimeZone = 'UTC'")
    yield c
    c.close()


@pytest.fixture(scope="module")
def problems() -> dict:
    manifest = json.loads((SEEDS_DIR / "_manifest.json").read_text())
    out = defaultdict(list)
    for p in manifest["problems"]:
        out[(p["id"], p["source"])].extend(p["keys"])
    return out


def key_of(con, customer_id) -> str:
    return con.execute("select sha256(? || '|' || cast(? as varchar))",
                       [SALT, customer_id]).fetchone()[0]


def values(con, sql, params=None) -> set:
    return {r[0] for r in con.execute(sql, params or []).fetchall()}


# ------------------------------------------------------------ every problem is handled

def test_cdc_replays_do_not_duplicate_trades(con, problems):
    assert problems[("cdc_replay_duplicate", "oltp/trades")]
    raw_ids = con.execute("select count(distinct trade_id) from raw.oltp__trades").fetchone()[0]
    legs = con.execute("select count(*) from marts.fct_trade_legs").fetchone()[0]
    assert legs == 2 * raw_ids, "every trade must have exactly one maker and one taker leg"


def test_clock_skew_does_not_change_which_version_wins(con, problems):
    for table, pk in [("orders", "order_id"), ("bank_deposits", "bank_deposit_id"),
                      ("bank_withdrawals", "bank_withdrawal_id")]:
        keys = problems[("clock_skew_updated_at", f"oltp/{table}")]
        assert keys, table
        lsns = [k["_lsn"] for k in keys]
        ids = values(con, f"select {pk} from raw.oltp__{table} where cast(_lsn as bigint) in "
                          "(select unnest(?::bigint[]))", [lsns])
        cast = "varchar" if table == "orders" else "bigint"
        wrong = con.execute(f"""
            select count(*) from staging.stg_oltp__{table} s
            where s.{pk} in (select unnest(?::{cast}[]))
              and s._lsn <> (select max(cast(_lsn as bigint)) from raw.oltp__{table} r
                             where cast(r.{pk} as {cast}) = s.{pk})""",
                            [list(ids) if table == "orders" else [int(i) for i in ids]]
                            ).fetchone()[0]
        assert wrong == 0, f"{table}: a skewed updated_at changed the winning version"


def test_duplicate_extract_rows_collapse(con, problems):
    assert problems[("duplicate_rows_in_extract", "oltp/account_profiles")]
    dupes = con.execute("select count(*) - count(distinct profile_id) "
                        "from staging.stg_oltp__account_profiles").fetchone()[0]
    assert dupes == 0


def test_reversals_arrive_through_the_ledger_and_reach_the_marts(con, problems):
    reversed_ids = set(problems[("trade_busted_in_ledger", "oltp/trades")])
    assert reversed_ids
    flagged = values(con, "select trade_id from marts.fct_trade_legs where is_busted")
    assert reversed_ids == flagged
    # Both legs of a reversed trade are flagged, and the daily table dropped them.
    assert con.execute("select count(*) from marts.fct_trade_legs where is_busted"
                       ).fetchone()[0] == 2 * len(reversed_ids)
    assert con.execute("select coalesce(sum(busted_trades), 0) from marts.fct_daily_trading"
                       ).fetchone()[0] == len(reversed_ids)


def test_late_updates_reach_the_marts(con, problems):
    moved = problems[("late_update", "oltp/account_profiles")]
    tiers = values(con, "select fee_tier_code from staging.stg_oltp__account_profiles where "
                        "profile_id in (select unnest(?::bigint[]))", [moved])
    assert tiers == {"standard"}, "legacy tier customers should have moved to standard"
    reversed_ = problems[("late_update", "oltp/internal_transfers")]
    statuses = values(con, "select status from marts.fct_internal_transfers where transfer_id "
                           "in (select unnest(?::bigint[]))", [reversed_])
    assert statuses <= {"reversed", "partially_reversed"} and statuses
    rerated = problems[("late_update", "oltp/kyc_checks")]
    history = con.execute("select count(*) from snapshots.snap_kyc_checks where check_id in "
                          "(select unnest(?::bigint[]))", [rerated]).fetchone()[0]
    assert history >= 2 * len(rerated), "the snapshot must keep the rating before the review"


def test_soft_deletes_are_flagged_not_dropped(con, problems):
    closed = problems[("soft_delete", "oltp/accounts")]
    keys = [key_of(con, c) for c in closed]
    assert values(con, "select is_closed from marts.dim_customers where customer_key in "
                       "(select unnest(?::varchar[]))", [keys]) == {True}
    assert values(con, "select is_soft_deleted from staging.stg_oltp__accounts where "
                       "account_id in (select unnest(?::bigint[]))", [closed]) == {True}
    duplicates = problems[("ledger_soft_delete", "oltp/account_transactions")]
    assert values(con, "select is_deleted from marts.fct_ledger_entries where transaction_id in "
                       "(select unnest(?::bigint[]))", [duplicates]) == {True}


def test_cdc_hard_deletes_are_kept_and_excluded(con, problems):
    deposits = problems[("hard_delete_cdc", "oltp/bank_deposits")]
    assert values(con, "select status from marts.fct_deposits where movement_type = "
                       "'bank_deposit' and source_id in (select unnest(?::bigint[]))",
                  [deposits]) == {"deleted"}


def test_hard_deletes_without_a_signal_are_found_from_the_key_extract(con, problems):
    purged = problems[("hard_delete_no_signal", "oltp/kyc_checks")]
    flagged = values(con, "select check_id from staging.stg_oltp__kyc_checks "
                          "where is_hard_deleted")
    assert set(purged) == flagged


def test_balance_changes_without_a_timestamp_bump_are_detected(con, problems):
    expected = set(problems[("updated_at_not_bumped", "oltp/balance_snapshots")])
    detected = values(con, "select balance_snapshot_id from intermediate.int_balance_changes "
                           "where is_updated_at_not_bumped")
    assert expected == detected


def test_missing_currency_ids_are_repaired_and_flagged(con, problems):
    ids = problems[("null_required_field", "oltp/bank_deposits")]
    rows = con.execute("select currency_code, is_currency_repaired from marts.fct_deposits "
                       "where movement_type = 'bank_deposit' and source_id in "
                       "(select unnest(?::bigint[]))", [ids]).fetchall()
    assert rows and all(c is not None and repaired for c, repaired in rows)
    profiles = problems[("null_required_field", "oltp/account_profiles")]
    assert con.execute("select count(*) from staging.stg_oltp__account_profiles where "
                       "profile_id in (select unnest(?::bigint[])) and residential_country "
                       "is null", [profiles]).fetchone()[0] == len(set(profiles))


def test_impossible_lifecycle_states_are_flagged_and_repaired(con, problems):
    ids = problems[("impossible_lifecycle_state", "oltp/crypto_withdrawals")]
    rows = con.execute("select status, completed_at, is_completion_time_repaired "
                       "from marts.fct_withdrawals where movement_type = 'crypto_withdrawal' "
                       "and source_id in (select unnest(?::bigint[]))", [ids]).fetchall()
    assert rows and all(s == "completed" and t is not None and r for s, t, r in rows)


def test_ledger_json_is_flattened_defensively(con, problems):
    missing = problems[("ledger_json_missing_key", "oltp/account_transactions")]
    assert values(con, "select order_id is null from marts.fct_ledger_entries where "
                       "transaction_id in (select unnest(?::bigint[]))", [missing]) == {True}
    mismatched = set(problems[("ledger_raw_json_mismatch", "oltp/account_transactions")])
    flagged = values(con, "select transaction_id from marts.fct_ledger_entries "
                          "where has_raw_info_mismatch")
    assert mismatched == flagged


def test_unknown_lookup_ids_are_kept_and_labelled(con, problems):
    ids = problems[("unknown_lookup_id", "oltp/account_transactions")]
    assert values(con, "select transaction_type from marts.fct_ledger_entries where "
                       "transaction_id in (select unnest(?::bigint[]))", [ids]) == {"unknown_14"}


def test_internal_accounts_are_excluded_from_customer_metrics(con):
    internal = con.execute("select count(*) from staging.stg_oltp__internal_accounts"
                           ).fetchone()[0]
    assert con.execute("select count(*) from marts.dim_customers where is_internal"
                       ).fetchone()[0] == internal
    # Every trade has the market maker on one side. Staff trade too, so a trade can have
    # two internal legs, but never none.
    maker = con.execute("select account_id from staging.stg_oltp__internal_accounts "
                        "where internal_type = 'market_maker'").fetchone()[0]
    assert con.execute("""select count(*) from (select trade_id from marts.fct_trade_legs
        group by trade_id having count(*) filter (where account_id = ?) <> 1)""", [maker]
                       ).fetchone()[0] == 0


def test_every_timestamp_format_lands_in_utc(con, problems):
    legacy = problems[("timezone_mix_legacy_offset", "oltp/account_profiles")][:20]
    for pid in legacy:
        raw = con.execute("select created_at from raw.oltp__account_profiles "
                          "where profile_id = ? limit 1", [str(pid)]).fetchone()[0]
        expected = datetime.fromisoformat(raw).astimezone(UTC).replace(tzinfo=None)
        got = con.execute("select created_at from staging.stg_oltp__account_profiles "
                          "where profile_id = ?", [pid]).fetchone()[0]
        assert got == expected, f"profile {pid}: {raw} -> {got}"
    # KYC vendor: London local time, no offset. In BST, UTC is one hour earlier.
    raw, utc = con.execute("""
        select r.created_at, s.created_at from raw.oltp__kyc_checks r
        join staging.stg_oltp__kyc_checks s on s.check_id = cast(r.check_id as bigint)
        where r.created_at like '2026-09-15%' limit 1""").fetchone()
    assert (datetime.fromisoformat(raw) - utc).total_seconds() == 3600


def test_schema_changes_are_absorbed(con):
    missing = con.execute("select count(*) from staging.stg_oltp__crypto_withdrawals "
                          "where destination_address is null").fetchone()[0]
    assert missing == 0, "old and new column names must both be read"
    opted = con.execute("select count(marketing_opt_in) from staging.stg_oltp__account_profiles"
                        ).fetchone()[0]
    assert opted > 0


def test_fee_tier_history_captures_the_snapshot_change(con):
    gold = con.execute("select taker_fee_bps, is_current from marts.dim_fee_tiers "
                       "where tier_code = 'gold' order by valid_from").fetchall()
    assert [float(t) for t, _ in gold] == [8.0, 9.0] and gold[-1][1]
    legacy = con.execute("select valid_to from marts.dim_fee_tiers where tier_code = 'legacy'"
                         ).fetchone()[0]
    assert legacy is not None


def test_late_and_duplicate_events(con, problems):
    raw_ids = con.execute("select count(distinct payload ->> 'event_id') "
                          "from raw.events__product_events").fetchone()[0]
    assert con.execute("select count(*) from marts.fct_product_events").fetchone()[0] == raw_ids
    late = problems[("late_event", "events")]
    flagged = values(con, "select event_id from marts.fct_product_events where is_late")
    assert set(late) <= flagged
    assert con.execute("select count(*) from staging.stg_events__product_events "
                       "where pair like '%-%'").fetchone()[0] == 0


def test_every_freshness_bucket_occurs(con):
    buckets = values(con, "select distinct rate_freshness_bucket from "
                          "marts.rpt_conversion_freshness where rate_type <> 'none'")
    assert {"present", "hour", "day", "stale"} <= buckets


def test_settlement_breaks_are_classified_exactly(con, problems):
    def status_of(ids):
        return values(con, "select reconciliation_status from "
                           "marts.rpt_settlement_reconciliation where deposit_id in "
                           "(select unnest(?::varchar[]))", [[f"bank_deposit:{i}" for i in ids]])
    assert status_of(problems[("settlement_missing", "partner_share/settlements")]) == {
        "missing_settlement"}
    assert status_of(problems[("settlement_amount_mismatch", "partner_share/settlements")]) == {
        "amount_mismatch"}
    orphans = problems[("settlement_orphan", "partner_share/settlements")]
    assert values(con, "select reconciliation_status from marts.rpt_settlement_reconciliation "
                       "where reference in (select unnest(?::varchar[]))", [orphans]) == {
        "orphan_settlement"}


def test_crm_contacts_match_on_normalised_email(con, problems):
    ids = problems[("crm_email_case", "saas/crm_contacts")]
    matched = con.execute("""
        select count(distinct p.account_id) from staging.stg_oltp__account_profiles p
        join staging.stg_saas__crm_contacts m on m.email_key = p.email_key
        where p.account_id in (select unnest(?::bigint[]))""", [ids]).fetchone()[0]
    assert matched == len(set(ids))


def test_compliance_reviews_link_to_what_was_held(con):
    assert con.execute("select count(*) from marts.fct_reviews").fetchone()[0] > 0
    assert con.execute("select count(*) from marts.fct_reviews where subject_id is null"
                       ).fetchone()[0] == 0
    declined = con.execute("""select count(*) from marts.fct_reviews r
        join marts.fct_deposits d on d.movement_type = r.subject_type and d.source_id = r.subject_id
        where r.review_status = 'declined' and d.status <> 'declined'""").fetchone()[0]
    assert declined == 0, "a declined deposit must never be credited"


def test_ledger_and_source_reconcile_after_two_incremental_nights(con):
    assert con.execute("select count(*) from marts.rpt_balance_reconciliation "
                       "where not is_reconciled").fetchone()[0] == 0
    assert con.execute("select count(*) from marts.rpt_ledger_to_source_reconciliation "
                       "where reconciliation_status <> 'matched'").fetchone()[0] == 0
    assert con.execute("select count(*) from marts.rpt_source_reconciliation where "
                       "source_rows <> mart_rows or source_amount <> mart_amount"
                       ).fetchone()[0] == 0


# --------------------------------------------------------------- one number everywhere

def test_semantic_layer_matches_the_marts(con):
    from semantic.client import SemanticLayer
    sl = SemanticLayer()
    r = sl.query(["trading_volume_gbp", "fee_revenue_gbp"], ["metric_time__month"],
                 order_by=["metric_time__month"])
    for month, volume, fees in r.rows:
        direct = con.execute("""
            select sum(quote_amount_gbp) from marts.fct_trade_legs
            where not is_internal and not is_busted and date_trunc('month', trade_date) = ?""",
                             [month.date()]).fetchone()[0]
        assert volume == direct
        direct_fees = con.execute("""
            select sum(amount_gbp) from marts.fct_fees
            where date_trunc('month', fee_date) = ?""",
                                  [month.date()]).fetchone()[0]
        assert fees == direct_fees


def test_every_golden_question_has_computable_expected_values():
    from agent.evals.scoring import expected_values
    from semantic.client import SemanticLayer
    sl = SemanticLayer()
    golden = yaml.safe_load((ROOT / "agent/evals/golden.yml").read_text())["questions"]
    for q in golden:
        vals = expected_values(sl, q)
        if q.get("expected"):
            assert vals and all(v != 0 for v in vals), q["id"]


def test_dashboard_pages_render():
    from streamlit.testing.v1 import AppTest
    for page in ["Overview.py", "pages/1_Data_health.py", "pages/2_Agent_runs.py"]:
        at = AppTest.from_file(str(ROOT / "dashboard" / page), default_timeout=120).run()
        assert not at.exception, f"{page}: {[e.value for e in at.exception]}"


def test_notebook_runs_end_to_end(tmp_path):
    nb = tmp_path / "churn_model.ipynb"
    shutil.copy(ROOT / "notebooks" / "churn_model.ipynb", nb)
    subprocess.run(["jupyter", "nbconvert", "--to", "notebook", "--execute", "--inplace",
                    str(nb)], check=True, cwd=ROOT / "notebooks", capture_output=True,
                   timeout=600, env={**os.environ, "PLATFORM_ROOT": str(ROOT)})


# ---------------------------------------------------------------- right to erasure

def test_erasure_removes_a_customer_everywhere(con, tmp_path):
    """Erase a customer on a copy of the warehouse, rebuild, then search every text column
    of every table for their email, phone and national ID."""
    from privacy.erase import erase

    cid, email, phone, national_id = con.execute("""
        select c.customer_account_id, c.email, c.phone, c.national_id
        from restricted.restricted_customer_pii c
        join staging.stg_saas__crm_contacts m on m.customer_account_id = c.customer_account_id
        join marts.fct_product_events e on e.customer_key = c.customer_key
        join marts.fct_trade_legs t on t.customer_key = c.customer_key
        limit 1""").fetchone()
    key = key_of(con, cid)
    trades_before = con.execute("select count(*) from marts.fct_trade_legs "
                                "where customer_key = ?", [key]).fetchone()[0]

    copy = tmp_path / "erasure.duckdb"
    shutil.copy(warehouse_path(), copy)
    w = duckdb.connect(str(copy))
    erase(w, cid)
    w.close()
    env = {**os.environ, "DUCKDB_PATH": str(copy), "DBT_PROFILES_DIR": "."}
    subprocess.run(["dbt", "build", "--target-path", str(tmp_path / "target"), "--select",
                    "+dim_customers", "fct_product_events", "snap_customer_profiles", "ml",
                    "erased_customers"],
                   cwd=DBT_DIR, env=env, check=True, capture_output=True, timeout=900)

    w = duckdb.connect(str(copy), read_only=True)
    cols = w.execute("""select table_schema, table_name, column_name from
        information_schema.columns where data_type in ('VARCHAR', 'JSON')
        and table_schema not in ('ops') and table_name not like 'dbt_%'""").fetchall()
    # Email and national ID are unique to this person. Phone numbers in the fictional
    # ranges repeat across customers, so the phone is checked on the customer's own row.
    needles = [n.lower() for n in (email, national_id) if n]
    assert w.execute("select count(*) from raw.oltp__account_profiles where account_id = ? "
                     "and phone is not null", [str(cid)]).fetchone()[0] == 0
    for schema, table, column in cols:
        for needle in needles:
            hits = w.execute(f'select count(*) from "{schema}"."{table}" '
                             f'where lower(cast("{column}" as varchar)) like ?',
                             [f"%{needle}%"]).fetchone()[0]
            assert hits == 0, f"{needle} still in {schema}.{table}.{column}"
    # Transactions are kept (AML record keeping), under the pseudonymised key only.
    kept = w.execute("select count(*) from marts.fct_trade_legs where customer_key = ?",
                     [key]).fetchone()[0]
    assert kept == trades_before
    assert w.execute("select count(*) from ml.ml_customer_features_daily where customer_key = ?",
                     [key]).fetchone()[0] == 0
    w.close()
