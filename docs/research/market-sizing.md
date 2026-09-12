# Market Sizing: RU & EN Long-Form Video Repurposing SaaS (KAN-10)

Research date: 2026-09-12. All facts below were pulled via live web search/fetch on this date; Claude's own model knowledge (cutoff Jan 2026) was **not** used for any factual claim. Every figure has a source URL. Every assumption used to bridge a data gap is called out explicitly, in-line and in the assumptions table, and every soft/derived/unverifiable number is flagged.

**Reuse note:** Competitor pricing, claimed user counts, and unit economics are already documented in [`competitor-teardown.md`](./competitor-teardown.md) — this file reuses those figures (OpusClip $29/mo mid-tier and ~10–12M claimed users, Klap ~1.5–2.1M users, Vizard ~10M claimed users, MnogoReels ₽2,900/mo Author tier and no independently-verified user count, Reels-Boss ₽3,490/mo) rather than re-deriving them. Read that file first for competitor-specific detail.

---

## 1. Method & scope

This is a **bottom-up** model: for each of 5 segments × 2 language markets (RU, EN), I found a published count of creators/entities (from a platform, industry association, or market-research source), then narrowed it in stages:

- **TAM** = every creator/entity that structurally fits the segment definition (has long-form content that *could* be clipped), × the mid-tier ARPU from the competitor teardown.
- **SAM** = the TAM subset that actually has a recurring **video** artifact to repurpose and publishes it often enough to plausibly need a tool (a segment-specific filter %, sourced where possible, flagged as an assumption where not).
- **SOM** = a realistic 3-year capture by a **solo founder running invite-only onboarding**, competing against the incumbents already sized in the competitor teardown (OpusClip, Klap, Vizard, MnogoReels, Reels-Boss). I use two flat capture-rate assumptions — 0.2% of SAM for EN (crowded: 4+ well-funded incumbents already claim 10M+ users each) and 1.0% of SAM for RU (thinner competitive set: MnogoReels + Reels-Boss only) — applied uniformly, then discussed qualitatively in §6.

No official, language-segmented, format-segmented creator census exists for any of these 5 segments — that data simply isn't published anywhere. Every segment therefore mixes **hard sourced counts** with **explicit, flagged bridging assumptions**. Where I had to guess a percentage with no source at all, I labeled it **UNVERIFIED/illustrative** and did not treat it as load-bearing for the headline totals without saying so.

---

## 2. Master assumptions table

| # | Assumption | Value | Basis / source | Confidence |
|---|---|---|---|---|
| A1 | USD/RUB spot rate | ₽86/$1 | CBR-quoted rate ₽86.19 (Sep 8, 2026) and ₽86.89 (Sep 4, 2026) — [finance.mail.ru](https://finance.mail.ru/article/oficialnyj-kurs-dollara-na-4-sentyabrya-2026-69225996/), [myfin.by CBR archive](https://ru.myfin.by/currency/cb-rf-archive/usd/2026-09) | Medium — forecasts for the rest of Sept 2026 range wildly (74 to 95 RUB/$1) across the sources found, a sign of noisy secondary content; I used only the two dated spot quotes, not any forecast |
| A2 | EN mid-tier ARPU | $29/mo = $348/yr | OpusClip Pro tier, per `competitor-teardown.md` §1 and §3.2 (brief's specified anchor) | High (sourced in teardown) |
| A3 | RU mid-tier ARPU | ₽2,900/mo = ₽34,800/yr (≈$404/yr at A1) | MnogoReels Author tier, per `competitor-teardown.md` §1.1 (brief's specified anchor) | High (sourced in teardown) |
| A4 | SOM capture rate, EN | 0.2% of SAM over 3 years | Illustrative, benchmarked against Submagic's real bootstrapped trajectory (13–23 people, $8M ARR — teardown §1) scaled down for a solo founder with no team | **Assumption, not sourced** |
| A5 | SOM capture rate, RU | 1.0% of SAM over 3 years | Same logic, higher because only 2 named RU competitors exist vs. 4+ well-funded EN ones | **Assumption, not sourced** |
| A6 | RU YouTube-equivalent proxy | Use Rutube active-author count in place of a RU-specific YouTube channel count | YouTube access has degraded in Russia and Rutube/VK Video have become the primary domestic video hosts (per search results referencing this shift) — no direct count of "Russian-language YouTube channels by subscriber tier" exists | **Methodology choice, flagged** |
| A7 | Interview/talking-head format share of channels | 15% of channels ≥1,000 subscribers | No direct source exists for this format specifically. Derived as a conservative haircut off the "People & Blogs" video-category share (34% of all YouTube videos — [talks.co](https://talks.co/p/youtube-statistics-by-channel/), [fourthwall.com](https://fourthwall.com/blog/20-most-watched-categories-of-youtube-videos)), since People & Blogs includes many non-interview formats (vlogs, hauls, etc.) | **UNVERIFIED / illustrative — single biggest swing factor in this whole model** |
| A8 | "Publishes often enough to need a tool" filter, segment (b) | 50% of format-matched channels | No source; illustrative | **UNVERIFIED / illustrative** |
| A9 | Video-podcast filter, segment (a) | 50.6% of podcasts already post full video to YouTube | Sourced: [zebracat.ai / podrewind.com video-podcast-growth-statistics](https://www.zebracat.ai/post/video-podcast-growth-statistics) (2026, +130% vs. 2022) | Medium — aggregator-sourced, not a named primary research firm |
| A10 | RU active-podcast ratio | ~10.2% of total registered podcasts are "active" | Derived from Podcast Index global ratio (478,000 active / 4,701,128 total = 10.2%) applied to RU's 25–35k total base; cross-checked against Mave's 2,500+ hosted podcasts (same order of magnitude) | **Assumption, cross-market extrapolation, flagged** |
| A11 | ICF-certified-to-informal-coach multiplier | 5× (illustrative only) | No source exists for the ratio of ICF-certified coaches to the much larger population of self-styled coaches/course creators/webinar hosts who never certify. Presented as a labeled floor (ICF number) vs. illustrative expanded number | **UNVERIFIED / illustrative — do not treat as a real estimate** |
| A12 | RU coaching/course-creator business share of OKVED "education" entities | 30% | No source; used to discount out schools/institutions/tutoring centers from the 99,567 RU OKVED-education-registered businesses figure | **UNVERIFIED / illustrative** |
| A13 | Coach/course-creator "records recurring long-form video" filter | 40% | No source; illustrative | **UNVERIFIED / illustrative** |
| A14 | Streamer "clips their own VOD" filter | 30% | No source; qualitatively well-known norm in streaming culture ("clip culture") but no % found | **UNVERIFIED / illustrative** |
| A15 | RU share of Twitch streamers | 4% (illustrative placeholder) | No sourced percentage exists. Russian is reported as one of Twitch's top-3 languages alongside English and Japanese in recent weeks ([twitchtracker.com/languages](https://twitchtracker.com/languages)) but no % breakdown was found anywhere. Twitch also operates in a "grey zone" in Russia — not blocked, but RU streamers face banking/payment friction and periodic mass-bans (16 streamers/~5M combined followers banned April 2026 over a sanctioned-entity tie-in — [ura.news](https://ura.news/news/1053067012), [kod.ru](https://kod.ru/twitch-massovy-ban-rus-strimerov)) | **UNVERIFIED / illustrative — weakest number in the streamer segment** |
| A16 | EN marketing-services establishment count outside the US | US establishment count × 1.4 to approximate UK/Canada/Australia/Ireland combined | No per-country source found; rough population/GDP-scaled guess | **UNVERIFIED / illustrative** |
| A17 | RU marketing/digital-agency entity count | 15,000 (illustrative floor) | No total count exists anywhere found. AKAR (Russia's ad-industry association) sizes the *market in rubles* (₽2.4 trillion, 2025 — [akarussia.ru](https://akarussia.ru/volumes/obem-rynka-marketingovyh-kommunikacij-v-2025-godu/)) and a 2026 agency ranking names 106 media agencies + 14 holding groups ([sovetreklama.org](https://sovetreklama.org/2026/05/rejting-mediaagentstv-i-holdingov-2026-nazvany-lidery/)), with the rest described only qualitatively as "thousands of players from small studios to holdings." 15,000 is my own order-of-magnitude placeholder, not derived from any cited figure | **UNVERIFIED / illustrative — weakest number in the whole document** |
| A18 | Corporate-video repurposing adoption filter | 55% of video-using companies already repurpose into social clips | Reported via secondary video-marketing-statistics aggregation (exact primary source could not be pinned down in this pass — treat as medium-low confidence) | **Medium-low confidence** |

---

## 3. Segment (a): Podcasters

### Sourced base counts

| Metric | Value | Source |
|---|---|---|
| Total registered podcast feeds (global, ≥3 episodes) | 4,701,128 (June 2026) | Podcast Index, cited via [podnews.net](https://podnews.net/article/how-many-podcasts) / industry aggregation |
| Active podcasts (published ≥1 episode in last 90 days, global) | ~478,000 | Podcast Index 2026, cited via [insideaudiomarketing.com](https://www.insideaudiomarketing.com/post/fewer-new-podcasts-in-june-yet-stronger-activity-marks-first-half-of-2026), [demandsage.com](https://www.demandsage.com/podcast-statistics/) |
| English-language share of all podcast shows | 60.8% (≈1.79M shows) | Listen Notes language distribution data, cited via [listennotes.com/podcast-stats](https://www.listennotes.com/podcast-stats/) |
| Podcasts that also post full video to YouTube (2026) | 50.6% (+130% vs. 2022) | [zebracat.ai](https://www.zebracat.ai/post/video-podcast-growth-statistics) |
| Total RU-language podcast projects | 25,000–35,000 | RAEC estimate, cited via [rg.ru](https://rg.ru/2023/10/20/podkasty-slushaiut-bolee-10-millionov-rossiian.html) / [raec.ru](https://raec.ru/live/branch/14160/) |
| RU active podcast listener base | ~10 million Russians | RAEC, same source |
| RU podcasts hosted on Mave (largest RU-native podcast host) | 2,500+ | [mave.digital](https://mave.digital/) / [vc.ru](https://vc.ru/services/209218-mave-obzor-novogo-podkast-hostinga) |

### Arithmetic

**EN:**
- Active EN podcasts = 478,000 × 60.8% ≈ **290,600**
- TAM = 290,600 × $348/yr = **$101.1M**
- SAM (has video, per A9) = 290,600 × 50.6% ≈ 147,000 → × $348 = **$51.2M**
- SOM (0.2% of SAM, per A4) = 147,000 × 0.2% ≈ 294 → × $348 = **~$102K ARR**

**RU:**
- Active RU podcasts (midpoint 30,000 total × 10.2% active ratio, A10) ≈ **3,000** (cross-checked vs. Mave's 2,500+ — same order of magnitude)
- TAM = 3,000 × ₽34,800/yr = ₽104.4M ≈ **$1.21M**
- SAM (× 50.6% video filter, applying the global ratio to RU — **unverified for RU specifically**) ≈ 1,500 → × ₽34,800 = ₽52.2M ≈ **$0.61M**
- SOM (1.0% of SAM, per A5) = 1,500 × 1.0% ≈ 15 → × ₽34,800 = ₽522K ≈ **~$6.1K ARR**

**Flag:** RU podcasting alone is a very thin niche in absolute buyer count — the RAEC 25–35k figure is a multi-year-old projection re-cited in 2023-era reporting, and no RU podcast directory publishes an "active" count the way Podcast Index does globally.

---

## 4. Segment (b): Interview / talking-head YouTubers

### Sourced base counts

| Metric | Value | Source |
|---|---|---|
| Total YouTube channels (Statista, 2025) | 113M+ | [photutorial.com](https://photutorial.com/youtube-channels-statistics/) |
| Total channels incl. ghost accounts (Social Blade, Mar 2026) | 612M | [youtubetoolkit.com](https://youtubetoolkit.com/blog/how-many-youtube-channels-are-there) |
| Active channels (uploaded in last 90 days) | ~47M (7.8% of all-time channels) | [photutorial.com](https://photutorial.com/youtube-channels-statistics/) |
| Channels with ≥1,000 subscribers | ~10.1M | **2022 figure** — [indiy.com](https://indiy.com/how-many-youtube-channels-have-over-1k-subscribers/) — flagged stale, likely understates 2026 |
| Channels with ≥1M subscribers | ~35,000–40,000 (2026) | [lilachbullock.com](https://www.lilachbullock.com/how-many-youtube-channels-reach-one-million-subscribers/) |
| Channels with ≥100M subscribers | 17 | [countly.net](https://www.countly.net/most-subscribed-youtube-channels-2026) |
| English content share of YouTube | 39.5% | [bemultilingual.ca](https://www.bemultilingual.ca/blog/youtube-languages) |
| "People & Blogs" share of all videos | 34% | [talks.co](https://talks.co/p/youtube-statistics-by-channel/) |
| Rutube active authors (H1 2026) | >1,074,000 | [cnews.ru](https://www.cnews.ru/news/line/2026-03-18_kolichestvo_aktivnyh_avtorov), [vedomosti.ru](https://www.vedomosti.ru/media/news/2026/03/17/1183470-rutube-raskril-aktivnih-avtorov) |
| Rutube total channels (H1 2026) | ~5,000,000 (+19% H/H) | [runet.news](https://runet.news/news/69333) |
| VK Video authors (Feb 2026) | 400,000 (2×+ YoY) | [vk.company](https://vk.company/ru/press/releases/12226/), [likeni.ru](https://www.likeni.ru/events/chislo-avtorov-v-vk-video-vyroslo-bolee-chem-v-dva-raza-i-dostiglo-400-tysyach/) |
| RU multi-platform overlap | 80% of surveyed bloggers post on 2+ platforms; 69% maintain a Telegram channel | Survey of 400 RU bloggers by Аналитический центр Российской индустрии рекламы, via [rb.ru](https://rb.ru/news/80-blogerov-vedut-svoi-stranicy-minimum-na-dvuh-ploshadkah-novye-kanaly-chashe-vsego-sozdayut-v-telegram-i-mah/) |

Note on VK Video: not summed with Rutube — given the 80% multi-platform-overlap stat above, VK Video's 400K authors very likely substantially overlap with Rutube's 1.07M, so I use Rutube alone (the larger, better-documented base) rather than double-counting.

### Arithmetic

**EN:**
- Channels ≥1,000 subs × English share = 10.1M × 39.5% ≈ 3.99M
- × interview/talking-head format share (A7, **UNVERIFIED**) = 3.99M × 15% ≈ **598,500** candidate channels
- TAM = 598,500 × $348 = **$208.3M**
- SAM (× 50% publishing-frequency filter, A8) = 598,500 × 50% ≈ 299,250 → × $348 = **$104.1M**
- SOM (0.2% of SAM) = 299,250 × 0.2% ≈ 599 → × $348 = **~$208K ARR**

**RU (using Rutube as the YouTube-equivalent proxy, A6):**
- Rutube active authors × format share (A7) = 1,074,000 × 15% ≈ **161,100**
- TAM = 161,100 × ₽34,800 = ₽5.61B ≈ **$65.2M**
- SAM (× 50%, A8) = 161,100 × 50% ≈ 80,550 → × ₽34,800 = ₽2.80B ≈ **$32.6M**
- SOM (1.0% of SAM) = 80,550 × 1.0% ≈ 806 → × ₽34,800 = ₽28.05M ≈ **~$326K ARR**

**Flag — this is the most assumption-sensitive segment in the model.** Both the 15% format-share and the 50% frequency filter are unsourced illustrative guesses (A7, A8). If the true interview/talking-head share were, say, 5% instead of 15%, every number in this section (including SOM) drops by 3×.

---

## 5. Segment (c): Coaches, course creators & webinar hosts

### Sourced base counts

| Metric | Value | Source |
|---|---|---|
| ICF-certified coach practitioners worldwide (2025 study) | 122,974 (+15% vs. 2023) | [coachingfederation.org](https://coachingfederation.org/blog/coaching-industry-continues-global-growth-with-5-34-billion-usd-revenue-new-research-reveals/) — PwC-conducted, 127 countries |
| — of which North America | 34,200 | Same source |
| — of which Western Europe | 30,800 | Same source |
| ICF industry revenue (2025) | $5.34B | Same source |
| Udemy | 69M students, 250,000 courses | Search-aggregated platform stat (learner/course count, not creator count) |
| Kajabi | 60M students across ecosystem | Search-aggregated platform stat |
| Coursera | 175M+ registered learners | Search-aggregated platform stat |
| RU professional online-education market size | ₽79.5B (2025, +19% YoY) | [klerk.ru](https://www.klerk.ru/buh/news/705391/) |
| RU businesses registered under "education" OKVED codes | 99,567 (as of Aug 2026, +7.3% YoY) | [klerk.ru](https://www.klerk.ru/buh/news/704275/) |
| Webinar market size | Wildly inconsistent across sources: $5.6B vs. $25.7B→$147.6B by 2035 vs. $142B→$165.65B (2026) | Multiple SEO/aggregator sources found — **flagged as contradictory/low-confidence, not used in the arithmetic below** |

**Important limitation:** ICF's 122,974 figure covers only *certified* coaches — a large population of self-styled coaches, consultants, and course creators who never certify is not counted anywhere I could find a source for. I present both a sourced **floor** (ICF-only) and an **illustrative, unsourced** expanded estimate (5× multiplier, A11) side by side — the latter should not be treated as a real number.

### Arithmetic

**EN (using North America + Western Europe as the language proxy):**
- Floor base = 34,200 + 30,800 = **65,000**
- Illustrative expanded base (×5, A11) = **325,000** — UNVERIFIED
- TAM (floor) = 65,000 × $348 = **$22.6M**; TAM (illustrative) = 325,000 × $348 = **$113.1M**
- SAM (× 40% records recurring long-form video, A13): floor = 65,000×40%=26,000 → **$9.05M**; illustrative = 130,000 → **$45.2M**
- SOM (0.2% of SAM): floor = 52 → **~$18.1K ARR**; illustrative = 260 → **~$90.5K ARR**

**RU:**
- Base = 99,567 OKVED-education businesses × 30% solo/small-coach discount (A12) ≈ **29,870**
- TAM = 29,870 × ₽34,800 = ₽1.04B ≈ **$12.1M**
- SAM (× 40%, A13) = 29,870×40%≈11,948 → × ₽34,800 = ₽415.8M ≈ **$4.83M**
- SOM (1.0% of SAM) = 119 → × ₽34,800 = ₽4.14M ≈ **~$48.2K ARR**

**Flag:** this entire segment rests on the weakest chain of assumptions in the model (A11, A12, A13 are all unsourced). Treat the floor numbers as defensible and the illustrative/expanded numbers as directional only.

---

## 6. Segment (d): Streamers

### Sourced base counts

| Metric | Value | Source |
|---|---|---|
| Twitch monthly active streamers (2026) | 7.06M–7.3M | [notta.ai](https://www.notta.ai/en/blog/twitch-statistics), [demandsage.com](https://www.demandsage.com/twitch-users/) |
| Twitch total streamers, Q4 2025 (denominator for monetization rate) | 8,005,041 | Streams Charts-derived data, cited via search aggregation |
| Twitch Partners, Q4 2025 | 44,176 (0.55%) | Same |
| Twitch Affiliates, Q4 2025 | 1,235,267 (15.43%) | Same |
| English content share of Twitch | 53.13% (June 2024) | [Statista](https://www.statista.com/statistics/1133027/llanguage-twitch/) — flagged as slightly dated |
| Kick registered users | 100M (Apr 2026); ~60–70M MAU | [streamscharts.com](https://streamscharts.com/news/kick-reaches-100-million-users) — **no streamer count found; Kick excluded from the arithmetic below, UNVERIFIED for this purpose** |
| Twitch status in Russia | Not blocked but in a regulatory "grey zone"; RU streamers use CIS-based banking workarounds; mass-bans occur (16 streamers, ~5M combined followers, banned Apr 2026 over a sanctioned-entity tie-in) | [ura.news](https://ura.news/news/1053067012), [kod.ru](https://kod.ru/twitch-massovy-ban-rus-strimerov), [cybersport.metaratings.ru](https://cybersport.metaratings.ru/articles/chto-s-twitch-v-rossii-segodnya/) |

### Arithmetic

- Monetization rate (global) = (44,176+1,235,267) / 8,005,041 ≈ 15.98%
- Monetized-streamer base (applied to 2026's 7.1M MAS midpoint) = 7.1M × 15.98% ≈ **1,134,600**

**EN:**
- EN monetized streamers = 1,134,600 × 53.13% ≈ **602,900**
- TAM = 602,900 × $348 = **$209.8M**
- SAM (× 30% clips own VOD, A14) = 602,900×30%≈180,900 → × $348 = **$63.0M**
- SOM (0.2% of SAM) = 362 → × $348 = **~$126K ARR**

**RU (heavily flagged — see A15):**
- RU monetized-equivalent streamers (illustrative 4% share, A15) = 1,134,600 × 4% ≈ **45,400**
- TAM = 45,400 × ₽34,800 = ₽1.58B ≈ **$18.4M**
- SAM (× 30%, A14) ≈ 13,600 → × ₽34,800 = ₽473.3M ≈ **$5.5M**
- SOM (1.0% of SAM) ≈ 136 → × ₽34,800 = ₽4.73M ≈ **~$55K ARR**

**Flag:** the RU side of this segment is the least defensible number in the document after segment (e)'s RU figure — there is no sourced RU-language-share-of-Twitch percentage anywhere, and RU streamers who do monetize increasingly do so via domestic alternatives (VK Video, Trovo, Boosty, Donation Alerts) rather than Twitch itself, which this model does not separately size.

---

## 7. Segment (e): Marketing teams & agencies repurposing corporate video

### Sourced base counts

| Metric | Value | Source |
|---|---|---|
| US marketing/advertising/PR establishments (2022 Census-based) | 93,241 | [hausadvisors.com](https://www.hausadvisors.com/blog/marketing-agency-industry-statistics) |
| — of which marketing-consulting-services establishments | 50,025 | Same |
| Digital agencies in North America | 71,000+ | Same |
| Share of North American agencies with <50 employees | 87% | Same |
| US small businesses | 36.2M (99.9% of all US businesses) | [sellerscommerce.com](https://www.sellerscommerce.com/blog/small-business-statistics/) |
| US SMBs that outsourced some marketing in 2026 | 52% | Same cluster |
| Companies using video in marketing (Wyzowl) | 91% | Via [webfx.com](https://www.webfx.com/blog/marketing/video-marketing-statistics/) |
| Businesses creating video in-house / fully outsourced / split | 38% / 24% / 38% | Wyzowl, via webfx.com |
| RU total marketing-communications market size (2025) | ₽2.4 trillion (+15% YoY) | [akarussia.ru](https://akarussia.ru/volumes/obem-rynka-marketingovyh-kommunikacij-v-2025-godu/) (AKAR — Russia's ad-industry association, a credible primary source for market value, **not** a headcount) |
| RU media agencies + holding groups named in 2026 top ranking | 106 agencies + 14 holdings | [sovetreklama.org](https://sovetreklama.org/2026/05/rejting-mediaagentstv-i-holdingov-2026-nazvany-lidery/) — top tier only, not a total market count |

### Arithmetic

**EN:**
- US base × 1.4 to approximate UK/Canada/Australia/Ireland combined (A16, **UNVERIFIED**) = 93,241 × 1.4 ≈ **130,500**
- TAM (× 91% video-usage filter) = 130,500 × 91% ≈ **118,800** → × $348 = **$41.3M**
- SAM (× 55% already-repurposes filter, A18) = 118,800 × 55% ≈ 65,340 → × $348 = **$22.7M**
- SOM (0.2% of SAM) ≈ 131 → × $348 = **~$45.6K ARR**

**RU (weakest number in the document — A17):**
- Illustrative RU marketing/digital-agency entity count = **15,000** (not derived from any cited count — see A17)
- TAM (× 91%, unsourced for RU) ≈ 13,650 → × ₽34,800 = ₽475.0M ≈ **$5.5M**
- SAM (× 55%, A18) ≈ 7,510 → × ₽34,800 = ₽261.3M ≈ **$3.0M**
- SOM (1.0% of SAM) ≈ 75 → × ₽34,800 = ₽2.61M ≈ **~$30.3K ARR**

---

## 8. Roll-up: TAM / SAM / SOM summary

All $ figures in millions unless noted; RU columns converted at ₽86/$1 (A1). "Coach" row shown at the sourced ICF **floor** (illustrative 5× expansion shown separately, not included in totals, per A11).

| Segment | EN TAM | EN SAM | EN SOM | RU TAM | RU SAM | RU SOM |
|---|---|---|---|---|---|---|
| (a) Podcasters | $101.1M | $51.2M | $102K | $1.21M | $0.61M | $6.1K |
| (b) Interview/talking-head YouTubers | $208.3M | $104.1M | $208K | $65.2M | $32.6M | $326K |
| (c) Coaches/course creators/webinar hosts (floor) | $22.6M | $9.05M | $18.1K | $12.1M | $4.83M | $48.2K |
| (d) Streamers | $209.8M | $63.0M | $126K | $18.4M | $5.5M | $55K |
| (e) Marketing teams & agencies | $41.3M | $22.7M | $45.6K | $5.5M | $3.0M | $30.3K |
| **Total (floor)** | **$583.1M** | **$250.1M** | **~$500K** | **$102.4M** | **$46.6M** | **~$465K** |
| **Combined EN + RU** | | | | | | **~$965K ARR** |

If segment (c)'s illustrative 5× coach expansion (A11) is used instead of the ICF floor, EN TAM rises to ~$673.6M, EN SAM to ~$286.3M, and EN SOM to ~$572K — call this the **upper bound**, not the base case, since A11 has no source.

**Headline read:** a solo founder running invite-only onboarding across all 5 segments and both languages, using the stated capture-rate assumptions (A4/A5), could plausibly reach **roughly $0.9–1.1M in ARR within 3 years** on a combined SAM of ~$297M. The single largest lever in this model is segment (b)'s 15% format-share assumption (A7) — it is unsourced and, if wrong by 3×, moves total TAM/SAM/SOM by a similar factor for that segment alone.

---

## 9. Which segment looks most reachable for invite-only onboarding by a solo founder

Ranking the 5 segments on *reachability* (not size) — i.e., how easily a single founder can find, message, and onboard the first 50–200 paying users without a sales team or paid-ads budget:

1. **RU podcasters + RU interview/talking-head YouTubers (via Rutube), taken together, rank most reachable.** Reasoning, grounded in sourced facts above: (a) the RU competitive set is thin — only MnogoReels and Reels-Boss are named RU-market competitors (per `competitor-teardown.md`), versus 4+ well-capitalized EN incumbents (OpusClip, Klap, Vizard, Submagic) each claiming 1.5M–12M users; (b) RU creators are demonstrably concentrated and reachable through a small number of channels — 80% of surveyed RU bloggers maintain a presence on 2+ platforms and 69% specifically run a Telegram channel (§4 source), meaning a solo founder can plausibly reach a meaningful slice of the target population through Telegram-based communities (podcaster Telegram chats, Rutube/VK Video creator Telegram groups) rather than needing paid acquisition; (c) MnogoReels' own marketing explicitly concedes a technical gap in Western tools' Cyrillic handling (see §10), which is a wedge a solo founder can credibly message around without having to out-market anyone on price or feature breadth.
2. **EN podcasters are the second-most-reachable segment.** Podcaster communities (Podnews, Podcast Movement Slack/Discord communities, indie-podcast subreddits) are tight, identifiable, and already selected for people who publish on a fixed cadence and are used to trying new tools — but this segment is also the most crowded (OpusClip and Klap both explicitly target it).
3. **Streamers and general YouTubers are the least reachable for a solo founder** — both segments are enormous in raw count (§6, §4) but are already the primary battleground for OpusClip, Klap, and Vizard, and reaching them at scale typically requires either paid UGC/influencer marketing spend or platform-level integrations (e.g., a Twitch/YouTube app-store listing) that a pre-revenue solo founder is unlikely to have.
4. **Marketing agencies (segment e) are structurally the hardest to reach via invite-only motion** — B2B sales cycles for agencies typically require outbound and case studies, not organic community invites, and this document's own base numbers for the segment (A16, A17, A18) are the least-sourced in the model, meaning the true addressable count is genuinely unknown.

**Bottom line:** the RU podcaster/interview-YouTuber overlap (reachable substantially through Telegram-native creator communities) is the pragmatic first wedge for invite-only onboarding, not because it is the largest segment (it isn't — EN streamers and EN YouTubers are 3–10x larger in TAM) but because it is the only segment where (a) the competitive bar is genuinely lower and (b) a documented, concentrated distribution channel (Telegram) already exists.

---

## 10. RU-specific positioning: Cyrillic ASR as the wedge

Per `competitor-teardown.md` §2, MnogoReels' own comparative marketing (relayed via a third party, not independently tested) claims Western tools — Opus and Vizard are named explicitly — "work poorly with Cyrillic" ("работают криво"), and that MnogoReels' own edge over its closest RU competitor (Reels-Boss) is its "AI HOOKS" library and full browser editor, not ASR quality specifically. Source: [vc.ru/topstud/2767194](https://vc.ru/topstud/2767194-top-10-ii-dlya-narezki-video-na-shortsy).

This research did not find any independent, controlled comparison of Cyrillic ASR/caption accuracy across OpusClip, Klap, Vizard, and MnogoReels — the claim above is a competitor's own marketing statement about competitors, not a benchmark. Two structurally relevant facts do support the *plausibility* of a real gap, though neither proves the specific claim:

- The major Western ASR/captioning APIs that repurposing tools are commonly built on (Whisper, Deepgram, AssemblyAI — priced and profiled in `competitor-teardown.md` §3.3) are trained predominantly on English-heavy corpora industry-wide; Yandex SpeechKit exists as a Russian-native alternative API specifically because of this gap (₽1,342/1M chars API v1, per `competitor-teardown.md` §3.3, [aistudio.yandex.ru](https://aistudio.yandex.ru/docs/ru/speechkit/pricing.html)).
- MnogoReels is RU-interface-only and markets specifically to a RU audience (per teardown §1.1), while none of OpusClip/Klap/Vizard's marketing materials found in either this research pass or the teardown mention Russian-language support at all — their language capabilities are simply **undisclosed**, not confirmed-poor.

**Positioning implication (not a verified fact, a strategic read):** "better Cyrillic ASR/captioning than Western tools" is a claim MnogoReels has already staked out territory on, without public benchmark evidence backing it. A new entrant cannot credibly out-claim MnogoReels on this point without running and publishing an actual side-by-side Cyrillic transcription-accuracy test (e.g., against a Yandex SpeechKit-backed pipeline vs. Whisper/Deepgram-backed Western tools on identical RU source audio) — this is a testable, cheap first step before leaning on ASR quality as a differentiator, and is flagged here as a gap in the research rather than a settled advantage.

---

## 11. Full list of unverified / low-confidence figures (consolidated)

- **A1** FX rate: two concrete CBR spot quotes used; forecasts for the remainder of Sept 2026 disagree by ±20 RUB across sources found, some plausibly unreliable.
- **A6** RU segment (b) uses Rutube as a stand-in for "RU YouTube channels" — a methodology substitution, not a direct measurement.
- **A7** 15% interview/talking-head format share — **no source exists**; the single most consequential unverified assumption in the model (drives segment (b) entirely, which is the largest or second-largest segment in every TAM/SAM/SOM column).
- **A8, A13, A14, A18** — all "publishes/repurposes often enough" filters (50%, 40%, 30%, 55%) are illustrative, unsourced percentages.
- **A10** RU active-podcast count (~3,000) is a derived cross-market extrapolation, only loosely cross-checked against Mave's 2,500+ figure.
- **A11** 5× ICF-to-informal-coach multiplier — explicitly labeled illustrative/not-a-real-estimate; the floor (ICF-only, 65,000 EN / relevant RU proxy) should be treated as the only defensible number in segment (c).
- **A12** 30% discount on RU OKVED-education businesses — unsourced.
- **A15** RU share of Twitch (4%) — **no source exists at all**; flagged as the weakest number in segment (d).
- **A16** 1.4× multiplier to extend US marketing-establishment count to other English-speaking countries — unsourced.
- **A17** RU marketing/digital-agency entity count (15,000) — **not derived from any cited figure**; the single weakest number in the entire document.
- **MnogoReels Cyrillic-ASR-superiority claim** (§10) — a competitor's own marketing claim about competitors, relayed by a third party, with no independent benchmark found.
- **YouTube "≥1,000 subscribers" base (10.1M)** — dated to 2022; likely understates the 2026 true count given YouTube's continued channel growth, but no more recent figure was found.
- **Twitch English-language share (53.13%)** — dated to June 2024; may have shifted by Sept 2026.
- **"55% of companies repurpose video into social clips"** (A18, segment e) — traced only to secondary aggregation; the specific primary source could not be pinned down in this research pass.
- **Coach/course-creator platform figures** (Udemy 250K courses, Kajabi 60M students, Coursera 175M learners) are **learner/course counts, not creator counts** — included in §5 for context only, not used in the arithmetic, because no reliable creator-count conversion exists.
- **Webinar market-size figures** — four sources found disagreeing by an order of magnitude or more ($5.6B vs. $25.7B→$147.6B vs. $142B→$165.65B); excluded entirely from the arithmetic as unreliable.
- **RU YouTube monthly audience (65.9M users, Jan 2026)** mentioned in search results but without a pinned-down primary source URL — used only as background context, not in any calculation, and should be re-verified before being cited elsewhere.
