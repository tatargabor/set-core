## Context

The engagement record (`fleet-engagements.json`) tracks every cross-project request from send to answer. The takeover round runs every minute in the dashboard. It adopts raw room requests and gives an unclaimed request a desk: the project's live desk, or after a grace a started one. Desk resolution for the same project returns the live desk when one exists, so two releases in one round lead to one start.

## Goals / Non-Goals

**Goals:** one desk start per project per batch instead of one per request; zero extra starts when the desk is already live; a fleet-wide raw notice does not start a desk in every project.

**Non-Goals:** judging urgency from the text (the sender opts in, and a fan-out is detected by shape, not content); merging request texts (the text stays on the bus only, as before); changing what a request is answered by.

## Decisions

- **A new state `held`, not a flag on `open`.** `open` is in `LIVE_STATES`, which bounds the asker and keeps a desk alive. A held request must do neither. A separate state keeps every existing `open`-only path unchanged.
- **Release turns `held` into an unclaimed `open`.** The existing `_claim` then does what it already does: assigns a live desk, or starts one after the grace. A released request was sent long ago, so the grace has passed. `_unclaimed` no longer requires `source == "room"`. A batched `ask` engagement is the only `ask` record with no desk, so the extension takes over no existing branch.
- **Early release only to a live DESK.** A live non-desk session may be in the middle of other work. Releasing to it would start a desk, which is exactly what the hold avoids.
- **Fan-out threshold of 5 rooms in 5 minutes.** Replayed on 2026-11-22..28: it held the 12 notice-started desks and no request that did real work. At 4 rooms or fewer it would have held 3–4 real ones (one fan-out of 4 rooms that each did work). The threshold is a module constant with that replay next to it.
- **Default flush time 09:00 local.** A held request waits at most until the next morning. `--flush` exists for a sender that wants its batch done at its own release.

## Risks / Trade-offs

- [A request that was in fact urgent is batched by its sender.] → It still goes at once to a live desk. `--flush` releases it by hand. The map shows it as `held` with its release time.
- [A real fleet-wide request of 5+ rooms is held until the next flush.] → It goes at once to every project whose desk is live. The fix for a sender that needs it now is `set-fleet-ask` (source `ask`, never held). The context and the role rule say so.
- [The dashboard is down at the flush time.] → Due requests are released at the next round that runs. Due is a comparison, not an event.
