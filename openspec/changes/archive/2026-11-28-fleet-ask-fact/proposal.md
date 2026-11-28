## Why

`set-fleet-ask` is the only cross-project path the mandate context names, and it always resolves — and, when none is live, **starts** — the addressed project's desk. So a message that asks for nothing (a progress report, a thank-you, a "no ack needed" notice) buys a whole agent start to be told "nothing to do here".

Measured on 2026-11-28 over the fleet's own stores (bug register B-259):

- 114 desk mandates in five days, 74 of which served one engagement or none. Every desk ran Opus at high effort; its first call alone read a median of 81 k tokens of session-start context.
- One "work applied, thanks" report fanned out to three projects at 19:26: two desks were started cold, one live session was woken (234 k tokens of context re-read), and each desk's "nothing to do" answer woke the reporter back (about 470 k tokens each).
- A stop notice to the whole fleet during an overload went out as 30 REQUESTs to 14 relation rooms; room adoption started about a dozen desks within ten minutes, adding load to the overload the notice was about.

The bus already has the right type: a `FACT` is never adopted (`KINDS` is `REQUEST`, `QUESTION`) and never starts anything. What is missing is a route to it from the command agents are told to use, and the sentence that tells them when.

## What Changes

- `set-fleet-ask <project> "<text>" --fact` sends the text as a `FACT` to that project on the bus, as the sender, and **does not** call desk resolution, open an engagement, or start anything. Optional `--re <ts>` links it to the entry it closes.
- The mandate context every fleet-held agent reads names the split: something to do or answer → the plain command (starts the desk if needed); a report, a thank-you, a notice → `--fact`.
- The desk's context says the same for its own replies' follow-ups, and that a request which only reports gets a one-line linked answer and nothing more.

## Capabilities

### New Capabilities
- `project-fact-notice`: telling a project something without asking it for anything — the `--fact` route, what it must never do (resolve, start, record), and how the mandate context tells agents to use it.

### Modified Capabilities
(none — the desk and engagement capabilities live in the open change `fleet-mandate-and-desk` and are not yet in `openspec/specs/`; this change adds alongside them and does not alter their requirements)

## Impact

- `lib/set_orch/fleet/ask_cli.py` (Layer 1) — new `tell()` path and `--fact` / `--re` flags.
- `lib/set_orch/fleet/mandate_delivery.py` (Layer 1) — two context lines.
- `tests/unit/test_fleet_ask_cli.py`, `tests/unit/test_fleet_mandate_delivery*.py` — new tests.
- No API, store or schema change. The bus (`set-agent-comm`) is used as is; its own waking rules are reported to it separately.
