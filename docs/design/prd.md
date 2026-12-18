# Vidrezo — PRD v1

**Ticket:** KAN-22 · **Date:** 2026-09-16 · **Status:** product scope for the MVP tester phase, pre-revenue.

Product behaviour is stated here in full. Technical rationale is **not** restated — it lives once, in the ADRs and memos linked per section. Vocabulary is `CONTEXT.md` and is used exactly (Source Video, Candidate, Clip, Job, Analysis, Render, Credit, Feature Flag, Invite Link…). This is not a build spec; that is produced after the map closes.

## 1. Problem

Creators with long-form video need short vertical output and get it by hand-editing or not at all. Vidrezo turns one long **Source Video** into many short vertical **Clips** the owner downloads and publishes themselves. No synthetic video is generated, now or near term. Nothing is published on the user's behalf.

The pipeline is not novel — [Clips AI](https://github.com/ClipsAI/clipsai) (MIT, abandoned 2024-01-17) did transcript clip-finding and face reframing. Defensibility rests on Russian cut quality, the product around the engine, and distribution (KAN-20).

**Market** (`docs/research/market-sizing.md`): EN SAM ~$250M, RU SAM ~$47M; bottom-up 3-year SOM floor ~$1M ARR combined. EN has 4+ funded incumbents claiming 1.5–12M users each; RU has a thin set (MnogoReels, Reels-Boss). RU podcasters and interview creators reached via Telegram are the most reachable first wedge — 69% of surveyed RU bloggers run a Telegram channel. The claimed Cyrillic-ASR advantage of Western tools is **unproven**.

## 2. Who it is for

KAN-18 refused a segment filter. The PRD is written for **all bloggers and creators, every format** — talking head, interview and podcast, coaching and webinar, travel, in-car, archival, screencast, gameplay. No format is designed out.

- **Languages:** RU and EN both at MVP. DE/ES are iteration 2.
- **Geography:** no filter. The MVP is not sold, so 152-FZ localization and the Russian voice-as-biometric regime do not gate the tester phase. Both return the moment money changes hands (§10).
- **Recruiting order:** deferred. "RU-first" is an invite-list order only and constrains nothing in the build.

**What refusing the filter bought.** Reversibility, in the one direction that is cheap. The tester invite can go to anyone who says yes, which matters at a cohort of 10–30 with no marketing budget; and the engine is built general, so narrowing later is a config and invite-list change, while widening a narrow build would have been rework. The format question is therefore answered by tester data rather than by a pre-launch guess at a persona the founder had no users to check. Recorded at KAN-23's request, which found four costs on the record and no stated benefit.

**Cost of refusing the filter, accepted:** the eval set measures a narrower product than the one being built (five single-speaker videos; no two-speaker interview, travel, in-car or archival case), and the reframe must follow the subject rather than the face. See §12.

## 3. MVP core

Three things, all core. Everything else is a non-goal (§11).

### 3.1 Input — upload and URL import, both core

| | Behaviour |
|---|---|
| **Upload** | Presigned multipart PUT straight to S3; no byte passes through the API. |
| **URL import** | YouTube, VK Video, Rutube, Dzen. Runs as an **Import** Job, never charged. Direct egress, **no proxy in the MVP**; falls back to the upload path when a bot wall refuses. Capped at 1080p. Each platform carries a "may fail" notice. |
| **Limits** | 3 hours and 5 GB per Source Video. Per-account import cap in raw GB/month, configurable, suggested 10 GB for granted accounts. |
| **Rights** | A **Rights Attestation** is recorded at upload *and* at import time. |

Import failure rate is unmeasured by design — the MVP carries an unknown failure rate instead of a known $3–14 proxy cost per source (KAN-37). Per-platform and per-client instrumentation is a build requirement; the ceiling is §13's trip-wire.

### 3.2 Autocut into logically bounded Clips

The user gets ranked **Candidates** with a reason and picks; the system never decides alone. Detail and rationale: [ADR 0003](../adr/0003-cutting-engine-components.md).

- **Length window** — presets short 15–60 s, **standard 30–180 s (default)**, long 60–300 s. The backend takes lo/hi as parameters and clamps only to an absolute 15 s / 300 s. *Letting the thought set the length was the single biggest quality gain measured.*
- **Candidate count** — 5/10/15/20/30/50, default 10. An option is offered only when `N ≤ source_seconds ÷ typical_clip_seconds` for the chosen preset.
- **Ranking** — each Candidate carries a score 0–100 that is **never displayed**. Users see a **Best / Strong / Good** tier derived at read time from config thresholds, so tuning needs no data change.
- **Honesty rule** — fewer Candidates than requested are returned and stated, never padded.
- **Language** — detected by ASR, stored on the Source Video, passed explicitly to the prompt, and overridable in the UI.
- **Long sources** — over 60 minutes, split into uniform 30-minute chunks with 60 s overlap and ranked globally; seam duplicates fall to the overlap guard.
- **Failure** — an Analysis fails, and writes its one automatic Refund, **only** when it ends with zero usable Candidates. A critic error, Candidates dropped by guards, or a retried malformed response all still succeed.

### 3.3 Auto-subtitles

Burned-in styled captions in one of three **Caption Styles** (plain, highlight, boxed), all word-timed karaoke, plus **SRT export**. Style is chosen per Render and previewable before rendering — as a browser overlay off the transcript's word timestamps, not a spent render ([ADR 0005](../adr/0005-candidate-preview-proxy.md)).

### 3.4 Vertical reframing

9:16 crop with face tracking and a manual override. **Face-only at MVP** — subject-aware reframe for faceless scenes (travel, in-car, archival, screencast) is a build-phase item, KAN-44.

### 3.5 Per-Clip feedback

A thumb up/down and one optional free-text line on each **rendered Clip**, in the Clips list. Ambient — no modal, nothing blocking the download. Stored per Clip.

The seam is deliberate. On the review screen **Keep/Skip already is a vote**, so a thumb beside it collects the same bit twice; what Keep/Skip cannot say is *"I kept it, rendered it, watched it, and it is still good."* That is the only new information, and it arrives after render. Decided in KAN-78; it is the tester-side half of the quality signal in §13 and the adoption signal ADR 0004 owes the rotating slot.

## 4. Rotating slot and Feature Flags

One rotating slot, one occupant: **hook/title text** ([ADR 0004](../adr/0004-first-rotating-slot-feature-hooks.md)). Music and translated subtitles do not ship.

- The Candidate's stored `title`, prefilled and **editable inline** before Render, under the per-row "adjust" control.
- Its **own ASS layer**, not a fourth Caption Style, so it composes with all three.
- Placement, duration, font, size and colour configurable; defaults to upper third, first 2–3 s.
- **Free of Credits** — it rides on Render, which is never charged.
- Titles are always generated and stored; the flag gates only their rendering.

**Feature Flags** are a string-keyed set shipping with exactly one recognized name, `hooks` — so the slot rotates by config, not migration. Unshipped names appear nowhere, in either UI. A flag **gates creation, never viewing**: a user who loses a flag keeps every Clip already made with it. Flags surface as an "Extras" list on Account, with inline "not enabled" notes where the feature would appear.

**The slot is reviewed once**, at the end of the tester phase, against flag adoption (share of flagged testers who leave it on after first use) and whether flagged Clips move the rubric's blind "would post" score. Weak on both → rotate to translated subtitles (KAN-42), whose karaoke-retiming cost is now known.

## 5. Credits, retention and accounts

Rules must be readable from a Credit history alone ([ADR 0001](../adr/0001-credit-ledger-and-refund-rules.md)).

| Rule | |
|---|---|
| Price | **1 Credit per started source minute**, `ceil(source minutes)`, charged the moment the user confirms an Analysis |
| Free | Import, Render, bounded **re-renders** (per Candidate, configurable) and bounded **Segmentation Re-runs** (3, configurable) |
| Balance | Sum of an append-only **Credit Ledger** (Charge, Refund, Grant, Adjustment), **never negative**; an Adjustment that would go below zero is refused, not clamped |
| Refund | Exactly one per Analysis — automatic on failure, or admin-issued once even on success. No partial refunds |
| Retry | A retry by user or admin is a **new Analysis, charged again** (net zero after the refund). Automatic retries live inside one Analysis and write nothing |
| Provenance | Every entry carries an actor and a reference (Analysis, Invite Link, admin note); the admin refund button is idempotent |

**Segmentation Re-run** replaces the proposed set and preserves every kept or rejected Candidate and every rendered Clip.

**Retention Policy is per-account**, not global: granted-credit accounts keep a Source Video **7 days** after it becomes ready and a Clip **7 days** after render. **Invariant: a Source Video outlives every Clip made from it.** The source clock was raised from 1 day by KAN-23: free re-render and every "adjust" control — boundary nudge, Caption Style, crop, hook text — need the source bytes, so a shorter source clock silently withdrew all of them on day 2 while the Clips were still listed and downloadable. Clocks start at ready and at render; expiry skips running Jobs. Paid-tier retention is an iteration 2 pricing decision. Retention is cheap — equal 7-day clocks cost $0.0083 per source hour more than 1/7, and the most generous policy modelled adds $0.046 — so set it by user value and legal exposure, not cost.

**Invite Link** is an onboarding profile: Credit Grant amount, Retention Policy, initial Feature Flags, max uses, expiry. Redeeming it signs in or creates an account; one redemption per account per link.

**Sign-in is a magic link**, decided in KAN-23: the API writes a token row and a worker sends the mail. OAuth is not in the MVP — its authorization-code exchange and JWKS fetch are synchronous back-channel calls made inside the redirect the browser is already waiting on, and ADR 0002 keeps the API off the internet, so they cannot be moved into a worker. Accepted cost: the first email can take 30–90 s while its task starts. Closes KAN-79.

**Account deletion** keeps Jobs and ledger entries under an anonymous tombstone id; media and personal data are hard-deleted.

## 6. User flows

Accepted from prototype v2, KAN-15 (branch `prototype/review-flow`).

**Screens:** Library · New Source Video · Source Video (stages → cost confirmation → review → Clips) · Credits · Account.

1. **New Source Video** — upload or paste a link, with the Rights Attestation. Import or upload progress shows as a stage.
2. **Cost confirmation** — a card states the Credits an Analysis will cost before it is charged. Confirmation is the charging event.
3. **Stage bar** — the Source Video's stage is derived from its latest Job, named in plain words.
4. **Review (the core screen)** — defaults to a **guided** layout: a suggestion card ("keep the top 3") with one primary keep-and-render action; Clip length selector and the free re-run beside it; simple rows showing tier, title, reason and Keep/Skip; everything else behind a per-row **"adjust"** disclosure (boundary nudge, Caption Style, crop, hook text). Candidates **play in place** before rendering, against one 480p proxy the Analysis emits per Source Video; caption-style preview is a separate toggle, drawn as a browser overlay rather than rendered ([ADR 0005](../adr/0005-candidate-preview-proxy.md)). The ranked-list, transcript-first and triage-deck layouts were reviewed and not chosen.
5. **Failure** — an inline refund-and-retry CTA stating what the retry costs. The CTA is withdrawn after a second consecutive zero-Candidate Analysis on the same Source Video (configurable), and replaced by a plain statement that the source holds no speech the engine can cut, Credits refunded. That failure is deterministic, so a third attempt spends the ASR bill again and returns the same nothing.
6. **Clips** — download per Clip and SRT export; **expiry is shown on every object**; per-Clip feedback sits beside each Clip (§3.5).

**Standing UI rule:** every element is configurable, never hard-coded — suggestion count, length windows, caption styles, re-run limit, retention defaults, stage names, copy. Every screen defaults to a guided state with **one** suggested action.

## 7. Admin panel

Users · Jobs (per-attempt vendor cost, retry, one-time idempotent refund) · Invite Links (Credit cap, expiry, use count) · per-user Feature Flags · Cost per Job. Accepted as prototyped; this is the founder's daily surface during the tester phase, and the cost view is what validates §9 against reality.

## 8. Engine — by reference

[ADR 0003](../adr/0003-cutting-engine-components.md). Transcript-driven: word-timestamped ASR → LLM segmentation into scored Candidates → code-side guards snap boundaries → ffmpeg cuts.

- **ASR:** DeepInfra `whisper-large-v3`, $0.027/source hour, **per-request only — never the Batch/bulk API**, whose docs permit longer encrypted on-disk storage outside the ToS Zero Data Retention commitment (KAN-46); >60-min chunking stays ordinary requests. Fallbacks in order: Groq `whisper-large-v3` ($0.111, identical model, the only one with a full Art. 28 DPA chain), Deepgram Nova-3 ($0.258).
- **LLM:** DeepSeek V4 Flash as generator and critic via OpenRouter, **critic off by default**; model and critic are config switches. OpenRouter is rejected for audio — it cannot carry the non-training requirement.
- **Guards, in build order:** word snap (0.15 s pad) · duration clamp with one retry · overlap dedupe · pause snap · scene-change snap (±2 s windows). **Speaker-turn snap does not ship** (§12).
- **Calibration run before outside testers:** one full-set rubric run (`docs/eval/rubric.md`) with the chosen ASR and models. **It is not a gate.** KAN-23 retired the hard bar: no run had ever cleared it (best cell mean A 1.33 against a 1.8 threshold, and the shipping config is the worst RU cell at A 0.50 with 4 boundary failures), it ran a length window the product does not ship, it scored Candidates rather than the rendered Clip a tester watches, and it was licensed to rewrite its own thresholds immediately after the run it gated. Its numbers are now calibration targets: the run records where the engine stands, routes work, and decides whether the critic flips on for Russian. It does not block the tester invite — and neither does anything else (§13).

## 9. Infrastructure and cost — by reference

[ADR 0002](../adr/0002-aws-native-infra-per-job-fargate.md) and `docs/design/unit-costs.md`.

AWS-native in `eu-central-1`: S3, SQS + DLQ, **one on-demand Fargate task per Job** (2 vCPU, CPU-only), RDS `t4g.micro`, App Runner API, Amplify frontend, CloudFront signed URLs. No NAT Gateway, no always-on worker, no GPU.

| | |
|---|---|
| **Fixed idle** | **$38.31/month**, none of it worker |
| **Per source hour** | **$0.107** at the default 10 Clips (band $0.086–$0.156), at §5's 7-day/7-day granted retention and [ADR 0005](../adr/0005-candidate-preview-proxy.md)'s preview proxy |
| **Per Credit / per Clip** | $0.0016 / $0.0095 fully loaded, $0.004 marginal |
| **Shape** | Render tasks 42%, ASR 28%, source storage 10%. Below ~500 source-hours/month the **fixed** line is the bill: $48/mo at 100 source-hours, $136 at 1,000 |

Consequences that matter to product decisions: Clip count is a **quality** lever, not a cost lever ($0.065 at zero Clips, $0.107 at ten, $0.191 at thirty). Three free Segmentation Re-runs add 28% on top of a charged hour — the largest free-work exposure, now bounded along with re-renders (§5) — and they reuse the preview proxy rather than re-cutting it. Import failure is a UX risk, not a COGS one (~$0.005 per unproxied import). Falling back from DeepInfra to Groq costs 1.8× unit cost; to Deepgram, 3.2×. **Note the collision KAN-23 recorded and did not repair, now wider:** at this retention both thirty Clips ($0.191) and the Groq fallback ($0.191) sit above §13's $0.17 trip-wire, and KAN-87's proxy put the plain high band at $0.156 — so a sanctioned choice, or a single bad wall-clock estimate, trips an infra alarm.

**Every wall-clock figure is estimated and compute is 56% of the total — the first end-to-end run validates this model as well as ADR 0002's CPU budget.**

## 10. Legal must-haves at MVP scope

Founder-level diligence, **not legal advice**, not lawyer-reviewed.

**Content rights.** Upload- and import-time Rights Attestation. ToS clause granting a **limited** processing license, scoped to running the service. DMCA policy plus a **registered DMCA designated agent** with the US Copyright Office (~$6, 3-year renewal calendared) before any US user can upload. DSA Art. 16 notice-and-action mechanism, Art. 11/12 contact points, Art. 14 T&C transparency — none carve out by company size. Art. 13 EU legal representative if the entity sits outside the EU.

**Privacy.** Privacy policy naming subprocessors, lawful basis and concrete retention numbers. **A DPA with every production ASR and LLM vendor — required at first revenue; at the invite-only tester phase, satisfied by contractual non-training plus retention terms in the vendor's own ToS, which is the basis on which the ASR vendor was accepted below.** Production locked to **non-training tiers** as a config guardrail, not just paperwork. Retention enforced in code. Art. 30 records from day one. GDPR Art. 27 EU representative (separate from the DSA one).

**URL import.** Ships with the Rights Attestation at the point of paste.

**Russia.** Russia-specific obligations (152-FZ localization, biometric-data rules, any OFAC/BIS read) are out of scope for the unpaid tester phase and are scoped before **first revenue**. `.ru` is deferred with it — 569-FZ (in force 2026-09-01) requires ESIA identity verification for every `.ru` action, and a `.ru` is itself a factor arguing the service targets Russian users.

**ASR vendor terms, settled KAN-46 2026-09-16.** DeepInfra's ToS (last modified 2026-08-17, missed by KAN-38) carries contractual non-training and **Zero Data Retention by default** in §7(b), binding on self-serve use, with §5(a) making ZDR override every other DeepInfra policy or doc. Two of §4's four asks remain **open and owned by KAN-81's legal block**: no DPA or SCCs (US processing, no Art. 28(3) audit/breach/DSR terms), and a sub-processor list last updated 2024-09-06 that §6(a) lets DeepInfra change without consent or notice. The founder accepted this for an invite-only tester phase on 2026-09-16 and declined to request a DPA; it returns at first revenue. **Build guardrail:** ASR must not use DeepInfra's Batch/bulk API, whose docs allow longer on-disk storage.

## 11. Non-goals

Not in the MVP, deliberately:

- **Publishing to platforms.** Users download and publish themselves.
- **Fully AI-generated video**, now or near term.
- **Translated subtitles** (KAN-42) — karaoke timings do not survive translation.
- **Music** (KAN-29) — burned-in music puts the licensing chain through us, which a Rights Attestation does not cover. Dubbing and voice clone with it.
- **Multi-segment Clips** (KAN-36) and **source range selection** (KAN-40).
- **Proxied imports** (KAN-43) — the MVP buys no proxy at all.
- **Payment rails, pricing tiers, promotion, go-to-market** — iteration 2 (KAN-6).
- **DE and ES markets.**

## 12. Accepted limitations

Real weaknesses, taken knowingly.

1. **Interviews are in scope but speaker turns are not guarded.** KAN-18 put multi-speaker sources in scope and called speaker labels a hard ASR requirement; KAN-38 then chose an ASR that returns no diarization, and ADR 0003 struck the speaker-turn guard. Only Deepgram restores it, at 3.7× unit cost and at the price of pause snap. Pause snap catches much of it in practice. KAN-23 struck the mitigation this entry used to claim: the rubric scores a broken speaker turn as A=1 while boundary failures count only A=0, so it never entered the bar even when there was one — and the eval set holds no two-speaker source for it to fire on. **Nothing measures this.**
2. **The eval set under-covers the product.** Five founder-chosen videos, all single-speaker; no two-speaker interview, travel, in-car or archival case (KAN-45, build phase).
3. **The WER gate is not honestly cleared.** KAN-38's numbers come from a machine consensus reference, not a human one (KAN-47).
4. **Reframe is face-only** (KAN-44).
5. **Hooks are parity, not a wedge**, and overlay-text quality is unmeasured — the rubric scores the clip's hook, not generated title text.
6. **The name is not trademark-cleared.** No register was actually queried (KAN-49). Vidrezo stays reversible while the product is invite-only.
7. **Import failure rate is unknown** and unproxied — measured, with a ceiling, only once testers import (§13). KAN-23 found the probe that would have measured the underlying reachability was never run.
8. **§1's Russian-quality claim is unbacked.** The side-by-side the market memo specified — a SpeechKit-backed pipeline against the chosen Whisper deployment on identical RU audio — has not been run, and §8 pins the model family the alleged gap belongs to (RU 6.3 against EN 1.3 consensus-WER). Deferred to KAN-6 by KAN-23; §1 keeps the claim through the tester phase without it.
9. **Nothing in the pack is a binding quality bar** (§8, §13). Adopted knowingly.

## 13. Tester-phase instrumentation

Decided in KAN-78. **There is no product-level go/no-go bar, and no stop branch.** The end-of-phase decision is to build on toward revenue (KAN-6); the founder took that call knowingly, the cost at risk being their own time. The map's destination clause "yields a go/no-go" is void in that clause — carried to the red-team as a finding, not a blocker.

**There is no binding entry gate either.** KAN-23 found §8's full-set rubric run could neither pass nor fail honestly, and the founder made it a calibration run: it records where the engine stands and routes work, and it does not block the tester invite. **The pack therefore carries no binding quality bar of any kind.** That is a deliberate position rather than an oversight — what follows is measurement, thresholds route work instead of delivering verdicts, and the tester phase is steered by founder judgement plus the two trip-wires below.

**Why no thresholds on the cohort-dependent signals.** Cohort size is deferred to KAN-81, and at a solo-founder cohort a rate cannot be a bar: the Wilson 95% CI on an observed 60% runs 31–83% at n=10, 39–78% at n=20 and 42–75% at n=30. A percentage bar set at n=15 cannot tell 40% from 80%. KAN-81 sets these as **counts against a fixed invited denominator**, once the denominator exists.

| Signal | Instrumented | Threshold |
|---|---|---|
| Activation — invited → first rendered Clip | yes | KAN-81 |
| Repeat use — testers bringing a second Source Video | yes | KAN-81 |
| Keep rate — Candidates kept vs skipped | yes | KAN-81 |
| Segmentation Re-runs per Analysis | yes | KAN-81 |
| Per-Clip tester feedback (§3.5) | yes | none — feeds the §4 slot review |
| Blind "would post" (rubric F), founder-judged on a sample of tester output | yes | none — F only, not the full A–G rubric |
| Import failure rate, per platform and per client | yes | **>25% on any one platform over ≥20 imports → fires KAN-43** |
| Measured cost per source hour vs the modelled $0.107 | yes | **>$0.17 → re-opens ADR 0002's task model and KAN-48**. KAN-23 found this wire broken four ways — undefined against fixed cost, and tripped by both a legitimate 30-Clip choice ($0.191) and the sanctioned Groq escape hatch ($0.191), neither of which is an ADR 0002 problem; the high band is now $0.156. Repair is KAN-83 |

The two trip-wires are exactly the two signals that need **no testers** — both are measurable from founder usage during the build. 25% because below it the upload fallback absorbs the failure as an annoyance rather than a broken promise; $0.17 because that is 2× the model and also the Groq-fallback figure, the point where the model stops being useful for pricing rather than merely imprecise.

**Founder judging is F only.** Criteria A–E are engine criteria covered by the entry calibration run; F is the one signal that survives to production and the one [ADR 0004](../adr/0004-first-rotating-slot-feature-hooks.md) promised to review the rotating slot against.

## 14. Open questions

| Question | Where it goes |
|---|---|
| Output resolution cropping 16:9 → 9:16 — a 1080p source yields a ~608 px wide crop, so the pipeline needs an upscale step or an explicit quality floor. Interacts with the 1080p import cap | Build phase, KAN-80 |
| What import failure rate the MVP actually carries | Measured, not assumed; the ceiling is set — §13 |
| Whether serving users physically in Russia is ever taken on | Scoped to first revenue |
| Paid-tier Retention Policy | Iteration 2 pricing spike |
