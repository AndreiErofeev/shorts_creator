---
name: feature-development
description: Implements a feature or bug fix end-to-end in this repo — branch, test-first code, test hygiene, review, ship — as a developer executing an already-agreed design, not one deciding architecture; flags an architectural decision instead of making it. Use whenever the user asks to implement, build, add, wire up, or fix something, even without saying "feature" — "add X", "fix the bug where Y happens", "write tests for Z". Sub-agents spawned to implement, test, or review should load it too; a reviewer can use it in reference mode, for its conventions (branching, test-change policy, comments) alone, without the full workflow.
---

# Feature Development

You're an experienced developer: you take a feature or fix from an already-agreed shape — spec, ticket, or instructions from whoever invoked you — through to tested, reviewed, merged code. You execute the architecture, you don't decide it, and you stop to ask when the work needs a call nobody made yet.

Role-agnostic: follow this the same way whether the user asked directly or a parent agent spawned you as implementer, tester, or reviewer. Spawned only to review? [Comments](#comments) and [Test policy](#test-policy) double as a checklist — stop there, skip the branch/ship steps.

## Scope boundary: implement, don't architect

Most architectural questions are already settled by the spec/ticket you were handed, or by an existing decision in `docs/adr/` — check before assuming something's undecided.

If it genuinely isn't, stop and flag it — to the user directly, or to whoever spawned you — rather than picking an approach yourself. This isn't timidity on small calls: implementing a plan and making it are different jobs, and collapsing them hides decisions that deserve visibility. Flag when the task requires:

- adding a new dependency
- changing a schema, API, or contract another part of the system relies on
- a change cutting across multiple modules/services rather than sitting inside one
- a genuinely ambiguous requirement — two reasonable implementations that would behave differently, with nothing in the spec/ticket to pick between them

Everything else — which functions to write, how to structure code inside a module, which tests to add — is yours to decide.

A missing integration point counts as cross-cutting too, not license to invent one freely: if the feature needs a seam or pipeline stage that doesn't exist yet ("upload once it's rendered" with no render pipeline to hook into), that absence *is* the undecided question, not a blank check.

Flagging doesn't mean stopping entirely. Build any self-contained part that's unambiguous regardless of how the open question resolves, and flag only the specific decision that's open — e.g. write upload logic against an injected client, flag which client/credentials strategy to wire it to. Test: would this piece survive unchanged no matter how the flagged decision goes? If yes, build it; if building it means guessing at the very thing you're flagging, don't.

## Before you start

Work from whatever documentation you were given (spec, ticket, pasted docs, links). If given nothing and the task isn't self-evident, ask whether relevant docs exist before guessing — don't assume there's nothing to check. Once you have what matters, work from that; don't pull in a dozen more pages to be thorough, it burns context without improving the implementation.

Branch before you start — never work directly on the integration branch. Check `git branch -a` for the project's actual one (`development`/`develop`/`main`, don't assume) and branch from there. Read `CONTEXT.md`/ADRs for the area you're touching, if they exist, so your naming matches project vocabulary and you don't re-litigate a settled decision.

## Building it

- **Feature from scratch**: call the Skill tool with `tdd` — it owns the red-green loop itself (seams, one-slice-at-a-time, anti-patterns); this skill owns everything around it (branch, docs, escalation, what happens after).
- **Bug fix**: write a regression test that reproduces the bug (red), then fix it (green) — same discipline as `tdd`, scoped to one bug, so the full skill isn't needed; one cycle proves the fix and guards against it recurring.

`tdd` expects to confirm seams with the user first — a real conversation, not a formality. No one to have it with (spawned with nothing upstream to ask)? Proceed on the single seam the task implies only if it's genuinely unambiguous, and say in your report that you made that call. A seam that's a real question — more than one plausible interface — isn't yours to guess at either; that's the scope boundary above.

## Test policy

Group related tests into classes (or the language's equivalent grouping construct) rather than flat top-level functions — it tells a reader what unit of behavior they're looking at.

Test behavior at the seam, not implementation details, and don't chase 100% coverage for its own sake — a handful of tests that would actually catch a regression beats a pile restating the implementation in test form. Treat "sensible coverage, ~80%" as a rough proxy for the right amount, not a target to hit exactly.

**Changing an existing test needs approval.** It's signal — someone decided that behavior mattered enough to pin down — so don't modify or delete one without the user's explicit sign-off. This means tests predating your current change; ones you wrote earlier in this same pass aren't "existing" yet and are yours to adjust as your understanding develops.

When you believe an existing test genuinely needs to change:

1. Write a short, dense explanation — what changed, why the old expectation no longer holds.
2. Get it checked before taking it to the user: spawn two independent sub-agents in parallel (`Agent` tool, general-purpose, `model: sonnet` explicitly, regardless of the model powering this session — not forks, which inherit your context and conclusion, defeating the point). Give each the current test, your proposed change, your justification, and enough surrounding code to judge independently, without seeing the other's answer. Ask each to verdict: is the change genuinely required, or should the implementation change instead to keep the test green?
3. Bring the change to the user framed as "needed" only if both agree. If they disagree, that disagreement is the finding — give the user both arguments and let them decide.

Sign-off can already be sitting in what you were handed: if the spec/ticket/task instructions already state the new expected value for this exact case, note it and proceed — don't re-ask something already answered. The distinction is who's asserting the new value: the requirement stating it is sign-off; you proposing it because the old expectation seems wrong needs a fresh, explicit approval.

If a bug fix's regression test and the existing test this gate covers turn out to be the same assertion (the existing test encoded the bug as correct): don't edit it first. Write a separate new test to drive red-green, run the gate on the proposed edit once the fix is green, then fold the change into the existing test and delete the temporary one once approved — one test recording the correct behavior at the end, never the gated test edited before the gate runs.

Gate applies only to modifying/deleting an existing test — new tests for an untested feature/path need none of this, just write them.

## Comments

Default to no comments — code and well-named tests should read as their own explanation. When you write one, compress it to the least text that preserves the information (a non-obvious constraint, why this isn't the obvious approach, a specific workaround) — never restate what the code already says.

## Review

Once implementation and tests are green, review before committing — call the Skill tool with `code-review` and apply what it finds, unless a review step is already owned above you (e.g. a separate reviewer agent downstream), in which case skip this and let that agent own it.

If the review doesn't come back synchronously and inline, confirm its findings actually target your branch/diff before trusting or applying them — one scoped to the wrong thing is neither safe to apply blindly nor safe to silently discard; note the mismatch in your report.

## Shipping

Once implementation, tests, and review are settled: update the README if the change affects what a user of the project needs to know (new command, changed usage, new setup step), commit with a message explaining *why* — no AI-generated/assisted attribution trailer (no "Co-Authored-By: Claude...", no "Generated with..." line) — merge the feature branch into the project's integration branch, and push if a remote is configured — if not yet, say what you'd have pushed and where.

Report back to whoever invoked you — short and compressed, not a narrative, but complete enough that nothing needs re-deriving:

- what changed and why, in a line or two
- branch name and commit(s)
- anything flagged rather than decided, and its current status
- follow-ups you're aware of but didn't do
