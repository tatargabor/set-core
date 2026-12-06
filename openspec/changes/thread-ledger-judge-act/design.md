## Context

Step four of the thread ledger and its surfaces. The inputs are thread records in the user's
local state directory: collected threads (a stale change, a handoff nobody took up) and
candidates found by reading (a quote, a state word, a trace result). The research
(`docs/research/unfinished-threads-2026-12-06.md`) did not measure merging at all: no thread
was followed across sessions. That is the part of this change most likely to need tuning, and
the design keeps it reversible.

Rules that bind it:

- A verdict comes from Anthropic, never from GLM (`model-routing`).
- The now card shows one item, never a list, and persists no item content.
- Nothing derived from a project's sessions is written into a repository or a log.
- set-core starts work only when a person chooses it.

## Goals / Non-Goals

**Goals:**

- One thread per piece of work, with one line saying what was asked.
- The owner sees a few threads a day where he already looks, and can act on each in one step.
- A wrong judgement can be undone: nothing the judge decides is destructive.
- The feature notices when it is producing noise and stops pushing.

**Non-Goals:**

- A model deciding that work is finished. Closing stays with the trace check and the owner.
- Starting agents automatically, or ranking threads by importance.
- Acting on a thread from Discord. The post is read-only in this change.
- Recorded meetings and other machines (`thread-ledger-meetings-shared`).

## Decisions

**D1 — The judge reads records, not sessions.** Per project it gets, for each open candidate
and each open collected thread: id, title, quote, state word, trace result, origin kind,
`first_seen`, the number of sessions. That is small, and it keeps the expensive model away
from bulk text. Alternative considered: give the judge the digests again — rejected; it would
repeat the finder's reading at Sonnet's price.

**D2 — Three outcomes, none of them "done".** `keep` with an ask of at most 20 words;
`duplicate-of <id>`; `not-a-thread` with one of `finished-in-digest`, `not-an-ask`,
`too-vague`. A judge that could close work as done would be a model verdict on completion with
no evidence behind it. `finished-in-digest` rejects a *candidate* (the finder misread the
session); it does not close a thread.

**D3 — Rejected is a state, not a deletion.** A rejected candidate is closed with kind
`rejected` and the reason, listed by `set-threads list --rejected`, and brought back by
`set-threads restore <id>`. The fail direction to guard is hiding real work; a rejection that
can be read and undone is the guard. `status` reports the rejected share per run, so a judge
that rejects almost everything is visible.

**D4 — Merging stays inside a project; the engagement ledger links projects.** Two candidates
in different projects that look alike may be two halves of one piece of work or two unrelated
asks; a model guessing across projects also means sending two projects' records in one call. A
thread whose state word is `handed-to-another-agent` is linked by script to an engagement
between the two projects opened during the session. The link is shown; the threads stay two.

**D5 — A merge keeps everything.** The kept thread takes the union of sessions and quotes and
the earliest `first_seen`; the folded record stays in the ledger pointing at it. Undoing a merge
is `restore` on the folded record.

**D6 — Continue builds a mandate from the thread.** Goal: the ask. `done_when`: the closing
trace when the thread has one. The start prompt names the origin: `/handoff <id>` for a handoff
thread, the change name for a change thread, the session id and the quote for a found thread.
The agent starts through the fleet's existing start path in the thread's project. The thread
becomes `in-progress` with the mandate id. When that mandate ends and no trace has closed the
thread, it returns to `open` carrying a note that an agent ended on it — an agent's own "done"
is not evidence.

**D7 — Hand over is a batched request.** `set-fleet-ask <project> --batch` with the ask, so no
session is started just to receive it. The thread becomes `handed-over` with the engagement id.
It returns to `open` when the engagement fails, is answered, or has waited
`threads.handover_days`. An answer does not close the thread; the owner sees it once and
decides.

**D8 — The now card takes threads as its last framework source, capped.** After the existing
sources, oldest first, at most `threads.card_max` (default 3) new thread items a day. The card
keeps its rules: one item at a time, state keyed by opaque ids. The thread's ask comes from the
ledger at display time; the card stores nothing of it. The card's Later stays card-held, as for
every other item.

**D9 — The Discord post carries the ask and nothing verbatim.** Project, age, ask, and the
total count. No quote and no pointer: a quote is a person's or a client's own words, and a
pointer is a path. The quote is on the fleet panel, next to the ask, where the reader can
compare the two. `threads.push.skip` keeps a project's threads out of the post entirely.

**D10 — The selection is the three oldest and the three newest.** Old threads are the ones
decaying; new ones are still cheap to pick up. No model ranks them. The post is skipped when
the selected ids equal the last post's.

**D11 — The push pauses on its own evidence.** When more than half of the owner's last 20
actions on pushed threads were Drop, the Discord post and the card source stop, and the header
and `status` say `paused: noisy`. `set-threads push --resume` starts them again. The research
set this rule from the removed memory subsystem's history: 187 injected lines, one fact.

**D12 — Only changed records are judged.** A content hash per record; a nightly run after the
finder; `threads.judge.max_calls` bounds it; one call at a time.

## Risks / Trade-offs

- [The judge merges two different asks] → the merge is recorded and undone by `restore`;
  quotes of both stay visible on the kept thread.
- [The judge rejects real work] → rejected records are listed and counted; restoring is one
  command.
- [The ask says more than the quote] → the panel shows both; Discord shows only the ask, which
  is the accepted cost of D9.
- [Continue starts an agent on a stale ask] → it needs a person's click each time; the start
  prompt carries the quote and the trace so the agent re-checks first.
- [Card fatigue] → the daily cap, the noise pause, and Later.
- [A thread is handed over and forgotten there] → it returns after `threads.handover_days`.

## Migration Plan

Additive. Applied only after the owner's verdict in `thread-ledger-find` task 5.4. Without
`set-threads setup --channel` nothing is posted; `threads.card_max 0` keeps threads off the
card. The judge's decisions are all reversible in the ledger.

## Open Questions

- Whether acting from Discord (numbered reactions, as the question relay does) is wanted once
  the read-only post has been used for a while.
- Whether the Discord post may carry the quote for projects the owner marks as his own.
