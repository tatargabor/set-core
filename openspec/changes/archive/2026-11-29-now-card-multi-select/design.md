## Context

B-273. The relay envelope carries `multi` per question; the owner-queue contract, the publisher's
item and the card drop it; the card's option button answers on the first tap. The Discord route
already handles multi correctly (collect, close on ✅) — the card is the gap. The publisher project
passes the flag through on its side (requested separately over the bus); this change is the
framework half: carry the flag, and honour it in the interaction and the payload.

## Goals / Non-Goals

**Goals:** `optionsMulti` on the item; toggle + Send UI; `options` list in the answer payload with
strict validation; non-multi behaviour byte-identical. **Non-Goals:** the publisher's flag
plumbing and label-joining (its repo); the question relay's own carrier (unchanged — a multi
question is still ONE question with one answer text, composed by whoever answers); teaching or
delegation behaviour.

## Decisions

- **D1 — The flag is per item, named `optionsMulti`.** Not per option (a per-option flag cannot
  say "several may combine"), and not `multi` (too broad — the item may grow other list-ish
  fields). Boolean, optional, default false: absent reads as one-tap-one-choice, so every
  existing publisher keeps working unchanged.
- **D2 — The card sends `options` as a LIST beside the existing `option`, not instead of it.**
  The single field stays untouched for every non-multi item, so the change is additive at the
  contract's write side too. The publisher composes the relay answer from the ids (it holds the
  labels) — the card does not join labels itself, which would be a second place the join format
  lives.
- **D3 — Validation refuses rather than repairs.** A list on a non-multi item, an empty list, a
  foreign id: each is a 400 with a reason, not a best guess. The fail direction that matters is
  the one B-273 measured: a silent partial answer. Everything ambiguous must be loud.
- **D4 — Send is disabled, not hidden, while nothing is chosen.** The control teaches the
  interaction (toggles + Send); hiding it would make a multi item look unanswerable.
- **D5 — Non-multi keeps one tap.** The owner's muscle memory and every existing item stay
  exactly as measured; the new interaction appears only when the publisher says so.

## Risks / Trade-offs

- [A publisher never sends the flag] → the card change is inert for its items (one tap, as
  today); nothing breaks. The desk request carries the publisher side.
- [The owner expects one-tap on multi too, occasionally] → one extra tap on Send; the selection
  state is visible before sending, which is the point.
- [Stale item between selection and Send] → the act re-reads the queue and refuses on a missing
  item (existing 409 path), so a send against a replaced ranking fails loudly.

## Migration Plan

Additive contract field and payload shape; no migration. Land, then the publisher flags its
multi questions; until then behaviour is unchanged.

## Open Questions

(none — the interaction was specified by the owner in the report: toggles plus a separate send.)
