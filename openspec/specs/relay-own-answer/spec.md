# relay-own-answer Specification

## Purpose
Lets the operator answer a waiting relayed question in their own words, differently from what the decider proposed, from the fleet's question-relay panel. The answer is the operator's own, so it is delivered at once and no exclusion or window applies. A call with one question can also be taught as a project rule in the same step. Permission prompts are not answered with free text.

## Requirements

### Requirement: The operator can answer a waiting call in their own words
The relay panel SHALL offer an answer… control on every waiting call that is not a permission
prompt. It SHALL open an overlay above the panel, with its own close control, that moves
nothing under it. The overlay SHALL show each question's text and options when the decider's
record holds them, and the question count otherwise. It SHALL hold one empty free-text field
per question; clicking an option fills that field with it.

#### Scenario: Answering differently from the proposal
- **WHEN** the decider proposed «Yes, draft it» and the operator opens answer…, types "No — and do not send it after every conversation", and sends
- **THEN** the agent receives exactly that text as the answer, and the decision log records it as the operator's answer next to the proposal

#### Scenario: A call with two questions
- **WHEN** a call has two questions and the operator fills both fields and sends
- **THEN** both answers reach the agent in their order, and the call is no longer waiting

#### Scenario: A field left empty
- **WHEN** one of the fields is empty
- **THEN** send is not available, and nothing is written

### Requirement: An own answer is the operator's answer, delivered at once
Sending SHALL write each answer to the relay's answer store for the waiting call, the same
store the chat bridge writes, so the waiting carrier answers the agent within one poll. The
route SHALL refuse a call that is no longer waiting, one already handed back to the terminal,
a permission prompt, and a count of answers that differs from the call's question count, each
with its reason. The exclusions and the window of automatic answers SHALL NOT apply: this is
the person answering. Logs SHALL carry the call id and counts only, never the text.

#### Scenario: The call ended before send
- **WHEN** the question was answered in the terminal before the operator pressed send
- **THEN** nothing is written and the overlay says the question is no longer waiting

#### Scenario: A permission prompt
- **WHEN** the waiting call is a permission prompt
- **THEN** its row has no answer… control, and the route refuses it

### Requirement: An own answer can also be taught
For a call with one question where teach is allowed, the overlay SHALL offer "also teach it for
next time" with the optional condition field. When chosen, sending SHALL go through the
existing teach route, so the answer is delivered and the rule is written and committed exactly
as Teach does.

#### Scenario: Answer and teach
- **WHEN** the operator types an own answer, ticks "also teach it", adds a condition and sends
- **THEN** the agent receives the answer, and the project's taught-rules file gains the entry with that answer and condition

### Requirement: A multi-select question is collected, not sent by the first pick
The board SHALL treat a question marked multi differently from a single-choice one: its option
controls SHALL toggle a selection (a click selects, another click unselects, visibly) and SHALL
NOT answer the call; the answer SHALL be posted only by an explicit send control, which SHALL be
unavailable while nothing is selected and no note is written. The sent answer SHALL carry every
selected label, in the question's option order, comma-joined — the multi-select answer shape the
agent's own terminal uses — with a written note travelling after the picks as it does beside a
single pick today. The question's multi flag SHALL travel the same chain as its options: the
decider's pending record and the board's detail both carry it. A question not marked multi
SHALL keep the one-click answer, and a call with several questions SHALL keep its send-all.

#### Scenario: One multi question, two picks
- **WHEN** a waiting call holds one multi question and the owner clicks two options
- **THEN** nothing is sent by the clicks; the selection shows both
- **AND** the send control posts one answer holding both labels, comma-joined

#### Scenario: Send with nothing picked
- **WHEN** a multi question has nothing selected and no note written
- **THEN** the send control is unavailable and no answer is posted

#### Scenario: A single-choice question is unchanged
- **WHEN** a waiting call holds one question not marked multi and the owner clicks an option
- **THEN** the call is answered by that click, exactly as before this requirement

#### Scenario: The flag is missing
- **WHEN** the decider's record holds no multi flag for a question
- **THEN** the board treats it as single-choice (one click answers)
