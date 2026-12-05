## Why

`set-run-heavy` runs a heavy command on this machine whenever it has room, and offloads only when
it does not. That was right while the only hosts were a borrowed test box and a laptop-class Mac.
On 2026-12-05 a dedicated Linux host came online (32 threads, 64 GB) that runs a consumer's full
browser suite (2520 tests) in 274 s while this machine was at load 50–95. The owner's words that
day: *„ha gyorsabb ott a futás akkor fusson ott alapból és ha ott nincs hely akkor meg itt"*, and
*„lehessen az hogy … minden oda megy és lokálban nem fut, vagy csak 1 lokálban … gép dönti el.
andris lehet kevesebbet bír lokálban"* — the order of preference is a property of each machine.

`heavy_runs.local_slots 0` looks like "everything goes out" but is not: a project that has not
opted into offloading would then wait forever, because it may not leave and has no local slot.

## What Changes

- A machine-local setting `heavy_runs.prefer` (`local`, the default and today's behaviour, or
  `remote`). With `remote`, the runner tries the registered hosts FIRST for a project that opted
  in, and runs locally only when no host qualifies or has room — still within the local slots and
  the saturation limits. A project that has not opted in runs locally as before.
- `heavy_runs.local_slots` keeps capping local runs (e.g. 1 on a weaker machine).
- With `remote`, the agent gate steers every direct heavy command to the runner, not only under
  saturation, so a direct `npm test` reaches the host too.
- The runner's notice says why a run left: "this machine is busy (…)" or "this machine sends heavy
  runs to a host first".

## Capabilities

### Modified Capabilities

- `heavy-run-offload`: the placement order becomes a machine setting; the gate follows it.

## Impact

- Core: `lib/set_orch/heavy_runs.py` (`decide`, `saturated`, the runner's notice).
- Tests: `tests/unit/test_heavy_runs.py`.
- No consumer change; the setting is machine-local config, never committed.
