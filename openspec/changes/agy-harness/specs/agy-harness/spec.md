# agy-harness Specification

## Purpose

Support Google Antigravity CLI (`agy`) as a first-class agent harness alongside `claude`
across provider configuration, resolution, standalone launch, fleet owner start/recovery,
process discovery, transcript state reading, and session hooks.

## ADDED Requirements

### Requirement: A provider declaration may select the `agy` harness

A provider entry in `providers.json` MAY declare `"harness": "claude"` or `"harness": "agy"`.
When `"harness"` is omitted, it SHALL default to `"claude"`. Any other value SHALL fail
configuration loading with a `ConfigError` naming the provider, the invalid value, and the
known harnesses.

A provider declaring `"harness": "agy"` MUST NOT declare `model_aliases`; doing so SHALL
fail at load time rather than emitting Claude-only environment variables that `agy` ignores.

#### Scenario: Omitted harness defaults to `claude`

- **WHEN** a provider declaration does not include `"harness"`
- **THEN** `Provider.harness` is `"claude"` and all existing behaviour is unchanged

#### Scenario: Unknown harness is refused at load time

- **WHEN** a provider declares `"harness": "unknown-cli"`
- **THEN** loading fails with `ConfigError` naming the provider and valid harnesses

#### Scenario: Claude-only `model_aliases` on `agy` is refused at load time

- **WHEN** an `"agy"` provider declares `model_aliases`
- **THEN** loading fails with `ConfigError` explaining that `model_aliases` applies only to the `claude` harness

### Requirement: Resolution carries the harness and omits Claude-only flags for `agy`

`LaunchPlan` SHALL carry `harness` (`"claude"` or `"agy"`), exposing the resolved executable
name (`binary`), default interactive argv (`default_argv`), and resume argv
(`resume_argv(session_id)`).

When `harness` is `"agy"`, the resolver SHALL still remove `FOREIGN_KEYS`,
`MODEL_ALIASES.values()`, other providers' declared `env` keys, and `MODEL_STEERING_KEYS`
from the child environment, and SHALL NOT append Claude-only `--settings` model-steering
arguments.

#### Scenario: Resolving an `agy` provider emits no Claude `--settings` override

- **WHEN** `resolve(provider="agy", model="gemini-4-neon-high")` runs
- **THEN** `plan.harness == "agy"`, `plan.binary == "agy"`, `plan.launch_args()` contains
  `--model gemini-4-neon-high` and no `--settings` flag carrying `CLAUDE_CODE_SUBAGENT_MODEL`

### Requirement: `set-agy` launches and checks the `agy` provider through the one resolver

`bin/set-agy` SHALL resolve the `agy` provider through `set_orch.providers`, honour
caller `--model` flags, support `--print-env` with secrets masked, support `--check`
(verifying binary presence, configuration resolution, and a live `agy -p --output-format json`
probe), and `execvpe` `agy` with the resolved environment and arguments.

#### Scenario: `set-agy --print-env` shows the resolved launch without executing `agy`

- **WHEN** `set-agy --print-env` runs with a valid `agy` provider
- **THEN** it prints the harness, args, env, and description and exits 0 without starting `agy`

#### Scenario: `set-agy --check` reports missing binary cleanly

- **WHEN** `agy` is not found on PATH and `set-agy --check` runs
- **THEN** it exits non-zero naming the missing `agy` binary

### Requirement: Fleet owner starts and resumes `agy` agents and guards older owners

`ownerd.py` SHALL advertise `"harness-selection"` in `FEATURES`. When starting or recovering
an agent whose resolved provider uses `harness == "agy"`, `ownerd` SHALL launch `agy` with
`--dangerously-skip-permissions`, skip Claude-only `lean_start` and Claude-only `--settings`
mandate hooks, pass any mandate opening prompt via `-i <prompt>`, and record the provider
for recovery.

`api/fleet.py` SHALL refuse a start resolving to a non-`"claude"` harness with HTTP 503 if
the running agent owner does not advertise `"harness-selection"`, naming
`set-fleet-owner-restart`.

#### Scenario: Starting an `agy` provider launches `agy` instead of `claude`

- **WHEN** `ownerd` handles `start` for a provider with `harness == "agy"`
- **THEN** the child argv begins with `["agy", "--dangerously-skip-permissions", ...]` and
  carries no Claude-only `lean_start` or `CLAUDE_CODE_SUBAGENT_MODEL` `--settings`

#### Scenario: Recovering an `agy` agent resumes with `agy --resume`

- **WHEN** `ownerd` handles `recover` for a unit recorded on an `agy` provider
- **THEN** the resume argv begins with `["agy", "--dangerously-skip-permissions", "--resume", <session_id>]`

#### Scenario: An older owner without `harness-selection` refuses an `agy` start

- **WHEN** `POST /api/fleet/agents` resolves to `harness == "agy"` and the running owner
  health lacks `"harness-selection"`
- **THEN** the API returns HTTP 503 naming `set-fleet-owner-restart` and does not start `claude`

### Requirement: Fleet discovery, state, and session hooks support `agy` sessions

`discovery.py` SHALL discover live interactive `agy` processes alongside `claude` processes,
set `Agent.harness`, exclude non-interactive `-p`/`--print`/`--prompt` runs and `agy`
non-session subcommands (`models`, `usage`, `acp`, etc.), and bind `agy` session records
from `~/.local/share/set-core/agy-sessions/<pid>.json`.

`bin/set-hook-agy-session` SHALL handle `agy` hook payloads on stdin, write atomic session
records keyed by the ancestor `agy` PID (with status `busy`, `waiting`, or `idle`), inject
fleet mandate context on `SessionStart` when `SET_FLEET_MANDATE` is set, and always exit 0
with valid protojson on stdout.

`state.py` SHALL read `agy` `transcript.jsonl` entries (`USER_INPUT`, `PLANNER_RESPONSE`,
`GENERIC`, `ask_question`) for excerpts, outstanding calls, floor, handover, and resumption.

#### Scenario: Interactive `agy` process is discovered; `agy models` is ignored

- **WHEN** `/proc` holds both `agy --dangerously-skip-permissions` and `agy models`
- **THEN** discovery returns the interactive `agy` session with `harness == "agy"` and
  skips `agy models`

#### Scenario: `set-hook-agy-session` records status and injects mandate on SessionStart

- **WHEN** `set-hook-agy-session` receives a `SessionStart` payload with `SET_FLEET_MANDATE`
- **THEN** it writes `<pid>.json` with `sessionId`, `transcriptPath`, and `status: "idle"`,
  and emits `{"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}` on stdout
