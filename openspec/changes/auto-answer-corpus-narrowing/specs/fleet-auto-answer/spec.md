## ADDED Requirements

### Requirement: A partly settled question is pushed back to the agent once
When the decider may not answer every question of an `ask` call, and checked sources other than the standing delegation settle or contradict a point of it, the decider SHALL return the call to the asking agent instead of sending it to the owner. The returned text SHALL show each such source as its path and verbatim quote (or as the owner's own words), with the sentence the quote stands in or a mark where it is cut, and for a question of the call whose allowed choice rests on such a source, that choice. It SHALL say that the owner was not asked, that the agent has to check the sources itself, that only what remains open is to be asked, one clear question at a time, and that nothing is approved by it. It SHALL carry the automatic answer's mark, SHALL never count as the owner's words, and SHALL NOT contain prose of the model.

A session SHALL get at most one push-back until the owner has typed or answered something in it since (the record of it is kept for seven days). When that cannot be shown, or the push-back cannot be recorded first, there SHALL be none. There SHALL also be none for a permission prompt, a continuation, a question marked never to be answered automatically, or a question already on the owner's channel. A question SHALL NOT be a reason for a push-back when the model flags it as outward, when its text says the decision is the owner's, or when it or one of its options names an outward step. A credential, or a word of the machine's own never list, SHALL count in the question only when the question asks for leave or an option consents: it is often just the subject. Such a question in a call that is pushed back for another one SHALL be returned with the statement that it needs the owner's own word, and with no pointer to any source. Without a push-back the call SHALL go on as before. The decision log SHALL record it with the outcome `narrowed`.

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
- **THEN** the agent gets Q1's source, and for Q2 only that the owner's own word is needed and that it is to be asked again on its own

#### Scenario: A security question that only names its subject
- **WHEN** the question is "Where do we keep the client secret?" and a recorded decision settles it
- **THEN** it can be pushed back

#### Scenario: A source that does not check out
- **WHEN** the quote does not occur in the file it names
- **THEN** there is no push-back

### Requirement: The model is told what is outward on this machine
The decider's prompt SHALL list the outward acts without those the machine allows in `auto_answer.allow_families`, so that no line of it asks for a flag on an allowed act. It SHALL say that preparing a local draft or preview that reaches nobody, and reading or checking something, is not outward even when it is about a letter, an invoice, a price or a contract, and that sending, issuing, publishing or deploying it is. The checks that run on the model's reply SHALL stay the same.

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
