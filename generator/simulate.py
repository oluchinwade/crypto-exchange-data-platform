"""Simulate the exchange's production database, change by change.

The shape follows how real exchange databases are built:

* Integer lookup ids (currency_id, currency_pair_id, order_side_id, transaction type ids)
  instead of readable codes.
* An account hierarchy: a customer is a primary account; sub-accounts point to it.
* One row per trade with both sides on it (maker and taker accounts, fees and rebates).
  Customers trade against a market maker account, which is internal and must be excluded
  from customer metrics, as must staff accounts.
* A ledger (account_transactions) records every balance movement as credit, debit and fee,
  with a nested JSON column. Balances are derived from it. Corrections are new ledger rows
  (reversals) or soft deletes, never edits to the trade.
* Separate tables per money-movement rail: bank deposits and withdrawals (status column),
  crypto deposits and withdrawals (flag and timestamp pairs per lifecycle step), internal
  transfers between accounts, and deposits through a card on-ramp partner.
* A compliance review workflow: large or unusual movements are held for review.

Every change is recorded with the time it happened, so the extract module can cut the
history into nightly batches the way each extraction pattern would really see it.
"""

from __future__ import annotations

import itertools
import json
import random
import unicodedata
import uuid
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from faker import Faker

from . import config as c
from .market import Market, price_precision

CDC_TABLES = {"trades", "orders", "crypto_deposits", "crypto_withdrawals", "bank_deposits",
              "bank_withdrawals", "internal_transfers", "account_transactions"}
CID = c.CURRENCY_IDS


class Entity:
    """One row in a source table. Integer ids are assigned after the simulation, in
    creation order, like a Postgres serial column."""

    __slots__ = ("table", "row", "id", "seq", "created_at", "deleted_ts", "last_commit")

    def __init__(self, table: str, row: dict, seq: int, created_at: datetime):
        self.table, self.row, self.seq, self.created_at = table, row, seq, created_at
        self.id = None
        self.deleted_ts = None
        self.last_commit = None


class Ref:
    """A reference written as text, for example internal_reference = 'trade:123'."""

    __slots__ = ("prefix", "entity")

    def __init__(self, prefix: str, entity: Entity):
        self.prefix, self.entity = prefix, entity


class Change:
    """One committed change to a row: the unit a CDC tool would emit."""

    __slots__ = ("entity", "op", "commit_ts", "snapshot", "seq", "lsn")

    def __init__(self, entity, op, commit_ts, snapshot, seq):
        self.entity, self.op, self.commit_ts = entity, op, commit_ts
        self.snapshot, self.seq, self.lsn = snapshot, seq, None


class Problems:
    """Registry of deliberate data problems, written to the manifest so tests can prove
    each one is handled downstream."""

    def __init__(self):
        self.items: dict[tuple[str, str], dict] = {}

    def add(self, pid: str, source: str, batch: str | None, description: str, key=None):
        item = self.items.setdefault(
            (pid, source), {"id": pid, "source": source, "batch": batch,
                            "description": description, "keys": []})
        if key is not None:
            item["keys"].append(key)


def ascii_slug(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return "".join(ch for ch in norm.lower() if ch.isalnum())


class World:
    def __init__(self, seed: int, n_customers: int):
        self.seed = seed
        self.n_customers = n_customers
        self.rng = random.Random(f"{seed}:world")
        self.market = Market(seed)
        self._seq = itertools.count()
        self.entities: dict[str, list[Entity]] = defaultdict(list)
        self.changes: dict[str, list[Change]] = defaultdict(list)
        self.activity: list[tuple] = []  # (ts, primary account, event_name, properties)
        self.problems = Problems()
        self.profile_of: dict[Entity, Entity] = {}      # primary account -> profile
        self.sub_accounts: dict[Entity, list[Entity]] = defaultdict(list)
        self.bal: dict[Entity, dict] = defaultdict(lambda: defaultdict(Decimal))
        self.last_action_end: dict[Entity, datetime] = {}
        self.trade_ledger: dict[Entity, list[Entity]] = {}  # trade -> its ledger rows
        self.customers: list[Entity] = []  # primary accounts of real customers, in order
        self.internal: dict[Entity, str] = {}
        self.fakers = {}
        for i, loc in enumerate(sorted({lc for r in c.REGIONS.values() for lc in r["locales"]})):
            f = Faker(loc)
            f.seed_instance(seed * 100 + i)
            # Faker's it_IT city list is built from a Python set, so its order changes from
            # run to run. Sorting it keeps the output identical on every machine.
            for provider in f.providers:
                if isinstance(getattr(provider, "cities", None), list):
                    provider.cities = sorted(provider.cities)
            self.fakers[loc] = f

    # ------------------------------------------------------------- recording
    def uid(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128), version=4))

    def jitter(self) -> timedelta:
        return timedelta(milliseconds=self.rng.randint(1, 900))

    def new(self, table: str, t: datetime, ts_cols=("created_at", "updated_at"), **row) -> Entity:
        for col in ts_cols:
            row.setdefault(col, t)
        e = Entity(table, row, next(self._seq), t)
        self.entities[table].append(e)
        self._record(e, "insert", t)
        return e

    def update(self, e: Entity, t: datetime, bump: str | None = "updated_at", **updates):
        prev = e.row.get(bump) if bump else None
        e.row.update(updates)
        if bump:
            e.row[bump] = t
        skewed = False
        if bump and e.table in CDC_TABLES and prev and self.rng.random() < 0.004:
            # The application server's clock was behind, so updated_at went backwards.
            e.row[bump] = prev - timedelta(seconds=self.rng.randint(1, 30))
            skewed = True
        ch = self._record(e, "update", t)
        if skewed:
            self.problems.add(
                "clock_skew_updated_at", f"oltp/{e.table}", None,
                "updated_at on this change is earlier than on the previous version of the "
                "row (application clock skew). Order CDC changes by _lsn, not updated_at.", ch)
        return ch

    def delete(self, e: Entity, t: datetime) -> Change:
        e.deleted_ts = t
        return self._record(e, "delete", t)

    def _record(self, e: Entity, op: str, t: datetime) -> Change:
        commit = t + self.jitter() if e.table in CDC_TABLES else t
        if e.last_commit is not None and commit <= e.last_commit:
            commit = e.last_commit + timedelta(milliseconds=1)  # commits to one row are ordered
        e.last_commit = commit
        ch = Change(e, op, commit, dict(e.row), next(self._seq))
        self.changes[e.table].append(ch)
        return ch

    def log(self, ts, primary, name, **props):
        self.activity.append((ts, primary, name, props))

    def gbp_value(self, ccy: str, amount: Decimal, t: datetime) -> Decimal:
        if ccy == "GBP":
            return amount
        if ccy in c.FIAT:
            return amount / self.market.gbp_rate(ccy, t)
        return amount * self.market.price(ccy, "GBP", t)

    # ------------------------------------------------------------ the ledger
    def ledger(self, t, account, tx_type, credit=None, debit=None, fee=None, ref=None,
               parent=None, info=None) -> Entity:
        """Write one ledger row and move the running balance. credit, debit and fee are
        (currency, amount) pairs."""
        row = {
            "account_id": account,
            "credit_currency_id": CID[credit[0]] if credit else None,
            "credit_value": credit[1] if credit else None,
            "debit_currency_id": CID[debit[0]] if debit else None,
            "debit_value": debit[1] if debit else None,
            "fee_currency_id": CID[fee[0]] if fee else None,
            "fee_value": fee[1] if fee else None,
            "transaction_type_id": c.TX[tx_type],
            "event_at": t,
            "internal_reference": ref,
            "parent_id": parent.row["unique_id"] if parent else None,
            "unique_id": self.uid(),
            "deleted_at": None,
            "additional_info": info,
            "additional_info_raw": None,
        }
        if info is not None:
            raw = dict(info)
            if self.rng.random() < 0.005 and "costPerCoin" in raw:
                # The raw copy is written by a different service, which rounds the price.
                # A price that is already whole rounds to the same number: no mismatch.
                rounded = Decimal(raw["costPerCoin"]).quantize(Decimal("1"))
                raw["costPerCoin"] = str(rounded)
                row["_raw_mismatch"] = rounded != Decimal(info["costPerCoin"])
            row["additional_info_raw"] = json.dumps(raw, separators=(",", ":"))
        e = self.new("account_transactions", t, ts_cols=("inserted_at",), **row)
        if row.get("_raw_mismatch"):
            self.problems.add(
                "ledger_raw_json_mismatch", "oltp/account_transactions", None,
                "additional_info_raw disagrees with the parsed additional_info (a second "
                "service rounds costPerCoin). Trust the parsed column and flag the row.", e)
        if info is not None and "orderId" not in info:
            self.problems.add(
                "ledger_json_missing_key", "oltp/account_transactions", None,
                "additional_info has no orderId (written by an older service). Nested keys "
                "must be optional in staging.", e)
        bal = self.bal[account]
        if credit:
            bal[credit[0]] += credit[1]
        if debit:
            bal[debit[0]] -= debit[1]
        if fee:
            bal[fee[0]] -= fee[1]
        return e

    # -------------------------------------------------------------- the run
    def run(self) -> World:
        self._internal_accounts()
        self._simulate_customers()
        self._night_of_30_november()
        self._assign_ids()
        return self

    def _new_account(self, t, primary=None, account_type_id=1, label=None, fiat="GBP"):
        settings = {"fiatCurrency": fiat, "twoFactor": self.rng.random() < 0.7,
                    "notifications": {"email": True, "push": self.rng.random() < 0.5}}
        return self.new(
            "accounts", t,
            account_identifier=self.uid(), primary_account_id=primary,
            account_type_id=account_type_id, label=label, kyc_level_id=0,
            kyc_level_changed_at=None, activated=False,
            account_settings=json.dumps(settings, separators=(",", ":")), deleted_at=None)

    def _internal_accounts(self) -> None:
        t = c.WINDOW_START - timedelta(days=2)
        self.market_maker = self._new_account(t, account_type_id=3, label="market maker")
        self.update(self.market_maker, t, kyc_level_id=2, activated=True)
        self.internal[self.market_maker] = "market_maker"
        for ccy, amount in c.MARKET_MAKER_FUNDING.items():
            self.ledger(t + timedelta(hours=1), self.market_maker, "internal_funding",
                        credit=(ccy, amount), ref="treasury:launch-funding")

    # ------------------------------------------------------------ customers
    def _simulate_customers(self) -> None:
        span = (c.CUTOFF_2 - c.WINDOW_START).total_seconds()
        signups = sorted(c.WINDOW_START + timedelta(seconds=self.rng.random() * span)
                         for _ in range(self.n_customers))
        regions = list(c.REGIONS)
        weights = [c.REGIONS[r]["weight"] for r in regions]
        tiers = c.FEE_TIERS_BATCH_1
        for idx, t in enumerate(signups):
            region = self.rng.choices(regions, weights)[0]
            tier = self.rng.choices([x[0] for x in tiers], [x[5] for x in tiers])[0]
            if tier == "legacy" and t >= c.FEE_TIER_CHANGE_TIME:
                tier = "standard"
            primary = self._sign_up(idx, t, region, tier)
            self._customer_life(primary, t)

    def _sign_up(self, idx: int, t: datetime, region: str, tier: str) -> Entity:
        spec = c.REGIONS[region]
        rng = self.rng
        corporate = rng.random() < 0.03
        primary = self._new_account(t, account_type_id=2 if corporate else 1,
                                    fiat=spec["currency"])
        self.customers.append(primary)
        li = rng.randrange(len(spec["locales"]))
        fake = self.fakers[spec["locales"][li]]
        first, last = fake.first_name(), fake.last_name()
        if region == "UK":
            phone = f"+44 7700 900{rng.randint(0, 999):03d}"  # Ofcom drama range
        elif region == "US":
            phone = f"+1 202 555 01{rng.randint(0, 99):02d}"  # fictional range
        else:
            phone = fake.phone_number()
        channel = rng.choices(["web", "ios", "android", "legacy_web"], [0.35, 0.32, 0.28, 0.05])[0]
        country = spec["countries"][li]
        residential = None if rng.random() < 0.003 else country
        profile = self.new(
            "account_profiles", t,
            account_id=primary, first_name=first, last_name=last,
            email=f"{ascii_slug(first)}.{ascii_slug(last)}{idx + 1}@example."
                  f"{rng.choice(['com', 'org', 'net'])}",
            date_of_birth=(t - timedelta(days=rng.randint(18 * 365 + 5, 75 * 365))).date(),
            address_line_1=fake.street_address().replace("\n", ", "),
            city=fake.city(), postcode=fake.postcode(),
            residential_country=residential, identity_issuing_country=country,
            national_id=f"TEST-{region}-{rng.randint(0, 999_999_999):09d}",
            region=region, signup_channel=channel, fee_tier_code=tier,
            status="pending_kyc", preferredFiatCurrencyId=CID[spec["currency"]],
            deleted_at=None, phone=phone)
        self.profile_of[primary] = profile
        if residential is None:
            self.problems.add("null_required_field", "oltp/account_profiles", None,
                              "residential_country is null (required field).", profile)
        if channel == "legacy_web":
            self.problems.add(
                "timezone_mix_legacy_offset", "oltp/account_profiles", None,
                "Profiles created by the legacy web service: timestamps in Europe/London "
                "local time with an explicit offset instead of UTC.", profile)
        if corporate:
            self.new("corporates", t + timedelta(minutes=rng.uniform(5, 60)),
                     ts_cols=("created_at",), account_id=primary,
                     company_name=fake.company(), company_type=rng.choice(
                         ["private_limited", "partnership", "sole_trader", "fund"]),
                     purpose=rng.choice(["treasury", "trading", "payments"]),
                     nature_of_business=rng.choice(
                         ["software", "consulting", "retail", "investment", "other"]),
                     registration_number=f"TEST{rng.randint(0, 99_999_999):08d}",
                     country_of_registration=country,
                     source_of_wealth=rng.choice(["revenue", "investment", "inheritance"]),
                     source_of_funds=rng.choice(["operating_income", "capital", "loans"]))
        earlier = [p for p in self.customers[:-1] if p not in self.internal]
        if earlier and rng.random() < 0.15:
            referrer = earlier[rng.randrange(len(earlier))]
            self.new("referrals", t, ts_cols=("created_at",),
                     referrer_account_id=referrer, referred_account_id=primary)
        return primary

    def _set_kyc_level(self, primary, t, level, override=False, comment=None):
        self.update(primary, t, kyc_level_id=level, kyc_level_changed_at=t)
        staff = f"staff_{self.rng.randint(1, 12):02d}" if override else None
        self.new("kyc_level_audits", t, ts_cols=("created_at",), account_id=primary,
                 kyc_level_id=level, override=override, override_by=staff,
                 override_comment=comment)

    def _customer_life(self, primary: Entity, t0: datetime) -> None:
        rng = self.rng
        profile = self.profile_of[primary]
        self.log(t0, primary, "signup_completed", channel=profile.row["signup_channel"])
        t_kyc = t0 + timedelta(minutes=rng.uniform(1, 20))
        self.log(t_kyc, primary, "kyc_started")
        common = {"account_id": primary, "provider": "VerifyCo", "status": "pending",
                  "result_reason": None, "risk_rating": None, "reviewed_by": None}
        ident = self.new("kyc_checks", t_kyc, check_type="identity", **common)
        pep = self.new("kyc_checks", t_kyc, check_type="pep_sanctions", **common)
        dup = None
        if rng.random() < 0.005:  # the vendor's webhook fired twice
            dup = self.new("kyc_checks", t_kyc + timedelta(seconds=1), check_type="identity",
                           **common)
        t_res = t_kyc + timedelta(minutes=rng.uniform(2, 30))
        outcome = rng.choices(["passed", "failed", "manual_review"], [0.85, 0.05, 0.10])[0]
        reason = rng.choice(["document_expired", "name_mismatch", "image_quality"])
        for check in filter(None, (ident, dup)):
            self.update(check, t_res, status=outcome,
                        result_reason=None if outcome == "passed" else reason)
        pep_outcome = "passed" if rng.random() < 0.98 else "manual_review"
        self.update(pep, t_res, status=pep_outcome,
                    risk_rating=rng.choices(["low", "medium", "high"], [0.80, 0.17, 0.03])[0])
        if pep_outcome == "manual_review":
            self.update(pep, t_res + timedelta(hours=rng.uniform(2, 48)), status="passed",
                        reviewed_by=f"analyst_{rng.randint(1, 12):02d}")
        if outcome == "manual_review":
            t_res += timedelta(days=rng.uniform(1, 10))
            outcome = "passed" if rng.random() < 0.7 else "failed"
            analyst = f"analyst_{rng.randint(1, 12):02d}"
            for check in filter(None, (ident, dup)):
                self.update(check, t_res, status=outcome, reviewed_by=analyst,
                            result_reason=None if outcome == "passed" else reason)
        if outcome == "failed":
            self.update(profile, t_res, status="rejected")
            return

        self.update(profile, t_res, status="active")
        self.update(primary, t_res, activated=True)
        self._set_kyc_level(primary, t_res, 1)
        if rng.random() < 0.2:
            self._set_kyc_level(primary, t_res + timedelta(days=rng.uniform(1, 20)), 2)
        if rng.random() < 0.005:
            self._set_kyc_level(primary, t_res + timedelta(days=rng.uniform(1, 30)), 2,
                                override=True, comment="Enhanced checks completed offline")

        if sum(1 for v in self.internal.values() if v == "staff") < c.STAFF_ACCOUNTS:
            self.internal[primary] = "staff"
            profile_kind = "active"  # staff test the product: they must not count as customers
        else:
            profile_kind = rng.choices(["dormant", "casual", "active"], [0.30, 0.50, 0.20])[0]
        if profile_kind == "dormant":
            return
        rate = 0.4 if profile_kind == "casual" else 6.0
        end = t_res + timedelta(days=rng.expovariate(1 / (45 if profile_kind == "casual" else 90)))
        if rng.random() < 0.005:
            suspended_at = t_res + timedelta(days=rng.uniform(5, 40))
            self.update(profile, suspended_at, status="suspended")
            end = min(end, suspended_at)
        end = min(end, c.CUTOFF_2)
        big = profile_kind == "active"
        wants_sub = rng.random() < 0.10

        t = t_res + timedelta(hours=rng.uniform(0.5, 72))
        last = self._bank_deposit(primary, primary, t, big)
        while True:
            t = last + timedelta(days=rng.expovariate(rate))
            if t >= end:
                break
            last = self._next_action(primary, t, big, wants_sub)
        self.last_action_end[primary] = last

    def _fiat(self, primary) -> str:
        return c.CURRENCY_BY_ID[self.profile_of[primary].row["preferredFiatCurrencyId"]]

    def _next_action(self, primary, t, big, wants_sub) -> datetime:
        rng = self.rng
        bal = self.bal[primary]
        fiat = self._fiat(primary)
        held = [a for a in c.CRYPTO if bal[a] > 0]
        if bal[fiat] < 20 and not held:
            roll = rng.random()
            if roll < 0.7:
                return self._bank_deposit(primary, primary, t, big)
            if roll < 0.85:
                return self._onramp_deposit(primary, t)
            return self._crypto_deposit(primary, t)
        options = [("buy", 0.42), ("bank_deposit", 0.09), ("bank_withdrawal", 0.07),
                   ("crypto_deposit", 0.06), ("onramp", 0.04), ("transfer", 0.04)]
        if held:
            options += [("sell", 0.23), ("crypto_withdrawal", 0.05)]
        action = rng.choices([o[0] for o in options], [o[1] for o in options])[0]
        if action == "buy" and bal[fiat] >= 20:
            return self._order(primary, t, "buy", rng.choice(list(c.CRYPTO)))
        if action == "sell" and held:
            return self._order(primary, t, "sell", rng.choice(held))
        if action == "bank_withdrawal" and bal[fiat] >= 20:
            return self._bank_withdrawal(primary, t)
        if action == "crypto_withdrawal" and held:
            return self._crypto_withdrawal(primary, t, rng.choice(held))
        if action == "crypto_deposit":
            return self._crypto_deposit(primary, t)
        if action == "onramp":
            return self._onramp_deposit(primary, t)
        if action == "transfer" and bal[fiat] >= 50:
            return self._internal_transfer(primary, t, fiat, wants_sub)
        return self._bank_deposit(primary, primary, t, big)

    # --------------------------------------------------------- bank rails
    def _bank_deposit(self, primary, account, t, big) -> datetime:
        rng = self.rng
        ccy = self._fiat(primary)
        amount = Decimal(str(min(50_000, max(10, rng.lognormvariate(6.7 if big else 5.5, 1.0)))))
        amount = amount.quantize(c.Q2, ROUND_HALF_UP)
        method = "bank_transfer" if rng.random() < 0.7 else "card"
        ref = (f"BT{rng.randint(0, 10**10 - 1):010d}" if method == "bank_transfer"
               else f"CRD{rng.randint(0, 10**12 - 1):012d}")
        null_ccy = rng.random() < 0.002
        dep = self.new("bank_deposits", t, account_id=account,
                       currency_id=None if null_ccy else CID[ccy], amount=amount,
                       method=method, external_reference=ref, status="pending",
                       completed_at=None)
        dep.row["_ccy"] = ccy
        if null_ccy:
            self.problems.add("null_required_field", "oltp/bank_deposits", None,
                              "currency_id is null. Recoverable from the account's fiat "
                              "currency.", dep)
        self.log(t, primary, "deposit_started", amount=amount, currency=ccy, method=method)
        if method == "bank_transfer":
            done, ok = t + timedelta(minutes=rng.uniform(10, 60 * 72)), rng.random() < 0.98
        else:
            done, ok = t + timedelta(seconds=rng.uniform(5, 60)), rng.random() < 0.97
        self.update(dep, done, status="completed" if ok else "failed",
                    completed_at=done if ok else None)
        if ok:
            self.ledger(done, account, "bank_deposit", credit=(ccy, amount),
                        ref=Ref("bank_deposit", dep))
        return done

    def _bank_withdrawal(self, primary, t) -> datetime:
        rng = self.rng
        ccy = self._fiat(primary)
        amount = (self.bal[primary][ccy] * Decimal(str(rng.uniform(0.2, 0.9)))).quantize(
            c.Q2, ROUND_DOWN)
        if amount < 10:
            return t
        wd = self.new("bank_withdrawals", t, account_id=primary, currency_id=CID[ccy],
                      amount=amount, bank_account_masked=f"****{rng.randint(0, 9999):04d}",
                      status="pending", completed_at=None)
        wd.row["_ccy"] = ccy
        self.log(t, primary, "withdrawal_requested", amount=amount, currency=ccy)
        done, ok = t + timedelta(minutes=rng.uniform(15, 60 * 36)), rng.random() < 0.97
        self.update(wd, done, status="completed" if ok else "failed",
                    completed_at=done if ok else None)
        if ok:
            self.ledger(done, primary, "bank_withdrawal", debit=(ccy, amount),
                        ref=Ref("bank_withdrawal", wd))
        return done

    # ------------------------------------------------------- crypto rails
    def _open_review(self, t, review_type: str, flags: list[str]):
        """Open a compliance review item. The held movement points at it straight away."""
        tid = next(k for k, v in c.REVIEW_TYPES.items() if v == review_type)
        item = self.new("review_items", t, ts_cols=("inserted_at", "updated_at"),
                        review_item_type_id=tid, review_item_type_name=review_type,
                        review_status_id=1, review_status_name="pending")
        for flag in flags:
            self.new("review_flags", t, ts_cols=("inserted_at",), review_item_id=item,
                     flag=flag, additional_info=None)
        self.new("review_audits", t, ts_cols=("inserted_at",), review_item_id=item,
                 updated_by=None, description="Created automatically", new_review_status_id=1)
        return item

    def _decide_review(self, item, t, decline_rate: float):
        """A member of the compliance team decides the review. Returns (approved, done)."""
        rng = self.rng
        done = t + timedelta(hours=rng.lognormvariate(1.5, 1.0))
        approved = rng.random() >= decline_rate
        status = 2 if approved else 3
        staff = f"staff_{rng.randint(1, 12):02d}"
        self.update(item, done, review_status_id=status,
                    review_status_name=c.REVIEW_STATUSES[status])
        self.new("review_audits", done, ts_cols=("inserted_at",), review_item_id=item,
                 updated_by=staff, description="Approved after checks" if approved
                 else "Declined: source of funds not evidenced", new_review_status_id=status)
        return approved, done

    def _crypto_deposit(self, primary, t) -> datetime:
        rng = self.rng
        asset = rng.choice(list(c.CRYPTO))
        lo, hi = c.CRYPTO[asset]["deposit_range"]
        amount = Decimal(str(rng.uniform(lo, hi))).quantize(c.Q8, ROUND_DOWN)
        tx = "".join(rng.choice("0123456789abcdef") for _ in range(64))
        dep = self.new("crypto_deposits", t, ts_cols=("inserted_at",),
                       account_id=primary, currency_id=CID[asset],
                       transaction_hash=tx if asset == "BTC" else "0x" + tx, amount=amount,
                       source_created_at=t - timedelta(minutes=rng.uniform(1, 20)),
                       confirmations=0, fully_confirmed_by_wallet=False,
                       fully_confirmed_by_wallet_at=None, balance_updated=False,
                       balance_updated_at=None, index_in_tx=rng.randint(0, 3),
                       network_type=asset.lower() if asset != "USDC" else "ethereum",
                       under_review=False, placed_under_review_at=None,
                       review_completed_at=None, review_item_id=None, review_declined=False,
                       deleted_at=None)
        self.log(t, primary, "deposit_started", amount=amount, currency=asset,
                 method="crypto_network")
        conf = t + timedelta(minutes=rng.uniform(10, 60))
        self.update(dep, conf, bump=None, confirmations=rng.randint(3, 12),
                    fully_confirmed_by_wallet=True, fully_confirmed_by_wallet_at=conf)
        if rng.random() < 0.01:  # funds from an address on a watch list
            item = self._open_review(conf, "crypto_deposit", ["watchlist_address"])
            self.update(dep, conf, bump=None, under_review=True, placed_under_review_at=conf,
                        review_item_id=item)
            approved, done = self._decide_review(item, conf, 0.3)
            self.update(dep, done, bump=None, review_completed_at=done,
                        review_declined=not approved)
            if not approved:
                return done
            conf = done
        credited = conf + timedelta(seconds=rng.uniform(1, 30))
        self.update(dep, credited, bump=None, balance_updated=True, balance_updated_at=credited)
        self.ledger(credited, primary, "crypto_deposit", credit=(asset, amount),
                    ref=Ref("crypto_deposit", dep))
        return credited

    def _crypto_withdrawal(self, primary, t, asset) -> datetime:
        rng = self.rng
        fee = c.CRYPTO[asset]["withdrawal_fee"]
        available = self.bal[primary][asset] - fee
        if available <= fee * 2:
            return t
        amount = (available * Decimal(str(rng.uniform(0.2, 0.95)))).quantize(c.Q8, ROUND_DOWN)
        if amount <= 0:
            return t
        body = "".join(rng.choice("0123456789abcdef") for _ in range(40))
        dest = ("bc1q" + body[:38]) if asset == "BTC" else "0x" + body
        wd = self.new("crypto_withdrawals", t, ts_cols=("inserted_at",),
                      account_id=primary, currency_id=CID[asset], send_address=dest,
                      amount=amount, fee_amount=fee, transaction_hash=None,
                      priority=rng.choice(["normal", "normal", "fast"]),
                      balance_reserved=True, balance_reserved_at=t, send_requested=False,
                      send_requested_at=None, sent=False, sent_at=None, confirmations=0,
                      failed=False, failed_at=None, failed_error_code=None,
                      reserved_rolled_back=False, completed=False, completed_at=None,
                      under_review=False, placed_under_review_at=None,
                      review_completed_at=None, review_item_id=None,
                      travel_rule_check_required=False,
                      network_type=asset.lower() if asset != "USDC" else "ethereum")
        self.log(t, primary, "withdrawal_requested", amount=amount, currency=asset)
        value = self.gbp_value(asset, amount, t)
        cursor = t + timedelta(seconds=rng.uniform(1, 60))
        if value >= c.REVIEW_THRESHOLD_GBP or rng.random() < 0.03:
            flags = ["high_value"] if value >= c.REVIEW_THRESHOLD_GBP else ["new_address"]
            travel = value >= Decimal("1000")
            if travel:
                flags.append("travel_rule")
            item = self._open_review(cursor, "crypto_withdrawal", flags)
            self.update(wd, cursor, bump=None, under_review=True, placed_under_review_at=cursor,
                        travel_rule_check_required=travel, review_item_id=item)
            approved, done = self._decide_review(item, cursor, 0.08)
            self.update(wd, done, bump=None, review_completed_at=done)
            cursor = done
            if not approved:
                self.update(wd, done + timedelta(seconds=5), bump=None, failed=True,
                            failed_at=done + timedelta(seconds=5), failed_error_code=4031,
                            reserved_rolled_back=True)
                return done
        if rng.random() < 0.02:  # the node rejected the transaction
            fail = cursor + timedelta(minutes=rng.uniform(1, 30))
            self.update(wd, fail, bump=None, failed=True, failed_at=fail,
                        failed_error_code=rng.choice([5002, 5003]), reserved_rolled_back=True)
            return fail
        self.update(wd, cursor, bump=None, send_requested=True, send_requested_at=cursor)
        sent = cursor + timedelta(minutes=rng.uniform(1, 20))
        tx = "".join(rng.choice("0123456789abcdef") for _ in range(64))
        self.update(wd, sent, bump=None, sent=True, sent_at=sent,
                    transaction_hash=tx if asset == "BTC" else "0x" + tx)
        done = sent + timedelta(minutes=rng.uniform(10, 120))
        missing_ts = rng.random() < 0.003
        self.update(wd, done, bump=None, confirmations=rng.randint(6, 30), completed=True,
                    completed_at=None if missing_ts else done)
        if missing_ts:
            self.problems.add(
                "impossible_lifecycle_state", "oltp/crypto_withdrawals", None,
                "completed = true but completed_at is null. Use the ledger entry's event_at "
                "and flag the row.", wd)
        self.ledger(done, primary, "crypto_withdrawal", debit=(asset, amount), fee=(asset, fee),
                    ref=Ref("crypto_withdrawal", wd))
        return done

    def _onramp_deposit(self, primary, t) -> datetime:
        """Customer buys crypto by card through an on-ramp partner. The partner's record
        arrives in an append-only table; the exchange credits the wallet."""
        rng = self.rng
        asset = rng.choice(["BTC", "ETH", "USDC"])
        fiat = self._fiat(primary)
        spend = Decimal(str(rng.uniform(30, 600))).quantize(c.Q2)
        fee = (spend * Decimal("0.035")).quantize(c.Q2)
        px = self.market.price(asset, fiat, t)
        qty = ((spend - fee) / px).quantize(c.Q8, ROUND_DOWN)
        done = t + timedelta(minutes=rng.uniform(2, 25))
        subs = self.sub_accounts.get(primary)
        sub = subs[0] if subs and rng.random() < 0.3 else None
        body = "".join(rng.choice("0123456789abcdef") for _ in range(40))
        dep = self.new("onramp_partner_deposits", done, ts_cols=("created_at",),
                       partner_transaction_id=self.uid(), wallet_address="0x" + body,
                       receive_currency_id=CID[asset], fee_currency_id=CID[fiat],
                       receive_amount=qty, fee_amount=fee, target_account_id=primary,
                       sub_account_id=sub, transaction_date=done - timedelta(seconds=30))
        self.log(t, primary, "deposit_started", amount=spend, currency=fiat, method="onramp")
        self.ledger(done, sub or primary, "onramp_deposit", credit=(asset, qty),
                    ref=Ref("onramp_deposit", dep))
        return done

    def _internal_transfer(self, primary, t, ccy, wants_sub) -> datetime:
        rng = self.rng
        if wants_sub or self.sub_accounts.get(primary):
            if not self.sub_accounts.get(primary):
                sub = self._new_account(t, primary=primary, label=rng.choice(
                    ["Savings", "Trading bot", "Long term"]), fiat=ccy)
                self.update(sub, t, activated=True, kyc_level_id=primary.row["kyc_level_id"])
                self.sub_accounts[primary].append(sub)
            recipient = self.sub_accounts[primary][0]
        else:
            others = [p for p in self.customers[:-1] if p not in self.internal
                      and p.row["activated"] and p is not primary]
            if not others:
                return t
            recipient = others[rng.randrange(len(others))]
        amount = (self.bal[primary][ccy] * Decimal(str(rng.uniform(0.1, 0.5)))).quantize(
            c.Q2, ROUND_DOWN)
        if amount < 5:
            return t
        tr = self.new("internal_transfers", t, ts_cols=("initiated_at", "updated_at"),
                      identifier=self.uid(), sender_account_id=primary,
                      recipient_account_id=recipient, amount=amount, currency_id=CID[ccy],
                      anonymous=rng.random() < 0.1, under_review=False,
                      placed_under_review_at=None, review_completed_at=None,
                      review_item_id=None, total_reversed_amount=Decimal("0"))
        tr.row["_ccy"] = ccy
        done = t + timedelta(seconds=rng.uniform(1, 5))
        if self.gbp_value(ccy, amount, t) >= c.REVIEW_THRESHOLD_GBP:
            item = self._open_review(done, "internal_transfer", ["high_value"])
            self.update(tr, done, under_review=True, placed_under_review_at=done,
                        review_item_id=item)
            _, reviewed = self._decide_review(item, done, 0.0)
            self.update(tr, reviewed, review_completed_at=reviewed)
            done = reviewed
        self.ledger(done, primary, "internal_transfer_out", debit=(ccy, amount),
                    ref=Ref("internal_transfer", tr))
        self.ledger(done, recipient, "internal_transfer_in", credit=(ccy, amount),
                    ref=Ref("internal_transfer", tr))
        return done

    # --------------------------------------------------------------- orders
    def fee_bps(self, primary, t, liquidity) -> Decimal:
        tier = self.profile_of[primary].row["fee_tier_code"]
        if tier == "legacy" and t >= c.FEE_TIER_CHANGE_TIME:
            tier = "standard"
        row = next(x for x in c.FEE_TIERS_BATCH_1 if x[0] == tier)
        if tier == "gold" and liquidity == "taker" and t >= c.FEE_TIER_CHANGE_TIME:
            return c.GOLD_TAKER_BPS_FROM_BATCH_2
        return row[3] if liquidity == "maker" else row[4]

    def _order(self, primary, t, side, asset) -> datetime:
        rng = self.rng
        quote = self._fiat(primary)
        bal = self.bal[primary]
        px = self.market.price(asset, quote, t)
        prec = price_precision(px)
        market = rng.random() < 0.6
        if market:
            limit, exec_px = None, px
        else:
            nudge = Decimal(str(rng.uniform(0, 0.01)))
            limit = (px * (1 - nudge) if side == "buy" else px * (1 + nudge)).quantize(prec)
            exec_px = limit
        if side == "buy":
            qty = (bal[quote] * Decimal(str(rng.uniform(0.1, 0.6))) / exec_px).quantize(
                c.Q8, ROUND_DOWN)
        else:
            qty = (bal[asset] * Decimal(str(rng.uniform(0.2, 1.0)))).quantize(c.Q8, ROUND_DOWN)
        if qty <= 0 or qty * exec_px < 5:
            return t
        order = self.new("orders", t, order_id=self.uid(), account_id=primary,
                         currency_pair_id=c.PAIR_IDS[asset + quote],
                         order_side_id=1 if side == "buy" else 2,
                         order_type="market" if market else "limit", quantity=qty,
                         price=limit, filled_quantity=Decimal("0"), order_status_type_id=1)
        self.log(t, primary, "order_placed", pair=f"{asset}/{quote}", side=side,
                 order_type=order.row["order_type"], amount=qty)
        if market:
            ts = t
            for part in self._split(qty, rng.choice([1, 1, 2])):
                ts += timedelta(milliseconds=rng.randint(50, 900))
                self._fill(primary, order, ts, part, exec_px, "taker")
            return ts
        outcome = rng.choices(["fill", "slow_fill", "cancel"], [0.70, 0.10, 0.20])[0]
        if outcome == "cancel":
            t_cancel = t + timedelta(minutes=rng.uniform(10, 60 * 48))
            if rng.random() < 0.3:
                part = (qty * Decimal(str(rng.uniform(0.1, 0.8)))).quantize(c.Q8, ROUND_DOWN)
                if part > 0:
                    self._fill(primary, order, t + (t_cancel - t) * rng.uniform(0.1, 0.9), part,
                               exec_px, "maker")
            self.update(order, t_cancel, order_status_type_id=4)
            return t_cancel
        horizon = (timedelta(minutes=rng.uniform(1, 720)) if outcome == "fill"
                   else timedelta(days=rng.uniform(1, 5)))
        parts = self._split(qty, rng.choice([1, 1, 2, 3]))
        ts = t
        for i, part in enumerate(parts):
            ts = t + horizon * ((i + 1) / len(parts))
            self._fill(primary, order, ts, part, exec_px, "maker")
        return ts

    def _split(self, qty: Decimal, n: int) -> list[Decimal]:
        if n == 1:
            return [qty]
        cuts = sorted(self.rng.uniform(0.2, 0.8) for _ in range(n - 1))
        parts, prev = [], Decimal("0")
        for cut in cuts:
            point = (qty * Decimal(str(cut))).quantize(c.Q8, ROUND_DOWN)
            parts.append(point - prev)
            prev = point
        parts.append(qty - prev)
        return [p for p in parts if p > 0]

    def _fill(self, primary, order, t, qty, px, liquidity) -> Entity:
        """One match between the customer's order and the market maker: a single trade row
        with both sides on it, and a ledger row for each side."""
        pair = c.PAIRS[order.row["currency_pair_id"] - 1]
        base, quote = pair
        side = "buy" if order.row["order_side_id"] == 1 else "sell"
        notional = (qty * px).quantize(c.Q2, ROUND_HALF_UP)
        bps = self.fee_bps(primary, t, liquidity)
        fee = (notional * bps / 10_000).quantize(c.Q2, ROUND_HALF_UP)
        tier = self.profile_of[primary].row["fee_tier_code"]
        rebate = Decimal("0")
        if liquidity == "maker" and tier == "vip":
            rebate = (notional * c.VIP_MAKER_REBATE_BPS / 10_000).quantize(c.Q2, ROUND_HALF_UP)
        mm_order = self.uid()  # market maker orders come through a separate API
        customer_is_maker = liquidity == "maker"
        taker_side = ("sell" if side == "buy" else "buy") if customer_is_maker else side
        trade = self.new(
            "trades", t, ts_cols=("inserted_at",),
            currency_pair=base + quote, price=px, quantity=qty,
            maker_order_id=order.row["order_id"] if customer_is_maker else mm_order,
            taker_order_id=mm_order if customer_is_maker else order.row["order_id"],
            maker_account_id=primary if customer_is_maker else self.market_maker,
            taker_account_id=self.market_maker if customer_is_maker else primary,
            taker_side=taker_side, match_id=self.uid(),
            maker_fee=fee if customer_is_maker else Decimal("0"),
            maker_fee_currency_id=CID[quote], maker_reward=rebate,
            maker_reward_currency_id=CID[quote],
            taker_fee=Decimal("0") if customer_is_maker else fee,
            taker_fee_currency_id=CID[quote], traded_at=t,
            inserted_at=t + timedelta(milliseconds=self.rng.randint(5, 400)))
        info = {"costPerCoin": format(px, "f"), "costPerCoinSymbol": quote,
                "currencyPairSymbol": base + quote, "orderId": order.row["order_id"]}
        if self.rng.random() < 0.05:
            info.pop("orderId")
        ref = Ref("trade", trade)
        if side == "buy":
            cust = self.ledger(t, primary, "trade", credit=(base, qty), debit=(quote, notional),
                               fee=(quote, fee), ref=ref, info=info)
            mm = self.ledger(t, self.market_maker, "trade", credit=(quote, notional),
                             debit=(base, qty), ref=ref)
        else:
            cust = self.ledger(t, primary, "trade", credit=(quote, notional), debit=(base, qty),
                               fee=(quote, fee), ref=ref, info=info)
            mm = self.ledger(t, self.market_maker, "trade", credit=(base, qty),
                             debit=(quote, notional), ref=ref)
        rows = [cust, mm]
        if rebate:
            rows.append(self.ledger(t, primary, "maker_rebate", credit=(quote, rebate), ref=ref))
        self.trade_ledger[trade] = rows
        trade.row["_sides"] = (primary, side, base, quote, qty, notional, fee, rebate)
        filled = order.row["filled_quantity"] + qty
        self.update(order, t, filled_quantity=filled,
                    order_status_type_id=3 if filled >= order.row["quantity"] else 2)
        return trade

    # ----------------------------------------------- what happens on 30 Nov
    def _night_of_30_november(self) -> None:
        rng = self.rng
        day = c.CUTOFF_1
        n = self.n_customers

        def on_the_day(lo_h=8, hi_h=18):
            return day + timedelta(hours=rng.uniform(lo_h, hi_h))

        # Legacy fee tier retired: profiles on it move to standard.
        for prof in self.profile_of.values():
            if (prof.row["fee_tier_code"] == "legacy" and prof.created_at < c.FEE_TIER_CHANGE_TIME
                    and prof.last_commit < c.FEE_TIER_CHANGE_TIME):
                self.update(prof, c.FEE_TIER_CHANGE_TIME + timedelta(seconds=rng.randint(1, 600)),
                            fee_tier_code="standard")
                self.problems.add("late_update", "oltp/account_profiles", "batch_002",
                                  "Legacy fee tier retired: long-standing customers moved to "
                                  "standard.", prof)

        # Compliance re-rates some older PEP and sanctions checks.
        older = [k for k in self.entities["kyc_checks"]
                 if k.row["check_type"] == "pep_sanctions" and k.row["status"] == "passed"
                 and k.created_at < datetime(2026, 11, 1, tzinfo=c.UTC)
                 and k.last_commit < c.CUTOFF_1]
        for k in rng.sample(older, min(len(older), max(5, n // 200))):
            self.update(k, on_the_day(), reviewed_by=f"analyst_{rng.randint(1, 12):02d}",
                        risk_rating=rng.choice([r for r in ("low", "medium", "high")
                                                if r != k.row["risk_rating"]]))
            self.problems.add("late_update", "oltp/kyc_checks", "batch_002",
                              "Periodic review changed risk_rating on an old check.", k)

        # Duplicate identity checks are purged: a hard delete with no signal.
        seen = set()
        for k in self.entities["kyc_checks"]:
            if k.row["check_type"] != "identity":
                continue
            ts = on_the_day()
            # Only rows with no later change scheduled: a delete is the row's last event.
            if k.row["account_id"] in seen and k.last_commit < c.CUTOFF_1:
                self.delete(k, ts)
                self.problems.add("hard_delete_no_signal", "oltp/kyc_checks", "batch_002",
                                  "Duplicate KYC check hard-deleted. Only the primary-key "
                                  "extract reveals it.", k)
            seen.add(k.row["account_id"])

        # Customers who never funded their account close it: soft delete on profile and
        # account.
        dormant = [p for p, prof in self.profile_of.items()
                   if p not in self.last_action_end and p not in self.internal
                   and prof.row["status"] == "active"
                   and prof.created_at < datetime(2026, 11, 1, tzinfo=c.UTC)
                   and prof.last_commit < c.CUTOFF_1 and p.last_commit < c.CUTOFF_1]
        for p in rng.sample(dormant, min(len(dormant), max(5, n // 300))):
            ts = on_the_day()
            self.update(self.profile_of[p], ts, status="closed", deleted_at=ts)
            self.update(p, ts + timedelta(seconds=1), activated=False, deleted_at=ts)
            self.problems.add("soft_delete", "oltp/account_profiles", "batch_002",
                              "Customer closed: status closed and deleted_at set.",
                              self.profile_of[p])
            self.problems.add("soft_delete", "oltp/accounts", "batch_002",
                              "Account closed: deleted_at set.", p)

        # Operations delete pending bank deposits created in error: CDC hard delete.
        actives = [p for p in self.customers if p in self.last_action_end]
        for p in rng.sample(actives, min(len(actives), max(3, n // 500))):
            created = datetime(2026, 11, 20, tzinfo=c.UTC) + timedelta(hours=rng.uniform(0, 216))
            dep = self.new("bank_deposits", created, account_id=p,
                           currency_id=CID[self._fiat(p)],
                           amount=Decimal(str(rng.uniform(20, 900))).quantize(c.Q2),
                           method="bank_transfer",
                           external_reference=f"BT{rng.randint(0, 10**10 - 1):010d}",
                           status="pending", completed_at=None)
            self.delete(dep, on_the_day())
            self.problems.add("hard_delete_cdc", "oltp/bank_deposits", "batch_002",
                              "Pending deposit created in error, deleted by operations. "
                              "Arrives as _op = delete.", dep)

        # Trades found to be erroneous after an operations investigation are reversed. The
        # trade row never changes: the correction is a reversal row in the ledger for each
        # side, pointing at the original with parent_id.
        quiet = {p for p, end in self.last_action_end.items() if end < c.CUTOFF_1}
        candidates = [tr for tr in self.entities["trades"]
                      if datetime(2026, 11, 5, tzinfo=c.UTC) <= tr.created_at
                      < datetime(2026, 11, 25, tzinfo=c.UTC)
                      and tr.row["_sides"][0] in quiet]
        rng.shuffle(candidates)
        n_reversed = 0
        for tr in candidates:
            if n_reversed >= max(3, n // 1000):
                break
            primary, side, base, quote, qty, notional, fee, rebate = tr.row["_sides"]
            bal = self.bal[primary]
            give_back = qty if side == "buy" else notional
            give_ccy = base if side == "buy" else quote
            if bal[give_ccy] < give_back + (rebate if give_ccy == quote else 0):
                continue
            ts = on_the_day(9, 17)
            cust, mm = self.trade_ledger[tr][:2]
            ref = Ref("trade", tr)
            if side == "buy":
                self.ledger(ts, primary, "trade_reversal", credit=(quote, notional + fee),
                            debit=(base, qty), ref=ref, parent=cust)
                self.ledger(ts, self.market_maker, "trade_reversal", credit=(base, qty),
                            debit=(quote, notional), ref=ref, parent=mm)
            else:
                self.ledger(ts, primary, "trade_reversal", credit=(base, qty),
                            debit=(quote, notional - fee), ref=ref, parent=cust)
                self.ledger(ts, self.market_maker, "trade_reversal", credit=(quote, notional),
                            debit=(base, qty), ref=ref, parent=mm)
            if rebate:
                self.ledger(ts, primary, "trade_reversal", debit=(quote, rebate), ref=ref,
                            parent=self.trade_ledger[tr][2])
            n_reversed += 1
            self.problems.add("trade_busted_in_ledger", "oltp/trades", "batch_002",
                              "Trade reversed weeks after execution, after an operations "
                              "investigation. The trade row is unchanged; reversal rows in "
                              "the ledger carry the correction.",
                              tr)

        # Fraud: some transfers between different customers are reversed weeks later.
        transfers = [tr for tr in self.entities["internal_transfers"]
                     if tr.row["recipient_account_id"].row["primary_account_id"] is None
                     and tr.row["recipient_account_id"] in quiet
                     and tr.created_at < datetime(2026, 11, 20, tzinfo=c.UTC)]
        rng.shuffle(transfers)
        reversed_count = 0
        for tr in transfers:
            if reversed_count >= max(2, n // 1500):
                break
            ccy, amount = tr.row["_ccy"], tr.row["amount"]
            recipient = tr.row["recipient_account_id"]
            if self.bal[recipient][ccy] < amount:
                continue
            ts = on_the_day()
            self.update(tr, ts, total_reversed_amount=amount)
            self.ledger(ts, recipient, "transfer_reversal", debit=(ccy, amount),
                        ref=Ref("internal_transfer", tr))
            self.ledger(ts, tr.row["sender_account_id"], "transfer_reversal",
                        credit=(ccy, amount), ref=Ref("internal_transfer", tr))
            reversed_count += 1
            self.problems.add("late_update", "oltp/internal_transfers", "batch_002",
                              "Transfer reversed weeks later (total_reversed_amount set).", tr)

        # The referral programme launches: referrers are paid a bonus in the ledger with a
        # transaction type that the lookup table does not have yet. A batch job then pays
        # some of them twice, and the duplicates are soft-deleted that afternoon.
        paid = set()
        for ref_row in self.entities["referrals"]:
            referrer = ref_row.row["referrer_account_id"]
            referred = ref_row.row["referred_account_id"]
            if referred not in self.last_action_end or referrer in paid:
                continue
            paid.add(referrer)
            ts = c.REFERRAL_LAUNCH + timedelta(seconds=rng.randint(0, 3600))
            bonus = self.ledger(ts, referrer, "referral_bonus",
                                credit=("GBP", c.REFERRAL_BONUS_GBP),
                                ref=f"referral:{len(paid)}")
            self.problems.add("unknown_lookup_id", "oltp/account_transactions", "batch_002",
                              "transaction_type_id 14 (referral bonus) is not in the "
                              "transaction_types lookup yet. Keep the rows; label unknown.",
                              bonus)
            if rng.random() < 0.05:
                dup = self.ledger(ts + timedelta(seconds=2), referrer, "referral_bonus",
                                  credit=("GBP", c.REFERRAL_BONUS_GBP),
                                  ref=f"referral:{len(paid)}")
                deleted = ts + timedelta(hours=4)
                self.update(dup, deleted, bump=None, deleted_at=deleted)
                self.bal[referrer]["GBP"] -= c.REFERRAL_BONUS_GBP
                self.problems.add("ledger_soft_delete", "oltp/account_transactions",
                                  "batch_002", "Duplicate bonus soft-deleted (deleted_at set "
                                  "by a later update). Exclude from balances.", dup)

    # ------------------------------------------------------------- helpers
    def _assign_ids(self) -> None:
        for rows in self.entities.values():
            for i, e in enumerate(sorted(rows, key=lambda x: (x.created_at, x.seq)), start=1):
                e.id = i
