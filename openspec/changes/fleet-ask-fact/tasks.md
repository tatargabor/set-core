## 1. The fact route (Layer 1: `lib/set_orch/fleet/ask_cli.py`)

- [x] 1.1 Add `tell(project, text, *, seat, re=None, run, out, err)`: one `sac send FACT <text> --to <project> [--re <ts>]`, no HTTP call, prints room and timestamp, exits non-zero with the bus's last stderr line on failure [REQ: a-fact-reaches-a-project-without-starting-anything]
- [x] 1.2 `--re <ts>` passes the link through to the bus send [REQ: a-fact-can-close-the-entry-it-answers]
- [x] 1.3 `main()`: `--fact` routes to `tell()`; `--fact` with `--question` or `--subject` is a usage error (exit 2, bus not called); module docstring and `--help` name the route [REQ: the-fact-route-excludes-the-asking-flags]
- [x] 1.4 Tests in `tests/unit/test_fleet_ask_cli.py`: no HTTP call at all on `--fact`, the exact bus argv, the `--re` link, a refused send exits 1, the flag conflicts exit 2 with no bus call; each test checked to fail with the change stashed [REQ: a-fact-reaches-a-project-without-starting-anything]

## 2. The context sentence (Layer 1: `lib/set_orch/fleet/mandate_delivery.py`)

- [x] 2.1 Every mandate's context names both forms and says `--fact` starts nothing [REQ: the-mandate-context-names-the-split]
- [x] 2.2 The desk's context adds the one-line-answer rule for a request that only reports or thanks [REQ: the-mandate-context-names-the-split]
- [x] 2.3 Tests in `tests/unit/test_fleet_mandate_delivery.py` for both kinds; checked to fail with the change stashed [REQ: the-mandate-context-names-the-split]

## 3. Record and roll out

- [ ] 3.1 Bug register B-259: state → fixed with the commit, the tests, and the measurement that will show the effect (desk mandates whose only engagement drew a "nothing to do" answer, per day, before and after) [REQ: a-fact-reaches-a-project-without-starting-anything]
- [x] 3.2 Live check: `set-fleet-ask <project> "<text>" --fact` from this session to a project with no live session → the mandate and engagement stores are unchanged (counts before and after) and the entry is in the relation room [REQ: a-fact-reaches-a-project-without-starting-anything] — done 2026-11-28 19:46: a FACT to the owner's own agent landed in its relation room; mandates 144 → 144, engagements 200 → 200. Needed `--from <seat>`, see B-260.

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN an agent runs the command with `--fact` for a project with no live session THEN a FACT from its seat addressed to the project exists, the dashboard received no request, and the mandate and engagement stores are unchanged [REQ: a-fact-reaches-a-project-without-starting-anything, scenario: a-report-to-a-project-with-no-live-session]
- [x] AC-2: WHEN the bus send fails THEN the command exits non-zero with the bus's reason and nothing is recorded [REQ: a-fact-reaches-a-project-without-starting-anything, scenario: the-bus-refuses-the-fact]
- [x] AC-3: WHEN the command runs with `--fact --re <ts>` THEN the bus send carries that link [REQ: a-fact-can-close-the-entry-it-answers, scenario: a-linked-closing-report]
- [x] AC-4: WHEN both `--fact` and `--question` are given THEN usage exit and no bus call [REQ: the-fact-route-excludes-the-asking-flags, scenario: fact-and-question-together]
- [x] AC-5: WHEN the context is rendered for a `work` mandate THEN it holds both forms and says `--fact` starts nothing [REQ: the-mandate-context-names-the-split, scenario: a-work-agent-s-context]
- [x] AC-6: WHEN the context is rendered for a `desk` mandate THEN it also holds the one-line-answer rule [REQ: the-mandate-context-names-the-split, scenario: a-desk-s-context]
