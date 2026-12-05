## 1. Placement order (core: `lib/set_orch/heavy_runs.py`)

- [x] 1.1 `heavy_runs.prefer` (`local` default, `remote`); `decide` tries the hosts first with `remote` for an opted-in tree that may leave, then this machine within its slots and limits, else waits [REQ: a-machine-may-send-heavy-runs-to-a-host-first]
- [x] 1.2 The runner's notice names the rule: busy, or "sends heavy runs to a host first" [REQ: a-machine-may-send-heavy-runs-to-a-host-first]
- [x] 1.3 `saturated()` (the gate's question) answers "prefers a host" while `prefer` is `remote` [REQ: the-agent-gate-steers-a-direct-heavy-command-only-while-the-machine-is-saturated]

## 2. Tests and live check

- [x] 2.1 Unit tests for the four scenarios of the new requirement and the gate's new scenario; each fails without the change [REQ: a-machine-may-send-heavy-runs-to-a-host-first]
- [x] 2.2 Live: on this machine with `prefer remote`, an idle-machine run of set-core's heavy-runs tests goes to the first host [REQ: a-machine-may-send-heavy-runs-to-a-host-first]
  - Measured 2026-12-05 17:22 at aef4d558: `set-run-heavy -- .venv/bin/python -m pytest tests/unit/test_heavy_runs.py -q` with this machine at "slots 1/2 held — room" printed "this machine sends heavy runs to a host first (heavy_runs.prefer remote); running on itldev1", 64 passed; ledger `{"project": "set-core", "where": "itldev1", "run_s": 21.4, "exit": 0}`.

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN prefer is remote, the project opted in, this machine has room and the first host is free THEN the run goes to that host and the notice says so [REQ: a-machine-may-send-heavy-runs-to-a-host-first, scenario: a-free-host-is-preferred]
- [x] AC-2: WHEN prefer is remote and every host is full while this machine has room THEN the run runs here [REQ: a-machine-may-send-heavy-runs-to-a-host-first, scenario: the-hosts-are-full]
- [x] AC-3: WHEN prefer is remote and the project has not opted in THEN the run is decided as with local [REQ: a-machine-may-send-heavy-runs-to-a-host-first, scenario: a-project-that-may-not-leave]
- [x] AC-4: WHEN prefer is unset and this machine has room THEN the run runs here [REQ: a-machine-may-send-heavy-runs-to-a-host-first, scenario: the-default-is-unchanged]
- [x] AC-5: WHEN prefer is remote and an agent runs npm test on an idle machine THEN the gate refuses it with the runner command [REQ: the-agent-gate-steers-a-direct-heavy-command-only-while-the-machine-is-saturated, scenario: the-machine-prefers-a-host]
