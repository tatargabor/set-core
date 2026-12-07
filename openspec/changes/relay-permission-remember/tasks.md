## 1. The hook (core: `lib/set_orch/fleet/question_relay.py`)

- [x] 1.1 Extract the kept rules from `permission_suggestions` (allow `addRules` entries only, at most 8, strings only, specifier at most 2000 characters) and write them to a sidecar of the waiting record after the hand-over; remove it in `clear_own` on every path [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits]
- [x] 1.2 One shared rule check (`check_rules(rules, tool, kept)`), used by the route and the hook, returning a fixed reason word [REQ: a-rule-is-checked-before-it-is-sent]
- [x] 1.3 `permission()` reads the `remember` of the answer it acts on and who wrote it; `permission_output()` adds `updatedPermissions` only for Allow, an operator's answer and rules that pass; a failed check logs a warning without the rule and returns plain Allow [REQ: the-hook-returns-allow-with-the-rule]
- [x] 1.4 `deliver_answers` (or a sibling) writes `remember` into the answer file for a permission call [REQ: the-hook-returns-allow-with-the-rule]
- [x] 1.5 Tests in `tests/unit/test_permission_relay.py`: every scenario of the first and the fourth requirement, the hook subprocess included [REQ: the-hook-returns-allow-with-the-rule]

## 2. The route (core: `lib/set_orch/api/fleet_relay_teach.py`)

- [x] 2.1 The detail of a permission call carries the kept rules [REQ: the-panel-offers-the-rule-beside-allow]
- [x] 2.2 `AnswerBody` gains `remember`; the permission branch accepts it with `Allow` only, parses nothing itself (rules arrive as tool / specifier pairs), runs the shared check, answers 422 with the reason word and writes nothing on a failure; a `remember` on a non-permission call is 422 [REQ: a-rule-is-checked-before-it-is-sent]
- [x] 2.3 Tests in `tests/unit/test_fleet_relay_teach_api.py`: every scenario of the third requirement, and the detail [REQ: a-rule-is-checked-before-it-is-sent]

## 3. The panel (web: `web/src/lib/fleetRelayBoard.ts`, `web/src/components/FleetRelayBoard.tsx`)

- [x] 3.1 `fleetRelayBoard.ts`: rule text ↔ pairs (`Tool(specifier)` from the first `(` to the last `)`, bare tool, one per line), the prefill from the detail, the read-only case, the disabled state [REQ: the-panel-offers-the-rule-beside-allow]
- [x] 3.2 `FleetRelayBoard.tsx`: the input, the **Allow + remember** control, the sentence about the project's local settings, the 422 reason shown on the row; Allow and Deny unchanged [REQ: the-panel-offers-the-rule-beside-allow]
- [x] 3.3 Tests in `web/tests/unit/fleetRelayBoard.test.ts` (and the board's component test): every scenario of the second requirement [REQ: the-panel-offers-the-rule-beside-allow]
- [x] 3.4 Amend the open change `fleet-relay-permission-buttons`: its "exactly two controls" sentence names the remember input and control of this capability [REQ: the-panel-offers-the-rule-beside-allow]

## 4. Proof

- [x] 4.1 A `sonnet` review of every GLM-written diff before it is committed; findings fixed first [REQ: a-rule-is-checked-before-it-is-sent]
- [x] 4.2 Stash-and-rerun or a mutation run: the automatic-writer guard, the Deny guard and the whole-Bash refusal each have a test that fails without them [REQ: the-hook-returns-allow-with-the-rule]
- [x] 4.3 Look at the built panel: a permission row with a suggestion, one without, the 422 text [REQ: the-panel-offers-the-rule-beside-allow]
- [ ] 4.4 The live measurement: an interactive session in a scratch repository, a prompt allowed with a rule from the panel, the rule present in that repository's local settings, a second covered call that raises no prompt; the outcome written into this file with the commands [REQ: the-effect-is-measured-on-a-live-session]
  - 4.3, seen 2026-12-06 on the built panel at the local dashboard, with two fixture rows fed through a `fetch` override in the page (no session, no server state): a row with a kept rule shows Allow, Deny, the input holding `Bash(npm test)` and an enabled **Allow + remember**; a row without one shows the placeholder and the control disabled until a rule is typed; a 422 `rule-unavailable` shows "Not sent: No rule can be stored for this prompt: …" on the row and leaves the controls; a 200 turns the row into "Sent: «Allow» with 1 rule to remember". The request bodies were `{"answers": ["Allow"], "teach": [], "remember": {"rules": [{"toolName": "Bash", "ruleContent": …}]}}`.
  - 4.4 is NOT done and is the operator's to do: it needs a person to answer a real permission prompt (and, in a scratch repository, to accept the folder-trust dialog); an agent does not approve a permission prompt on the operator's behalf. Either way of measuring it:
    - on the next real permission row: click **Allow + remember**, then run `grep -n "remembered rule" ~/.local/share/set-core/question-relay/relay.log | tail -3` (expect "allow with 1 remembered rule(s)") and read `permissions.allow` in that project's `.claude/settings.local.json`; the same call must not come back as a prompt;
    - or in a scratch repository whose `.claude/settings.local.json` sets `permissions.defaultMode` to `default` and wires `bin/set-hook-permission-relay` on `PermissionRequest`: start `claude`, ask it to run `ssh -V` (the pattern check leaves it to a person), click **Allow + remember**, read the file, ask for `ssh -V` again — no row may appear.
- [x] 4.5 The capability guide's relay rows say that a permission row can store a rule [REQ: the-panel-offers-the-rule-beside-allow]

## 5. Derived rules (the prompt carries no suggestion)

- [x] 5.1 `derive_rules(tool, tool_input)` in `question_relay.py`; the hook keeps its result, marked `derived`, only when the payload has no kept rule; the answer route checks a derived rule like a typed one [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion]
- [x] 5.2 The detail carries `remember_derived`; the panel notes a derived rule, or says none could be worked out and shows the format; the refusal text and the panel's parse error end with the format and an example [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion]
- [x] 5.3 Tests in `tests/unit/test_permission_relay.py`, `tests/unit/test_fleet_relay_teach_api.py` and `web/tests/unit/fleetRelayBoard.test.ts`; the derive tests and the route's no-privilege test were each shown to fail without their code [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a Bash permission prompt whose payload suggests the allow rule `npm test` is relayed THEN the rule `Bash` / `npm test` is readable for that call while it waits [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-prompt-with-a-suggestion]
- [x] AC-2: WHEN a permission prompt whose payload carries no `permission_suggestions` is relayed THEN it waits as before, and no rule is kept for it [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-prompt-without-a-suggestion]
- [x] AC-3: WHEN the payload suggests only a mode change THEN no rule is kept [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-suggestion-of-another-kind]
- [x] AC-4: WHEN the hook ends after its waiting record was replaced by another call's THEN the rules it kept for its own call are gone [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: another-carrier-took-the-session-over]
- [x] AC-5: WHEN a temporary file of a kept-rules write is more than a day old THEN it is removed, and a younger one is left alone [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: a-hook-killed-in-the-middle-of-a-write]
- [x] AC-6: WHEN the prompt is answered, handed back to the terminal, or its hook ends for any other reason THEN the kept rules are gone with the waiting record [REQ: the-hook-keeps-the-suggested-rule-while-the-prompt-waits, scenario: the-prompt-is-answered]
- [x] AC-7: WHEN a permission prompt with the kept rule `Bash` / `npm test` waits on the panel THEN its row shows Allow, Deny, an input holding `Bash(npm test)` and the Allow + remember control [REQ: the-panel-offers-the-rule-beside-allow, scenario: a-row-with-a-suggestion]
- [x] AC-8: WHEN a permission prompt with no kept rule waits on the panel THEN the input is empty and the Allow + remember control is disabled [REQ: the-panel-offers-the-rule-beside-allow, scenario: a-row-without-a-suggestion]
- [x] AC-9: WHEN the operator clicks Allow on a row whose input holds a rule THEN `Allow` is sent with no rule [REQ: the-panel-offers-the-rule-beside-allow, scenario: plain-allow]
- [x] AC-10: WHEN the permission prompt was handed back to the terminal THEN its row shows neither the input nor the control [REQ: the-panel-offers-the-rule-beside-allow, scenario: handed-back-to-the-terminal]
- [x] AC-11: WHEN the operator sends Allow + remember with the kept rule unchanged THEN the answer is written with that rule [REQ: a-rule-is-checked-before-it-is-sent, scenario: the-suggestion-as-it-came]
- [x] AC-12: WHEN the prompt is for Bash and the operator sends `Bash(cat > /tmp/*)` THEN the answer is written with the rule `Bash` / `cat > /tmp/*` [REQ: a-rule-is-checked-before-it-is-sent, scenario: an-edited-rule-for-the-same-tool]
- [x] AC-13: WHEN the prompt is for Bash and the operator sends `Write(/etc/*)`, which is not a kept rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-for-another-tool]
- [x] AC-14: WHEN the operator sends `Bash`, `Bash()` or `Bash(*)`, none of them a kept rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-that-allows-every-bash-command]
- [x] AC-15: WHEN the prompt is for Write and the operator sends `Write`, `Write()` or `Write(*)`, none of them a kept rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-for-the-whole-of-another-tool]
- [x] AC-16: WHEN the operator sends a rule for a prompt whose kept rules are missing or unreadable THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: the-kept-rules-cannot-be-read]
- [x] AC-17: WHEN the rules of a request pass the check and the session's waiting call is replaced by another permission prompt before the answer is written THEN the status is 409 and no answer is written for either call [REQ: a-rule-is-checked-before-it-is-sent, scenario: the-session-moved-to-its-next-prompt]
- [x] AC-18: WHEN a request carries `Deny` and a rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-with-deny]
- [x] AC-19: WHEN a request for a call that is not a permission prompt carries a rule THEN the status is 422 and no answer is written [REQ: a-rule-is-checked-before-it-is-sent, scenario: a-rule-on-an-ordinary-question]
- [x] AC-20: WHEN the operator's answer is `Allow` with the rule `Bash` / `npm test` THEN the hook prints an Allow decision whose `updatedPermissions` is one `addRules` entry with behavior `allow`, destination `localSettings` and that rule [REQ: the-hook-returns-allow-with-the-rule, scenario: allow-with-a-rule]
- [x] AC-21: WHEN the operator's answer is `Allow` with no rule THEN the hook prints the Allow decision it printed before, with no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: plain-allow]
- [x] AC-22: WHEN an answer file names an automatic writer and holds rules THEN the hook's decision carries no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: a-rule-in-an-automatic-answer]
- [x] AC-23: WHEN an answer file holds `Allow` and rules, names no writer, and does not carry the mark of the dashboard's answer route THEN the hook's decision is Allow and carries no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: a-rule-without-the-route-s-mark]
- [x] AC-24: WHEN reading the prompt's suggestions raises an error THEN the prompt is relayed and waits as before, and an Allow answer is a plain Allow [REQ: the-hook-returns-allow-with-the-rule, scenario: keeping-the-rules-fails]
- [x] AC-25: WHEN the answer is `Allow` with a rule whose tool name holds a space THEN the decision is Allow with no `updatedPermissions`, and a warning is logged that does not contain the rule [REQ: the-hook-returns-allow-with-the-rule, scenario: a-rule-that-fails-the-hook-s-check]
- [x] AC-26: WHEN an answer file holds `Deny` and rules THEN the decision is Deny and carries no `updatedPermissions` [REQ: the-hook-returns-allow-with-the-rule, scenario: deny-with-a-rule-in-the-file]
- [ ] AC-27: WHEN a call was allowed with a rule from the panel and the session makes a second call the rule covers THEN no permission prompt is relayed for the second call [REQ: the-effect-is-measured-on-a-live-session, scenario: the-second-call]
- [x] AC-28: WHEN a Bash prompt without a suggestion asks for the measured compound command THEN the kept rules are `Bash` / `./dt.sh act:*` and `Bash` / `./shot.sh 14-publish:*`, marked derived [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: the-measured-compound-command]
- [x] AC-29: WHEN a command holds a wrapper, an interpreter, `rm` or `git push` THEN no rule is derived [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: a-wrapper-or-interpreter-derives-nothing]
- [x] AC-30: WHEN a command holds a backtick, `$(`, a here-document or an unbalanced quote THEN no rule is derived [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: an-unparseable-command-derives-nothing]
- [x] AC-31: WHEN the payload carries a suggestion THEN the kept rules are the suggestion's and are not marked derived [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: a-suggestion-is-present]
- [x] AC-32: WHEN the detail says the rules are derived THEN the panel note says they were worked out from the command [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: the-panel-marks-a-derived-rule]
- [x] AC-33: WHEN a derived rule is sent unchanged THEN it is written with the answer, and a too-broad rule beside it is refused with 422 [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: a-derived-rule-is-checked-like-a-typed-one]
- [x] AC-34: WHEN there is no suggestion and nothing could be derived THEN the panel note shows the format and the example `Bash(npm test:*)` [REQ: a-rule-is-derived-when-the-prompt-carries-no-suggestion, scenario: no-rule-at-all]
