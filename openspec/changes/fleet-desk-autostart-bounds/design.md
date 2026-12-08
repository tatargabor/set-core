## Context

Two paths start a desk: `DeskResolver.resolve`, called by `set-fleet-ask` at the moment of a request, and
the takeover watch, which every 60 s claims unclaimed requests and replaces stalled desks. Measured
2026-12-07 (B-352): every start of the storm came from the second path or from one sender addressing many
projects through the first. A desk session cost 0.6 M price-weighted tokens on average (36.5 M in 61
sessions), and its first request carried a median 90 k tokens.

## Goals / Non-Goals

**Goals:** one fresh request to one project still gets a desk without the owner; a stale request, a
restart of the services, or a fan-out can never start more than a small, stated number of sessions.

**Non-Goals:** the takeover's asker wake and interrupt paths (they type into sessions that already run);
the cost of a desk's start (B-353); the project role rule's rollout into other trees.

## Decisions

- **Three modes in the existing key, not a second switch.** One place to read, and `off` keeps working as
  set on 2026-12-07. An unknown word is `bounded`: a typo of `on` must not restore the unbounded mode.
- **`bounded` is the default.** The unbounded default is the defect. Alternative considered: default
  `off` — rejected by the owner the same day (the single fresh request must still work).
- **The age rule is enforced by construction, not by a timer.** Only the resolver call made by
  `set-fleet-ask` starts a desk, and that call happens when the request is made. The takeover's claim and
  replace paths start nothing, so no stored request of any age can start a session later. Alternative
  considered: let the takeover start for requests younger than 30 minutes — it keeps a second start path
  alive whose inputs (adoption watermark, hold release) were the ones that misfired.
- **The cap counts desk mandates declared in the last hour** (`kind=desk`, `source=start`), ended ones
  included. No new store; a failed start removes its mandate and so does not count. An unreadable count is
  `unmeasured`, never "room".
- **The refusal text is the interface.** An asking agent reads it: use `--batch` or tell the owner, do not
  loop, do not send the same request to more projects.

- **A per-project exemption from the cap, in local config** (owner's decision, 2026-12-08, relayed by a
  peer session and checked in that session's transcript as a typed human turn). One project that many
  others ask during owner-attended work was refused twice while he waited: its own desk, started and
  swept inside the hour, had used one of the three slots. Exempt starts are also left out of the count,
  so that project cannot use up the room of the others. Empty by default: no project name is in this
  repository. What still bounds an exempt project: one desk at a time (the label), only a request made
  now starts one, and `off`.

## Risks / Trade-offs

- An exempt project can be started more than the cap in an hour, once after each quiet sweep → accepted
  by the owner for the projects he lists.

- A request posted straight into a room, or released from a hold, waits for a live desk indefinitely in
  `bounded` → it stays open and visible, and its sender's waiting bound ends it; mitigation is `--batch`
  semantics the sender already has.
- A stalled desk is interrupted but not replaced in `bounded` → the request can stay unanswered until the
  owner looks; accepted, a replacement was one of the three burn paths.
- The cap is machine-wide, so a legitimate fourth request in an hour is refused → the text says how to
  queue it; the cap is configurable.
