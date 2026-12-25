# Proposal: usage-rescan-paid-check

## Why

The owner, 2026-12-25, after an unused subscription was taken out by hand: „a chrome sync utana megnezhetne hogy
aktiv-e a z elofizetes mert akkro latna hogy nem aktiv mert nincs befizetve". Measured the same day on six stored
sessions: the billing answer called one of them `past_due`, two were free accounts, three were `active`. The
organization list alone showed the overdue one as an ordinary Max plan.

## What Changes

- The Chrome rescan asks each account for the state of its subscription and stores it.
- The measurement leaves out an account nobody pays for, until a rescan finds it paid.
- The strip's rescan note says which accounts were left out, and why.

## Impact

- `lib/set_orch/usage/chrome_scan.py`, `accounts.py`, `client.py`; `web/src/components/FleetUsageStrip.tsx`
- A payment that lapses between two rescans is noticed at the next one.
