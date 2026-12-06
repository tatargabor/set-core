## Context

The research (`docs/research/unfinished-threads-2026-12-06.md`) measured what already records
unfinished work and proposed four steps: collect by script, find by GLM, check the trace by
script, judge by Sonnet. The owner decided on 2026-12-06 to plan all four as separate changes.
This is step one. It must stand alone: useful before any model reads anything.

Constraints that shape it:

- **Confidentiality.** set-core reads a project's data at run time and persists nothing derived
  from it in any repository, log or cache that can leave the machine.
- **One more list nobody opens is the known failure.** `fleet-waiting-on-you` is that. This
  change puts a count on the fleet header, which is already open; the push comes in
  `thread-ledger-judge-act`.
- **A script signal is wrong in both directions** — the research hit three such counts. Each
  wrong pattern is recorded below and held in a test.

## Goals / Non-Goals

**Goals:**

- One command that lists, for every project, the work the structured sources show as
  unfinished.
- A thread record that the later steps (finder, trace check, judge, actions) extend without
  reshaping.
- A count on the fleet header, and a way to drop or postpone a thread so the list can be kept
  true.

**Non-Goals:**

- Reading what was said in a session (`thread-ledger-find`).
- Merging the same thread seen in several places, starting an agent on a thread, pushing to the
  now card or Discord (`thread-ledger-judge-act`).
- Reading a project's bug register as a source. An open register entry is tracked work; the
  register is a trace target in `thread-ledger-find`.
- Recorded meetings and a second machine (`thread-ledger-meetings-shared`).

## Decisions

**D1 — The ledger lives in the user's local state directory, not in the project's `.set/`.**
`~/.local/state/set-core/threads/<project-key>.json`, mode 600. The research proposed
`<project>/.set/threads/`. That would write into other projects' trees and depend on each of
them ignoring the folder; one tree that does not would commit a client's words. The now card
already keeps its state outside every repository for the same reason. Alternative considered:
the project's `.set/` with a `git check-ignore` guard — rejected, because the guard is one more
thing that can fail open.

**D2 — A change is stale by its last commit, not by a file date.** The research counted
"untouched for 14 days" on `tasks.md` mtime and noted that a checkout resets it. The scan asks
git for the last commit that touched the change directory on the project's default ref
(resolved as `progress_feed.resolve_ref` does). Uncommitted edits in the directory count as
activity now.

**D3 — A handoff is "taken up" when its header line enters another session by any carrier.**
The header is `HANDOFF: … ID: <id>`. Two patterns were measured wrong and are held in tests:

- *the id appears in another session* — a plain `ls` of the handoff folder puts every id into a
  session; it reported 143 of 146 as picked up;
- *another session called `Read` on the file or ran `/handoff <id>`* — the auto-clear cycle
  injects the handoff through a `SessionStart` hook, which is neither; it reported 104 of 157
  as never opened, where the header test gives 24.

The header test still under-reports orphans when a survey session prints headers. That is the
safe direction for a first list: it shows fewer handoffs, and every one it shows is real.

**D3a — A handoff is judged only when its writer session is known, and facts outlive the
transcript.** Measured on the first real scan (2026-12-06): 237 handoff threads, 217 of them
files older than 31 days. The session store on that machine reached back about 60 days (1 of
11 763 transcripts was older), and the first version read only the last 30 on a first run, so
for most of those files no transcript had been read that could show who took them up — the
instrument's reach was shorter than the corpus, and it reported an absence. Two changes
followed. A handoff whose writer session is unknown is not judged. And every transcript the
store holds is read once: the 30-day bound saved seven seconds of a one-minute first read and
cost every older handoff its writer. The cache of transcript facts (ids and counts, no text)
keeps a transcript's facts after the store deletes the file, or every open handoff thread
would flip when its writer ages out.

**D3e — A successor that updates the handoff is not its writer.** The first real scan with
the mandate source listed the very case that prompted it as "not continued", while the owner
was watching the restarted agent work: the new session had loaded the handoff and then edited
the same file, which made it a writer, and writers were excluded from "another session saw the
header". A session that saw the header before its first write of the file loaded it; it is a
successor. Measured on the same machine: handoff threads went from 25 to 16, and the reported
mandate closed with "a handoff of the session was taken up". The cached facts carry a version
so a change in what a fact means makes them be read again.

**D3b — "Resumed" is measured, not read.** The closing record's store has no resume marker; a
resume goes through the roster restore. The first version waited for a `resumed_at` field that
nothing writes. A close counts as resumed when the closed session's transcript changed more
than two minutes after the close. On this machine today every closing record's open work reads
`unmeasured: not-declared`, so the source finds nothing; it stays because it is free and
becomes useful as mandates declare a scope.

**D3c — An ended mandate nobody continued is its own source.** The first design left the
mandate record out on the belief that closing records cover it. They do not: the closing-record
store holds agents that had no mandate, and a mandated agent's closing record sits on the
mandate itself (`ended.closing`), with its open work measured. The owner found the gap by hand
on 2026-12-06: an agent's process exited by itself three minutes after it wrote a handoff, one
task unticked, and nothing said so (B-347). Over 13 days 27 of 476 ended work mandates ended
without `agent-done`. The threshold is one hour, not a day: here the fleet itself closed the
work, so there is nothing to wait for. A mandate counts as continued when its session went on,
or when a handoff of its session entered another session — the owner restarted that agent as a
new session that loaded the handoff, and the old session never grew.

**D3d — A thread is closed only on an observation.** Three review rounds on this change found
the same shape again and again: an error, a permission problem or an unreadable file read as
"nothing there", and "nothing there" closed threads. The merge therefore closes a thread only
when its source hands over an evidence line for it; a thread that was neither found nor given a
line stays, and is counted as kept. For the same reason an unreadable ledger file is moved
aside or left alone, never overwritten: an empty ledger would reopen every dropped thread.

**D4 — A person-driven session has two or more prompts whose `promptSource` is `typed` or
`queued`.** Counting any two prompts let SDK-driven runs in (584 sessions, 159 "cut off"); the
person-typed count is 236 and 14. A session is judged only after 24 hours of quiet, so a
session the fleet restores after a restart is not listed.

**D5 — No hook and no queue.** `session-distillation` planned a `SessionEnd` hook that queues
transcripts. A scan of seven days of transcripts by modification time took 9 seconds. The scan
keeps a cache (size and mtime per transcript) so an hourly run reads only what changed:
measured, a first scan of 49 projects took 56 seconds and the next one 7.

**D6 — Sources read through the modules that own the data.** Closing records through
`fleet/close_record.py`, engagements through `fleet/engagement.py`, the registry and ref
resolution through the helpers `progress_feed` already uses. No second parser for a file
another module owns.

**D7 — The header count is not capped.** The count is a measurement. What is capped is what
gets pushed to the owner, and that is `thread-ledger-judge-act`. The panel groups by project
and sorts by age so a large count stays readable.

**D8 — `drop` and `later` ship here; `continue` and `hand over` do not.** A list that cannot
be corrected for weeks goes stale and is ignored. Dropping with a reason and postponing are
plain state changes. Starting an agent needs the judge's one-line ask and belongs with it.

**D9 — Thread identity is a hash of source, project and the source's own key** (change name,
handoff id, close id, engagement id, session id). The same finding on the next scan is the
same thread, so `first_seen` and an owner's `drop` survive.

**D10 — A closed thread stays in the ledger.** Closed `by-trace` carries what was observed;
`dropped` carries the owner's reason. A deleted record and one never written look the same,
which is the bug register's rule too. The file stays small: hundreds of records per project.

## Risks / Trade-offs

- [A count in the hundreds numbs] → grouped by project and source, oldest first; `threads.skip`
  hides a project; the push is capped later.
- [Failed requests are mostly noise by now] → only failures of the last 30 days are listed; a
  bulk `drop --source request --project P` exists.
- [The transcript format changes] → a transcript with no `promptSource` field at all makes the
  session source report "shape not recognised" for that project instead of counting zero.
- [The scan is slow on a large session store] → the facts cache; a first read of a 15 GB store
  took about a minute.
- [Titles from private projects on the owner's screen] → they are the owner's own data, shown
  locally; logs and the API's status fields carry counts and ids only.

## Migration Plan

New files and a new timer; nothing existing changes. `set-threads setup --remove` takes the
timer away; deleting `~/.local/state/set-core/threads/` removes all state.

## Open Questions

- Whether `held` requests with `--batch release` should ever be listed. This design lists a
  held request only after 7 days, whatever its mode.
