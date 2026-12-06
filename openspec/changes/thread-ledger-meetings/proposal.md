## Why

What is said in a recorded meeting and never reaches the notes is asked-for work with no
session behind it, so the first three thread-ledger changes cannot see it. `set-copilot` owns
recordings: its recovery ledger knows which recordings exist and which have had the expensive
read, and its findings are delivered through that ledger. A dictation made inside a session is
already covered — the finder's digest carries it — so this is about recordings that never
entered a session.

This is the fourth of four changes, and the least certain: the research
(`docs/research/unfinished-threads-2026-12-06.md`) did not measure it. It starts with an
agreement, not with code.

**Dropped on the owner's decision, 2026-12-06 (question relay: „Nem kell közös nézet"):** the
second half this change was planned with — reading another machine's ledger over ssh so two
people see each other's threads. Each person sees the threads of their own machine. The change
was named `thread-ledger-meetings-shared` until then.

## What Changes

- A **meeting source** for the ledger that reads `set-copilot`'s own declared read command and
  never a recording: a meeting recording nobody reviewed becomes a thread; the findings of a
  reviewed one become candidates, under the same quote rule as candidates found in sessions.
- A project without that command reports the source as off; a command that fails or answers in
  an unknown shape makes it unreadable, never empty.

## Capabilities

### New Capabilities
- `thread-meeting-source`: unreviewed meeting recordings as threads, review findings as
  candidates, through the recording owner's command.

### Modified Capabilities

None.

## Impact

- New: `lib/set_orch/threads/sources/meeting.py`, unit tests.
- Uses: `set-copilot`'s read command (shape to be agreed with that project on the bus).
- New local setting: `threads.meeting_days`.
- No model call of its own: a meeting is read by `set-copilot`'s review, not here.
- Depends on the first three thread-ledger changes and on `set-copilot`'s agreement.
