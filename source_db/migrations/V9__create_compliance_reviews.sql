-- Compliance reviews. Item names are denormalised onto the item by the application.
CREATE TABLE review_items (
    review_item_id         BIGSERIAL PRIMARY KEY,
    review_item_type_id    INTEGER NOT NULL,
    review_status_id       INTEGER NOT NULL,
    review_item_type_name  TEXT NOT NULL,
    review_status_name     TEXT NOT NULL,
    inserted_at            TIMESTAMP NOT NULL,
    updated_at             TIMESTAMP NOT NULL
);
CREATE TABLE review_flags (
    review_flag_id   BIGSERIAL PRIMARY KEY,
    review_item_id   BIGINT NOT NULL REFERENCES review_items (review_item_id),
    flag             TEXT NOT NULL,
    additional_info  TEXT,
    inserted_at      TIMESTAMPTZ NOT NULL
);
CREATE TABLE review_audits (
    review_audit_id       BIGSERIAL PRIMARY KEY,
    review_item_id        BIGINT NOT NULL REFERENCES review_items (review_item_id),
    updated_by            TEXT,
    description           TEXT,
    new_review_status_id  INTEGER NOT NULL,
    inserted_at           TIMESTAMP NOT NULL
);
