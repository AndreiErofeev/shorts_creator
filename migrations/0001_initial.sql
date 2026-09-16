-- Walking skeleton (KAN-86): the tables the magic-link path writes.
-- Later slices add account/source_video/analysis/candidate/clip columns and tables.

CREATE TABLE account (
    id                         uuid PRIMARY KEY,
    email                      text NOT NULL UNIQUE,
    status                     text NOT NULL DEFAULT 'active'
                               CHECK (status IN ('active', 'suspended', 'tombstone')),
    source_video_retention_days integer NOT NULL,
    clip_retention_days        integer NOT NULL,
    created_at                 timestamptz NOT NULL
);

CREATE TABLE magic_link_token (
    id           uuid PRIMARY KEY,
    email        text NOT NULL,
    token_hash   text NOT NULL UNIQUE,
    expires_at   timestamptz NOT NULL,
    redeemed_at  timestamptz,
    created_at   timestamptz NOT NULL
);

CREATE TABLE session (
    id          uuid PRIMARY KEY,
    account_id  uuid NOT NULL REFERENCES account (id) ON DELETE CASCADE,
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    created_at  timestamptz NOT NULL
);

-- One row per attempt. A Source Video's stage derives from its latest Job.
CREATE TABLE job (
    id                uuid PRIMARY KEY,
    kind              text NOT NULL
                      CHECK (kind IN ('import', 'analysis', 'segmentation_rerun', 'render', 'mail')),
    status            text NOT NULL DEFAULT 'queued'
                      CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    attempt           integer NOT NULL DEFAULT 1,
    idempotency_key   text,
    reference_type    text,
    reference_id      uuid,
    payload           jsonb NOT NULL DEFAULT '{}'::jsonb,
    queue_receipt     text,
    vendor_cost_cents integer,
    queued_at         timestamptz NOT NULL,
    started_at        timestamptz,
    finished_at       timestamptz,
    error             text,
    -- Scoped to the attempt: two confirmations of the same work collide on attempt 1,
    -- while a retry of that work is a new row sharing the key.
    UNIQUE (kind, idempotency_key, attempt)
);

CREATE INDEX job_reference_idx ON job (reference_type, reference_id, queued_at DESC);
