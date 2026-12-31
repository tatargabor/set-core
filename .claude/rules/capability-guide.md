# set-core Capability Guide — the index

This project is **set-core**, the framework. Each line below is a need this repository already
has a tool for: **use the tool before you build one or hand the step to the owner.**

The line gives the command only. Flags, config keys, limits and the measured cautions of every
line are one row each in [`docs/reference/capabilities.md`](../../docs/reference/capabilities.md):
**read that row before the first use** (`grep -n '<command>' docs/reference/capabilities.md`);
`set-<tool> --help` documents the CLI itself. A new capability adds its full row there and one
line here.

## Change workflow (OpenSpec)

`/opsx:explore` think it through · `/opsx:new <name>` start a change · `/opsx:ff <name>` all
artifacts at once · `/opsx:continue` next artifact · `/opsx:apply` implement · `/opsx:verify`
before archiving · `/opsx:archive` close · `/opsx:sync` specs to main without archiving ·
`/set:blueprint` architecture before an offer

## Machine and projects

- is the machine and every project healthy → `set-doctor`
- answer about the whole fleet from an MCP client (a meeting assistant, Claude Desktop) → MCP `fleet_overview` / `fleet_project` / `fleet_waiting`
- watch the fleet for quiet failures → `set-watchdog` (`status`; 🩺 in the fleet header)
- restart the agent owner without losing the fleet → `set-fleet-owner-restart` (`--dry-run` first)
- which model does which work, and change it → `set-route show` / `explain <kind>` / `set <kind> <provider/model@effort>`
- stuck, or two designs to choose from → `set-advisor "<question>" [paths] [--diff]`
- start a new fleet terminal agent → `set-fleet-start <label> --kind <kind> --title "<few words>" --goal "<what>"`
- tell or ask any project from one box → `tell` in the fleet header
- dictate into an agent's terminal, with the microphone of the device you sit at → the mic button in its header
- who does what, and what finished → the fleet column's `work` mode / `GET /api/fleet/work`
- deploy set-core into a project → `set-project init` (`--dry-run` first)
- bring every local repository level with upstream, clone missing allowlisted ones → `set-sync` (`--dry-run` first; skill `repo-sync`)
- write the project role rules → `set-project roles`
- hide a project nobody develops → `set-project archive <name>`
- declare what of a repository's caches and run folders may be cleaned → `set-disk scan` / `set-disk validate` / `set-disk init`
- remove a worktree whose branch is merged → `set-worktree close <path>` (an hourly sweep does it by itself; keep one
  with `git worktree lock`)
- tell every session which of this machine's tools to use → `~/.config/set-core/capabilities.yaml`,
  then `set-project roles`; `set-recall candidates` / `accept` / `audit`
- bound the desks the fleet starts by itself → `set-config set fleet_desk_autostart bounded` is the
  default and stays; `off` starts nothing; `on` is unbounded and is set only on the owner's word
- auto-approve startup folder-trust prompts for worktrees of trusted projects →
  `set-config set fleet.auto_trust_worktrees true` (or `'["<project>"]'`, default `false`;
  trusted local branches only — see `docs/reference/capabilities.md`)
- change how much memory one fleet agent may use before the kernel stops its largest process →
  `set-config set fleet.agent_slice.agent_memory_max <16G>`
- a remote host's token usage in the fleet chart → `set-config set usage_history.hosts '[…]'`
- leave an unused Claude subscription out of the usage strip → `set-config set usage.excluded_accounts '[…]'`

## Reading, searching, running

- search a project's knowledge before answering from memory → `set-kb search` / MCP `kb_search`
- a heavy command (tests, coverage, build) → `set-run-heavy -- <command>` (`--status`)
- read many files, logs or test output without filling your context → `set-glm-read "<question>" [paths]`
  (Gemini Neon reads, never writes or judges; exit 3 or 4: read it yourself or use `sonnet`); jobs that can
  wait: `set-glm-night`
- have Neon read every new commit and collect findings → `set-glm-review` (a finder, never a judge)
- a session or one call on a Gemini model → `set-gemini`; on Antigravity CLI → `set-agy` (its fleet hooks:
  `set-hook-agy-session`)
- what would a push publish → `set-leakscan` (`--staged`, `--tree`)

## Questions, relay, auto-answer

- answer relayed questions on the owner's behalf → `set-auto-answer` (🤖 in the fleet header)
- teach an answer for next time → fleet header ⌛ → a waiting row → `teach`
- stop a repeated permission prompt → fleet header ⌛ → a permission row → `Allow + remember`
  (from the dashboard only)
- keep a project's questions from auto-answer → `.claude/auto-answer-never.txt`, or `[no-auto]` in
  the question
- pull in questions already open → `set-relay-backfill` (`--decide`)
- answer relayed questions from Discord → `set-relay-discord setup --token-stdin --channel <id> --allow <user id>`
  (`test`, `status`); the token goes on stdin, never on the command line
- one Discord channel of what was finished → `set-progress setup --channel <id>`; a milestone git
  cannot show: `set-progress announce`

## Open work (threads)

- work that was started and never finished → `set-threads scan` / `list` / `status`
- a model reads finished sessions for work they left open → `set-threads find` (`--dry-run` first)
- which of the owner's instructions were left open → `set-threads list --asks`
- what the owner asked about one project → `set-threads list --about <project>`
- how many instructions the night reader finds, and whether the links are right → `set-threads eval`

## Hooks already wired — nothing to run, know that they act

The first and last run through `set-hook-post-tool` on PostToolUse.

- `set-hook-rule-refresh`: an edit to CLAUDE.md or an always-loaded rule reaches running sessions
- `set-hook-disk-scan` (PreToolUse): refuses a recursive search of the whole disk
- `set-hook-read-run`: reminds a deep session to batch single read-only lookups, and tells a
  subagent that grew too large to hand back

## Other sessions

- talk to another session → `sac` (set-agent-comm); ask another project → `set-fleet-ask` (the
  project-role rule has the forms)

**Retired** (fleet-era-consolidation, 2026-11-23): the orchestration slash commands (`/set:sentinel`,
`/set:start`, `/set:merge` and the rest) and the git-bus ones (`/set:msg`, `/set:inbox`,
`/set:broadcast`) are no longer deployed; the full list is in the table. The engine behind them is
dormant and is being removed in stages — see `openspec/changes/fleet-era-consolidation`.

## Key Architectural Rules

- **Layer 1 (lib/set_orch/)** is abstract — NEVER put project-specific logic here
- **Layer 2 (modules/)** implements project-type specifics (web patterns, framework detection)
- **All orchestration merges go through integration gates** — never `git merge` manually (while the engine exists)
- **Profile system is the extension point** — new behaviors go through ProjectType ABC
- **Consumer projects get set-core via `set-project init`** — templates/core/rules/ for universal rules, modules/*/templates/ for project-type rules

## Where things are, and what the CLI can do

Derivable, so not copied here: `ls lib/ modules/ bin/ .claude/` shows the layout,
`set-<tool> --help` documents every CLI tool, and the MCP tools are listed in the session's
own tool list. What is NOT derivable — the layering rules — is in
[modular-architecture](modular-architecture.md).
