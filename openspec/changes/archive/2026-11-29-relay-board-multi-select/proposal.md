## Why

B-273. A multi-select question (one question that allows several choices) reaches the relay
board as a single-question call, and the board sends a single-question call on the option
click itself — so the FIRST tap answers, and the owner's remaining choices are silently
dropped (reported by the owner 2026-11-29: *„multiple esetén külön küldés gomb kellene"*).
The envelope, the decider's own `Question` and the Discord route all carry or honour `multi`;
the board's carrier chain (the pending record → the detail API → the board) drops it, so the
board cannot know to collect. The publisher-project desk's measurement also closed the first
diagnosis's wrong link: no relay envelope reaches the owner queue, so this is entirely
framework-side.

## What Changes

- The decider's pending record and the board's detail API carry the per-question `multi` flag.
- On a multi question the board's option clicks SELECT (click again to unselect) and a separate
  **Send** posts the answer only when used, carrying every selected label in the question's
  option order, comma-joined — the AskUserQuestion multi-select answer shape. A note written
  beside the picks travels with them as today.
- Non-multi questions keep the one-click answer, and several-question calls keep send-all,
  unchanged.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `relay-own-answer`: one added requirement — a multi-select question is collected on the board
  and sent by an explicit Send, never by the first pick.

## Impact

- `lib/set_orch/fleet/auto_answer_worker.py` — the pending record's questions carry `multi`.
- `lib/set_orch/api/fleet_relay_teach.py` — the detail's decider questions carry `multi`.
- `web/src/lib/fleetRelayTeach.ts`, `web/src/lib/fleetRelayBoard.ts`, `web/src/components/FleetRelayBoard.tsx`
  — the flag, the collect rule, the Send control, the joined answer.
- Tests: the lib's pure half (oneClick/readyToSend/compose with multi), and a visual check of
  the board with a live multi call (ui-quality: a screen is done when somebody looked at it).
