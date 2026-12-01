## 1. Core (`lib/set_orch/fleet/`)

- [x] 1.1 `auto_answer.py`: `SOURCE_DELEGATION`, `LEVELS`, `level_of(source)`; `source_class` honours a `delegation` flag
- [x] 1.2 `auto_answer.py`: `operator_turns_dated` (+ `operator_turns` as wrapper); `check_references` dates operator refs from the newest matching turn
- [x] 1.3 `auto_answer.py`: `date_excerpt(path, quote)` — git blame of the quoted lines, mtime fallback; `Reference` gains `delegation`, `dated`, `dated_by`, persisted in `as_record`
- [x] 1.4 `auto_answer.py`: `mark_delegation(answer, standing, cwd)` in `decide`; the PRECEDENCE block in `build_prompt`
- [x] 1.5 `auto_answer.py` + `auto_answer_worker.py`: `delegation_only(answer, question)` exclusion with the ender exception
- [x] 1.6 `citation_view`: `level`, `dated`, `dated_by`, `delegation`
- [x] 1.7 Unit tests for 1.1–1.6, each mutation-checked

## 2. Web

- [x] 2.1 Parse `level`/`dated`/`dated_by`; order chips by level then date; date on the chip; level line in the popup; tests
- [x] 2.2 `pnpm build`, restart `set-web`, look at it in the browser
  - Looked at 2026-12-01 on the running dashboard (restarted 01:41). No relay call was waiting, so the relay list and one detail were replaced IN THE BROWSER TAB ONLY with real `citation_view` output; nothing was written to the relay state. Seen: the verdict "not written: rests only on the standing delegation"; the chips in precedence order taught rule → decision `07-24` → standing delegation; the popup line "level 2 of 6 · taught rule · …, dated by git". Found by looking and fixed: a long file name truncated the date off the chip → the date now comes before the file name.
  - Measured on real committed lines: `date_excerpt` gave git 2026-07-24 for the CLAUDE.md deploy constraint and git 2026-11-29 for the taught rule.
