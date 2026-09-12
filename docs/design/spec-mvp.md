# Spec: Shorts Creator MVP

Synthesized 2026-09-12 from the wayfinder map (Jira epic KAN-5), `CONTEXT.md`, and the research memos under `docs/research/`. Where a map decision is still open, this spec states a default and marks it **(assumption)**; the corresponding wayfinder ticket can overturn it.

## Problem Statement

Creators who publish long talking-head video (podcasts, interviews, webinars, streams) need a steady supply of short vertical clips for Shorts, Reels, TikTok and VK Clips. Hand-editing one long video into ten clips takes hours: finding the moments, cutting on a clean sentence, reframing to 9:16 so the speaker stays in frame, and captioning every word. Existing tools cut mid-thought and strip context, hang for hours and still consume credits, hide what a job will cost until it has run, and are unproven on Russian speech. Russian-speaking creators also need links from VK Video, Rutube and Dzen to work, not only YouTube.

## Solution

A web application where a creator brings one long Source Video by upload or by pasting a link, and gets back ranked, self-contained Clip proposals with a reason for each. The creator picks the Candidates they like, nudges boundaries word by word, chooses a caption style, and downloads finished 9:16 Clips with burned-in captions plus an SRT file. Cutting happens only on Logical Boundaries, so no Clip starts or ends mid-word, mid-sentence or mid-turn. Credits are charged once per source minute at analysis, re-renders are free, and any failed job refunds its Credits automatically. An admin panel lets the founder create Invite Links with preset Credit Grants, top up any account, switch experimental features on per user, and see what each job cost. The interface works in English and Russian; the engine transcribes both.

## User Stories

### Access and accounts

1. As a creator, I want to sign in with an emailed magic link, so that I can use the product without a password or a Google account.
2. As a creator, I want to sign in with Google, so that I can get in with one click.
3. As a creator, I want to open an Invite Link and land in an account that already holds Credits, so that I can test the product without paying.
4. As a creator, I want to switch the interface between English and Russian, so that I can work in my own language.
5. As a creator, I want to see my Credit balance on every page, so that I always know what I can afford.
6. As a creator, I want to delete my account and all my videos, so that I control my data.

### Bringing in a Source Video

7. As a creator, I want to upload a video file up to 3 hours and 5 GB directly from my browser, so that I can process recordings I have locally.
8. As a creator, I want to paste a YouTube, VK Video, Rutube or Dzen link, so that I do not have to download and re-upload my own published videos.
9. As a creator, I want to paste a Google Drive, Vimeo or Twitch link, so that recordings stored elsewhere work too.
10. As a creator, I want to confirm that I own or hold the rights to the video before it is processed, so that the product and I are both covered.
11. As a creator, I want to see a resumable upload progress bar, so that a 4 GB upload over a flaky connection does not start over.
12. As a creator, I want to be told before analysis how many Credits it will cost, so that nothing is charged that I did not expect.
13. As a creator, I want a clear per-platform notice that link import can occasionally fail, so that a failure is not a surprise.
14. As a creator, I want a link import that fails after retries to offer me a direct upload instead, so that I can still get my Clips.
15. As a creator, I want a link import to cost nothing if it fails, so that I am not charged for a video that never arrived.
16. As a creator, I want to choose the spoken language of the video or let it be detected, so that transcription is accurate.
17. As a creator, I want to choose a target Clip length window (15 to 30, 30 to 60, 60 to 90 seconds), so that Candidates fit the platform I publish to.

### Analysis and Candidates

18. As a creator, I want analysis to run in the background and show its stage (importing, transcribing, finding moments), so that I know it is progressing.
19. As a creator, I want an emailed or in-app notice when Candidates are ready, so that I do not have to keep the tab open.
20. As a creator, I want a ranked list of Candidates, each with a score, a one-line reason and a suggested title, so that I can judge them at a glance.
21. As a creator, I want every Candidate to start and end on a Logical Boundary, so that no Clip cuts a word, a sentence or a speaker mid-turn.
22. As a creator, I want each Candidate to be a self-contained thought with a hook and a payoff, so that it works without the surrounding context.
23. As a creator, I want to preview a Candidate in place before rendering, so that I only render what I will use.
24. As a creator, I want to read the transcript around a Candidate with the Candidate highlighted, so that I can check what was said.
25. As a creator, I want to nudge a Candidate's start and end to neighbouring words, so that I can tighten or extend it without a timeline editor.
26. As a creator, I want to reject Candidates I do not like, so that my list shows only what matters.
27. As a creator, I want to create my own Candidate by selecting a span of transcript, so that I can grab a moment the system missed.
28. As a creator, I want analysis on a two-speaker interview to respect speaker turns, so that a Clip does not end while the guest is mid-answer.
29. As a creator, I want a Russian-language video to transcribe as accurately as an English one, so that Cyrillic captions are usable without correction.
30. As a creator, I want to fix a transcription error in a caption before rendering, so that a misheard name does not get burned in.

### Rendering and output

31. As a creator, I want an accepted Candidate rendered as a 1080 by 1920 vertical Clip, so that it is ready for Shorts, Reels, TikTok and VK Clips.
32. As a creator, I want the crop to follow the speaking face smoothly, so that the speaker stays centred without me keyframing anything.
33. As a creator, I want to set a fixed crop position for a Clip when the automatic one is wrong, so that I can override the tracker.
34. As a creator, I want to choose one of three caption styles (plain, word highlight, boxed), so that captions match my channel's look.
35. As a creator, I want captions burned into the video with the current word highlighted, so that the Clip reads well with sound off.
36. As a creator, I want an SRT file alongside every Clip, so that I can upload captions separately or edit them.
37. As a creator, I want Cyrillic captions rendered in a font that displays every character, so that Russian Clips look right.
38. As a creator, I want to download a single Clip or all Clips of a Source Video as one archive, so that publishing ten Clips is one download.
39. As a creator, I want re-rendering with a different caption style or crop to be free, so that I can iterate without spending Credits.
40. As a creator, I want to see when each Clip and Source Video will expire, so that I download in time.

### Credits and failures

41. As a creator, I want one Credit charged per source minute at the moment analysis starts, so that the cost is predictable and charged once.
42. As a creator, I want a full automatic refund when analysis fails, so that I never pay for a job that did not finish.
43. As a creator, I want a Credit history showing every charge, refund and grant, so that I can audit my balance.
44. As a creator, I want a failed job to tell me plainly what went wrong and what I can do, so that I am not stuck with a spinner.
45. As a creator, I want to retry a failed job myself, so that a transient failure does not require support.

### Admin panel

46. As the admin, I want to create an Invite Link with a Credit Grant amount, a maximum number of uses and an expiry, so that I can give a tester or a prospect a bounded trial.
47. As the admin, I want to see which accounts came from which Invite Link, so that I know where testers came from.
48. As the admin, I want to add or remove Credits on any account with a note, so that I can reward, compensate or extend a tester.
49. As the admin, I want a list of all accounts with balance, last activity and flags, so that I can see who is active.
50. As the admin, I want a list of all jobs with stage, status, duration and vendor cost, so that I can spot hangs and expensive jobs.
51. As the admin, I want to retry or refund a job from the job list, so that I can fix a tester's problem in one click.
52. As the admin, I want to switch a feature flag on or off per account, so that I can rotate experimental features across testers.
53. As the admin, I want a cost-per-job view broken down by stage (import, transcription, segmentation, render, proxy bandwidth), so that I know the unit economics from real jobs.
54. As the admin, I want per-account retention policy visible and editable, so that I can give a tester longer storage.

### Flag-gated extras (rotating slot, not on by default)

55. As a creator with the hooks flag, I want a suggested hook line and title per Candidate, so that I can post faster.
56. As a creator with the translation flag, I want captions translated into a second language and burned in, so that one Clip serves two audiences.

### Legal and privacy

57. As a creator, I want a privacy policy that says which vendors process my video and for how long it is kept, so that I can trust the service with unreleased footage.
58. As a rights holder, I want a visible notice-and-takedown contact, so that I can report an infringing upload.
59. As the admin, I want vendor accounts locked to tiers that do not train on customer data, so that a tester's footage never becomes training material.

## Implementation Decisions

### System shape

- Three deployable parts: a Next.js web app (creator UI and admin panel), a Python API service, and Python workers. Postgres holds all state; a queue carries jobs; object storage holds Source Videos and Clips; a CDN serves downloads.
- Infra posture **(assumption, pending the infra ADR)**: AWS in eu-central-1. S3 with presigned multipart upload straight from the browser, SQS, ECS Fargate Spot for workers, a small Fargate service for the API, RDS Postgres on the smallest instance, CloudFront in front of the Clip bucket. Public subnets with security groups; no NAT gateway. Idle cost target under $150 per month.
- The importer is its own worker type with its own network egress through a proxy pool, separate from transcode and render workers, so import failures and rate limits never block the rest of the pipeline.
- Every external dependency sits behind a port the pipeline calls: Transcriber, Segmenter, Importer, FaceTracker, Renderer, ObjectStore, Mailer. Vendors are adapters. This is also the test seam (see Testing Decisions).

### Domain lifecycle

Vocabulary per `CONTEXT.md`. States below are the spec's default **(assumption, pending the domain-model ticket)**.

- Source Video: `created` → `receiving` (upload in progress or import running) → `received` → `analyzing` → `ready` (Candidates exist) → `expired`. Failure branches: `import_failed` (no Credits charged, upload offered) and `analysis_failed` (Credits refunded). A Source Video records how it arrived (upload or import, platform, original link), duration, language, the Rights Attestation (timestamp, account, text version) and its expiry time.
- Candidate: `proposed` → `accepted` → `rendering` → `rendered`; or `rejected`. Creator-made Candidates start at `accepted`. Candidates expire with their Source Video; rendered Clips do not.
- Clip: `rendered` → `expired`. A Clip belongs to exactly one Candidate and carries its caption style, crop mode and the render settings used, so a re-render is a new Clip on the same Candidate.
- Credits: a ledger of signed entries (charge, refund, grant, adjustment) per account; balance is the sum. Analysis charges `ceil(duration_minutes)` Credits when it starts; a failed analysis writes a matching refund; renders and re-renders write nothing; imports write nothing. Whether imports later carry a surcharge is deferred to pricing.
- Retention is a per-account policy with two numbers, Source Video days and Clip days. Default for accounts created through an Invite Link: 1 and 7. A scheduled job deletes expired objects and marks records expired; expiry times are shown in the UI from the moment an object exists.
- Feature Flags are a set of named booleans on an account, editable only by the admin, read by the API to gate the rotating-slot features.
- Invite Link: token, Credit Grant amount, max uses, uses so far, expiry, creator, and the retention policy to apply. Redeeming one creates or logs into an account and writes a grant entry referencing the link.
- Account carries a role (`creator` or `admin`), locale, and the retention policy.

### Cutting engine

- Transcriber default **(assumption, pending the engine ADR)**: Deepgram Nova-3 Multilingual with word-level timestamps and diarization, account set to opt out of training. Fallback adapter: self-hosted WhisperX, not built at MVP but the port must not assume vendor-specific fields.
- Segmenter: an LLM called through OpenRouter, model set by configuration, baseline Claude Sonnet 5 **(assumption)**; OpenRouter's provider filters exclude providers that log or train. The prompt receives the transcript as numbered sentences with word timings, speaker labels, the target length window and the language; it returns structured JSON. Transcripts longer than the model's comfortable window are split into overlapping 20-minute chunks with a final ranking pass.
- Candidate schema returned by the Segmenter, then normalized by the pipeline: start and end as word indices (converted to milliseconds from the transcript), score 0 to 100, reason (one sentence, in the video's language), title, hook line, speaker ids covered, and the boundary type at each end (sentence end, speaker turn, pause).
- Logical Boundary enforcement is deterministic and outside the model: the pipeline snaps each end to the nearest word boundary, rejects spans that begin or end inside a sentence per punctuation and pause heuristics, rejects spans that end inside a speaker turn in multi-speaker transcripts, and drops spans outside the length window with a 20 percent tolerance.
- Scene-change guard: PySceneDetect AdaptiveDetector runs once per Source Video; if a Candidate end lies within 300 milliseconds of a hard cut, the end moves to the nearest word boundary before the cut.
- A Candidate list is capped at 20 per Source Video by default; the user can request more within the same charge.

### Reframing and rendering

- FaceTracker: MediaPipe face detection sampled at a few frames per second, choosing the largest or most central face, smoothed with an exponential moving average, producing a crop path; falls back to a centred crop when no face is found for more than two seconds; a per-Clip manual crop overrides the path entirely.
- Renderer: ffmpeg with libass. Crop to 9:16 using the crop path, scale to 1080 by 1920 (upscaling from the crop is accepted at MVP), burn ASS captions with karaoke tags for the word-highlight style, encode H.264 with AAC audio. Output resolution is fixed; the quality floor caused by cropping a 1080p source is documented in the UI as "4K sources give sharper Clips".
- Caption styles are three named ASS templates (plain, highlight, boxed) with a font that covers Latin and Cyrillic. SRT is generated from the same word timings.
- Captions are editable per Candidate before rendering by editing transcript words; edits are stored on the Candidate, not the Source Video transcript.

### Importer

- yt-dlp inside the importer worker, with a PO-token provider sidecar and a small pool of cookie-bearing sessions for YouTube, routed through a residential proxy vendor chosen at build time; other platforms go direct until proven blocked. Quality is capped at 1080p. Bounded retries across player clients; on final failure the Source Video enters `import_failed` with a platform-specific message and an upload call to action.
- The rights attestation text, version, timestamp and account are stored with the Source Video for both upload and import. The UI shows a per-platform reliability notice at the point of paste.
- Import bandwidth through the proxy is recorded per job in gigabytes for the admin cost view.

### API contracts (resources and operations, not paths)

- Auth: request magic link, complete magic link, Google OAuth callback, current account.
- Invite Links: redeem (public); create, list, revoke (admin).
- Source Videos: create by upload (returns multipart upload target), create by link, get (with stage and expiry), list, delete; start analysis (returns the Credit cost first, then confirms), retry.
- Candidates: list for a Source Video (ranked), accept, reject, adjust boundaries, edit caption words, create from transcript span, request more.
- Renders and Clips: render a Candidate with style and crop settings, get Clip, download Clip, download all Clips as an archive.
- Credits: balance, ledger.
- Admin: accounts list and detail, adjust Credits, set flags, set retention, jobs list, retry job, refund job, cost per job.
- All list endpoints paginate; all job-creating endpoints return a job id whose status is pollable; the UI polls, no websockets at MVP.

### Cross-cutting

- Configuration guardrails enforced at startup: transcription and LLM vendor settings must be the non-training tiers, or the workers refuse to start.
- Every job stores stage timings and per-stage vendor cost (transcription minutes, LLM tokens, proxy gigabytes, worker seconds) so the admin cost view and the unit-cost model come from real data.
- Localization: all UI strings in English and Russian from the first screen; the engine's reasons and titles are produced in the video's language.
- Legal must-haves shipped with the MVP: terms with a user-content licence scoped to processing, privacy policy naming vendors and retention, a notice-and-takedown contact, a registered DMCA agent before US testers upload, data-processing agreements accepted with each vendor.

## Testing Decisions

A good test drives the system through a boundary a user or operator would use and asserts on what they could observe: a state transition, a Credit balance, a file that exists with the right duration and resolution, a response body. Tests never assert on internal calls, prompt text or private helpers. Tests are grouped in classes per behaviour area, follow red-green-refactor, and aim at roughly 80 percent of behaviours that matter rather than line coverage. Bug fixes add a regression test first.

Seams, from highest to lowest, with the intent that almost everything is tested at the first one:

1. **The API boundary with an in-process job runner and fake vendor adapters.** Tests call the API as the web app would, the job runner executes queued jobs synchronously in the test process, and the Transcriber, Segmenter, Importer, FaceTracker and Mailer ports are replaced by fakes fed with recorded fixtures (one Russian and one English transcript with word timings and two speakers; a scripted Segmenter output; an Importer that succeeds, fails, or fails-then-succeeds). This seam covers upload and import flows, Credit charging and refunds, Candidate ranking and Logical Boundary enforcement, boundary nudging, rendering requests, retention expiry, Invite Link redemption, feature flags and the whole admin panel. The ObjectStore is a local-filesystem adapter in tests.
2. **The Renderer with real ffmpeg on tiny fixtures.** A handful of five-second fixture videos (16:9, one face, two faces, no face) run through the real Renderer and FaceTracker; assertions check output duration, 1080 by 1920 resolution, presence of subtitle tracks or burned pixels in a known region, and SRT content. This is the only seam that touches real media tooling, kept small because it is slow.
3. **An offline evaluation harness, not part of the test suite.** The evaluation set and rubric from the wayfinder map score real Segmenter output on real videos; results are recorded per prompt and model version. It gates engine changes by human review, not by CI.
4. **A browser smoke test of the critical path** (sign in by Invite Link, upload a fixture, accept a Candidate, download a Clip) against the web app with the API stubbed, run before releases rather than on every commit.

Prior art: none in this repository; conventions come from the project's feature-development and TDD skills.

## Out of Scope

- Payments, pricing tiers, public sign-up without an Invite Link, and any go-to-market work (iteration 2).
- Direct publishing or scheduling to any platform; users download and publish themselves.
- Fully AI-generated video, B-roll insertion, dubbing or voice cloning, music beds (iteration 2 spikes).
- Signal-fusion or multimodal video-model cutting; the MVP engine is transcript-driven only.
- Team workspaces, seats, brand kits, a public API, a mobile app, 4K output, custom fonts.
- Lawyer-grade compliance work beyond the must-haves listed; music licensing and AI-content labelling analysis.

## Further Notes

- The wayfinder map still holds open decisions that this spec pre-empts with defaults: infra posture, engine components, launch segment, the domain-model grilling and the two prototypes. Each default is marked **(assumption)** above; if a ticket resolves differently, the spec is amended, not the other way round.
- URL import was kept core by explicit founder decision on 2026-09-12 despite the legal memo's caution; the risk is accepted and must be restated in the terms and the internal risk register. A 2 GB YouTube import costs several dollars in proxy bandwidth, roughly ten times all other processing for a source hour, so the admin cost view must attribute proxy gigabytes per job from day one and the two build-phase spikes in the map's fog (ISP-class proxies, reachability of RU platforms from AWS) should run early.
- Cropping a 1080p source to 9:16 leaves about a 608-pixel-wide image before upscaling; the MVP accepts this and tells users that 4K sources look sharper. A sharper path (super-resolution, or a split layout) is future work.
- Whether testers physically in Russia are served at all is an open map question with legal weight (152-FZ, voice as biometric data); the spec assumes Russian-speaking testers abroad until that is decided.
- Research memos backing these decisions: competitor teardown, market sizing, ASR and LLM options, worker video components, infra cost comparison, MVP-scope legal, URL import mechanics, all under `docs/research/`.
