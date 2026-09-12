# Infra Cost Comparison: Processing Pipeline (KAN-7)

Research date: 2026-09-12. Method: AWS figures were pulled live from **AWS's public Price List Bulk API** (`https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/...`, no credentials required — this is the machine-readable version of the same data shown on the `aws.amazon.com/*/pricing/` pages) because the marketing pricing pages are JS-rendered and did not return full tables to the fetcher; every AWS figure below has both the exact bulk-API URL fetched and the corresponding human-facing pricing page cited. PaaS/serverless-GPU figures (Railway, Fly.io, Render, Cloudflare, Vercel, Modal, RunPod) were fetched from each vendor's own pricing page via WebFetch/WebSearch on 2026-09-12. ASR and LLM per-unit prices are **reused, not re-researched**, from `docs/research/competitor-teardown.md` §3.3, per instructions — their original source URLs are carried through below. Claude's own model knowledge (cutoff Jan 2026) was not used for any price; where a live source could not be confirmed, it is flagged **UNVERIFIED**.

AWS account in scope: `<aws-account-id>` (confirmed reachable via `aws-mcp`; the account's own `pricing:GetProducts` IAM permission is **not** granted, which is why the public bulk-API endpoint was used instead — see §7).

---

## 1. Workload definition (one Source-Video-hour, end to end)

| Step | Assumption |
|---|---|
| Source upload | 1 hour of a ≤3 hr / 5 GB source ⇒ ~1.7 GB (5 GB / 3 hr), stored 7 days |
| ASR | 1 hour of audio, word-level timestamps |
| LLM | 1 call over the transcript to pick candidate segments |
| CPU worker | ~1 hour of 2 vCPU / 4 GB compute: ffmpeg cut + 9:16 face-tracking reframe + burned captions → 15 Clips |
| Clip storage | 15 Clips × ~30 MB = 0.45 GB, stored 30 days |
| Egress | All 15 Clips downloaded once by end users (0.45 GB) |

This is treated as one representative "customer session" unit, not a literal linear scaling of a 3-hour source.

---

## 2. Headline comparison

**All dollar figures are us-east-1 (AWS) or each vendor's default US-based pricing unless noted; eu-central-1 AWS figures are in §4.**

| Posture | Per-source-hour cost (list price, realistic architecture) | Idle monthly cost (fixed, zero usage) | Cheapest lever |
|---|---|---|---|
| **(a) AWS-native** — S3 + SQS + ECS Fargate + RDS Postgres + CloudFront + Fargate/App Runner for API+FE | **$0.27** on-demand / **~$0.22** with Fargate Spot (~50% realized discount, unverified exact rate) | **$50/mo** (Fargate API+FE, no NAT gateway) — as low as **$24/mo** if the API/FE runs on App Runner and stays idle (memory-only billing) | Avoid a NAT Gateway (~$33/mo tax); use Fargate Spot for the worker |
| **(b) PaaS** — Fly.io (compute) + Cloudflare R2 (storage, zero egress) + Cloudflare Pages (frontend) | **$0.21** (Fly.io compute) / **$0.28** (Railway compute) | **$38/mo** (Fly Managed Postgres Basic) + ~$0 compute/frontend at true idle | R2's zero egress fee; Fly/Railway per-second billing (no idle worker cost) |
| **(c) AWS control plane + Modal (CPU) worker** — S3/RDS/small API on AWS, ffmpeg worker rented from Modal per-second | **$0.25** *if* the browser uploads the source directly to Modal (bypasses a costly cross-cloud S3 egress leg) / **$0.41** if the worker instead pulls the source from S3 (naive design) | **$32/mo** (RDS + small API task) | Modal/RunPod bill $0 at idle (no worker capacity reserved) — but the S3↔Modal data-transfer tax can erase the compute savings if you get the architecture wrong |

All three postures clear the founder's **<$150/mo idle** constraint by a wide margin — 4–6x headroom even in the least favorable configuration (AWS-native with a NAT Gateway: ~$83/mo). The idle constraint is **not** the discriminating factor between postures; per-unit economics at scale and operational complexity are (see §5–6).

---

## 3. Per-line-item breakdown — Posture (a): AWS-native

All figures fetched live 2026-09-12 from the AWS Price List Bulk API (exact dated URLs given); the human-facing pricing page is also cited for each service.

### 3.1 Storage — Amazon S3 Standard

| Item | us-east-1 | eu-central-1 | Source |
|---|---|---|---|
| Storage, first 50TB/mo | $0.023/GB-mo | $0.0245/GB-mo | Bulk API: `.../AmazonS3/20260911124507/{region}/index.json`; page: https://aws.amazon.com/s3/pricing/ |
| PUT/COPY/POST/LIST requests | $0.005/1,000 | $0.0054/1,000 | same |
| GET requests | $0.0004/1,000 | $0.00043/1,000 | same |

- Source Video (1.7 GB, 7 days): $0.023 × 1.7 × (7/30) = **$0.0091** (us-east-1) / **$0.0097** (eu-central-1)
- 15 Clips (0.45 GB total, 30 days ≈ full month): **$0.0104** (us-east-1) / **$0.0110** (eu-central-1)
- Request costs (≤~30 PUT/GET per source-hour): well under $0.001 — not modeled further.

### 3.2 Compute — ECS Fargate (Linux/x86, per-second billing)

| Item | us-east-1 | eu-central-1 | Source |
|---|---|---|---|
| vCPU-hour | $0.04048 | $0.04656 | Bulk API: `.../AmazonECS/20260911124425/{region}/index.json`; page: https://aws.amazon.com/fargate/pricing/ |
| GB-hour (memory) | $0.004445 | $0.00511 | same |
| ARM/Graviton vCPU-hour | $0.03238 | $0.03725 | same (cheaper alt.; ffmpeg runs fine on Graviton) |
| Fargate Spot | "up to 70% discount" (marketing language, no fixed published rate) | same | https://aws.amazon.com/fargate/pricing/ — **UNVERIFIED exact rate**; AWS does not publish a static Spot price (it floats with capacity and isn't in the bulk price list). Modeled here at an illustrative ~50% realized discount. |

1 hour of 2 vCPU / 4 GB, on-demand: (2 × $0.04048) + (4 × $0.004445) = **$0.0987/hr** (us-east-1); (2 × $0.04656)+(4×$0.00511) = **$0.1136/hr** (eu-central-1).
At an illustrative ~50% Spot discount: **~$0.049/hr** (us-east-1). At AWS's stated best-case 70% off: **~$0.030/hr**.

### 3.3 ASR / LLM (reused from `docs/research/competitor-teardown.md` §3.3 — not re-researched)

| Item | Price | Original source (carried through) |
|---|---|---|
| ASR: AssemblyAI Universal-2 (async, base) | $0.0025/min = **$0.15/hr** | https://www.assemblyai.com/blog/speech-to-text-api-pricing |
| ASR "real production" caveat (speaker ID / PII add-ons) | **$0.30–0.35/hr** | same (flagged in that doc — not needed here since only word timestamps are required, no diarization/PII) |
| AssemblyAI free tier | 185 hrs/mo pre-recorded | same — a solo founder at very low volume may pay **$0** for ASR |
| LLM, cheap tier: GPT-5.6 "Luna" | $0.20 / $1.20 per 1M tok (in/out) | https://www.morphllm.com/openai-api-pricing |
| LLM, quality tier: Claude Sonnet 4.5 | $3 / $15 per 1M tok | https://openrouter.ai/anthropic/claude-sonnet-4.5 |

For 1 hour of transcript (~18k input tokens incl. timestamps, ~1k output tokens of candidate segments): **~$0.005** (Luna) to **~$0.07** (Sonnet 4.5). Modeled at $0.005 (cheap tier) in the headline numbers — LLM cost is not a material line item either way, consistent with the teardown's own finding.

### 3.4 Egress — CloudFront vs. direct S3

| Item | Price | Source |
|---|---|---|
| CloudFront, US/Europe, first 10TB/mo | $0.085/GB | Bulk API: `.../AmazonCloudFront/current/index.json` (global data-transfer table); page: https://aws.amazon.com/cloudfront/pricing/ |
| CloudFront free tier | **1 TB/mo, permanent** (not a 12-month trial) | Bulk API same file (`Global-DataTransfer-Out-Bytes`, 0–1024 GB tier priced $0); confirmed via AWS's own announcement: https://aws.amazon.com/blogs/aws/aws-free-tier-data-transfer-expansion-100-gb-from-regions-and-1-tb-from-amazon-cloudfront-per-month |
| Direct S3→internet (bypassing CloudFront) | $0.09/GB, first 10TB/mo, 100GB/mo free (account-wide) | Bulk API: `.../AWSDataTransfer/20260911133359/{region}/index.json` |

15 Clips (0.45 GB) via CloudFront: $0.085 × 0.45 = **$0.038** at list price — but **at 1, 100, and even 1,000 source-hours/month this stays entirely inside the 1TB/mo free tier** (450 GB at 1,000 hrs/mo < 1,024 GB), so realistic egress cost is **$0** until ~2,276 source-hours/month. CloudFront is strictly better than direct S3 egress here (cheaper per-GB *and* a much bigger free tier) — use it, don't serve Clips straight from S3.

### 3.5 Database — RDS PostgreSQL vs. Aurora Serverless v2

| Item | us-east-1 | eu-central-1 | Source |
|---|---|---|---|
| RDS `db.t4g.micro`, Single-AZ | $0.016/hr | $0.019/hr | Bulk API: `.../AmazonRDS/20260911124502/{region}/index.json`; page: https://aws.amazon.com/rds/postgresql/pricing/ |
| RDS gp3 storage, Single-AZ | $0.115/GB-mo | $0.137/GB-mo | same |
| Aurora Serverless v2, PostgreSQL, min 0.5 ACU | $0.06/ACU-hr | $0.07/ACU-hr | same file; page: https://aws.amazon.com/rds/aurora/pricing/ |
| Aurora storage (consumed) | $0.10/GB-mo | $0.119/GB-mo | same |

24/7, `db.t4g.micro` + 20GB gp3: **$13.98/mo** (us-east-1) / **$16.61/mo** (eu-central-1).
24/7, Aurora Serverless v2 @ 0.5 ACU floor + 20GB: 0.5×$0.06×730 + 20×$0.10 = **$23.90/mo** (us-east-1) / **$27.93/mo** (eu-central-1) — **Aurora Serverless v2's minimum (0.5 ACU) is more expensive at idle than a reserved `db.t4g.micro`**, because 0.5 ACU (~1 GiB) is priced at a premium per-unit vs. a small fixed instance. Aurora only pays off once traffic is bursty/unpredictable enough to need its auto-scaling; for a solo founder's Postgres-for-metadata use case, **plain RDS `db.t4g.micro` is the cheaper idle choice**.

### 3.6 API + frontend compute — ECS Fargate vs. App Runner

| Item | us-east-1 | eu-central-1 | Source |
|---|---|---|---|
| App Runner active vCPU-hour | $0.064 | $0.074496 | Bulk API: `.../AWSAppRunner/20260911124525/{region}/index.json`; page: https://aws.amazon.com/apprunner/pricing/ |
| App Runner GB-hour (active or provisioned/idle) | $0.007 | $0.008176 | same |

24/7 at 1 vCPU / 2 GB:
- ECS Fargate: **$36.04/mo** (us-east-1) / **$41.45/mo** (eu-central-1)
- App Runner, continuously active: **$56.94/mo** / **$66.32/mo** (more expensive — App Runner's vCPU rate is ~58% above Fargate's)
- **App Runner, no incoming traffic** (it automatically drops to memory-only billing when idle, per AWS's own pricing page): **$10.22/mo** / **$11.94/mo** — cheaper than Fargate at true zero-traffic idle, since Fargate bills the full vCPU+memory 24/7 regardless of traffic.

This is a genuine trade-off: Fargate is cheaper once there's any sustained traffic; App Runner is cheaper at true idle (pre-launch, or an early solo-founder product with sparse visits) because it scales its *billing*, not just its capacity, down to memory-only.

### 3.7 Queue — SQS

$0.40/million requests (Standard queue, both regions), 1M requests/month free — Bulk API: `.../AWSQueueService/20260911124607/{region}/index.json`; page: https://aws.amazon.com/sqs/pricing/. At any volume modeled here this is **effectively $0**.

### 3.8 The NAT Gateway trap (operational note, not in the headline numbers)

If the ECS Fargate tasks run in private subnets (a very common default in AWS reference architectures), they need a NAT Gateway to reach the internet (S3 is same-region and free via a VPC Gateway Endpoint, but the ASR/LLM API calls go to the public internet). **NAT Gateway: $0.045/hr + $0.045/GB processed** (https://aws.amazon.com/vpc/pricing/ — this example is quoted for US East (Ohio); exact per-region rate for us-east-1/eu-central-1 not independently re-confirmed via the bulk API for this line item, **flagged UNVERIFIED for the exact region** though the $0.045/hr rate is AWS's standard published figure across most commercial regions). At 24/7 idle that's **+$32.85/mo** just for the gateway sitting there — a 66% jump on top of the $50/mo idle baseline. **Recommendation: put the Fargate tasks in public subnets with a security group that only allows outbound traffic (no NAT Gateway needed)** — the standard cost-saving pattern for a small AWS account, and the one assumed in the headline $50/mo idle figure.

---

## 4. Per-line-item breakdown — Posture (b): PaaS

| Item | Price | Source |
|---|---|---|
| Cloudflare R2 storage | $0.015/GB-mo (Standard) | https://developers.cloudflare.com/r2/pricing/ |
| R2 Class A ops (writes) | $4.50/million | same |
| R2 Class B ops (reads) | $0.36/million | same |
| R2 egress | **$0 — always** | same ("egressing directly from R2 does not incur data transfer charges") |
| R2 free tier | 10 GB-mo storage, 1M Class A, 10M Class B / mo | same |
| Railway compute | $0.00000772/vCPU-sec, $0.00000386/GB-sec | https://railway.com/pricing |
| Railway egress (if not on R2) | $0.05/GB | same |
| Railway object storage (alt.) | $0.015/GB-mo, free egress | same |
| Railway Hobby plan floor | $5/mo (incl. $5 usage credit) | same |
| Fly.io performance-2x (2 vCPU/4GB) | **~$31/mo ≈ $0.0425/hr** if run 24/7 | Secondary/aggregator-sourced (search synthesis, not individually re-confirmed against Fly's own page) — **UNVERIFIED exact figure**; Fly's own pricing page (https://fly.io/docs/about/pricing/) publishes only bundled preset examples (performance-1x/2GB = $32.19/mo, performance-16x/128GB = $1,013.80/mo — not linearly related since RAM ratio differs by tier), not a clean per-vCPU rate, so performance-2x could not be derived cleanly from AWS-style unit prices. |
| Fly.io egress, NA/Europe | $0.02/GB to internet | https://fly.io/docs/about/pricing/ |
| Fly.io Managed Postgres, cheapest (Basic, shared-2x/1GB) | $38/mo flat | https://fly.io/docs/mpg/ |
| Fly.io Postgres storage | $0.28/GB-mo | same |
| Render Standard instance (1vCPU/2GB) | $7–25/mo, **flat/fixed, not metered by usage** | Render's own pricing page returned only navigation chrome to the fetcher (JS-rendered SPA); figures cross-checked across 2 independent secondary sources — **flagged as secondary-sourced**: https://checkthat.ai/brands/render/pricing, https://kuberns.com/blogs/render-pricing/ |
| Render Postgres Basic | ~$6–19/mo depending on tier | same secondary sources — the $6/mo figure is for a 256MB-RAM instance, likely undersized for production; **flagged UNVERIFIED against Render's own page** |
| Render free web service | 750 hrs/mo, spins down after 15 min idle (~1 min cold start) | https://render.com/docs/free (fetched directly, primary) |
| Cloudflare Pages / Workers (frontend) | Free tier: 100k req/day; Paid: $5/mo + 10M req incl. | https://developers.cloudflare.com/workers/platform/pricing/ |
| Vercel Hobby / Pro | $0 (non-commercial only per ToS) / $20/mo + 1TB bandwidth incl., then $0.15/GB | https://vercel.com/pricing |

**Per-source-hour, PaaS (Fly.io compute + R2 storage):** storage $0.0127 + ASR $0.15 + LLM $0.005 + compute ($31/730×1hr =) $0.0425 = **$0.210**.
**Per-source-hour, PaaS (Railway compute + R2 storage):** storage $0.0127 + ASR $0.15 + LLM $0.005 + compute $0.1112 = **$0.279**.

**Idle, PaaS:** Fly Postgres Basic $38/mo is the dominant fixed cost (flat regardless of usage) — Railway's usage-metered Postgres would be cheaper at idle (~$16/mo estimated for a small always-on instance, or possibly fully covered by the $5/mo Hobby credit at very low idle load) but Railway has no fixed managed-Postgres tier the way Fly does, so the estimate is rougher. Render's Postgres is nominally cheaper on paper ($6–19/mo) but that figure is secondary-sourced and likely under-specced. API/worker/frontend hosting can be **~$0 at true idle** on all three (Railway/Fly scale compute to zero when stopped; Cloudflare Pages is free for static/edge Next.js).

**Key structural advantage of posture (b): R2's zero-egress fee removes the CloudFront-free-tier-cliff question entirely — cost scales perfectly linearly with volume, with no discrete step at ~2,276 source-hours/month the way posture (a) has.**

---

## 5. Per-line-item breakdown — Posture (c): AWS control plane + Modal/RunPod worker

| Item | Price | Source |
|---|---|---|
| Modal CPU, standard tier | $0.0000131/core-sec (1 "core" ≈ 2 vCPU), $0.00000222/GiB-sec | https://modal.com/pricing |
| Modal L4 GPU | $0.000222/sec = $0.7992/hr | same |
| Modal T4 GPU | $0.000164/sec = $0.5904/hr | same |
| Modal free credit | $30/mo (Starter), $100/mo (Team, +$250/mo base) | same |
| Modal volumes | $0.09/GiB-mo, 1 TiB/mo free | same |
| RunPod L4 GPU, on-demand | $0.44/hr (Community) / $0.49/hr (Secure) | https://www.runpod.io/pricing |
| RunPod T4 GPU | **Not listed** — T4 does not appear in RunPod's current public GPU lineup at all (as of 2026-09-12) | same (checked directly; absent from the full fetched list) |
| RunPod CPU-only pods | **Not published** — RunPod's own docs say to check the live console / `GET /v2/catalog/cpus` API for current CPU rates; no static rate found | https://docs.runpod.io/pods/pricing — **UNVERIFIED**, flagged, not used in the cost model |
| AWS control plane (S3/RDS/small API) | See §3.1, §3.5, §3.6 (same rates, smaller instance) | same as posture (a) |

Modal is used as the modeled worker (RunPod's CPU rate isn't published, so it can't be put in a defensible per-hour figure; RunPod's GPU figures are used only for the GPU comparison).

**1 hour, 2-vCPU-equivalent (1 Modal "core") + 4 GiB, CPU-only:** 1×$0.0000131×3600 + 4×$0.00000222×3600 = **$0.0791/hr** — cheaper than AWS Fargate on-demand ($0.0987/hr) at face value.

**The catch — cross-cloud egress.** If the worker pulls the 1.7 GB Source Video *out of* S3 (the "naive" design: upload to S3 first, then have Modal fetch it), that's a direct-S3-to-internet egress at $0.09/GB = **+$0.153/source-hour** — which wipes out and reverses the compute savings. Two clean fixes: (1) have the browser upload the source directly to Modal/RunPod's own storage and only push the 15 finished Clips back to S3 (S3 **inbound** transfer is always free) — this "optimized" design avoids the tax entirely; or (2) accept the tax if Modal's simpler ops model is worth it.

- **Naive** (worker pulls source from S3): storage $0.0195 + ASR $0.15 + LLM $0.005 + compute $0.0791 + CloudFront user-egress $0 (free tier) + S3→Modal egress $0.153 = **$0.4066/hr**
- **Optimized** (direct-to-Modal upload): storage $0.0195 + ASR $0.15 + LLM $0.005 + compute $0.0791 + CloudFront egress $0 (free tier) = **$0.2536/hr**

**GPU break-even:** Modal's L4 ($0.7992/hr) is **10.1×** the CPU rate ($0.0791/hr). GPU-accelerating the reframe/encode step only saves money if it finishes the job in **under ~5.9 minutes** (1/10.1 of the 60-minute CPU baseline) — a concrete threshold worth benchmarking before committing to a GPU worker.

**Idle:** RDS `db.t4g.micro`+20GB ($13.98/mo, us-east-1) + a small API-only Fargate task at 0.5 vCPU/1GB ($18.02/mo) + frontend on Vercel/Cloudflare Pages free tier ($0) = **$32.00/mo** (us-east-1) / **$37.33/mo** (eu-central-1). Modal/RunPod add **$0 idle cost** — neither reserves capacity; you're billed only while a job is running.

---

## 6. Sensitivity: 1, 100, 1,000 source-hours/month

All figures us-east-1 / Fly.io-US, on-demand (not Spot) compute, "optimized" architecture for posture (c):

| Volume | (a) AWS-native | (b) PaaS (Fly+R2) | (c) AWS+Modal (optimized) | (c) AWS+Modal (naive) |
|---|---|---|---|---|
| 1 hr/mo | $50.29/mo | $38.21/mo | $32.29/mo | $32.44/mo |
| 100 hrs/mo | $77.34/mo | $59.02/mo | $61.19/mo | $76.49/mo |
| 1,000 hrs/mo | $323.22/mo | $248.20/mo | $323.90/mo | $476.90/mo |

Notes:
- **Idle/fixed cost does not grow with volume** in any posture — all three run the heavy worker as a per-job, scale-to-zero unit (Fargate tasks, Fly/Railway machines, or Modal/RunPod containers). Only the variable (per-source-hour) line scales, and it's expected to be covered by subscription revenue, not treated as "idle" cost.
- CloudFront's 1TB/mo free tier absorbs Clip egress even at 1,000 source-hours/month (450 GB < 1,024 GB) — posture (a)'s and posture (c)'s egress line stays $0 through this entire sensitivity range. It only starts costing money above **~2,276 source-hours/month**.
- Posture (b) has no such cliff — R2 egress is $0 at any volume — so its cost curve is the most linear/predictable of the three.
- Posture (c)'s "naive" cross-cloud design gets steadily worse with scale (it's a genuinely bad architecture at volume, not just a rounding error) — by 1,000 hrs/month it's **47% more expensive** than the optimized design and the worst option of the six variants shown.
- ASR is the single largest per-unit cost line in every posture (~$0.15 of ~$0.21–$0.41 per source-hour, i.e. 35–70%) — it's the first place to look for margin improvement, not compute or storage. At very low volume (well under 185 hrs/month), AssemblyAI's own free tier could make this **$0**.
- None of these figures include committed-use discounts (Savings Plans, Fly/Railway annual reservations, Modal Team-tier volume pricing) that would likely improve the 100/1,000-hr/mo numbers further; they are list-price, on-demand figures throughout.

---

## 7. Operational-complexity notes for a solo founder

- **(a) AWS-native**: Most moving parts to wire up correctly (VPC networking, IAM roles per task, ECS task definitions, CloudFront distribution, RDS parameter groups) and the easiest to get *wrong* in a way that quietly costs money (the NAT Gateway trap in §3.8 is the classic example — a default "correct-looking" architecture choice that silently adds ~$33/mo at idle for no functional benefit here). Best long-term flexibility and the deepest ecosystem (Fargate Spot, Savings Plans, fine-grained IAM) once the founder has time to learn it. The AWS account (`<aws-account-id>`) already exists, and this repo's `docs/aws-connection.md` gives agent-usable access, so this posture has the lowest *new account/tooling setup* friction of the three.
- **(b) PaaS**: Fastest to a working deploy (Railway/Fly/Render all give a `git push`-to-deploy flow, and R2 is S3-API-compatible so existing S3 tooling mostly works unchanged) and the R2 zero-egress design removes an entire class of "oops, egress bill" surprises. Trade-off: three more vendor relationships/billing dashboards/support channels to manage instead of one, Render's flat non-metered pricing is a bad fit for a spiky/idle-heavy workload, and Fly's per-unit compute pricing had to be estimated rather than cleanly derived (§4) — worth confirming directly with Fly before committing budget to it.
- **(c) AWS control plane + Modal/RunPod**: Genuinely simplest mental model for the worker specifically (Modal's Python-native `@app.function` deploy model needs no Dockerfile/ECS task definition/cluster to manage) and the truest "pay nothing when nobody's using the product" story for the single most expensive-per-hour line item. But it's a split-brain architecture (two clouds, two billing relationships, one cross-cloud data path) and — as §5 shows — it is easy to accidentally build the more expensive ("naive") variant if the upload path isn't deliberately designed to avoid the S3↔Modal egress tax. Requires the most upfront architectural care of the three to get right, even though the steady-state ops burden (once built) is low.

---

## 8. Recommendation

**Start with posture (a), AWS-native, using ECS Fargate Spot for the worker and RDS `db.t4g.micro` (not Aurora Serverless v2) for Postgres, with the API/frontend on plain Fargate in a public subnet (no NAT Gateway).** Reasoning:
1. All three postures clear the <$150/mo idle constraint with 2–5x headroom, so idle cost alone doesn't decide it — but posture (a)'s idle figure ($50/mo, or $24/mo if the API/FE runs on App Runner at true idle) is still the most defensible because it's built entirely on primary, exactly-quoted AWS prices (via the Bulk Price List API), not the mix of primary/secondary/estimated figures needed for (b) and (c).
2. It has the single AWS account already provisioned (`<aws-account-id>`) and existing repo tooling (`docs/aws-connection.md`), so there's no new vendor relationship to set up before the first deploy.
3. Its per-source-hour economics (~$0.22–$0.27) are competitive with, not meaningfully worse than, the other two postures, and it avoids posture (c)'s biggest risk (§5's naive-vs-optimized 47%-at-scale gap from a single architectural mistake) and posture (b)'s biggest unknown (Fly's compute rate not being cleanly verifiable from a primary source, §4).
4. It keeps optionality open: if the GPU break-even in §5 ever turns favorable (e.g., a future GPU-accelerated reframing model that's genuinely >10x faster), Modal/RunPod can be bolted on later as *just the GPU worker* behind the same S3/RDS/SQS control plane, without having built posture (c) as the whole architecture up front.

**Runner-up: posture (b) with Fly.io + R2**, specifically if the founder wants to minimize time-to-first-deploy over architectural control — its per-source-hour cost is the lowest of the three headline figures ($0.21) and R2's zero-egress design is the single cleanest cost story of any option evaluated. Revisit this if AWS operational overhead (VPC/IAM/ECS) turns out to eat meaningfully into solo-founder time budget once building starts.

**Do not build posture (c)'s "naive" variant** (worker pulls the source from S3) under any circumstances — it is strictly dominated by the "optimized" variant (browser uploads directly to the worker) at every volume modeled, with no offsetting benefit.

---

## 9. Explicitly unverified / could not confirm

- **Fargate Spot's exact current discount** — AWS states "up to 70% off" as marketing language (https://aws.amazon.com/fargate/pricing/) but does not publish a fixed Spot price in the bulk Price List API (Spot prices float with capacity); this report models it at an illustrative ~50% realized discount, not a quoted rate.
- **NAT Gateway's exact per-region rate for us-east-1/eu-central-1** — AWS's own pricing page (https://aws.amazon.com/vpc/pricing/) gives its $0.045/hr example for US East (Ohio) specifically; the AWS Price List Bulk API's `AmazonVPC` offer file does not contain a NAT Gateway product family at all (it appears to be filed under a different/larger service-code file not queried here), so the $0.045/hr figure used is AWS's general published rate, not independently re-confirmed per-region via the bulk API.
- **Fly.io performance-2x (2 vCPU/4GB) at ~$31/mo** — this could not be derived cleanly from Fly's own pricing page, which publishes only bundled instance-preset examples, not disaggregated per-vCPU/per-GB unit rates; the figure used is a secondary/aggregator search-result synthesis, not a directly re-fetched primary-source number.
- **Render's instance/Postgres pricing table** ($7–25/mo instances, $6–19/mo Postgres) — Render's own `/pricing` page is a JS-rendered SPA that returned only navigation chrome to the fetcher on repeated attempts; figures are cross-checked across 2 independent secondary aggregators (see §4) but not confirmed against Render's own page directly. Render's *free*-tier limits (§4) were confirmed directly from Render's own docs.
- **RunPod CPU-only pod pricing** — not published on any static RunPod page found; RunPod's own docs direct users to the live console or a catalog API for current rates. Not used in any cost total.
- **RunPod T4 GPU** — does not appear in RunPod's current public GPU price list at all (as of 2026-09-12); flagged as a lineup change, not a lookup failure — the L4 is used as the closest available comparison instead.
- **Real-world ffmpeg wall-clock time** for cut + 9:16 face-tracking reframe + burned captions of 15 Clips from a 1-hour source — taken as the brief's own "~1 hour of CPU worker time at 1080p" assumption; not independently benchmarked here (consistent with `competitor-teardown.md`'s own flag that self-hosted ffmpeg/Remotion compute cost has "no benchmark located").
- **Railway's idle Postgres cost estimate (~$16/mo)** — Railway has no fixed managed-Postgres SKU; this figure is derived by applying Railway's own published per-second compute/volume rates to an assumed small always-on allocation (0.5 vCPU / 0.5 GB / 5 GB volume), not a quoted plan price.
