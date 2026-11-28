## Why

When an agent session on this fleet hits a `PermissionRequest` (a git operation a gate or the
permission system holds), the relay posts it to the operator as an Allow / Deny question and waits.
Most of these blocks are not real dangers: they are the asking machine's own error or an
over-paranoid gate — a false positive the operator then confirms by hand, over and over. Measured
on a single day of fleet work, the operator manually pressed Allow on a long series of such
prompts. Every one of them is a round trip that carries no decision.

The owner asked (2026-11-29, and confirmed the place for it with "question relayben"): when an
approval request comes from a machine, an evaluator model pass in the question relay's permission
path should judge whether the block is only the machine's own error or paranoia, or a genuinely
dangerous operation — and press Allow itself in the benign case. And when the same block keeps
recurring, the project that owns the asking session should be told to fix the cause.

## What Changes

- A **permission verdict pass** runs inside the question relay's permission path
  (`question_relay.permission`), after the record is handed over: a headless evaluator model
  judges the prompt (tool, command, the hook's ask reason) as either `benign` (the asking
  machine's own error or over-caution, safe to run once here) or `dangerous`, with a confidence.
  Unparseable, unsure, timed-out, or errored verdicts count as `dangerous`.
- On a `benign` verdict the carrier writes the Allow answer into the record itself — the same
  "whichever side answers first wins" semantics the terminal already has. A human or terminal
  answer already present is never overwritten.
- **Fail closed everywhere:** outward or irreversible acts (the existing exclusion families:
  publishing/pushing, deploying, production, sending a message or email, deleting, paying,
  credentials, plus `never_patterns`) are never auto-allowed regardless of the verdict; the
  evaluator runs on an Anthropic provider (never the GLM endpoint), per the model-routing rule
  that a verdict is never produced on GLM; and the pass has a time and a per-day budget, over
  which the prompt simply waits for the human as today.
- **A ledger of every auto-allow**: fingerprint, verdict, reason, model, time — visible where the
  relay's decisions are read, so a human can audit what was allowed and why.
- **Repeat tracking:** the same permission fingerprint recurring on one project is counted; when
  it crosses a threshold, that project is notified (a fact, not a request that starts a session)
  that the recurring block needs fixing at the source.

## Capabilities

### New Capabilities
- `relay-permission-autoallow`: the evaluator pass in the relay's permission path — what it may
  judge, what it may never allow, how it runs, its budget and ledger, and the repeat-fingerprint
  notification to the owning project.

### Modified Capabilities
- `fleet-auto-answer`: the "outward and irreversible steps are never answered automatically"
  requirement is narrowed to name its subject — the decider still never answers a permission
  prompt; the permission carrier's own verdict pass (governed by `relay-permission-autoallow`)
  may now allow one, under its own stricter conditions.

## Impact

- `lib/set_orch/fleet/question_relay.py` (Layer 1) — the permission path gains the verdict pass,
  the budget check, and the ledger write.
- New `lib/set_orch/fleet/permission_verdict.py` (Layer 1) — prompt build, response parse,
  fingerprint, repeat counting, notification dispatch; domain-free, reusing the provider
  resolution the verdict tooling already uses.
- Config: new local-config keys (`permission_verdict.*`), off by default.
- Tests: unit tests for parse/fingerprint/exclusion/budget paths, and for "human answer wins".
