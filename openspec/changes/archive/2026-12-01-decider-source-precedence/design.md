## Context

`relay-decider-citations` made every reference visible with a path-derived source class. This
change orders them. The owner chose (2026-12-01) authority first, then time, and proposal-only for
delegation-only answers.

## Decisions

**D1 — Level from the source class, plus one mechanical flag.** `source_class` stays path-shaped;
a new class `delegation` is assigned when a reference's resolved path is a configured standing file
AND its normalised quote occurs inside that section's normalised text. This is done in `decide`,
where the standing sections are already read. `LEVEL = {operator:1, taught:2, decision:3,
handoff:4, openspec/bugs/rules/memory/file:5, delegation:6}`.

**D2 — Dating at check time, persisted as metadata only.** `operator_turns_dated` returns
`(text, ts)`; `operator_turns` stays a thin wrapper so every existing caller is unchanged. For a file
excerpt, `locate_quote` gives the line span; `git blame --porcelain -L a,b` (5 s bound) gives
`committer-time` per line; a line whose author is "Not Committed Yet" makes the reference fall back
to mtime. Only an epoch and its origin (`transcript|git|mtime`) are stored — no file content.

**D3 — The exclusion lives beside `exclusion()` and does not touch it.** `delegation_only(answer,
question)` returns the reason or None; the worker combines it with `exclusion()` before `allow()`.
The ender exception is a pattern on the QUESTION text (`anything else`, `van még valami`,
`van még más`, `egyéb teendő`), matching the delegation prompt's own exception.

**D4 — No mechanical contradiction check.** Meaning is not parsed; the model is told the rule and
must abstain with the conflict named. The board's level/date ordering lets the operator see a
lower-level-but-newer citation at a glance.

## Risks / Trade-offs

- [More proposals wait for the operator] → intended; the measured upper bound is 57 of 184 writes.
- [git blame cost] → only checked file references, bounded at 5 s, once per decision.
- [A standing section edited after the decision] → the level was fixed at check time and is stored.
