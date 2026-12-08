## Context

`set-glm` already starts Claude Code on the GLM provider with the measured parameters from
`providers.json`, and `set-glm -p` gives one headless call. Nothing routes reading work to it:
in the 24 h measured on 2026-12-05/06, GLM carried 0.1M input-token equivalents against 1.1B on
Anthropic, and 75–78 % of the Opus cost was cache reads at 215–245k tokens of context per call.
The standing rules keep GLM away from code and verdicts (2026-11-29) and away from AI+
customer-data trees (their family rule). Reading and condensing is what is left, and it is the
part that inflates the context.

## Goals / Non-Goals

**Goals:**
- Move bulk reading out of Anthropic contexts into a GLM session that returns a short digest.
- Keep GLM strictly read-only and verdict-free, enforced by the tool list, not by the prompt alone.
- Use the otherwise idle night GLM capacity for bulk jobs on the work host.
- Make the routing visible to every agent through the deployed model-routing rule.

**Non-Goals:**
- GLM writing code, reviewing for a verdict, or touching a customer-data project.
- A new provider mechanism: per-project model choice already exists in `providers.json`.
- Parallel night jobs (one desk at a time for measurement runs — standing feedback).

## Decisions

- **A CLI, not a subagent type.** A Claude Code subagent inherits the session's provider, so an
  Anthropic session cannot spawn a GLM subagent. A Bash call to `set-glm-read` can, and its
  output is the only thing that enters the caller's context. Alternative considered: a custom
  agent definition whose body runs `set-glm -p` — rejected, the wrapper agent itself would run on
  Anthropic and hold the same output.
- **Read-only by tool list.** `--restricted` (no user/project settings, so no hooks; file tools
  confined to the working directory), `--tools Read,Grep,Glob,Bash`, `--permission-mode dontAsk`
  with `--permission-prompts none`, `--allowedTools Read Grep Glob Bash(git log:*) …` and
  `--disallowedTools Edit Write NotebookEdit WebFetch WebSearch`: anything not pre-approved is
  denied, never prompted. Measured 2026-12-06 with the reader prompt bypassed: a Write and a
  `touch` were refused, `git log` ran. The prompt also says "no verdict, write nothing", but the
  tool list is what makes it true.
- **Deny list in machine-local config, default `aiplus-*`.** The AI+ family's rule keeps its
  customer-data trees on Opus; the default deny encodes that until the family opts in. The list
  lives in `set-config` (outside every repository) because it names projects.
- **Project name resolved like the heavy-run runner.** `heavy_runs.project_name` already handles
  worktrees and separate clones (B-321); reusing it means a worktree of a denied project is denied.
- **Exit codes 3 (refused) and 4 (no credit).** The caller — an agent or the night queue — must
  tell "use Sonnet instead" apart from "GLM answered nothing useful". `1113`/`1302` are the codes
  the model-routing rule already names.
- **Night queue output inside the project, under `.set/`.** `.set/` is gitignored in set-* trees,
  so digests never get committed by accident, and the morning session finds them by date.
- **Timer on the work host, not this machine.** The owner moved heavy and development work there
  (2026-12-05); a GLM job is API-bound, but its `claude` process and its file reads belong with the
  other unattended work. The unit runs `set-glm-night` at 01:30 as the owner's user.

## Risks / Trade-offs

- [GLM digest is wrong or misses something] → every claim carries `file:line`, so the caller can
  check the one line it relies on; the rule says a digest is a lead, never a verdict.
- [Agents ignore the new row and keep reading in bulk] → measured, not assumed: the same 24 h token
  scan is re-run the next day and compares GLM volume and average context per call.
- [A denied project read through a path given from elsewhere] → the session's cwd is the caller's
  repository root; paths outside it are not readable through the allowed tools' default scope.
- [Night run eats the GLM quota before the day] → jobs are few and sequential; the run stops at
  the first out-of-credit answer.

## Migration Plan

1. Ship the two commands and the rule; `set-project init` deploys the rule to consumers.
2. Machine-local: `providers.json` per-project `anthropic/sonnet` for the set-* projects (mode 600
   kept), `glm_read.deny` = `["aiplus-*"]`, `glm_night.jobs` with a first set of set-* jobs.
3. Work host: pull set-core, install the user timer, run it once by hand.
4. Rollback: delete the project overrides (machine default Opus returns), disable the timer; the
   commands are inert unless called.

## Open Questions

- Which AI+ projects may opt in for code reading (not logs) — theirs to decide.
