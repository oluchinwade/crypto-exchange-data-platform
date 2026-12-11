"""Right to erasure for one customer.

What happens, and why:
* Direct personal data (name, email, phone, date of birth, address, national ID) is
  overwritten in the raw layer, the only place it is stored. Staging and the restricted
  views read from raw, so they show the erased values on the next read.
* The CRM contact and the customer's product events are deleted from raw and from the
  incremental events table: there is no legal reason to keep them.
* Transactions (deposits, withdrawals, trades, fees) are kept under the exchange's
  anti-money-laundering record-keeping obligation. They only carry the pseudonymised
  customer_key, which no longer links to a name anywhere in the warehouse.
* The salted email key is removed from the customer snapshot.
* The customer is excluded from data science datasets from the next build.
* ops.erasure_log records what was done, by customer_key only, so the erasure is
  re-applied automatically if raw files are ever reloaded.

    uv run python -m privacy.erase --customer-id 123
Then rebuild the affected models (make erase does both).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime

import duckdb

from common.settings import warehouse_path

ERASED = "[erased]"
SALT = os.environ.get("PII_HASH_SALT", "dev-only-not-a-secret")


def customer_key(con, customer_id: int) -> str:
    """customer_id is the customer's primary account id."""
    return con.execute("select sha256(? || '|' || cast(? as varchar))",
                       [SALT, customer_id]).fetchone()[0]


def ensure_log(con) -> None:
    con.execute("create schema if not exists ops")
    con.execute("""create table if not exists ops.erasure_log (
        customer_key varchar primary key, erased_at timestamptz, actions json)""")


def _exists(con, schema: str, table: str) -> bool:
    found = con.execute("select count(*) from information_schema.tables "
                        "where table_schema = ? and table_name = ?", [schema, table]).fetchone()
    return found[0] > 0


def erase_raw(con, key: str) -> dict:
    """Erase one customer in raw and in the incremental/snapshot tables, by customer_key."""
    actions: dict = {}
    ids = [r[0] for r in con.execute(
        "select distinct account_id from raw.oltp__account_profiles "
        "where sha256(? || '|' || account_id) = ?", [SALT, key]).fetchall()]
    if not ids:
        return actions
    cid = ids[0]
    emails = [r[0].lower() for r in con.execute(
        "select distinct email from raw.oltp__account_profiles where account_id = ? "
        "and email is not null and email <> ''", [cid]).fetchall() if r[0] != ERASED]

    n = con.execute(f"""
        update raw.oltp__account_profiles set
            first_name = '{ERASED}', last_name = '{ERASED}', email = null, phone = null,
            date_of_birth = null, address_line_1 = '{ERASED}', city = null, postcode = null,
            national_id = '{ERASED}'
        where account_id = ?""", [cid]).fetchone()[0]
    actions["raw_profile_rows_anonymised"] = n

    if _exists(con, "raw", "saas__crm_contacts"):
        q = ("delete from raw.saas__crm_contacts where exchange_customer_id = ? "
             "or lower(email) in (select unnest(?::varchar[]))")
        actions["crm_contacts_deleted"] = con.execute(q, [cid, emails]).fetchone()[0]

    if _exists(con, "raw", "events__product_events"):
        anon = [r[0] for r in con.execute(
            "select distinct payload ->> 'anonymous_id' from raw.events__product_events "
            "where payload ->> 'user_id' = ?", [cid]).fetchall()]
        actions["raw_events_deleted"] = con.execute(
            "delete from raw.events__product_events where payload ->> 'user_id' = ? "
            "or payload ->> 'anonymous_id' in (select unnest(?::varchar[]))",
            [cid, anon]).fetchone()[0]
        if _exists(con, "marts", "fct_product_events"):
            actions["mart_events_deleted"] = con.execute(
                "delete from marts.fct_product_events where customer_key = ? "
                "or anonymous_id in (select unnest(?::varchar[]))", [key, anon]).fetchone()[0]

    if _exists(con, "snapshots", "snap_customer_profiles"):
        actions["snapshot_rows_scrubbed"] = con.execute(
            "update snapshots.snap_customer_profiles set email_key = null "
            "where customer_key = ?", [key]).fetchone()[0]
    return actions


def erase(con, customer_id: int) -> dict:
    ensure_log(con)
    key = customer_key(con, customer_id)
    con.begin()
    try:
        actions = erase_raw(con, key)
        if not actions:
            raise SystemExit(f"customer {customer_id} not found")
        con.execute("insert or replace into ops.erasure_log values (?, ?, ?)",
                    [key, datetime.now(UTC), json.dumps(actions)])
        con.commit()
    except BaseException:
        con.rollback()
        raise
    return {"customer_key": key, **actions}


def reapply_all(con) -> int:
    """Called by the loader after every load: a reloaded file must not bring erased data
    back."""
    if not _exists(con, "ops", "erasure_log"):
        return 0
    keys = [r[0] for r in con.execute("select customer_key from ops.erasure_log").fetchall()]
    for key in keys:
        erase_raw(con, key)
    return len(keys)


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--customer-id", type=int, required=True,
                   help="the customer's primary account id")
    args = p.parse_args()
    con = duckdb.connect(str(warehouse_path()))
    result = erase(con, args.customer_id)
    con.close()
    print(f"Erased customer {args.customer_id} (customer_key {result['customer_key'][:12]}...):")
    for k, v in result.items():
        if k != "customer_key":
            print(f"  {k.replace('_', ' ')}: {v}")
    print("Now rebuild: dbt build --select +dim_customers fct_product_events "
          "snap_customer_profiles ml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
