-- Source Video (KAN-89): a creator's uploaded file and the probe that reads its duration.
-- Stage is derived at read time from this row plus its latest Job (domain/source_video.py);
-- no status column duplicates that derivation. receive_failed_reason is the one exception:
-- the 3-hour probe-time limit cannot be told apart from "still processing" by Job status
-- alone, since the probe Job itself succeeds either way.
CREATE TABLE source_video (
    id                     uuid PRIMARY KEY,
    account_id             uuid NOT NULL REFERENCES account (id) ON DELETE CASCADE,
    kind                   text NOT NULL CHECK (kind IN ('upload')),
    filename               text NOT NULL,
    declared_bytes         bigint NOT NULL,
    rights_attested_at     timestamptz NOT NULL,
    blob_key               text NOT NULL,
    upload_id              text NOT NULL,
    duration_seconds       double precision,
    receive_failed_reason  text,
    created_at             timestamptz NOT NULL
);

CREATE INDEX source_video_account_idx ON source_video (account_id, created_at DESC);
