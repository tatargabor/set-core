# Design — agy-harness

## Context

`set-core` resolves providers through one machine-level file (`~/.config/set-core/providers.json`)
and one resolver (`set_orch.providers.resolver`), then launches every interactive agent through
`set-agent-owner` (`ownerd.py`) inside a transient systemd scope with a held PTY. Until now,
every provider assumed the `claude` CLI binary and Anthropic-protocol endpoints.

Measured 2026-12-09 on this machine (`agy` v1.5.27 at `~/.local/bin/agy`):

- `agy models` returns 20 live models on the operator's Google AI Ultra subscription,
  including `gemini-4-neon-high`, `gemini-4-neon-xhigh`, `gemini-4-carbon-high`,
  `gemini-4-hydrogen-high`, `gemini-pro-orchestrator-neon`, `claude-opus-5-5-high`, and
  `claude-sonnet-5-5-high`.
- `agy -p "Reply with ONE word: OK" --model gemini-4-neon-low --output-format json` exits 0
  and prints `{"conversation_id": "...", "status": "SUCCESS", "response": "OK\n", ...}`.
- `agy --help` supports `--dangerously-skip-permissions`, `--model`, `--resume` / `-r` /
  `--conversation`, `--continue` / `-c`, `-p` / `--print` / `--prompt`, `-i` /
  `--prompt-interactive`, `--output-format text|json|stream-json`, and `--settings`.
- `~/.local/bin/agy` is a direct ELF executable (not a wrapper script), so Linux
  `/proc/<pid>/comm` and `argv[0]` basename are both `agy`.
- Transcripts are written as JSONL under
  `~/.gemini/antigravity-cli/brain/<conversation-id>/.system_generated/logs/transcript.jsonl`
  with `USER_INPUT`, `PLANNER_RESPONSE`, `GENERIC`, and `SYSTEM_MESSAGE` entries.
- Lifecycle hooks in `~/.gemini/config/hooks.json` receive camelCase JSON on stdin
  (`conversationId`, `transcriptPath`, `cwd`, `hookEventName`, `toolCall`) and return strict
  protojson on stdout.

## Decisions

### 1. Harness as data on `Provider`, defaulting to `"claude"`

`Provider.harness` defaults to `"claude"` when omitted in `providers.json`, keeping every
existing configuration and test valid without migration. Only known harnesses
(`"claude"`, `"agy"`) are accepted; an unknown harness raises `ConfigError` at load time.

Claude-specific `model_aliases` (`ANTHROPIC_DEFAULT_*_MODEL`) are refused on `"agy"`
declarations at load time rather than silently emitted and ignored.

### 2. Suppress Claude-only `--settings` injection on non-`claude` harnesses

For non-`anthropic` Claude providers, the resolver injects
`--settings '{"env": {"CLAUDE_CODE_SUBAGENT_MODEL": ...}}'` (B-272). `agy` does not use
Claude Code settings keys; emitting that flag on an `agy` launch would deliver an invalid
settings object. The resolver still unsets `FOREIGN_KEYS`, `MODEL_ALIASES.values()`,
other providers' env keys, and `MODEL_STEERING_KEYS` so ambient Claude env never leaks into
an `agy` child, while skipping the Claude-only `--settings` flag.

Similarly, `ownerd.py` skips Claude-only `lean_start` (`enabledPlugins`/`deniedMcpServers`)
and Claude-only `mandate_delivery` `--settings` hooks when `harness == "agy"`. For `agy`
mandates, `SET_FLEET_MANDATE` and `SET_FLEET_LABEL` are delivered in the child environment,
any opening line is passed via `["-i", line]`, and `bin/set-hook-agy-session` injects the
rendered mandate text on `SessionStart` via `injectSteps`.

### 3. Fail loud against an older `set-agent-owner`

Restarting `set-agent-owner` kills held agents, so the dashboard and owner can temporarily
run different versions. `ownerd.py` adds `"harness-selection"` to `FEATURES`, and
`api/fleet.py` refuses any start that resolves to a non-`"claude"` harness with HTTP 503 if
the running owner lacks `"harness-selection"` — never silently spawning `claude` with an
`agy` model name.

### 4. Discovery and session binding without modifying `agy` internals

`discovery.py` keeps `AGENT_COMM = "claude"` for backwards compatibility and adds
`AGENT_COMMS = ("claude", "agy")` plus `is_agent_comm()`. Subcommands (`models`, `usage`,
`acp`, `conversations`, `mcp`, `plugin`, `remote-control`, etc.) are rejected in
`_argv_belies_identity()`, and `-p`/`--print`/`--prompt` classify as `"oneshot"`.

Because `agy` does not write `~/.claude/sessions/<pid>.json`, `bin/set-hook-agy-session`
writes the exact same session-record shape atomically to
`~/.local/share/set-core/agy-sessions/<pid>.json` (honouring `XDG_DATA_HOME`), including
`transcriptPath` and `harness: "agy"`. Discovery loads both directories and binds
`session_log` from `transcriptPath` (falling back to
`~/.gemini/antigravity-cli/brain/<session_id>/.system_generated/logs/transcript.jsonl`).

### 5. Dual-format transcript reading in `state.py`

`state.py` reads both Claude JSONL (`message.role`, `tool_use`/`tool_result`,
`AskUserQuestion`) and `agy` JSONL (`USER_INPUT`, `PLANNER_RESPONSE`, `GENERIC`,
`ask_question`) transparently based on entry shape, requiring no extra metadata flag from
callers.

## Risks / Trade-offs

- [Running `set-agent-owner` predates `"harness-selection"` until restarted] → Guarded with
  HTTP 503 naming `set-fleet-owner-restart`; `bin/set-agy` works immediately without touching
  the owner service.
- [New `agy` subcommands added in future CLI releases] → Subcommand exclusion list lives in
  one named constant (`AGY_SUBCOMMANDS`) in `discovery.py`.
- [Session hook PID walk when invoked through a shell] → Walks `/proc/<pid>/stat` parent
  chain up to the nearest `agy` ancestor, with `SET_AGY_HOOK_PID` override for tests and
  best-effort exit 0 on failure so hooks never block an `agy` session.
