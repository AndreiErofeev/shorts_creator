# Evaluation set (KAN-12, 2026-09-12)

Target: 5–10 Source Videos, RU + EN, talking-head / podcast / webinar, ≥1 two-speaker, 20–90 min, rights-clear for testing. Default Clip window 30–60 s.

Storage: YouTube is the source of record. Prototype and eval runs fetch on demand with yt-dlp into a local cache `~/shorts-eval/<id>.mp4` (outside the repo, never committed, never redistributed). No S3 mirror until the infra ADR.

Rights basis: all five are third-party videos under the standard YouTube licence (none Creative Commons). Use is internal, non-published evaluation only; Clips produced from them are never shared outside the founder. Downloading falls under the YouTube-import risk the founder accepted on 2026-09-12 (`docs/research/legal-mvp-scope.md` §2).

| id | title | lang | format | speakers | min | source | window | notes |
|---|---|---|---|---|---|---|---|---|
| en-wayfinder | LIVE: The /wayfinder Demo (Matt Pocock) | EN | live screencast / webinar | 1 | 75 | https://www.youtube.com/watch?v=251hsWgoTPM | 30–60 | live stream; long, tests 3-h-class transcript chunking |
| ru-afd | План "100 дней" от AfD… (Миша Бур / Подробности #2) | RU | talking-head news commentary | 1 | 24 | https://www.youtube.com/watch?v=GlBuryeAoSE | 30–60 | |
| ru-debates | Что там с предвыборными дебатами? (Александр Штефанов) | RU | talking-head with embedded debate footage | 1 + clips | 42 | https://www.youtube.com/watch?v=EeppEqCY0FM | 30–60 | embedded footage has other voices: stress-tests diarization and boundary detection |
| en-iphone | iPhone 18 Pro/Duo Impressions (Marques Brownlee) | EN | talking-head product review | 1 | 17 | https://www.youtube.com/watch?v=Od6M0AXpcxQ | 30–60 | under the 20-min floor; kept as the short-video case |
| ru-montblanc | Трагедия на Монблане 1961 (Владимир Чайкин) | RU | narrative talking-head | 1 | 34 | https://www.youtube.com/watch?v=fOHEmAwGtaw | 60–90 | narrative pacing: tests the longer window |

Gaps: no clean two-speaker interview or podcast yet (slot 6, RU or EN, 30–60 min). Add when the founder has one; not blocking the prototype, which needs one RU and one EN.

Prototype pair (KAN-13): `ru-afd` and `en-iphone` (shortest, cheapest first run), then `ru-debates` for the diarization case.
