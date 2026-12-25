## Why

Which model does which work is decided today in nine unconnected places: `providers.json`, `bulk_model.*`, the user
settings' `model` and `CLAUDE_CODE_SUBAGENT_MODEL`, the engine's `models` block, a constant in `set-verdict`, the
apply-cycle's `strongModel`, the AI+ base's `neonRepos`, and a prose table (`model-routing.md`) copied into 18 projects in
two versions. They already disagree: the rule says a new session is `sonnet`, the settings on the owner's machine say `opus`.

The owner (2026-12-25) wants coordinators on Gemini Neon, and wants the whole question handled once, in set-core:
*„érdemes lenne set-core szinten kezelni ezt mikor mire mit futtatunk és azt közös configba tenni global / projekt alapon.
andris is tudja allitani és … változhasson nála mi van vagy nálunk. persze vigye az alapot ami nálunk is van"*, and
*„effort is. mikor mire milyen feladatot. ki az intéző, mire használjuk. úgyis van már gráf ki kit hívott életre"*.

## What Changes

- **One routing configuration.** Kinds of work (`coordinate`, `read`, `bulk`, `fix`, `hard`, `review`, `verdict`,
  `subagent`), each with what it is for and an ordered list of candidates `provider/model@effort`.
- **Layers.** The shipped baseline (our defaults), this machine, the project (committed, shared by its developers), the project
  on this machine, and one start. Another developer gets our baseline and changes only what differs at theirs.
- **Falls to what is there.** A candidate whose provider is missing on the machine is skipped, and the answer says so.
- **Limits.** Verdicts and reviews stay on Anthropic; customer data stays off outside providers. A project cannot loosen a
  limit; a machine can, only with a written reason, and every listing shows it.
- **`set-route`**: `show`, `resolve <kind>`, `explain`, `set`, `check`.
- **The coordinator is part of it.** The `coordinate` kind says who coordinates, what a coordinator does itself, and which
  kinds it hands out. A desk and a lead start take their provider, model and effort from it.
- **The graph shows it.** Every agent records its kind and route; the fleet's work view and Connections show kind, model
  and effort beside who started whom, and mark an agent that runs on something else than its route.
- **The prose table goes away.** The deployed rule says which kinds exist and to ask `set-route`; the machine's own answers
  reach a session at its start, for Claude and `agy` alike.
- **Guards for `agy` first.** An `agy` window loads one guard today. It gets the commit, publish, irreversible-command and
  heavy-run guards before it becomes anybody's default.

## Capabilities

### New Capabilities
- `work-routing-config`: the kinds, layers, candidates, limits, resolution and the `set-route` command
- `work-routing-use`: who follows a route: fleet starts, desks, bulk readers, verdicts, session context, the fleet graph
- `agy-command-guards`: the command guards an `agy` session runs through

### Modified Capabilities

None. Provider declarations and credentials stay in `providers.json` (`agent-provider-config`); routing chooses among them.

## Impact

- New: `lib/set_orch/routing/`, `bin/set-route`, `bin/set-hook-agy-guards`
- Changed: `fleet/start_cli.py`, `api/fleet.py`, `fleet/desk.py`, `fleet/work_view.py`, `bulk_call.py`, `bin/set-verdict`,
  the session-start hooks, `templates/core/rules/model-routing.md`, `install.sh`, the fleet's web view
- Outside this repository, by request only: the AI+ apply-cycle reading `set-route resolve` in place of its own constants
- Not touched: the dormant engine's `models` block
