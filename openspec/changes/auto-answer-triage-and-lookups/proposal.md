## Why

A consumer umbrella project reported on 2026-12-03 (bus request to set-core), with the owner's words
verbatim: *„ezt automatizálni kellene ezt a hibakeresés és döntés automatizmst, nem terveztük már?”*

The case, generalised: a session asked the owner which model of a device the client uses. The
question was copied forward from a component's "open uncertainties" list and nobody re-triaged it. The
right answer was to **design the question away**: support the common cases, with a standard
default. That answer was already written down, in a research note in a **sibling repository**,
outside the asking project's knowledge base.

Two gaps in `fleet-auto-answer`, both generic:

1. **No tier before found/not-found.** The decider can only predict the operator's choice among the
   options. A question the session could settle by design (support every case, or a setting with a
   default), or a forwarded open question nobody re-triaged, gets abstained on. The owner is then
   asked something that never needed them.
2. **The lookup is one index wide.** The decider searches `set-kb` in the asking session's working
   directory, and `auto_answer.extra_paths` names fixed files. A project family whose decisions live
   in a family search or a shared corpus cannot plug that in. Fixed paths are not enough, because the
   right file is found by ranking, not by name.

## What Changes

- **A fourth tier, `designed`.** The decider may answer with a design that makes the question
  unnecessary. The answer is a free-text instruction ("support all of them; default to X, make it a
  setting"), with a required one-line `not_a_question` reason. It is proposed and written through the
  same window, exclusion check and human-wins path as every other answer. Its headline says
  `🧩 NOT A QUESTION`, so the operator sees on the channel that the question was designed away and can
  overrule it. Permission prompts and continuations never get this tier. Strategy, taste, money,
  people and public statements stay abstentions.
- **`auto_answer.lookup_commands`.** These are read-only commands that the operator configures,
  machine-wide or per project. Each one runs with the question in the asking session's directory,
  beside the `set-kb` search, with a time bound. Its ranked hits, in the `set-kb search --json` shape,
  join the candidate sources and are labelled by command. A failing command is logged and skipped,
  never fatal.
- **Not in this change:** a scheduled re-triage of a project's open-question lists. That needs a
  contract for what an "open-question list" is, which is project-owned. It is recorded in design.md as
  the follow-up.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `fleet-auto-answer`: "The decision names its tier and its source" gains the `designed` tier.
  "The lookup reads where decisions live, and only reads" gains the lookup commands. An ADDED
  requirement covers when a designed answer may be written and how it is marked.

## Impact

- Layer 1 only: `lib/set_orch/fleet/auto_answer.py` (tier, prompt, parse, lookup runner, allow rule),
  `lib/set_orch/fleet/auto_answer_worker.py` (headline, envelope field).
- Config: two new machine-local keys, `auto_answer.lookup_commands` and
  `auto_answer.lookup_timeout_s`, plus a project-scoped read of the first one. Nothing is committed
  to any repository.
- Tests: `tests/unit/test_auto_answer*.py`, with synthetic fixtures only. Consumer questions used for
  evaluation stay on the machine.
- Depends on the open change `auto-answer-owner-marker` (headline and `auto_answer` envelope field),
  and extends it.
