## IN SCOPE
- `set-glm-night`: the configured job list, run one job at a time through `set-glm-read`
- One dated digest file per job inside its project; a summary line per job in the log
- Stopping the run on exhausted credit; skipping a job whose project is missing or denied

## OUT OF SCOPE
- Judging the digests (an Anthropic session does that in the morning)
- Installing the timer on a host (machine-local, documented in the design)
- Running jobs in parallel

## ADDED Requirements

### Requirement: The night queue runs every configured job once, one at a time
`set-glm-night` SHALL read `glm_night.jobs` (a list of objects with `name`, `project` and
`prompt`) from machine-local config, resolve each `project` through the project registry, and run
`set-glm-read` for it in that project's root, one job after another. Each job's stdout SHALL be
written to `<project root>/.set/glm-night/<YYYY-MM-DD>/<name>.md`. The command SHALL print one
summary line per job (name, outcome, seconds) and exit 0 when no job failed.

#### Scenario: Two jobs run in order
- **WHEN** two jobs are configured for two registered projects
- **THEN** each project gets its dated digest file and the summary has two `ok` lines in config order

#### Scenario: Nothing configured
- **WHEN** `glm_night.jobs` is unset or empty
- **THEN** the command prints that there is nothing to run and exits 0 without calling GLM

### Requirement: Exhausted credit ends the night run
When a job ends with the out-of-credit exit code of `set-glm-read`, `set-glm-night` SHALL stop,
mark every remaining job `skipped (no credit)` in the summary, and exit 4.

#### Scenario: The second of three jobs runs out of credit
- **WHEN** job 2 exits 4
- **THEN** job 3 does not run, the summary marks it skipped, and the exit code is 4

### Requirement: A job that cannot run is skipped, not fatal
A job whose project is not registered, has no root on this machine, or is refused by the GLM
reader's deny list SHALL be marked with that reason in the summary, and the run SHALL continue
with the next job; the final exit code SHALL be 1 when any job failed or was skipped for a reason
other than credit.

#### Scenario: An unknown project
- **WHEN** a job names a project the registry does not hold
- **THEN** the summary line says `skipped (unknown project)`, the next job runs, and the exit code is 1
