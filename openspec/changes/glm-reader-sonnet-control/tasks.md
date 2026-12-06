## 1. The GLM reader (`set-glm-read`)

- [x] 1.1 `lib/set_orch/glm_read.py`: build the prompt (question, named paths, word limit from `glm_read.max_words`, `file:line` rule, no verdict, write nothing) [REQ: a-glm-read-answers-a-question-about-the-project-with-a-bounded-cited-digest]
- [x] 1.2 Build the session arguments: `set-glm -p`, model `glm-5.3`, `--allowedTools` read-only list, `--disallowedTools Edit Write NotebookEdit WebFetch WebSearch`, cwd = repository root [REQ: a-glm-read-cannot-change-anything]
- [x] 1.3 Deny check before any call: `glm_read.deny` names/`prefix*` patterns, project resolved with `heavy_runs.project_name`, exit 3 with the entry on stderr [REQ: a-project-whose-owner-forbids-glm-is-refused]
- [x] 1.4 Run the session; exit 4 with a "use Sonnet" line when output or stderr carries `1113`/`1302`; otherwise pass the session's exit code through [REQ: exhausted-glm-credit-is-a-distinct-exit-so-the-caller-falls-back]
- [x] 1.5 `bin/set-glm-read` entry point with `--help`, logging, and `--print-args` (the arguments without running) [REQ: a-glm-read-answers-a-question-about-the-project-with-a-bounded-cited-digest]
- [x] 1.6 Unit tests for 1.1–1.4 with a fake runner [REQ: a-glm-read-cannot-change-anything]

## 2. The night queue (`set-glm-night`)

- [x] 2.1 Read `glm_night.jobs`, resolve each project through the registry, run `set-glm-read` in its root one at a time, write `.set/glm-night/<date>/<name>.md` [REQ: the-night-queue-runs-every-configured-job-once-one-at-a-time]
- [x] 2.2 Stop on exit 4, mark the rest `skipped (no credit)`, exit 4 [REQ: exhausted-credit-ends-the-night-run]
- [x] 2.3 Unknown project / no root / denied → skipped with reason, continue, exit 1 [REQ: a-job-that-cannot-run-is-skipped-not-fatal]
- [x] 2.4 `bin/set-glm-night` entry point; unit tests for 2.1–2.3 with a fake reader [REQ: the-night-queue-runs-every-configured-job-once-one-at-a-time]

## 3. Routing rule and machine-local setup

- [x] 3.1 `templates/core/rules/model-routing.md` and `.claude/rules/model-routing.md`: bulk-reading row → `set-glm-read`; steering row → Sonnet controls, Opus subagent for hard code, Sonnet review per commit [REQ: the-model-routing-rule-names-the-glm-reader]
- [x] 3.2 `capability-guide` row for `set-glm-read` / `set-glm-night` [REQ: the-model-routing-rule-names-the-glm-reader]
- [x] 3.3 Link the two commands into `~/.local/bin` (install.sh list) and check `command -v` [REQ: a-glm-read-answers-a-question-about-the-project-with-a-bounded-cited-digest]
- [ ] 3.4 Machine-local: `providers.json` per-project `anthropic/sonnet` for set-* projects (mode 600 kept); `glm_read.deny = ["aiplus-*"]`; first `glm_night.jobs` [REQ: the-night-queue-runs-every-configured-job-once-one-at-a-time]
- [ ] 3.5 Work host: pull set-core, install a systemd user timer at 01:30 for `set-glm-night`, run once by hand [REQ: the-night-queue-runs-every-configured-job-once-one-at-a-time]
- [x] 3.6 Live check: one real `set-glm-read` question in set-core answered with `file:line` citations; a denied project refused with exit 3 [REQ: a-glm-read-answers-a-question-about-the-project-with-a-bounded-cited-digest]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN set-glm-read runs inside a repository THEN a GLM session runs in its root and its final text is printed, the prompt naming the word limit and the citation rule [REQ: a-glm-read-answers-a-question-about-the-project-with-a-bounded-cited-digest, scenario: a-question-is-answered-from-the-tree]
- [x] AC-2: WHEN paths are named THEN the prompt names them as the material to read first [REQ: a-glm-read-answers-a-question-about-the-project-with-a-bounded-cited-digest, scenario: named-paths-reach-the-prompt]
- [x] AC-3: WHEN the arguments are built THEN only read tools are allowed and the editing/network tools are disallowed [REQ: a-glm-read-cannot-change-anything, scenario: the-tool-list-is-read-only]
- [x] AC-4: WHEN the project matches glm_read.deny THEN no session starts, stderr names the entry, exit 3 [REQ: a-project-whose-owner-forbids-glm-is-refused, scenario: a-denied-project]
- [x] AC-5: WHEN the session fails with [1113] THEN exit 4 and stderr says use Sonnet [REQ: exhausted-glm-credit-is-a-distinct-exit-so-the-caller-falls-back, scenario: out-of-credit]
- [x] AC-6: WHEN the deployed rule is read THEN it names set-glm-read for bulk reading and Sonnet for steering [REQ: the-model-routing-rule-names-the-glm-reader, scenario: the-rule-carries-both-rows]
- [x] AC-7: WHEN two jobs are configured THEN each gets its dated digest and two ok lines in order [REQ: the-night-queue-runs-every-configured-job-once-one-at-a-time, scenario: two-jobs-run-in-order]
- [x] AC-8: WHEN no jobs are configured THEN nothing runs and exit 0 [REQ: the-night-queue-runs-every-configured-job-once-one-at-a-time, scenario: nothing-configured]
- [x] AC-9: WHEN job 2 of 3 exits 4 THEN job 3 is skipped (no credit) and exit 4 [REQ: exhausted-credit-ends-the-night-run, scenario: the-second-of-three-jobs-runs-out-of-credit]
- [x] AC-10: WHEN a job names an unknown project THEN it is skipped with that reason, the next runs, exit 1 [REQ: a-job-that-cannot-run-is-skipped-not-fatal, scenario: an-unknown-project]
