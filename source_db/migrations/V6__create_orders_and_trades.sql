CREATE TABLE orders (
    order_id              UUID PRIMARY KEY,
    account_id            BIGINT NOT NULL REFERENCES accounts (account_id),
    currency_pair_id      INTEGER NOT NULL REFERENCES currency_pairs (currency_pair_id),
    order_side_id         INTEGER NOT NULL,
    order_type            TEXT NOT NULL,
    quantity              NUMERIC(38, 8) NOT NULL,
    price                 NUMERIC(38, 8),
    filled_quantity       NUMERIC(38, 8) NOT NULL DEFAULT 0,
    order_status_type_id  INTEGER NOT NULL,
    created_at            TIMESTAMPTZ NOT NULL,
    updated_at            TIMESTAMPTZ NOT NULL
);
-- One row per match, with both sides on it. Never updated: corrections live in the ledger.
CREATE TABLE trades (
    trade_id                  BIGSERIAL PRIMARY KEY,
    currency_pair             TEXT NOT NULL,         -- symbol, not id
    price                     NUMERIC(38, 8) NOT NULL,
    quantity                  NUMERIC(38, 8) NOT NULL,
    maker_order_id            UUID NOT NULL,
    taker_order_id            UUID NOT NULL,
    maker_account_id          BIGINT NOT NULL,
    taker_account_id          BIGINT NOT NULL,
    taker_side                TEXT NOT NULL,
    match_id                  UUID NOT NULL,
    maker_fee                 NUMERIC(38, 8) NOT NULL,
    maker_fee_currency_id     INTEGER NOT NULL,
    maker_reward              NUMERIC(38, 8) NOT NULL,
    maker_reward_currency_id  INTEGER NOT NULL,
    taker_fee                 NUMERIC(38, 8) NOT NULL,
    taker_fee_currency_id     INTEGER NOT NULL,
    traded_at                 TIMESTAMPTZ NOT NULL,
    inserted_at               TIMESTAMPTZ NOT NULL
);
