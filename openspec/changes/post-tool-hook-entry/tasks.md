## 1. Program and module

- [x] 1.1 `lib/set_orch/post_tool.py`: `run`, `main`, isolated handlers, lazy logger
- [x] 1.2 `bin/set-hook-post-tool`: both switches checked before any import, mode 755
- [x] 1.3 `tests/unit/test_post_tool.py`

## 2. Wiring

- [x] 2.1 `set-deploy-hooks`: deploy the one command, migrate the old two, canonical check
- [x] 2.2 `install.sh` links the program; `capability-guide.md` rows
- [x] 2.3 Deploy tests: fresh tree, migration, hand-authored survives, second run a no-op
- [x] 2.4 `.claude/settings.json` PostToolUse carries the one command (edited last)

## 3. Proof

- [x] 3.1 Per-call cost before and after, 40 runs each (in design.md)
- [x] 3.2 Mutation checks: isolation, switch-off-no-import, migration

## 4. Review findings (2026-12-06)

- [x] 4.1 W1: project-bin form only with the tree's own executable program; test without it
- [x] 4.2 W2: cap the combined text, drop the read-run text when over
- [x] 4.3 W3 and BaseException: `SET_LOG_LEVEL=DEBUG` diagnostics in module and program
- [x] 4.4 Suggestions 1-7: spec wording and info line, deploy edge-case tests, NullHandler and bytes tests, switch parity test, timings with a config file, stale docstrings, `HANDLERS` dict
- [x] 4.5 Second review (focused on the deploy migration): eight settings shapes traced by hand, none ends in exit 127, a lost hand-authored command or a changed hand-authored entry; an info line now says when a tree that ran the old two from its own `bin/` is wired by name; the project-bin test is `-f` and `-x`
- [ ] 4.6 Tests still missing (second review): no matcher-less entry at all beside a matcher entry; a non-executable `bin/set-hook-post-tool`; a tree that gains the executable after the bare command is present; a target directory with a space; the cap at exactly `MAX_CHARS`
- [ ] 4.7 Measure which length Claude Code's 10 000-character limit applies to — the decoded `additionalContext` or the JSON line — with a 9 400-character multi-line text, and set the cap's margin from that
- [ ] 4.8 The matcher info line is computed before the merge and is not gated on the auto-clear-only mode, where nothing is removed; make it state only what happened
- [ ] 4.9 One place for the command-name normalisation that `canon`, `_has_hook`, `old_post_count` and `old_post_matcher` each carry

