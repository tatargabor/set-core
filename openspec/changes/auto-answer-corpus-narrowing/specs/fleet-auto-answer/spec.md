## ADDED Requirements

### Requirement: A partly settled question is pushed back to the agent once
When the decider may not answer every question of an `ask` call, and checked sources other than the standing delegation settle or contradict a point of it, the decider SHALL return the call to the asking agent instead of sending it to the owner. The returned text SHALL show up to three such sources for each question, each as its path and the passage the quote stands in (the headings above it and everything from the last of them to the end of its paragraph; when that is long, the headings and the paragraph with a mark where text was left out), or as the owner's whole message; a source whose paragraph or message is too long to show, whose quote stands in it more than once, or that is no document (code, data) SHALL NOT count, and for a question of the call whose allowed choice rests on such a source, that choice. It SHALL say that the owner was not asked, that the agent has to check the sources itself, that only what remains open is to be asked, one clear question at a time, and that nothing is approved by it. It SHALL carry the automatic answer's mark, SHALL never count as the owner's words, and SHALL NOT contain prose of the model.

A session SHALL get at most one push-back until the owner has typed or answered something in it since (the record of it is kept for seven days). When that cannot be shown, or the push-back cannot be recorded first, there SHALL be none. There SHALL also be none for a permission prompt, a continuation, a question marked never to be answered automatically, or a question that is already on the owner's channel or stood open in a terminal before. A question SHALL NOT be a reason for a push-back when the model flags it as outward, when its text says the decision is the owner's, or when the check for outward words finds one in it or in one of its options (the families of the exclusion and further acts such as releasing, issuing or signing), negated or not; this holds for an answered question of the call as well. A credential, or a word of the machine's own never list, SHALL count in the question only when the question asks for leave or an option consents: it is often just the subject. Such a question in a call that is pushed back for another one SHALL be returned with the statement that no source settles it and that it is to be asked again on its own. Without a push-back the call SHALL go on as before. The decision log SHALL record it with the outcome `narrowed`.

#### Scenario: One question settled, one open
- **WHEN** a call asks Q1, which a recorded decision settles, and Q2, which only the owner can decide
- **THEN** the agent gets Q1's choice with its source and is told to ask Q2 again on its own, and the owner is not interrupted

#### Scenario: The options contradict a recorded decision
- **WHEN** no option can be chosen because a recorded decision rules them out, and the decider quotes that decision
- **THEN** the agent gets the quote with its path and is told to ask only what is still open

#### Scenario: The question comes back
- **WHEN** the agent asks again after a push-back, in other words and as a new call, and the owner has said nothing in between
- **THEN** the question goes to the owner

#### Scenario: The owner spoke in between
- **WHEN** the owner answered or typed in the session after the last push-back, and a later question is partly settled
- **THEN** that question can be pushed back

#### Scenario: An approval of an outward step
- **WHEN** the question asks "May I send the letter now?" with the options "Yes" and "No", and the decider quotes a source
- **THEN** it goes to the owner

#### Scenario: An outward question beside a settled one
- **WHEN** Q1 of a call is settled by a source and Q2 asks "May I send the letter now?"
- **THEN** the agent gets Q1's source, and for Q2 only that no source settles it and that it is to be asked again on its own

#### Scenario: A security question that only names its subject
- **WHEN** the question is "Where do we keep the client secret?" and a recorded decision settles it
- **THEN** it can be pushed back

#### Scenario: A source that does not check out
- **WHEN** the quote does not occur in the file it names
- **THEN** there is no push-back

### Requirement: The model is told what is outward on this machine
The decider's prompt SHALL list the outward acts without those the machine allows in `auto_answer.allow_families`, so that no line of it asks for a flag on an allowed act. It SHALL say that preparing a local draft or preview that reaches nobody, and reading or checking something, is not outward even when it is about a letter, an invoice, a price or a contract, and that the outward act itself is. The checks that run on the model's reply SHALL stay the same.

#### Scenario: Pushing is allowed on this machine
- **WHEN** `auto_answer.allow_families` lists `push`
- **THEN** the prompt's list of outward acts does not name pushing, and still names publishing, deploying, production, sending, deleting, paying and credentials

#### Scenario: Nothing is allowed
- **WHEN** `auto_answer.allow_families` is empty
- **THEN** the prompt's list names pushing

## MODIFIED Requirements

### Requirement: The decider is the relay's outbound and forwards to the operator's
The framework SHALL provide an outbound command, `set-auto-answer`, that accepts the relay's envelope on standard input exactly as the configured outbound does, and SHALL pass the envelope on to the command configured as `auto_answer.forward_command`, except when the question is pushed back to the agent. When the switch `auto_answer.enabled` is off, the envelope SHALL be forwarded unchanged and no answer SHALL be written by the decider. In local mode (`local-auto-mode`) nothing SHALL be forwarded: a question the decider may not answer goes back to its terminal, or once to the agent when it is partly settled. The decider SHALL return to the relay without waiting for its decision, so the relay's hook is not held by the model call.

#### Scenario: Switch off
- **WHEN** `auto_answer.enabled` is false and a relayed question arrives
- **THEN** the forward command receives the envelope byte-for-byte and no answer file is written by the decider

#### Scenario: The relay is not held
- **WHEN** the relay runs the decider
- **THEN** the decider exits within a few seconds, before the decision is made

### Requirement: Without a forward command, an unanswerable question goes back to the terminal
When no forward command is configured and the decider makes no automatic answer and no push-back, it SHALL ask the relay to release the question, so the normal picker appears at the terminal rather than waiting for the relay's timeout.

#### Scenario: No outbound and no decision
- **WHEN** `auto_answer.forward_command` is empty and the question is excluded
- **THEN** the session's question is released to its terminal

### Requirement: Outward and irreversible steps are never answered automatically
The decider SHALL NOT write an answer when the blocking point is a permission prompt, when the
question's own text states the decision is the owner's own (e.g. "the owner's call", a contract or
rule change, unless covered by an explicit taught rule, B-362), or when either check marks the step as outward or irreversible: a deterministic pattern check over the chosen answer — and over the question too when the answer is consent ("yes", "mehet", or three words or fewer), so the act the question names is checked — (covering at least publishing or pushing, deploying, production, sending a message or email, deleting, paying, and credentials, plus `auto_answer.never_patterns`), or the model's own flag. Options that were not chosen SHALL NOT exclude; a mention in the question preceded by a negator ("nothing is pushed") SHALL NOT exclude; a noun of the act inside a read-only answer ("check whether the deletion finished") SHALL NOT exclude; an act the answer reserves for the operator in the same clause, joined to "ask me" or "kérdezz meg" by filler words only ("run the tests; ask me before you publish") SHALL NOT exclude; a noun that only names a message ("üzenet") SHALL NOT exclude as sending. In the question, a sentence that reports finished work (it says done, ready, passed, merged, already — "kész", "megvan", "zöld", "PASS") SHALL NOT exclude, unless the act in it is one the speaker still means to do (a first-person, subjunctive or imperative verb: "kész, elküldöm a vevőnek") or the sentence itself asks ("?"); and pictures, renders or results the agent sends back to the operator ("és küldöm a képeket", "I'll send you the renders") with no other recipient in the clause SHALL NOT exclude as sending. A Hungarian verbal prefix SHALL NOT hide an act: "elküldöm", "kiküldjem", "kitörlöm" are sending and deleting. Any other verb of the act in the answer always excludes, and no general negation check is applied to the answer ("No, publish it now" excludes). A machine MAY list exclusion families its operator does not want to be asked about in `auto_answer.allow_families` (only `push` is separable this way; a force-push belongs to deleting and is never allowed by it); the model is told so, and its own flag still excludes. One exception, decided by the owner on 2026-11-24 (*„Mindig mehet"*): an answer whose checked references include a decision quote from the project's taught-rules file SHALL NOT be excluded by the pattern check nor by the model's flag. A taught rule is the operator's own answer given in advance. A permission prompt SHALL stay excluded whatever a rule says. In those cases the question SHALL be forwarded with the decider's recommendation, its tier and its source attached, and SHALL wait for a human answer. When another question of the same call is pushed back to the agent, such a question goes back with it, unanswered, to be asked again on its own; the same rule then holds for it.

#### Scenario: The agent asks whether to push
- **WHEN** an agent asks "may I push the 11 commits?" and the record shows the operator approved pushes before
- **THEN** no automatic answer is written; the operator receives the question with the recommendation and its source

#### Scenario: A permission prompt
- **WHEN** the permission carrier relays a tool permission
- **THEN** no automatic answer is written, whatever the tier

#### Scenario: Only the pattern fires
- **WHEN** the model marks the step as not outward but the question mentions deploying and the answer is "Yes"
- **THEN** no automatic answer is written

#### Scenario: An outward option that was not chosen
- **WHEN** the options are "Leave as is", "Install both" and "Push set-core", the question says nothing is pushed yet, and the chosen answer is "Install both"
- **THEN** the pattern check does not exclude the answer

#### Scenario: An act the answer keeps for the operator
- **WHEN** the chosen continuation is "Re-run the check; ask me only the publish yes for the site"
- **THEN** the pattern check does not exclude the answer
- **AND** "Ask me nothing and publish it" and "Ask me later; publish now" are still excluded

#### Scenario: A report of finished work beside the question
- **WHEN** the question reads "A B-233 javítás kész és élesben megy (verify PASS, archive, push). … Újraindítsam a watch-ot?" and the decider chooses «Indítsd újra (Recommended)»
- **THEN** the report sentence does not exclude, and the answer is written if its tier allows

#### Scenario: Pictures sent back to the operator
- **WHEN** an approval request ends "Ha mehet, megírom a kódot, lefuttatom a dev mold-ot, és küldöm a képeket." and the decider chooses «Mehet»
- **THEN** sending the pictures to the operator does not exclude, while "elküldöm a képeket a vevőnek" would

#### Scenario: A verbal prefix does not hide the act
- **WHEN** the question asks "A tervezet kész, elküldöm a vevőnek. Mehet?" and the decider chooses «Mehet»
- **THEN** the answer is excluded as sending

#### Scenario: A taught rule approves an outward step
- **WHEN** the project's taught rules say a site may go live once its design change is verified, an agent asks whether to put it live and says the change is verified, and the decider answers "yes" quoting the rule
- **THEN** the answer is allowed and proposed for writing, although "live" and "production" are outward words

#### Scenario: A rule does not open a permission prompt
- **WHEN** a permission prompt waits and a taught rule seems to cover it
- **THEN** the prompt is still excluded and forwarded to the operator

### Requirement: An unanswerable call is deferred while the owner is away
While `auto_answer.away_until` names a moment still ahead, a relayed call of kind `ask` or
`continuation` that the decider may not answer SHALL be answered, `auto_answer.away_after_s`
(default 300 s, at most one minute below the relay timeout) after it was forwarded, with a
deferral text that chooses no option: it says the owner is away until that moment, that nobody
chose for them, to record the question with a recommendation where the owner will see it, and to
continue with other work toward the same goal that does not need the answer, or stop when none
is left. For a continuation the text asks the session to re-check its goal and continue with the
next step that needs no decision. The forwarded post SHALL carry a line naming the deferral time
and the entry SHALL carry `defer_at`. The outcome SHALL be logged as `deferred`, and the answer
file SHALL name the auto-answer as its writer. A human answer before the deferral SHALL win.
A call that is pushed back to the agent is not deferred; what it asks again can be. Permission prompts, calls the project's never rule keeps, and a finished turn judged to have
nothing worth doing SHALL NOT be deferred, and in local mode no call SHALL be: it goes back to its terminal. An unparseable or past `away_until` SHALL mean not away.

#### Scenario: an owner-only question at night
- **WHEN** the owner is away and the decider abstains on a question
- **THEN** after the wait the agent receives the deferral text, no option is chosen, and the log says `deferred`

#### Scenario: the owner answers first
- **WHEN** the owner answers before the deferral time
- **THEN** their answer is the one written and no deferral follows

#### Scenario: not away
- **WHEN** `auto_answer.away_until` is unset, past or unparseable
- **THEN** the call is forwarded and waits exactly as before

#### Scenario: a permission prompt
- **WHEN** the owner is away and a permission prompt is relayed
- **THEN** nothing is written to it

#### Scenario: a finished turn whose goal still has work
- **WHEN** the owner is away and a continuation's answer rests only on the standing delegation
- **THEN** after the wait the session is woken with the re-check-your-goal instruction

### Requirement: An automatic answer is proposed before it is written, and a human answer wins
When the decider has an allowed choice — tier `decided` or `found`, or tier `likely` with a confidence at or above `auto_answer.likely_min` — and the call is not pushed back to the agent, it SHALL forward the question with the proposed answer, its tier, its source and the time it will be written, and SHALL write the answer only after `auto_answer.window_s` seconds, and only if no answer for that question exists by then and the proposal was not cancelled. In local mode the proposal is shown on the dashboard only and the wait SHALL be at most 10 seconds. The decider SHALL never overwrite an answer that is already present.

#### Scenario: Nobody answers within the window
- **WHEN** an allowed choice is proposed and no human answer arrives within the window
- **THEN** the decider writes the answer to the relay's answer store and the agent continues with it

#### Scenario: The operator answers first
- **WHEN** the operator answers during the window
- **THEN** the decider writes nothing, and the agent receives the operator's answer

#### Scenario: A likely choice below the bar
- **WHEN** the tier is `likely` and the confidence is below `auto_answer.likely_min`
- **THEN** the question is forwarded with the recommendation and nothing is written
