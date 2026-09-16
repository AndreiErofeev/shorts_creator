# Unit-cost model per source hour — KAN-21

Built 2026-09-14 on the decisions in ADR-0002 (AWS-native, `eu-central-1`, one on-demand Fargate task per Job) and ADR-0003 (DeepInfra `whisper-large-v3`, DeepSeek V4 Flash, guard chain). Prices are list, on-demand, `eu-central-1`. **Not a pricing decision** — pricing is an iteration-2 spike under KAN-6. This is COGS, for the go/no-go and for the admin cost-per-job view.

**Headline: $0.107 per source hour** (band **$0.086–$0.156**) at 10 Clips/hour with free tiers applied — **$0.0018 per Credit**, **$0.0107 per Clip** fully loaded, **$0.004** marginal. Fixed idle is $38.31/month, so below ~500 source-hours/month the fixed line, not the variable one, is the bill.

**Rebased twice on 2026-09-16.** KAN-23 moved granted-account retention from 1 day / 7 days to **7 days / 7 days** so a Source Video outlives every Clip made from it: **+$0.0083 (+9.6%)** over the old headline of $0.0866, all S3 source storage. KAN-87 then priced the preview mechanism the pack had promised and never costed — a **480p proxy per Source Video** (ADR-0005): **+$0.0119 (+12.6%)**, taking $0.0950 to **$0.1069**. Every table below is at the new default; `preview=False` reproduces the old $0.0950.

Two lines ADR-0002 did not model change the shape: **Fargate per-task startup** (billed from image pull, 1-minute minimum, no image cache between tasks) costs ~$0.0015 × 11 tasks ≈ **14% of the total**, and **worker→ASR egress** (~29 MB/hour out to the internet) is free only under the account-wide 100 GB/month tier. Render tasks (38%), not ASR (25%), are the biggest line, confirming ADR-0002's read that worker compute became the largest uncertain term.

## 1. Rates

| Item | Rate | Source |
|---|---|---|
| Fargate vCPU-hour / GB-hour (x86) | $0.04656 / $0.00511 | Bulk Price List API, 2026-09-12 (`infra-cost-comparison.md` §3.2) |
| Fargate billing rule | per second, **1-min minimum, from container image pull** | [AWS Fargate pricing](https://aws.amazon.com/fargate/pricing/), verified 2026-09-14 |
| Fargate image cache | **none** — every task pulls the whole image | [ECS docs, Fargate pull behavior](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-pull-behavior.html) |
| Fargate ephemeral storage | 20 GiB included (image counts against it), max 200 GiB | [ECS docs](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/fargate-task-storage.html) |
| Public IPv4, in use | $0.005/IP-hour | [AWS news blog, 2024-02-01](https://aws.amazon.com/blogs/aws/new-aws-public-ipv4-address-charge-public-ip-insights/), verified 2026-09-14 |
| **Task rate used below** (2 vCPU / 4 GB + 1 public IP) | **$0.001976/minute** | derived |
| S3 Standard | $0.0245/GB-mo; PUT $0.0054/1k; GET $0.00043/1k | Bulk API |
| CloudFront out | $0.085/GB after **1 TB/month free, permanent** | Bulk API + [AWS announcement](https://aws.amazon.com/blogs/aws/aws-free-tier-data-transfer-expansion-100-gb-from-regions-and-1-tb-from-amazon-cloudfront-per-month) |
| Data transfer out to internet (worker→ASR) | $0.09/GB after **100 GB/month free, account-wide** | Bulk API |
| ASR — DeepInfra `whisper-large-v3` | **$0.027/source hour** | measured, `asr-provider-bakeoff.md` (Groq $0.111, Deepgram $0.258) |
| LLM — segmentation, one pass | $0.005/source hour | ADR-0002; cheap-tier estimate, **not re-priced for DeepSeek V4 Flash** |
| Fixed / idle | **$38.31/mo** = RDS $16.61 + App Runner idle $11.94 + SQS endpoint $8.76 + ~$1 S3/CF/ECR | ADR-0002 |

## 2. Workload assumptions

| Assumption | Value | Confidence |
|---|---|---|
| Source Video size | 1.7 GB per source hour (1080p cap) | 5 GB / 3 h ceiling; import research's "10 GB ≈ 6.5 h" gives 1.54 — consistent |
| Clips per source hour | **10** (ADR-0003 default Candidate count), swept 0–30 | default, user-configurable |
| Clip length / size | 75 s, 30 MB (~3.2 Mbps at 1080×1920) | mid of the 30–180 s standard preset; size estimated |
| Audio sent to ASR | 16 kHz mono 64 kbps mp3 = 28.8 MB/source hour | KAN-38 harness format |
| Preview proxy size | 854×480 H.264/AAC ≈ 0.8 Mbps = **0.36 GB/source hour** | ADR-0005; size estimated |
| Preview proxy encode | net **3 / 5 / 12 min** added to the Analysis task | **estimated**, and net of overlap — see below |
| Preview proxy streamed | 0.073 GB/source hour (10 Candidates × 75 s at 480p) | assumes each Candidate is played once, start to end |
| Render CPU | 75 CPU-s per minute of output Clip | **estimated, largely unbenchmarked** (`worker-video-components.md`); only the face-detection term rests on a measurement, and on other hardware |
| Task startup (image pull + boot) | 30 s / 45 s / 90 s (low/mid/high) | **estimated** — a Python + ffmpeg + OpenCV + MediaPipe image is GB-scale and is pulled per task |
| Analysis wall clock | 3.5 / 5.5 / 11 min | **estimated**; includes time blocked on the ASR and LLM APIs, which Fargate bills |
| Render wall clock, per Clip | 1.4 / 2.0 / 3.2 min incl. its own task start | derived from the two rows above |
| Import wall clock | 1.5 / 2.5 / 4 min | **estimated**; direct egress, no proxy (KAN-37) |
| Retention | granted-credit default: Source Video **7 days**, Clips 7 days | KAN-14, rebased by KAN-23 |

**The preview-proxy minutes are net, not gross.** The Analysis task's 3.5 / 5.5 / 11 min is mostly spent *blocked* on the DeepInfra and OpenRouter APIs with both vCPUs idle, and Fargate bills that wall clock either way. Encoding the proxy in that window costs only the part that does not fit inside it: gross ~8 / 12 / 20 min becomes net **3 / 5 / 12**. The high band assumes the overlap largely fails — a single-threaded encode contending with the rest of the task — which is why the band spread widens more than the mid case moves.

**The estimate stack is the model's weak point.** Every wall-clock figure above is reasoned, not measured, and the whole compute line — 57% of the total, now including the proxy — rests on them. The first real end-to-end run must recheck them; ADR-0002 already carries that as a consequence.

## 3. Per source hour, line by line

Base case: 10 Clips, mid band, granted retention, one Fargate task per Render, both egress lines inside their free tiers.

| Line | Cost | Share | Note |
|---|---|---|---|
| Render tasks (10 × 2.0 min) | $0.0402 | 37.6% | of which ~$0.0148 is task startup |
| ASR | $0.0270 | 25.3% | DeepInfra, measured |
| Analysis task (5.5 min) | $0.0109 | 10.2% | mostly blocked on ASR/LLM APIs |
| Preview proxy (net 5 min) | $0.0099 | 9.2% | ADR-0005; net of the overlap above |
| S3 — Source Video, 7 days | $0.0097 | 9.1% | was $0.0014 at 1 day |
| LLM | $0.0050 | 4.7% | estimate |
| S3 — proxy, 7 days | $0.0021 | 1.9% | dies with its Source Video |
| S3 — Clips, 7 days | $0.0017 | 1.6% | |
| S3 requests | $0.0004 | 0.4% | |
| Egress to ASR (28.8 MB) | $0.0000 | — | $0.0026 once past 100 GB/mo |
| CloudFront, 10 Clip downloads | $0.0000 | — | $0.0249 once past 1 TB/mo |
| CloudFront, preview playback | $0.0000 | — | $0.0062 once past 1 TB/mo — **$0.0301 if the 1080p original were streamed instead** |
| **Total** | **$0.1069** | | **$0.1406** with every egress line paid |

| Band | Total | Driver |
|---|---|---|
| Low | $0.0857 | 30 s starts, encode parallelises across both vCPUs, proxy hides in the API wait |
| Mid | **$0.1069** | |
| High | $0.1559 | 90 s starts, encode effectively single-threaded, proxy overlap fails |

Per Credit (one source minute): **$0.00178**. ADR-0002's $0.06–$0.10 band sits under this one; the difference is startup, public-IPv4, the rebased source retention and the preview proxy, none of which it carried.

**Past the CloudFront free tier the proxy partly pays for itself.** Streaming 750 s of review at 480p costs $0.0062 per source hour against $0.0301 for the same review against the 1080p original — so at scale the mechanism recovers $0.024 of the $0.0119 it adds. Inside the free tier, which is the whole tester phase, it is a pure add.

## 4. Per Clip

| Measure | Own task | Batched into one Render task |
|---|---|---|
| Marginal cost, one more 75 s Clip (mid) | **$0.0042** | $0.0027 |
| — low / high band | $0.0029 / $0.0066 | $0.0019 / $0.0037 |
| Fully loaded (source hour ÷ 10) | **$0.0107** | $0.0094 |
| Add if past the CloudFront free tier | +$0.0025 | +$0.0025 |

A Clip is ~4% of a source hour's cost. Clip count is therefore a quality lever, not a cost lever, until ~30 Clips/hour.

## 5. Sensitivity — Clips per source hour

Mid band, free tiers applied. "Analysis only" (n=0) is what a source costs if the user keeps nothing.

| Clips/hour | One task per Render | All Renders in one task | Saving |
|---|---|---|---|
| 0 (Analysis only) | $0.0647 | — | — |
| 5 | $0.0858 | $0.0799 | $0.0059 (7%) |
| **10 (default)** | **$0.1069** | $0.0936 | $0.0133 (12%) |
| 15 | $0.1280 | $0.1072 | $0.0208 (16%) |
| 20 | $0.1490 | $0.1209 | $0.0281 (19%) |
| 30 | **$0.1912** | $0.1482 | $0.0430 (22%) |

"Analysis only" now carries the proxy: a user who keeps nothing still pays for a preview they used to decide that.

**Batching Renders is the single cheapest lever in the model** — it deletes N−1 image pulls and N−1 one-minute minimums. It costs the per-Clip failure isolation and the incremental "first Clip ready" UX that one-task-per-Render gives, so it is a real trade, not free. Not ADR-0002's decision to revisit here; recorded as a lever worth ~15–25%.

## 6. Sensitivity — monthly volume

Fixed $38.31 + variable, assuming half of sources arrive by URL import (adds ~$0.0025/hour of importer task) and 10 Clips/hour.

| Source-hours/month | Monthly | All-in per source hour | CloudFront egress |
|---|---|---|---|
| 10 | $39.40 | $3.94 | 4 GB |
| 100 | $49.25 | $0.493 | 37 GB |
| 500 | $92.99 | $0.186 | 183 GB |
| 1,000 | $147.67 | $0.148 | 366 GB |
| 2,500 | $311.72 | $0.125 | 915 GB |
| 5,000 | $657.58 | $0.132 | 1,830 GB |
| 10,000 | $1,372.89 | $0.137 | 3,660 GB |

**The CloudFront cliff moved in**, because preview playback now shares that line with Clip downloads: **~2,798** source-hours/month at 10 Clips/hour, against ~3,495 before; data-transfer-out is untouched at **~3,472**. Past them the all-in cost per hour turns back upward. The CloudFront cliff scales with Clips/hour — at 20 Clips/hour it falls to ~1,554 hours.

Fixed cost dominates below ~500 hours/month, which is the whole tester phase. The tester phase is a **fixed-cost problem, not a unit-cost one**: 100 source-hours/month costs $49, of which $38 is the idle stack.

Not modelled above: App Runner leaves memory-only idle billing once real traffic arrives (up to $66/month at 1 vCPU/2 GB continuously active), and RDS will outgrow `t4g.micro` somewhere past this range.

## 7. Sensitivity — ASR vendor and retention

| ASR (ADR-0003 order) | Per source hour | ASR share |
|---|---|---|
| **DeepInfra `whisper-large-v3`** | **$0.1069** | 25% |
| Groq `whisper-large-v3` (escape hatch; buys a real Art. 28 DPA chain) | $0.1909 | 58% |
| Deepgram Nova-3 (second fallback) | $0.3379 | 76% |

Falling back to Groq costs **1.8×** the unit cost; Deepgram 3.2×. KAN-46 resolved 2026-09-16 and **this line no longer hangs on it**: DeepInfra's ToS §7(b) gives contractual non-training plus default Zero Data Retention, so DeepInfra stands and **$0.1069** holds. Groq now buys only the GDPR processor chain (auto-binding DPA, EU SCCs, sub-processor notice), which is KAN-81's call, not a cost one. Note the collision if it is ever taken: **$0.1909 is past KAN-78's >$0.17 trip-wire**, so switching to Groq re-opens ADR 0002 and KAN-48 on arrival. KAN-23 found the wire is broken in three further ways and that thirty Clips ($0.1912) trips it too — and KAN-87's proxy pushed the high band to **$0.1559**, close enough that a bad estimate alone could trip it; repairing it is KAN-83.

| Retention (Source Video / Clips) | Storage | Total |
|---|---|---|
| 1 day / 7 days (the old granted default) | $0.0034 | $0.0968 |
| **7 days / 7 days** (granted accounts, KAN-23) | $0.0135 | **$0.1069** |
| 1 day / 30 days | $0.0089 | $0.1023 |
| 7 days / 30 days | $0.0190 | $0.1124 |
| 30 days / 30 days | $0.0576 | $0.1511 |

Storage now covers the proxy as well as the source and the Clips; the proxy shares the Source Video's clock, so retention scales all three together. Retention is still cheap: the most generous policy here adds $0.044/hour, under half the base cost. **Retention should be set by user value and legal exposure, not by this model.** The interaction this section used to flag — a Source Video expiring in 1 day means a Clip cannot be re-rendered after day 1, which the free-re-render rule implicitly promises — was taken up by KAN-23 and **fixed at the source**: the granted default now holds the Source Video as long as the Clip, so re-render and every "adjust" control work for a Clip's whole life.

## 8. Free-of-Credit work, and failures

Credits are charged once per Analysis (ADR-0001). Everything else rides on that one charge.

| Free work | Cost each | Worst case per charged hour |
|---|---|---|
| Segmentation Re-run (cached transcript, no ASR) | $0.0098 | **$0.0295** if all three allowed re-runs are used — 28% on top of the base. **Unchanged by ADR-0005:** a Re-run reuses the existing proxy, because the proxy covers the whole Source Video rather than a Candidate range |
| Re-render of a kept Candidate | $0.0040 | **now bounded per Candidate** (KAN-23, config); 10 re-renders ≈ +$0.040 |
| Import Job | $0.0049 | free and uncapped except by the per-account GB cap |

| Failure | Effect on the charged hour |
|---|---|
| Analysis failure (Refund written, $0.0647 already spent — the proxy is encoded before the Candidate count is known) | +3.2% at 5% failure, +6.7% at 10%, +15.1% at 20% |
| Import failure (never charged, task time wasted) | +$0.0005 to $0.0049 per imported hour at 10–50% failure |

**Import failure rate is the model's largest unmeasured quantity and it barely matters in dollars** — an unproxied import is ~$0.005, so even a 50% failure rate costs half a cent. It matters as a UX and conversion risk (KAN-41 would measure it), not as COGS. The bounded re-run allowance is the larger COGS exposure.

## 9. What breaks this model

| Event | Effect |
|---|---|
| **Stage-2 proxy turned on** (KAN-43) | Static/ISP ~$0.03/GB: **+$0.05**/imported hour (≈ doubles it). Webshare rotating residential $1.40–3.50/GB: **+$2.38 to $5.95**/imported hour — **27× to 69× the entire MVP unit cost**. The ~60× vendor spread means stage-2 modelling must not assume either end. |
| Render CPU budget wrong by 2× | ±$0.030/hour (±28%) — the single largest modelling risk |
| **Preview-proxy overlap does not materialise** | The net 5 min becomes the gross 12: **+$0.0139/hour (+13%)**. Cheapest thing to disprove — one timed Analysis with and without the proxy |
| Task startup 90 s not 45 s | +$0.016/hour at 10 Clips (+19%) |
| ASR vendor change | Up to +$0.231/hour (§7) |
| Volume past ~2,800 hours/month | CloudFront starts billing (preview playback pulled this in from ~3,500); +$0.031/hour at 10 Clips once data-transfer-out follows at ~3,472 |
| Sources longer than 60 min | Chunking (ADR-0003) doubles LLM calls per hour, not ASR bytes — second-order |

## 10. Not modelled

CloudWatch Logs ingest and retention (real, small, unpriced here); Lambda invocations (inside free tier); SQS (inside free tier, $0.40/M); ECR storage and the in-region pull (pull is free, ~$0.10/GB-month for the image); NAT Gateway (deliberately absent, ADR-0002); Fargate Spot (rejected in ADR-0002, would cut compute ~50%); Graviton (only the ARM vCPU rate, $0.03725, is sourced — no ARM memory rate, and the stack is unvalidated on ARM); Savings Plans; the eventual Postgres and App Runner upsizing; support plans; and any human cost. ADR-0002's unverified items carry through unchanged.

**Numbers that are measured:** AWS rates, the Fargate and public-IPv4 billing rules, ASR $/hour. **Everything about wall clock, Clip size and LLM price is an estimate**, and the arithmetic is only as good as those.

Model: `docs/design/unit-costs.py` — every table above reproduces with `python3 docs/design/unit-costs.py`.
