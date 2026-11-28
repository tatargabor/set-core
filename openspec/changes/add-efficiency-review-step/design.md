## Context

The owner asked (2026-11-28 dictation, relayed over the bus) for an efficiency review
beside the cold readers, built into the framework for every Set and AI+ project. The family
baseline already shipped its side on the same day (devkit 0.25.0): a measured packet per
OpenSpec change and a no-tools GLM reviewer with an explicit Sonnet fallback, whose output
names one proposal and its owner. set-core's side must serve the non-AI+ (set-*) trees,
stay domain-free, and adopt the family's shape rather than invent a parallel one.

State measured on 2026-11-28: set-core has no apply-cycle ledger (the family's packet
depends on one), `set-usage` reports deduplicated totals but no per-model split (the weekly
per-model figures came from a transcript scan, method documented in
`docs/research/token-usage-2026-11-28.md`), and the set-* desk trees already run on GLM by
owner decision (per-project `providers.json` override; no silent provider fallback by
design — the `glm` skill's measured rule).

## Goals / Non-Goals

**Goals**
- The step exists in every set-* tree after the next deploy: a skill carrying the
  procedure, a trigger line in the rule every consumer loads.
- The packet contract aligns field-for-field with the family baseline, generalized so a
  tree without family machinery can still produce it.
- The review is decision-grade: one proposal per run, the number behind it, a named owner,
  and the proposal leaves the tree over the bus when its owner is another project.

**Non-Goals**
- A packet-builder CLI (named follow-up; the family script stays the reference
  implementation until set-core owns the packet).
- Automating the trigger. v1 is an instruction, and compliance is measured, not assumed —
  the same shape as the read-only check-runner pilot.
- Any blocking gate, deployment action, or production step.

## Decisions

- **Skill + rule, not a CLI first.** The review is an agent procedure, like the cold
  readers it complements. The skill carries the exact command per packet field, which keeps
  it runnable without new code; a compiled gatherer earns its place only if compliance and
  field variance prove the need. Alternative rejected: porting the family `.mjs` into
  set-core now — it reads the family's apply-cycle ledger, which set-* trees do not have,
  and importing family domain into the public framework would break the layering.
- **Packet contract mirrored from the family baseline, with optional ledger fields.**
  Field-for-field alignment keeps the two sides comparable and lets a future set-core
  packet tool be called by the devkit without a second vocabulary. Fields whose source a
  plain tree lacks are marked optional rather than approximated from prose — a wrong
  number reads later as a measurement.
- **No-tools reviewer, GLM-first where allowed, explicit fallback.** The family's shape,
  adopted: the reviewer sees only the packet, so the review measures the packet. GLM first
  on GLM-allowed trees (the set-* desks already run it by owner decision); the fallback is
  re-run on the next model and recorded, never silent — the `glm` skill's measured rule.
- **Trigger lives in `templates/core/rules/efficiency.md`, not in the generated OpenSpec
  skills.** The `/opsx:*` skills are rewritten by every CLI upgrade; the rule file is
  framework-owned and already loads in every consumer tree.
- **Retracted before archive: the no-`cd` habit.** The first commit carried it, on a
  reported permission stop read as Claude Code's own Bash check on a compound `cd`-prefixed
  command. An exact replay by the reporting desk re-measured the stop to a devkit
  bash-guard bug (a shell variable holding a value ending in `-publish`); the rule taught
  the wrong cause and was taken back out. The lesson stays: replay the EXACT command before
  writing a rule about its cause — a trimmed replay dropped the variable that fired.
- **Output in `docs/efficiency/`, not in the archived change.** Appending to an archived
  change rewrites history; a dated findings file stays append-only and is findable by
  `set-kb`.

## Risks / Trade-offs

- **Compliance is not a constraint.** An instruction does not run a review; the pilot B
  pattern applies. The first weekly check counts `docs/efficiency/` files against archived
  changes and treats a low ratio as the finding, not as proof the step failed.
- **Token fields are weaker on plain trees.** `set-usage` gives deduplicated totals, not a
  per-model split; per-model attribution needs the transcript scan and is marked
  best-effort. A review that needs the split runs the scan once, or states the gap.
- **Two packet implementations until the follow-up lands.** The family script and the skill
  procedure can drift. Mitigation: the contract names the family script as the reference
  implementation, and the follow-up is one tool both call.
