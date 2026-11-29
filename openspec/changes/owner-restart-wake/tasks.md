## 1. Snapshot and plan (core: `lib/set_orch/fleet/owner_restart.py`)

- [x] 1.1 `snapshot()`: owner `list_agents` → label, pid, cwd, current session id from the native record (fallback `resumed_session`), project by longest-prefix registry match, status; unrestorable agents carry a reason [REQ: the-snapshot-names-each-held-session-by-its-current-conversation]
- [x] 1.2 `plan()`: busy refusal (status not `idle`/`shell`) unless `force`; `--dry-run` prints and stops; otherwise writes the snapshot file and launches the `run` phase with `systemd-run --user` [REQ: a-busy-held-session-blocks-the-restart-unless-forced]

## 2. Run phase (core: same module)

- [x] 2.1 `run()`: restart the owner, wait for health, wait for the held pids to exit, one restore POST per project with exactly the snapshot keys [REQ: the-restart-runs-outside-the-owner-and-the-snapshot-is-restored-once]
- [x] 2.2 Wake: for each `started` entry wait (bounded, all together) for the started pid's record to read `idle`/`shell`, then `owner_type(label_used, WAKE_LINE)`; else `not-idle-in-time` [REQ: each-restored-session-is-woken-once-at-an-idle-prompt]
- [x] 2.3 Report: one outcome per snapshotted session, `partial` flag, written to the state dir with a `latest` pointer; `--status` prints it [REQ: the-report-states-every-snapshotted-sessions-outcome]

## 3. CLI and tests

- [x] 3.1 `bin/set-fleet-owner-restart` (`--dry-run`, `--force`, `--status`) and a capability-guide row [REQ: a-busy-held-session-blocks-the-restart-unless-forced]
- [x] 3.2 Unit tests with a fake owner, fake HTTP and fake records for every scenario below; mutation-check the cleared-session and the not-idle cases [REQ: each-restored-session-is-woken-once-at-an-idle-prompt]
- [x] 3.3 Live `--dry-run` against the running owner, compared with `ps` [REQ: the-snapshot-names-each-held-session-by-its-current-conversation]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a held agent resumed A and its record names B THEN the snapshot records B [REQ: the-snapshot-names-each-held-session-by-its-current-conversation, scenario: a-session-that-was-cleared-after-its-start-is-snapshotted-as-the-new-conversation]
- [x] AC-2: WHEN a held agent has no record and no resumed session THEN it is listed not restorable with the reason [REQ: the-snapshot-names-each-held-session-by-its-current-conversation, scenario: an-agent-with-no-known-session-is-reported-not-dropped]
- [x] AC-3: WHEN a held session is busy and no --force THEN exit non-zero naming it, owner untouched [REQ: a-busy-held-session-blocks-the-restart-unless-forced, scenario: a-busy-session-refuses-the-restart]
- [x] AC-10: WHEN only the caller is not at a prompt THEN the restart proceeds without --force [REQ: a-busy-held-session-blocks-the-restart-unless-forced, scenario: the-caller-does-not-block-its-own-restart]
- [x] AC-4: WHEN --dry-run THEN no restart, restore or keystroke [REQ: a-busy-held-session-blocks-the-restart-unless-forced, scenario: a-dry-run-changes-nothing]
- [ ] AC-5: (unit-tested launch shape only: `systemd-run --user` with a durable snapshot; the end-to-end proof is the next real owner restart, then `--status`) WHEN run from a held session THEN restart, restore and wake complete after it ends [REQ: the-restart-runs-outside-the-owner-and-the-snapshot-is-restored-once, scenario: the-caller-is-itself-a-held-session]
- [x] AC-6: WHEN the recorded list is larger than the snapshot THEN only snapshot keys are sent [REQ: the-restart-runs-outside-the-owner-and-the-snapshot-is-restored-once, scenario: only-the-snapshots-keys-are-restored]
- [x] AC-7: WHEN a restored record reads idle THEN one line + Enter is typed, outcome woken [REQ: each-restored-session-is-woken-once-at-an-idle-prompt, scenario: a-restored-session-at-an-idle-prompt-is-woken]
- [x] AC-8: WHEN a restored record never reads idle/shell THEN nothing is typed, outcome not-idle-in-time [REQ: each-restored-session-is-woken-once-at-an-idle-prompt, scenario: a-session-that-never-goes-idle-is-left-alone]
- [x] AC-9: WHEN one woken and one not-started THEN both listed, run partial [REQ: the-report-states-every-snapshotted-sessions-outcome, scenario: a-partial-restart-reads-as-partial]
