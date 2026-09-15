# ASR provider bake-off — KAN-38

Research date **2026-09-13**. Extends `asr-llm-options.md` (KAN-8); supersedes its ASR shortlist. Every price/limit/term re-verified live on this date against the vendor's own page or API — nothing carried over from KAN-8 or from model knowledge. Quality numbers are **measured here** (54 live transcriptions, $0.13), not vendor-claimed. Decision context: ADR-0003 (ASR deliberately unpinned, provider interface), ADR-0002 (AWS `eu-central-1`, CPU-only Fargate, **no GPU**).

**Headline:** the aggregator route the ticket hoped for (`OpenRouter-style, provider = config switch`) **works for evaluation and fails for production** — OpenRouter's transcription endpoint silently ignores provider routing, so the non-training hard requirement cannot be enforced or even observed (§3, proven by control experiment). Switchability is real, but it comes from the **OpenAI `/v1/audio/transcriptions` wire format** being a de-facto standard across direct vendors, not from an aggregator. Recommended default **Groq `whisper-large-v3` ($0.111/source hour)**, fallback **Deepgram Nova-3 direct ($0.258)** — §6.

**Decision (2026-09-14, founder):** shipped **DeepInfra `whisper-large-v3` at $0.027/source hour** — §6's *"if cost dominates"* option rather than its headline recommendation. Identical model and identical measured deployment; the trade knowingly accepted was contract strength, chased by KAN-46, with Groq as the one-line fallback if written terms didn't come. **KAN-46 closed 2026-09-16 and corrected this memo: §5's DeepInfra row was wrong.** DeepInfra published a full Terms of Service on **2026-08-17** — a month before this research — carrying contractual non-training *and* default Zero Data Retention; §5 below read only `/privacy` and never opened `/terms`. The Internet Archive snapshot of 2026-09-09 confirms the clauses predate this pass. DeepInfra stands, at $0.027. See §5's corrected row and §7. ADR: `docs/adr/0003-cutting-engine-components.md`.

---

## 1. Method

Windows: rubric protocol (`docs/eval/rubric.md`) — 3 random 60 s windows per language, seed 38, ≥120 s apart, first/last 90 s excluded. RU = `ru-afd` (`<video-id>`) @ 210/780/960 s; EN = `en-iphone` (`<video-id>`) @ 120/420/660 s. Audio reused from the KAN-13 prototype cache (16 kHz mono → 64 kbps mp3). All 21 OpenRouter transcription models screened; the 9 that return word timestamps ran all 6 windows with `language` pinned.

**WER caveat — read before using these numbers.** The rubric assumes a human judge; no human-verified reference transcript exists, and I cannot listen to audio. So the reference is a **family-weighted ROVER consensus** across the 9 systems (Whisper's 3 variants and Qwen's 2 each share one vote, so correlated families cannot dominate). This measures **disagreement with the majority, not truth**: where every system makes the same error it scores as correct, so these values are a **lower bound on true WER** and are reliable for *ranking* systems, not for asserting the rubric's ≤15 % RU / ≤10 % EN gate has been cleared. The founder's ear-check on these same 6 windows still has to happen before the gate is claimed to pass.

Second column excludes numerals and number-words. Reason: the single largest source of "error" was **inverse text normalization convention, not transcription** — on `ru-780` Deepgram writes `двух миллионов ста двадцати тысяч` where Whisper writes `2 миллионов 120 тысяч`. Both heard it correctly; raw WER punished Deepgram for 8 percentage points of formatting. The numerals-excluded column is the fairer content-accuracy read.

## 2. Hard-requirement screen (measured)

| Requirement | Result |
|---|---|
| Word-level timestamps | **12 of 21** OpenRouter transcription models reject `verbose_json` outright (`"The selected model does not support response_format \"verbose_json\""`) → no word timestamps → fail. Rejected: `google/chirp-3`, `openai/gpt-4o-transcribe`, `gpt-4o-mini-transcribe`, `gpt-transcribe`, `nvidia/parakeet-tdt-0.6b-v3`, `nvidia/nemotron-3.5-asr-*`, `mistralai/voxtral-{small-24b,mini-3b,mini-transcribe}`, `qwen/qwen3-asr-flash`, `microsoft/mai-transcribe-1.5`, `meta/muse-voice-transcribe-1.0`. Several (Chirp 3, Parakeet, Voxtral) **do** support timestamps on their own APIs — this is an OpenRouter-layer gap, not a model limit. |
| Non-training, contractually | Enforceable **only on direct vendors**. Not enforceable through OpenRouter — §3. |
| 3 h / 5 GB | No candidate takes a 3 h file through OpenRouter (25 MB multipart cap, 60 s processing timeout). Deepgram (2 GB + callback) and Azure take it natively; Groq caps at 100 MB. Moot in practice: ADR-0003 already splits >60 min into 30-min chunks. |

## 3. The aggregator finding (why OpenRouter is not the production route)

OpenRouter launched `POST /api/v1/audio/transcriptions` on 2026-07-22; it is OpenAI-compatible, returns real word timestamps, and reports true per-request cost in `usage.cost`. It is an excellent evaluation harness. It cannot carry this product's data posture:

1. **Provider routing is silently ignored on the audio endpoint.** `provider:{only:["groq"]}` still billed DeepInfra's price ($0.00045/60 s, not Groq's $0.111/hr); `provider:{zdr:true}`, `{data_collection:"deny"}` and `{allow_fallbacks:false}` all no-op. A **bogus** provider name (`only:["definitely-not-a-provider"]`) returned **200 OK**.
   *Control, same key, same block, `/chat/completions`:* `only:["groq"]` routed to Groq (`provider:"Groq"`, cost changed) and the bogus name returned **404 "No allowed providers are available"**. The parameter works on chat and is dropped on audio.
2. **The provider is not disclosed.** Transcription responses carry no `provider` field, so you cannot even log which company received a user's audio.
3. **Provider-specific parameters are dropped.** `diarize`, `mip_opt_out`, and a nested `provider:{deepgram:{…}}` block all returned 200 and changed nothing — `deepgram/nova-3` never returned a `speaker` key. So through OpenRouter you get **no diarization at all**, and **cannot set Deepgram's training opt-out**, which is the exact risk KAN-11 §4 flagged.
4. The account-level privacy toggle (`openrouter.ai/settings/privacy`) is the only remaining lever, is unverifiable per request, and OpenRouter states it "has no bearing on OpenRouter's own policies and what we do with your prompts."

The same probe found the aggregator's own pricing field is **the provider's native unit, unnormalized** — `deepgram/nova-3: 0.0043` is per *minute*, `openai/whisper-large-v3: 0.0000075` per *second*, Groq's `0.111` per *hour*. A cost model built by reading that field without measuring will be wrong by up to 60×. All costs below were read from `usage.cost` on real calls.

## 4. Measured results — the 9 models with word timestamps

Cost = measured `usage.cost` × 60. Zero-len = share of words whose timestamp has zero or negative duration (unusable for word snapping). Gaps = silence gaps >0.3 s exposed between word timestamps across 3 windows — ADR-0003's **pause-snap guard is free only if these exist**.

| Model (OpenRouter route) | $/src hr | RU WER raw / no-num | EN WER raw / no-num | Zero-len | Gaps RU/EN | Verdict |
|---|---|---|---|---|---|---|
| `openai/whisper-large-v3-turbo` (DeepInfra) | **0.012** | 9.1 / 8.3 | 1.7 / 1.8 | 0.1 % | 5 / 19 | cheapest clean option; weakest RU of the viable set |
| `qwen/qwen3-asr-0.6b` | 0.012 | 7.0 / 6.2 | 2.5 / 2.7 | **12.5 %** | 70 / 79 | timestamps unusable |
| `openai/whisper-large-v3` (DeepInfra) | **0.027** | 7.0 / 6.3 | 1.6 / 1.3 | 0.1 % | 8 / 28 | best cost/quality/integrity balance |
| `qwen/qwen3-asr-1.7b` | 0.027 | 4.3 / **4.1** | 0.7 / **1.1** | **13.3 %** | 70 / 88 | best raw accuracy, timestamps unusable |
| `microsoft/mai-transcribe-2` (Azure) | 0.100 | 5.0 / 3.6 | 1.1 / 1.2 | **0 %** | 22 / 53 | best all-round; preview-blocked (§5) |
| `x-ai/grok-stt-1.0` | 0.100 | 16.1 / 16.0 | 8.3 / 8.2 | 0 % | 22 / 53 | worst by far; drops 1–3 s of audio per window |
| `deepgram/nova-3` | 0.258 | 8.8 / **4.7** | 5.7 / 3.8 | 0 % | **1 / 7** | strong RU; near-zero pause gaps |
| `openai/whisper-1` (OpenAI) | 0.360 | 4.0 / 3.1 | 1.5 / 1.2 | 3.3 % | 27 / 26 | deprecating 2027-02-26 |
| `fish-audio/transcribe-1` | 0.366 | 2.5 / **2.4** | 0.9 / 1.3 | 3.5 % | 14 / 37 | most accurate RU; 13× the price of whisper-turbo |

Notes that change decisions:

- **Qwen3-ASR is the accuracy leader and is disqualified anyway.** 12–13 % of its words carry `start == end` (the first word of every window is literally `{"start":0,"end":0}`); its timings are chained rather than force-aligned. ADR-0003's word snap + 0.15 s pad has nothing to snap to on those words.
- **Deepgram exposes almost no silence.** 1 gap >0.3 s across 3 RU windows, vs 8 for Whisper and 22 for MAI: its word timings are contiguous. Choosing Deepgram effectively **deletes the pause-snap guard** from ADR-0003's guard chain (the guard still runs, it just finds nothing), leaving word-snap + duration clamp + overlap dedupe as the boundary logic.
- **Deepgram is a much better RU engine than raw WER suggests** — 8.8 → 4.7 once spelled-out numbers stop counting as errors. KAN-8 was not wrong about its RU quality.
- **Whisper's RU weakness reproduces, mildly.** KAN-8 §1.2 had stock large-v3 at 13–19 % on RU benchmarks; here it is mid-pack and turbo is clearly the weakest viable option on RU while being fine on EN. If RU is the priority market, turbo's $0.012 is a false economy.
- **ADR-0003's premise that "Russian ASR has no punctuation" does not hold.** All 9 return punctuated Russian (12–18 marks/100 words), matching the prototype's own transcript (14.9/100 w). The verbatim-quote schema is still fine — it just isn't uniquely justified by absent punctuation.

## 5. Direct vendors — verified terms, limits and non-training configuration

Only the direct route can satisfy requirement 2. **"Non-training config" is the exact thing to set.**

| Vendor / model | $/src hr | Word ts | Diarization | 3 h path | Non-training configuration | Blocking caveat |
|---|---|---|---|---|---|---|
| **Groq `whisper-large-v3`** | **0.111** | yes (`timestamp_granularities:["word"]`) | no | 100 MB dev tier → chunk | **Contractual by default** — Services Agreement §4.2: *"Groq is not permitted to use Inputs or Outputs for training or fine-tuning any AI Model Services or other models, unless explicitly granted permission or instructed by Customer."* Optional ZDR toggle in Console for eligible customers. **No per-request flag needed.** | none material |
| Groq `whisper-large-v3-turbo` | 0.040 | yes | no | same | same §4.2 | weakest RU of viable set (8.3) |
| **Deepgram Nova-3** | **0.258** | yes | **yes, free on batch** | 2 GB + callback URL (native) | `mip_opt_out=true` **as a query parameter on every request**; opted-out data "retained only for the duration necessary to process the request". Hard-code it in the client, never per-call. | Deepgram's own doc calls the program *"voluntary"*, contradicting KAN-8's "opt-out, not opt-in" reading. Resolve contractually before launch; assume opt-out and set the flag regardless. |
| DeepInfra `whisper-large-v3` | **0.027** | yes | no | 25 MB via OpenAI shape → chunk | **Corrected by KAN-46.** ToS (mod. 2026-08-17) §7(b): *"will not use Customer Data to train, fine-tune, or otherwise improve any model"* **and** *"will not retain, store, or log any Customer Data … beyond the period strictly necessary to process and return the applicable request"* (**Zero Data Retention, default**). §5(a): ZDR *"controls over the Privacy Policy and any other Provider policy, webpage, or documentation"*. Binds self-serve: *"or by accessing or using the Services"*. No per-request flag needed. | **Not** the privacy-policy-only posture this pass reported. Real gap is the **processor chain**: no DPA, no SCCs, US processing, sub-processor list stale at 2024-09-06 (Stripe, AWS, GCP) which §6(a) may change without consent or notice. Do not use the Batch/bulk API — its docs allow longer encrypted on-disk storage. |
| Azure **MAI-Transcribe-2** | 0.100 | yes (`modelOptions.timestamps:"word"`) | yes (`diarization.enabled`) | Fast Transcription REST | Azure Cognitive Services DPA; EU regions incl. West Europe / Germany North (fits ADR-0002's EU posture) | **Public preview — "not recommended for production workloads", no SLA.** Price is promotional to 2026-12-31, permanent price unpublished. **Diarization fails ≥ ~15 min** (HTTP 408/500/503) — useless for 3 h sources. |
| OpenAI `whisper-1` | 0.360 | yes | no | 25 MB → chunk | No API training by default since 2023-03-01; ZDR for approved accounts | deprecating **2027-02-26** |
| AssemblyAI Universal-2 / 3.5 Pro | 0.15 / 0.21 (+0.02 diarization) | yes | +$0.02/hr | 5 GB / 10 hr (native) | Opt-out request only, **forward-looking, not retroactive; free-tier accounts cannot opt out at all** | weakest data posture of the set |
| ElevenLabs Scribe v2 | 0.22 | yes | yes | — | not verified this pass | unmeasured here |
| AWS Transcribe (batch) | 0.360 | yes | free | S3-native, in-VPC | AWS DPA; no training on customer content | 13× DeepInfra for no quality evidence; **unmeasured — the `claude-code` IAM user has no `transcribe:*` or `s3:*` permissions** |
| Yandex SpeechKit | — | yes, but **1–2 s error** (vendor-stated) | ≤2 speakers, mono only | — | — | timestamp error alone disqualifies it for clip boundaries (KAN-8) |
| **GigaAM v3** (Sber, MIT, self-host) | ~0 + CPU | yes — added April 2026 | none | self-hosted | full data control | RU-focused; no diarization; owns the inference stack. **But at RTF 0.047 on CPU it is ~2.8 min per source hour — inside ADR-0002's 5.9 min/source-hour bar, so it does not need a GPU tier.** Genuinely revisitable at volume; not an MVP default. |

## 6. Recommendation

**Default: Groq `whisper-large-v3` via its OpenAI-compatible endpoint — $0.111 per source hour.**
It is the only candidate whose non-training guarantee is a **contract clause that is on by default** (§4.2) rather than a per-request flag to remember, a privacy-policy sentence, or an opt-out form. It clears both rubric gates on measured data (RU 6.3, EN 1.3 consensus-WER), has effectively clean word timestamps (0.1 % degenerate) and exposes real silence gaps, so ADR-0003's word-snap and pause-snap guards both work as specified. At 217–228× realtime a 3-hour source transcribes in well under a minute, which keeps ASR off the critical path of the per-Job Fargate task. Being OpenAI-shaped, swapping it is a `base_url` + model-name change.

**Named fallback: Deepgram Nova-3 direct — $0.258 per source hour, `mip_opt_out=true` on every request.**
Take it if RU quality or speaker labels turn out to matter more than 2.3× the ASR line: it measured better on RU than any Whisper variant (4.7), includes diarization free on batch — which is what switches ADR-0003's **speaker-turn guard** on — and its 2 GB + callback path ingests a 3-hour file with no chunking. Cost of taking it: the pause-snap guard goes dark (§4).

**If cost dominates — and this is what shipped (see the decision note at the top):** DeepInfra `whisper-large-v3` is the identical model at **$0.027** — 4× cheaper than Groq for the exact deployment measured in §4 (OpenRouter routes there, which is why the measured cost matched DeepInfra's list price to the cent). The only thing you give up is contract strength. Do **not** take `whisper-large-v3-turbo` at $0.012 to save $0.015/hr if Russian matters.

**Watch, do not ship: Azure MAI-Transcribe-2.** Best all-round measurement in this bake-off — $0.10/hr, RU 3.6 / EN 1.2, zero degenerate timestamps, the richest pause-gap profile of any candidate, EU regions matching ADR-0002. Blocked only by public-preview status, promotional pricing, and diarization that breaks at 15 minutes. Re-run §1 against it at GA; it is the most likely thing to displace the default.

**Rejected as a production route: OpenRouter and every model reachable only through it** (`fish-audio/transcribe-1`, `qwen/qwen3-asr-*`, `x-ai/grok-stt-1.0`) — §3. Keep OpenRouter as the **evaluation harness**: one key, 21 models, true per-call cost, and it is how this bake-off was run for $0.13. ADR-0003 already routes the LLM through OpenRouter with training providers excluded in account settings; that posture does **not** transfer to its audio endpoint, and the ADR should say so.

### For the unit-cost model (KAN-21)

**ASR = $0.027 per source hour** as shipped ($0.081 per 3-hour Source Video). Alternates: $0.111 Groq (fallback), $0.258 Deepgram, $0.040 Groq turbo, $0.100 Azure MAI (promotional).

This **lowers** ADR-0002's assumed ASR line ($0.15 AssemblyAI – $0.31 Deepgram). Per source hour the total moves from **$0.21–0.44 to roughly $0.06–0.10** as shipped (ASR 0.027 + worker 0.02–0.06 + storage 0.004 + LLM 0.005), or ~$0.14–0.18 on the Groq fallback. ASR stops being the dominant line; **worker compute becomes the largest uncertain term**, and the $3–14 URL-import proxy line that used to dwarf everything is gone — KAN-37 settled Import as direct unproxied egress from `eu-central-1`, ~$0.01 in Fargate minutes.

## 7. Open items

- **The rubric's WER gate is not yet honestly cleared** — §1. The 6 windows and 9 transcripts exist; the founder's ear-check on RU is the missing step and is the one thing that could reorder §4's top four. Ticketed as KAN-47.
- Deepgram MIP default (voluntary vs opt-out) needs a contractual answer, not a docs reading — only if the Deepgram fallback is ever taken.
- **Closed:** DeepInfra's posture — KAN-46, 2026-09-16. Non-training and retention are contractual (§5, corrected); the DPA/SCC/sub-processor-notice gap moved to KAN-81's legal block, which gates the first outside invite. **Method lesson for future vendor passes: read `/terms`, not only `/privacy`** — this pass judged a vendor's contract strength from its privacy policy and got it backwards.
- Groq, re-verified 2026-09-16 for the KAN-46 comparison: its DPA (eff. 2025-10-15) **auto-binds on electronic acceptance**, deems the EU SCCs (Modules 2+3) signed, publishes sub-processors at `trust.groq.com/subprocessors` with 15 days' change notice and a right to object, 72-hour breach notice, annual audit, deletion within 180 days. Its §4.2 covers training only; true ZDR is an **optional Console toggle for "eligible customers"**, so on *retention* DeepInfra's default is stronger.
- ElevenLabs Scribe v2 ($0.22/hr, word ts + diarization) and Speechmatics were priced but not measured — both plausibly belong in the §4 table.
- AWS Transcribe unmeasured for lack of IAM permissions; worth one run given it is the only in-VPC option, though $0.36/hr makes it unlikely to win.
- Whether ADR-0003's speaker-turn guard ships is now effectively an ASR-vendor question: Groq → no diarization → guard drops; Deepgram → free diarization → guard ships.

## Appendix — reproducing the measurements

Raw transcripts were not committed (session scratchpad only, now gone). Everything needed to regenerate them is here: the window selection rule, the request shape below, and the scoring method. One re-run costs ~$0.13 and takes about two minutes.

```python
# 60 s windows: seed 38, ≥120 s apart, first/last 90 s excluded
# ffmpeg -ss <off> -t 60 -i audio.wav -ac 1 -ar 16000 -b:a 64k win/<lang>-<off>.mp3
import base64, json, os, urllib.request
KEY = open(os.path.expanduser('~/shorts-eval/.OPENROUTER_API_KEY')).read().strip()
body = {'model': 'openai/whisper-large-v3',
        'input_audio': {'data': base64.b64encode(open(p,'rb').read()).decode(), 'format': 'mp3'},
        'response_format': 'verbose_json', 'language': 'ru',
        'timestamp_granularities': ['word', 'segment']}
r = json.load(urllib.request.urlopen(urllib.request.Request(
    'https://openrouter.ai/api/v1/audio/transcriptions', data=json.dumps(body).encode(),
    headers={'Authorization': f'Bearer {KEY}', 'Content-Type': 'application/json'})))
r['usage']['cost'], len(r['words'])   # true per-call cost; × 60 = $/source hour
```

WER: normalize (lowercase, ё→е, strip punctuation), family-weighted ROVER consensus over the 9 systems (pivot = medoid by mean pairwise WER; one vote per model family), then `difflib` edit distance ÷ reference length. Second column additionally drops digits and RU/EN number-words.

## Sources

All fetched 2026-09-13. OpenRouter [STT docs](https://openrouter.ai/docs/guides/overview/multimodal/stt), [audio API announcement](https://openrouter.ai/blog/announcements/announcing-audio-apis/), [privacy & logging](https://openrouter.ai/docs/features/privacy-and-logging), [ZDR](https://openrouter.ai/docs/guides/features/zdr), plus live `GET /api/v1/models?output_modalities=transcription`, `/models/{id}/endpoints`, `/providers` and the probes in the appendix. [Groq STT docs](https://console.groq.com/docs/speech-to-text), [Groq Services Agreement §4.2 / §11.5](https://console.groq.com/docs/legal/services-agreement), [Groq privacy policy](https://groq.com/privacy-policy/). [DeepInfra whisper-large-v3](https://deepinfra.com/openai/whisper-large-v3), [DeepInfra privacy](https://deepinfra.com/privacy).

**Added 2026-09-16 by KAN-46** (the sources this pass should have read): [DeepInfra Terms of Service](https://deepinfra.com/terms) (mod. 2026-08-17), [Wayback snapshot 2026-09-09](https://web.archive.org/web/20260909150846/https://deepinfra.com/terms) proving the clauses predate this research, [DeepInfra data-privacy docs](https://docs.deepinfra.com/account/data-privacy), [DeepInfra subprocessors](https://docs.deepinfra.com/account/subprocessors) (last updated 2024-09-06), [Groq DPA](https://console.groq.com/docs/legal/customer-data-processing-addendum) (eff. 2025-10-15), [Groq subprocessors](https://trust.groq.com/subprocessors). [Deepgram MIP program](https://developers.deepgram.com/docs/the-deepgram-model-improvement-partnership-program). [AssemblyAI pricing](https://www.assemblyai.com/pricing). [Azure MAI-Transcribe-2](https://learn.microsoft.com/en-us/azure/ai-services/speech-service/mai-transcribe), [Azure Speech pricing](https://azure.microsoft.com/en-us/pricing/details/speech/). [Amazon Transcribe pricing](https://aws.amazon.com/transcribe/pricing/). [ElevenLabs Scribe v2](https://elevenlabs.io/blog/introducing-scribe-v2). [GigaAM word-timestamp PR #51](https://github.com/salute-developers/GigaAM/pull/51), [GigaAM-v3](https://huggingface.co/ai-sage/GigaAM-v3). [Qwen3-ASR](https://github.com/QwenLM/Qwen3-ASR). RU WER baselines and RTF figures carried from `asr-llm-options.md` §1.2–1.3 retain their sources there.
