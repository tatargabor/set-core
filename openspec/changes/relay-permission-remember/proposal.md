## Why

A permission prompt relayed to the fleet's question-relay panel can be answered with Allow or
Deny, and Allow runs the call once. The same kind of call then asks again, and again: the
terminal's "Yes, and don't ask again" has no counterpart on the panel. The owner asked for it on
2026-12-06, looking at such a row: „kellene input hogy ezt akkor epitse be al allow utan az adott
agent legközelebb ne kerdezzen”.

## What Changes

- The permission hook keeps the permission rule Claude Code itself suggests for the prompt
  (`permission_suggestions` of the `PermissionRequest` payload), beside the waiting record, for as
  long as the prompt waits.
- A permission row on the relay panel gets, beside Allow and Deny, an input that holds the rule
  (prefilled with Claude Code's suggestion, editable) and a control that allows the call AND
  sends the rule.
- The operator's answer may carry that rule; the hook then returns Allow with the rule as a
  permission update for the project's local settings, so Claude Code stores it and stops asking
  for calls the rule covers — in that session and in later sessions of the project.
- Only a person's answer from the dashboard can carry a rule. The decider, the permission
  verdict pass and the chat bridge cannot; their answers stay a one-time Allow or Deny.
- This reverses one non-goal of `relay-answerable-blocking-points` ("persistent permission rules
  from the channel"), for the dashboard panel only, on the owner's word.

## Capabilities

### New Capabilities
- `relay-permission-remember`: allowing a relayed permission prompt together with a standing
  permission rule, from the dashboard's relay panel.

### Modified Capabilities

## Impact

- `lib/set_orch/fleet/question_relay.py`: the hook keeps the suggestion, reads the rule of the
  answer it acts on, and adds it to the Allow decision.
- `lib/set_orch/api/fleet_relay_teach.py`: the detail carries the suggestion; the answer route
  accepts a rule with Allow on a permission prompt.
- `web/src/components/FleetRelayBoard.tsx`, `web/src/lib/fleetRelayBoard.ts`: the input and its control.
- The open change `fleet-relay-permission-buttons` says a permission row has "exactly two
  controls"; its delta text is amended to name this third one.
- A rule lands in the asking project's `.claude/settings.local.json`, written by Claude Code
  itself. set-core writes no settings file for this.
