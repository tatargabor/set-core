## 1. The scanner

- [x] 1.1 `remote_visibility(cwd, url=None)`: a targeted form judging one URL alone through the same cache; the all-remotes aggregate unchanged when no URL is given [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]
- [x] 1.2 `--push-url` / `--push-remote` flags: resolve the named remote via `git remote get-url`; announce the miss and fall back to the aggregate [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]
- [x] 1.3 The report names what was judged: `(push target)` / `(all remotes)` in the summary line, `visibility_scope` in the JSON, the fallback note on stderr and in `gate_notes` [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]

## 2. The carriers

- [x] 2.1 The installed pre-push hook template passes `$1`/`$2` on every ranged call [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]
- [x] 2.2 The PreToolUse gate parses the remote from `git push` command text (options skipped, `-r/--repo`, URL direct, bare push via upstream) and passes the target to the scanner [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]

## 3. Evidence

- [x] 3.1 Eight unit tests drive the reported shape both ways (targeted pass / aggregate block / named remote / unresolvable announce / gate parsing); 142 leakscan tests pass [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]
- [x] 3.2 Mutation evidence without a stash: the pre-change scanner reproduces the false block on the reported shape (bare run exit 1) and rejects `--push-url` (unrecognized arguments) [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]
- [x] 3.3 Bug register entry B-271 written at report time with measurement, fail direction and fixed-when [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a repository has a private GitHub origin and another remote whose verdict is "unknown", and a consumer-name finding is in the pushed range THEN a push targeting the origin SHALL NOT be refused, and the report SHALL state the visibility was judged over the push target [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets, scenario: a-push-to-a-verified-private-remote-is-judged-by-that-remote-alone] — verified 2026-11-29: `test_a_push_to_the_private_origin_is_judged_by_it_alone` (exit 0, "push target" in the report), full suite 124+18 passed
- [x] AC-2: WHEN the same range is scanned without a push target THEN the aggregate over all remotes decides, "unknown" is treated as public, and the consumer-name finding blocks; the report names the scope as all remotes [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets, scenario: the-bare-aggregate-still-blocks] — verified 2026-11-29: `test_the_bare_aggregate_still_blocks_the_leak` (exit 1, "all remotes" in the report)
- [x] AC-3: WHEN the agent gate intercepts `git push <remote> …` THEN the scan is judged against that remote's URL resolved in the target repository; when the remote does not resolve, the scan falls back to the aggregate and its report announces the miss [REQ: in-push-mode-the-visibility-judged-is-the-remote-the-push-targets, scenario: the-gate-parses-the-commands-remote-and-falls-back-announced] — verified 2026-11-29: `test_the_gate_judges_the_remote_its_command_names` (origin allowed, mirror blocked) + `test_the_gate_falls_back_on_an_unknown_remote_name` (exit 2, "did not resolve"); the pre-push template passes `$1`/`$2` (bin/set-leakscan:916-917)
