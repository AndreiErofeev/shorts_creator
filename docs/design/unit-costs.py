#!/usr/bin/env python3
"""Unit-cost model behind docs/design/unit-costs.md (KAN-21).

Every rate and assumption is sourced in that document. eu-central-1, list price,
on-demand. Run with no arguments to reproduce every table.
"""

# --- rates -------------------------------------------------------------------
V_HR, M_HR, IP_HR = 0.04656, 0.00511, 0.005          # Fargate vCPU-hr, GB-hr; public IPv4-hr
TASK_MIN = (2 * V_HR + 4 * M_HR + IP_HR) / 60        # 2 vCPU / 4 GB + 1 public IP, per minute
S3_GB_MO, CF_GB, DTO_GB = 0.0245, 0.085, 0.09
CF_FREE_GB, DTO_FREE_GB = 1024.0, 100.0
ASR = {"DeepInfra whisper-large-v3": 0.027, "Groq whisper-large-v3": 0.111, "Deepgram Nova-3": 0.258}
LLM = 0.005
FIXED = 16.61 + 11.94 + 8.76 + 1.00                  # RDS + App Runner idle + SQS endpoint + misc

# --- workload ----------------------------------------------------------------
SRC_GB, AUDIO_GB = 1.7, 0.0288                       # per source hour
CLIP_MB, CLIP_S = 30.0, 75.0
PROXY_GB, PROXY_VIEW_GB = 0.36, 0.073                # 480p preview proxy: stored / streamed per source hour
START = (0.5, 0.75, 1.5)                             # task startup, minutes (low/mid/high)
ENCODE_S = (47.0, 70.0, 94.0)                        # per 75 s Clip, wall-clock seconds
CLIP_IO = (0.08, 0.12, 0.20)                         # per Clip, minutes
ANALYSIS = (3.5, 5.5, 11.0)                          # minutes
PREVIEW = (3.0, 5.0, 12.0)                           # net Analysis-task minutes added by the proxy, after overlap
IMPORT = (1.5, 2.5, 4.0)                             # minutes
RERUN_LLM = (0.5, 1.5, 3.0)                          # Segmentation Re-run LLM wait, minutes

clip_min = lambda b: ENCODE_S[b] / 60 * (CLIP_S / 75.0) + CLIP_IO[b]   # encode+io, no task start
render_min = lambda b: START[b] + clip_min(b)                          # one Clip in its own task


def per_hour(n=10, asr="DeepInfra whisper-large-v3", band=1, src_days=7, clip_days=7,
             batched=False, free_tiers=True, imported=False, preview=True):
    """Cost lines for one source hour. free_tiers=False prices both egress lines."""
    c = {"ASR": ASR[asr], "LLM": LLM, "Analysis task": ANALYSIS[band] * TASK_MIN}
    if preview:
        c["Preview proxy"] = PREVIEW[band] * TASK_MIN
    if n:
        c["Render tasks"] = ((START[band] + n * clip_min(band)) if batched
                             else n * render_min(band)) * TASK_MIN
    c["S3 source"] = SRC_GB * S3_GB_MO * src_days / 30
    if preview:
        c["S3 proxy"] = PROXY_GB * S3_GB_MO * src_days / 30
    c["S3 clips"] = n * CLIP_MB / 1024 * S3_GB_MO * clip_days / 30
    c["S3 requests"] = (40 + n * 4) / 1000 * 0.0054 + (20 + n * 2) / 1000 * 0.00043
    c["Egress to ASR"] = 0.0 if free_tiers else AUDIO_GB * DTO_GB
    c["CloudFront"] = 0.0 if free_tiers else (n * CLIP_MB / 1024
                                              + (PROXY_VIEW_GB if preview else 0.0)) * CF_GB
    if imported:
        c["Import task"] = IMPORT[band] * TASK_MIN
    return c


total = lambda **kw: sum(per_hour(**kw).values())


def monthly(hours, n=10, band=1, asr="DeepInfra whisper-large-v3", imported_share=0.5):
    var = total(n=n, band=band, asr=asr) + imported_share * IMPORT[band] * TASK_MIN
    cf_gb = hours * (n * CLIP_MB / 1024 + PROXY_VIEW_GB)
    dto_gb = hours * AUDIO_GB
    return (FIXED + var * hours
            + max(0, cf_gb - CF_FREE_GB) * CF_GB
            + max(0, dto_gb - DTO_FREE_GB) * DTO_GB), cf_gb


if __name__ == "__main__":
    b = per_hour()
    print(f"task ${TASK_MIN:.6f}/min | base ${sum(b.values()):.4f}/src-hr "
          f"(${sum(b.values())/60:.5f}/Credit) | paid egress ${sum(per_hour(free_tiers=False).values()):.4f}")
    for k, v in sorted(b.items(), key=lambda kv: -kv[1]):
        print(f"   {k:<15} ${v:.4f}  {100*v/sum(b.values()):4.1f}%")
    print("band low/mid/high: " + " ".join(f"${total(band=i):.4f}" for i in range(3)))
    print("\nClips/hr: own-task vs batched")
    for n in (0, 5, 10, 15, 20, 30):
        print(f"  n={n:<3} ${total(n=n):.4f}  ${total(n=n, batched=True):.4f}")
    clip_store = CLIP_MB / 1024 * S3_GB_MO * 7 / 30
    print("\nMarginal Clip incl. 7-day storage (own / batched), by band: " +
          " ".join(f"${render_min(i)*TASK_MIN+clip_store:.4f}/${clip_min(i)*TASK_MIN+clip_store:.4f}"
                   for i in range(3)))
    print("\nASR vendor: " + " | ".join(f"{k.split()[0]} ${total(asr=k):.4f}" for k in ASR))
    print("Retention: " + " | ".join(f"{s}d/{c}d ${total(src_days=s, clip_days=c):.4f}"
                                     for s, c in ((1, 7), (7, 7), (1, 30), (7, 30), (30, 30))))
    print("\nMonthly volume (50% imported):")
    for h in (10, 100, 500, 1000, 2500, 5000, 10000):
        t, cf = monthly(h)
        print(f"  {h:>6} hr  ${t:9.2f}/mo  ${t/h:.4f}/hr  CF egress {cf:.0f} GB")
    print(f"  cliffs: CloudFront {CF_FREE_GB/(10*CLIP_MB/1024+PROXY_VIEW_GB):.0f} hr/mo, "
          f"transfer-out {DTO_FREE_GB/AUDIO_GB:.0f} hr/mo (at 10 Clips/hr)")
    print("\nFree-of-Credit work, by band:")
    for i in range(3):
        rerun = (START[i] + RERUN_LLM[i] + 0.2) * TASK_MIN + LLM
        print(f"  re-run ${rerun:.4f} (x3 ${3*rerun:.4f}) | re-render ${render_min(i)*TASK_MIN:.4f}")
    ana = total(n=0)
    print("\nAnalysis-failure overhead per charged hour: " +
          " ".join(f"{f:.0%}=${f/(1-f)*ana:.4f}" for f in (0.05, 0.10, 0.20)))
    print("\nPreview proxy (KAN-87) per source hour, by band: " +
          " ".join(f"${total(band=i)-total(band=i, preview=False):.4f}" for i in range(3)) +
          f" | off ${total(preview=False):.4f} | streamed at 1080p instead "
          f"${SRC_GB*750/3600*CF_GB:.4f}/src-hr past the CF free tier")
    print("Stage-2 proxy per imported hour: " +
          " ".join(f"${r}/GB=+${SRC_GB*r:.2f}" for r in (0.03, 1.40, 2.00, 3.50)))
