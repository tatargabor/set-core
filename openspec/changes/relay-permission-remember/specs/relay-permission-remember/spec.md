## IN SCOPE
- Keeping Claude Code's own suggested permission rule while a relayed permission prompt waits
- An input and a control on the relay panel's permission row that allow the call and send a rule
- The check a rule passes before it is sent to Claude Code
- Who may send a rule: a person, from the dashboard

## OUT OF SCOPE
- A rule sent from the chat bridge, by the decider or by the permission verdict pass
- Deny rules, mode changes and directory grants (the other kinds of permission update)
- Destinations other than the project's local settings
- Listing, editing or removing rules that were stored earlier
- Writing a settings file from set-core (Claude Code stores the rule)

## ADDED Requirements

### Requirement: The hook keeps the suggested rule while the prompt waits
When a `PermissionRequest` is handed to the relay and its payload carries
`permission_suggestions`, the hook SHALL keep, beside the waiting record, the rules of the
suggestion entries whose type is `addRules` and whose behavior is `allow`, as tool name and
specifier pairs. It SHALL keep at most 8 rules and SHALL drop a rule whose tool name or specifier
is not a string or whose specifier is longer than 2000 characters. Entries of any other type
SHALL NOT be kept. What was kept SHALL be removed when the waiting record is removed, on every
path, and when the hook that kept it ends, whether or not the waiting record is still its own;
what a killed hook left behind, a temporary file of an unfinished write included, SHALL be
removed after a day, and a write that fails SHALL leave no temporary file. The file SHALL be
readable by its owner only: it holds command text. The hook SHALL keep the name of the tool the prompt asks for
with every permission prompt, with an empty rule list when nothing was suggested: the answer
route checks a typed rule against it. A payload without suggestions SHALL be relayed exactly as before.

#### Scenario: A prompt with a suggestion
- **WHEN** a Bash permission prompt whose payload suggests the allow rule `npm test` is relayed
- **THEN** the rule `Bash` / `npm test` is readable for that call while it waits

#### Scenario: A prompt without a suggestion
- **WHEN** a permission prompt whose payload carries no `permission_suggestions` is relayed
- **THEN** it waits as before, and no rule is kept for it

#### Scenario: A suggestion of another kind
- **WHEN** the payload suggests only a mode change
- **THEN** no rule is kept

#### Scenario: Another carrier took the session over
- **WHEN** the hook ends after its waiting record was replaced by another call's
- **THEN** the rules it kept for its own call are gone

#### Scenario: A hook killed in the middle of a write
- **WHEN** a temporary file of a kept-rules write is more than a day old
- **THEN** it is removed, and a younger one is left alone

#### Scenario: The prompt is answered
- **WHEN** the prompt is answered, handed back to the terminal, or its hook ends for any other reason
- **THEN** the kept rules are gone with the waiting record

### Requirement: The panel offers the rule beside Allow
The detail of a waiting permission prompt SHALL carry the kept rules. On a permission row that
was not handed back to the terminal, the relay panel SHALL show, beside Allow and Deny, one
input for a permission rule and one control, **Allow + remember**. The input SHALL be prefilled
with the kept rules written as `Tool(specifier)`, one per line, or `Tool` for a rule without a
specifier, and SHALL be editable; with no kept rule it SHALL be empty with an example as its
placeholder. When a kept specifier holds a line break the input SHALL be read-only, because a
line is the separator. The control SHALL be disabled while the input is empty. The row SHALL say
that the rule is stored in the project's local settings and applies to later prompts of that
project. Allow and Deny SHALL keep working as before: Allow runs the call once and sends no rule.

#### Scenario: A row with a suggestion
- **WHEN** a permission prompt with the kept rule `Bash` / `npm test` waits on the panel
- **THEN** its row shows Allow, Deny, an input holding `Bash(npm test)` and the Allow + remember control

#### Scenario: A row without a suggestion
- **WHEN** a permission prompt with no kept rule waits on the panel
- **THEN** the input is empty and the Allow + remember control is disabled

#### Scenario: Plain Allow
- **WHEN** the operator clicks Allow on a row whose input holds a rule
- **THEN** `Allow` is sent with no rule

#### Scenario: Handed back to the terminal
- **WHEN** the permission prompt was handed back to the terminal
- **THEN** its row shows neither the input nor the control

### Requirement: A rule is checked before it is sent
The answer route SHALL accept, on a permission prompt, the answer `Allow` together with a list
of rules, and SHALL refuse the request with status 422, writing nothing, unless every rule
passes: there are 1 to 8 rules; each has a tool name of letters, digits, `_` and `-` (at most
200 characters) and a specifier of at most 2000 characters; a rule that is not one of the kept
rules, character for character, SHALL name the tool the prompt asks for, SHALL have a specifier
that is not empty and is not made only of `*`, `:` and spaces, whatever the tool, and SHALL hold
no control character in its specifier. When the route cannot read what was kept for the call,
or it names no tool, the route SHALL refuse the rule with a reason of its own, not the one for
a rule that names another tool: it cannot check it. A rule SHALL NOT be accepted with `Deny`, with a question that is not a
permission prompt, or with any other answer text. The answer, with or without a rule, SHALL be
written only for the call the request names: when the session's waiting call is no longer that
one at the moment of writing, the route SHALL answer 409 and write nothing, for either call. The rule text of the input SHALL be read as
`Tool(specifier)` from the first `(` to the last `)`, or as a bare tool name.

#### Scenario: The suggestion as it came
- **WHEN** the operator sends Allow + remember with the kept rule unchanged
- **THEN** the answer is written with that rule

#### Scenario: An edited rule for the same tool
- **WHEN** the prompt is for Bash and the operator sends `Bash(cat > /tmp/*)`
- **THEN** the answer is written with the rule `Bash` / `cat > /tmp/*`

#### Scenario: A rule for another tool
- **WHEN** the prompt is for Bash and the operator sends `Write(/etc/*)`, which is not a kept rule
- **THEN** the status is 422 and no answer is written

#### Scenario: A rule that allows every Bash command
- **WHEN** the operator sends `Bash`, `Bash()` or `Bash(*)`, none of them a kept rule
- **THEN** the status is 422 and no answer is written

#### Scenario: A rule for the whole of another tool
- **WHEN** the prompt is for Write and the operator sends `Write`, `Write()` or `Write(*)`, none of them a kept rule
- **THEN** the status is 422 and no answer is written

#### Scenario: The kept rules cannot be read
- **WHEN** the operator sends a rule for a prompt whose kept rules are missing or unreadable
- **THEN** the status is 422 and no answer is written

#### Scenario: The session moved to its next prompt
- **WHEN** the rules of a request pass the check and the session's waiting call is replaced by another permission prompt before the answer is written
- **THEN** the status is 409 and no answer is written for either call

#### Scenario: A rule with Deny
- **WHEN** a request carries `Deny` and a rule
- **THEN** the status is 422 and no answer is written

#### Scenario: A rule on an ordinary question
- **WHEN** a request for a call that is not a permission prompt carries a rule
- **THEN** the status is 422 and no answer is written

### Requirement: The hook returns Allow with the rule
When the answer the permission hook acts on is `Allow`, carries rules, carries the mark the
dashboard's answer route writes with them, and names no writer, the hook's decision SHALL be
Allow with one permission update: type
`addRules`, behavior `allow`, destination `localSettings`, and those rules. The hook SHALL check
the rules again by the same rules as the route, without the kept-rule exemption when nothing was
kept; when the check fails it SHALL return Allow with no permission update and SHALL log a
warning without the rule's text. An answer of `Deny`, or any other text, SHALL never carry a
permission update. An answer written by the decider, by the permission verdict pass or by the
chat bridge SHALL never carry one, whatever the answer file holds: without the route's mark a
rule in the file is ignored. The answer, its writer, its mark and its rules SHALL be taken from
one reading of the answer file. Nothing in keeping, reading or checking a rule SHALL make the
hook fail: on anything unexpected the prompt is relayed and answered as it was before this
capability.

#### Scenario: Allow with a rule
- **WHEN** the operator's answer is `Allow` with the rule `Bash` / `npm test`
- **THEN** the hook prints an Allow decision whose `updatedPermissions` is one `addRules` entry with behavior `allow`, destination `localSettings` and that rule

#### Scenario: Plain Allow
- **WHEN** the operator's answer is `Allow` with no rule
- **THEN** the hook prints the Allow decision it printed before, with no `updatedPermissions`

#### Scenario: A rule in an automatic answer
- **WHEN** an answer file names an automatic writer and holds rules
- **THEN** the hook's decision carries no `updatedPermissions`

#### Scenario: A rule without the route's mark
- **WHEN** an answer file holds `Allow` and rules, names no writer, and does not carry the mark of the dashboard's answer route
- **THEN** the hook's decision is Allow and carries no `updatedPermissions`

#### Scenario: Keeping the rules fails
- **WHEN** reading the prompt's suggestions raises an error
- **THEN** the prompt is relayed and waits as before, and an Allow answer is a plain Allow

#### Scenario: A rule that fails the hook's check
- **WHEN** the answer is `Allow` with a rule whose tool name holds a space
- **THEN** the decision is Allow with no `updatedPermissions`, and a warning is logged that does not contain the rule

#### Scenario: Deny with a rule in the file
- **WHEN** an answer file holds `Deny` and rules
- **THEN** the decision is Deny and carries no `updatedPermissions`

### Requirement: A rule is derived when the prompt carries no suggestion
When the prompt's payload carries no kept rule, the hook SHALL work out a rule from the call and
keep it beside the waiting record, marked as derived, as the panel's prefill. A derived rule SHALL
NOT be used when the prompt has a suggestion, and SHALL NOT have any privilege a suggestion has:
the answer route and the hook check it like a rule the operator typed. The derivation SHALL fail
toward deriving nothing. For `Bash` it SHALL split the command into simple commands on `;`, `&&`,
`||`, `|`, a background `&` and newlines with a quote-aware splitter, skip the navigation and
read-only filter programs, and give each remaining command the rule `<program> <subcommand>:*`
when its second word looks like a subcommand, else `<program>:*`. It SHALL derive no rule for the
whole prompt when the command holds a backtick, `$(`, a here-document, a grouping bracket, a
control character or an unbalanced quote, when any program is a wrapper, interpreter, `rm`, a
shell keyword or `git push`, or when a program whose bare name covers every subcommand has none.
For `WebFetch` it SHALL derive the URL's host as a `domain:` rule. For every other tool it SHALL
derive nothing. It SHALL keep at most 4 distinct rules, each within the shape limits, and SHALL
NOT raise on any input. The detail SHALL say whether the rules are derived. The panel SHALL show
a derived rule in the input with a one-line note that it was worked out from the command because
Claude Code suggested none and should be checked before sending. When there is no rule at all,
the panel SHALL say so and show the format: one rule per line as `Tool(specifier)`, with an
example. A refusal of a malformed rule, and the panel's own parse error, SHALL end with that
format and example.

#### Scenario: The measured compound command
- **WHEN** a Bash prompt without a suggestion asks for `cd ~/.cache/q298; ./dt.sh act 'click: {x}' 'pause: 5' 2>&1 | tail -3; ./shot.sh 14-publish`
- **THEN** the derived rules are `Bash(./dt.sh act:*)` and `Bash(./shot.sh 14-publish:*)`, and the input holds them

#### Scenario: A wrapper or interpreter derives nothing
- **WHEN** a command holds `python3 scripts/x.py`, `sudo`, `xargs`, `rm` or `git push origin main`, alone or beside other commands
- **THEN** no rule is derived

#### Scenario: An unparseable command derives nothing
- **WHEN** a command holds a backtick, `$(`, a here-document or an unbalanced quote
- **THEN** no rule is derived

#### Scenario: A suggestion is present
- **WHEN** the payload carries a suggestion
- **THEN** the kept rules are the suggestion's, `derive_rules` is not used, and the detail says the rules are not derived

#### Scenario: The panel marks a derived rule
- **WHEN** the detail says the rules are derived
- **THEN** the input holds them and a note says they were worked out from the command and should be checked before sending

#### Scenario: A derived rule is checked like a typed one
- **WHEN** the operator sends a derived rule unchanged, or a too-broad rule beside it
- **THEN** the unchanged rule is written with the answer and the too-broad one is refused with 422

#### Scenario: No rule at all
- **WHEN** there is no suggestion and nothing could be derived
- **THEN** the panel's note says no rule could be worked out and shows the format `Tool(specifier)`, one rule per line, with the example `Bash(npm test:*)`

### Requirement: The effect is measured on a live session
Before this capability is called done, it SHALL be measured on a real interactive Claude Code
session: after Allow + remember, the asking project's local settings hold the rule, and a second
call the rule covers runs without a permission prompt. If Claude Code does not store a rule sent
by a hook, the capability SHALL NOT be shipped as working; the finding goes to the bug register.

#### Scenario: The second call
- **WHEN** a call was allowed with a rule from the panel and the session makes a second call the rule covers
- **THEN** no permission prompt is relayed for the second call
