# Vidrezo — MVP build spec

**Ticket:** KAN-85 · **Date:** 2026-09-16 · **Status:** the build spec the PRD deferred until the map closed. Whole MVP, one document, to be broken into tickets.

**Inputs, not restated here:** `CONTEXT.md` (vocabulary, used exactly), `prd.md`, ADR 0001–0005, `unit-costs.md`, `red-team.md` (F1–F45). This adds only modules, ports, contracts, schema, invariants, and where the tests bite.

---

## Problem Statement

A creator has a long video — a podcast, interview, webinar, talking-head upload — and needs short vertical clips from it. Today they hand-edit, pay a freelance clipper, or don't do it. Hand-editing a 90-minute episode into ten shorts is an afternoon: the cuts that matter start and end on a finished thought, and finding those means scrubbing the whole thing.

Existing tools cut on a timer or on an unexplained hunch, charge before showing anything, and give no way back when the output is unusable. None are good at Russian. The creator wants to stay the editor — see what is proposed and why, keep what is good, and take the files away and publish them themselves.

## Solution

Vidrezo turns one Source Video into many Clips the owner downloads. The user brings a Source Video in by upload or by pasting a link, attests they hold the rights, and is shown what an Analysis will cost in Credits **before** anything is charged. Confirming charges; the Analysis transcribes the source and proposes ranked Candidates, each with a title, a plain-language reason and a Best/Strong/Good tier. Candidates start and end on Logical Boundaries — never mid-word, mid-sentence or mid-thought.

The user reviews, keeps what they want, and Renders each kept Candidate into a vertical 9:16 Clip with burned-in word-timed captions in one of three Caption Styles, plus an SRT. Render, re-render and asking for a different set of Candidates on the same transcript are all free. An Analysis that produces nothing usable fails and refunds itself, exactly once.

No synthetic video is generated. Nothing is published on the user's behalf.

---

## User Stories

### Access and account

1. As a creator, I want to sign in with a link emailed to me, so that I manage no password.
2. As a creator, I want to be told the sign-in email can take up to ~90 s, so that silence does not read as failure.
3. As an invited tester, I want to redeem an invite link that signs me in or creates my account, so that onboarding is one click.
4. As an invited tester, I want the invite's Credit Grant, Retention Policy and Feature Flags applied on redemption, so that I start usable.
5. As the admin, I want one redemption per account per Invite Link, so that a leaked link cannot be farmed.
6. As the admin, I want an Invite Link to stop at max uses or expiry, whichever comes first, so that a leak has a ceiling.
7. As a creator, I want my balance, retention days and Extras on Account, so that I know what I have.
8. As a creator, I want an inline "not enabled" note where a flagged feature would appear, so that I know it exists and that I lack it.
9. As a creator, I want to delete my account and have media and personal data hard-deleted, so that leaving is real.
10. As the admin, I want a deleted user's Jobs and ledger entries kept under an anonymous tombstone id, so that accounting survives.

### Bringing a Source Video in

11. As a creator, I want to upload straight to storage, bypassing the API, so that a 5 GB file does not time out.
12. As a creator, I want a resumable part-by-part upload, so that a dropped connection does not restart the file.
13. As a creator, I want to record a Rights Attestation at upload, so that it is clear I hold the rights.
14. As a creator, I want to paste a YouTube, VK Video, Rutube or Dzen link, so that I need not download and re-upload my own episode.
15. As a creator, I want a Rights Attestation at import too, so that one rule covers both paths.
16. As a creator, I want a per-platform "may fail" notice before importing, so that a failure is not a surprise.
17. As a creator, I want to be told to upload instead when an import is refused, so that I have a way forward.
18. As a creator, I want Import never to cost Credits, so that a failed import costs me nothing.
19. As a creator, I want a plain message when my source exceeds 3 hours or 5 GB, so that I know the limit.
20. As the admin, I want a per-account monthly import cap in raw GB, so that no account runs up unbounded egress.
21. As the admin, I want imports capped at 1080p, so that we never fetch more bytes than the pipeline uses.
22. As a creator, I want upload and import progress shown as a stage, so that one screen tells me where things are.

### Quote and confirmation

23. As a creator, I want the Credits an Analysis will cost stated before it is charged, so that no charge surprises me.
24. As a creator, I want confirmation to be the charging event, so that browsing and configuring cost nothing.
25. As a creator, I want to see only the Candidate counts that fit my source length, so that I cannot ask 50 Clips of a 10-minute video.
26. As a creator, I want a Clip length preset — short, standard (default), long — so that output suits where I post.
27. As a creator, I want confirmation blocked with a request-credits path when my balance is short, so that I am not dead-ended.
28. As a creator, I want a double-submitted confirmation to charge once, so that a slow network cannot cost me twice.
29. As a creator, I want the stage named in plain words and derived from the latest Job, so that I never see status codes.

### Analysis and Candidates

30. As a creator, I want my source transcribed with word-level timestamps, so that captions and cuts land on words.
31. As a creator, I want the source language detected, stored and passed to the model, so that titles come back in it.
32. As a creator, I want to override the detected language, so that a wrong detection is not fatal.
33. As a creator, I want long sources handled without duplicate Candidates at the seams, so that chunking is invisible.
34. As a creator, I want each Candidate to carry a title and a plain-language reason, so that I can judge it unwatched.
35. As a creator, I want Candidates labelled Best, Strong or Good, so that I know where to start.
36. As a creator, I never want to see a numeric score, so that I am not asked to read a number nobody will explain.
37. As a creator, I want fewer Candidates than I asked for returned and stated, never padded, so that the tiers stay honest.
38. As a creator, I want every Candidate to start and end on a word boundary, so that no Clip opens or closes mid-word.
39. As a creator, I want every Candidate inside my chosen length window, so that nothing is unusably short or long.
40. As a creator, I want no two Candidates to overlap, so that I am not offered one moment twice.
41. As a creator, I want cuts to prefer a nearby pause in speech, so that Clips do not start on an in-breath.
42. As a creator, I want cuts to prefer a nearby scene change, so that Clips do not start mid-camera-move.
43. As a creator, I want a free Segmentation Re-run on the cached transcript, so that a poor set costs nothing to redo.
44. As a creator, I want a Re-run to preserve every Candidate I kept or rejected and every Clip I rendered, so that it is never destructive.
45. As the admin, I want Segmentation Re-runs bounded per Analysis (3, configurable), so that free work cannot run away.
46. As a creator, I want a failed Re-run not to consume my allowance, so that a system error costs me no allowance.
47. As a creator, I want an Analysis that produced usable Candidates to stay successful even if the critic errored or guards dropped some, so that I keep what I can use.
48. As a creator, I want a zero-Candidate Analysis to fail and refund itself automatically, exactly once, so that I never pay for nothing.
49. As a creator, I want the retry CTA to state what the retry costs, so that I choose knowingly.
50. As a creator, I want a retry to be a new Analysis charged again — net zero after the refund — so that the history reads honestly.
51. As a creator, I want automatic in-attempt retries to write nothing to my history, so that it shows my decisions, not the system's.
52. As a creator, I want the retry CTA withdrawn after a second consecutive zero-Candidate Analysis on the same source and replaced by a plain statement that it holds no speech we can cut and my Credits are refunded, so that I stop paying for a deterministic failure.

### Review

53. As a creator, I want the review screen to default to a guided layout with one suggested action, so that I need not configure before starting.
54. As a creator, I want to play a Candidate in place before rendering, so that I judge the moment, not the description.
55. As a creator, I want to preview a Caption Style before rendering, so that I pick a look without spending a render.
56. As a creator, I want a simple Keep or Skip per row, so that reviewing ten Candidates takes a minute.
57. As a creator, I want boundary nudge, Caption Style, crop and hook text behind a per-row "adjust" disclosure, so that the simple path stays simple.
58. As a creator, I want the length selector and free re-run beside the list, so that changing my mind is one action.

### Render and Clips

59. As a creator, I want to Render a kept Candidate free of Credits, so that a second look costs nothing.
60. As a creator, I want to pick a Caption Style per Render, so that Clips can look different.
61. As a creator, I want burned-in word-timed karaoke captions, so that the Clip works with sound off.
62. As a creator, I want a 9:16 crop that follows the face, so that the speaker is not cropped out.
63. As a creator, I want a manual crop override, so that I can fix a shot the tracker got wrong.
64. As a creator, I want a centre crop when no face is found, so that a faceless scene still produces a Clip.
65. As a flagged creator, I want the Candidate's title prefilled as editable hook text, so that I can adjust it before burn-in.
66. As a flagged creator, I want a per-Render "use hook" toggle, so that I can render one Candidate with and without it.
67. As a creator, I want the hook on its own layer, composing with any Caption Style, so that I need not choose between them.
68. As a creator, I want to re-render with different settings free of Credits, so that iterating costs nothing.
69. As the admin, I want re-renders bounded per Candidate (configurable), so that the largest free-work path has a ceiling.
70. As a creator, I want to be told plainly when I hit the re-render ceiling, so that a disabled button is explained.
71. As a creator, I want to download each Clip as a file, so that I publish it myself.
72. As a creator, I want an SRT export per Clip, so that I can caption on a platform that prefers its own.
73. As a creator, I want expiry shown on every Source Video and Clip, so that I know when to take my files.
74. As a creator, I want to keep every Clip already made with a Feature Flag if the flag is removed, so that losing one never removes work I have done.
75. As a creator, I want a thumb up or down and one optional line per rendered Clip, no modal, never blocking the download, so that feedback costs me nothing.

### Retention and lifecycle

76. As a creator, I want my Source Video kept 7 days after ready and each Clip 7 days after render, so that every "adjust" control works while the Clip exists.
77. As a creator, I want my Source Video to outlive every Clip made from it, so that free re-render is never silently withdrawn.
78. As an operator, I want expiry to skip a Source Video with a running Job, so that no sweep deletes something mid-Analysis.
79. As an operator, I want transcripts and Candidate quote text deleted on a stated schedule, so that an erasure request is answered truthfully.
80. As an operator, I want download links to die the moment an object is deleted, so that no signed URL outlives its file.

### Admin

81. As the admin, I want users listed with balance, Feature Flags and Retention Policy, so that I run the tester phase from one screen.
82. As the admin, I want per-Job, per-attempt vendor cost, so that the modelled $0.095 per source hour meets reality.
83. As the admin, I want to retry a Job, so that a transient vendor failure needs no action from the user.
84. As the admin, I want a refund button issuing exactly one Refund per Analysis however often it is pressed, so that a double-click cannot double-refund.
85. As the admin, I want to refund a successful Analysis once, so that I can call it in a tester's favour.
86. As the admin, I want to write a signed Adjustment with a note, one taking a balance below zero refused rather than clamped, so that the ledger cannot lie.
87. As the admin, I want to grant Credits directly, so that I can top up a tester mid-phase.
88. As the admin, I want to create Invite Links carrying grant, retention, initial flags, max uses and expiry, so that onboarding is one artifact.
89. As the admin, I want to set Feature Flags per account, so that the rotating slot rotates by configuration.
90. As the admin, I want to take down one Source Video or Clip, so that a rights complaint has an answer other than "delete the account".
91. As the admin, I want to suspend an account, so that abuse has a stop.

### Instrumentation and configuration

92. As the founder, I want activation, repeat use, keep rate and Re-runs per Analysis recorded, so that the phase produces evidence.
93. As the founder, I want import failures recorded per platform and per client, so that the 25 % trip-wire has data to fire on.
94. As the founder, I want marginal cost per source hour normalised to Clips rendered, so that the trip-wire measures what it names.
95. As the founder, I want per-Clip feedback exportable, so that the rotating-slot review has something to read.
96. As the founder, I want every tunable — suggestion count, length windows, tier thresholds, caption styles, re-run and re-render limits, retention defaults, stage names, copy — in config, not code, so that tuning needs no deploy and no migration.
97. As a creator, I want every screen to default to a guided state with one suggested action, so that the product tells me what to do next.

---

## Implementation Decisions

### Shape

One Python repository plus a Next.js frontend. **The API is FastAPI** (App Runner) — the same language as the workers, so the domain model, Candidate schema and guard chain are written once, not twice.

| Module | Holds | I/O |
|---|---|---|
| `domain` | Credit Ledger arithmetic, retention clocks, tier derivation, the Candidate-count offer table, the guard chain, Source Video / Candidate / Job state machines | **none** |
| `engine` | Analysis orchestration (transcribe → segment → guards → persist, with the preview proxy encoded alongside) and Render orchestration (cut → crop → caption → hook layer → SRT) | ports only |
| `ports` | the eight Protocols below, one adapter per vendor | all of it |
| `jobs` | `JobRunner` — dequeue, dispatch, attempt records, visibility extension, terminal transition | queue + DB |
| `api` | HTTP contracts, auth, authorization, enqueue | DB, S3, SQS only |
| `workers` | four thin entrypoints (import, analysis, render, mail) that build real adapters and hand to `jobs` | — |
| `web` | Next.js; reads `/config`, renders the five screens and the admin panel | HTTP |

`api` makes **no outbound internet calls** (ADR 0002): RDS, the S3 gateway endpoint and the one SQS interface endpoint are its entire world. Every vendor call lives in a worker — the rule that chose magic-link auth over OAuth.

### Ports — the only places the system touches the outside world

| Port | Responsibility | MVP adapter |
|---|---|---|
| `Transcription` | audio + language hint → word-timestamped transcript | DeepInfra `whisper-large-v3`, per-request OpenAI-shaped endpoint. **Never the Batch/bulk API** (longer on-disk storage, outside the ToS Zero Data Retention commitment). Fallbacks: Groq, then Deepgram |
| `Segmentation` | transcript window + params → raw candidate proposals, optional critic pass | DeepSeek V4 Flash via OpenRouter; critic **off** by default; reasoning tokens pinned per model |
| `Media` | probe · extract audio · **emit preview proxy** · detect scenes · detect faces · cut, crop, burn captions and hook layer · write SRT | ffmpeg + libass, PySceneDetect AdaptiveDetector, MediaPipe BlazeFace |
| `SourceFetch` | platform URL → media file + metadata | yt-dlp, direct egress, no proxy; proxy endpoint present as **unwired config** so stage 2 needs no rebuild |
| `BlobStore` | put · get · presign multipart · signed download URL · delete | S3 + CloudFront signed URLs |
| `JobQueue` | enqueue · receive · extend visibility · ack · dead-letter | SQS Standard + DLQ |
| `Mailer` | send magic link | worker-side, never from `api` |
| `Clock` | now | system |

### API contracts

Resource-level; shapes, not routes-as-files.

**Creator.** Request a magic link (writes a token row, enqueues a Mail Job, returns 202 whether or not the address is known — no enumeration) · redeem it for a session · redeem an Invite Link · read Account (balance, retention, Extras with enabled / not-enabled per flag) · delete account · create a Source Video (`kind: upload | import`, `url?`, `rights_attested` required truthy — rejected without it) returning presigned multipart parts or an enqueued Import Job · complete a multipart upload · read a Source Video (stage, expiry, language, duration) · quote an Analysis for a parameter set (Credits, offerable counts, whether the balance covers it) · create an Analysis (**the charging event**, idempotency key) · create a Segmentation Re-run · list Candidates · update a Candidate (state, boundaries, title) · create a Render (`caption_style`, `crop`, `use_hook`, `hook_text?`) · list Clips · get a Clip download URL or SRT · post Clip feedback · read `/config`.

**Admin.** List and read users · list Jobs with per-attempt vendor cost · retry a Job · refund an Analysis (idempotent) · write an Adjustment or Credit Grant · create and list Invite Links · set Feature Flags · take down a Source Video or Clip · suspend an account · cost-per-Job view.

`/config` is a first-class contract: the standing UI rule is only true if the frontend reads suggestion count, length presets, tier labels, stage names, limits and copy from the server. It also carries the **three Caption Style token sets** (font, size, position, colors, highlight mode), read by both the libass generator and the browser preview overlay so the two cannot drift on parameters (ADR 0005).

### Schema

Tables and the columns that carry a rule.

- **account** — retention days for Source Video and for Clip (per-account, not global), status (active | suspended | tombstone).
- **feature_flag** — (account_id, name); a **string-keyed set** with exactly one recognized name, `hooks`. Unrecognized names are ignored in both UIs, so rotating the slot is config, not migration.
- **credit_entry** — append-only: account_id, kind (charge | refund | grant | adjustment), signed amount, actor, reference type and id, note, created_at. Balance is the sum. **No updates, no deletes.**
- **magic_link_token**, **invite_link**, **invite_redemption** (identity key survives account deletion).
- **source_video** — state, language, duration_seconds, bytes, origin (upload | platform + url), rights_attested_at, ready_at, expires_at, **preview proxy object key** (ADR 0005; nullable — a missing proxy is not a failure).
- **job** — kind (import | analysis | segmentation_rerun | render | mail), status, attempt number, idempotency key, queue receipt, vendor_cost_cents, timings, error. **One row per attempt**; a Source Video's stage derives from its latest Job.
- **analysis** — params (lo/hi seconds, requested count, language override), model, prompt version, critic on/off, rerun_count, state.
- **transcript** — words with start/end, cached against the Analysis so a retry skips paid transcription; carries its own retention date.
- **candidate** — the prototype schema below.
- **clip** — candidate_id, caption_style, crop, hook_rendered, object keys, rendered_at, expires_at.
- **clip_feedback**, **import_usage** (account, month, bytes).

**Candidate shape, from the KAN-13 prototype** (`out/*/v1-*/candidates.json`) — kept because it is what round-tripped through Russian output, where the ASR splits hyphenated words and an index-only schema drifts:

```
start_idx, end_idx        transcript line range the model chose
start_quote, end_quote    both boundaries verbatim, so a snap can be verified
title, reason             user-visible; title also feeds the hook layer
score                     0–100, persisted, never displayed
match, snap               which boundary matched how, and what moved it
start, end, dur           snapped seconds after the guard chain
```

Plus state (proposed | kept | rejected) and full provenance: model, prompt version, critic verdict if it ran, **and which guard moved which boundary by how much** — without which rubric runs are not reproducible, the admin cost view has nothing to show, and "why did this cut land here?" is unanswerable.

### Engine

**Guards, in build order:** word snap with 0.15 s pad · duration clamp with one retry · overlap dedupe · pause snap, free from the gaps between ASR word timestamps · scene-change snap on ±2 s windows around each boundary only (≈13 CPU-s per Analysis, not ≈10 per source minute). **Speaker-turn snap does not ship.**

**Preview (ADR 0005).** The Analysis task emits one **854×480 H.264/AAC `+faststart` proxy** per Source Video, encoded concurrently with the transcription and segmentation calls — wall clock Fargate already bills while blocked on DeepInfra and OpenRouter. Every Candidate plays in place by seeking that one object over HTTP ranges, so there is no codec matrix in the frontend, boundary nudge cannot fall off the end of a cut, and the three free Segmentation Re-runs reuse it. **Caption Style preview is a browser overlay** off the transcript's word timestamps and the `/config` style tokens — not a render. A proxy that fails to encode does not fail the Analysis; the review screen states plainly that preview is unavailable and Keep/Skip still works.

**Chunking.** The threshold is **derived, not the round 60 minutes the ADR wrote**: `vendor_byte_cap ÷ encode_bitrate`, minus margin. At 25 MB and 16 kHz mono 64 kbps mp3 (28.8 MB/source hour) the real cap is 52.1 minutes, so a 55-minute podcast — the modal length of the stated wedge — returns 413 with no chunking path (F8). **Overlap is ≥ the window maximum (300 s), not 60 s** (F9), or a Clip longer than the overlap cannot be found across a seam. Chunks rank globally; seam duplicates fall to the overlap guard.

**Tiers** derive at read time from config thresholds. **`typical_clip_seconds` is a per-preset config value** (F12), and the offer table (`N ≤ source_seconds ÷ typical_clip_seconds`) is checked against it.

**Failure.** An Analysis fails — and writes its one automatic Refund — **only** when it ends with zero usable Candidates. A critic error, Candidates dropped by guards, or a retried malformed response all still succeed.

### Money and state integrity

The rules must be readable from a Credit history alone (ADR 0001). Four constraints carry that:

1. **Charge on confirmation**, `ceil(source minutes)`, behind an idempotency key, so two confirmations cannot double-spend.
2. **Exactly one Refund per Analysis**, enforced by a uniqueness constraint on (analysis_id, kind) — not by application logic. SQS is at-least-once and two paths observe a failure (the task, and DLQ redrive), so the database is the only honest arbiter (F14).
3. **The `JobRunner` owns the terminal transition** and is the sole writer of the failure → Refund path. The worker reports; it does not decide.
4. **Balance never negative.** An Adjustment that would go below zero is refused, not clamped.

Free and bounded, both as config: Import · Render · re-renders (per-Candidate ceiling) · Segmentation Re-runs (3). A failed Re-run does not consume the allowance. The retry CTA is suppressed after a second consecutive zero-Candidate Analysis on the same Source Video and replaced by a plain statement.

**Segmentation Re-run is a Job kind** (F21), so it appears in the Job list, the admin cost view, and the instrumentation that counts it. **Insufficient balance** blocks confirmation and offers a request-credits path (F16); the default Grant covers at least one 3-hour source.

### Retention

Per-account, therefore **not** an S3 lifecycle rule: a scheduled sweep deletes expired objects, with a bucket lifecycle rule at the longest policy as a backstop against leaks.

- Granted accounts: Source Video **7 days after ready**, Clip **7 days after render**. The clock starts at Analysis completion; confirmation does not restart it (F18).
- **Invariant: a Source Video outlives every Clip made from it** — enforced, not merely configured. The preview proxy shares the Source Video's clock and is swept with it.
- Transcripts and Candidate quote text carry their own retention date and are swept with the rest (F19); otherwise an erasure request is answered wrongly.
- Deleting an object invalidates its signed URLs. Expiry skips a Source Video with a running Job.

### Infrastructure

ADR 0002 stands. What this spec adds — cheap now, expensive in week six:

- **One scheduler** (EventBridge → Lambda) owning all three sweeps — expired Source Videos, expired Clips, and the reaper for tasks whose Job row never reached a terminal state — plus S3 lifecycle rules **including multipart-upload abort** (F25).
- **An explicit per-Job concurrency cap** and worker pool size 1, checked against the live `Fargate On-Demand vCPU` and `Rate of RunTask` quotas in `eu-central-1`, with a connection strategy fixed before testers: 50 concurrent tasks do not fit a `t4g.micro`'s ~112 connections (F24).
- SQS visibility timeout exceeds the longest Analysis or Render; the task extends it while alive.
- Any cost statement quotes **both fixed lines**, idle and in-use — $38.31 is an idle number (F23). Secrets reach workers through a secrets endpoint, not the API.

Per-object takedown and account suspend are **build scope** (F38): they gate the same first outside invite as the legal block, and "delete the account" is not an answer to a rights complaint.

### Instrumentation

Recorded from the first line of code, not retrofitted: activation (invited → first rendered Clip), repeat use, keep rate, Segmentation Re-runs per Analysis, per-Clip feedback, **import failure per platform and per client**, and **marginal cost per source hour normalised to Clips rendered** — so stated because the $0.17 wire is undefined against the all-in line and fires today on both a legitimate 30-Clip choice and the sanctioned Groq fallback.

---

## Testing Decisions

### What a good test is here

A test states something a user or the admin can observe, and survives a rewrite of the inside. It drives the system the way the product does — an HTTP request in, a response and a durable effect out — and asserts on responses, on database state the API exposes, and on what reached a port. It never asserts that a function was called, in what order, or with what shape. A test that must reach past the API to say what it means is a finding about the API, not a licence for a lower seam.

### One seam

**Every behaviour test drives the FastAPI app and drains the Job queue in process**, running the real `JobRunner`, `engine`, guards, ledger and state machines with the **eight ports faked** and nothing else faked. There is no per-module suite: guards, tiering, retention, the offer table, flag gating and the ledger are all reached through the API, because all of them are reachable through it.

```
TESTS ──▶ FastAPI app  ──▶  Postgres
              │
              └─▶ JobRunner.drain()  ──▶  engine (real)  ──▶  8 fake ports
```

`drain()` is the only test-only affordance; the alternative — asserting on a queue and trusting a worker separately — splits one behaviour across two suites and stops either from proving it. Fakes are in-memory and deterministic: `Transcription` returns a fixture transcript, `Segmentation` a fixture proposal set, `Media` records what it was asked to cut and writes a stub object, `Clock` makes retention testable without waiting seven days.

**Fixtures have real ASR shape.** `tests/fixtures/engine/{ru,en}` hold synthetic word-timestamped transcripts and candidate sets, built by the seeded `generate.py` beside them: every word is a random pseudo-word, but the token stream keeps the shape of a Whisper run — hyphen splitting, silence gaps, punctuation and all — not hand-written English that would never have found the schema problem the prototype did.

### What the one seam must prove

Money (charge once under a double submit; exactly one Refund under duplicated queue delivery; balance never negative; an Adjustment below zero refused; a retry charged again and net zero) · guards (nothing crosses a word boundary, every duration inside the window, no two Candidates overlap, seam duplicates removed) · the derived chunk threshold, asserted against the vendor byte cap and the encode bitrate rather than hard-coded (F8) · the overlap-≥-window-maximum rule (F9) · failure semantics (zero Candidates fails and refunds; a critic error or dropped Candidates still succeeds; the CTA withdrawn on the second consecutive zero) · retention (a Source Video outlives every Clip made from it; a running Job blocks expiry; signed URLs die with the object) · preview (an Analysis whose proxy failed to encode still succeeds, and the Candidates are still keepable) · flags (gate creation, never viewing; a Clip made under a lost flag still downloads) · authorization (no account reaches another's Source Video, Candidate, Clip or ledger; no creator reaches an admin contract).

### Where faking stops being honest

Three small **contract suites**, run on demand and not in CI, each proving one adapter and nothing else:

- **Transcription** against real DeepInfra: timestamps come back in the shape the guards expect; the per-request endpoint is the one used and the Batch API is unreachable from the adapter.
- **Segmentation** against real OpenRouter: parseable Candidates with both verbatim quotes, reasoning tokens pinned.
- **Media** against real ffmpeg, libass, PySceneDetect and BlazeFace on a short fixture video: an .mp4 comes out, it is 9:16, the caption layer is present, the hook layer composes on each of the three styles, the SRT parses.

They assert shape and wiring, never quality. **Quality is not a test** — it is the `docs/eval/rubric.md` calibration run, which records where the engine stands and routes work. It is not a gate and does not belong in a suite that must stay green.

### Frontend

One end-to-end smoke path — sign in, upload, confirm, review, keep, render, download — and nothing else. All behaviour is proved at the API seam, and every UI element is config-driven, so component tests would mostly assert a config file.

### Prior art

None in code — the repository has no source. The eval harness (`docs/eval/`) is the nearest thing and stays separate by design: it measures quality, tests measure behaviour.

---

## Out of Scope

From the PRD's non-goals: publishing to platforms · fully AI-generated video · translated subtitles · music, dubbing, voice clone · multi-segment Clips · source range selection · proxied imports · payment rails, pricing, promotion, go-to-market · DE and ES markets.

From the ADRs: speaker-turn snap and diarization (the chosen ASR returns no speaker labels) · GPU of any kind · Fargate Spot · NAT Gateway · Aurora Serverless v2 · an always-on worker · OAuth · chunking "done properly" (KAN-39) · per-language model defaults.

From this spec: frontend component tests · a per-module test suite · paid-tier retention · cohort-size thresholds on the tester signals (KAN-81 sets those once the denominator exists) · subject-aware reframe for faceless scenes — face tracking plus centre-crop fallback at MVP.

---

## Further Notes

**One decision remains open inside this build.**

1. **Output resolution for the 16:9 → 9:16 crop** (KAN-80). A 1080p source yields a ~608 px wide crop, so the pipeline needs an upscale step or an explicit quality floor. Interacts with the 1080p import cap.

**Settled since this spec was written.** What plays when a Candidate "plays in place" — **[ADR 0005](../adr/0005-candidate-preview-proxy.md), KAN-87**: one 854×480 H.264/AAC `+faststart` proxy per Source Video, emitted by the Analysis task in the wall clock it already spends blocked on the ASR and LLM APIs, with Caption Style preview as a browser overlay off the `/config` style tokens rather than media. **+$0.0119 per source hour (+12.6 %), $0.0950 → $0.1069** — well under the +20–25 % the option was priced at, because the encode hides in billed idle time and 480p playback costs a fifth of streaming the 1080p original. fMP4 remux was rejected as not actually near-free (a second full-size copy is +$0.0097, the same order) and not standalone (HEVC, ProRes, MKV and 10-bit fall through it as surely as VP9/Opus); render-first was rejected for reversing the KAN-15 flow. **There is no fallthrough case:** every Source Video plays as its proxy whatever came in, so KAN-91's format selection is unconstrained and a failed proxy degrades to "preview unavailable" rather than failing the Analysis.

**Nothing in the design pack is a binding quality bar** — deliberately, decided by the founder: no product-level go/no-go and no binding entry gate. The calibration run records where the engine stands and routes work; it does not block the tester invite. Two trip-wires remain live: import failure >25 % on any one platform over ≥20 imports, and measured marginal cost per source hour above the repaired threshold.

**Unmeasured at ship, knowingly:** burned-in captions, the crop and hook text — no rubric criterion scores a rendered Clip. Speaker turns in interviews. Word-timestamp accuracy, for any vendor. The Russian-quality claim the positioning rests on.

**Red-team FIX items not yet applied to the pack** are tracked at KAN-83 and KAN-47. Several are encoded directly here — the derived chunk threshold, the overlap rule, the refund uniqueness constraint, the retention clock trigger, the scheduler, admin takedown, the per-Render hook toggle — so there this spec is ahead of the documents it came from. Where they disagree, this spec is the newer decision.
