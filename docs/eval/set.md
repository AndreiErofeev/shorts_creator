# Evaluation set (KAN-12, 2026-09-12)

Target: 5–10 Source Videos, RU + EN, talking-head / podcast / webinar, ≥1 two-speaker, 20–90 min. Default Clip window 30–60 s.

Sources: five public videos, chosen by the founder; none is stored in or distributed from this repo. Test fixtures are synthetic (`tests/fixtures/engine/generate.py`).

| id | lang | format | speakers | min | window | notes |
|---|---|---|---|---|---|---|
| en-webinar | EN | live screencast / webinar | 1 | 75 | 30–60 | live stream; long, tests 3-h-class transcript chunking |
| ru-news | RU | talking-head news commentary | 1 | 24 | 30–60 | |
| ru-debate | RU | talking-head with embedded debate footage | 1 + clips | 42 | 30–60 | embedded footage has other voices: stress-tests diarization and boundary detection |
| en-review | EN | talking-head product review | 1 | 17 | 30–60 | under the 20-min floor; kept as the short-video case |
| ru-story | RU | narrative talking-head | 1 | 34 | 60–90 | narrative pacing: tests the longer window |

Gaps: no clean two-speaker interview or podcast yet (slot 6, RU or EN, 30–60 min). Not blocking the prototype, which needs one RU and one EN.

Prototype pair (KAN-13): `ru-news` and `en-review` (shortest, cheapest first run), then `ru-debate` for the diarization case.
