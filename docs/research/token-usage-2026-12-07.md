# Token spend, 2026-12-07 — the baseline before the optimisation, and what was changed

A line drawn on purpose: the tree was clean at `d0908331` (2026-12-07 09:28) and every change after it is
listed here, so its effect can be measured against the numbers below. Re-measure with
`scripts/session-spend.py --hours 24` (read-only, no model). "Weighted" means
input + 1.25 × cache write + 0.1 × cache read + 5 × output.

## Baseline: the 24 hours before 2026-12-07 09:40

The quota sampler read the weekly limit at 72 % at 05:50, 79 % at 06:50 and 88 % at 08:50, at 3.4 % per
hour; overage is off, so 100 % stops all work until the weekly reset.

| main sessions | sessions | weighted | share | first request (median) | peak (median) |
|---|---|---|---|---|---|
| hand-started | 47 | 128.9 M | 32 % | 100 k | 235 k |
| fleet-started work agent | 77 | 125.0 M | 31 % | 102 k | 185 k |
| headless | 220 | 62.6 M | 16 % | 44 k | 66 k |
| began with a slash command | 13 | 40.6 M | 10 % | 79 k | 347 k |
| fleet-started desk | 61 | 36.5 M | 9 % | 89 k | 127 k |
| reader (headless) | 27 | 7.7 M | 2 % | 4 k | 52 k |

445 main sessions, 13 495 requests, 401.3 M weighted: 65 % cache read, 17 % cache write, 15 % output,
2 % fresh input. 5 731 requests (42 %) were made above 200 k context.

Subagents add 166.4 M in 181 runs. None started above 150 k. 36 runs grew past 200 k and are 104.0 M
(63 %). `general-purpose` is 85 of the runs and 73 % of the spend, starting at 83-88 k; `Explore` starts
at 18 k, `code-reviewer` at 39 k.

One quarter-hour, 09:00 to 09:15: 82 M raw tokens, of which 30 desk sessions the fleet started by itself
were 47 % of the weighted spend. The quarter-hour after the brake: 15 M raw.

## What was changed, in order

| change | commit | where it acts |
|---|---|---|
| `fleet_desk_autostart off`: no desk is started for another agent's request, by the takeover watch or by a released hold | `2d1ce53a` | the owner's machine (the default is still `on`) |
| 15 self-started desks stopped, 8 waiting requests withdrawn | — | the owner's machine, once |
| `fleet_parked_wake off`, `watchdog.remediation off`, the nightly session finder's timer disabled | — | the owner's machine |
| two timers of another project that start headless agents by themselves, stopped (not disabled) | — | the owner's machine, until the next login |
| a subagent whose own context reaches 200 k is told to finish its step and report | `eee143f8` | every project on a machine whose hook entry is set-core's |
| the model-routing rule: one bounded piece per subagent, the narrowest agent type | `eee143f8` | set-core now; other projects at their next `set-project init` |
| `fleet_desk_autostart bounded` replaces `off` and becomes the default: only a request made now starts a desk, the takeover watch starts and replaces none, at most 3 desk starts an hour | change `fleet-desk-autostart-bounds` | every machine; the owner's machine since 14:02 |

## What was deliberately NOT changed

- **Main sessions above 200 k** (42 % of the requests). The lever is clearing earlier, and every clear is a
  lossy handoff; that trades accuracy for cost and is the owner's decision.
- **The first request of 80-100 k tokens.** Instruction files are about 23 k tokens of it in this repository;
  the rest is the runtime's own prompt, tool and skill listings. Not measured part by part (B-353).
- **The auto-clear watchers, the auto-answer and the permission verdict.** They act on sessions the owner
  started; their cost was not measured.
- **The fleet's defaults and the takeover's wake and interrupt paths.** A contract change: B-352 holds what
  an OpenSpec change has to decide.

## What to look at after a working day

1. Sessions the fleet started by itself: expected 0 (`journalctl --user -u set-agent-owner | grep started`
   against the starts the owner made by hand).
2. Subagent runs that grew past 200 k, and their share: baseline 36 of 181, 63 %.
3. Ledger lines with `agent_bound` in `~/.local/state/set-core/read-run/ledger.jsonl`: how many subagents
   were told, and how many requests each made after the notice.
4. The weekly limit's slope in the quota sampler: baseline 3.4 % per hour at the worst.
