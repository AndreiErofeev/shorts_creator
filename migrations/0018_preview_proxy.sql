-- KAN-98 / ADR 0005: the one 480p preview proxy per Source Video, emitted by its first
-- Analysis and shared by every later one. Nullable: a proxy that failed to encode is not a
-- failure, the review screen just says preview is unavailable. Shares the Source Video's
-- retention clock -- the sweep that deletes blob_key must delete this key too.
ALTER TABLE source_video ADD COLUMN preview_proxy_key text;
