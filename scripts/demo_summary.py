"""Print what the two-night demo proved, straight from the warehouse."""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from common.settings import DBT_DIR, warehouse_path  # noqa: E402
from semantic.client import SemanticLayer  # noqa: E402


def main() -> None:
    con = duckdb.connect(str(warehouse_path()), read_only=True)
    one = lambda q: con.execute(q).fetchone()  # noqa: E731

    print("\n" + "=" * 72)
    print("Demo complete. What the two nights showed:")
    print("=" * 72)
    loads = con.execute("select batch_id, count(*), sum(rows_loaded) from raw._load_log "
                        "where status = 'loaded' group by 1 order by 1").fetchall()
    for b, files, rows in loads:
        print(f"  Loaded {b}: {files} files, {rows:,} rows (idempotent, control files checked)")
    for table, col, kind in con.execute(
            "select raw_table, column_name, change_type from raw._schema_changes").fetchall():
        print(f"  Schema change handled: {table}.{col} ({kind})")
    alerts = one("select count(*) from ops.schema_change_alerts")[0]
    print(f"  Flyway check raised {alerts} schema change alerts")

    w = one("select count(*), count(*) filter (where not is_reconciled) "
            "from marts.rpt_balance_reconciliation")
    print(f"  Balances reconciled to the ledger: {w[0] - w[1]:,} of {w[0]:,}")
    m = one("select count(*), count(*) filter (where reconciliation_status <> 'matched') "
            "from marts.rpt_ledger_to_source_reconciliation")
    print(f"  Movements matched to their ledger entries: {m[0] - m[1]:,} of {m[0]:,}")
    s = one("select count(*) filter (where source_rows <> mart_rows or source_amount <> "
            "mart_amount) from marts.rpt_source_reconciliation")[0]
    print(f"  Source to mart reconciliation breaks: {s}")
    reversed_trades = one("select count(distinct trade_id) from marts.fct_trade_legs "
                          "where is_busted")[0]
    print(f"  Trades reversed on night 2 (ledger corrections) and merged over the original legs: "
          f"{reversed_trades}")
    stale = one("select count(*) filter (where rate_freshness_bucket = 'stale'), count(*) "
                "from marts.fct_trade_legs where not is_internal")
    print(f"  Customer trade legs converted with a stale rate (weekends, outages): "
          f"{stale[0]:,} of {stale[1]:,}")
    reviews = one("select count(*), count(*) filter (where review_status = 'declined') "
                  "from marts.fct_reviews")
    print(f"  Compliance reviews: {reviews[0]:,} opened, {reviews[1]:,} declined")

    results_path = DBT_DIR / "target" / "run_results.json"
    if results_path.exists():
        statuses = Counter(r["status"] for r in json.loads(results_path.read_text())["results"]
                           if r["unique_id"].startswith("test."))
        print(f"  dbt tests on the last build: {dict(statuses)}")

    nov = SemanticLayer().query(["trading_volume_gbp", "active_traders", "net_flows_gbp"],
                                ["metric_time__month"], order_by=["-metric_time__month"],
                                limit=1)
    month, volume, traders, flows = nov.rows[0]
    print(f"  Semantic layer, {month:%B %Y}: volume £{volume:,.0f}, {traders:,} active "
          f"traders, net flows £{flows:,.0f}")
    print("\nNext: `make dashboard`, `make agent Q=\"...\"`, `make erase CUSTOMER_ID=42`")


if __name__ == "__main__":
    main()
