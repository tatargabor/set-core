# Tasks — agy-harness

## 1. Provider config & resolver

- [x] 1.1 Add `harness` field (`"claude"` default, `"agy"`) to `lib/set_orch/providers/config.py` with validation and refusal of `model_aliases` on `agy`.
- [x] 1.2 Carry `harness`, `binary`, `default_argv`, and `resume_argv` on `LaunchPlan` in `lib/set_orch/providers/resolver.py`; suppress Claude-only `--settings` model-steering injection on non-`claude` harnesses; include `harness` in `catalogue()` and `bin/set-providers show`.

## 2. Standalone launcher

- [x] 2.1 Implement `bin/set-agy` (`--check`, `--print-env`, `--model`, passthrough to `agy`) and add `set-agy` / `set-hook-agy-session` to `install.sh`.

## 3. Fleet launch, discovery, state, and hooks

- [x] 3.1 Update `lib/set_orch/fleet/ownerd.py` (`FEATURES` + `"harness-selection"`, harness-aware `_do_start` / `_do_recover`, skip Claude-only `lean_start`/`--settings` on `agy`, pass `-i <opening>` for `agy` mandates) and `lib/set_orch/api/fleet.py` (503 guard for older owner + `harness` in `/api/fleet/providers`).
- [x] 3.2 Update `lib/set_orch/fleet/discovery.py` and `lib/set_orch/fleet/purpose.py` to discover interactive `agy` sessions, exclude `agy` subcommands, load `agy` session records, prefer compact `transcript.jsonl`, index `agy` logs for roster/restore resumability, and track `--conversation` resume targets.
- [x] 3.3 Implement `bin/set-hook-agy-session` for `~/.gemini/config/hooks.json` (`SessionStart`, `PreInvocation`, `PostToolUse`, `Stop`) with atomic session-record writes, `/proc/<pid>/cwd` fallback, `SessionStart` mandate injection, `PreInvocation` continuation supersede, and detached `Stop` relay carrier launch.
- [x] 3.4 Extend `lib/set_orch/fleet/state.py` to parse `agy` `transcript.jsonl` entries (`USER_INPUT`, `PLANNER_RESPONSE`, `GENERIC`, `ask_question`) and close historical backgrounded `GENERIC RUNNING` entries on task completion / finished assistant reply / new human turn.
- [x] 3.5 Extend `lib/set_orch/fleet/conversation.py` to render `agy` `transcript.jsonl` turns in the Fleet UI log panel.
- [x] 3.6 Wire `agy` across Question Relay, Continuation, Auto-Answer, and Relay Backfill (`question_relay.py`, `continuation.py`, `auto_answer.py`, `relay_backfill.py` `KIND_AGY_STOP` detached carrier + read-only `agy -p` auto-answer decider).
- [x] 3.7 Wire shared `.claude` + `set` + `aiplus` ecosystem into `agy`: `bin/set-mcp-server` (dynamic `CLAUDE_PROJECT_DIR=$PWD`), `~/.gemini/config/mcp_config.json` (`set-core`/`kb_search`, `agent-comm`, `devauth`), `~/.gemini/config/AGENTS.md` -> `~/.claude/CLAUDE.md`, `~/.gemini/config/skills.json` (global + `aiplus-devkit` + workspace `.claude/skills`), and `lib/set_orch/fleet/agy_ecosystem.py` (project `CLAUDE.md`, `.claude/rules/`, `.claude/agents/`, and `sac` bus hooks on `SessionStart`/`PostToolUse`/`Stop`).
- [x] 3.8 Wire auto-handoff + auto-clear + auto-reload for `agy`: `bin/set-agy-statusline` PID-record sync on `/clear` (`clearedFrom`), `bin/set-hook-agy-session` + `agy_ecosystem.py` (`PostToolUse` handoff arming, `PreInvocation` arm-warning delivery, `SessionStart` reload after automatic or manual `/clear`), and `set-claude-handoff` template support (`watch-auto-clear.sh`, `clear-gate.mjs`, `presence.mjs`, `turn-state.mjs`, `handoff-arm.mjs`, `handoff-reinject-clear.mjs`, `handoff-cost.mjs`).

## 4. Tests, docs & live machine wiring

- [x] 4.1 Add unit tests covering provider config/resolver, `bin/set-agy`, `ownerd` harness launch/recovery, `api/fleet` 503 guard, `discovery`, `state`, `conversation`, `roster` resumability, `continuation`, `auto_answer`, `relay_backfill`, and `set-hook-agy-session` (20/20 in `test_agy_harness.py`, 606/606 existing relay/roster/restore/auto-answer/state tests green).
- [x] 4.2 Document the `agy` provider, `set-agy`, and hook wiring in `docs/reference/configuration.md` and `docs/reference/capabilities.md`.
- [x] 4.3 Wire `~/.config/set-core/providers.json` (`agy` entry with 20 measured models, backup at `providers.json.pre-agy`), `~/.gemini/config/hooks.json`, and `~/.local/bin/{set-agy,set-hook-agy-session,set-gemini,set-glm-review}` symlinks; verified `set-agy --check`, live fleet launch/stop, live `agy` conversation viewer, and live `agy` roster resumability.
