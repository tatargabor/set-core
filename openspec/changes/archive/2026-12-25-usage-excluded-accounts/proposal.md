# Proposal: usage-excluded-accounts

## Why

The owner, 2026-12-25: „claude előfizetést vedd ki a chrome sessionös szamolasbol most nem hasznaljuk". An
unused subscription pulls the pooled Claude week of the fleet header down. Deleting its stored session does
not last: the next Chrome rescan finds it again.

## What Changes

- `usage.excluded_accounts` in the machine configuration names accounts the measurement leaves out.

## Impact

- `lib/set_orch/usage/accounts.py`
