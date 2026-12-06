## 1. Evaluator module (Layer 1)

- [x] 1.1 Create `lib/set_orch/fleet/permission_verdict.py` with the config readers (`enabled`, `model`, `timeout_s`, `min_confidence`, `daily_max`, `repeat_notify_after`, `notify_window_s`), all fail-closed except `daily_max` (no allowance by default since 2026-12-06), default off [REQ: the-permission-verdict-pass-is-off-by-default-and-off-changes-nothing]
- [x] 1.2 Fingerprint a prompt (project + tool + `fold()`ed command + ask-reason source) and persist per-fingerprint counts with last-seen ageing in the relay state dir [REQ: a-recurring-block-is-reported-to-the-project-that-owns-it]
- [x] 1.3 Build the evaluator prompt (tool, masked command excerpt, ask reason) and parse the reply into verdict/confidence/reason; unparseable, missing, or low-confidence replies become `dangerous` [REQ: a-permission-prompt-is-judged-before-it-can-be-allowed]
- [x] 1.4 Pattern gate: run the decider's compiled outward families plus never-patterns over the command and the ask reason BEFORE any model call; a hit blocks the allow outright, with no per-family opt-out [REQ: outward-and-irreversible-acts-are-never-auto-allowed]
- [x] 1.5 Headless launch through the provider resolver on an Anthropic provider with foreign env keys removed, default model `sonnet`; terminate the process group at the time bound; enforce the per-day allowance before allowing [REQ: the-evaluator-runs-bounded-on-a-provider-that-is-not-the-glm-endpoint]
- [x] 1.6 Append every auto-allow to the ledger (fingerprint, masked excerpt, verdict, reason, provider/model, time); no raw command beyond the excerpt, no transcript content [REQ: every-auto-allow-is-ledgered]
- [x] 1.7 Send the repeat notification as a fleet fact (`set-fleet-ask <project> --fact`), at most once per fingerprint per notification window [REQ: a-recurring-block-is-reported-to-the-project-that-owns-it]

## 2. Carrier wiring

- [x] 2.1 Call the pass from `question_relay.permission()` after `hand_over_one`, so the record is visible before the evaluator starts; on a clean benign verdict write the Allow answer attributed to the pass, never overwriting an existing answer [REQ: a-benign-verdict-allows-once-and-a-human-answer-wins]
- [x] 2.2 Keep the off path and every failure path byte-identical to today's behaviour: the record simply waits for the human [REQ: the-permission-verdict-pass-is-off-by-default-and-off-changes-nothing]
- [x] 2.3 Log with contextual fields (fingerprint, verdict, elapsed) at INFO for allows and WARNING for skips; no command text in log lines [REQ: every-auto-allow-is-ledgered]

## 3. Tests (unit)

- [x] 3.1 Parse paths: benign, dangerous, unparseable, missing confidence, below the bar — only the first allows [REQ: a-permission-prompt-is-judged-before-it-can-be-allowed]
- [x] 3.2 Pattern gate: push / deploy / delete / credential commands are never allowed even with a benign verdict; the gate runs without a model call [REQ: outward-and-irreversible-acts-are-never-auto-allowed]
- [x] 3.3 Concurrency: an answer already present (channel or terminal) wins; the pass writes nothing [REQ: a-benign-verdict-allows-once-and-a-human-answer-wins]
- [x] 3.4 Budget and bounds: timeout and spent daily allowance leave the record waiting, and the skip is logged [REQ: the-evaluator-runs-bounded-on-a-provider-that-is-not-the-glm-endpoint]
- [x] 3.5 Fingerprint: distinct commands count separately; the threshold fires one fact per window, not two [REQ: a-recurring-block-is-reported-to-the-project-that-owns-it]
- [x] 3.6 Regression: the decider (`auto_answer.exclusion`) still excludes every permission prompt [REQ: outward-and-irreversible-steps-are-never-answered-automatically]
- [x] 3.7 Off-by-default: no config → no evaluator launch, behaviour identical to the pre-change path [REQ: the-permission-verdict-pass-is-off-by-default-and-off-changes-nothing]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN no `permission_verdict.*` key is set and a permission prompt is relayed THEN the prompt waits for a human answer, and no evaluator is started [REQ: the-permission-verdict-pass-is-off-by-default-and-off-changes-nothing, scenario: off-by-default]
- [ ] AC-2: WHEN the switch reads as an unreadable value THEN the pass stays off and the prompt waits for a human answer [REQ: the-permission-verdict-pass-is-off-by-default-and-off-changes-nothing, scenario: a-broken-config-leaves-it-off]
- [ ] AC-3: WHEN a hook raises "ask" on a routine git status command and the evaluator returns `benign` at high confidence THEN the carrier may allow the prompt as its own answer [REQ: a-permission-prompt-is-judged-before-it-can-be-allowed, scenario: a-paranoid-gate]
- [ ] AC-4: WHEN the evaluator's reply is empty or malformed THEN the verdict counts as `dangerous` and the prompt waits for a human answer [REQ: a-permission-prompt-is-judged-before-it-can-be-allowed, scenario: an-unparseable-reply]
- [ ] AC-5: WHEN the command is a `git push` and the evaluator returns `benign` at high confidence THEN no auto-allow is written and the prompt waits for a human answer [REQ: outward-and-irreversible-acts-are-never-auto-allowed, scenario: the-model-says-benign-the-pattern-says-push]
- [ ] AC-6: WHEN the hook's ask reason says the command would delete data and the evaluator returns `benign` THEN no auto-allow is written [REQ: outward-and-irreversible-acts-are-never-auto-allowed, scenario: deletion-in-the-ask-reason]
- [ ] AC-7: WHEN the verdict is `benign`, no pattern hits, and no answer exists when the pass finishes THEN the Allow answer is written, attributed to the pass, and the agent continues [REQ: a-benign-verdict-allows-once-and-a-human-answer-wins, scenario: nobody-answers-first]
- [ ] AC-8: WHEN the operator answers Deny on the channel while the evaluator runs THEN the operator's answer stands and nothing is overwritten [REQ: a-benign-verdict-allows-once-and-a-human-answer-wins, scenario: the-operator-answers-first]
- [ ] AC-9: WHEN the operator allows the dialog at the terminal before the pass writes THEN the terminal's answer stands and the pass writes nothing [REQ: a-benign-verdict-allows-once-and-a-human-answer-wins, scenario: the-terminal-answers-first]
- [ ] AC-10: WHEN the evaluator does not answer within its time bound THEN its process group is terminated, the verdict counts as `dangerous`, and the prompt waits [REQ: the-evaluator-runs-bounded-on-a-provider-that-is-not-the-glm-endpoint, scenario: the-time-bound-expires]
- [ ] AC-11: WHEN the configured number of auto-allows has already been written today and a new benign prompt arrives THEN no evaluator allow is written, the prompt waits for a human answer, and the skip is logged [REQ: the-evaluator-runs-bounded-on-a-provider-that-is-not-the-glm-endpoint, scenario: the-daily-allowance-is-spent]
- [ ] AC-12: WHEN the operator wants to know why a command ran THEN the ledger entry names the fingerprint, the reason, and the provider/model that judged it [REQ: every-auto-allow-is-ledgered, scenario: auditing-an-allow]
- [ ] AC-13: WHEN the same fingerprint is relayed for the third time on one project and the threshold is three THEN that project receives one fact naming the recurring block, and the fourth occurrence sends no second fact inside the window [REQ: a-recurring-block-is-reported-to-the-project-that-owns-it, scenario: the-same-gate-misfires-repeatedly]
- [ ] AC-14: WHEN one project asks permission for `git status` and then for `git checkout main` THEN the two prompts count as separate fingerprints [REQ: a-recurring-block-is-reported-to-the-project-that-owns-it, scenario: different-commands-are-different-fingerprints]
- [ ] AC-15: WHEN the permission carrier relays a tool permission THEN the decider writes no answer, whatever the tier; the carrier's own verdict pass may allow it only under `relay-permission-autoallow` [REQ: outward-and-irreversible-steps-are-never-answered-automatically, scenario: a-permission-prompt]
