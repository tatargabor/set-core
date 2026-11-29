## Why

Restarting `set-agent-owner` (to make a fix live in fleet-started agents) ends every session it holds. On 2026-11-29 it was done by hand with a one-off scratch script: snapshot, restart, restore twice. Two defects came out of it. The second restore round forked two cleared sessions (B-288, fixed in discovery). And the nine restored sessions then sat idle for 17 minutes, because a `--resume` reopens a conversation without continuing it. Each had to be woken by hand. A restart that needs a session to babysit it is not a tool.

## What Changes

- New CLI `set-fleet-owner-restart`. It snapshots the sessions the owner holds, keyed by each one's CURRENT session id from the native record, so a cleared session is restored as what it is now. It refuses when any held session is busy, unless `--force`. It runs the rest from a transient systemd unit outside the owner's cgroup, so the caller may be one of the held sessions.
- After the restart: ONE restore per project through the existing roster restore route, with exactly the snapshot's keys.
- Then the wake-up: wait for each restored session to reach an idle prompt (native record status `idle`/`shell`), and type one continue line into its fleet terminal with the existing `owner_type`. The line says: continue open work, else stay idle and do not reply.
- A report per session — `woken`, `not-idle-in-time`, `not-started` (with the restore's reason) — written to a log file and printed by `--status`.
- `--dry-run` prints the snapshot and the plan and touches nothing.

## Capabilities

### New Capabilities
- `fleet-owner-restart`: restarting the agent owner and bringing back, then waking, exactly the sessions it held.

### Modified Capabilities
<!-- none: restore, the owner and the typing path are used as they are -->

## Impact

- New: `lib/set_orch/fleet/owner_restart.py`, `bin/set-fleet-owner-restart`, `tests/unit/test_fleet_owner_restart.py`.
- Uses without changing: `OwnerClient.list_agents`, `POST /api/fleet/roster/{project}/restore`, `takeover.owner_type`, the native session records under `~/.claude/sessions/`.
- Outward effect: none beyond this machine. It restarts a local user service and types into terminals that the framework itself holds.
