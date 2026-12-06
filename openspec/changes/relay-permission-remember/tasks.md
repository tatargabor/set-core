## 1. The hook (core: `lib/set_orch/fleet/question_relay.py`)

- [ ] 1.1 Extract the kept rules from `permission_suggestions` (allow `addRules` entries only, at most 8, strings only, specifier at most 2000 characters) and write them to a sidecar of the waiting record after the hand-over; remove it in `clear_own` on every path [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits]
- [ ] 1.2 One shared rule check (`check_rules(rules, tool, kept)`), used by the route and the hook, returning a fixed reason word [REQ: a-rule-is-checked-before-it-is-sent]
- [ ] 1.3 `permission()` reads the `remember` of the answer it acts on and who wrote it; `permission_output()` adds `updatedPermissions` only for Allow, an operator's answer and rules that pass; a failed check logs a warning without the rule and returns plain Allow [REQ: the-hook-returns-allow-with-the-rule]
- [ ] 1.4 `deliver_answers` (or a sibling) writes `remember` into the answer file for a permission call [REQ: the-hook-returns-allow-with-the-rule]
- [ ] 1.5 Tests in `tests/unit/test_permission_relay.py`: every scenario of the first and the fourth requirement, the hook subprocess included [REQ: the-hook-returns-allow-with-the-rule]

## 2. The route (core: `lib/set_orch/api/fleet_relay_teach.py`)

- [ ] 2.1 The detail of a permission call carries the kept rules [REQ: the-panel-offers-the-rule-beside-allow]
- [ ] 2.2 `AnswerBody` gains `remember`; the permission branch accepts it with `Allow` only, parses nothing itself (rules arrive as tool / specifier pairs), runs the shared check, answers 422 with the reason word and writes nothing on a failure; a `remember` on a non-permission call is 422 [REQ: a-rule-is-checked-before-it-is-sent]
- [ ] 2.3 Tests in `tests/unit/test_fleet_relay_teach_api.py`: every scenario of the third requirement, and the detail [REQ: a-rule-is-checked-before-it-is-sent]

## 3. The panel (web: `web/src/lib/fleetRelayBoard.ts`, `web/src/components/FleetRelayBoard.tsx`)

- [ ] 3.1 `fleetRelayBoard.ts`: rule text ↔ pairs (`Tool(specifier)` from the first `(` to the last `)`, bare tool, one per line), the prefill from the detail, the read-only case, the disabled state [REQ: the-panel-offers-the-rule-beside-allow]
- [ ] 3.2 `FleetRelayBoard.tsx`: the input, the **Allow + remember** control, the sentence about the project's local settings, the 422 reason shown on the row; Allow and Deny unchanged [REQ: the-panel-offers-the-rule-beside-allow]
- [ ] 3.3 Tests in `web/tests/unit/fleetRelayBoard.test.ts` (and the board's component test): every scenario of the second requirement [REQ: the-panel-offers-the-rule-beside-allow]
- [ ] 3.4 Amend the open change `fleet-relay-permission-buttons`: its "exactly two controls" sentence names the remember input and control of this capability [REQ: the-panel-offers-the-rule-beside-allow]

## 4. Proof

- [ ] 4.1 A `sonnet` review of every GLM-written diff before it is committed; findings fixed first [REQ: a-rule-is-checked-before-it-is-sent]
- [ ] 4.2 Stash-and-rerun or a mutation run: the automatic-writer guard, the Deny guard and the whole-Bash refusal each have a test that fails without them [REQ: the-hook-returns-allow-with-the-rule]
- [ ] 4.3 Look at the built panel: a permission row with a suggestion, one without, the 422 text [REQ: the-panel-offers-the-rule-beside-allow]
- [ ] 4.4 The live measurement: an interactive session in a scratch repository, a prompt allowed with a rule from the panel, the rule present in that repository's local settings, a second covered call that raises no prompt; the outcome written into this file with the commands [REQ: the-effect-is-measured-on-a-live-session]
- [ ] 4.5 The capability guide's relay rows say that a permission row can store a rule [REQ: the-panel-offers-the-rule-beside-allow]

## Acceptance Criteria (from spec scenarios)

- [ ] AC-1: WHEN a Bash permission prompt whose payload suggests the allow rule `npm test` is relayed THEN the rule `Bash` / `npm test` is readable for that call while it waits [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-prompt-with-a-suggestion]
- [ ] AC-2: WHEN a permission prompt whose payload carries no `permission_suggestions` is relayed THEN it waits as before, and no rule is kept for it [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-prompt-without-a-suggestion]
- [ ] AC-3: WHEN the payload suggests only a mode change THEN no rule is kept [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-suggestion-of-another-kind]
- [ ] AC-4: WHEN the prompt is answered, handed back to the terminal, or its hook ends for any other reason THEN the kept rules are gone with the waiting record [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: the-prompt-is-answered]
- [ ] AC-5: WHEN a permission prompt with the kept rule `Bash` / `npm test` waits on the panel THEN its row shows Allow, Deny, an input holding `Bash(npm test)` and the Allow + remember control [REQ: the-panel-offers-the-rule-beside-allow, scenario: a-row-with-a-suggestion]
- [ ] AC-6: WHEN a permission prompt with no kept rule waits on the panel THEN the input is empty and the Allow + remember control is disabled [REQ: the-panel-offers-the-rule-beside-allow, scenario: a-row-without-a-suggestion]
- [ ] AC-7: WHEN the operator clicks Allow on a row whose input holds a rule THEN `Allow` is sent with no rule [REQ: the-panel-offers-the-rule-beside-allow, scenario: plain-allow]
- [ ] AC-8: WHEN the permission prompt was handed back to the terminal THEN its row shows neither the input nor the control [REQ: the-panel-offers-the-rule-beside-allow, scenario: handed-back-to-the-terminal]
- [ ] AC-9: WHEN the operator sends Allow + remember with the kept rule unchanged THEN the answer is written with that rule [REQ: a-rule-is-checked-before-it-is-sent, scenario: the-suggestion-as-it-came]
- [ ] AC-10: WHEN the prompt is for Bash and the operator sends `Bash(cat > /tmp/*)` THEN the answer is written with the rule `Bash` / `cat > /tmp/*` [REQ: a-rule-is-checked-before-it-is-sent, scenario: an-edited-rule-for-the-same-tool]
- [ ] AC-11: WHEN the prompt is for Bash and the operator sends `Write(/etc/*)`, which is not a kept rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-for-another-tool]
- [ ] AC-12: WHEN the operator sends `Bash`, `Bash()` or `Bash(*)`, none of them a kept rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-that-allows-every-bash-command]
- [ ] AC-13: WHEN a request carries `Deny` and a rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-with-deny]
- [ ] AC-14: WHEN a request for a call that is not a permission prompt carries a rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-on-an-ordinary-question]
- [ ] AC-15: WHEN the operator's answer is `Allow` with the rule `Bash` / `npm test` THEN the hook prints an Allow decision whose `updatedPermissions` is one `addRules` entry with behavior `allow`, destination `localSettings` and that rule [REQ: the-hook-returns-allow-with-the-rule, scenario: allow-with-a-rule]
- [ ] AC-16: WHEN the operator's answer is `Allow` with no rule THEN the hook prints the Allow decision it printed before, with no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: plain-allow]
- [ ] AC-17: WHEN an answer file names an automatic writer and holds rules THEN the hook's decision carries no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: a-rule-in-an-automatic-answer]
- [ ] AC-18: WHEN the answer is `Allow` with a rule whose tool name holds a space THEN the decision is Allow with no `updatedPermissions`, and a warning is logged that does not contain the rule [REQ: the-hook-returns-allow-with-the-rule, scenario: a-rule-that-fails-the-hook-s-check]
- [ ] AC-19: WHEN an answer file holds `Deny` and rules THEN the decision is Deny and carries no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: deny-with-a-rule-in-the-file]
- [ ] AC-20: WHEN a call was allowed with a rule from the panel and the session makes a second call the rule covers THEN no permission prompt is relayed for the second call [REQ: the-effect-is-measured-on-a-live-session, scenario: the-second-call]
