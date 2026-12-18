# Vidrezo

Turns one long video into many short vertical clips the owner downloads and publishes themselves.
Vocabulary is `CONTEXT.md`; the build spec is `docs/design/spec-mvp.md`. `KAN-n` in docs and
comments are keys in the author's own issue tracker.

## Layout

| Path | Holds |
|---|---|
| `src/vidrezo/domain` | rules, no I/O |
| `src/vidrezo/engine` | Analysis and Render orchestration; ports only |
| `src/vidrezo/ports` | the Protocols the system touches the outside world through, one adapter each |
| `src/vidrezo/jobs` | `JobRunner` — dequeue, dispatch, attempt records, visibility, terminal transition |
| `src/vidrezo/api` | FastAPI: HTTP contracts, auth, enqueue. Makes no outbound internet call (ADR 0002) |
| `src/vidrezo/workers` | thin entrypoints that build real adapters and hand them to `jobs` |
| `web` | Next.js; reads `/config` and renders from it |
| `migrations` | numbered `.sql`, applied in order |
| `infra` | AWS config applied by hand until the infrastructure slice (KAN-97) |

All eight ports exist — `Mailer`, `JobQueue`, `Clock`, `BlobStore`, `Media`, `SourceFetch`,
`Transcription`, `Segmentation`.

## Configuration

Every tunable — stage names, copy, limits, retention defaults — lives in
`src/vidrezo/defaults.toml`, not in code. `public` is served verbatim at `/config` and is the only
thing the frontend reads; `server` never leaves the process. Point `VIDREZO_CONFIG_PATH` at another
file to override without a deploy.

## Setup

```sh
uv sync                 # Python 3.11 (.python-version); 3.12 also works
cd web && npm install   # frontend
```

## Admin

The admin signs in by magic link like anyone else; admin routes (`/admin/*`, web `/admin/jobs`)
admit a session whose account has `is_admin` (migration 0021). No HTTP route sets it, so admin
addresses never enter git or the image. Provision the first admin once its account exists
(redeemed an Invite Link), against the target database:

```sh
VIDREZO_DATABASE_URL=... uv run python -m vidrezo.ops grant-admin you@example.com   # revoke-admin undoes it
```

Deployed: run the same command from an operator shell (or a one-off task on the worker image)
with `VIDREZO_DATABASE_URL` taken from Secrets Manager; takes effect on the next request.

## Media bucket lifecycle

A multipart upload nobody completes (worker hard-killed, browser tab abandoned) stays open with its
parts billed forever; in-process failures already self-abort (s3transfer; `_create_upload`). The
backstop is `infra/s3/media-bucket-lifecycle.json` (KAN-119): abort incomplete multipart uploads
after 7 days, covering the worker `upload_fileobj` path and browser-direct presigned multipart. So a
browser upload idle for more than 7 days can no longer be resumed. Apply once per bucket:

```sh
aws s3api put-bucket-lifecycle-configuration --bucket "$VIDREZO_MEDIA_BUCKET" \
  --lifecycle-configuration file://infra/s3/media-bucket-lifecycle.json
```

The call replaces the bucket's whole lifecycle config: add further rules (e.g. the retention
backstop, spec F25) to this file, never as a separate call.

## Tests

```sh
uv run pytest
uv run ruff check .
```

Every behaviour test drives the FastAPI app and calls `JobRunner.drain()` in process: real engine,
real ledger, real state machines, ports faked. There is no per-module suite. The suite needs no
Docker, network, GPU or cloud account: Postgres 16 is an embedded server from the `pgserver` dev
dependency, started in a temp directory per run. `pgserver` has wheels for CPython 3.11/3.12 on
x86_64 and macOS arm64 only; elsewhere the suite builds the temp server from `initdb`/`pg_ctl` on
the path, and stops with a message if neither exists. Set `VIDREZO_TEST_DATABASE_URL` to use your
own instead. The one test that runs real `ffmpeg` skips itself when `ffmpeg` is not on the path. The
engine fixtures in `tests/fixtures/engine` are synthetic: `generate.py` there builds them from a
fixed seed (random pseudo-words with ASR-shaped timing).

## Running it locally

The offline development loop is `uv run pytest` (above): every behaviour runs there with the
ports faked. Running the full stack by hand needs real AWS (SQS, S3), SMTP and vendor API keys;
there is no offline run mode yet (KAN-113).

Any Postgres 16 works: Homebrew `postgresql@16`, a distro package or a container. Apply every
migration, in order:

```sh
export VIDREZO_DATABASE_URL=postgresql://vidrezo:vidrezo@localhost:5432/vidrezo
for f in migrations/*.sql; do psql "$VIDREZO_DATABASE_URL" -v ON_ERROR_STOP=1 -q -f "$f"; done

export VIDREZO_QUEUE_URL=... VIDREZO_DEAD_LETTER_QUEUE_URL=...   # real SQS
uv run uvicorn vidrezo.api.main:app --port 8000
cd web && npm run dev   # proxies /api/* to the API, so the session cookie is first-party
```

The mail worker (`python -m vidrezo.workers.mail`) drains the queue once and exits; it needs
`VIDREZO_SMTP_HOST` and `VIDREZO_MAIL_SENDER` as well. The import worker
(`python -m vidrezo.workers.importer`) is the same shape and needs no extra env vars — it
fetches a platform URL with yt-dlp, direct egress, no proxy (KAN-37), and writes straight to
`VIDREZO_MEDIA_BUCKET`. The analysis worker (`python -m vidrezo.workers.analysis`) transcribes
through the vendor named by `server.transcription.active_vendor` and needs that profile's key
env var (`VIDREZO_DEEPINFRA_API_KEY` by default, `VIDREZO_GROQ_API_KEY` for Groq) plus
`ffmpeg` on the path. It then segments the transcript into Candidates through OpenRouter
(`server.segmentation.active_model`, DeepSeek V4 Flash by default) and needs
`VIDREZO_OPENROUTER_API_KEY` (KAN-94; ADR 0003 — model and critic on/off are config
switches, not vendor swaps, so this is the one key that section needs regardless of which
model is active). Every Candidate then runs through the guard chain (KAN-95: word snap,
duration clamp, overlap dedupe, pause snap, scene-change snap) before it's persisted —
scene-change snap is PySceneDetect (a `uv sync`-installed Python dependency, no extra env
var), also needing `ffmpeg` on the path to decode the source. Alongside all of it the
analysis worker encodes the Source Video's one 480p preview proxy with the same `ffmpeg`
(ADR 0005, `[server.preview]`); a failed encode leaves preview unavailable, never fails the
Analysis. After draining its queue the analysis worker reads the dead-letter queue
(`JobRunner.drain_dead_letters()`): anything there is settled as failed, and a failed
Analysis's Charge is refunded exactly once (KAN-96). The same worker runs Segmentation Re-runs
(KAN-105): the segmentation phase again on the cached transcript, free, bounded by
`server.analysis.max_segmentation_reruns`; OpenRouter only, no transcription call. All three currently run any Job kind their shared `JobRunner` dispatches;
task-type isolation is a deploy-time split, not a code split. Nothing deploys until the
infrastructure slice, so the SQS adapter and the real yt-dlp call path are unexercised outside
a real AWS account.

## Licence

Apache License 2.0, see `LICENSE` and `NOTICE`. The licence grants no right to the Vidrezo name.
