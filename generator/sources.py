"""Non-OLTP sources: market data API, product event stream, partner data share, CRM export."""

import random
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
from faker import Faker

from . import config as c
from .formats import cell, sha256, write_csv, write_jsonl
from .simulate import Entity, World


def det_uuid(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4))


class Sources:
    def __init__(self, world: World, out: Path):
        self.w = world
        self.out = out
        self.files: dict[str, dict] = {}

    def run(self) -> None:
        self._market()
        self._events()
        self._partner_share()
        self._crm()

    # --------------------------------------------------------------- market
    def _market(self) -> None:
        rows = [[r["asset_code"], r["quote_currency"], str(r["open_time"]), cell(r["open"]),
                 cell(r["high"]), cell(r["low"]), cell(r["close"]), cell(r["volume"])]
                for r in self.w.market.price_feed_rows()]
        self.files["market/prices.csv"] = write_csv(
            self.out / "market" / "prices.csv",
            ["asset_code", "quote_currency", "open_time", "open", "high", "low", "close",
             "volume"], rows)
        for start, length in c.PRICE_OUTAGES:
            self.w.problems.add(
                "price_feed_outage", "market/prices", None,
                "Market data API outage: no candles in this window. Conversions during it "
                "fall back to the last observed price and get a lower freshness bucket.",
                {"from": start.isoformat(), "minutes": int(length.total_seconds() // 60)})

        fx = [[r["rate_hour"], r["base_currency"], r["quote_currency"], cell(r["rate"])]
              for r in self.w.market.fx_feed_rows()]
        self.files["market/fx_rates.csv"] = write_csv(
            self.out / "market" / "fx_rates.csv",
            ["rate_hour", "base_currency", "quote_currency", "rate"], fx)
        self.w.problems.add(
            "fx_weekend_gap", "market/fx_rates", None,
            "No FX rates from Friday 22:00 to Sunday 22:00 UTC (FX market closed). Weekend "
            "conversions use Friday's last rate and are tagged stale.")
        self.w.problems.add(
            "timezone_mix_epoch", "market/prices", None,
            "open_time is epoch seconds, unlike every other source.")

    # --------------------------------------------------------------- events
    def _events(self) -> None:
        """A product event stream (like Segment or Snowplow) landed as one JSONL file per
        received day. Late, out-of-order and duplicate events are normal here."""
        rng = random.Random(f"{self.w.seed}:events")
        lo = c.EVENTS_START - timedelta(days=3)
        platform_of = {"web": "web", "legacy_web": "web", "ios": "ios", "android": "android"}
        anon_ids: dict[Entity, str] = {}
        records = []

        def emit(occurred, cust, name, props, user_known=True):
            platform = platform_of[self.w.profile_of[cust].row["signup_channel"]]
            version = {"ios": rng.choice(["4.12.0", "4.12.1", "4.13.0"]),
                       "android": rng.choice(["4.9.3", "4.12.0", "4.13.0"]),
                       "web": "2026.11"}[platform]
            props = dict(props)
            if "amount" in props:
                amt = props["amount"]
                # Old Android builds send amounts as strings; everyone else sends numbers.
                old_build = tuple(int(x) for x in version.split(".")) < (4, 10)
                props["amount"] = (cell(amt) if platform == "android" and old_build
                                   else float(amt))
            if "pair" in props and platform == "web":
                props["pair"] = props["pair"].replace("/", "-")  # web uses BTC-GBP
            delay = timedelta(seconds=rng.uniform(0.2, 3))
            late = rng.random() < 0.03
            if late:
                delay = timedelta(hours=rng.uniform(1, 72))  # phone was offline
            rec = {
                "event_id": det_uuid(rng),
                "event_name": name,
                "user_id": cust.id if user_known else None,
                "anonymous_id": anon_ids.setdefault(cust, det_uuid(rng)),
                "occurred_at": occurred.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "received_at": (occurred + delay).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                "context": {"platform": platform, "app_version": version,
                            "device": {"os": {"ios": "iOS", "android": "Android",
                                              "web": "Browser"}[platform]}},
                "properties": props,
            }
            records.append((occurred + delay, rec, late))

        active_days = defaultdict(set)
        for ts, cust, name, props in self.w.activity:
            if not lo <= ts < c.CUTOFF_2:
                continue
            if name == "signup_completed":
                for k in range(2):
                    emit(ts - timedelta(minutes=5 - k), cust, "screen_viewed",
                         {"screen": ["landing", "signup"][k]}, user_known=False)
            clean = {k: v for k, v in props.items()}
            emit(ts, cust, name, clean)
            active_days[cust].add(ts.date())
        for cust, days in active_days.items():
            for d in sorted(days):
                for _ in range(rng.randint(1, 4)):
                    t = datetime(d.year, d.month, d.day, tzinfo=c.UTC) + timedelta(
                        seconds=rng.uniform(0, 86_399))
                    emit(t, cust, "app_opened", {})

        records = [r for r in records if c.EVENTS_START <= r[0] < c.CUTOFF_2]
        records.sort(key=lambda r: (r[0], r[1]["event_id"]))
        for _t, rec, late in records:
            if late:
                self.w.problems.add("late_event", "events", None,
                                    "Event received 1 to 72 hours after it occurred (device "
                                    "offline). Use a lookback window on received_at.",
                                    rec["event_id"])
        by_day: dict[date, list] = defaultdict(list)
        for t, rec, _late in records:
            by_day[t.date()].append(rec)
            if rng.random() < 0.01:
                # Client retried after a timeout: same event_id delivered twice.
                retry_t = t + timedelta(seconds=rng.uniform(1, 600))
                if retry_t < c.CUTOFF_2:
                    by_day[retry_t.date()].append(dict(rec))
                    self.w.problems.add("duplicate_event", "events", None,
                                        "Same event_id delivered twice (client retry). "
                                        "Deduplicate on event_id.", rec["event_id"])
        for d in sorted(by_day):
            recs = by_day[d]
            # Collectors flush in parallel, so lines inside a file are not in order.
            for i in range(0, len(recs) - 1, 50):
                chunk = recs[i:i + 50]
                rng.shuffle(chunk)
                recs[i:i + 50] = chunk
            name = f"events/received_date={d.isoformat()}/events.jsonl"
            self.files[name] = write_jsonl(self.out / name, recs)
        self.w.problems.add("out_of_order_events", "events", None,
                            "Lines within each file are not in occurred_at or received_at "
                            "order.")
        self.w.problems.add("inconsistent_event_schema", "events", None,
                            "properties.amount is a string from Android builds older than "
                            "4.10 and a number elsewhere; web sends pairs as BTC-GBP, apps as "
                            "BTC/GBP.")

    # -------------------------------------------------------- partner share
    def _partner_share(self) -> None:
        """Daily settlements from the payment partner, shared as Parquet (like a Snowflake
        data share or a BigQuery export). Typed decimals, partitioned by month."""
        rng = random.Random(f"{self.w.seed}:partner")
        latest = {}
        for ch in self.w.changes["bank_deposits"]:
            if ch.commit_ts < c.CUTOFF_2:
                latest[ch.entity] = ch
        deposits = sorted((e for e, ch in latest.items()
                           if ch.op != "delete" and ch.snapshot["status"] == "completed"
                           and ch.snapshot["method"] in ("bank_transfer", "card")),
                          key=lambda e: e.id)
        n_breaks = max(3, self.w.n_customers // 1000)
        missing = set(rng.sample(deposits, n_breaks))
        mismatched = set(rng.sample([d for d in deposits if d not in missing], n_breaks))
        rows = []
        for dep in deposits:
            s = latest[dep].snapshot
            settle = next_business_day(s["completed_at"].date())
            if settle >= c.CUTOFF_2.date():
                continue
            if dep in missing:
                self.w.problems.add("settlement_missing", "partner_share/settlements", None,
                                    "Completed deposit with no settlement from the partner.",
                                    dep)
                continue
            gross = s["amount"]
            if dep in mismatched:
                gross = gross - Decimal(str(rng.choice([0.01, 0.5, 1.0])))
                self.w.problems.add("settlement_amount_mismatch", "partner_share/settlements",
                                    None, "Settled gross amount differs from the deposit.", dep)
            fee = (gross * Decimal("0.015")).quantize(c.Q2) if s["method"] == "card" else Decimal(
                "0.00")
            rows.append(self._settlement(rng, s["external_reference"],
                                         dep.row["_ccy"], gross, fee,
                                         settle))
        for _ in range(n_breaks):
            ref = f"BT{rng.randint(0, 10**10 - 1):010d}"
            self.w.problems.add("settlement_orphan", "partner_share/settlements", None,
                                "Settlement for a reference the exchange has no deposit for.",
                                ref)
            rows.append(self._settlement(rng, ref, "GBP",
                                         Decimal(str(rng.uniform(20, 500))).quantize(c.Q2),
                                         Decimal("0.00"), date(2026, 11, 2)))
        rows.sort(key=lambda r: (r["settlement_date"], r["merchant_reference"]))
        dec = pa.decimal128(18, 2)
        schema = pa.schema([("settlement_id", pa.string()), ("partner_reference", pa.string()),
                            ("merchant_reference", pa.string()), ("currency", pa.string()),
                            ("gross_amount", dec), ("fee_amount", dec), ("net_amount", dec),
                            ("settled_at", pa.timestamp("us", tz="UTC")),
                            ("settlement_date", pa.date32())])
        by_month = defaultdict(list)
        for r in rows:
            by_month[r["settlement_date"].strftime("%Y-%m")].append(r)
        for month, recs in sorted(by_month.items()):
            table = pa.Table.from_pylist(recs, schema=schema)
            rel = f"partner_share/settlements/settlement_month={month}/part-000.parquet"
            path = self.out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            pq.write_table(table, path)
            self.files[rel] = {"rows": len(recs), "sha256": sha256(path)}

    def _settlement(self, rng, ref, ccy, gross, fee, settle: date) -> dict:
        return {
            "settlement_id": det_uuid(rng),
            "partner_reference": f"PSP-{rng.randint(0, 10**9 - 1):09d}",
            "merchant_reference": ref,
            "currency": ccy,
            "gross_amount": gross,
            "fee_amount": fee,
            "net_amount": gross - fee,
            "settled_at": datetime(settle.year, settle.month, settle.day, 6, 0, tzinfo=c.UTC),
            "settlement_date": settle,
        }

    # ------------------------------------------------------------------ CRM
    def _crm(self) -> None:
        """A HubSpot-style contacts export. Keyed by email, not by customer id, and kept up
        to date by hand, so matching it to customers is the hard part."""
        rng = random.Random(f"{self.w.seed}:crm")
        fake = Faker("en_GB")
        fake.seed_instance(self.w.seed + 7)
        # Contacts belong to customers: the profile of each primary account. The CRM's
        # exchange_customer_id is the primary account id.
        customers = [prof for prof in sorted(self.w.entities["account_profiles"],
                                             key=lambda e: e.id)
                     if prof.created_at < c.CUTOFF_2
                     and prof.row["account_id"] not in self.w.internal]
        rows = []

        def contact(email, first, last, phone, stage, created, cust_id):
            modified = created + timedelta(days=rng.uniform(0, 30))
            modified = min(modified, c.CUTOFF_2 - timedelta(minutes=1))
            return [str(rng.randint(10**8, 10**9 - 1)), email, first, last, phone or "", stage,
                    rng.choice(["NEW", "OPEN", "IN_PROGRESS", "CONNECTED", ""]),
                    str(rng.choice([71234, 71235, 71240, 71311])),
                    created.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                    modified.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z",
                    "" if cust_id is None else str(cust_id)]

        for cu in customers:
            if rng.random() > 0.6:
                continue
            r = cu.row
            email = r["email"]
            if rng.random() < 0.05:
                email = email.upper() if rng.random() < 0.5 else email.title()
                self.w.problems.add("crm_email_case", "saas/crm_contacts", None,
                                    "CRM email differs in case from the exchange's email.",
                                    cu.row["account_id"])
            cust_id = cu.row["account_id"].id
            if rng.random() < 0.10:
                cust_id = None
                self.w.problems.add("crm_missing_customer_id", "saas/crm_contacts", None,
                                    "Contact is a customer but exchange_customer_id is blank; "
                                    "match on normalised email.", cu.row["account_id"])
            created = cu.created_at + timedelta(minutes=rng.uniform(1, 600))
            rows.append(contact(email, r["first_name"], r["last_name"], r["phone"],
                                "customer", min(created, c.CUTOFF_2 - timedelta(hours=1)),
                                cust_id))
            if rng.random() < 0.02:
                rows.append(contact(r["email"].lower(), r["first_name"], r["last_name"], None,
                                    "lead", cu.created_at - timedelta(days=rng.uniform(1, 30)),
                                    None))
                self.w.problems.add("crm_duplicate_contact", "saas/crm_contacts", None,
                                    "Two CRM contacts for the same person (an old lead and the "
                                    "customer record).", cu.row["account_id"])
        for i in range(max(50, self.w.n_customers // 5)):
            first, last = fake.first_name(), fake.last_name()
            created = c.WINDOW_START + timedelta(days=rng.uniform(0, 90))
            rows.append(contact(f"lead.{i + 1}@example.net", first, last, None,
                                rng.choice(["lead", "marketingqualifiedlead"]), created, None))
        rows.sort(key=lambda r: r[0])
        self.files["saas/crm_contacts.csv"] = write_csv(
            self.out / "saas" / "crm_contacts.csv",
            ["hs_object_id", "email", "firstname", "lastname", "phone", "lifecyclestage",
             "hs_lead_status", "hubspot_owner_id", "createdate", "lastmodifieddate",
             "exchange_customer_id"], rows)


def next_business_day(d: date) -> date:
    d = d + timedelta(days=1)
    while d.weekday() >= 5:
        d = d + timedelta(days=1)
    return d
