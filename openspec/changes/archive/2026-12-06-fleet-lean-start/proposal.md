## Why

Every call a session makes re-reads its whole context, so the context a session STARTS with is
paid on every call. Measured 2026-12-06 (`docs/research/token-usage-2026-12-06.md`): a desk's
first-call context grew from 80 k to 93 k tokens in nine days, and each 10 k of start context
costs about 4 % of a day's price-weighted tokens. The growth came through plugins and
connectors synced from the account: in this repository they add 13.5 k tokens to a start
(5.5 k for four connectors, 8.0 k for five plugins), while all sessions together made 129 MCP
calls in 24 hours. The doctor's `start-load` check measures instruction files only and saw none
of it.

## What Changes

- An agent the fleet starts or restores carries a settings override that switches off the
  plugins and denies the MCP servers named in machine-local configuration. Which ones is never
  in the code: two local-config keys, with a per-project value that can keep everything.
- `set-doctor` gains a `start-context` check per project: the median first-call context of the
  project's recent sessions, read from the transcripts, against a budget and against the
  eleven days before.

## Capabilities

### New Capabilities
- `fleet-lean-start`: fleet-started agents drop configured plugins and MCP servers at start.
- `doctor-start-context`: the doctor measures a project's real start context and its growth.

## Impact

- `lib/set_orch/fleet/lean_start.py` (new), `lib/set_orch/fleet/ownerd.py` (start and recover).
- `lib/set_doctor/start_context.py` (new), `lib/set_doctor/checks.py` (registration).
- A running agent owner holds the code it started with: the override reaches new starts after
  the owner is restarted (`set-fleet-owner-restart`).
- A restored session whose plugin set changes rewrites its prompt cache once.
