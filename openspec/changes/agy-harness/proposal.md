# agy-harness

## Why

The framework currently assumes every agent session runs on one CLI binary (`claude`) backed
by an Anthropic-protocol endpoint. Google AI Ultra subscriptions do not expose an Anthropic
Messages API or a standalone OAuth API key for external CLIs (measured 2026-12-09 in
`gemini-model-connector`: `/v1beta/messages` returns 404, CLI OAuth returns 401/403, and
AI Studio API keys draw only on Google Cloud billing / monthly Developer Program credits).
Instead, Google serves the full Ultra quota — Gemini 4 Neon/Carbon/Hydrogen, Orchestrator,
and Claude Opus/Sonnet 5.5 — natively through its first-party Antigravity CLI (`agy`).

Supporting `agy` as a first-class harness lets operators choose `agy` models from the same
`providers.json` catalogue, launch them from both the fleet dashboard and a sibling `set-agy`
launcher, and observe and resume them through the standard fleet lifecycle — with no proxy
hacks or undocumented endpoints.

## What Changes

- **Provider harness declaration (`agent-provider-config`, `agent-provider-resolution`)**:
  optional `"harness": "claude" | "agy"` field on each provider in `providers.json` (defaults
  to `"claude"` for full backwards compatibility). Non-`claude` harnesses omit Claude-only
  `--settings` model-steering overrides and reject Claude-only `model_aliases` at load time.
- **Standalone launcher (`bin/set-agy`)**: sibling of `bin/set-glm` and `bin/set-gemini`,
  resolving the `agy` provider through `set_orch.providers`, supporting `--model`,
  `--print-env`, and `--check` (binary check + live `agy -p --output-format json` probe).
- **Fleet owner & API launch/recovery (`ownerd.py`, `api/fleet.py`)**:
  - `ownerd` advertises `"harness-selection"` in `FEATURES` and launches/resumes using
    `plan.default_argv` / `plan.resume_argv(session_id)`.
  - Claude-only `lean_start` and Claude-only `--settings` mandate hooks are skipped on `agy`;
    mandates pass `SET_FLEET_MANDATE`/`SET_FLEET_LABEL` in env and `-i <opening>` when an
    opening prompt is needed.
  - `api/fleet.py` refuses a non-`claude` start with HTTP 503 if the running owner does not
    advertise `"harness-selection"`, preventing silent fallback to `claude`.
- **Fleet discovery, state, and session hook (`discovery.py`, `purpose.py`, `state.py`,
  `bin/set-hook-agy-session`)**:
  - Discovery recognises both `claude` and `agy` interactive processes while excluding `agy`
    non-interactive `-p`/`--print`/`--prompt` runs and non-session subcommands (`models`,
    `usage`, `acp`, etc.).
  - `bin/set-hook-agy-session` handles `agy` lifecycle hooks (`SessionStart`, `PreInvocation`,
    `PreToolUse`, `PostToolUse`, `Stop`) to write atomic per-PID session records under
    `~/.local/share/set-core/agy-sessions/<pid>.json` and deliver fleet mandates on
    `SessionStart`.
  - `state.py` reads `agy` `transcript.jsonl` entries (`USER_INPUT`, `PLANNER_RESPONSE`,
    `GENERIC`, `ask_question`) alongside Claude JSONL logs.
- **Unit tests and documentation** (`docs/reference/configuration.md`,
  `docs/reference/capabilities.md`, `install.sh`).

## Capabilities

### New Capabilities

- `agy-harness`: first-class Antigravity CLI (`agy`) runtime support across provider config,
  resolution, standalone launcher, fleet owner launch/recovery, process discovery, transcript
  state reading, and lifecycle session hooks.

### Modified Capabilities

- `agent-provider-config`: adds optional `harness` field (`"claude"` default, `"agy"`).
- `agent-provider-resolution`: carries `harness` on `LaunchPlan` and suppresses Claude-only
  `--settings` injection for non-`claude` harnesses.
- `agent-provider-start`: exposes `harness` in the catalogue and guards non-`claude` starts
  against an older agent owner that lacks `"harness-selection"`.

## Impact

- Modified: `lib/set_orch/providers/config.py`, `lib/set_orch/providers/resolver.py`,
  `lib/set_orch/fleet/ownerd.py`, `lib/set_orch/fleet/discovery.py`,
  `lib/set_orch/fleet/purpose.py`, `lib/set_orch/fleet/state.py`,
  `lib/set_orch/api/fleet.py`, `bin/set-providers`, `install.sh`,
  `docs/reference/configuration.md`, `docs/reference/capabilities.md`.
- New: `bin/set-agy`, `bin/set-hook-agy-session`, unit tests covering config/resolver,
  `set-agy`, owner harness launch/recovery, discovery, state, and hook output.
- Machine-side (operator-controlled): `agy` entry in `~/.config/set-core/providers.json`,
  hook registration in `~/.gemini/config/hooks.json`, and restarting `set-agent-owner` via
  `set-fleet-owner-restart` when ready to activate live fleet starts.
