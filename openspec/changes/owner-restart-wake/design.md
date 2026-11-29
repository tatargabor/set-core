## Context

The agent owner (`set-agent-owner.service`) holds the PTY of every agent the fleet starts. A fix in code that the owner runs, or that is baked in at agent start (provider resolution, launch settings), only reaches fleet-started agents after the owner restarts. That restart ends every session it holds. The pieces to recover already exist: the roster restore route resumes sessions, `takeover.owner_type` types a line into a held terminal, and the native session records report whether a session is at a prompt. What is missing is the sequence, and the one manual run of it showed three traps:

1. The caller is usually a held session itself, so a script that runs inside it dies with the restart.
2. A second restore round forks sessions that cleared after the first round (B-288, now fixed in `live_session_ids()`). One round is enough.
3. `--resume` reopens a conversation without continuing it, so the restored sessions sit idle.

## Goals / Non-Goals

**Goals:**
- One command that snapshots, restarts, restores and wakes, and survives being run from a held session.
- A report that can be read after the caller came back.

**Non-Goals:**
- A pre-restart "wrap up" broadcast. The busy refusal leaves that to the operator, who can wait and rerun.
- A dashboard button. The CLI comes first, and the route stays as it is.

## Decisions

- **Two phases in one module.** `plan` runs in the caller: snapshot, busy check, write the snapshot file, `systemd-run --user --unit set-owner-restart-<ts> <python> -m set_orch.fleet.owner_restart run <snapshot>`. `run` executes in the transient unit: restart, health wait, restore, wake, report. Alternative considered: `setsid`/`nohup`. Rejected, because the owner's scope kills by cgroup and a detached child stays in the caller's cgroup. The manual run used `systemd-run`, and that worked.
- **The session id comes from the native record, not from `resumed_session`.** After a `/clear` the owner still reports the session it resumed, but the conversation that continues is the record's current id. Resuming the old id would bring back a pre-clear copy.
- **Project from the registry.** The working directory's realpath is matched against `projects.json` paths, longest prefix first, the same registry the restore route's `known_roots` check uses. No match makes the agent not restorable, with its reason.
- **Restore through HTTP.** The route already handles liveness, renamed labels and providers. Calling `restore.restore()` in-process would bypass the dashboard's `known_roots` and give the CLI a second code path.
- **Wake through `owner_type`, not the cross-session socket.** The owner holds these terminals. Typing at an idle prompt is the delivery path that `takeover` already uses for wake lines, and it needs no messaging token.
- **Bounds.** Health wait 60 s, then 20 s for the held processes to exit before the restore, then 180 s per session for the idle prompt, with all sessions waited on together. Constants, overridable by flags for tests.
- **Durable files** under `~/.local/state/set-core/owner-restart/`: `snapshot-<ts>.json`, `report-<ts>.json`, and a `latest` pointer. This is outside every repository, and the files hold labels, session ids and paths, never conversation content.

## Risks / Trade-offs

- [A restored session is idle because it is waiting on a relay question, not because it is done] → The wake line says to continue open work from its own record. A session that was waiting on a question re-reads its state and asks again, which it would do anyway.
- [Typing into a prompt the operator is using] → The wait is for `idle`/`shell` in the record of a session that started seconds ago. The risk window is the same as takeover's wake path, which accepts it.
- [`systemd-run` is unavailable (a non-systemd host)] → `plan` refuses with that reason. The owner itself is a systemd user unit, so a host without systemd has nothing to restart.
