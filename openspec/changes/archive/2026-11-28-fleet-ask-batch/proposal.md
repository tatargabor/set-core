## Why

Every cross-project request is delivered the moment it is sent, so a project that sends another one several non-urgent updates in a day (a page, a registry, a changelog to refresh after each change) starts or wakes that project's desk once per update. A fleet-wide notice posted straight into many rooms starts one desk per room at once.

Measured on 2026-11-28 (`fleet-ask-fact/measurements.md`, M8–M9): in five days, 49 (asker, target, day) groups held two or more requests: 130 requests, 70 of them cold desk starts. If every target got at most one cold start per day, 110 cold starts would have been 61. That is an upper bound. Replaying only the requests GLM judged deferrable gives **109 → 97 (−11 %)** (measurements M9). The 18:33/18:43 notice fan-outs started 12 desks. A replay showed that a rule holding raw room fan-outs of 5 or more relation rooms within 5 minutes would have held exactly those 12 and no request that did real work. At 3 or 4 rooms it would also have held 3–4 real requests.

## What Changes

- `set-fleet-ask <project> "<request>" --batch [daily|release]` sends the request on the bus at once, addressed to the project by name. It records the engagement as **held**: no desk is resolved or started.
- `set-fleet-ask --flush <project>` releases every held request for that project now. A sender calls it at its release, or whenever it wants the batch done.
- The fleet's takeover round releases held requests: at once to a project's live desk (no extra start), and otherwise at the daily flush time (local config `fleet_batch_flush_at`, default `09:00`). All of one project's due requests go to one desk start. A `release`-mode hold also ends after a safety bound of 7 days.
- Room adoption holds a raw fan-out: REQUESTs from one asker into 5 or more relation rooms within 5 minutes are held as `fanout` until the daily flush, or until that project's desk is live.
- A held engagement is shown on the map and in `--list` as `held`, with the time it will be released. It does not count against the asker's open bound and does not keep a desk alive. A reply linked to it answers it like any other.
- The mandate context and the project role rule say when to use `--batch`.

## Capabilities

### New Capabilities
- `request-batching`: holding non-urgent cross-project requests and releasing them together. Covers the held state, when a hold ends (live desk, daily time, flush, safety bound), the raw fan-out hold, and how held requests are shown.

### Modified Capabilities
(none in `openspec/specs/`. The engagement record and takeover live in open or archived changes. This change adds the `held` state next to them.)

## Impact

- Layer 1: `lib/set_orch/fleet/engagement.py` (state, hold fields, release, fan-out detection), `lib/set_orch/fleet/takeover.py` (an unclaimed request may come from `ask`), `lib/set_orch/api/fleet_mandate.py` (hold, flush, release in the round, map filter), `lib/set_orch/fleet/ask_cli.py` (`--batch`, `--flush`), `mandate_delivery.py`, `project_roles.py`.
- Web: the map already writes an edge's state word. `held` is added to the states it shows. A visual check is required.
- No new store. Two fields on the engagement record. One local-config key.
