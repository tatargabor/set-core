# set-core Capability Guide

This project is **set-core** — an orchestration framework for Claude Code that manages parallel agent development via git worktrees, OpenSpec-driven planning, and automated quality gates.

## What do you want to do?

| Goal | Command | When |
|------|---------|------|
| Think through a problem | `/opsx:explore` | Before starting work, during design |
| Start a structured change | `/opsx:new <name>` | New feature, fix, or refactor |
| Quick change (all artifacts) | `/opsx:ff <name>` | When you know what to build |
| Continue a change | `/opsx:continue` | Next artifact in sequence |
| Implement tasks | `/opsx:apply` | Code the change |
| Verify implementation | `/opsx:verify` | Before archiving |
| Archive completed change | `/opsx:archive` | Finalize and close |
| Sync specs to main | `/opsx:sync` | Update main specs without archiving |
| Check the machine and every project | `set-doctor` | After an install, a pull, or when something looks off |
| Watch the fleet all day | `set-watchdog` (`status`, timer every 5 min; 🩺 badge in the fleet header) | Probes for quiet failures, GLM triage, hands real ones to the owning project |
| Restart the agent owner without losing the fleet | `set-fleet-owner-restart` (`--dry-run` first, `--status` after) | A fix must reach fleet-started agents; it restores exactly the held sessions once and wakes each at its prompt |
| Deploy set-core into a project | `set-project init` (`--dry-run` first) | New project, or after set-core changed |
| Write the project role rules | `set-project roles` (`--check`, `--dry-run`) | After editing the machine-local role file |
| Hide a project nobody develops | `set-project archive <name>` | The doctor skips it; its role rule says "do not develop" |
| Search a project's knowledge | `set-kb search` / MCP `kb_search` | Before answering from memory |
| Run a heavy command (tests, coverage, build) where there is room | `set-run-heavy -- <command>` (`--status`; hosts and opt-in: `heavy_runs.*` in `set-config`) | Bounded local slot; offloads to a registered host when this machine is saturated, or first whenever `heavy_runs.prefer remote` is set (an opted-in project). A docker host runs the project's own image (`.set-run-image/Dockerfile`, FROM set-core's base); a host's `before`/`after` hooks make room and give it back, a refusing host passes the run to the next |
| Read many files, logs or test output without filling your context | `set-glm-read "<question>" [paths]` (exit 3: GLM not allowed here, exit 4: no credit → Sonnet); `set-glm-night` runs the `glm_night.jobs` list | Before bulk reading in an Anthropic session; GLM reads, never writes or judges |
| Read every new commit on GLM and collect findings | `set-glm-review` (`--triage`, `--since`, `--dry-run`); opt in with `glm_review.projects`; state in the project's `.set/glm-review/` (gitignore it) | A finder, never a judge: a finding needs a quote that is in the diff, a clean read is only a `read` marker, triage runs on Anthropic via `set-verdict`. `glm_read.deny` (default `aiplus-*`) still applies |
| Check what a push would publish | `set-leakscan` (`--staged`, `--tree`) | Before every push; the hooks run it too |
| Tell every session which of this machine's tools to use | `~/.config/set-core/capabilities.yaml` → `set-project roles`; `set-recall candidates` / `accept` / `audit` | An agent handed you a step a tool already does; review what your corrections queued |
| Answer relayed questions on your behalf | `set-auto-answer` (fleet header 🤖 panel; `auto_answer.*` in `set-config`) | It forks the asking session, checks its sources, proposes, writes after a window; never an outward step or a permission |
| Teach an answer for next time | fleet header ⌛ → a waiting row → `teach` (`details` to read it first) | Answers the question now and appends a rule to the project's committed `.claude/rules/auto-answer-taught.md`; agents and the decider follow it — never a permission prompt |
| Stop a repeated permission prompt | fleet header ⌛ → a permission row → edit the rule in the input (filled with Claude Code's own suggestion) → `Allow + remember` | The call is allowed and Claude Code is asked to store the rule in that project's `.claude/settings.local.json`. Only from the dashboard: never from Discord, the decider or the verdict pass. A rule must name the prompt's tool and say what it allows; plain Allow and Deny are unchanged |
| Keep a project's questions from auto-answer | commit `.claude/auto-answer-never.txt` (one regex per line) or put `[no-auto]` in the question | Outranks a taught rule: the decider never runs, the person is asked |
| Pull in questions already open | turning the relay or auto-answer on does it; `set-relay-backfill` (`--decide`) by hand | A question asked while the relay was off is parked by the hook; the switch-on relays it and types the answer into its fleet terminal |
| Answer relayed questions from Discord | `set-relay-discord setup --token-stdin --channel <id> --allow <user id>`; `test`, `status` | A board: one card per open question with numbered reactions and a pinned header; tap a number or reply; ended cards leave after 2 min (`relay_discord.mode log` keeps them). A forum channel gives one post per question, deleted when the question ends (`relay_discord.forum_ended archive` renames and locks it instead). Only allowed users count. Per machine, no other repo needed |
| See what was finished, in one Discord channel | `set-progress setup --channel <id>` (`preview --days N` first, `status`, `setup --remove`); `set-progress announce "<text>" --kind deploy` | One message per archived OpenSpec change and per new tag on a registered project's default branch, posted by the relay's bot every 5 min; a deploy or other milestone git cannot show goes through `announce`. First sight of a project is silent, a burst is one roll-up; `progress_feed.skip` / `progress_feed.kinds` in `set-config` filter |
| See work that was started and never finished | `set-threads scan` / `list` / `status` (`drop <id> --reason`, `later <id> --until`, `setup` for the hourly timer); the thread count in the fleet header; `threads.*` in `set-config` | A script reads six sources per project: stale OpenSpec changes, handoffs nobody took up, ended agents nobody continued, closes with open work, failed requests, cut-off sessions. No model. A thread closes only on an observation or your `drop`; the ledger is under `~/.local/state/set-core/threads/`, never in a project |
| Have a model read finished sessions for work they left open | `set-threads find` (`--dry-run` first: it prints the plan and calls nothing; `--project`, `--max-calls`); `set-threads setup --find` for the nightly timer; `set-threads list --candidates`; `threads.find.*` in `set-config` | A script reduces each settled session to a digest, newest sessions first; Sonnet reads it while the instruction pass is on (the default, next row); with `threads.find.asks off` or `threads.find.asks_reader project` GLM-5.3 reads it, and Sonnet where `glm_read.deny` matches the project by any of its names. A candidate is stored only with an exact quote from the digest; it is not on the header and not in the default list until judged. Every hourly scan then checks by script whether a candidate was finished since (archived change, ticked task, closed register entry). The GLM reader runs at `threads.find.glm_effort low` (measured: the night ends; `default` passes none); the run summary prints each reader's wall time. No model is called without `setup --find` or a hand-run `find` |
| See which of your own instructions were left open | `set-threads list --asks` (`--project`, `--json`); `threads.find.asks` (`on`), `threads.find.asks_reader` (`sonnet`, or `project`) in `set-config` | The night reader answers every separate instruction of yours in a session, typed or dictated: finished only with a commit subject or later agent text as proof, otherwise an open candidate. Who said a quote is read by script. A lead until judged, not a verdict |
| See what you asked about one project, wherever you said it | `set-threads list --about <project>` (`<project>:<capability>`, `--json`); your spoken names for projects in `set-config set threads.links.aliases '{"<alias>": "<registry name>"}'`; `threads.links off` disables | A script names the project an instruction mentions (exact registry name or alias, four characters or more) and searches its words in that project's own knowledge index: up to three places, shown as `likely about`. No model. A link is a lead whose quality is not measured yet |
| Measure how many of your instructions the night reader finds, and whether the links are right | `set-threads eval` (`--links`, `--read`, `--json`); the hand-labelled sample is `eval/sample.json` under the threads state directory | Compares the reader's output with instructions you listed by hand for a few sessions: labelled, found, missed, apart for typed and dictated. `--links` checks the place against the one you named; with twenty dictated labels it says whether the knowledge search needs a semantic lane. No model is called without `--read`. Prints label ids and counts only |
| See a remote host's token usage in the fleet chart | `set-config set usage_history.hosts '["<host>"]'` (the name of a `heavy_runs.hosts` entry, or `{"name": …, "ssh": …}`); pick the source in the chart's detail | The dashboard runs the same collector on the host over ssh every 5 min and takes counts only. Only the sessions of the account it signs in with; a host that was not read is marked, never drawn as quiet |
| Make a changed rule reach running sessions | `set-hook-rule-refresh` (wired, run with the read-run nudge through `set-hook-post-tool` on PostToolUse; `rule_refresh off` in `set-config` disables) | Edits to CLAUDE.md or an always-loaded rule arrive as context in running sessions, once; no restart |
| Remind a deep session to batch single read-only lookups | `set-hook-read-run` (wired, through `set-hook-post-tool` on PostToolUse; `read_run off` in `set-config` disables; ledger in `~/.local/state/set-core/read-run/`) | After 3 single read-only calls in a row at 150k+ context it suggests batching, a subagent or `set-glm-read`; once, then a cooldown |
| Tell a subagent that grew too large to hand back | `set-hook-read-run` (wired, through `set-hook-post-tool`; `read_run.agent_bound_tokens` in `set-config`, default 200000, `0` or `off` disables) | A subagent whose own context is at or above the bound is told to finish its step and return a report; again 25 tool calls later. Never the main session |
| Bound the desks the fleet starts by itself | `set-config set fleet_desk_autostart bounded` (the default), `off`, or `on`; `fleet_desk_autostart_max_per_hour` (default 3); `fleet_desk_autostart_exempt` (list of registry names the cap does not apply to, empty by default; `off` still stops them); read every round, no restart | `bounded`: only a request made now through `set-fleet-ask` starts a desk, the takeover watch starts and replaces none, at most 3 desk starts an hour on the machine (`autostart-cap` past it: queue with `--batch` or tell the owner). `off`: nothing starts. `on`: unbounded, as before 2026-12-07. A live desk gets the request in every mode; sessions you start from the dashboard are unaffected |
| Talk to another session | `sac` (set-agent-comm) | Cross-project coordination — the git-based `/set:msg` path is retired |
| Architecture before an offer | `/set:blueprint` | Research the open questions, then the plan |

**Retired** (fleet-era-consolidation, 2026-11-23): the orchestration slash commands
(`/set:sentinel`, `/set:decompose`, `/set:plan-review`, `/set:start`, `/set:write-spec`,
`/set:new`, `/set:work`, `/set:list`, `/set:merge`, `/set:close`, `/set:loop`, `/set:push`,
`/set:status`, `/set:audit`, `/set:forensics`, `/set:harvest`, `/set:help`) and the git-bus
ones (`/set:msg`, `/set:inbox`, `/set:broadcast`) are no longer deployed. The engine behind
them is dormant and is being removed in stages — see `openspec/changes/fleet-era-consolidation`.

## Key Architectural Rules

- **Layer 1 (lib/set_orch/)** is abstract — NEVER put project-specific logic here
- **Layer 2 (modules/)** implements project-type specifics (web patterns, framework detection)
- **All orchestration merges go through integration gates** — never `git merge` manually (while the engine exists)
- **Profile system is the extension point** — new behaviors go through ProjectType ABC
- **Consumer projects get set-core via `set-project init`** — templates/core/rules/ for universal rules, modules/*/templates/ for project-type rules

## Where things are, and what the CLI can do

Derivable, so not copied here: `ls lib/ modules/ bin/ .claude/` shows the layout,
`set-<tool> --help` documents every CLI tool, and the MCP tools are listed in the session's
own tool list. `/set:help` is the guided version. What is NOT derivable — the layering rules
— is in [modular-architecture](modular-architecture.md).
