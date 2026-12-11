-- Accounts form a hierarchy: a customer is a primary account; sub-accounts point to it.
-- Timestamps are DATETIME (UTC by application convention, no zone stored).
CREATE TABLE accounts (
    account_id            BIGSERIAL PRIMARY KEY,
    account_identifier    UUID NOT NULL UNIQUE,
    primary_account_id    BIGINT REFERENCES accounts (account_id),
    account_type_id       INTEGER NOT NULL,          -- 1 individual, 2 corporate, 3 internal
    label                 TEXT,
    kyc_level_id          INTEGER NOT NULL DEFAULT 0,
    kyc_level_changed_at  TIMESTAMP,
    activated             BOOLEAN NOT NULL DEFAULT FALSE,
    created_at            TIMESTAMP NOT NULL,
    updated_at            TIMESTAMP NOT NULL,
    account_settings      JSONB,
    deleted_at            TIMESTAMP
);

-- Personal data for each customer (one profile per primary account).
CREATE TABLE account_profiles (
    profile_id                BIGSERIAL PRIMARY KEY,
    account_id                BIGINT NOT NULL REFERENCES accounts (account_id),
    first_name                TEXT NOT NULL,
    last_name                 TEXT NOT NULL,
    email                     TEXT NOT NULL UNIQUE,
    date_of_birth             DATE NOT NULL,
    address_line_1            TEXT NOT NULL,
    city                      TEXT NOT NULL,
    postcode                  TEXT NOT NULL,
    residential_country       CHAR(2),                -- required by the business, not the database
    identity_issuing_country  CHAR(2),
    national_id               TEXT NOT NULL,
    region                    TEXT NOT NULL,
    signup_channel            TEXT NOT NULL,
    fee_tier_code             TEXT NOT NULL,
    status                    TEXT NOT NULL,
    "preferredFiatCurrencyId" INTEGER,              -- camelCase, created by an ORM
    created_at                TIMESTAMPTZ NOT NULL,
    updated_at                TIMESTAMPTZ NOT NULL,
    deleted_at                TIMESTAMPTZ
);
