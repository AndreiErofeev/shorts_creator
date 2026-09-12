# Shorts Creator

A web product that turns one long video into many short vertical clips the owner downloads and publishes themselves. It exists because creators with long-form content need short-form output without hand-editing, and without generating synthetic video.

## Language

### Content

**Source Video**:
A long video a user brings in to be cut. The unit of input and the unit credits are charged against.
_Avoid_: upload, long video, original, file

**Candidate**:
A segment of a Source Video the system proposes as a possible clip, with a score and a reason, awaiting the user's decision.
_Avoid_: suggestion, highlight, moment, draft clip

**Clip**:
A Candidate the user accepted and the system rendered as a standalone short vertical video.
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

**Import**:
Bringing a Source Video in from a link on another platform, as opposed to a direct upload.
_Avoid_: download, fetch, grab

**Analysis**:
The job that transcribes a Source Video and produces its Candidates. The job Credits are charged for.
_Avoid_: processing, generation, AI run

**Render**:
The job that turns one accepted Candidate into one Clip with a chosen Caption Style and crop. Free of Credits.
_Avoid_: export, encode, generate

### Accounts

**Feature Flag**:
A named switch on an account, set by the admin, that turns one rotating-slot feature on for that account.
_Avoid_: toggle, beta flag, entitlement

**Retention Policy**:
The number of days an account keeps Source Videos and the number of days it keeps Clips before they expire.
_Avoid_: storage limit, TTL, expiry setting

### Commerce

**Credit**:
The unit of paid consumption. A user spends Credits to process a Source Video.
_Avoid_: token, minute, point

**Credit Grant**:
Credits an admin adds to a user's balance directly, outside of a purchase.
_Avoid_: bonus, top-up (reserved for purchases), gift

**Invite Link**:
An admin-created link that provisions an account with a Credit Grant, optionally capped and time-limited, used for testing and promotion.
_Avoid_: promo link, test link, trial link, token link
