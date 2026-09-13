# ADR 0004: First rotating-slot feature — hook/title text

Status: Accepted (2026-09-13) · Ticket: KAN-19 · Supersedes the option list in KAN-19's description

## Decision

**Hook/title text is the one rotating-slot feature in the MVP.** Music and translated subtitles do not ship.

Flags are stored as a **string-keyed set**, not a typed enum or boolean columns, shipping with exactly one recognized name: `hooks`. Rotating the slot is then a config change, not a migration — which is what makes "rotating" mean anything. The two unshipped names appear nowhere: not in the creator UI, not in the admin panel.

## Context

Decided RU-first for the first tester cohort (the language slice of KAN-18; its persona half stays open). **Amended 2026-09-13:** KAN-18 closed with no segment filter — all formats, RU *and* EN at MVP, DE/ES in iteration 2. RU-first survives only as an invite-list order. Constraints: solo founder plus agents, 8–10 weeks to testers.

## Why hooks

- **ADR 0003 already built most of it.** Candidate persists a `title`; the flag gates only *rendering*. Unbuilt: one ASS layer on a re-encode that already happens, an admin toggle, a UI row.
- **Parity in the market being entered.** MnogoReels' claimed edge over Reels-Boss is its "AI HOOKS" library (`competitor-teardown.md` §2).
- **Patches a known engine defect.** The prototype's residual failure mode was dangling references at clip start (KAN-13); an overlay supplies context the first two seconds of audio don't.
- No new vendor, no new legal surface, no new eval dimension.

Accepted weakness: hooks are parity, not a wedge (InVideo ships 8+ hook templates). Overlay-text quality is unmeasured — KAN-12's rubric scores the *clip's* hook, not generated title text.

## Why not translated subtitles

The ticket assumed translation was "nearly free once transcripts exist." It is not:

- **Karaoke timings do not survive translation.** All three MVP caption styles are word-timed `\k`/`\kf`/`\K` ASS tags driven by word-level ASR timestamps (`worker-video-components.md` §62). A translated line has different word count and order, and there is no target-language audio to align against. Translated captions therefore either drop the highlight (a visually different product from the three styles) or get crude proportional time-spreading. That is a real feature, not a transcript re-pass.
- Per-language font/fontconfig coverage in the container is an untested risk the same research flags.
- Translation quality has no dimension in the KAN-12 rubric — shipping it means shipping unmeasured output to testers.
- Submagic already ships 48-language captions: table stakes in EN. (**Corrected 2026-09-13:** the clause "and EN is not the launch market" is now false — KAN-18 put EN in the MVP. The rejection stands on the karaoke-timing finding above, which is technical and market-independent; if anything, EN parity strengthens the case for revisiting KAN-42 once the timing cost is paid.)

Moved to iteration 2 under KAN-6 with the timing finding attached.

## Why not music

Already parked before this ticket: the map's out-of-scope list, `legal-mvp-scope.md` §7 (music licensing explicitly outside the MVP legal pass), and spike KAN-29. KAN-19's option list simply predated them. Additional ground: burned-in music in a Clip the *user* downloads and publishes puts the licensing chain through us, which a Rights Attestation does not cover the way it covers Source Video.

## Shape of the feature

- **Text**: the Candidate's stored `title`, prefilled and **editable inline** before Render, under the per-row "adjust" control from KAN-15. Guided default, one suggested action.
- **Own ASS layer, not a fourth Caption Style.** It composes with any of the three styles; folding it in would make the style set combinatorial.
- **Configurable, not hard-coded**: placement, duration, font, size, colour. Defaults — upper third, first 2–3 s of the Clip.
- **Free of Credits.** It rides on Render, which is never charged (CONTEXT.md).
- **Gates creation, not viewing** (KAN-14). Titles keep being generated and stored when the flag is off (ADR 0003).
- Title language follows the ASR-detected source language, passed explicitly to the prompt and overridable (ADR 0003 — a prototype run titled an English video in Portuguese without it).

## When the slot rotates

Reviewed once, at the end of the tester phase, against two signals: **flag adoption** (share of flagged testers who leave it on after first use) and whether flagged Clips move the rubric's blind "would post" 1–5 score. Weak on both → rotate to translated subtitles, its karaoke-timing cost now known and budgeted.

## Consequences

- The MVP ships one extra, not three. Feature-flag machinery stays trivial.
- Adding the second name later touches config and a render branch, no schema change.
- Renders under the flag cost marginally more CPU — a second ASS layer on an unavoidable re-encode, well inside the ~60 CPU-s/min burn-in estimate.
- Overlay-text quality is unmeasured at ship. If it matters before testers, it needs a rubric dimension, which KAN-12 does not currently have.
