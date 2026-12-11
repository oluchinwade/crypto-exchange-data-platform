CREATE TABLE bank_deposits (
    bank_deposit_id     BIGSERIAL PRIMARY KEY,
    account_id          BIGINT NOT NULL REFERENCES accounts (account_id),
    currency_id         INTEGER REFERENCES currencies (currency_id),
    amount              NUMERIC(38, 8) NOT NULL,
    method              TEXT NOT NULL,
    external_reference  TEXT NOT NULL,
    status              TEXT NOT NULL,
    created_at          TIMESTAMPTZ NOT NULL,
    updated_at          TIMESTAMPTZ NOT NULL,
    completed_at        TIMESTAMPTZ
);
CREATE TABLE bank_withdrawals (
    bank_withdrawal_id   BIGSERIAL PRIMARY KEY,
    account_id           BIGINT NOT NULL REFERENCES accounts (account_id),
    currency_id          INTEGER NOT NULL REFERENCES currencies (currency_id),
    amount               NUMERIC(38, 8) NOT NULL,
    bank_account_masked  TEXT NOT NULL,
    status               TEXT NOT NULL,
    created_at           TIMESTAMPTZ NOT NULL,
    updated_at           TIMESTAMPTZ NOT NULL,
    completed_at         TIMESTAMPTZ
);
-- Card purchases of crypto through an on-ramp partner. Append-only.
CREATE TABLE onramp_partner_deposits (
    onramp_deposit_id       BIGSERIAL PRIMARY KEY,
    partner_transaction_id  TEXT NOT NULL UNIQUE,
    wallet_address          TEXT NOT NULL,
    receive_currency_id     INTEGER NOT NULL,
    fee_currency_id         INTEGER NOT NULL,
    receive_amount          NUMERIC(38, 8) NOT NULL,
    fee_amount              NUMERIC(38, 8) NOT NULL,
    target_account_id       BIGINT NOT NULL,
    sub_account_id          BIGINT,
    transaction_date        TIMESTAMPTZ NOT NULL,
    created_at              TIMESTAMPTZ NOT NULL
);
