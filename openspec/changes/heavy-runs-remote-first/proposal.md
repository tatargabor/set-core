## Why

The owner configured this machine to send heavy runs to a host first (`heavy_runs.prefer remote`),
and in 24 hours the two busiest opted-in projects still ran 149 and 132 runs locally against 148
and 81 on a host, while this machine sat at load per core 0.87 and the main host at 0.01
(B-332). Two paths led home without anyone choosing it: `--local` skipped every host with no
condition, and a host whose slots were merely full sent the run to a local slot. The ledger could
not say which, because it dropped the `why` field it was changed to record: 0 of 899 entries
carried it (B-331).

## What Changes

- Under `prefer remote`, for an opted-in tree that can leave, `--local` without
  `--because "<reason>"` is refused (exit 2); with it, the run proceeds and the reason is ledgered.
- Under `prefer remote`, a host skipped only because its slots are held makes the run wait for it
  instead of taking a local slot. With no host able to take the run, the local fallback stays.
- The ledger entry of a local run carries `why`.

## Capabilities

### Modified Capabilities
- `heavy-run-offload`: the prefer-remote order, the `--local` flag and the ledger entry.

## Impact

- `lib/set_orch/heavy_runs.py` (`_host_decision`, `decide`, `record`, `run_heavy`),
  `bin/set-run-heavy` (`--because`).
- `tests/unit/test_heavy_runs.py`: nine new tests, each seen failing on the old code.
- A caller that used `--local` under `prefer remote` without a reason now exits 2 until it adds one.
- A run that used to spill to this machine when hosts were full now waits for the host.
