# ADR 0005: Candidate preview — one 480p proxy per Source Video

Status: Accepted (2026-09-16) · Ticket: KAN-87 · Closes `prd.md` §14 and `spec-mvp.md` Further Notes §1 (raised as F5 in KAN-23) · Amends ADR 0003 (Media port) and `unit-costs.md`

## Decision

**The Analysis task emits one preview proxy per Source Video: 854×480 H.264 High / AAC, `+faststart`, ~0.8 Mbps, 2-second GOP.** Every Candidate plays in place by seeking that one object over HTTP range requests. It is an output of an existing stage, not a new Job kind.

**Caption Style preview is a browser overlay**, not media. The three styles become style tokens in `/config` — font, size, position, colors, highlight mode — read by *both* the libass generator and a CSS/DOM overlay that animates over the proxy off the word timestamps already in the transcript. No render, no Job, and the user previews their own words.

## Context

`prd.md` §6.4 and user stories 54–55 promise a Candidate "plays in place" and a Caption Style "previewable before rendering". At that moment the only media that exists is the raw upload (up to 5 GB, any codec) or a yt-dlp download — and **no pipeline stage anywhere produced a browser-playable, range-seekable file**. The promise had no mechanism, no cost line, and was not even in the cost model's "Not modelled" list. KAN-23 called it the pack's largest schedule unknown and ticketed rather than designed it.

## Why not the two cheaper-looking options

**fMP4 remux was priced as "near-free". It is not, and it does not stand alone.**

- A faststart remux writes a **second full-size copy** of the source. At 1.7 GB per source hour and 7-day retention that is **+$0.0097/source hour — the same +12% as the proxy**, for which the encode is the cheap part. The only genuinely free case is a source that already has its moov atom at the front and can be served untouched, which cannot be known before probing and cannot be required of an upload.
- Its fallthrough is far wider than the "VP9/Opus imports" the ticket named: **iPhone HEVC** (Safari-only), MKV, ProRes, 10-bit, AV1, any non-faststart MP4. Each needs a transcode fallback — so choosing remux means building the proxy anyway, then testing two playback paths and maintaining the codec matrix that picks between them.

**Render-first-then-review** needs no new stage, but spends ~$0.040/source hour rendering Clips the user then skips, delays the review screen by ~20 minutes, and reverses the flow the founder accepted in KAN-15 — story 54 exists to judge a moment *before* spending a render.

## Why this is cheaper than it was priced

KAN-23 costed a proxy at +20–25% per source hour. It is **+12.6%**, for two reasons the estimate missed.

1. **The encode is mostly free wall clock.** The Analysis task already burns 3.5 / 5.5 / 11 minutes, most of it *blocked* on the DeepInfra and OpenRouter APIs with both vCPUs idle — and Fargate bills that either way. Encoding concurrently costs only the part that does not fit: gross ~8 / 12 / 20 min becomes **net 3 / 5 / 12**.
2. **It cuts egress rather than adding it.** Reviewing ten Candidates streams 750 s. At 480p that is $0.0062 per source hour past the CloudFront free tier; against the 1080p original it would be **$0.0301**. At scale the proxy recovers more than twice what it costs.

Headline: **$0.0950 → $0.1069 per source hour** (+$0.0119), band $0.0857–$0.1559. `unit-costs.py` carries it as `preview=`, default on.

## Consequences

- **No fallthrough case exists.** A VP9/Opus import, an HEVC iPhone upload and a ProRes master all play back as the same 480p H.264/AAC proxy. The frontend has one playback path and no codec matrix; **KAN-91's yt-dlp format selection needs no change**, because nothing downstream depends on what came in.
- **The Media port gains one responsibility** — *emit preview proxy* — alongside probe, extract audio, detect scenes, detect faces, cut, crop, caption, SRT.
- **`source_video` gains a proxy object key.** The proxy shares the Source Video's retention clock and is swept with it, so the invariant that a Source Video outlives every Clip carries the proxy too, and every "adjust" control works for the Clip's whole life.
- **A failed proxy does not fail the Analysis.** The spec's rule is unchanged: an Analysis fails only with zero usable Candidates. Where the proxy is missing, the review screen says plainly that preview is unavailable and Keep/Skip still works — a Candidate is judgeable from its title and reason, which is the point of story 34.
- **Boundary nudge and Segmentation Re-runs stay free.** The proxy covers the whole Source Video rather than a Candidate range, so re-runs reuse it and nudging never falls off the end of a cut. A Candidate-scoped preview would have been ~5× cheaper per Analysis and re-cut on every one of the three free Re-runs; this is the trade, taken deliberately.
- **An Analysis whose Job fails abandons its in-flight encode** (KAN-98, orchestrator decision): the retry re-encodes from scratch. Accepted over keeping a half-finished encode alive across attempts.
- **The encode is bounded** (`[server.preview]`: floor + seconds per source second, plus ffmpeg `-rw_timeout`); past it the proxy counts as failed. Each Analysis uploads under its own key and a set-once write picks the winner, so a proxy being range-read is never overwritten. Keys are `preview-proxies/{source_video_id}/{analysis_id}.mp4`; the retention sweep deletes the whole `preview-proxies/{source_video_id}/` prefix, not only the recorded key, so a crash after upload or a failed loser-delete leaves no orphan.
- **An Analysis that yields nothing still pays for the proxy** — it is encoded before the Candidate count is known. Analysis-only cost rises $0.0528 → $0.0647.
- **The CloudFront free-tier cliff moves in** from ~3,495 to ~2,798 source-hours/month, since preview playback shares that line with Clip downloads.
- **Caption preview is representative, not pixel-exact.** Shared tokens mean the parameters cannot drift; CSS rasterization and libass still differ. Accepted — the alternative was spending a render to look at a font.

## What would reopen this

The net-5-minute overlap is an estimate and the single thing worth disproving early: if it does not materialise the proxy costs the gross 12 minutes, **+$0.0139 (+13%)**, and the high band reaches $0.1559 — close enough to KAN-78's broken >$0.17 trip-wire that a bad estimate alone could trip it. One timed Analysis with and without the proxy settles it, and KAN-97 is already the slice that re-measures ADR 0002's wall clocks.
