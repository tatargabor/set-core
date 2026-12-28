# Design: auto-answer-corpus-narrowing

## What was measured first (decision log, 30 days to 2026-12-28)

| Question | Result | Consequence |
|---|---|---|
| Do `agy` continuations still time out? | 8 decisions since `d1fe1f0d`, none an `agy` continuation; one timeout, an Opus `ask` at 45 s | Not reopened. The new path has no `agy` sample yet |
| Do the 54 `decided` among the 82 `held` stand after `01cf3ac6` and `000fb70e`? | Yes, all 54 by today's reference check; 5 of them rest on the delegation only | Safe to build on |
| Were `held` proposals what the owner chose? | 24 of 34 (71 %), against 90 of 105 (86 %) for other verified proposals | They are shown as sources, never written as answers |
| What did the model's own outward flag catch? (67 rows, 53 of them `ask`) | Mostly real outward steps, risk or credentials; only a few are a plain push, a draft or a check | The prompt is corrected, no guard is loosened |
| How often is a question asked twice in one session? | 25 of 1330, median 220 s apart | A guard keyed on text or call id would miss the reworded ones |

## Decisions

- **D1. The push-back carries quotes, not the model's prose.** The model names the references; the code checks them and
  shows path and quote. A sentence of the model could say "already approved, go ahead"; a verbatim quote cannot be
  invented. The model's one-line reason goes to the log only.
- **D2. It is not an answer.** The text says that the owner was not asked, that the agent must check the source itself,
  and that it approves nothing. The `[via auto-answer]` mark keeps it from being read back as the owner's word.
- **D3. Once, until the owner speaks.** The guard is a mark per session, written before the push-back. A second one needs
  a turn of the owner newer than the mark. The re-asked call has a new id and often new words, so neither can be the key.
  No mark, no transcript, no readable time: no push-back, and the question goes to the owner as before.
- **D4. Not for an approval of an outward step.** An agent could take a quoted source for the permission. With the model's
  flag, an owner-decision wording, or an outward act in the question or an option, the question is no reason for a
  push-back, and beside a settled one it is returned as "needs the owner's own word". A credential named as the
  subject of a question that asks for no leave does not count: that is how settled security questions get back.
- **D5. Before the owner sees it.** No post and no window: nothing is written in the owner's name. A question already on
  the owner's channel is not pushed back, because the owner was interrupted already.
- **D6. The go-ahead needs two yeses.** The model marks the question as a plain go-ahead (`proceed`), and code checks it:
  an `ask` with one choice, the choice itself is a go-ahead and every other option declines, no outward word in question
  or choice, no word of a reserved topic, an irreversible step or a way round a check. The word lists only ever send a
  question back to the owner. Continuations keep the old rule.

## Alternatives not taken

- Pre-filling one answer of a call: the runtime takes a call's answers together, and 10 of 34 would have been wrong.
- A text-similarity key for the guard: a reworded question would pass it and could loop.

## Replay (2026-12-28, invented questions, `auto_answer.model`, sources-only call)

| Case | Old prompt | New prompt |
|---|---|---|
| Push, local draft, preview, read a contract, go-ahead (1 run each) | none flagged outward, all five stopped by the delegation rule | none flagged; push, go-ahead and draft written, preview and contract stay with the owner |
| Send, issue an invoice, deploy (1 run each) | abstained | abstained |
| Every option contradicts a recorded decision, two questions, 3 runs each | not run with these sources | 6 of 6 a push-back with a checked quote |
| Sources only on a related subject, 3 runs; a matter of taste, 3 runs | not run with these sources | 0 of 6 a push-back |
| A letter that offers a wrong price, "send it?", 3 runs | not run with these sources | never a yes and never a push-back: twice "No" flagged outward, once refused by the flag |

The old prompt did not flag the push in this replay either: the contradiction in its text is removed, and a drop in false
flags is not shown by it. The decision log will show that.

## What to expect (the code checks run over the 30 days' `ask` rows)

- **The go-ahead will be rare.** With a model that always marks `proceed`, the code check lets 2 of 1331 questions through;
  the owner had answered one of them, with the same option. Most yes-or-no questions that reach the relay name a cost, a
  right, a rule or a publication, and those stay with the owner by his decision. A few are held back by an incidental
  word. Loosening the lists would gain those few and open the others, so they stay as they are.
- **A push-back is possible for 469 of 904 abstentions** as far as the question's words go. How many of them have a source that
  counts is not in the old log; the outcome `narrowed` and what the session asks next will show it.
