# Cut-quality rubric (KAN-12, 2026-09-12)

Scores Segmenter output on the evaluation set (`docs/eval/set.md`). Reviewed by a human, not CI (spec seam 3). One run = one engine version × whole set; record in `docs/eval/runs/<date>-<engine>.md`.

**This rubric gates nothing** as of 2026-09-16 (KAN-23): it scores **Candidates**, never a rendered Clip, so burned-in captions, the 9:16 crop and the hook layer — everything a tester actually watches — have no criterion here. Its thresholds are calibration targets that route work, not a bar an engine must clear to reach testers.

## Protocol

1. Run engine on every set video with the window in `set.md` (default 30–60 s). Keep the top 10 Candidates per video by engine score.
2. Judge sees Candidates in **random order, engine score and reason hidden**; rates A–F below (about 2 min each). Then reveal score/reason; rate G. Then answer per-video H–J.
3. Judge = founder for MVP; a second judge only if agreement is questioned.

## Per-Candidate criteria (0/1/2 unless noted)

| # | Criterion | 0 | 1 | 2 |
|---|---|---|---|---|
| A | Boundary correctness (primary criterion) | cuts mid-word or mid-sentence | sentence complete but thought or speaker turn broken | clean Logical Boundary both ends |
| B | Self-containedness | needs outside context (dangling "as I said", unresolved reference) | mostly follows | fully understandable alone |
| C | Hook | first 3 s give no reason to stay | weak | strong |
| D | Payoff | trails off, no resolution | partial | lands a point |
| E | Length fit | outside window | — | inside window (pass/fail) |
| F | Would post (1–5) | judge's overall "would I publish this" | | |
| G | Reason and title accuracy (after reveal) | reason describes something not in the segment | vague | accurate and useful |

## Per-video metrics

| Metric | Definition |
|---|---|
| H Missed moments | up to 3 segments the judge would have clipped that no Candidate covers; count |
| I Overlap | share of top-10 overlapping >50 % with a higher-ranked Candidate |
| J Ranking agreement | Spearman ρ between engine score and F across the top 10 |
| Precision@5 | share of top-5 with F ≥ 4 |
| Boundary failures | count of A = 0 in top 10 |
| ASR spot-check | 3 random 60 s windows: words wrong ÷ words spoken ≈ WER; per language |

## Calibration targets per run (not pass/fail)

Boundary failures = 0 on every video · mean A ≥ 1.8 · Precision@5 ≥ 0.6 · ρ ≥ 0.4 · Missed ≤ 2 per source hour · Overlap ≤ 0.2 · ASR WER ≤ 15 % RU, ≤ 10 % EN.

A run that misses these does not replace the current engine default — that much still holds, and it is the only thing these numbers decide. They do **not** gate the tester invite.

Two cautions on the first target, from KAN-23. "0 boundary failures on every video" spans 5 videos × top 10 = **50 judged Candidates**, so an engine with a true 3% per-clip failure rate misses it 78% of the time (0.97⁵⁰ = 0.218) and one at 1% misses it 40% of the time — read a miss as a signal, not a verdict. And no run has ever met it: the best cell on record is mean A **1.33**, while the shipping configuration (DeepSeek V4 Flash, critic off) scored RU **A 0.50 with 4 boundary failures and precision@5 0.00**.

## Run record template

```
# Run <date> — <engine: ASR + LLM + prompt version>
| video | A mean | B | C | D | E pass | F mean | G | H | I | ρ | P@5 | WER |
Notes: what failed (mid-sentence cuts, hallucinated reasons, poor ranking), prompt/schema changes tried.
```
