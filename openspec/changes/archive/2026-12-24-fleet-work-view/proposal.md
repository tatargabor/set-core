## Why

The person running the fleet cannot tell which agent was started by whom and for what, which one
has finished, and which one waits for something that already happened. Stated on 2026-12-24:
*„most fut vagy 10+ agent de nem tudom melyik desk-et mi miert indította kellene valami használható
munka nézet ahol a live és a groups mellett a bal panelen összefüggések szerint vannak berendezve"*,
*„meg az is mi végezte el a munkáját és mit lehet kellene bezárni?"*

Measured that morning on 37 live agents:

- **The relation map draws the past.** 47 of its 57 request edges came from an asker that was gone;
  not one live request joined two live agents.
- **Seven agents had written `ALL DONE:` and still ran.** The causes were four defects, fixed
  separately (B-400 to B-403). What stays is that no screen said "finished".
- **Two agents waited for a release that was already out.** Their last line named the check
  themselves (`git tag --contains <sha>`), and nothing ran it again.
- **Labels and goals do not say what an agent does.** Labels made from the clock, and goals that
  open with a paragraph of rules.

## What Changes

- **A third mode of the project column, `work`**: what needs the person on top, then every agent
  under the work it belongs to, nested under the agent that started it, with one state and one
  line saying what it does or waits for. Finished agents are folded and can be closed together.
- **Closed agents on demand**: a switch shows the ones closed in the last 48 hours under the same
  work, each of which can be brought back.
- **A card per agent**: a short title and the work it is part of, given at the start or edited
  later. It survives a `/clear`, a rename, a close and a resume. Without a title the runtime's own
  session title is shown, then the goal's first line, then the label.
- **An agent that starts another gives it a title** (`set-fleet-start --title`).
- **A wait is read and checked**: the `WAITING ON:` line an agent ends its turn with is shown, and
  when it names a check the framework knows, the view says when the wait is over.
- **The relation map draws the same arrangement** as a tree from left to right, instead of request
  edges that outlive their agents.

## Capabilities

### New Capabilities
- `fleet-work-view`: the arrangement by work, the states it uses, the closed agents, closing the
  finished ones, and the connections drawing.
- `fleet-agent-card`: the title and the work of an agent, and how they survive.

### Modified Capabilities
<!-- `fleet-relation-map` is still a delta of the open change `fleet-mandate-and-desk`; its drawing
     requirement is replaced there, so the capability keeps one definition. -->

## Impact

- New: `lib/set_orch/fleet/cards.py`, `lib/set_orch/fleet/work_view.py`, `lib/set_orch/api/fleet_work_view.py`,
  `web/src/lib/fleetWorkView.ts`, `web/src/components/FleetWork.tsx`.
- Changed: `state.py` (the wait line), `start_cli.py`, the start route, `FleetProjectColumn.tsx`,
  `FleetMap.tsx`, the project-role rule text.
- The card file is per-user local state, outside every repository.
