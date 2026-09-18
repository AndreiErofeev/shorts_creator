# Vidrezo

A web product that turns one long video into many short vertical clips the owner downloads and publishes themselves. It exists because creators with long-form content need short-form output without hand-editing, and without generating synthetic video.

## Language

### Content

**Source Video**:
A long video a user brings in to be cut. The unit of input and the unit Credits are charged against. States: receiving, received, ready, expired, receive failed.
_Avoid_: upload, long video, original, file

**Candidate**:
A segment of a Source Video the system proposes (or the user marks from the transcript) as a possible clip, with a score and a reason. States: proposed, kept, rejected. Has zero or more Clips.
_Avoid_: suggestion, highlight, moment, draft clip, accepted

**Clip**:
The standalone short vertical video one Render produced from a Candidate, carrying the boundaries, Caption Style and crop it used. Outlives its Source Video under its own Retention Policy.
_Avoid_: reel, short, video, output, export

**Logical Boundary**:
A point in a Source Video where a cut does not break a word, sentence, thought, or speaker turn. Candidates start and end only on Logical Boundaries.
_Avoid_: cut point, timestamp

**Rights Attestation**:
The user's recorded confirmation, at upload or import time, that they own or hold the rights to a Source Video.
_Avoid_: consent, disclaimer, checkbox

**Caption Style**:
One of the named visual templates (plain, highlight, boxed) a Clip's burned-in captions are rendered with.
_Avoid_: theme, subtitle template, preset

### Processing

**Job**:
One unit of background work with its own status (queued, running, succeeded, failed) and attempt history. The five kinds are Import, Analysis, Segmentation Re-run, Render and Mail. A Source Video's stage is derived from its latest Job.
_Avoid_: task, process, pipeline run

**Import**:
The Job that brings a Source Video's bytes into custody — finalizing a direct upload or fetching a link from another platform. Never charged.
_Avoid_: download, fetch, grab

**Analysis**:
The Job that transcribes a Source Video and produces its Candidates. The only Job Credits are charged for. A Source Video may have several Analyses (retries); at most one runs at a time.
_Avoid_: processing, generation, AI run

**Segmentation Re-run**:
A free, bounded repeat of the Candidate-finding part of an Analysis on the cached transcript, to get more Candidates or a different Clip length window.
_Avoid_: re-analysis, regenerate

**Render**:
The Job that turns one kept Candidate into one Clip with a chosen Caption Style and crop. Free of Credits; each Render yields a new Clip.
_Avoid_: export, encode, generate

### Accounts

**Feature Flag**:
A named switch from a fixed set (hooks, translation, music), set on an account by the admin, that lets that account create work with one rotating-slot feature. Gates creation, never viewing.
_Avoid_: toggle, beta flag, entitlement

**Retention Policy**:
The number of days an account keeps an analyzed Source Video after it becomes ready, and the number of days it keeps a Clip after render.
_Avoid_: storage limit, TTL, expiry setting

### Commerce

**Credit**:
The unit of paid consumption. One Credit per started source minute, charged when the user confirms an Analysis.
_Avoid_: token, minute, point

**Credit Ledger**:
The append-only history of an account's Credit entries: Charge, Refund, Grant, Adjustment. The balance is their sum and is never negative.
_Avoid_: wallet, transactions, history

**Refund**:
A ledger entry reversing an Analysis Charge, written once per Analysis, automatically on failure or manually by the admin.
_Avoid_: credit back, reversal, compensation

**Credit Grant**:
Credits an admin (or an Invite Link) adds to a user's balance directly, outside of a purchase.
_Avoid_: bonus, top-up (reserved for purchases), gift

**Adjustment**:
An admin's signed correction to a balance with a note, used for anything a Grant or Refund does not cover.
_Avoid_: manual fix, correction

**Invite Link**:
An admin-created onboarding profile (Credit Grant amount, Retention Policy, initial Feature Flags, max uses, expiry). Redeeming it signs in or creates an account; one redemption per account per link.
_Avoid_: promo link, test link, trial link, token link
