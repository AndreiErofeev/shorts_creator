# Vidrezo — red-team log

**Ticket:** KAN-23 · **Date:** 2026-09-16 · **Status:** the fifth and last MVP Design Pack artifact.

**Method.** Three independent passes read disjoint slices cold — product/commerce, engine/infra/cost, market/plan — with no knowledge of why any decision was made, plus one pass holding all artifacts at once for cross-artifact contradictions. Sixty-plus raw challenges, deduped to **45**. Four independent readers hit F1; three hit F3 and F6; two hit nine others. Convergence is noted per finding because it is evidence.

**Read:** `CONTEXT.md`, `prd.md`, ADR 0001–0004, `unit-costs.md`+`.py`, `eval/rubric.md`, `eval/set.md`, `eval/runs/2026-09-12-prototype-v1-v2.md`, `research/{market-sizing,competitor-teardown,asr-provider-bakeoff,asr-llm-options,worker-video-components,infra-cost-comparison}.md`, plus the legal and import notes, `decision-log.md`.

**Reconciled mid-pass.** KAN-46 resolved while this pass was running, editing `prd.md` §10, ADR 0003, `unit-costs.md` and `asr-provider-bakeoff.md`. Findings were re-checked against the new text: **F42** is re-scoped (the vendor-terms risk is retired; a contradiction it introduced inside §10 replaces it), **F44** drops to one ticket, and **F6c** is strengthened — KAN-46 reached the same trip-wire collision independently and recorded it without repairing it. Every other finding was verified against the post-KAN-46 files.

**On the go/no-go.** The map's destination clause "yields a go/no-go" is void: KAN-78 decided there is no product-level bar and no stop branch. This pass carries that as **F7**, a finding, not a blocker — the premise licensing it does not survive contact with the pack's own numbers.

**Disposition codes:** `ANSWERED` the pack answers it, or it is answered here · `FIX` a named edit to a named artifact · `TICKET` routed to an epic · `FOUNDER` needs a call that is not mine to make.

---

## Verdict

The pack is unusually self-aware — §12 lists seven real weaknesses and `unit-costs.md` flags its own estimate stack — and that honesty is what makes the residue findable. The residue is of three kinds.

1. **Nothing in the pack can fail.** KAN-78 removed the go/no-go and rested everything on one survivor, §8's entry gate. That gate has never been cleared by any run (best mean A **1.33** vs a **1.8** bar; the *shipping* config scored RU **A 0.50, 4 boundary failures, P@5 0.00**), is run at a length window the product does not ship, scores Candidates rather than rendered Clips, and is licensed to rewrite its own thresholds immediately after the run it gates. Four readers found this independently. **This is the pack's structural break.**
2. **An unbudgeted pipeline stage sits under the core screen.** The review screen plays Candidates before rendering. Nothing anywhere builds, costs or mentions the thing that makes that possible.
3. **The sentence that licensed removing the bars does not survive its own footnotes.** §13 rests no-stop-branch on "the cost at risk being their own time", while the same decision's spin-out hands KAN-81 a launch-gating block of recurring cash obligations.

Everything else is ordinary hardening — real, mostly cheap, and better found now than in week six.

## Founder decisions, round 1 (2026-09-16)

The four blocking findings were put to the founder. All four are **decided and accepted knowingly**; three of the four keep the pack as it is.

| # | Decision | Effect |
|---|---|---|
| **F1, F2** | **The entry gate becomes a soft gate.** §8's gate clause is deleted, not amended. §13 states there is no product-level go/no-go bar **and no binding entry gate**: the full-set rubric run is a calibration exercise whose result routes work: it does not block the tester invite. | The pack now has **no binding quality bar of any kind**. F2's residue is absorbed rather than fixed — captions, crop and hook text remain unmeasured, and the rubric is no longer claimed to measure them. Everything downstream is judgement. |
| **F5** | **Ticketed, not designed.** The preview mechanism becomes a `prd.md` §14 open question routed to the build phase (KAN-50), beside auth and the 608 px crop. | The largest schedule unknown enters a date-constrained build unpriced. Recorded here as accepted, not resolved: the estimate on the table was +20–25% per source hour for a 480p proxy, +68% for a full re-encode. |
| **F17, F39** | **Granted-tier retention becomes 7 days / 7 days** — Source Video raised from 1 day to match the Clip. ~+4% per source hour. | The re-render cliff **cannot exist by construction**: a source outlives every Clip made from it, so free re-render and every "adjust" control work for a Clip's whole life. F39's other half stands — §13's tester signals still evaporate at day 7; KAN-81 may raise Clip retention once cohort size is known. |
| **F7** | **§13 stands as written.** The premise ("the cost at risk being their own time") is kept unchanged. | Accepted knowingly. KAN-81's legal block still lands before the first outside invite, and its recurring cost is discovered when it is paid rather than priced as a decision input. |

**What this means for the pack as a whole.** Three of the four decisions preserve the current text, so the structural break in the Verdict above is not repaired — it is *adopted*. The pack closes with no bar that can fail, and the tester phase is steered entirely by founder judgement plus the two §13 trip-wires (themselves broken four ways in F6, which is a FIX and not yet applied). That is a coherent position for a solo founder who has already chosen no stop branch. It should be read as the pack's actual quality posture, not as an oversight.

## Founder decisions, round 2 (2026-09-16)

Four strategy findings put to the founder. Two change the build, two defer.

| # | Decision | Effect |
|---|---|---|
| **F22** | **Auth is magic link, worker-sent, decided now.** It is the only mechanism that fits ADR 0002's no-outbound-API rule without amending it: the API writes a token row, SQS launches a Fargate task, the task sends the mail. | KAN-79 closes as decided rather than entering the build open. Accepted cost: a login email takes ~30–90 s to arrive (image pull plus task start), mitigable later with a warm pool. OAuth is ruled out for the MVP — its code exchange and JWKS fetch are synchronous and cannot run behind a queue. |
| **F15** | **Cap both free-work paths**, as config values per the standing UI rule: a per-Candidate re-render ceiling, and the retry CTA suppressed after a second consecutive zero-Candidate Analysis. | Closes the only loop in the pack that cannot converge, and puts a bound on the 46% of unit cost that was "unbounded by rule". Two config keys and one UI branch. The zero-Candidate message replaces the CTA: the Credits are refunded, and the user is told the source has no speech to cut. |
| **F29** | **Ticket the RU side-by-side to KAN-6; §1 is unchanged.** | The defensibility sentence keeps "Russian cut quality" through the whole tester phase without the test that would establish it. Recorded as knowingly unbacked, not as proven — the finding stands and is deferred, not answered. |
| **F35** | **Keep the no-filter scope; §2 gains one sentence naming what refusing the filter bought.** | **Action owed by the founder** — the sentence is not yet written. If it can be written the finding closes; if it cannot, KAN-18 was a refusal of the question rather than an answer, and reopening is still free because nothing is built. |

### Routed without a decision round

Four findings ask, in different words, whether the business is real. The founder has already answered that structurally by keeping no stop branch (F7), so re-asking would re-litigate a closed decision. They are routed with their substance intact rather than resolved:

- **F30** (the built-but-unclaimed differentiator — priced-before-charge, refund-on-failure) → **KAN-6**, with positioning. The teardown says no reviewed competitor does either; the pack does both and says so nowhere.
- **F31** (the "$1M floor" is not a floor; A7 is flagged illustrative and swings SOM 3×) → **KAN-6**, pricing spike. The downside roll-up remains uncomputed.
- **F32** (the RU wedge needs trust the naming decision surrendered; no named first testers) → **KAN-81**, recruiting.
- **F33** (no checked payment rail for ~48% of modelled SOM) → **KAN-6**, where payment rails already live. Flagged as the plan's only defined terminus having had zero diligence.

**F40** and **F41** are not covered in this document.

---

## A. The gate (blocking)

### F1 — The only remaining bar rewrites its own threshold
`prd.md` §8, §13 · ADR 0003 · `rubric.md` · **4/4 readers**
**What if the one hard gate is both unpassable and unfailable?** §13: "The only hard gate anywhere is the **entry** gate, unchanged." §8, same document: "The rubric's thresholds recalibrate exactly once, immediately after that run." A threshold rewritten right after the run it gates is not a gate, and no direction constraint is stated — it may loosen. Three compounding facts: (a) **no run has ever cleared it** — the run record's best cell is mean A 1.33 against 1.8, and the shipping engine (DeepSeek V4 Flash, critic off) is the worst RU cell at A 0.50 / 4 failures / P@5 0.00 / F 1.7; (b) "Boundary failures = 0 on **every** video" across 5 videos × top 10 = **50 judged Candidates** — an engine with a true 3% per-clip failure rate passes only 21.8% of runs (0.97⁵⁰), at 1% only 60.5%; (c) the judge is the founder, single, unblinded to the recalibration decision.
The gap from 0.50 to 1.8 is meant to be closed by the guard chain, which is unbenchmarked and unmentioned as the closing mechanism anywhere in §8 or ADR 0003.
→ **DECIDED** (round 1): soft gate. §8's gate clause is deleted and §13 states there is no binding entry gate. The finding stands as written; it is accepted, not repaired.

### F2 — No criterion anywhere scores a rendered Clip
`rubric.md` A–J · `prd.md` §3.3, §3.4, §4, §8 · **2 readers**
**How will we know the thing we ship is any good, when the gate never looks at it?** A–G are "Per-Candidate criteria" over segmenter output; the protocol has the judge see "Candidates in random order". Burned-in captions, the 9:16 crop and the hook layer — everything a tester actually watches — have **no dimension anywhere**. The entry gate can be cleared without one rendered vertical Clip being viewed. §12.5 admits overlay text is unmeasured; captions and reframe are not admitted as unmeasured at all, so the pack believes it measures them.
→ **DECIDED** (round 1, with F1): no rendered-Clip criteria are added. The rubric is no longer claimed to gate anything, so the mismatch stops being a false claim — but captions, crop and hook text ship unmeasured by anything.

### F3 — The gate runs a length window the product does not ship
`rubric.md` Protocol 1 · `set.md` · `prd.md` §3.2 · ADR 0003 · **3 readers**
**How is the gate executable at all?** The rubric runs "the window in `set.md` (default 30–60 s)" for four of five videos; the shipped default is **standard 30–180 s**. The pack's strongest measured finding is that this exact parameter is the quality: "v1 at 30–60 s gave 3/8 boundary failures, v2 at 30–180 s gave 0/6." So run as written, the gate tests the configuration already measured to fail; run at the shipping default, criterion E ("inside window", pass/fail) fails every 60–180 s Candidate.
→ **FIX** `set.md` window column and rubric criterion E to the shipping presets, before the gate run. Not a judgement call — the current state is inconsistent under either reading.

### F4 — The speaker-turn mitigation cannot fire
`prd.md` §12.1 · `rubric.md` · `set.md` · **2 readers**
Attacking the acceptance, not restating it. §12.1's stated mitigation is "criterion A scores a broken speaker turn as a failure, so **the tester gate will measure this**." Two independent reasons it does not: rubric A scores a broken speaker turn as **A=1**, while "Boundary failures = count of **A=0**" — so it never enters the hard gate, it only moves a mean; and `set.md`'s own gap line reads "no clean two-speaker interview or podcast yet", against its own target of "≥1 two-speaker", so the criterion has nothing to fire on. `ru-debate` is still annotated "stress-tests **diarization**" — a capability ADR 0003 removed.
→ **FIX** the §12.1 sentence (it claims a measurement that cannot happen) **+ TICKET** KAN-45 (add slot 6) promoted to pre-gate, not build-phase.

---

## B. Unbudgeted work (blocking)

### F5 — The review screen has no playable video
`prd.md` §3.3, §6.4 · absent from ADR 0002, ADR 0003, `unit-costs.md` incl. §10 "Not modelled"
**What plays when a Candidate "plays in place"?** §6.4 promises Candidates "**play in place** before rendering" and "caption-style preview is a separate toggle"; §3.3 promises style "previewable before rendering". The only video that exists at that moment is the raw upload (up to 5 GB) or a yt-dlp VP9/Opus WebM — neither reliably browser-playable nor seekable to a Candidate range. There is no preview-proxy, remux or HLS step in either ADR, no line in the cost model, and it is not even in the "Not modelled" list. Built as a re-encode at the pack's own 60 CPU-s/min figure: **+$0.0593/source hour (+68%)**; a 720p proxy, **+$0.0198 (+23%)** — larger than every line but Renders and ASR.
This is the single most likely thing to blow 8–10 weeks: a whole pipeline stage nobody has counted, under the screen the PRD calls "the core screen".
→ **DECIDED** (round 1): ticketed, not designed. Becomes a `prd.md` §14 open question routed to KAN-50. Options priced for the person who picks: fMP4 remux (near-free, fails on VP9/Opus) · 480p proxy in the Analysis task (+20–25%/source hour) · render-first-then-review (no new stage, changes the KAN-15 flow).

### F6 — The $0.17 trip-wire is broken four ways
`prd.md` §13 · `unit-costs.md` §5, §6, §7 · **3 readers**
Decided in KAN-78; all four breaks are arithmetic against the pack's own tables.
(a) **Undefined against fixed cost.** §13 says it "needs no testers — measurable from founder usage during the build", but `unit-costs.md` §6 gives all-in cost **$3.92/source hour at 10 hours/month**, $0.472 at 100. Against the all-in line the wire trips permanently at every tester volume. It only means anything against the *variable* $0.087, and §13 never says "variable".
(b) **A legitimate user choice trips it.** §3.2 offers 30 and 50 Candidates; `unit-costs.md` §5 prices 30 Clips at **$0.1792** (was $0.1709 before the F17 retention rebase), in a document that says "Clip count is a **quality** lever, not a cost lever."
(c) **The sanctioned escape hatch trips it.** Groq is **$0.1790** (was $0.1706) — past the wire either way. §13 set the wire *at* the escape hatch, not above it. KAN-46's resolution (2026-09-16) reached the same collision independently and recorded it rather than fixing it: "$0.1706 is already past KAN-78's >$0.17 trip-wire, so switching to Groq re-opens ADR 0002 and KAN-48 on arrival." It is now a *documented* inconsistency, which settles that it is real and leaves it unrepaired.
(d) **It routes to the wrong ADR.** ">$0.17 → re-opens ADR 0002's task model and KAN-48" — but (b) and (c) both originate in ADR **0003** (Clip count, ASR vendor). A vendor switch would be investigated as a Fargate problem.
→ **FIX** `prd.md` §13 — routed to KAN-83, **not yet applied**: define the metric as **marginal** cost per source hour normalised to Clips rendered; re-set the threshold above the sanctioned fallbacks; split into two wires naming ADR 0002 and ADR 0003 respectively; exclude "vendor changed" as a cause. The reference number and the collision are now recorded in §13; the wire itself still fires wrongly.

### F7 — §13's licensing premise is false on the pack's own accounting
`prd.md` §13 · KAN-78 → KAN-81 · the legal notes §3.6
The entire justification for no stop branch is one clause: "the founder took that call knowingly, **the cost at risk being their own time**." But KAN-78 handed KAN-81 a block that "must land before the first outside invite is sent": DMCA designated agent, DSA notice-and-action and contact points, privacy policy, Art. 30 records, GDPR Art. 27 and DSA Art. 13 representatives, vendor DPAs. The memo calls two of those "a real recurring cost line to get a quote on before picking a jurisdiction." That is recurring cash, so the sentence authorising never stopping is a rationalisation, not an accounting.
→ **DECIDED** (round 1): §13 stands as written, premise unchanged. Accepted knowingly — KAN-81's legal block still gates the first outside invite and its recurring cost surfaces when paid.

---

## C. Engine and data correctness (build-blocking)

### F8 — Chunking starts 8 minutes above the vendor's hard cap
ADR 0003 consequences · `asr-provider-bakeoff.md` §5 · `unit-costs.md` §2
DeepInfra takes **25 MB** via the OpenAI shape. At the pack's own encode (16 kHz mono 64 kbps mp3, 28.8 MB/source hour) 25 MB is **52.1 minutes**. Chunking starts at **60 minutes**. Every source between ~52 and 60 minutes — modal podcast and interview length, the stated RU wedge — hits a 413 with no chunking path. The bake-off declared the cap "Moot in practice: ADR-0003 already splits >60 min into 30-min chunks", closing the hole with the very threshold that opens it. ADR 0003's "well under a 3-hour file" is true of the 30-min *chunks* (14.4 MB), not of the pre-chunk case it defends.
→ **FIX** ADR 0003: derive the chunk threshold from `vendor_byte_cap ÷ encode_bitrate` with margin, not a round 60; assert it in a test. **TICKET** KAN-50.

### F9 — Chunk overlap is shorter than the longest Clip
ADR 0003 consequences · `prd.md` §3.2
30-minute chunks with **60 s overlap**, against a window configurable to **300 s** and defaulting to 180 s. A 3-hour source is 7 chunks, 6 seams. Any Candidate longer than the overlap that straddles a seam is truncated in *both* chunks; overlap dedupe then keeps a truncated copy, because the guard cannot recover what neither chunk contains. At the 180 s default maximum, 6 seams × 360 s of at-risk window is **20% of a 3-hour source** — the length the PRD advertises.
→ **FIX** ADR 0003: overlap ≥ window maximum. **TICKET** KAN-50 (KAN-39 "doing it properly" stays iteration 2).

### F10 — The Analysis wall-clock budget is smaller than the measured LLM wait
`unit-costs.md` §2 · ADR 0003 · run record
ADR 0003 records DeepSeek "silently spent 45k thinking tokens and **169 s** on one prototype run" — on a 17-minute video. Two calls × 169 s = 338 s against a **mid Analysis budget of 330 s**, i.e. 102% of the whole budget before download, audio extraction, ASR, guards or a DB write. A 3-hour source is 7 chunks × 169 s = 19.7 min of pure LLM wait against the model's 16.5 min for everything. Separately, **DeepInfra's own latency was never measured**: the bake-off's "217–228× realtime… keeps ASR off the critical path" was measured for **Groq**, the vendor not chosen.
→ **TICKET** KAN-50, before the cost model is trusted: one timed end-to-end Analysis on `ru-story` (34 min) and one >60 min source; record DeepInfra's realtime factor. Fargate bills this wall clock.

### F11 — Word-timestamp *accuracy* has never been measured, for any vendor
`asr-provider-bakeoff.md` §4, §5
§4 measures "Zero-len" (degenerate durations) and "Gaps" (silences >0.3 s) — both structural, neither accuracy. Yandex SpeechKit was disqualified on exactly the metric nobody measured: "1–2 s timestamp error (vendor-stated)". Whisper's word timings come from cross-attention alignment, not forced alignment. Word snap (0.15 s pad), pause snap and `\k` karaoke burn-in all key off those timings — and burn-in makes a 200–300 ms error visible frame by frame, in a way a clip boundary never does. KAN-47 is a WER ear-check; it does not touch timing.
→ **TICKET** KAN-47 widened: burn captions on one RU and one EN 60 s window from the existing bake-off audio and look at the sync. Half a day, before the caption styles get built.

### F12 — `typical_clip_seconds` is undefined, and the default may not be offerable
`prd.md` §3.2 · `rubric.md` Protocol 1
The offer rule is "N ≤ source_seconds ÷ typical_clip_seconds", and `typical_clip_seconds` is defined nowhere in the PRD, ADR 0003 or CONTEXT.md. At the standard 30–180 s preset a mid-window reading (105 s) gives a 17-minute source — `en-review`, in the eval set — a ceiling of **9**, so the shipped default of **10 is not offerable**, while the rubric requires "the top 10 Candidates per video" and Precision@5 needs five.
→ **FIX** `prd.md` §3.2 / ADR 0003: define it as a per-preset config value; check the offer table against the set's shortest video before the gate run.

### F13 — The no-face fallback is undefined, and §3.4 contradicts §12.4
`prd.md` §3.4, §12.4, §2, §14 · `worker-video-components.md`
§2 designs out no format ("travel, in-car, archival, screencast, gameplay"); §3.4 specifies only "face tracking and a manual override" with **no stated behaviour when detection returns nothing** — for five of the eight named formats that is the normal case, not the edge. §3.4 calls subject-aware reframe "a build-phase item, KAN-44"; §12.4 lists it as an accepted MVP limitation. Those are opposite answers to "does it ship?". The research's own fallback — "a plain center crop as the hard fallback when no face is found" — produces a 9:16 centre strip of a screen share on `en-webinar`, 1 of the 5 eval videos. The remaining affordance, manual crop per Clip, is hand-editing: the thing §1 says users come here to avoid.
→ **FIX** `prd.md`: state the no-face fallback explicitly and reconcile §3.4 with §12.4 (KAN-44 in the build, or out of the MVP — not both).

---

## D. Money and state integrity (build-blocking)

### F14 — "Exactly one Refund" against at-least-once delivery and two failure writers
ADR 0001 · ADR 0002 consequences · `prd.md` §3.2 · **2 readers**
ADR 0002 chose "SQS Standard with a dead-letter queue" — at-least-once by design — and names two independent writers of failure: the DLQ path ("fails the Job attempt and triggers the single automatic Refund") and "a reaper [that] sweeps tasks whose Job row never reached a terminal state". ADR 0001 specifies idempotency for exactly one thing: "the admin 'refund job' button". Not the automatic Refund, not the Charge.
Worse, there is a structural problem underneath: the consumer is "a Lambda on the queue trigger" while the work runs in Fargate. Either the Lambda deletes the message on launch — and a worker crash never redrives, so the DLQ path is dead code and the automatic Refund never fires — or it does not, and SQS re-delivers after the visibility timeout and launches a **second Fargate task for the same Job**. The ADR's "SQS visibility timeout must exceed the longest Analysis" assumes the task holds the receipt handle; it does not. A `maxReceiveCount` of 3 on a poison source burns 3 × $0.0445 before the one Refund is written.
The two ADRs also disagree on what failure *is*: §3.2/ADR 0003 say an Analysis fails "**only** when it ends with zero usable Candidates", so a crashed Analysis never fails and never refunds — while ADR 0002 says the DLQ path refunds it.
→ **TICKET** KAN-50, high: name the message owner (task polls and extends visibility, or Step Functions replaces the queue), define the Job idempotency key, put a uniqueness constraint on (analysis_id, entry_type), and name one owner of the failure transition.

### F15 — The majority cost driver is free and uncapped
`prd.md` §5 · `unit-costs.md` §8, §9
`unit-costs.md` §8 states it outright: "Re-render of a kept Candidate | $0.0040 | **unbounded by rule**". Renders are **46%** of cost — so the metering unit (Credits per source minute) is attached to the minority driver while the majority driver is given away without limit. Compounding: §6.5's "inline refund-and-retry CTA" on a source that deterministically yields zero Candidates (a gameplay or travel video with no usable speech — formats §2 refuses to exclude) is a loop that is net zero to the user, costs us $0.0445 per round, and never converges because the failure is deterministic. Neither is in §12, so neither has been accepted — only omitted.
→ **DECIDED** (round 2): cap both. Per-Candidate re-render ceiling and retry-CTA suppression after a second consecutive zero-Candidate Analysis, both config. **FIX** `prd.md` §5 and §6.5.

### F16 — Insufficient balance has no defined behaviour and no exit
`prd.md` §5, §6.2, §11 · ADR 0001
The ledger is "never negative", but the only refusal written is for an **Adjustment**: "an Adjustment that would go below zero is refused, not clamped." A **Charge** that would go below zero is undefined in both §5 and ADR 0001. There is no recovery path: payment rails are a non-goal, source range selection is a non-goal (KAN-40), and **no default Credit Grant amount is fixed anywhere in the pack** — so nothing guarantees a granted tester can analyse even one 3-hour source. Meanwhile the retention clock is already running while the user emails the founder for a Grant.
→ **FIX** `prd.md` §5: block confirmation with a request-credits path; pin a default grant covering at least one 3-hour source. **See F18** for the clock.

### F17 — Retention kills re-render, and everything else editable, on day 1
`prd.md` §5, §6.4 · `unit-costs.md` §7 · **2 readers**
`unit-costs.md` §7 already caught half: "a Source Video that expires in 1 day means a Clip cannot be re-rendered after day 1, which the free-re-render rule implicitly promises." The PRD carried the number forward without the finding. It is larger than re-render: every "adjust" control (boundary nudge, Caption Style, crop, hook text) needs the source bytes, and so does every kept-but-unrendered Candidate. For days 2–7 the user holds Clips they can see and download and can no longer change in any way.
§5 also self-refutes: it says retention is cheap — "the most generous policy modelled adds $0.046 per source hour — so set it by user value and legal exposure, not cost" — and then picks the value that destroys the most user value, for **$0.0138/hour** of saving.
→ **DECIDED** (round 1): granted-tier retention becomes **7 days / 7 days**, Source Video raised to match the Clip. ~+4%/source hour. The cliff cannot exist by construction. **FIX** `prd.md` §5 + ADR 0002's retention line.

### F18 — The retention clock's trigger is ambiguous by a full day
`prd.md` §5 · `CONTEXT.md` · **2 readers**
§5: "Clocks start at **ready**". CONTEXT.md defines the policy over "an **analyzed** Source Video after it becomes ready", and its state list (receiving, received, ready, expired) puts `ready` *before* any Analysis. Two different rules: under CONTEXT's reading an uploaded-but-never-confirmed source is never reaped at all (and uploads carry **no per-account cap**, unlike imports' 10 GB/month); under §5's reading a user can be charged 180 Credits at 23:00 and find the source expired at 09:20 with zero Clips rendered and no Refund owed, since an Analysis fails only on zero Candidates.
→ **FIX** `prd.md` §5 + `CONTEXT.md`: pin one trigger and say whether confirmation restarts it. Recommend: clock starts at Analysis completion.

### F19 — Transcripts and Candidate quotes outlive every retention rule written
ADR 0001 consequences · ADR 0003 · `prd.md` §5, §10 · **2 readers**
Retention Policy covers "an analyzed Source Video" and "a Clip" — nothing else. ADR 0001 keeps transcripts indefinitely ("The transcript of a failed Analysis is kept so the retry skips paid transcription"); ADR 0003 persists "both verbatim quotes" on every Candidate. §5 promises deletion hard-deletes "media and personal data" while keeping Jobs; §10 promises a privacy policy with "concrete retention numbers" and "Retention enforced in code". A verbatim transcript of a person speaking is personal data. Nothing says which side of the line it sits on. Separately, ADR 0002 serves Clips via CloudFront signed URLs, so deleting the S3 object does not invalidate already-issued URLs or purge edge copies.
→ **FIX** `prd.md` §5 + ADR 0001: a retention number for transcripts and Candidate quote text, and a signed-URL invalidation rule on delete. A GDPR erasure request is currently answered wrongly.

### F20 — One leaked invite link has no ceiling
`prd.md` §5, §7, §3.1 · §14 (KAN-79)
"One redemption per account per link" caps nothing across links or across re-registrations, and "Account deletion... media and personal data are hard-deleted" removes the identity that would enforce it — delete, re-register, redeem again. The auth model is still open (KAN-79), Telegram is the named RU distribution channel, and the pack contains **no per-account rate limit, no admin suspend, no per-account upload cap** (imports are capped in GB/month; uploads only at 5 GB per Source Video) and **no AWS budget action** — only a "$150/month **idle**" ceiling, which an abuse event does not touch.
Separately and cheaply: one account may redeem several links, and no precedence rule says which Retention Policy or Feature Flag set wins. Grants clearly add; the rest is undefined.
→ **FIX** `prd.md` §5 (precedence rule) **+ TICKET** KAN-50: redemption identity key that survives deletion, per-account upload cap, AWS budget action.

### F21 — Segmentation Re-run is instrumented but is not a Job
`prd.md` §5, §6.3, §6.4, §13 · `CONTEXT.md`
CONTEXT.md: "The three kinds [of Job] are Import, Analysis and Render." A Segmentation Re-run is none — so it has no status, no attempt history, no row in §7's "Cost per Job", and no place in the stage bar, which §6.3 derives "from its latest Job". Yet §13 instruments "Segmentation Re-runs per Analysis" from a record that does not exist. And §5 says a re-run "replaces the proposed set" irreversibly, with the length selector sitting beside the re-run button in §6.4 — inviting exactly the exploration that destroys the previous proposals.
→ **FIX** `CONTEXT.md` + `prd.md`: make it a Job kind (or a fourth attempt type); define that a failed re-run does not consume the allowance; decide whether the previous proposed set is retained.

---

## E. Infrastructure (build-blocking)

### F22 — Auth needs a synchronous outbound call the architecture forbids
ADR 0002 consequences · `prd.md` §14 (KAN-79), §9 · **2 readers**
ADR 0002: "The API makes **no outbound internet calls**... Adding an internet dependency to the API means routing it through a worker or paying for another endpoint — not adding NAT." OAuth cannot comply: the authorization-code exchange and the JWKS fetch are synchronous back-channel calls inside the redirect the browser is already waiting on — they cannot go behind SQS → Fargate with a 30–90 s cold start. Magic link can be async, but costs a Fargate task per login email: a 1-minute-minimum task with a GB-scale image pull, i.e. **a login email that takes a minute to send**.
And every runtime secret (CloudFront signing key, vendor keys) needs Secrets Manager or KMS — each an interface endpoint at **$8.76/mo**, against a budget carrying exactly one. Two more takes idle from $38.31 to **$55.83 (+46%)**, three to **$64.59 (+69%)**, and the ADR forbids the NAT that would solve it.
→ **DECIDED** (round 2): **magic link, worker-sent**, decided now rather than in the build; OAuth ruled out for the MVP as incompatible with ADR 0002's no-outbound-API rule. KAN-79 closes as decided. The secrets-endpoint half stands: **FIX** `prd.md` §9 to carry it (see F23).

### F23 — "$38.31 idle" is an idle number quoted as the tester-phase number
`prd.md` §9 · `unit-costs.md` §6
§9's headline is "Fixed idle **$38.31/month**". `unit-costs.md` §6 adds what §9 omits: "App Runner leaves memory-only idle billing once real traffic arrives (**up to $66/month** at 1 vCPU/2 GB continuously active), and RDS will outgrow `t4g.micro`." With testers actually using the product the fixed line is plausibly ~$92/month before F22's endpoints land on top. Still under $150 — but the ceiling stops being comfortable, and §9 reads as though it is.
→ **FIX** `prd.md` §9: quote both the idle and the in-use fixed line.

### F24 — 50 concurrent tasks against a 112-connection database and an unchecked quota
ADR 0002 · `prd.md` §3.2 · **merged from 2 findings**
§3.2 offers a Candidate count of 50, and ADR 0002 runs "one on-demand Fargate task per Job". `db.t4g.micro` is 1 GiB; RDS Postgres defaults `max_connections` to `LEAST(DBInstanceClassMemory/9531392, 5000)` = **112**, less reserved superuser slots — shared with every App Runner instance's pool. Nothing in the pack caps per-Job task concurrency or mentions a pooler. Separately, 50 × 2 vCPU = **100 vCPU simultaneously** on an account that has never run a Fargate task: fresh accounts carry low Fargate On-Demand vCPU quotas and a `RunTask` rate limit, and a quota increase is a support ticket with days of turnaround. The failure mode is a partially-rendered Job with the Credit already charged. `unit-costs.md` §5's sweep to 30 Clips silently assumes unlimited concurrency.
Single-AZ compounds it: maintenance or host replacement is a hard outage with no failover, and a task that writes its Candidates at the end loses them.
→ **TICKET** KAN-50: read the live `Fargate On-Demand vCPU` and `Rate of RunTask` quotas in `eu-central-1`; set an explicit per-Job concurrency cap; worker pool size 1; decide RDS Proxy or PgBouncer before testers.

### F25 — Three sweepers, no scheduler, no home
ADR 0002 consequences
The ADR names two distinct reapers — "sweeps tasks whose Job row never reached a terminal state" and "deletes expired Source Videos and Clips" — plus a DLQ consumer that must write the automatic Refund. **None of the three has a named component or schedule**, in a stack with no always-on worker, no EventBridge rule, and an API that scales to memory-only idle. The stated backstop ("a bucket lifecycle rule at the longest policy") cannot hold when Retention Policy is per-account and configurable with paid tiers deferred: it must be hand-edited on every grant or it deletes a live user's Clips. ADR 0001's tombstone also hard-deletes the account row the reaper would read the policy from. And abandoned multipart uploads (a tester closing the tab at 4 of 5 GB) are invisible and billed until an `AbortIncompleteMultipartUpload` rule exists — mentioned nowhere.
→ **TICKET** KAN-50: one ticket naming the scheduler (EventBridge → Lambda), the three sweeps it owns, and the S3 lifecycle rules including MPU abort.

### F26 — The import probe was never run, and the decision rests on it
the import probe · ADR 0002 consequences · the import notes §5
The probe design has **no results** yet. ADR 0002 and KAN-37 accepted "direct egress, no proxy" on 2026-09-13; the research still reads "`eu-central-1`... for all four platforms. **Total gap**". The probe's own option A is "CloudShell (no grant, no infra, **~3 min**)". If yt-dlp's googlevideo 403 generalises, the probe's own table says "the whole byte stream must traverse the proxy" → rotating residential at $1.40–3.50/GB = **+$2.38 to $5.95 per imported hour, 27× to 69× the entire MVP unit cost**. §12.7's mitigation — "falls back to upload" — means a tester re-uploads 5 GB by hand, which is a churn event, not an annoyance.
This is the cheapest open unknown in the whole pack and it is three minutes of work.
→ **TICKET** KAN-50, this week: run `probe.sh` in Frankfurt CloudShell, record the results.

### F27 — The render CPU figure double-counts one stage and omits another
`worker-video-components.md` · ADR 0003 · `unit-costs.md` §2
The 75 CPU-s/min figure is 10 (scene detection) + 5–6 (face) + 60 (burn-in). ADR 0003 **already moved scene detection out**: "≈13 CPU-seconds per **Analysis** instead of ≈10 CPU-seconds per source minute" — so 10 of the 75 belongs to Analysis, not Render, and the two documents were never reconciled. The face line is `2.94 ms/frame × 30 fps × 60 s = 5.3 CPU-s/min` — pure BlazeFace inference measured **on a Pixel 6**, excluding decode of 1,800 frames of 1080p and the Python/numpy frame handling that dominates such a pass (10–30 CPU-s/min). Corrected, the render band runs roughly **$0.0327–$0.0564** per 10 Clips against the model's $0.0402 — wider than the published band.
→ **TICKET** KAN-50, with F10 and F28: benchmark one 75 s Clip end to end on a real 2 vCPU Fargate task; replace both numbers.

### F28 — Two unmodelled per-task costs, both multiplied by eleven
`unit-costs.md` §1, §2, §3 · `unit-costs.py`
(a) **Image pull.** "Task startup 30/45/90 s" for a Python + ffmpeg + OpenCV + MediaPipe + PySceneDetect + yt-dlp + Cyrillic-font image, with "Fargate image cache: **none**" — realistically 2–3 GB. At 120 s the model moves to **$0.1138 (+31%)**; at 180 s to **$0.1355 (+56%)**, 80% of the way to the §13 wire from one estimated parameter. The same image competes with the 5 GB source for the 20 GiB ephemeral allowance.
(b) **Source refetch.** `CLIP_IO` allows 4.8–12 s per Clip, but one task per Render means all ten tasks fetch the Source Video independently: 1.7 GB/source hour at a realistic 150–400 Mbps is 34–91 s per task, **+$0.0113 to +$0.0299/source hour (13–35%)**. It is in neither §3 nor §10's "Not modelled" list. It also means §5's batching lever deletes nine source downloads *on top of* nine image pulls — worth more than the 15% credited, which changes the batching trade.
→ **TICKET** KAN-50: build the worker image and time three cold task starts in `eu-central-1`; add the fetch line to `unit-costs.py`; re-evaluate batching.

---

## F. Strategy and market (founder's call)

### F29 — The Russian moat is delivered by the model the gap belongs to
`prd.md` §1, §8 · `market-sizing.md` §10 · `asr-provider-bakeoff.md` §5
§1 rests defensibility on "Russian cut quality, the product around the engine, and distribution" while conceding "The claimed Cyrillic-ASR advantage of Western tools is **unproven**." §8 then pins DeepInfra `whisper-large-v3` — and `market-sizing.md` §10 says the gap, if real, is a property of exactly those models: "Whisper, Deepgram, AssemblyAI... are trained predominantly on English-heavy corpora industry-wide; Yandex SpeechKit exists as a Russian-native alternative API specifically because of this gap." KAN-38's own measurement is RU 6.3 / EN 1.3 consensus-WER — **our Russian error rate is ~5× our English one**, on the same model an incumbent would call.
*Correction to the raw finding:* Yandex **is** in the bake-off table, but with "—" for measured WER — disqualified on a *vendor-stated* 1–2 s timestamp error, never actually measured (see F11, where that metric is unmeasured for every vendor). `asr-llm-options.md` also records that no RU-isolated WER figure exists from any hosted vendor. So the moat rests on a test the market memo itself specified and called cheap: "a Yandex SpeechKit-backed pipeline vs Whisper/Deepgram-backed Western tools on identical RU source audio... flagged here as a gap in the research rather than a settled advantage."
→ **DEFERRED** (round 2): **KAN-84** on KAN-6 — RU side-by-side, SpeechKit vs the chosen Whisper deployment on identical source audio. §1 is unchanged meanwhile, so the claim stands unbacked through the tester phase. Knowingly deferred, not answered.

### F30 — The real differentiator is built, unclaimed and unmeasured
`prd.md` §1 vs §3.2, §5, §6.2 · `competitor-teardown.md` §3.5
The teardown names the open gaps across nearly every reviewed tool: "(a) processing reliability — jobs silently hang/fail after credits are already spent...; (b) credit-cost transparency — no tool shows a firm price before generation." Vidrezo already answers both: §6.2's cost-confirmation card, §5's "Exactly one per Analysis — automatic on failure", §3.2's honesty rule. §1 never claims it, §13 never measures it, no tester-facing copy says it. The one defensible claim in the pack is the one nobody wrote down — while two of §1's three named moats are disputed by F29 and F32.
→ **TICKET** KAN-6 (positioning). Recorded, not actioned: the one claim in the pack that no reviewed competitor can match is still made nowhere in §1, tester copy or §13.

### F31 — The "$1M floor" is not a floor
`prd.md` §1 · `market-sizing.md` A3, A5, A7, A8, §4
§1 reports "bottom-up 3-year SOM floor ~$1M ARR combined" as if it were one. The memo flags its own input: A7 is "**UNVERIFIED / illustrative — single biggest swing factor in this whole model**", and spells out the consequence: "If the true interview/talking-head share were, say, 5% instead of 15%, every number in this section (including SOM) drops by 3×." That segment is $326K of the $465K RU SOM. Every assumption that makes RU look better than EN is unsourced and points the same way: capture rate 1.0% vs 0.2% ("**Assumption, not sourced**") and RU ARPU ≈$404/yr *above* EN's $348/yr.
→ **TICKET** KAN-6 (pricing spike). The downside roll-up (A7=5%, A5=0.3%, RU ARPU=0.5× EN) remains uncomputed; §1 keeps "floor" for a number the memo calls illustrative.

### F32 — The wedge needs trust the naming decision surrendered
`prd.md` §1 · `decision-log.md` KAN-20 · `market-sizing.md` §9
§1 keeps the wedge: "RU podcasters and interview creators reached via Telegram are the most reachable first wedge." KAN-20 removes the trust surface: **Latin wordmark only, no Cyrillic form at MVP**, and `.ru` deferred. The two positions oppose each other and the pack never puts them on one page. Underneath sits an assumption written nowhere: that the founder already has standing in those communities. Nothing in the pack says who the founder is to a Rutube podcaster.
→ **TICKET** KAN-81 (recruiting). The named-first-five test travels with it: if that list cannot be written, the wedge is aspiration.

### F33 — Building toward a revenue you have not checked you can collect
`prd.md` §11, §13 · `market-sizing.md` §8 · the legal notes §3.9 · `competitor-teardown.md` §1.1
§13's only defined terminus is "build on toward revenue"; §11 defers payment rails to iteration 2. `market-sizing.md` §8 puts RU SOM at ~$465K of the ~$965K headline, at an ARPU anchored to MnogoReels — whose rail is "Payment via Russian cards (Mir/Visa/Mastercard)" — and the legal checklist wants a trade-compliance read "before marketing to or accepting payment from Russia-based users". The plan's destination is the one thing with zero diligence behind it, and the FX underneath is itself flagged ("forecasts range wildly, 74 to 95 RUB/$1").
→ **TICKET** KAN-6, where payment rails already live. Flagged: the plan's only defined terminus has had zero diligence, against ~48% of modelled SOM.

### F34 — Entity jurisdiction is decided nowhere and gates the launch block
`prd.md` §10, §14 · the legal notes §3.6, §3.9, checklist
§10 states obligations conditionally — "Art. 13 EU legal representative **if** the entity sits outside the EU" — and the memo makes jurisdiction the gating input: "Get all three data points... **before finalizing where to incorporate**", plus an OFAC/BIS read if US. §14's open-questions table has four rows; **entity location is not among them**, and no ticket on the map owns it. A decision determining which launch-gating obligations even apply is not on the map at all.
→ **FIX** `prd.md` §14 + **TICKET** KAN-81, sequenced before the legal block it silently controls.

### F35 — KAN-18 has four recorded costs and no recorded benefit
`decision-log.md` KAN-18 · `prd.md` §2
The log convicts itself: "the persona half was answered by **refusing the premise**", then "Refusing the filter **closed nothing** and opened two build items a talking-head-only answer would have avoided", then "the market memo's reachability ranking now informs nothing, and the eval set under-covers what the MVP claims to serve." Four costs — a dead diarization requirement, subject-aware reframe (KAN-44), a voided market memo, a broken eval set — and zero benefit written down. §2 then reprints the voided Telegram wedge in §1 as if the memo still stood.
→ **DECIDED** (round 2): scope kept; **§2 gains one sentence naming what refusing the filter bought — owed by the founder, not yet written.** If it cannot be written the finding reopens, and reopening stays free while nothing is built.

---

## G. Instrumentation and legal hygiene

### F36 — The stated cure for small-n is the disease relabelled
`prd.md` §13
§13 argues correctly that "at a solo-founder cohort a rate cannot be a bar: the Wilson 95% CI on an observed 60% runs 31–83% at n=10", then proposes "KAN-81 sets these as **counts against a fixed invited denominator**". A count against a fixed denominator **is** a rate — 6-of-15 carries the identical Wilson interval to 40%. The statistical argument is real and the proposed fix is a relabelling of the thing it just disqualified, which means activation, repeat use, keep rate and re-runs get collected and compared to nothing.
→ **FIX** `prd.md` §13 / **TICKET** KAN-81: either commit to a cohort size where a bar means something, or say plainly these four are descriptive telemetry with no decision attached — and stop calling them signals.

### F37 — The slot-review signals measure controls that do not exist
ADR 0004 · `prd.md` §4, §7 · `CONTEXT.md` · **2 readers**
ADR 0004 reviews the one differentiating feature against "**flag adoption** (share of flagged testers who leave it on after first use)" and whether flagged Clips "move the rubric's **blind** 'would post' score". CONTEXT.md defines a Feature Flag as "set on an account **by the admin**", and §7 puts the control in the admin panel — there is **no user-facing on/off**, so "leave it on" describes a control that does not exist. And a burned-in hook overlay in the upper third is visible to the judge, so the comparison **cannot be blind**. §13's own Wilson argument applies harder to a two-arm between-subjects mean at tester scale.
→ **FIX** ADR 0004: add a per-Render "use hook" toggle (making adoption observable), or replace both signals with ones the product records — e.g. share of Renders where the prefilled title was kept unedited.

### F38 — The admin panel cannot take anything down
`prd.md` §7, §10
§7 lists exactly "Users · Jobs · Invite Links · per-user Feature Flags · Cost per Job" — nothing that shows a Source Video or Clip, deletes one, or disables an account. §10 commits to a "DSA Art. 16 notice-and-action mechanism" and a DMCA policy with a registered agent "before any US user can upload", and §7 calls this panel "the founder's daily surface during the tester phase."
→ **FIX** `prd.md` §7: add per-object takedown and account suspend, or name the manual runbook that substitutes. Gates the same invite as KAN-81's legal block.

### F39 — Retention is eating the evidence the tester phase exists to gather
`prd.md` §5, §9, §13
§9 removes cost as the reason for tight retention ("set it by user value and legal exposure, not cost"), yet §13 instruments "Activation — invited → first rendered Clip", "Repeat use", and per-Clip feedback that "sits beside each Clip" — in a list whose contents evaporate at day 7. At n=10–30 every data point is scarce.
→ **PART-DECIDED** (round 1): the 7/7 change does not extend the Clip clock, so the §13 signals still evaporate at day 7. **TICKET** KAN-81: raise Clip retention to cover phase length once cohort size is set — a config change, no migration.

### F40 — Eval-set rights basis
Not covered in this document.

### F41 — URL-import mitigation wording
Not covered in this document.

### F42 — §10 requires a DPA from every vendor and records declining to seek one
`prd.md` §10 · ADR 0003 · KAN-46 (resolved 2026-09-16, mid-pass)
*Re-scoped during this pass.* KAN-46 landed while the red team was running and struck the training half of the risk: DeepInfra's ToS §7(b) carries contractual non-training **and** default Zero Data Retention, stronger on retention than Groq. That is a real improvement and the original finding is retired.
What it leaves is a contradiction inside one section. §10's **Privacy** paragraph still lists as an MVP must-have: "A DPA with **every** production ASR and LLM vendor." The paragraph directly above it now records the opposite: "no DPA or SCCs (US processing, no Art. 28(3) audit/breach/DSR terms)... The founder accepted this for an invite-only tester phase on 2026-09-16 and **declined to request a DPA**." Both sentences are in §10, one screen apart. The acceptance is defensible for an invite-only cohort; leaving the must-have list asserting the opposite is not, because KAN-81's legal block is read off that list and will either chase a DPA nobody wants or silently drop the line.
→ **FIX** `prd.md` §10: qualify the must-have to the paid phase and cross-reference the acceptance, so the two paragraphs stop contradicting each other. Note also ADR 0003's new build guardrail ("ASR must not use DeepInfra's Batch/bulk API") has no home in the PRD — it belongs in §8.

### F43 — Losing a flag silently changes a free re-render
ADR 0004 · `prd.md` §4
A user renders with `hooks` on, the admin removes the flag, the user spends a free re-render on the same Candidate and silently gets a different Clip — having been told flags "gate creation, never viewing" and that "a user who loses a flag keeps every Clip already made with it". True to the letter (the old Clip survives; the re-render is a new one), surprising in the product.
→ **FIX** `prd.md` §4: one sentence, or suppress re-render under a lost flag.

### F44 — The last accepted limitation loses its owner when the map closes
map KAN-5 · `prd.md` §12.3
All five Design Pack artifacts land with KAN-23. KAN-46 closed mid-pass, leaving **KAN-47** (the human WER ear-check) as the only other open ticket on the map — and it is §12.3, a limitation the PRD leans on: "The WER gate is not honestly cleared... KAN-38's numbers come from a machine consensus reference, not a human one." When KAN-5 closes it needs a home (KAN-50 or KAN-81) or it quietly becomes nobody's. This is how an accepted risk becomes a forgotten one.
→ **FIX** on resolution: re-parent KAN-47 before KAN-5 closes, widened per **F11** to cover timestamp accuracy as well as WER — the two are one listening session.

### F45 — The pack's own honesty is not carried into tester-facing copy
`prd.md` §3.1, §12 · `CONTEXT.md`
§3.1 says each platform "carries a 'may fail' notice" and §12 lists seven limitations the founder knows. Nothing states what a tester is told about face-only reframe on a faceless video (F13), re-render dying at day 1 (F17), or a 52–60 minute source failing (F8). The honesty rule in §3.2 covers Candidate counts only. Cheap to fix and the tester phase is where trust is either built or spent.
→ **FIX** `prd.md` §6: one line naming which limitations surface in-product.

---

## Applied to the pack, 2026-09-16 (KAN-82)

Both decision rounds are now **in the artifacts**, not only in this log. What changed:

| From | Landed in |
|---|---|
| **F1, F2** soft gate | `prd.md` §8 (the gate clause is now a *calibration run*, with the reasons named) and §13 ("there is no binding entry gate either... the pack therefore carries no binding quality bar of any kind"); ADR 0003's matching consequence; `eval/rubric.md`, retitled *Calibration targets per run (not pass/fail)* and carrying the n=50 arithmetic and the never-cleared record. New §12 entry 9. |
| **F17** retention 7d/7d | `prd.md` §5 with the invariant stated; ADR 0002's storage line; `unit-costs.py`'s default and every table in `unit-costs.md`. **The headline moved $0.0866 → $0.0950, +9.6%** — not the ~+4% estimated when the decision was taken. Source storage goes from 1.6% of the bill to 10.2%. |
| **F5** preview | New `prd.md` §14 row with all three priced options, routed to KAN-50. |
| **F22** magic link | `prd.md` §5, with OAuth's incompatibility stated; the §14 auth row removed, KAN-79 closed. |
| **F15** caps | `prd.md` §5 free-work table and §6.5's failure flow, both as config. |
| **F29** RU side-by-side | New §12 entry 8 recording §1's claim as unbacked; spike KAN-84 on KAN-6. |
| **F35** KAN-18's benefit | `prd.md` §2, *"What refusing the filter bought"* — reversibility in the cheap direction: an unconstrained invite pool at n=10–30, and a general engine that narrows by config while a narrow one would have needed rework. |

**Two knock-ons worth naming.** The retention rebase pushed thirty Clips to **$0.1792** and Groq to **$0.1790**, so both now sit *further* past §13's $0.17 trip-wire — F6 got worse, not better, and its repair is KAN-83. And §12.1's claim that "the tester gate will measure this" was struck while editing §8: with no gate it was flatly false, and F4 had already shown it could not fire. That entry now reads **"Nothing measures this."**

The other 21 `FIX` findings are untouched and remain KAN-83.

---

## Disposition summary

| Route | Findings |
|---|---|
| **DECIDED — round 1** (see table above) | F1, F2 (soft gate) · F5 (ticketed) · F7 (§13 unchanged) · F17, F39 (retention 7/7) |
| **DECIDED — round 2** (see table above) | F15 (cap both) · F22 (magic link) · F29 (deferred to KAN-6) · F35 (scope kept, sentence owed) |
| **ROUTED — no decision taken** | F30, F31, F33 → KAN-6 · F32 → KAN-81 |
| **FIX — `prd.md`** | F3, F4, F6, F12, F13, F16, F17, F18, F19, F20, F21, F23, F34, F36, F38, F41, F42, F43, F45 |
| **FIX — ADRs / CONTEXT / set.md** | F3 (`set.md`), F4, F8, F9 (ADR 0003), F17 (ADR 0002 retention line), F19 (ADR 0001), F21 (`CONTEXT.md`), F37 (ADR 0004) |
| **TICKET — KAN-50 (build)** | F8, F9, F10, F14, F20, F24, F25, F26, F27, F28 |
| **TICKET — KAN-81 (tester readiness)** | F34, F36, F39 (Clip retention at cohort size), F44 |
| **TICKET — pre-gate** | F4 (KAN-45 promoted), F11 (KAN-47 widened) |

**Cheapest high-value action in the pack:** F26 — run the import probe. Three minutes in CloudShell settles the largest unmeasured unknown, on which an accepted ADR already rests.

---

## Open questions added to the PRD

| Question | Where it goes |
|---|---|
| Entity jurisdiction — determines which §10 obligations apply at all (F34) | KAN-81, before the legal block |
| Preview mechanism for un-rendered Candidates (F5) | **Decided round 1:** §14 open question → KAN-50 |
