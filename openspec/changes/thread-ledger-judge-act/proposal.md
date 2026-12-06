## Why

After `thread-ledger-collect` and `thread-ledger-find` the ledger holds collected threads and
unjudged candidates. Three things are still missing, and without them it is one more list:

- the same piece of work appears once per session that touched it, and nothing merges it;
- nobody has said which candidates are real, and by the model-routing rule GLM must not;
- the owner can read the list but cannot act on it, and it reaches him only if he opens it.
  The fleet's own measurement (`fleet-now-card`, 2026-10-29) was that a visible question is
  answered in a median of 3 minutes while a list nobody opens waits for weeks.

The owner decided on 2026-12-06 that the result goes to the now card and the existing Discord
board, with no new page.

This is the third of four changes.

## What Changes

- A **judge** run, on Sonnet through the Anthropic-only path, over thread records (never
  transcripts): it keeps a candidate as a thread with a one-line ask, folds it into an existing
  thread as a duplicate, or rejects it with a reason from a fixed set. It never closes work as
  done; only a trace or the owner does.
- Rejected candidates stay in the ledger, can be listed and can be restored.
- Merging stays inside one project. A link between two projects comes from the engagement
  ledger, by script.
- Four **actions** on a thread, each only on a person's choice: **Continue** (start an agent
  through the fleet with the thread as its mandate), **Hand over** (a batched request to the
  project that owns it), **Drop** and **Later** (from `thread-ledger`).
- Judged threads become a **framework source of the now card**, a few new ones a day.
- A **daily Discord post** through the question relay's bot: the few oldest and the few newest
  open threads, as project, age and ask. No quote, no pointer.
- The push **pauses itself** when the owner drops most of what it shows, and says so.

## Capabilities

### New Capabilities
- `thread-judge`: what the judge reads, the model it runs on, its three outcomes, merging,
  rejected candidates, and its budget.
- `thread-actions`: Continue and Hand over, the states they put a thread in, and the rule that
  nothing starts without a person.
- `thread-push`: the daily Discord post, its cap, what it never carries, and the noise pause.

### Modified Capabilities
- `fleet-now-card`: judged threads are added as a framework source with a daily cap and their
  own actions.

## Impact

- New: `lib/set_orch/threads/judge.py`, `actions.py`, `push.py`, the judge prompt as a
  framework-owned file; `set-threads judge`, `continue`, `handover`, `restore`, `push`;
  action endpoints under `/api/fleet/threads/`; Continue and Hand over on the fleet panel rows;
  a now card source; unit tests on both sides.
- Uses: the Anthropic-only headless runner (`set-verdict`), the fleet's agent start and mandate
  record, `set-fleet-ask --batch` and the engagement ledger, the relay's Discord bot, the now
  card's merge.
- Model use: Sonnet at night, bounded by `threads.judge.max_calls`.
- New local settings: `threads.judge.*`, `threads.card_max`, `threads.push.*`,
  `threads.handover_days`.
- Depends on `thread-ledger-collect` and `thread-ledger-find`, and on the owner's verdict
  recorded in task 5.4 of `thread-ledger-find`.
