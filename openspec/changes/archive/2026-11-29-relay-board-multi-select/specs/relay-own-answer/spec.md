## ADDED Requirements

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
