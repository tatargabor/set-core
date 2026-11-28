## Context

B-273, corrected surface (see the register entry for the measured chain). The relay board answers
a single-question call on the option click — right for single choice, wrong for multi-select. The
flag already exists at both ends: the envelope carries it per question, the decider's `Question`
dataclass has it, and the Discord route honours it. Only the board's carrier chain drops it.

## Goals / Non-Goals

**Goals:** carry `multi` to the board; collect-then-send for multi; joined answer; everything
else byte-identical. **Non-Goals:** the Now card and the owner-queue contract (`now-card-multi-select`
covers those, with the publisher project's side already done); the Discord route (already
correct); the decider (its proposal for a multi question is unchanged — only the operator's own
answering changes).

## Decisions

- **D1 — The flag rides the existing options path, record-first.** `pending["questions"]` gains
  `multi` (the decider's `Question.multi`, already parsed from the envelope), and the detail API
  copies it through beside `options`. Where the decider has no record the board already shows no
  options — so no flag means no options means nothing to collect; absent reads as single-choice.
- **D2 — Selection state is per question a LIST, only for multi.** The board's pick state stays
  `string | undefined` for single choice (one-click unchanged); a multi question holds
  `string[]`. Split state, not a union: a union would make every existing one-click path re-prove
  itself against a shape it never uses.
- **D3 — `oneClick` learns the flag, nothing else does.** The pure half's rule "a single-question
  call is sent by the click" gains "and that question is not multi". `readyToSend` gains a multi
  form (at least one pick, or a note). A `composeMulti` joins the picks in option order with ", "
  and appends the note as `picks — note`, mirroring `composeAnswer`.
- **D4 — The Send control reuses the board's existing send-all button shape**, shown for a
  one-question multi call too (labelled Send, not "send all 1"). Per the overlay rule it changes
  nothing under it; it is disabled while nothing is pickable to send, which the multi form of
  `readyToSend` already answers.
- **D5 — Join format is comma-space, in option order.** The agent's own terminal submits
  multi-select as the selected labels joined by ", " — the board sends what the terminal would,
  so the agent parses its own answer shape. Selection order does not matter; option order does.

## Risks / Trade-offs

- [A pending record written before this change has no `multi`] → reads as single-choice: the
  pre-change behaviour, not a new failure; the record is short-lived (the decider's window).
- [The owner taps fast out of habit] → on multi the first tap now selects instead of sending;
  the Send control is visible beside the picks, and the row status still shows the call waiting
  until sent. One extra tap is the reported ask.
- [Teach beside a multi answer] → the taught rule records the joined answer as the operator's
  own words, as it does for a noted single pick today; no change needed.

## Migration Plan

Additive flag and UI; no migration. The publisher-side contract work is independent.

## Open Questions

(none)
