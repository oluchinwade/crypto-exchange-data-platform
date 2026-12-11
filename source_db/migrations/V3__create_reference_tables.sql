-- Lookup and reference tables. Small, no reliable timestamps: extracted as full snapshots.
CREATE TABLE currencies (
    currency_id                        INTEGER PRIMARY KEY,
    symbol                             TEXT NOT NULL UNIQUE,
    short_name                         TEXT NOT NULL,
    long_name                          TEXT NOT NULL,
    currency_type                      TEXT NOT NULL,
    decimal_places                     INTEGER NOT NULL,
    supported_withdraw_decimal_places  INTEGER NOT NULL,
    is_active                          BOOLEAN NOT NULL,
    allow_borrow                       BOOLEAN NOT NULL,
    inserted_at                        TIMESTAMPTZ NOT NULL,
    updated_at                         TIMESTAMPTZ NOT NULL
);
CREATE TABLE currency_pairs (
    currency_pair_id        INTEGER PRIMARY KEY,
    symbol                  TEXT NOT NULL UNIQUE,   -- BTCGBP
    base_currency_id        INTEGER NOT NULL REFERENCES currencies (currency_id),
    quote_currency_id       INTEGER NOT NULL REFERENCES currencies (currency_id),
    active                  BOOLEAN NOT NULL,
    min_base_amount         NUMERIC(38, 8) NOT NULL,
    tick_size               NUMERIC(38, 8) NOT NULL,
    base_decimal_places     INTEGER NOT NULL,
    margin_trading_allowed  BOOLEAN NOT NULL,
    inserted_at             TIMESTAMPTZ NOT NULL,
    updated_at              TIMESTAMPTZ NOT NULL
);
CREATE TABLE fee_tiers (
    tier_code           TEXT PRIMARY KEY,
    tier_name           TEXT NOT NULL,
    min_30d_volume_gbp  NUMERIC(20, 2) NOT NULL,
    maker_fee_bps       NUMERIC(6, 2) NOT NULL,
    taker_fee_bps       NUMERIC(6, 2) NOT NULL,
    maker_rebate_bps    NUMERIC(6, 2) NOT NULL DEFAULT 0
);
CREATE TABLE order_sides (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE order_status_types (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE transaction_types (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE kyc_levels (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE review_statuses (id INTEGER PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE internal_accounts (
    account_id     BIGINT PRIMARY KEY REFERENCES accounts (account_id),
    internal_type  TEXT NOT NULL,                   -- market_maker, staff
    is_staff       BOOLEAN NOT NULL
);
