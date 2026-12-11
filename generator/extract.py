"""Cut the simulated database history into nightly extract files.

Each table is extracted the way a real company would extract it:

* Log-based CDC (money tables and the ledger): every committed change, with _op, _lsn and
  _commit_ts added by the CDC tool. Deletes arrive as _op = delete.
* Incremental by updated_at (accounts, profiles, KYC checks, review items): the current
  state of rows changed since the last run, plus a primary-key-only extract to reveal hard
  deletes.
* Append-only by creation time (audit and history tables, partner deposits, referrals,
  corporates): rows are never updated, so only new rows are extracted.
* Full extract (balance snapshots): updated_at cannot be trusted, so the whole table.
* Full snapshot (lookup and reference tables, Flyway history).
"""

from __future__ import annotations

import json
import random
import re
import zlib
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

from . import config as c
from .formats import (
    cell,
    ts_iso_z,
    ts_london_naive,
    ts_london_offset,
    ts_postgres,
    ts_utc_naive,
    write_csv,
)
from .simulate import Change, Entity, Ref, World

CDC_META = ["_op", "_lsn", "_commit_ts"]


def T(pattern, pk, columns, ts="postgres", created=None):
    return {"pattern": pattern, "pk": pk, "columns": columns, "ts": ts, "created": created}


# Column order follows the physical table: columns added by later migrations (phone in V2)
# come last, as SELECT * returns them.
TABLES = {
    # ---------------------------------------------------------------- CDC
    "trades": T("cdc", "trade_id", [
        "trade_id", "currency_pair", "price", "quantity", "maker_order_id", "taker_order_id",
        "maker_account_id", "taker_account_id", "taker_side", "match_id", "maker_fee",
        "maker_fee_currency_id", "maker_reward", "maker_reward_currency_id", "taker_fee",
        "taker_fee_currency_id", "traded_at", "inserted_at"], ts="iso"),
    "orders": T("cdc", "order_id", [
        "order_id", "account_id", "currency_pair_id", "order_side_id", "order_type",
        "quantity", "price", "filled_quantity", "order_status_type_id", "created_at",
        "updated_at"], ts="iso"),
    "crypto_deposits": T("cdc", "crypto_deposit_id", [
        "crypto_deposit_id", "account_id", "currency_id", "transaction_hash", "amount",
        "source_created_at", "confirmations", "fully_confirmed_by_wallet",
        "fully_confirmed_by_wallet_at", "balance_updated", "balance_updated_at", "inserted_at",
        "index_in_tx", "network_type", "under_review", "placed_under_review_at",
        "review_completed_at", "review_item_id", "review_declined", "deleted_at"], ts="iso"),
    "crypto_withdrawals": T("cdc", "crypto_withdrawal_id", [
        "crypto_withdrawal_id", "account_id", "currency_id", "send_address", "amount",
        "fee_amount", "transaction_hash", "priority", "balance_reserved",
        "balance_reserved_at", "send_requested", "send_requested_at", "sent", "sent_at",
        "confirmations", "failed", "failed_at", "failed_error_code", "reserved_rolled_back",
        "completed", "completed_at", "under_review", "placed_under_review_at",
        "review_completed_at", "review_item_id", "travel_rule_check_required",
        "network_type", "inserted_at"], ts="iso"),
    "bank_deposits": T("cdc", "bank_deposit_id", [
        "bank_deposit_id", "account_id", "currency_id", "amount", "method",
        "external_reference", "status", "created_at", "updated_at", "completed_at"], ts="iso"),
    "bank_withdrawals": T("cdc", "bank_withdrawal_id", [
        "bank_withdrawal_id", "account_id", "currency_id", "amount", "bank_account_masked",
        "status", "created_at", "updated_at", "completed_at"], ts="iso"),
    "internal_transfers": T("cdc", "transfer_id", [
        "transfer_id", "identifier", "sender_account_id", "recipient_account_id", "amount",
        "currency_id", "initiated_at", "updated_at", "anonymous", "under_review",
        "placed_under_review_at", "review_completed_at", "review_item_id",
        "total_reversed_amount"], ts="iso"),
    "account_transactions": T("cdc", "transaction_id", [
        "transaction_id", "account_id", "credit_currency_id", "credit_value",
        "debit_currency_id", "debit_value", "fee_currency_id", "fee_value",
        "transaction_type_id", "event_at", "inserted_at", "deleted_at", "internal_reference",
        "parent_id", "unique_id", "additional_info", "additional_info_raw"], ts="iso"),
    # ------------------------------------------------- incremental by updated_at
    "accounts": T("incremental_updated_at", "account_id", [
        "account_id", "account_identifier", "primary_account_id", "account_type_id", "label",
        "kyc_level_id", "kyc_level_changed_at", "activated", "created_at", "updated_at",
        "account_settings", "deleted_at"], ts="utc_naive"),
    "account_profiles": T("incremental_updated_at", "profile_id", [
        "profile_id", "account_id", "first_name", "last_name", "email", "date_of_birth",
        "address_line_1", "city", "postcode", "residential_country",
        "identity_issuing_country", "national_id", "region", "signup_channel",
        "fee_tier_code", "status", "preferredFiatCurrencyId", "created_at", "updated_at",
        "deleted_at", "phone"], ts="profiles"),
    "kyc_checks": T("incremental_updated_at", "check_id", [
        "check_id", "account_id", "provider", "check_type", "status", "result_reason",
        "risk_rating", "reviewed_by", "created_at", "updated_at"], ts="london_naive"),
    "review_items": T("incremental_updated_at", "review_item_id", [
        "review_item_id", "review_item_type_id", "review_status_id", "review_item_type_name",
        "review_status_name", "inserted_at", "updated_at"], ts="utc_naive"),
    # -------------------------------------------------------- append-only
    "corporates": T("append_only", "corporate_id", [
        "corporate_id", "account_id", "company_name", "company_type", "purpose",
        "nature_of_business", "registration_number", "country_of_registration",
        "source_of_wealth", "source_of_funds", "created_at"], created="created_at"),
    "referrals": T("append_only", "referral_id", [
        "referral_id", "referrer_account_id", "referred_account_id", "created_at"],
        created="created_at"),
    "kyc_level_audits": T("append_only", "audit_id", [
        "audit_id", "account_id", "kyc_level_id", "override", "override_by",
        "override_comment", "created_at"], created="created_at"),
    "review_flags": T("append_only", "review_flag_id", [
        "review_flag_id", "review_item_id", "flag", "additional_info", "inserted_at"],
        created="inserted_at"),
    "review_audits": T("append_only", "review_audit_id", [
        "review_audit_id", "review_item_id", "updated_by", "description",
        "new_review_status_id", "inserted_at"], ts="utc_naive", created="inserted_at"),
    "onramp_partner_deposits": T("append_only", "onramp_deposit_id", [
        "onramp_deposit_id", "partner_transaction_id", "wallet_address",
        "receive_currency_id", "fee_currency_id", "receive_amount", "fee_amount",
        "target_account_id", "sub_account_id", "transaction_date", "created_at"],
        created="created_at"),
}
KEY_EXTRACTS = ["accounts", "account_profiles", "kyc_checks"]
TS_FORMATS = {"iso": ts_iso_z, "postgres": ts_postgres, "utc_naive": ts_utc_naive,
              "london_naive": ts_london_naive}


def value(entity: Entity, snap: dict, col: str, pk: str):
    if col == pk and pk != "order_id":
        return entity.id
    v = snap.get(col)
    if isinstance(v, Entity):
        return v.row["order_id"] if v.table == "orders" else v.id
    if isinstance(v, Ref):
        return f"{v.prefix}:{v.entity.id}"
    if isinstance(v, dict):
        return json.dumps(v, separators=(",", ":"))
    return v


def state_at(changes: list[Change], cutoff: datetime) -> dict[Entity, Change]:
    latest: dict[Entity, Change] = {}
    for ch in changes:
        if ch.commit_ts < cutoff:
            prev = latest.get(ch.entity)
            if prev is None or (ch.commit_ts, ch.seq) > (prev.commit_ts, prev.seq):
                latest[ch.entity] = ch
    return latest


class Extractor:
    def __init__(self, world: World, out: Path, migrations_dir: Path):
        self.w = world
        self.out = out
        self.migrations = read_migrations(migrations_dir)
        self.rng = random.Random(f"{world.seed}:extract")
        self.files: dict[str, dict] = defaultdict(dict)
        self._previous_balances: dict = {}
        self._assign_lsns()

    def _assign_lsns(self) -> None:
        """The CDC tool reads the write-ahead log in commit order; the log sequence number
        is the authoritative order of changes, even when updated_at is wrong."""
        cdc = [t for t, spec in TABLES.items() if spec["pattern"] == "cdc"]
        all_changes = sorted((ch for t in cdc for ch in self.w.changes[t]
                              if ch.commit_ts < c.CUTOFF_2), key=lambda ch: (ch.commit_ts, ch.seq))
        lsn = 23_456_789_000
        for ch in all_changes:
            lsn += self.rng.randint(40, 400)
            ch.lsn = lsn

    def run(self) -> None:
        for b in c.BATCHES:
            folder = self.out / "oltp" / b["batch_id"]
            for table, spec in TABLES.items():
                {"cdc": self._cdc, "incremental_updated_at": self._incremental,
                 "append_only": self._append}[spec["pattern"]](b, folder, table, spec)
            self._balances(b, folder)
            self._snapshots(b, folder)

    def _write(self, folder: Path, name: str, pattern: str, columns, rows) -> None:
        written = write_csv(folder / name, columns, rows)
        self.files[folder.name][name] = {"pattern": pattern, **written}

    def _fmt(self, spec, snap):
        if spec["ts"] == "profiles":
            return ts_london_offset if snap.get("signup_channel") == "legacy_web" else ts_postgres
        return TS_FORMATS[spec["ts"]]

    def _row(self, spec, e, snap, cols, bools="pg") -> list[str]:
        fmt = self._fmt(spec, snap)
        out = []
        for col in cols:
            if col == "marketing_opt_in":
                v = None if e.created_at < c.MIGRATION_TIME else (e.id * 2654435761) % 3 != 0
            else:
                v = value(e, snap, col, spec["pk"])
            if isinstance(v, bool) and bools == "json":
                out.append("true" if v else "false")  # Debezium writes JSON booleans
            else:
                out.append(cell(v, fmt))
        return out

    # ------------------------------------------------------------------ CDC
    def _cdc(self, b, folder, table, spec) -> None:
        cols = list(spec["columns"])
        out_cols = list(cols)
        if table == "crypto_withdrawals" and b["cutoff"] > c.MIGRATION_TIME:
            out_cols[out_cols.index("send_address")] = "destination_address"
            self.w.problems.add(
                "schema_change_rename", "oltp/crypto_withdrawals", b["batch_id"],
                "Flyway V10 renamed send_address to destination_address. A breaking change: "
                "models selecting the old name fail.")
        first = b["batch_id"] == "batch_001"
        changes = sorted((ch for ch in self.w.changes[table]
                          if ch.commit_ts < b["cutoff"] and (first or ch.commit_ts >= b["start"])),
                         key=lambda ch: ch.lsn)
        if table == "trades" and not first:
            previous = sorted((ch for ch in self.w.changes[table] if ch.commit_ts < b["start"]),
                              key=lambda ch: ch.lsn)[-25:]
            for ch in previous:
                self.w.problems.add(
                    "cdc_replay_duplicate", "oltp/trades", "batch_002",
                    "CDC event re-delivered after a connector restart (same _lsn as in "
                    "batch_001). Deduplicate on _lsn.", ch)
            changes = previous + changes
        rows = []
        for ch in changes:
            vals = self._row(spec, ch.entity, ch.snapshot, cols, bools="json")
            vals += [ch.op, str(ch.lsn), str(int(ch.commit_ts.timestamp() * 1000))]
            rows.append(vals)
        self._write(folder, f"{table}.csv", "cdc", out_cols + CDC_META, rows)

    # ---------------------------------------------------------- incremental
    def _incremental(self, b, folder, table, spec) -> None:
        first = b["batch_id"] == "batch_001"
        cols = list(spec["columns"])
        if table == "account_profiles" and b["cutoff"] > c.MIGRATION_TIME:
            cols.append("marketing_opt_in")
            self.w.problems.add("schema_change_add_column", "oltp/account_profiles",
                                b["batch_id"], "Flyway V11 added marketing_opt_in. Additive: "
                                "log it, do not fail.")
        state = state_at(self.w.changes[table], b["cutoff"])
        rows, keys = [], []
        for e in sorted(state, key=lambda x: x.id):
            ch = state[e]
            if ch.op == "delete":
                continue
            keys.append([str(e.id)])
            if first or b["start"] <= ch.commit_ts < b["cutoff"]:
                rows.append(self._row(spec, e, ch.snapshot, cols))
        if first and table == "account_profiles":
            for i in sorted(self.rng.sample(range(len(rows)), 3), reverse=True):
                rows.insert(i + 1, list(rows[i]))
                self.w.problems.add(
                    "duplicate_rows_in_extract", "oltp/account_profiles", "batch_001",
                    "Exact duplicate row in the batch extract (fan-out in the extract "
                    "query). Deduplicate on the primary key.", int(rows[i][0]))
        self._write(folder, f"{table}.csv", "incremental_updated_at", cols, rows)
        if table in KEY_EXTRACTS:
            self._write(folder, f"{table}_keys.csv", "primary_keys", [spec["pk"]], keys)

    # --------------------------------------------------------- append-only
    def _append(self, b, folder, table, spec) -> None:
        first = b["batch_id"] == "batch_001"
        rows = []
        for e in sorted(self.w.entities[table], key=lambda x: x.id):
            created = e.row[spec["created"]]
            if created < b["cutoff"] and (first or created >= b["start"]):
                rows.append(self._row(spec, e, e.row, spec["columns"]))
        self._write(folder, f"{table}.csv", "append_only", spec["columns"], rows)

    # ------------------------------------------------------------- balances
    def _balances(self, b, folder) -> None:
        cutoff = b["cutoff"]
        totals: dict = defaultdict(Decimal)
        touches: dict = defaultdict(list)
        for ch in state_at(self.w.changes["account_transactions"], cutoff).values():
            s = ch.snapshot
            if s["deleted_at"] is not None:
                continue
            acct = s["account_id"]
            for side, sign in (("credit", 1), ("debit", -1), ("fee", -1)):
                cid = s[f"{side}_currency_id"]
                if cid:
                    key = (acct, c.CURRENCY_BY_ID[cid])
                    totals[key] += sign * s[f"{side}_value"]
                    touches[key].append(s["event_at"])
        reserved: dict = defaultdict(Decimal)
        withdraw_reserved: dict = defaultdict(Decimal)
        for ch in self.w.changes["orders"]:
            if ch.commit_ts < cutoff:
                s = ch.snapshot
                base, quote = c.PAIRS[s["currency_pair_id"] - 1]
                asset = base if s["order_side_id"] == 2 else quote
                touches[(s["account_id"], asset)].append(s["updated_at"])
        for ch in state_at(self.w.changes["orders"], cutoff).values():
            s = ch.snapshot
            if s["order_status_type_id"] in (1, 2):
                base, quote = c.PAIRS[s["currency_pair_id"] - 1]
                remaining = s["quantity"] - s["filled_quantity"]
                if s["order_side_id"] == 2:
                    reserved[(s["account_id"], base)] += remaining
                else:
                    px = s["price"] or self.w.market.price(base, quote, s["created_at"])
                    reserved[(s["account_id"], quote)] += (remaining * px).quantize(c.Q2)
        for table in ("crypto_withdrawals", "bank_withdrawals"):
            for ch in self.w.changes[table]:
                if ch.commit_ts < cutoff:
                    s = ch.snapshot
                    touches[(s["account_id"], c.CURRENCY_BY_ID[s["currency_id"]])].append(
                        ch.commit_ts)
            for ch in state_at(self.w.changes[table], cutoff).values():
                s = ch.snapshot
                pending = (s["status"] == "pending" if table == "bank_withdrawals" else
                           not s["completed"] and not s["failed"])
                if pending:
                    extra = s.get("fee_amount") or Decimal(0)
                    withdraw_reserved[(s["account_id"], c.CURRENCY_BY_ID[s["currency_id"]])] += (
                        s["amount"] + extra)

        ids, first_touch = self._balance_ids()
        rows = []
        bug_rng = random.Random(f"{self.w.seed}:balance_bug:{b['batch_id']}")
        for key in sorted(totals, key=lambda k: ids[k]):
            acct, ccy = key
            q = c.Q8 if ccy in c.CRYPTO else c.Q2
            total, res, wres = totals[key], reserved[key], withdraw_reserved[key]
            values = ((total - res - wres).quantize(q), res.quantize(q), wres.quantize(q))
            last = max(t for t in touches[key] if t < cutoff)
            previous = self._previous_balances.get(key)
            if b["batch_id"] == "batch_001":
                self._previous_balances[key] = values
            elif (last >= b["start"] and first_touch[key] < b["start"] and previous is not None
                  and previous != values and bug_rng.random() < 0.10):
                # A settlement code path changes the balance without touching updated_at.
                last = max(t for t in touches[key] if t < b["start"])
                self.w.problems.add(
                    "updated_at_not_bumped", "oltp/balance_snapshots", "batch_002",
                    "Balance changed on 30 November but updated_at still shows an earlier "
                    "time. Only a row hash comparison catches this.", ids[key])
            rows.append([str(ids[key]), str(acct.id), str(c.CURRENCY_IDS[ccy]), ccy,
                         cell(values[0]), cell(values[1]), cell(values[2]), "0", "0", "0",
                         ts_postgres(first_touch[key]), ts_postgres(last)])
        self._write(folder, "balance_snapshots.csv", "full_extract",
                    ["balance_snapshot_id", "account_id", "currency_id", "currency",
                     "available_amount", "reserved_amount", "withdraw_reserved_amount",
                     "lend_reserved_amount", "borrow_collateral_reserved_amount",
                     "borrowed_amount", "inserted_at", "updated_at"], rows)

    def _balance_ids(self):
        if not hasattr(self, "_ids"):
            first: dict = {}
            for e in self.w.entities["account_transactions"]:
                for side in ("credit", "debit", "fee"):
                    cid = e.row[f"{side}_currency_id"]
                    if cid:
                        key = (e.row["account_id"], c.CURRENCY_BY_ID[cid])
                        t = e.row["event_at"]
                        if t < c.CUTOFF_2 and (key not in first or t < first[key]):
                            first[key] = t
            order = sorted(first, key=lambda k: (first[k], k[0].id, k[1]))
            self._ids = {k: i for i, k in enumerate(order, start=1)}
            self._first = first
        return self._ids, self._first

    # ------------------------------------------------------------ snapshots
    def _snapshots(self, b, folder) -> None:
        launch = datetime(2026, 8, 20, 9, 0, tzinfo=c.UTC)
        cur = []
        for code, cid in c.CURRENCY_IDS.items():
            fiat = code in c.FIAT
            name = c.FIAT_NAMES[code] if fiat else c.CRYPTO[code]["name"]
            cur.append([str(cid), code, code, name, "fiat" if fiat else "crypto",
                        "2" if fiat else "8", "2" if fiat else "8", "t",
                        "f" if fiat else "t", ts_postgres(launch), ts_postgres(launch)])
        self._write(folder, "currencies.csv", "full_snapshot",
                    ["currency_id", "symbol", "short_name", "long_name", "currency_type",
                     "decimal_places", "supported_withdraw_decimal_places", "is_active",
                     "allow_borrow", "inserted_at", "updated_at"], cur)
        pairs = []
        for (base, quote), pid in zip(c.PAIRS, c.PAIR_IDS.values(), strict=True):
            pairs.append([str(pid), base + quote, str(c.CURRENCY_IDS[base]),
                          str(c.CURRENCY_IDS[quote]), "t", "0.00001", "0.01", "8", "f",
                          ts_postgres(launch), ts_postgres(launch)])
        self._write(folder, "currency_pairs.csv", "full_snapshot",
                    ["currency_pair_id", "symbol", "base_currency_id", "quote_currency_id",
                     "active", "min_base_amount", "tick_size", "base_decimal_places",
                     "margin_trading_allowed", "inserted_at", "updated_at"], pairs)

        tiers = []
        for code, name, vol, maker, taker, _w in c.FEE_TIERS_BATCH_1:
            rebate = c.VIP_MAKER_REBATE_BPS if code == "vip" else Decimal("0")
            if b["cutoff"] > c.FEE_TIER_CHANGE_TIME:
                if code == "legacy":
                    continue
                if code == "gold":
                    taker = c.GOLD_TAKER_BPS_FROM_BATCH_2
            tiers.append([code, name, cell(vol), cell(maker), cell(taker), cell(rebate)])
        self._write(folder, "fee_tiers.csv", "full_snapshot",
                    ["tier_code", "tier_name", "min_30d_volume_gbp", "maker_fee_bps",
                     "taker_fee_bps", "maker_rebate_bps"], tiers)
        if b["cutoff"] > c.FEE_TIER_CHANGE_TIME:
            self.w.problems.add("snapshot_change", "oltp/fee_tiers", b["batch_id"],
                                "Legacy tier removed and gold's taker fee raised from 8 to 9 "
                                "bps. Compare snapshots to detect it.")

        for name, mapping in [("order_sides", c.ORDER_SIDES),
                              ("order_status_types", c.ORDER_STATUSES),
                              ("transaction_types", c.TRANSACTION_TYPES),
                              ("kyc_levels", c.KYC_LEVELS),
                              ("review_statuses", c.REVIEW_STATUSES)]:
            self._write(folder, f"{name}.csv", "full_snapshot", ["id", "name"],
                        [[str(k), v] for k, v in sorted(mapping.items())])

        internal = sorted(((a.id, kind) for a, kind in self.w.internal.items()))
        self._write(folder, "internal_accounts.csv", "full_snapshot",
                    ["account_id", "internal_type", "is_staff"],
                    [[str(i), kind, "t" if kind == "staff" else "f"] for i, kind in internal])

        hist = []
        for rank, m in enumerate(self.migrations, start=1):
            if m["installed_on"] < b["cutoff"]:
                hist.append([str(rank), m["version"], m["description"], "SQL", m["script"],
                             str(m["checksum"]), "flyway", ts_postgres(m["installed_on"]),
                             str(m["execution_time"]), "t"])
        self._write(folder, "flyway_schema_history.csv", "full_snapshot",
                    ["installed_rank", "version", "description", "type", "script", "checksum",
                     "installed_by", "installed_on", "execution_time", "success"], hist)


def read_migrations(folder: Path) -> list[dict]:
    """Flyway's checksum is a CRC32 of the script, stored as a signed 32-bit integer."""
    pattern = re.compile(r"^V(\d+)__(.+)\.sql$")
    found = []
    for path in folder.glob("V*__*.sql"):
        m = pattern.match(path.name)
        if not m:
            continue
        crc = zlib.crc32(path.read_bytes())
        found.append({"version": m.group(1), "description": m.group(2).replace("_", " "),
                      "script": path.name, "checksum": crc - (1 << 32) if crc >= 1 << 31 else crc})
    found.sort(key=lambda x: int(x["version"]))
    for i, m in enumerate(found):
        if int(m["version"]) >= 10:
            m["installed_on"] = c.MIGRATION_TIME + timedelta(seconds=7 * (i - 8))
        else:
            m["installed_on"] = datetime(2026, 8, 20, 9, 0, tzinfo=c.UTC) + timedelta(hours=i)
        m["execution_time"] = 40 + (int(m["version"]) * 37) % 300
    return found
