## Why

A multi-select question reaches the Now card as an ordinary option list, and the card answers
on the FIRST tap — the remaining choices are silently dropped (B-273, reported by the owner
2026-11-29: *„ha multiple choice választó van … amint az elsőt megnyomom, már küldi is vissza
a terminálnak. pedig multiple esetén külön küldés gomb kellene"*). The relay envelope already
carries the `multi` flag per question; the owner-queue contract has no field for it, so the
publisher cannot tell the card, and the card has no select-then-send interaction.

## What Changes

- The owner-queue item gains an optional **`optionsMulti: true`** field: the offered options
  may be chosen together, and a choice is not an answer until it is sent.
- The card renders a multi item's options as **toggles with a separate Send button**; the
  answer is posted only on Send, carrying every selected option id. Non-multi items keep the
  one-tap answer unchanged.
- The write command's answer payload gains **`options: [<id>…]`** (a list beside the existing
  single `option`), with validation that refuses a list on a non-multi item and an empty send.
- The publisher side (passing `multi` from the relay envelope into `optionsMulti`, and joining
  the selected labels for the relay answer) is the publisher project's work, requested
  separately — this change makes the framework able to carry and honour it.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `fleet-now-card`: the option-button requirement gains its multi counterpart — toggles plus a
  Send button on an `optionsMulti` item, and the answer payload's list form.

## Impact

- `lib/set_orch/fleet/owner_queue.py` — `optionsMulti` in the item shape.
- `lib/set_orch/api/now.py` — `options` on the act body, with the two refusals.
- `web/src/pages/Now.tsx` (+ its item types and the hu catalogue) — toggle + Send UI.
- Tests: unit (payload validation), e2e (multi item taps two options, nothing sent until Send).
