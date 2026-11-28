## 1. Deployed skill

- [x] 1.1 Write `.claude/skills/set/efficiency-review/SKILL.md`: trigger cadence, the packet contract with the command per field, the no-tools reviewer lane (GLM-first, explicit fallback), the one-proposal output contract, the bus routing [REQ: the-review-runs-at-defined-written-triggers]
- [x] 1.2 In the skill, mark ledger-sourced packet fields optional and carry the exact fallback commands for the GLM lane [REQ: the-packet-is-measured-input-only]
- [x] 1.3 In the skill, carry the no-tools reviewer recipe and the recorded-fallback rule (which model produced the output is always stated) [REQ: the-reviewer-runs-without-tools-on-the-cheapest-allowed-model]
- [x] 1.4 In the skill, carry the output contract (few lines, one proposal, runner-up in one line, `docs/efficiency/` naming) and the routing table (tree / family baseline / set framework) [REQ: the-output-is-few-lines-and-exactly-one-proposal]

## 2. Trigger rule

- [x] 2.1 Add the trigger section to `templates/core/rules/efficiency.md`: after archiving a change (or every third on a fix-heavy run) and at wave close, run the skill; advisory, nothing blocks [REQ: the-review-runs-at-defined-written-triggers]
- [x] 2.2 Add the routing line to the same section: a proposal owned by another project leaves the tree as a batched bus request, recorded in the findings file [REQ: a-proposal-for-shared-machinery-leaves-the-tree]
- [x] 2.3 Add the no-`cd` section to the same file with the measured why and the `git -C` / absolute-path habit [REQ: the-no-cd-habit-is-written-where-every-tree-reads-it]

## 3. Verification and ship

- [x] 3.1 `openspec validate --strict` passes for the change [REQ: the-output-is-few-lines-and-exactly-one-proposal]
- [x] 3.2 Deploy-path check: the new skill is picked up by the skill deploy (source tree glob), and the rule file addition renders in a consumer-tree dry run [REQ: the-review-runs-at-defined-written-triggers]
- [ ] 3.3 Commit and push; answer the requesting desk on the bus with the request timestamp in `re:` [REQ: a-proposal-for-shared-machinery-leaves-the-tree]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a session archives an OpenSpec change in a tree that carries the deployed rules THEN the loaded rule names the efficiency review and its skill, and states the cadence (per archive, every third on a fix-heavy run, wave close) [REQ: the-review-runs-at-defined-written-triggers, scenario: a-change-is-archived]
- [ ] AC-2: WHEN a session archives without running the review THEN nothing blocks the archive, and the next review still covers the skipped change (its measurements stay in git and the transcripts) [REQ: the-review-runs-at-defined-written-triggers, scenario: the-review-is-skipped]
- [ ] AC-3: WHEN the review runs in a tree with no apply-cycle ledger THEN the packet contains the measured fields that tree can produce, names the tool for each, and leaves the ledger fields out rather than approximating them from prose [REQ: the-packet-is-measured-input-only, scenario: the-packet-is-built-on-a-plain-set-tree]
- [ ] AC-4: WHEN any line of the output states a cost or a count THEN the packet's field for it names the command that produced the number, so the claim can be re-run rather than trusted [REQ: the-packet-is-measured-input-only, scenario: a-fields-number-is-questioned]
- [ ] AC-5: WHEN the review runs in a GLM-allowed tree and the GLM check passes THEN the reviewer runs on GLM without tool access, and the output records the model [REQ: the-reviewer-runs-without-tools-on-the-cheapest-allowed-model, scenario: glm-is-allowed-and-has-credit]
- [ ] AC-6: WHEN the GLM run exits with its defined failure code (empty credit, rate limit) THEN the review re-runs the same packet on the fallback model and the output says which model produced it and why GLM was skipped [REQ: the-reviewer-runs-without-tools-on-the-cheapest-allowed-model, scenario: glm-fails]
- [ ] AC-7: WHEN the measurements support more than one improvement THEN the file records the runner-up in one line and proposes exactly one, so each review stays decision-grade [REQ: the-output-is-few-lines-and-exactly-one-proposal, scenario: the-review-found-two-candidate-proposals]
- [ ] AC-8: WHEN the review concludes the cost lives in framework machinery another project owns THEN the session sends the proposal to that owner's desk over the bus (batched) and the findings file names the bus entry [REQ: a-proposal-for-shared-machinery-leaves-the-tree, scenario: the-proposal-belongs-to-the-framework]
- [ ] AC-9: WHEN the loaded rule is in effect and the agent needs a command against a sibling checkout THEN the written habit it reads is `git -C <path>` / absolute paths, not a `cd` prefix [REQ: the-no-cd-habit-is-written-where-every-tree-reads-it, scenario: an-agent-composes-a-command-for-another-tree]
