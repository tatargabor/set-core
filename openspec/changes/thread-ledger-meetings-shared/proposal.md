## Why

Two places where unfinished work lives are out of reach of the first three thread-ledger
changes:

- **Recorded meetings.** What is said in a meeting and never reaches the notes is asked-for
  work with no session behind it. `set-copilot` owns recordings: its recovery ledger knows
  which recordings exist and which have had the expensive read, and its findings are delivered
  through that ledger. A dictation made inside a session is already covered — the finder's
  digest carries it — so this is about recordings that never entered a session.
- **A second machine.** Sessions live on the machine that ran them, so each machine has its own
  ledger. The owner said he and a colleague would both use this; one person cannot see what was
  left open in the other's sessions on a shared project.

This is the fourth of four changes, and the least certain: the research
(`docs/research/unfinished-threads-2026-12-06.md`) measured neither part. Both halves start
with an agreement, not with code.

## What Changes

- A **meeting source** for the ledger that reads `set-copilot`'s own declared read command and
  never a recording: a meeting recording nobody reviewed becomes a thread; the findings of a
  reviewed one become candidates, under the same quote rule as candidates found in sessions.
- A **remote ledger** read: `threads.hosts` names machines whose ledger is read over ssh at
  view time. Their threads are shown, marked with their source, and never stored here.
- **Sharing is switched on at the machine that holds the ledger.** A machine that has not set
  `threads.share on` answers "not shared".
- The fleet panel and `set-threads list` get a source choice: this machine, a host, or all.
  A host that cannot be reached is named as such, never shown as empty.
- Threads of another machine are read-only here.

## Capabilities

### New Capabilities
- `thread-meeting-source`: unreviewed meeting recordings as threads, review findings as
  candidates, through the recording owner's command.
- `thread-remote-ledger`: reading another machine's ledger over ssh, opt-in on both sides,
  shown and never stored.

### Modified Capabilities

None.

## Impact

- New: `lib/set_orch/threads/sources/meeting.py`, `lib/set_orch/threads/remote.py`, a source
  choice on the fleet threads panel, `--host` and `--all-hosts` on `set-threads list`, a
  `--shared` answer mode, unit tests.
- Uses: `set-copilot`'s read command (shape to be agreed with that project on the bus), the
  host list `heavy_runs.hosts` already holds, the remote-read pattern of
  `usage-history-remote-hosts`.
- New local settings: `threads.meeting_days`, `threads.hosts`, `threads.share`.
- No model call of its own: a meeting is read by `set-copilot`'s review, not here.
- Depends on the first three thread-ledger changes, on `set-copilot`'s agreement, and on the
  owner's answer about how the second machine is reached.
