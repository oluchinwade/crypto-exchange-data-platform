-- The ledger: every balance movement, as credit, debit and fee. Balances derive from it.
-- Corrections are new rows (reversals, linked by parent_id) or soft deletes (deleted_at).
CREATE TABLE account_transactions (
    transaction_id       BIGSERIAL PRIMARY KEY,
    account_id           BIGINT NOT NULL REFERENCES accounts (account_id),
    credit_currency_id   INTEGER REFERENCES currencies (currency_id),
    credit_value         NUMERIC(38, 8),
    debit_currency_id    INTEGER REFERENCES currencies (currency_id),
    debit_value          NUMERIC(38, 8),
    fee_currency_id      INTEGER REFERENCES currencies (currency_id),
    fee_value            NUMERIC(38, 8),
    transaction_type_id  INTEGER NOT NULL,
    event_at             TIMESTAMPTZ NOT NULL,
    inserted_at          TIMESTAMPTZ NOT NULL DEFAULT now(),
    deleted_at           TIMESTAMPTZ,
    internal_reference   TEXT,
    parent_id            TEXT,
    unique_id            TEXT NOT NULL UNIQUE,
    additional_info      JSONB,
    additional_info_raw  TEXT
);
CREATE TABLE balance_snapshots (
    balance_snapshot_id                BIGSERIAL PRIMARY KEY,
    account_id                         BIGINT NOT NULL REFERENCES accounts (account_id),
    currency_id                        INTEGER NOT NULL REFERENCES currencies (currency_id),
    currency                           TEXT NOT NULL,
    available_amount                   NUMERIC(38, 8) NOT NULL,
    reserved_amount                    NUMERIC(38, 8) NOT NULL,
    withdraw_reserved_amount           NUMERIC(38, 8) NOT NULL,
    lend_reserved_amount               NUMERIC(38, 8) NOT NULL,
    borrow_collateral_reserved_amount  NUMERIC(38, 8) NOT NULL,
    borrowed_amount                    NUMERIC(38, 8) NOT NULL,
    inserted_at                        TIMESTAMPTZ NOT NULL,
    updated_at                         TIMESTAMPTZ NOT NULL,
    UNIQUE (account_id, currency_id)
);
