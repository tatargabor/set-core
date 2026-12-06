## Context

The thread ledger after three changes: a script collects, GLM or Sonnet finds candidates in
session digests, a script checks traces, Sonnet judges, and the owner acts from the fleet panel,
the now card and a daily Discord post.

`set-copilot` keeps a recovery ledger per project with two states per recording: stitched, and
reviewed. The review is the expensive read that finds what was said and never reached the
notes, and it is meant to happen once per recording. Dictation files handed into a session sit
in the same ledger and show as "review pending", which for them means nothing.

The flagship rule of this repository applies: read their mechanism before designing ours, and
agree the extension on the channel.

A second half — one person reading another machine's ledger over ssh — was planned here and
dropped on the owner's decision of 2026-12-06: no shared view; each machine shows its own
threads.

## Goals / Non-Goals

**Goals:**

- A meeting recording nobody read shows up as a thread, and what a review found shows up as
  candidates, without set-core reading a recording.

**Non-Goals:**

- Stitching, grading or reviewing recordings — `set-copilot` does that.
- Any view of another machine's ledger.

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

## Risks / Trade-offs

- [`set-copilot` cannot tell a meeting from a dictation today] → then task 0.1's answer is a
  small change on their side, and this change waits for it.
- [Reviews are pending for most recordings] → then the first effect of the meeting source is a
  list of unreviewed meetings, which is the true state.

## Migration Plan

Additive and off by default: the meeting source is `off` for a project without the agreed
command.

## Open Questions

1. **Does `set-copilot` want to deliver findings itself** (push into the ledger through a
   command of ours) rather than be read? Task 0.1 asks.
