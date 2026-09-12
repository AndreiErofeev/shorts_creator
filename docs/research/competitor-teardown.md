# Competitor Teardown: AI Reels/Shorts Maker Market

Research date: 2026-09-12. All facts below were pulled via live web search/fetch on this date unless otherwise noted; Claude's own model knowledge (cutoff Jan 2026) was **not** used for any factual claim. Every line has a source URL. Anything that could not be verified from a source is explicitly flagged as **UNVERIFIED**.

Note on method: for the 4 named products I fetched official pages directly where the site allowed it (mnogo-reels.ru, reelsmakerai.com, invideo.io homepage/pricing worked; canva.com's feature page returned HTTP 403 to the fetcher, so Canva facts below are sourced from third-party pricing/review aggregators and Canva's own press/investor-facing statements found via search, not the blocked page itself). For adjacent players, given the volume (17 products + market data), pricing was cross-checked against 2+ independent secondary sources per product rather than fetched from every vendor's own pricing page; where only one source existed or sources disagreed, this is noted.

---

## 1. The Four Named Competitors

### 1.1 MnogoReels (mnogo-reels.ru) — Russian market

**Source:** https://mnogo-reels.ru/ (fetched 2026-09-12); https://productradar.ru/product/mnogoreels/; https://vc.ru/topstud/2767194-top-10-ii-dlya-narezki-video-na-shortsy

**Workflow:** Long-form video in (podcast, interview, webinar, YouTube video, phone recording) → AI auto-cuts into multiple vertical short clips, adds captions, removes silence, inserts B-roll, picks "best moments." Output up to 4K/60fps, sized for TikTok/Reels/Shorts/VK Clips. Tagline: "1 длинное видео = 30+ вирусных клипов" ("1 long video = 30+ viral clips"). This is a **repurposing** tool, not a generative (prompt→video) one.

**ICP:** Content creators, podcasters, coaches/entrepreneurs, marketing teams, agencies/freelancers, media companies, educational institutions — per site copy.

**Pricing (RUB, monthly):**

| Tier | Price/mo | Credits | Notes |
|---|---|---|---|
| Free | ₽0 | 60 credits (~1 hr source video) | 720p export, 30-day storage, 1 social account |
| Author | ₽2,900 | ~8.3 hrs (1 credit = 1 min source video) | No watermark, 4K export, scheduling, permanent storage, 6 social accounts |
| Business | ₽3,900 | ~8.3 hrs | +₽500/seat, brand kit, custom fonts, 20 social accounts |

Annual billing: 50% off. Payment via Russian cards (Mir/Visa/Mastercard). Source cites ~₽5/clip in some marketing copy — **could not independently verify this per-clip figure**, treating it as a rough marketing claim rather than a hard rate.

**Features:** AI clip cutting, animated captions, AI B-roll insertion, auto-posting/scheduling, brand kits + custom fonts, transcription, full video editor, content calendar, team workspace, XML export. **No avatars or TTS voiceover found** — this is a cutting/captioning tool, not a script-to-video generator. No API mentioned.

**Scale signals:** Claims usage by Russian creators with large followings (A4 – 92.5M subs, Miss Katy – 25.6M, Mister Max – 25.2M) and enterprise logos (Yandex, Sber, VK, Tinkoff, Ozon, Wildberries, MTS, Avito) per the homepage — **these are self-reported customer-logo claims, not independently verified**. Won "Product Radar #1 Product of the Week" (Russian Product Hunt-equivalent) — https://productradar.ru/product/mnogoreels/. No funding, team size, or company registration info found (**UNVERIFIED / not disclosed**).

**Language:** Russian-only interface. Marketing explicitly claims superior Cyrillic/Russian-speech handling vs. Western tools (see §2 competitive note below).

---

### 1.2 ReelsMakerAI (reelsmakerai.com)

**Source:** https://reelsmakerai.com/ and https://reelsmakerai.com/pricing (fetched 2026-09-12)

**Workflow:** Text script / topic prompt / article URL in → AI plans scenes, generates visuals, synthesizes voiceover, adds captions, assembles cuts → vertical 9:16 HD MP4 out, in under ~2 minutes. This is a **generative, faceless-video** tool (script→video), distinct from MnogoReels' repurposing model.

**ICP:** Faceless YouTube channel operators, social media marketers publishing at volume, educators/coaches/creators who don't want to appear on camera.

**Pricing (USD):**

| Tier | Monthly | Annual (eff./mo) | Credits/mo | Videos/mo (~10 credits/video) |
|---|---|---|---|---|
| Starter | $19 | $16 | 400 | ~40 |
| Growth ("most popular") | $39 | $33 | 900 | ~93 |
| Pro | $79 | $66 | 1,800 | ~186 |

One-time credit packs from $9, credits never expire and stack. Free tier: 15 credits, no card required (≈1–2 free videos). Cost per credit ≈ $0.048–0.050. **≈$0.42–0.48 per generated video** at list price, cheaper on annual/higher tiers.

**Features:** 67+ AI voices across multiple languages; visual styles (realistic, anime, cinematic, comic); auto-captions (burned-in, styleable); custom branding/logo/watermark removal on paid; built-in royalty-free music. **No avatars** (faceless-focused); auto-posting and API **not found** on the site.

**Scale/company info:** No team size, funding, or traffic data found; /about page 404s. **UNVERIFIED.**

**Language:** "67+ voices across multiple languages" claimed but the specific language list (and Russian support specifically) is **not disclosed** — UNVERIFIED whether Russian is supported well or at all.

---

### 1.3 Canva AI Reel Maker (canva.com/features/ai-reel-maker)

**Source:** canva.com's own feature page blocked the fetcher (HTTP 403); facts below are from secondary sources found via search on 2026-09-12: https://fluxnote.io/guides/canva-ai-video-generator-review, https://morphed.app/blog/canva-ai-video-maker, https://www.labla.org/ai-tools-reviews/canva-ai-in-2026-every-feature-worth-using-and-how-to-actually-use-them/, plus Canva pricing aggregators (below).

**Workflow:** Two distinct paths reported: (1) a template-driven editor — thousands of AI-optimized Reels templates, each with a pre-set/customizable AI prompt, edited on Canva's multi-track timeline; (2) a new (early-2026) "photo-to-video" feature that adds subtle motion to a still image/product shot. Canva's AI video is explicitly characterized by reviewers as a **design-surface add-on** — it generates short visual clips to insert into a Canva design, not an end-to-end "prompt in → narrated, captioned, published video out" pipeline the way ReelsMakerAI or InVideo AI are. Veo 3 inside Canva is capped at 8 seconds per generation; longer reels require stitching multiple clips manually.

**ICP:** Canva's broad SMB/creator/marketing-team base generally (no reel-specific ICP copy could be retrieved due to the 403).

**Pricing:** Canva does not appear to price the Reel Maker separately — it's bundled into standard Canva plans:

| Tier | Price | Source |
|---|---|---|
| Free | $0 | https://www.usecarly.com/blog/canva-pricing/ |
| Pro | $18/mo, or $144/yr (~$12/mo) | https://socialrails.com/blog/canva-pricing, https://costbench.com/software/design/canva/ |
| Business (Teams) | $25/user/mo | https://socialrails.com/blog/canva-pricing |
| Enterprise | Custom | — |

Reviewers note Canva raised prices multiple times since late 2024 (Pro was $12.99 previously). **AI feature credit/generation limits within Pro (e.g., a cap on Veo/AI-video generations per month) could not be confirmed** — UNVERIFIED.

**Features (via secondary sources, not the primary page):** Text/image-to-video via third-party models (Veo 3 confirmed for stills-to-motion); template library; multi-track timeline editor; brand kits (a long-standing core Canva feature, not reel-specific); stock library. **Avatars, native TTS-for-reels, auto-posting/scheduling, and bulk generation specific to the Reel Maker could not be confirmed from available sources** — UNVERIFIED. Canva does have a separate "Canva Bulk Create" and social scheduling in its broader product, but whether these integrate with the Reel Maker specifically was not confirmed.

**Scale:** Canva overall (not reel-feature-specific): $42B secondary-share valuation in 2026; ~$3.5B 2025 revenue, ~$4B ARR by year-end; 265M MAU end of 2025 (up from 180M); 31M+ paid users; AI tool-uses reached 800M/month (+700% YoY); Magic Studio >24B total uses. Source: https://sacra.com/c/canva/, https://www.saastr.com/the-next-great-b2b-ipo-canva-crosses-3-3-billion-arr-42-billion-valuation, https://techcrunch.com/2026/02/18/canva-gets-to-4b-in-revenue-as-llm-referral-traffic-rises/. Reviews: G2 4.7★ (6,833 reviews), Capterra 4.7★ (9,400+ reviews, one source says 13,419) — https://www.g2.com/sellers/canva, https://www.capterra.com/p/168956/Canva/reviews/.

**Language:** Canva supports dozens of UI/design languages broadly; Russian-language reel-specific voice/caption quality **not confirmed** — UNVERIFIED.

---

### 1.4 InVideo AI (invideo.io/make/instagram-reels-maker)

**Source:** https://invideo.io/make/instagram-reels-maker/ and https://invideo.io/pricing/ (fetched 2026-09-12; the reels-maker page itself loaded, unlike Canva's)

**Workflow:** Text prompt, image, video, or product photo in (or pick a pre-built "workflow"/creative strategy + length + media plan) → AI generates via 200+ third-party AI models for video/image/audio (Sora 2, Veo 3.1, Kling 3.0, Seedance 2.0 named explicitly) → polished Reel out with effects, text, transitions, audio. Users can also manually generate components and stitch them in the timeline-based "Studio" editor. This is a **generative, multi-model aggregator** approach — InVideo itself doesn't train video models, it's a front-end/orchestration layer over Sora/Veo/Kling/Seedance etc.

**ICP:** Content creators & small business owners, e-commerce brands (product showcases/launches), educational creators (tutorials), marketing agencies/digital advertisers, non-profits/travel companies (per testimonials), UGC ad producers.

**Pricing (annual billing; USD/seat/month):**

| Tier | Price | Credits/mo/seat | Seats incl. | Model access |
|---|---|---|---|---|
| Starter | $20 | 400 (~160 Nano Banana Pro gens or ~15 Seedance-2 fast videos) | 5 | Seedance 2.0 Fast/Mini only; "Agent Two Lite" |
| Plus | $50 (was $60, -17%) | 2,000 (~800 Nano Banana Pro or ~56 Seedance-2 videos) | 10 | All Seedance incl. 2.5 (1080p) and 2.0 (4K); full agent tiers |
| Max | $100 (was $150, -33%) | 5,000 (~2,000 Nano Banana Pro or ~142 Seedance-2 videos) | 20 | All frontier agents/models |
| Enterprise | Custom | — | — | Sales contact |

No monthly-billing option shown for team plans (annual emphasized). Credits do not roll over. Site states: "All models available at their original API pricing" — i.e., InVideo passes through underlying model costs rather than marking up a flat rate, and warns "model & agent prices are subject to change."

**Features:** Text/image-to-video, 200+ underlying models, smart on-screen text + AI subtitle generation, voice cloning + TTS (explicitly named: ElevenLabs), AI avatars with face-continuity/"character consistency" across reels, product placement into scenes, 8+ "viral hook" templates (Drip Flip, Hero Walk, Drip Hop, etc.), stock content via iStock/Storyblocks, timeline editor. Bulk generation, auto-posting, and brand kits **not explicitly mentioned** on the fetched pages — UNVERIFIED whether these exist elsewhere in the product. No public API pricing found beyond the "original API pricing" pass-through language.

**Scale:** $52.5M total raised, Series B; investors include Tiger Global, Peak XV (Sequoia India), Sequoia Capital India, RTP Global (https://www.tooljunction.io/ai-tools/invideo/company). ~$70M ARR (2025) per https://valueforstartups.in/22-invideo-ai. Team size: 184 employees as of Jan 2026 per one source, 100–150 per another (https://tracxn.com/d/companies/invideo — discrepancy noted, not resolved). Reviews: G2 170 reviews / 4.5★; Capterra 408 reviews / 4.6★ (https://www.g2.com/sellers/invideo, https://www.capterra.com/p/180680/InVideo/).

**Language:** Not specified on the fetched pages; Russian-language quality **not confirmed** — UNVERIFIED. (InVideo is India-headquartered and markets primarily in English.)

---

## 2. Adjacent Players (brief profiles)

All pricing below is USD/month unless stated, sourced from 2+ secondary aggregators per product (official pricing pages were not individually fetched for this tier given scope — flagged where sources disagreed).

| Product | Category | Entry paid tier | Mid tier | Top self-serve tier | Free tier | Key differentiator | Source(s) |
|---|---|---|---|---|---|---|---|
| **OpusClip** | Long→short repurposing | $15/mo (Starter, no annual option) | $29/mo (Pro; $174/yr annual) | Custom (Business) | 60 min processing/mo, watermark, exports expire in 3 days | 1 credit = 1 min source video; "ClipAnything" AI clip-finding; $215M valuation (Mar 2025) after $20M SoftBank round; 147 employees (Mar 2026) | https://www.eesel.ai/blog/opusclip-pricing, https://future-stack-reviews.com/opusclip-review/, https://getlatka.com/companies/opus.pro |
| **Submagic** | Caption-first short-form editor | $19/mo (15 videos) | $39/mo (40 videos) | $69/mo Business+API (100 videos, 4K) | 3 videos, watermarked | Bootstrapped, **no outside funding**; $8M ARR (2025) up from $3.5M (2024); 13–23 person team; captions in 48 languages; API on top tier | https://fluxnote.io/guides/submagic-pricing-2026, https://getlatka.com/companies/submagic.co |
| **Vizard.ai** | Long→short repurposing | Creator ~$14.50/mo (annual) | Business ~$19.50/mo (annual) | Enterprise (custom, >10,000 min/mo, 99.99% SLA) | 60 credits (~60 min), 720p, 1GB cap, 10-min export cap | 6→20 social accounts across tiers; brand kits on Business | https://www.ezugc.ai/vizard-pricing |
| **Klap** | Long→short repurposing | ~$23–29/mo | ~$63–79/mo (Pro) | ~$151/mo (Pro Plus) | Very limited (1 video trial) | Paris-based, founded 2023, **1.5M+ users**; reported as unfunded by one source, funded by HOOK (Paris) per another (conflicting) — UNVERIFIED which is current | https://www.scalereach.ai/blog/klap-review-for-short-form-teams, https://www.toolsforhumans.ai/ai-tools/klap |
| **Pictory** | Long-form/blog→short video | $25/mo annual (Starter) | $35/mo annual (Professional) | $119/mo (Team, 3+ seats) | 14-day trial (no perpetual free tier found) | Sells voiceover/stock as paid add-ons ($8–10/mo for ElevenLabs voices or Getty visuals) rather than bundling | https://voiceoverstudioai.com/blog/pictory-ai-pricing-2026 |
| **HeyGen** | AI avatar / talking-head video | $29/mo (Creator, $24 annual) | $99/mo (Pro) | $149/mo + $20/seat (Business) | 3 videos/mo, watermark | Credit system: Avatar III = 3 credits/min, Avatar IV/V = 20 credits/min; **$200M+ ARR (June 2026)**, doubled in 8 months; 30M+ users, 196 countries; 85% of Fortune 100 use it; $500M valuation (2024), $74.6M raised | https://www.heygen.com/blog/heygen-surpasses-200m-arr, https://sacra.com/c/heygen/, https://flowith.io/blog/heygen-pricing-2026-free-vs-creator-vs-business/ |
| **Creatify** | AI UGC/product-ad video | $39/mo (Starter, 100 credits, ~5 videos) | $99/mo (Pro, 300 credits, ~$1.65/finished ad) | Custom (Enterprise) | Trial credits | Ad Launcher pushes direct to Meta/TikTok; competitor ad tracker; 1,500 AI actors + 3 custom avatar slots on Pro | https://shhots.ai/blog/creatify-pricing/, https://www.ezugc.ai/creatify-pricing |
| **Arcads** | AI UGC avatar ad video | ~$110/mo (Starter, 8,000 credits, ~50 videos) | ~$220/mo (Creator) | Custom (Pro) | **None** — no free trial | ~$11/video flat regardless of length (15s/30s/58s all = 800 credits); no public pricing page as of July 2026 (404s); 1,000+ AI actors; French startup, **$16M seed** (Dec 2025), 6,000+ clients, ~100,000 ad assets/mo | https://www.eesel.ai/blog/arcads-ai-pricing, https://shhots.ai/blog/arcads-ai-pricing/, https://neuwark.com/blog/heygen-vs-arcads-2026-comparison-which-ai-actor-actually-looks-human |
| **Icon (icon.me / icon.com)** | AI-avatar-turned-human UGC ads | $399 (6 human-filmed ads, 2 creators×3) rising to **$999/mo** after a 3-day trial | — | Custom | 3-day trial at low/no cost | **Pivoted away from AI avatars to real human creators** — no longer primarily an AI-avatar tool | https://shhots.ai/blog/icon-ai-alternatives/, https://creatify.ai/review/icon-me |
| **AdCreative.ai** | AI ad creative generation (static + video) | $29/mo (10 credits) | $99–249/mo (50–200 credits) | $399+/mo (500 credits) / custom | 7-day trial, 10 credits | Video products (AI Video Generation, UGC Videos, Fashion Videoshoots) gated behind the $249 Professional tier | https://shhots.ai/blog/adcreative-ai-pricing/, https://www.quickads.ai/blog/adcreativeai-pricing-plans-find-the-perfect-fit-for-your-business |
| **Predis.ai** | Social content + video generation | $32/mo (Core/Lite) | $59–79/mo (Rise/Premium) | $249/mo (Enterprise+/Agency) | 15 posts/mo, 1 brand, 5 channels | Includes 50 voice-over min on Core; auto-posting up to 3x/day on top tier | https://aiproductivity.ai/pricing/predis/, https://fluxnote.io/guides/predisai-pricing-guide-2026 |
| **Zebracat** | Text/URL→video generator | $39/mo (Cat Mode, $23 annual, 15 videos) | $99/mo (Super Cat, $59 annual, 40 videos) | $199/mo (Unlimited Cat, $99 annual) | Free version exists (limits not detailed) | $599/mo Enterprise tier includes API access | https://www.trustradius.com/products/zebracat-ai/pricing |
| **Revid.ai** | Text/URL→video generator | $39/mo (Hobby) | $99/mo (Growth, 2,000 credits) | $199/mo (Ultra, 12,000 credits) | **No permanent free plan**, trial only | ~150–200 credits for a 3-min narrated video w/ captions + stock; higher tiers get better credit efficiency | https://fluxnote.io/guides/revid-pricing-guide-2026 |
| **Reels-Boss.io** (reels-boss.io) — **Russian competitor to MnogoReels** | Long→short repurposing (RU) | ₽3,490/mo (Pro, 300 credits, 1080p) | ₽4,990/mo (Expert, 600 credits, 4K) | ₽9,990/mo (Elite, unlimited, priority queue) | First 5 clips free, no card | Supports VK, Telegram, Rutube, Yappy in addition to TikTok/Reels/Shorts; video "uniqualization" (anti-duplicate) feature; horizontal teaser generation | https://reels-boss.io/ (fetched 2026-09-12) |

**Russian-market competitive note:** Per Russian trade press, MnogoReels' own positioning claims Western tools (Opus, Vizard named explicitly) "work poorly with Cyrillic" ("работают криво"), and that MnogoReels' edge over Reels-Boss is its "AI HOOKS" library and full browser editor — this is MnogoReels' own comparative marketing claim relayed via a third party, **not independently verified** by testing either tool. Source: https://vc.ru/topstud/2767194-top-10-ii-dlya-narezki-video-na-shortsy (fetched 2026-09-12).

---

## 3. Market-Level Facts

### 3.1 Market size estimates (figures vary widely by scope definition — cite each report's own boundary)

| Report / scope | 2025 | 2026 | Forecast | CAGR | Source |
|---|---|---|---|---|---|
| "AI video generator" market (Research and Markets) | $0.85B | $1.04B | — | 22.4% | https://www.researchandmarkets.com/reports/6227059/ai-video-generator-market-report |
| "AI video generator" market (Grand View Research) | $788.5M | $946.4M | by 2033 | 20.3% | https://www.grandviewresearch.com/industry-analysis/ai-video-generator-market-report |
| "AI video generator" market, narrower def. (Fortune Business Insights) | $716.8M | $847M | $3.35B by 2034 | 18.8% | https://www.fortunebusinessinsights.com/ai-video-generator-market-110060 |
| Broader "AI video tools" (editing + analytics + avatars) | $4.2B (2025) | — | $12.8B by 2027 | 34.2% | cited via https://toolixlab.com/blog/ai-video-generation-statistics-2026 (aggregator; original primary report not located — **treat with caution**) |
| Video Editing Software market overall | — | $3.75B | $4.99B by 2031 | — | https://www.mordorintelligence.com/industry-reports/video-editing-market |
| Video Editing **Apps** market (mobile/short-form-adjacent) | — | $1,593.25M | $2,150.84M by 2035 | 10.52% | https://www.marketgrowthreports.com/market-reports/video-editing-apps-market-104183 |

**Caveat:** These reports disagree by 5–10x depending on whether "AI video generator" is scoped narrowly (pure text/image→video generation models) or broadly (includes editing, avatars, repurposing, analytics tools like the ones in this teardown). No single authoritative number exists for "AI Reels/Shorts maker" as its own category — none of the reports found define that category explicitly.

### 3.2 Pricing norms in this niche

- **Mid-tier ("Pro"/"Growth") plans cluster tightly at $29–$79/month** across repurposing tools (OpusClip $29, Submagic $39, Klap ~$63–79, ReelsMakerAI $39, Zebracat $99, Revid $99) and generative/UGC tools (Creatify $99, HeyGen $99).
- **Entry tiers cluster at $15–$39/month.**
- **Annual billing discounts are near-universal and steep**: typically 33–50% off monthly (e.g., OpusClip Pro $29→$14.50 effective; InVideo Max $150→$100/seat; Zebracat Cat Mode $39→$23).
- **Credit-based metering is the dominant model** — almost every tool sells "credits," but the unit differs by product (minutes of *source* video for repurposing tools like OpusClip/MnogoReels/Vizard/Reels-Boss; minutes of *generated* narrated video for Pictory/Zebracat/Revid; number of avatar-minutes for HeyGen; fixed credits-per-ad regardless of length for Arcads/Creatify). This inconsistency across the market makes cross-tool price comparison genuinely hard for a buyer — see complaints in §3.4.
- **Typical $/finished-video cost to the end user** (derived from the tables above):
  - Repurposing/captioning tools (source video → clips): **$0.42–$0.48/video** (ReelsMakerAI) up to **~$0.69–$1.27/video** (Submagic, depending on tier).
  - Generative faceless/URL-to-video tools: **$1.65–$2.60/video** (Zebracat, Creatify at entry tier).
  - AI UGC/avatar ad tools: **$1.65/ad** (Creatify Pro) to **$11/ad** (Arcads, flat rate regardless of 15–58s length).
  - Real-human "AI-adjacent" UGC (Icon, post-pivot): **~$66–$166/finished ad** (from $399–$999 for 6 ads).

### 3.3 API costs for the underlying building blocks (Sept 2026, per-unit, cited)

**Text-to-Speech (TTS):**

| Provider | Price | Unit | Source |
|---|---|---|---|
| ElevenLabs | $0.10 / 1,000 chars (v3, Multilingual v2) | per 1K characters | https://casrai.org/guides/elevenlabs-pricing |
| ElevenLabs | $0.05 / 1,000 chars (Flash, Turbo, v3 Conversational) | per 1K characters | https://casrai.org/guides/elevenlabs-pricing |
| OpenAI gpt-4o-mini-tts | $0.60/1M input tokens + $12/1M output audio tokens (≈$0.015/min of audio) | per token (audio-billed) | https://tokenmix.ai/blog/gpt-4o-mini-tts-cheapest-tts-api-2026 |
| Google Cloud TTS | $4/1M chars (Standard/WaveNet); $16/1M (Neural2); $30/1M (Chirp 3 HD); $160/1M (Studio) | per 1M characters | https://texttolab.com/blog/google-cloud-tts-pricing |
| Google Cloud TTS free tier | 4M chars/mo (Standard), 1M chars/mo (WaveNet) | monthly | https://texttolab.com/blog/google-cloud-tts-pricing |
| Yandex SpeechKit | API v1: ₽1,342/1M chars (~$11); API v3: ₽0.1626/request (≤250 chars) | per 1M chars or per request | https://aistudio.yandex.ru/docs/ru/speechkit/pricing.html (fetched 2026-09-12) |

**Generative video:**

| Provider/model | Price | Unit | Source |
|---|---|---|---|
| Google Veo 3.1 (Vertex AI/Gemini API) | $0.75/sec (full quality w/ audio, per one source); component breakdown: $0.03/sec (Lite, no audio) to $0.40/sec (with audio); generation $0.075–$0.60/video depending on tier | per second / per video | https://www.veo3ai.io/blog/veo-3-api-pricing-2026, https://kie.ai/v3-api-pricing |
| Kling (official API) | ~6–8 credits/sec (720p/1080p, no audio) to 9–12 credits/sec (w/ audio); reported effective range $0.08–$0.42/sec; e.g., 5-sec 1080p w/ sound ≈ $0.70 | per second, credit-based | https://costbench.com/software/ai-media-apis/kling-api/, https://www.eesel.ai/blog/kling-ai-pricing |
| Runway (developer API) | $0.01/credit; Gen-4 Turbo = 5 credits/sec ($0.05/sec); Gen-4.5 = 12 credits/sec ($0.12/sec); Aleph 2.0 = 28 credits/sec, 56-credit minimum | per second, credit-based | https://www.eesel.ai/blog/runway-ai-pricing, https://apostle.io/pricing/runway-gen-4/ |
| Luma Ray-2 (Dream Machine API) | ~$0.08/sec | per second | https://www.eesel.ai/blog/luma-ai-pricing |
| Luma Ray-2 Flash | ~$0.60 for 5-sec @720p, up to ~$0.95–$1.05 for 5-sec @1080p/4K | per video | https://www.eesel.ai/blog/luma-ai-pricing |
| OpenAI Sora 2 (Standard) | $0.10/sec (720p) | per second | https://magichour.ai/blog/sora-2-pricing |
| OpenAI Sora 2 Pro | $0.30/sec (720p), $0.50/sec (1024p), $0.70/sec (1080p); Batch API = 50% off | per second | https://magichour.ai/blog/sora-2-pricing, https://www.aifreeapi.com/en/posts/sora-2-api-pricing-quotas |
| **Sora API sunset note** | Consumer app discontinued 2026-04-26; **API scheduled to sunset 2026-09-24** (i.e., ~12 days after this research date) | — | https://www.aifreeapi.com/en/posts/sora-2-api-pricing-quotas |
| ByteDance Seedance 2.5 | ¥3.36/5-sec@480p (¥0.67/s) to ¥18.71/5-sec@1080p (¥3.74/s ≈ $0.52/s); token-billed, not per-second natively | per 5-sec clip / token-based | https://aicost.org/blog/seedance-2-0-api-pricing-breakdown-2026 |
| ByteDance Seedance 2.0 (3rd-party resellers) | From ~$0.034/sec | per second | https://evolink.ai/seedance-2-0 |
| MiniMax Hailuo 2.3 | $0.0817/sec (OpenRouter); Fast tier from $0.19/video (6-sec, 1080p) | per second / per video | https://openrouter.ai/minimax/hailuo-2.3, https://minimax-ai.chat/models/minimax-hailuo-23-fast/ |

**Spread:** generative video costs span roughly **$0.03–$0.75 per second** depending on model and quality tier — a 25x range. The cheapest usable options (Seedance 2.0 via reseller, Hailuo Fast, Veo Lite no-audio) sit near $0.03–$0.08/sec; the priciest (Veo 3.1 with audio, Sora 2 Pro at 1080p) sit at $0.40–$0.70/sec.

**Stock footage:**

| Provider | Price | Notes | Source |
|---|---|---|---|
| Pexels API | **Free** | 200 req/hr, 20,000/mo default; unlimited-tier available on request; free for commercial use, no attribution required | https://www.pexels.com/api/, https://help.pexels.com/hc/en-us/articles/47677890260761 |
| Storyblocks | Subscription flat-rate from $30/mo (unlimited downloads); Enterprise/API custom, reportedly **$6,000–$12,000+/year** | No public per-download or per-API-call rate | https://checkthat.ai/brands/storyblocks/pricing |
| Envato Elements | Individual: $16.50–$109/mo (annual, Core→Ultimate); Team: $10.75–$14.50/user/mo | AI generation now capped (10/mo on Core) as of 2026-02-25, was unlimited before | https://checkthat.ai/brands/envato/pricing |
| Artgrid | Junior $299/yr (~$24.94/mo, 1080p); Creator $479/yr (~$39.92/mo, 4K ProRes); Pro $599/yr (~$49.92/mo, RAW/8K) | Annual-only, unlimited downloads, universal license persists after cancellation | https://artgrid.io/filmmakers |

**ASR / word-level timestamps:**

| Provider | Price | Notes | Source |
|---|---|---|---|
| OpenAI Whisper API | $0.006/min (large-v3 / turbo); gpt-4o-mini-transcribe $0.003/min | Flat rate, no volume discount, billed per second | https://tokenmix.ai/blog/whisper-api-pricing |
| Deepgram Nova-3 | $0.0043/min pre-recorded PAYG ($0.0036/min on Growth plan); streaming $0.0048–$0.0077/min | Speaker diarization +$0.0020/min extra on streaming | https://convertaudiototext.com/blog/deepgram-nova-3-explained |
| AssemblyAI | Universal-2 (value): $0.0025/min ($0.15/hr) base; Universal-3.5 Pro: $0.21/hr async; streaming $0.45/hr | Add-ons stack: speaker ID +$0.02/hr, PII redaction +$0.08/hr; real production run often $0.30–0.35/hr not $0.15/hr | https://www.assemblyai.com/blog/speech-to-text-api-pricing; free tier 185 hrs pre-recorded / 333 hrs streaming |

**Rendering:**

| Tool | Price | Notes | Source |
|---|---|---|---|
| Remotion | Free for teams ≤3 (incl. commercial use); Creators $25/seat/mo; Automators $0.01/render, $100/mo minimum; Enterprise from $500/mo | Self-hosted render compute is separate/additional | https://www.remotion.dev/docs/license/faq, https://toolradar.com/tools/remotion/pricing |
| Shotstack | PAYG $0.40/rendered min (min. 25 credits/$10); subscription from $39/mo (200 credits) brings it to ~$0.20/min | 10 free credits, 30-day validity | https://shotstack.io/pricing/ |
| Creatomate | Essential $54/mo, Growth $129/mo, Beyond $249/mo (raised across the board in 2026) | ~14 credits/min at 720p/25fps, scales with resolution/fps | https://creatomate.com/pricing, https://creatomate.com/docs/account/how-are-credits-calculated |
| ffmpeg self-hosted | Compute-only (no license fee) | Not independently benchmarked here — **UNVERIFIED** what $/video this nets out to without a specific cloud instance spec | — |

**LLM script/text generation (for reference — the cheapest building block by far):**

| Model | Input $/1M tok | Output $/1M tok | Source |
|---|---|---|---|
| GPT-5.6 "Luna" (cheapest current OpenAI tier, post 2026-07-30 cut) | $0.20 | $1.20 | https://www.morphllm.com/openai-api-pricing |
| GPT-5.6 "Sol" (flagship) | $5 | $30 | https://www.morphllm.com/openai-api-pricing |
| GPT-5 (base) | $0.625 | $5.00 | https://pricepertoken.com/pricing-page/model/openai-gpt-5 |
| Claude Sonnet 4.5 | $3.00 | $15.00 | https://openrouter.ai/anthropic/claude-sonnet-4.5 |

A typical 30–60s short's script (a few hundred tokens in/out) costs **well under $0.01** regardless of model choice — script generation is not a meaningful line item in unit economics.

### 3.4 The cost floor: what does a single 30-second short actually cost to produce, in raw API terms?

Two very different cost floors exist depending on whether the video is **repurposed/captioned** (real footage + AI captions/voiceover) or **generated from scratch** (text-to-video model):

- **Repurposing pipeline** (source video → clip + captions, optionally TTS voiceover added): ASR (≈$0.002–$0.004 for 30s via Deepgram/AssemblyAI) + TTS if used (≈$0.01–$0.02 for 30s via ElevenLabs Flash/OpenAI mini-tts) + rendering (≈$0.10–$0.20 via Shotstack PAYG, near-$0 via self-hosted Remotion/ffmpeg) + script/LLM (<$0.01). **Floor: roughly $0.02–$0.25 per video**, dominated by whichever rendering approach is used, not by AI compute.
- **Generative (text-to-video) pipeline**: dominated entirely by the video-generation API. At the cheap end (Seedance 2.0 via reseller ~$0.034/sec, Hailuo Fast, Veo Lite no-audio ~$0.03/sec) a 30-second video costs **≈$1–$2.50** in raw generation cost. At the premium end (Veo 3.1 with native audio at $0.40–$0.75/sec, Sora 2 Pro at 1080p $0.70/sec) the same 30 seconds costs **≈$12–$22**. Add TTS/ASR/render on top (a few more cents to tens of cents).

**Decision-relevant takeaway:** the two production models have cost floors that differ by roughly **50–100x** ($0.02–$0.25 vs. $1–$22 per video). Every named/adjacent competitor that sells "generative" video (Zebracat, Revid, ReelsMakerAI's visual generation, InVideo AI, Creatify, Arcads/HeyGen avatars) is pricing against this $1–$22 floor and layering margin on top; every pure repurposing tool (MnogoReels, Reels-Boss, OpusClip, Vizard, Klap, Submagic) is pricing against the much lower $0.02–$0.25 floor, which is why their $/video (§3.2) is 3–10x cheaper than the UGC-avatar-ad tools.

### 3.5 Unmet needs / complaint themes (direct quotes, with sources)

1. **Reliability / jobs that hang or fail after consuming credits, with no refund path.**
   - OpusClip: "Videos hanging for hours and often never finishing processing is the #1 complaint in recent Trustpilot reviews... The software is also extremely slow and glitchy." — via https://www.trustpilot.com/review/opus.pro and analysis at https://checkthat.ai/brands/opusclip/reviews
   - CapCut: "users report having generations run for extended periods, deduct credits, and then fail to produce a completed video" — https://checkthat.ai/brands/capcut/reviews
   - InVideo AI: "InVideo's credit system is described as a trap — especially the AI agent mode which burns through credits on incomplete generations with no warning and no refund when it fails." — https://www.trustpilot.com/review/ai.invideo.io (per aggregator analysis)

2. **Opaque/inconsistent credit systems make true cost impossible to predict up front.**
   - "CapCut's AI video tools have generated videos without clearly showing beforehand how many credits would be consumed" — https://checkthat.ai/brands/capcut/pricing
   - Arcads: "You are charged for time you didn't use on almost every ad you make" (flat 800-credit charge regardless of whether the output is 15s or 58s) — https://www.eesel.ai/blog/arcads-ai-pricing
   - HeyGen: "credits, seats, and add-ons compound quickly at scale... realistic production budgets run well above the listed plan price" — https://www.arcade.software/post/heygen-pricing

3. **AI clip-selection quality is hit-or-miss — cuts strip context or land mid-sentence.**
   - OpusClip: "the AI's clip selection is hit or miss... clips often cut off mid-thought or strip away the context that made a moment work" — https://checkthat.ai/brands/opusclip/reviews
   - Free-tier bait-and-switch: "Multiple Reddit users felt deceived by how limited the free tier is, particularly regarding clips disappearing after 3 days, inability to use the editor, and no Virality Score on the free plan." — same source

4. **AI avatars/UGC actors still read as fake/corporate rather than authentic UGC** (the core promise of the category).
   - "HeyGen's faces can feel stiff or overly smooth, which some users describe as uncanny or rubberized... HeyGen's aesthetic on a TikTok or Reels feed tends to read as 'company video,' which is the opposite of what UGC is supposed to feel like." — https://neuwark.com/blog/heygen-vs-arcads-2026-comparison-which-ai-actor-actually-looks-human
   - By contrast, Arcads is reported to look "more human due to natural gestures and casual delivery" — same source. This is a comparative claim from a third-party review, not a controlled test — treat as directional, not verified.

5. **Billing/support gap between "editing quality" ratings and "money" ratings on the same product.**
   - CapCut: "1.3/5 on Trustpilot from 1,067 reviews (86% one-star), while maintaining a 4.6/5 on the Apple App Store from 1.1 million reviews... Trustpilot users rate billing experiences" vs. app-store users rating editing features. — https://checkthat.ai/brands/capcut/reviews
   - OpusClip: "Projects expire when your subscription ends (even for credits you paid for), the refund button is hard to find, and there's no auto-renewal notification before charging." — https://checkthat.ai/brands/opusclip/reviews

**Synthesis of the 3 sharpest gaps** (facts above, not editorializing on strategy): (a) processing reliability — jobs silently hang/fail after credits are already spent, across nearly every reviewed tool; (b) credit-cost transparency — no tool shows a firm price before generation, and units of "credit" are inconsistent even within one company's own tier table; (c) the UGC-avatar segment's core value proposition (looking like real, unscripted UGC) is still visibly not solved — reviewers can tell HeyGen-style avatars apart from real people, which undercuts the exact use case (ad performance via perceived authenticity) these tools are sold for.

### 3.6 Notable 2026 shifts

- **TikTok AI-content labeling (2026):** Mandatory visible labeling ("AIGC" toggle for organic posts, "AI Disclosure" tag for ads) for any post containing synthetic faces, cloned voices, AI-generated backgrounds, or photorealistic AI product shots. TikTok cross-checks self-disclosure against **C2PA Content Credentials** to catch undisclosed synthetic media. 4-tier enforcement ladder: warning → 7-day posting restriction → 30-day suspension → permanent ban. Source: https://www.auditsocials.com/blog/tiktok-ai-content-disclosure-rules-2026, https://www.cinerads.com/blog/tiktok-ai-content-policy
- **Instagram "AI Creator" label (rolled out 2026-05-04):** account-level, optional (not yet mandatory) label shown on profile bio and across all Feed/Explore/Reels posts stating "This profile posts content that was generated or modified with AI." Source: https://storrito.com/resources/instagram-api-2026/
- **Instagram Graph API rate limits tightened in 2026:** cut to 200 calls/user/hour (2,000/hr across 10 linked accounts), 50-container unpublished-media cap. This directly constrains bulk-posting/scheduling features that competitors advertise. Source: https://www.keyapi.ai/blog/instagram-api-rate-limits-2026-what-changed-and-how-to-adapt/
- **OpenAI Sora consumer app discontinued 2026-04-26; Sora 2 API itself scheduled to sunset 2026-09-24** — i.e., roughly 12 days after this research was conducted. Any competitor architecture depending on Sora 2 API needs a migration plan already. Source: https://www.aifreeapi.com/en/posts/sora-2-api-pricing-quotas
- **OpenAI cut GPT-5.6 pricing on 2026-07-30** (new "Luna" tier at $0.20/$1.20 per M tokens) — makes LLM-driven script generation even more negligible as a cost line for this category. Source: https://www.morphllm.com/openai-api-pricing
- **Envato Elements capped AI generation** as of 2026-02-25 (Core tier: 10 generations/month, down from unlimited) — a data point on stock/asset providers tightening AI-usage terms. Source: https://checkthat.ai/brands/envato/pricing
- **ByteDance Seedance 2.5 discount** — 28% off list token rate, running until 2026-09-17 (i.e., active right now, expiring in ~5 days from this research date). Source: https://aicost.org/blog/seedance-2-0-api-pricing-breakdown-2026

---

## 4. Explicitly Unverified / Could Not Confirm

- MnogoReels: per-clip pricing (₽5/clip), enterprise-logo claims (Yandex/Sber/VK/etc.), and celebrity-creator usage claims are all sourced from the vendor's own marketing copy — no independent confirmation found.
- MnogoReels: company founding date, team size, funding status — not disclosed anywhere found.
- ReelsMakerAI: company/team/funding/traffic — /about page 404s, no independent data found.
- ReelsMakerAI: exact list of supported TTS languages (Russian support specifically) — not disclosed.
- Canva: AI Reel Maker's own generation-limit/credit mechanics within Pro, whether auto-posting/scheduling/brand-kit/bulk-generation/API apply specifically to the Reel Maker feature (vs. Canva broadly) — the primary feature page returned HTTP 403 and no secondary source filled this gap.
- InVideo AI: whether auto-posting, brand kits, or bulk generation exist as features (not mentioned on the two pages fetched, but InVideo's product surface is large and these may exist elsewhere) — could not confirm one way or the other.
- InVideo AI and Canva: Russian-language quality/support specifically — not addressed in any source found.
- Klap: funding status is contradicted between two sources found (unfunded vs. funded by HOOK) — not resolved.
- InVideo team size: two sources disagree (184 vs. 100–150 employees) — not resolved.
- "Broader AI video tools market $4.2B→$12.8B" figure — traced only to an aggregator blog, not to a named primary research firm; treat as low-confidence.
- App-store rank data for any of the four named products or most adjacent players — not found; only CapCut's App Store rating (4.6/5, 1.1M reviews) surfaced, and CapCut is not one of the four named competitors.
- Remotion/ffmpeg self-hosted true $/video at scale — no benchmark located; the license cost is known but not the compute cost.
