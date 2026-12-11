"""Fixed settings for the seed generator.

Everything that shapes the fictional exchange lives here, so the business rules are
easy to find and change. Dates are fixed (not "today") so output is reproducible.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

DEFAULT_SEED = 20261211
GENERATOR_VERSION = "1.0.0"

# The exchange launched on 1 September 2026. Batch 1 is the first nightly extract,
# taken just after midnight on 30 November, covering everything up to that point.
# Batch 2 is the next night's extract, covering 30 November only.
WINDOW_START = datetime(2026, 9, 1, tzinfo=UTC)
CUTOFF_1 = datetime(2026, 11, 30, tzinfo=UTC)
CUTOFF_2 = datetime(2026, 12, 1, tzinfo=UTC)

BATCHES = [
    {"batch_id": "batch_001", "start": WINDOW_START, "cutoff": CUTOFF_1},
    {"batch_id": "batch_002", "start": CUTOFF_1, "cutoff": CUTOFF_2},
]

# The schema changes in batch 2 (Flyway V10 and V11) are applied at this time.
MIGRATION_TIME = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)

# Product event sample: only the last 14 days, to keep the sample small.
EVENTS_START = CUTOFF_2 - timedelta(days=14)

# Number of customers per scale. Everything else scales with customers.
SCALES = {"tiny": 300, "small": 5_000, "medium": 50_000, "large": 250_000}

REPORTING_CURRENCY = "GBP"
FIAT = ["GBP", "EUR", "USD"]

CRYPTO = {
    "BTC": {"name": "Bitcoin", "start_usd": Decimal("95000"), "annual_vol": 0.60,
            "withdrawal_fee": Decimal("0.00010000"), "deposit_range": (0.001, 0.05)},
    "ETH": {"name": "Ether", "start_usd": Decimal("3500"), "annual_vol": 0.75,
            "withdrawal_fee": Decimal("0.00100000"), "deposit_range": (0.01, 1.5)},
    "SOL": {"name": "Solana", "start_usd": Decimal("180"), "annual_vol": 0.95,
            "withdrawal_fee": Decimal("0.01000000"), "deposit_range": (0.5, 40)},
    "USDC": {"name": "USD Coin", "start_usd": Decimal("1"), "annual_vol": 0.0,
             "withdrawal_fee": Decimal("1.00000000"), "deposit_range": (50, 2000)},
}
FIAT_NAMES = {"GBP": "Pound sterling", "EUR": "Euro", "USD": "US dollar"}

# Real exchange databases store integer ids, not codes, and resolve them through lookup
# tables. These ids are what the source extract contains.
CURRENCY_IDS = {"GBP": 1, "EUR": 2, "USD": 3, "BTC": 4, "ETH": 5, "SOL": 6, "USDC": 7}
CURRENCY_BY_ID = {v: k for k, v in CURRENCY_IDS.items()}
PAIRS = [(b, q) for b in ("BTC", "ETH", "SOL", "USDC") for q in ("GBP", "EUR", "USD")]
PAIR_IDS = {f"{b}{q}": i for i, (b, q) in enumerate(PAIRS, start=1)}
ORDER_SIDES = {1: "buy", 2: "sell"}
ORDER_STATUSES = {1: "placed", 2: "partially_filled", 3: "filled", 4: "cancelled"}
KYC_LEVELS = {0: "unverified", 1: "identity_verified", 2: "enhanced"}
REVIEW_STATUSES = {1: "pending", 2: "approved", 3: "declined"}
REVIEW_TYPES = {1: "crypto_withdrawal", 2: "crypto_deposit", 3: "internal_transfer"}
TRANSACTION_TYPES = {
    1: "bank_deposit", 2: "bank_withdrawal", 3: "crypto_deposit", 4: "crypto_withdrawal",
    5: "trade", 6: "internal_transfer_out", 7: "internal_transfer_in", 8: "onramp_deposit",
    9: "trade_reversal", 10: "transfer_reversal", 11: "maker_rebate", 12: "internal_funding",
    # 14 (referral_bonus) is used by the ledger from 30 November but only added to the lookup
    # table the following week: an unknown id the pipeline must survive.
}
TX = {name: i for i, name in TRANSACTION_TYPES.items()} | {"referral_bonus": 14}

# The market maker is the counterparty to customer orders. It is funded at launch so its
# balances stay positive, and it must be excluded from every customer metric.
MARKET_MAKER_FUNDING = {"GBP": Decimal("50000000"), "EUR": Decimal("30000000"),
                        "USD": Decimal("20000000"), "BTC": Decimal("2000"),
                        "ETH": Decimal("30000"), "SOL": Decimal("500000"),
                        "USDC": Decimal("50000000")}
STAFF_ACCOUNTS = 5
REVIEW_THRESHOLD_GBP = Decimal("5000")
REFERRAL_BONUS_GBP = Decimal("10.00")
REFERRAL_LAUNCH = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)

# Starting FX rates, quoted as 1 GBP = x.
FX_START = {"EUR": Decimal("1.17"), "USD": Decimal("1.27")}

# Customer regions drive name locale, base currency and (later) row access policies.
REGIONS = {
    "UK": {"weight": 0.60, "currency": "GBP", "locales": ["en_GB"], "countries": ["GB"]},
    "EU": {"weight": 0.30, "currency": "EUR",
           "locales": ["de_DE", "fr_FR", "es_ES", "nl_NL", "it_IT"],
           "countries": ["DE", "FR", "ES", "NL", "IT"]},
    "US": {"weight": 0.10, "currency": "USD", "locales": ["en_US"], "countries": ["US"]},
}

# Fee tiers as they exist in the source on each night. Batch 2 shows two changes that a
# snapshot (SCD Type 2) must capture: the legacy tier is retired, and gold's taker fee rises.
FEE_TIERS_BATCH_1 = [
    # tier_code, tier_name, min 30-day volume (GBP), maker bps, taker bps, assignment weight
    ("standard", "Standard", Decimal("0"), Decimal("10"), Decimal("20"), 0.800),
    ("bronze", "Bronze", Decimal("10000"), Decimal("8"), Decimal("16"), 0.100),
    ("silver", "Silver", Decimal("50000"), Decimal("6"), Decimal("12"), 0.050),
    ("gold", "Gold", Decimal("250000"), Decimal("4"), Decimal("8"), 0.030),
    ("vip", "VIP", Decimal("1000000"), Decimal("0"), Decimal("5"), 0.015),  # + maker rebate
    ("legacy", "Legacy launch offer", Decimal("0"), Decimal("0"), Decimal("10"), 0.005),
]
FEE_TIER_CHANGE_TIME = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
GOLD_TAKER_BPS_FROM_BATCH_2 = Decimal("9")
VIP_MAKER_REBATE_BPS = Decimal("1")

# Price feed: 5-minute candles, 24/7, with deliberate API outages so that conversions
# land in every freshness bucket (present, hour, day, stale).
PRICE_INTERVAL = timedelta(minutes=5)
PRICE_OUTAGES = [
    (datetime(2026, 9, 14, 3, 10, tzinfo=UTC), timedelta(minutes=35)),
    (datetime(2026, 10, 2, 16, 0, tzinfo=UTC), timedelta(minutes=50)),
    (datetime(2026, 10, 21, 7, 30, tzinfo=UTC), timedelta(hours=6)),
    (datetime(2026, 11, 9, 20, 0, tzinfo=UTC), timedelta(hours=30)),
    (datetime(2026, 11, 30, 13, 0, tzinfo=UTC), timedelta(minutes=40)),
]

Q2 = Decimal("0.01")
Q6 = Decimal("0.000001")
Q8 = Decimal("0.00000001")
