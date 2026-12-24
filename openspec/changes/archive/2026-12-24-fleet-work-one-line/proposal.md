# Proposal: fleet-work-one-line

## Why

The owner, 2026-12-24, about the work view: „alakul a csoportos nézet de nezd at hogyan lehetne attekinthetőbb",
and approved five points: „mehet a work nézet átalakítása mind az öt ponttal". Measured on the live page: 19 agents
took about 1900 px, 7 of 11 groups held one agent, the order was alphabetical with 8 quiet agents among the working
ones, and a quiet group said "1 running". He had also missed a report an agent wrote on its own, because the "latest"
view knew only where he had written.

## What Changes

- One agent, one line; the details open under the picked one.
- Ordered by urgency; the quiet ones are folded at the end. Nothing moves while the pointer is over the list.
- A `new` mark on text not looked at yet, which also brings the agent into the "latest" view.
- No frame around a single agent; a group's head counts its agents by state.

## Impact

- `lib/set_orch/fleet/state.py` (`said_at`), `lib/set_orch/fleet/work_view.py` (`brief`)
- `web/src/components/FleetWork.tsx`, `web/src/lib/fleetWorkView.ts`, `web/src/lib/fleetSeen.ts`, `web/src/lib/fleetLatest.ts`, `web/src/pages/Fleet.tsx`
- The "latest" part of the contract is in the open change `fleet-latest-mode`.
