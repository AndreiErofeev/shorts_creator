# Run 2026-09-12 — engine prototype (KAN-13), prompt v1 → v2, Sonnet 5 vs DeepSeek V4 Flash

Engine: mlx-whisper large-v3 (local, word timestamps) → LLM via OpenRouter, JSON → verbatim start/end quotes snapped to words (char-level fuzzy match) → ffmpeg cut. Judge: founder, blind, shuffled. Videos: `ru-news` (24 min), `en-review` (17 min). Code: branch `prototype/engine-candidates`, `prototypes/engine-candidates/run.py`.

| video | prompt | model | n | A | fails | B | C | D | F | P@5 | ρ | dur | LLM cost | LLM s |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| EN | v1 (30–60 s) | Sonnet 5 | 8 | 0.62 | 3 | 0.62 | 0.75 | 0.88 | 2.0 | 0.20 | 0.40 | 31–52 | $0.15 | 121 |
| RU | v2 (30–180 s) | Sonnet 5 | 6 | 1.33 | 0 | 1.33 | 1.67 | 1.50 | 3.2 | 0.40 | 0.31 | 32–72 | $0.07 | 50 |
| RU | v2 | DeepSeek V4 Flash | 6 | 0.50 | 4 | 0.17 | 0.67 | 0.50 | 1.7 | 0.00 | 0.41 | 22–86 | $0.001 | 6 |
| EN | v2 | Sonnet 5 | 6 | 0.50 | 3 | 0.83 | 0.83 | 0.50 | 2.0 | 0.00 | 0.34 | 33–97 | $0.17 | 152 |
| EN | v2 | DeepSeek V4 Flash | 6 | 1.17 | 2 | 1.33 | 1.17 | 1.50 | 3.3 | 0.60 | 0.97 | 40–80 | $0.009 | 169 |

G (reason accuracy) = 2.0 everywhere: reasons never hallucinated. Missed moments: none listed. ASR WER spot-check: not run this round. No run passes all rubric thresholds; n=6 per cell is too small to rank models.

## What worked
- Pipeline end to end on RU and EN; every boundary snapped to the LLM's verbatim quotes (match 1.0).
- Letting the thought set the length (v2, 30–180 s) was the biggest gain: EN v1 → RU v2 Sonnet went from 3/8 hard failures to 0/6. Judge: "shorts too short; the thought must complete".
- Verbatim `start_quote`/`end_quote` + char-level matching is the schema that worked: Whisper RU has no punctuation and its lines are not sentences; it also splits hyphenated words into two tokens (the second starting with "-"), which word-level matching misaligned on.
- Passing the language explicitly: "use the transcript's language" produced Portuguese titles on an English video once.

## What failed
- Dangling references at the start (an opening "who" or "they" with no antecedent) despite `needs_context: nothing`: self-report is unreliable.
- Ends before the payoff ("cut too early", "cut at the end unexpectedly"): the most frequent v2 complaint on both models.
- DeepSeek RU: 4/6 clips under the 30 s floor, `needs_context` left blank on 5/6; DeepSeek EN silently switched reasoning on (45k thinking tokens, 169 s). Sonnet spends most output on hidden reasoning (4–14k tokens), which drives its cost.
- Cost per run for a 20-min video: Sonnet $0.07–0.17, DeepSeek $0.001–0.009 (10–100× cheaper). Per source hour Sonnet ≈ $0.2–0.5, above the $0.17-per-3-hours estimate in the ASR/LLM memo.

## Recommendations for "Decide: cutting engine components" (KAN-17)
1. Two-pass engine: cheap generator → critic pass that reads each Candidate's text in isolation and answers "what is unresolved in the first sentence? does it end on a payoff?", then extends boundaries; code-side validation of the duration window with one retry.
2. Keep the model a config switch; neither model dominated (DeepSeek won EN, lost RU). Pin reasoning explicitly per model. Re-rank after a larger run on the full set.
3. Keep the verbatim-quote schema and word snapping; add sentence-end heuristics for RU (no ASR punctuation).
4. Founder idea, iteration 2 spike: multi-segment Clips (cut + combine pieces) with visual continuity matching.
