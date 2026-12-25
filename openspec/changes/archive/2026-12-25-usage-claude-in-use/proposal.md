# Proposal: usage-claude-in-use

## Why

The owner, 2026-12-25, on the built screen: „a claude-t hibásan az elején mutatja mert latom beelszamol az osszesitettbe".
Measured then: the strip led with 24 %, which was 12.5 % (the mean of 17 % and 8 %) divided by 52 % of the week run. The
subscription in use stood at 17 %.

## What Changes

- The Claude mark is the 7-day window of the subscription in use, and its number is the spent share.
- The pooled figure of 2026-11-08 is removed from the header and from the detail.
- While it is not known which subscription is in use, each shows its own mark.

## Impact

- `web/src/lib/fleetUsageBars.ts`, `web/src/components/FleetUsageStrip.tsx` and their tests
