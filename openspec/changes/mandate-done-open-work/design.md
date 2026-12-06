## Context

`_done` (`lib/set_orch/fleet/mandate_cli.py`) runs three steps with nothing between them: post
to the requester, `store.end(..., "agent-done")`, stop the label. The stop is immediate
(SIGTERM, 5 s, SIGKILL of the whole scope), so the calling session's background shells die and
the step's own tool result is often not recorded. `close_record._open_work(mandate)` already
counts ticked and unticked lines of `<cwd>/openspec/changes/<change>/tasks.md`, but only inside
`build`, after the decision to end has been taken.

## Goals / Non-Goals

**Goals:** the done step cannot end a mandate whose measurable work is open; a partial result
has a form that keeps the session; an open-work close is visible.

**Non-Goals:** starting a successor automatically; changing how the stop itself works (its
timing, or a stop-when-idle); measuring in-process subagents; guessing open work for a mandate
that declares no change.

## Decisions

1. **Measure first, with the function the closing record already uses.** `_open_work` is
   exported as `open_work(mandate)`; `_done` calls it before the post. One measurement, two
   users: the refusal and the record cannot disagree.
2. **Refuse on what was measured, say what was not.** `unticked > 0` refuses. `unmeasured`
   (no change declared, change not found, no cwd) does not refuse — there is nothing to name —
   and the step prints that open work was not measured and why. Fail direction: an unmeasured
   mandate closes as before, announced; it is never reported as "nothing open".
   **A measurement that FAILED refuses** (two review rounds, 2026-12-06): an error, an unknown
   reason, a declared name that is not a plain folder name (`unsafe-change-name`), a tasks file
   that is there and unreadable (`change-unreadable`). "Not found" stays a go-on, so an unsafe
   name must not be folded into it — that was a fail-open route the first fix opened.
3. **Background commands: the session's other tool shells.** The step walks its own parent
   processes up to the one that has a runtime session record (`~/.claude/sessions/<pid>.json`),
   and counts that process's other shell children that are not its own ancestors. The exact
   shape of such a child is MEASURED during implementation on a live session and written into
   tasks.md; if the session process cannot be found, the step says background work was not
   measured and goes on (there is nothing to look under — refusing would make the step
   impossible wherever the runtime keeps no such record). If the session process IS found and
   its tree is past the bounds (5000 processes, 32 levels) or a read fails, the step refuses:
   a large tree is what heavy work looks like. The inbox waiter (`sac wait`) is left out only
   when it is the agent's whole command, read out of the wrapper's `eval '<command>'` link
   (measured on 16 live tool shells: 6 waiters, 0 unrecognised wrappers); a wrapper that is
   not recognised falls back to a substring match, so the step stays callable. Alternative rejected: the runtime record's `status == "shell"` — the
   step itself runs inside a tool call, so the record says `busy` at that moment.
4. **`--partial` is a flag of `done`, not a new command.** The agent already knows `done`; the
   refusal message names the flag. It posts `[partial] <label> (mandate <id>): <line>`, always
   waking (a requester must see that work is left), appends `{at, line}` to the mandate's
   `partials`, and returns 0. It needs the same open `work` mandate with a requester as `done`.
5. **The flag is on the measurement, not on the reason.** `flagged()` adds `open-work` when
   `open_work.value.unticked > 0`. After decision 2 an `agent-done` close can no longer carry
   it, except for records written before this change — which is how the 31 measured ones become
   visible — and for the time-bound closes, which are already flagged `cut`.
6. **Exit codes:** 0 done or partial sent; 1 the post failed (as today); 2 not an agent that
   may call it (as today); 3 refused for open work.

## Risks / Trade-offs

- An agent whose remaining tasks are somebody else's (an owner's step) can no longer `done`:
  it reports `--partial` and stays until the idle bound closes it, flagged. That is the visible
  outcome the owner asked for; the opposite direction is B-205.
- The background check reads process tables of one runtime's internals. It is announced when it
  cannot measure, and a test holds the shape it was measured on.
- A refused agent may loop on `done`. The message says exactly what to do next, once.
