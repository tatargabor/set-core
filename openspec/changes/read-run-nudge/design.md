## Context

A PostToolUse hook that reminds a deep session, once, to batch single read-only lookups. See
`proposal.md` for the measurement behind it and `specs/read-run-nudge/spec.md` for the contract.

## Decisions

- **Classification is an allowlist at command position; unknown is work.** The first version was a
  blacklist, so an interpreter, a script or a network write read as "read-only" and produced a false
  notice, while a plain word such as `docker` in a grep pattern broke a run. The fail direction of the
  allowlist is the cheap one: a missed read breaks one run and costs at most one missing notice.
- **The kill switch is checked in the entry point, before the module loads, and fails closed.** With
  the hook disabled, a call costs one interpreter start plus two small file reads; it no longer imports
  `local_config` or loads the module. (`json` itself imports `re`, so no regular-expression claim is made.) A config file that exists but cannot be
  read disables the hook, because the switch may be in it. The entry point and `settings()` duplicate
  about fifteen lines of resolution (`SETCORE_READ_RUN`, project file, machine file, same config
  directory rules as `local_config`); a test runs both on the same files so they cannot drift.
- **A busy lock is retried for about 30 ms.** A single non-blocking attempt dropped the event, and a
  dropped write cannot break the run it belongs to (`[Read, Read, Edit]` in parallel).
- **State is persisted before the ledger is appended**, and a ledger failure is swallowed, so the
  notice is still delivered and the next call does not repeat the line.
- **Not done here:** counting tool calls per assistant message from the transcript at fire time (a
  measurement instead of the 1.5 s proxy), a per-session cap on notices, pruning locks by the age of
  their state file, and one process serving both PostToolUse hooks.

## Measured: a real subagent PostToolUse payload (2026-12-06)

Claude Code 2.1.337. The entry point was temporarily extended to write, outside the repository, only
key names and three flags of the stdin JSON of two tool calls made by a subagent (a Bash call and a
Read call); the lines were then removed again.

- Top-level keys (both calls): `agent_id`, `agent_type`, `cwd`, `duration_ms`, `effort`,
  `hook_event_name`, `permission_mode`, `prompt_id`, `scratchpad_dir`, `session_id`, `tool_input`,
  `tool_name`, `tool_response`, `tool_use_id`, `transcript_path`.
- `agent_id` present and non-empty: yes. `agent_type`: `general-purpose`.
- `transcript_path` contains `/subagents/`: **no** — for this payload the path did not carry that
  segment, so `agent_id` is the field that identifies a subagent; the `/subagents/` path check is a
  second line of defence for a payload that lacks `agent_id` and is not what the measurement shows.
- Not measured: the payload of the parent session's own call (the hook ran only under a subagent
  here), and any other subagent type or Claude Code version.
