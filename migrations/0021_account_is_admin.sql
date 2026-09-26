-- KAN-122: admin is account state, replacing KAN-99's git-ignored email allowlist file.
-- No HTTP route writes it; only `python -m vidrezo.ops grant-admin|revoke-admin` (or SQL).
ALTER TABLE account ADD COLUMN is_admin boolean NOT NULL DEFAULT false;
