# Proposal: fleet-super-coordinator

## Why

To tell one of a dozen projects something, the owner has to find the project, open its terminal and
type there. Text for two projects takes two trips, and "what finished since this morning?" takes a look
at each. The owner asked for one place to type or dictate anything (2026-12-28).

## What Changes

- A `tell` control in the fleet header opens one text box with the existing dictation.
- Enter shows whose the text is, one part per project. A second Enter sends each part to the project's
  lead, or starts a coordinating agent where none runs.
- A question about the fleet is answered in the panel and sent to nobody.

## Capabilities

### New Capabilities
- `fleet-capture`: one input for all projects.

### Modified Capabilities
(none)

## Impact

- Layer 1: `fleet/capture.py`, `api/fleet_capture.py` (`POST /api/fleet/capture`, `…/send`). Web: `FleetCapture.tsx`,
  `fleetCapture.ts`. Starting an agent uses the route that exists.
- Not in this change: a Discord entry for the same input, and speech as output (Phase 4).
