# Proposal: fleet-usage-one-line

## Why

The owner, 2026-12-24: the token view takes too much room, is hard to take in, and breaks the fleet
header into two lines. Measured on the live page at 1847 px: the strip was 1198 px wide with fifteen
bars for seven subscriptions, and the header 64 px high.

While checking the result, one subscription turned out to be counted twice under a wrong name (B-410).

## What Changes

- At rest: one mark per provider. Claude is its pooled week; a subscription appears beside it only
  while the measurement marks it. Another provider shows the one window that will stop it first.
- The whole mark opens the detail, now a table with a column per window and the time left.
- The CLI's figures are named by who is logged in.

## Impact

- `web/src/components/FleetUsageStrip.tsx`, `web/src/lib/fleetUsageBars.ts`
- `lib/set_orch/usage/accounts.py`
