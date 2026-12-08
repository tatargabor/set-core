## 1. Hook

- [x] 1.1 `read_run.py`: read-only classification, run counter with the 1.5 s batch approximation, context lookup (snapshot, transcript tail), reminder text, ledger
- [x] 1.2 `bin/set-hook-read-run`: thin entry point, always exit 0, no output on error
- [x] 1.3 Per-session and per-agent state under the user's state dir (0700/0600, atomic, non-blocking lock); kill switch and thresholds through local config
- [x] 1.4 Tests in `tests/unit/test_read_run.py`

## 2. Wiring

- [x] 2.1 set-core's `.claude/settings.json`: inside the first matcher-less `PostToolUse` entry
- [x] 2.2 `set-deploy-hooks`: guarded command, canonical check; deploy tests extended
- [x] 2.3 `install.sh` command list; capability-guide row

## 3. Proof

- [x] 3.1 Live: one headless stream-json session, three separate reads; hook on reports the notice, `SETCORE_READ_RUN=off` does not
- [ ] 3.2 After a week: read `ledger.jsonl` and compare the follow-up single reads with the pre-hook share of single-read runs
- [x] 3.3 Decide whether one process should serve both PostToolUse hooks (rule-refresh and this one) — yes, change `post-tool-hook-entry` (`set-hook-post-tool`; ~38 ms to ~20 ms per call)
- [ ] 3.4 Replace the 1.5 s "came alone" proxy with a measurement at fire time: group the last assistant entries of the transcript tail by message id and fire only when each of the last N tool-using messages carried exactly one tool call (first review, W4)
- [ ] 3.5 Cap the notices per session and back off when the follow-up window shows the notice was ignored (first review, W6)

## 4. Review findings (2026-12-06)

- [x] 4.1 Allowlist classification at command position, redirect and compact curl flag holes closed
- [x] 4.2 Lock retried for about 30 ms
- [x] 4.3 Kill switch checked in the entry point, fails closed, spellings `off`/`0`/`false`/`no`; lazy `shutil`, no regex at all
- [x] 4.4 Subagent recognised by `agent_id` or a `/subagents/` transcript path; real payload measured (design.md)
- [x] 4.5 Tests for the busy lock, machine-level switch, subagent lookup, transcripts, non-dict input, clock skew, redeploy placement
- [x] 4.6 State before ledger, `math.isfinite`, entry point mode 755
- [x] 4.7 Spec states the `agent_id` reliance, the dropped event, pruning, switch cost, no cap, privacy

## 5. The subagent bound (2026-12-07)

Why: measured over 24 hours of subagent transcripts, none started above 150k tokens; the 36 runs that grew
past 200k were 63 % of the subagent spend (bug register B-354).

- [x] 5.1 `_agent_bound` in `lib/set_orch/read_run.py`: the subagent's own transcript tail every 5 tool calls, a hand-back notice at `read_run.agent_bound_tokens` (200000), repeated after 25 calls, `0`/`off` disables, ledger line
- [x] 5.2 Eight tests in `tests/unit/test_read_run.py`; with the call in `handle` disabled 3 fail; the file: 311 passed on the heavy-run host
- [x] 5.3 Live: with the bound at 15000 and a lookup on every call for this project only, an `Explore` subagent making three Read calls quoted the notice after its second call ("about 16k tokens") and none after the third. The first call's lookup finds no usage line yet, so the notice lags one request. The two test values were removed afterwards
- [x] 5.4 `model-routing.md` (rule and template): a subagent is one bounded piece on the narrowest agent type; capability guide row
- [x] 5.5 Measure after a working day: ledger lines with `agent_bound`, and whether subagent runs above 200k fell against the 2026-12-07 baseline (36 of 179 runs, 104.0 M of 166.4 M price-weighted tokens)
  - Measured 2026-12-08 20:10. Ledger: 53 lines with `agent_bound` from 2026-12-07 09:31 to 2026-12-08 17:48, 50 of them in one project; values 16 152 to 243 138, median 207 395. `scripts/session-spend.py --hours 24`: 233 subagent runs, 130.4 M price-weighted tokens; 48 runs grew past 200k, 49.8 M (38 %).
  - Against the baseline (the research document says 36 of 181 runs, 63 % of the weighted tokens): the share of runs that pass 200k did not fall (20 % → 21 %); their share of the weighted tokens fell from 63 % to 38 %. So a run still reaches the bound as often, and spends less after it. Not measured: what one notified subagent did next, because a ledger line carries no session or agent id; and the 16 152 value under a 200 000 bound is unexplained.
