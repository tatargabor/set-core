## Context

The question relay already carries a `PermissionRequest` from an agent session to the operator
(`bin/set-hook-permission-relay` → `question_relay.permission()`), posts it as an Allow / Deny
record, and waits while the terminal dialog stays live — whichever side answers first wins. The
auto-answer decider deliberately excludes permission prompts entirely. The owner asked for the
gap between those two to close: most permission blocks on the fleet are the asking machine's own
error or over-caution, confirmed by hand every time.

Two existing pieces are reused rather than rebuilt:

- `fleet/auto_answer.py` already owns the deterministic outward/irreversible pattern machinery
  (`outward_hits`, never-patterns, families) and a headless-launch plumbing that resolves a
  provider and model. The patterns are imported, not duplicated.
- The provider resolver (as hardened by the `verdict-on-anthropic` change) can launch a headless
  run on an Anthropic provider with another provider's environment keys removed — the measured
  routing rule says a verdict is never produced on GLM, and an allow/deny IS a verdict.

## Goals / Non-Goals

**Goals:** one evaluator pass per relayed permission prompt, when enabled; auto-allow only
benign + non-outward + within budget; a ledger; repeat-fingerprint notification to the owning
project. **Non-Goals:** no change to the decider's behaviour on ordinary questions; no
auto-deny; no teaching/standing delegation for permissions; no new surface in the terminal.

## Decisions

- **D1 — The pass lives in the carrier, not in the decider.** It runs inside
  `question_relay.permission()` right after `hand_over_one`, so the operator still SEES the
  question (the record is posted before the evaluator starts) and can answer first. This keeps
  "whichever side answers first wins" as the single concurrency rule, instead of adding a second
  arbitration path inside the decider's cycle. Alternative rejected: extending `exclusion()` in
  the decider — its cycle is asynchronous and would allow the prompt only after the decider's
  window, doubling latency and mixing two different safety bars in one code path.
- **D2 — The evaluator is one headless model call, not a fork with tools.** The prompt carries
  the tool, the command excerpt, and the ask reason — the same facts the operator sees. It asks
  for one JSON object: `verdict` (`benign`/`dangerous`), `confidence`, `reason`. Read-only, no
  tools, no session left behind. The tier is DERIVED from these by code (confidence bar, budget,
  pattern check), never taken from the model alone — the same principle as the decider's D8.
- **D3 — Provider: Anthropic, model default `sonnet`.** Resolved through the same resolver the
  verdict tooling uses, with foreign env keys removed, because a verdict on the GLM endpoint is
  measured to be unreliable (benchmark in `docs/research/token-usage-2026-11-28.md`) and the
  routing rule forbids it. The GLM endpoint the fleet's desks run on must not silently inherit
  into this launch.
- **D4 — Pattern check outranks the verdict, and `allow_families` does not apply.** The command
  and ask reason are checked with the decider's compiled families and the configured
  never-patterns. Any hit → no auto-allow, whatever the model says. Unlike the decider, there is
  no per-family opt-out: a permission auto-allow is a new power, and its exclusion bar stays
  whole until there is a measured reason to carve it.
- **D5 — Ledger and counters live in the relay's state dir**, beside the waiting records the
  fleet already reads: `permission-verdict-ledger.jsonl` (append-only) and
  `permission-verdict-counts.json` (fingerprint → occurrences, last-seen, notified-at). No
  consumer-data persistence beyond what the relay already holds transiently; the ledger stores
  the masked command excerpt only, matching the relay's existing record content.
- **D6 — Fingerprint = project + tool + folded command + ask-reason source.** `fold()` from
  auto_answer normalises whitespace/case of the command; the ask reason contributes only its
  source hook name, not its full text (reasons quote prose). Distinct git operations stay
  distinct fingerprints; the same misfiring gate converges.
- **D7 — Repeat notification is a fleet fact, not a session starter.** Via the existing
  `set-fleet-ask <project> "<text>" --fact` path: starts nothing, waits for nothing, wakes at
  most one live desk. Once per fingerprint per notification window (default one day), threshold
  default 3. Alternative rejected: a real request — it would start a whole session to be told
  "noted", the exact failure mode the fact route exists to avoid.
- **D8 — Config, all local (`permission_verdict.*`), off by default**: `enabled`, `model`
  (default `sonnet`), `timeout_s` (default 45), `min_confidence` (default 0.8), `daily_max`
  (default 0 = no allowance since 2026-12-06, on the owner's word; it was 20), `repeat_notify_after` (default 3), `notify_window_s` (default 86400). Machine
  policy, not repo content — the same split the relay's own switches use.
- **D9 — Fail-closed is structural.** Every exceptional path (unreadable config, resolver
  failure, launch failure, timeout, parse failure, low confidence, ledger write failure) leaves
  the record waiting for the human exactly as today. The pass can only ever ADD an Allow, never
  remove the human from the loop.

## Risks / Trade-offs

- [The evaluator allows something the operator would have denied] → pattern check is
  deterministic and broader than the model's judgement; the ledger makes every allow auditable;
  the switch turns the whole pass off in one key. A per-day allowance (`daily_max`) is optional
  and off by default: on 2026-12-06 the default of 20 was spent by 18:35 and every later prompt
  went back to the owner although its verdict was benign; his answer was that a count guards
  nothing — the check on what the command does is the guard.
- [Latency added to every relayed permission] → the operator path is unchanged (the record is
  posted before the evaluator starts); the evaluator only shortens the wait when it allows.
- [The evaluator's cost] → one bounded call per prompt; prompts that hit the pattern check skip
  the model call entirely (check first, launch second). `daily_max` never bounded this: it
  counts allows, not calls.
- [Fingerprint drift hides a recurrence] → the fingerprint deliberately ignores the command's
  volatile parts only via `fold`; if a gate's reason text varies per occurrence, D6 keeps
  counting on the command, and the threshold is a default, not a constant.

## Migration Plan

Land disabled (default off), then enable on this machine via local config, then watch the
ledger for a day before trusting it. Rollback = flip `permission_verdict.enabled` off; no data
migration either way.

## Open Questions

- Should the ledger surface in the fleet header's decisions panel (like the decider's log) or
  stay a file the header links to? Leaning file + link; revisit when the first week of entries
  exists.
