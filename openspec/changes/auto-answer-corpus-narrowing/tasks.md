# Tasks: auto-answer-corpus-narrowing

- [x] 1.1 Re-measure the audit's rows after `d1fe1f0d`, `01cf3ac6` and `000fb70e` (design.md) [REQ: a-partly-settled-question-is-pushed-back-to-the-agent-once]
- [x] 1.2 `auto_answer.py`: narrowing in the prompt and the parser, `narrow_refusal`, `narrow_text` [REQ: a-partly-settled-question-is-pushed-back-to-the-agent-once]
- [x] 1.3 `auto_answer_worker.py`: the push-back with its once-until-the-owner-speaks mark, the log outcome [REQ: a-partly-settled-question-is-pushed-back-to-the-agent-once, the-decider-is-the-relay-s-outbound-and-forwards-to-the-operator-s, without-a-forward-command-an-unanswerable-question-goes-back-to-the-terminal, outward-and-irreversible-steps-are-never-answered-automatically, an-automatic-answer-is-proposed-before-it-is-written-and-a-human-answer-wins, an-unanswerable-call-is-deferred-while-the-owner-is-away, a-question-in-local-mode-is-decided-here-or-returned-to-the-terminal]
- [x] 1.4 Outward acts in the prompt follow `allow_families`; drafts and checks are not outward [REQ: the-model-is-told-what-is-outward-on-this-machine]
- [x] 1.5 The go-ahead on the delegation: built, measured, taken out (design.md); "anything else?" held to its purpose [REQ: a-delegation-only-answer-is-proposed-never-written]
- [x] 1.6 The re-ask instruction in `wait_detect.py` [REQ: the-re-ask-asks-only-what-is-still-open]
- [x] 1.7 Unit tests for every scenario, and the auto-answer row of `docs/reference/capabilities.md` [REQ: a-partly-settled-question-is-pushed-back-to-the-agent-once]
- [x] 1.8 Replay: the old and the new prompt on the same questions, real model [REQ: the-model-is-told-what-is-outward-on-this-machine]
- [x] 1.9 A `sonnet` review of the diff, findings fixed [REQ: a-delegation-only-answer-is-proposed-never-written]

  Three critical findings, all in the go-ahead: irreversible steps, topics with a prefix or an unlisted form, and a choice
  between two ways to go on passed. Three warnings: an approval asked with other options than "yes", an outward question
  beside a settled one, and a wrong label on the words of a lead's session. All fixed, each input is a test.
- [x] 1.10 Seven rounds of verification; what they found is fixed or taken out [REQ: a-partly-settled-question-is-pushed-back-to-the-agent-once, a-delegation-only-answer-is-proposed-never-written]

  Taken out: the go-ahead (above). Fixed, each input a test: approvals of outward steps that a negation or another wording
  hid from the push-back, quotes shown without what reverses them, a malformed reply that stopped the worker, the lost
  outward flags of an abstention and of a reading from the lead, a question the owner had seen already, main requirements the push-back contradicted, and "anything else?" beside another request.
