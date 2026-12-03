## 1. Lookup commands (Layer 1, `lib/set_orch/fleet/auto_answer.py`)

- [ ] 1.1 `KEY_LOOKUP`, `KEY_LOOKUP_TIMEOUT`, and `lookup_commands(cwd, get)`: the machine-wide list plus the project-scoped one (project from the cwd resolver), deduplicated [REQ: operator-configured-lookup-commands-join-the-candidate-sources]
- [ ] 1.2 `lookup_candidates()`: shlex argv, no shell, query as last arg + env, stdin closed, bounded, `set-kb` JSON shape parsed by the same code as `kb_candidates`, relative paths resolved against cwd, hits labelled by command, a note per command [REQ: operator-configured-lookup-commands-join-the-candidate-sources]
- [ ] 1.3 Run the kb search and the commands in parallel in `decide()`; the prompt lists command hits under their label [REQ: operator-configured-lookup-commands-join-the-candidate-sources]
- [ ] 1.4 Tests with a synthetic command (good JSON, wrong shape, non-zero, timeout, absolute path in another temp tree whose excerpt checks out); empty config leaves the prompt byte-identical. Prove the new tests fail on HEAD [REQ: operator-configured-lookup-commands-join-the-candidate-sources]

## 2. The `designed` tier (Layer 1, `auto_answer.py` + `auto_answer_worker.py`)

- [ ] 2.1 `TIER_DESIGNED`; prompt text for the triage step and the abstain list; `parse_decision` accepts a free-text choice only with `designed` + `not_a_question`, only for `ask` [REQ: a-question-the-session-can-settle-by-design-is-answered-with-the-design]
- [ ] 2.2 Tier derivation and the allow rule: kept with a checked file reference or confidence ≥ `likely_min`, otherwise forwarded with the design as the recommendation; the exclusion check runs over the design text [REQ: a-question-the-session-can-settle-by-design-is-answered-with-the-design]
- [ ] 2.3 Headline `🧩 NOT A QUESTION` + reason, and `tier` in the envelope's `auto_answer` field; the decision log records the tier and the reason [REQ: a-question-the-session-can-settle-by-design-is-answered-with-the-design]
- [ ] 2.4 Tests: each scenario of the requirement, synthetic fixtures only; prove they fail on HEAD [REQ: a-question-the-session-can-settle-by-design-is-answered-with-the-design]

## 3. Rollout

- [ ] 3.1 Docs: the two keys and the tier in the auto-answer reference doc [REQ: operator-configured-lookup-commands-join-the-candidate-sources]
- [ ] 3.2 Tell the requesting project over the bus how to configure its two family searches as lookup commands (it owns the commands and their output shape) [REQ: operator-configured-lookup-commands-join-the-candidate-sources]
- [ ] 3.3 Evaluate the triage prompt on this machine against the requester's one-off triage of its open decision rows; commit nothing derived from it, and record only counts in this file [REQ: a-question-the-session-can-settle-by-design-is-answered-with-the-design]
