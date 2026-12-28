# Design: local-auto-mode

## D1. One derived mode, no new key

`question_relay.mode(get)` returns:

| relay enabled and ready | `auto_answer.enabled` | mode |
|---|---|---|
| yes | any | `relay` |
| no | true | `local` |
| no | false or unset | `off` |

A relay that is enabled but incomplete falls to `local` when Auto Mode is on, and is `off`
otherwise, as today. A third switch was rejected: two switches whose product decides the behaviour
is what the owner already thinks the header shows.

`permission_verdict.enabled` keeps its meaning. It decides whether the verdict pass may write an
Allow; the mode decides whether the carrier runs at all.

## D2. Local mode narrows the decider through its getter

The worker reads all of its settings through one getter. In local mode it gets a wrapped one:
no forward command, a veto window of at most 10 s, a decision bound of at most 45 s. The existing
path "no forward command and no automatic answer: release" then does the rest, unchanged.

- 10 s, because the picker is hidden while the hook holds the question and the owner may be looking
  at that terminal. Enter in a fleet terminal already releases it at once.
- 45 s, because the measured decision time is 10 s at the median and 27 s at the 90th percentile.
- A decision that starts locally stays local. When the relay is switched on meanwhile, the hook
  lets the question go as an unfinished wait and the pull-in relays it. An `agy` question goes to
  its picker instead, because the pull-in cannot tell whether an `agy` question is still open.
- A cancelled proposal releases the question, because nobody else was asked.

The hook's own limit in local mode is 150 s: two decisions (`worker-lead-consultation`), the window and the lookups. On the relay a dead worker costs nothing, because the
question is on the channel; at the desk it would hide the question for 55 minutes.

## D3. A switch turned off while a question waits

The waiting record says which mode it started in (`target: "local"`). A question handed over on the
relay is released when the relay is switched off, even with Auto Mode on: its answer can no longer
come from the channel. A local one is released when both switches are off.

## D4. Permissions in local mode

The record is written without running the outbound: the decider never answers permissions (0 of 146
in 30 days), so running it is a model call with a known result. The verdict pass runs, and the wait
goes on so that the dashboard's Allow, Deny and Allow + remember work. The dialog is live throughout.
The ask-reason store follows the mode too. The verdict pass must see the reason a gate gave: without
it the pass would judge a refused command as if no gate had objected.

## D5. What stays relay-only

Continuations, one-way notifications and the pull-in. A finished turn is not an interruption, and
answering "what next?" at the desk starts work nobody asked for.

## D6. `agy`, as measured on 1.6.4 (2026-12-28, scratch workspace)

- `PreToolUse` fires for `ask_question` with `toolCall.args.questions[]` =
  `{question, options: [string], is_multi_select}`.
- A hook that slept 45 s and returned `{"decision":"deny","reason":"… Q1 answer: \"Blue\" …"}`
  delivered: the model went on with Blue and did not ask again. `overwrite` changes arguments and
  cannot carry an answer.
- `Stop` returning `{"decision":"continue","reason":…}` re-entered the turn; the next `Stop` had
  `continuationActive: true`.
- There is no `PermissionRequest` event. The fleet starts every `agy` with
  `--dangerously-skip-permissions`, so its sessions raise no prompt. An `agy` started by hand
  without the flag keeps its prompts in its terminal: a known limit, stated in the reference.

An answer therefore reaches the model as a refused call with a reason. The text says that the
answer is the owner's or the decider's and that the question must not be asked again.

## D7. The decision for an `agy` session runs on the verdict model

An `agy` session cannot be forked. Its decision was a clean call with the conversation in the prompt,
on the session's own model. The first one ever made (2026-12-28, live) did not finish in 45 s, and
that call had no tool limits: a plain `agy -p` can write files. It now runs as the sources-only
fallback does, on `auto_answer.model` (Sonnet) with reading as its only tool. The model-routing rule
says the same: an answer others act on without checking is not made by a session on another provider.

## Risks

- A wrong automatic answer at the desk is less visible than on a phone. The transcript carries the
  `[via auto-answer — reason]` mark, and the panel lists the decision.
- A hidden picker for up to 150 s. Enter in a fleet terminal and "to terminal" in the panel release it.
