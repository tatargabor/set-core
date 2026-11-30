## Why

The relay board's Decider column says *what* the decider proposed and, when it held back, a
one-word cause. It never says *why* that answer, or *what it rests on*. The owner asked for it on
2026-11-30, from a screenshot of four waiting questions: *„ki tudnánk írani a javaslatnál hogy miért
ez a javaslat és mi a hivatkozási alapja, pl korábbi döntés vagy előző munkamenet bármi? egyfajta
citation amit meg is lehet tekinteni akár egy kattintással részletesen is kifejtve egy popupban"*.

The data mostly exists already and is thrown away on the way to the screen:

- the decider's own one-line reason (`Answer.note`) is parsed and then **never persisted**;
- every reference is checked verbatim (`check_references`), but the board receives only the
  checked ones, without the check's verdict, and **renders none of them**;
- the decider already reads the sources the owner named — earlier decisions (`CLAUDE.md`, the rules,
  the standing decisions), taught rules, the **newest handoff** (the previous session), the project's
  memory, the bug register and the open changes — but the reader cannot tell which one a citation
  came from.

A proposal the operator cannot trace is a proposal they must either trust blindly or re-derive.
Both cost more than reading the source the decider already found.

## What Changes

- The pending record keeps, per answered question, the decider's one-line reason and **every**
  reference with its check verdict (`checked`, and the reason when it failed), not only the passing
  ones.
- The relay detail API returns, per reference: its kind, a **source class** derived from the path
  (taught rule, standing/recorded decision, previous session's handoff, memory, bug register, spec or
  change, project rules, project file, the operator's words in this session), the shown path, the
  quote, the check verdict, and — read from the file at display time, never stored — the quote's
  line number and a few surrounding lines. A file that no longer holds the quote says so.
- The board's Decider column shows, under the verdict sentence, a **Why** line (the decider's
  reason) and one numbered **citation chip** per reference, labelled with its source class. A
  citation that did not check out is shown struck through and marked, never dropped.
- Clicking a chip opens a **floating popup**: the source class, the path, the full quote highlighted
  inside its surrounding lines, the check verdict, and — for a file inside the project tree — an
  "open in file view" link that opens the fleet's file view at the quoted line. Closable with a
  button and Esc; it never pushes the layout.

## Capabilities

### New Capabilities
- `relay-decider-citations`: what the relay board shows about the basis of a decider proposal — the
  reason line, the citation chips, the popup, and the detail API fields behind them.

### Modified Capabilities
<!-- none: the decider's decision rules (fleet-auto-answer) are unchanged; this only keeps and shows what they already produce -->

## Impact

- `lib/set_orch/fleet/auto_answer.py` — a small source-classifier and a quote locator (pure).
- `lib/set_orch/fleet/auto_answer_worker.py` — the pending record keeps `note` and all references.
- `lib/set_orch/api/fleet_relay_teach.py` — `_detail` returns the new fields.
- `web/src/lib/fleetRelayTeach.ts` — parse the new fields; `web/src/lib/fleetRelayBoard.ts` — chip
  labels (pure); `web/src/components/FleetRelayBoard.tsx` + a new `FleetCitation` popup component;
  `FleetRelay.tsx` / `Fleet.tsx` — pass the file-view opener down.
- No change to what the decider decides, to its tiers, or to what gets written automatically.
- Confidentiality: the quote's surrounding lines are read live on the local screen and never stored
  or logged — the same boundary the pending record already keeps for the quote itself.
