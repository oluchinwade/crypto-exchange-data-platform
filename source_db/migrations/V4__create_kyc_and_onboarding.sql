-- KYC vendor results. The vendor sends local London time with no offset.
CREATE TABLE kyc_checks (
    check_id       BIGSERIAL PRIMARY KEY,
    account_id     BIGINT NOT NULL REFERENCES accounts (account_id),
    provider       TEXT NOT NULL,
    check_type     TEXT NOT NULL,
    status         TEXT NOT NULL,
    result_reason  TEXT,
    risk_rating    TEXT,
    reviewed_by    TEXT,
    created_at     TIMESTAMP NOT NULL,
    updated_at     TIMESTAMP NOT NULL
);
-- Every KYC level change, including manual overrides by staff. Append-only.
CREATE TABLE kyc_level_audits (
    audit_id          BIGSERIAL PRIMARY KEY,
    account_id        BIGINT NOT NULL REFERENCES accounts (account_id),
    kyc_level_id      INTEGER NOT NULL,
    override          BOOLEAN NOT NULL DEFAULT FALSE,
    override_by       TEXT,
    override_comment  TEXT,
    created_at        TIMESTAMPTZ NOT NULL
);
-- Business customers (know your business). Append-only.
CREATE TABLE corporates (
    corporate_id             BIGSERIAL PRIMARY KEY,
    account_id               BIGINT NOT NULL REFERENCES accounts (account_id),
    company_name             TEXT NOT NULL,
    company_type             TEXT NOT NULL,
    purpose                  TEXT,
    nature_of_business       TEXT,
    registration_number      TEXT NOT NULL,
    country_of_registration  CHAR(2) NOT NULL,
    source_of_wealth         TEXT,
    source_of_funds          TEXT,
    created_at               TIMESTAMPTZ NOT NULL
);
CREATE TABLE referrals (
    referral_id          BIGSERIAL PRIMARY KEY,
    referrer_account_id  BIGINT NOT NULL REFERENCES accounts (account_id),
    referred_account_id  BIGINT NOT NULL REFERENCES accounts (account_id),
    created_at           TIMESTAMPTZ NOT NULL
);
