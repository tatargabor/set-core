# Tasks: local-auto-mode

## 1. Core (Layer 1)

- [x] 1.1 `question_relay.mode()`, `still_on(target)`; the question hold in local mode: built-in decider as outbound, off-list check, 150 s limit, no pull-in after the limit [REQ: one-mode-decides-what-the-carriers-do]
- [x] 1.2 The worker's local getter: no forward, window at most 10 s, decision bound at most 45 s [REQ: a-question-in-local-mode-is-decided-here-or-returned-to-the-terminal]
- [x] 1.3 `permission()` / `hand_over_one()` / `wait_one()` in local mode [REQ: a-permission-prompt-in-local-mode-gets-the-verdict-pass]
- [x] 1.4 `wait_detect.decide()`: mode, off list, local instruction [REQ: the-detector-acts-only-while-the-relay-or-auto-mode-is-on]
- [x] 1.5 The four Claude Code carriers read the mode; ask reasons are stored in local mode [REQ: one-mode-decides-what-the-carriers-do]
- [x] 1.6 `set-hook-agy-session`: `ask_question` on `PreToolUse`, the detector on `Stop`; `install.sh` writes the session block [REQ: an-agy-question-goes-through-the-same-relay-code]
- [x] 1.7 The decision for an `agy` session runs on `auto_answer.model`, read-only [REQ: the-decision-for-an-agy-session-runs-read-only-on-the-verdict-model]

## 2. API and web

- [x] 2.1 `auto_answer_worker.status()`: `mode`, `away` [REQ: the-fleet-shows-the-mode-in-effect]
- [x] 2.2 Header wording for the two controls and the expired away line [REQ: the-fleet-shows-the-mode-in-effect]

## 3. Proof

- [x] 3.1 Unit tests for every scenario; prove the new ones fail without the change
- [x] 3.2 Web tests, `tsc -b`, `web/dist` build
- [x] 3.3 A `sonnet` review of the diff, findings fixed

  Two critical findings, both a switch flipped during a wait: Auto Mode off during a decision posted the
  question to the channel, and the relay switched on during a local wait lost it. Also: a cancelled
  answer kept the picker hidden, a crash in the `agy` hook refused the question, and an agent on the off
  list could get an automatic Allow. Each has a test; 21 mutations, all caught.
- [x] 3.4 Live: a Claude Code question and an `agy` question with the relay off, one decided and one released; the `agy` hooks file installed

  2026-12-28, relay off, real hooks: a question the rules answer was written in 18 s with its source; a
  matter of taste was back at the terminal in 6 s. A real `agy` 1.6.4 session: a prose question was
  continued and asked with `ask_question`; a decidable one was decided in 3.5 s and the model went on
  with the answer. `agy` also held a hook for 660 s and used its answer.
- [x] 3.5 Look at the header in the browser
  Seen 2026-12-28 on the running dashboard: the control is lit, its title says "on this machine only";
  the panel shows the local line, the expired away time and "window 10s", and nothing under it moves.
- [x] 3.6 Reference docs: `docs/reference/configuration.md`, the `agy` permission limit
