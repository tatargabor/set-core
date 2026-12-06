## 1. Fleet lean start

- [x] 1.1 `lean_start.launch_args(project)`: the two keys, list or comma string, `none`/empty keeps everything, never raises
- [x] 1.2 Wire into `_do_start` after the provider block and before the mandate block
- [x] 1.3 Wire into the recover path with the project recorded at start; unchanged when nothing is configured
- [x] 1.4 Tests: value forms, project override, merge with provider and mandate settings, opening line last, recover
- [x] 1.5 Set the machine values (five plugins, four connectors, per-project exceptions where they are used)
- [x] 1.6 After the next agent-owner restart, measure a fleet start's first-call context against earlier starts of the same tree and class — measured 2026-12-06 after the 16:08 restart, n=3: two workers of one tree 100.7 k against that tree's 102.2 k median (−1.4 k), one desk of another tree 86.5 k against its 95.2 k (−8.7 k); well under the headless −13.5 k the proposal quotes (`docs/research/token-usage-2026-12-06.md`, last section). The machine-wide medians this task first named (93 k desk, 105 k worker) mix trees, so the same-tree medians were used. A repeat over a day's starts is a follow-up outside this change.

## 2. Doctor start-context

- [x] 2.1 `start_context.measure` and `check`: medians of two windows, budget, growth
- [x] 2.2 Register after `start-load`
- [x] 2.3 Tests: slug, exclusions, first-record rule, skip, warn on budget, warn on growth, bad input
