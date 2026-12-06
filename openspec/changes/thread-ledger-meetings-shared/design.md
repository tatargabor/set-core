## Context

The thread ledger after three changes: a script collects, GLM or Sonnet finds candidates in
session digests, a script checks traces, Sonnet judges, and the owner acts from the fleet panel,
the now card and a daily Discord post. All of it reads one machine's sessions.

Two facts about the surroundings:

- `set-copilot` keeps a recovery ledger per project with two states per recording: stitched,
  and reviewed. The review is the expensive read that finds what was said and never reached the
  notes, and it is meant to happen once per recording. Dictation files handed into a session
  sit in the same ledger and show as "review pending", which for them means nothing.
- `usage-history-remote-hosts` reads another machine over ssh on a host list the owner keeps in
  local settings, names an unreachable host as such, and writes nothing on the host.

The flagship rule of this repository applies to the first: read their mechanism before
designing ours, and agree the extension on the channel.

## Goals / Non-Goals

**Goals:**

- A meeting recording nobody read shows up as a thread, and what a review found shows up as
  candidates, without set-core reading a recording.
- One person can look at another machine's open threads when that machine's owner allows it.

**Non-Goals:**

- Stitching, grading or reviewing recordings — `set-copilot` does that.
- A merged ledger, or any copy of another machine's threads on this one.
- Acting on another machine's threads from here.
- Syncing ledgers through a repository or the bus.

## Decisions

**D1 — The meeting source calls the recording owner's command and nothing else.** The source
runs a read command `set-copilot` declares, per project, and takes from its answer: which
recordings are meetings, whether each was reviewed, and the findings of the reviewed ones. It
never opens a recording, a transcript or a stitched file. Alternative considered: parse
`recovery-log.jsonl` directly — rejected; it is another project's file, and it cannot tell a
dictation from a meeting.

**D2 — The command's shape is agreed before anything is built.** What is needed is listed in
task 0.1 and sent to `set-copilot` over the bus. If their existing `recovery status --json`
already carries it, the source uses that; if not, the smallest addition on their side is theirs
to design.

**D3 — An unreviewed meeting is a script-found thread; a finding is a candidate.** The first
needs no model here. The second enters the same path as a candidate found in a session: the
quote rule (the finding's own verbatim words must be present), the trace check, the judge. A
finding with no verbatim words is dropped and counted, as in `thread-finder`.

**D4 — A remote ledger is read by running that machine's own `set-threads`.** Over ssh:
`set-threads list --json --shared`. The other machine does its own scanning, finding and
judging; this one only asks for the result. Alternative considered: send this machine's scanner
over ssh as the usage chart does — rejected, because a ledger is the product of nightly model
runs and the owner's own drops, which a one-shot scan cannot reproduce.

**D5 — Opt-in on both sides.** This machine reads only hosts in `threads.hosts` (empty by
default; an entry is a `heavy_runs.hosts` name or a `{name, ssh}` pair, never from code or a
committed file). The other machine answers `--shared` only when its `threads.share` is `on`,
and may limit it with `threads.share.projects`. A person's quotes are that person's words;
whether a colleague may read them is for the machine's owner to say.

**D6 — Shown, never stored.** A host's answer is held in memory for at most ten minutes for the
API response. It is not written to the local ledger, a log or a cache file. This is the same
line the framework draws for a consumer's data: display at run time, persist nothing.

**D7 — Read-only.** Continue, Hand over, Drop and Later act on the local ledger only. A thread
of another machine points at a session or a handoff that is not on this disk, and its owner's
drop decisions are theirs.

**D8 — The header count stays local.** A remote count appears only inside the panel when a host
or "all" is chosen, each source with its own state.

## Risks / Trade-offs

- [The two machines are not reachable over ssh] → open question 1; nothing is built until it is
  answered. The design does not fall back to a second transport by itself.
- [`set-copilot` cannot tell a meeting from a dictation today] → then task 0.1's answer is a
  small change on their side, and this change waits for it.
- [A shared ledger leaks a client's words to a colleague who should not see them] →
  `threads.share` is off by default and can be limited to named projects.
- [The same thread on both machines] → shown twice, each under its source. Merging across
  machines is not attempted.
- [Reviews are pending for most recordings] → then the first effect of the meeting source is a
  list of unreviewed meetings, which is the true state.

## Migration Plan

Additive and off by default: no host is read until `threads.hosts` names one, no ledger is
shared until `threads.share on`, and the meeting source is `off` for a project without the
agreed command.

## Open Questions

1. **How is the second person's machine reached?** This design assumes an ssh alias, as for a
   heavy-run host. If there is none, the alternatives are the bus or doing without a shared
   view. The owner decides; task 0.2.
2. **Does `set-copilot` want to deliver findings itself** (push into the ledger through a
   command of ours) rather than be read? Task 0.1 asks.
3. **Whether a colleague's ledger should be able to hand a thread over to this machine.** Not
   in this change.
