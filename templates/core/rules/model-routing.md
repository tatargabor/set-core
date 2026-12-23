# Which model for an agent — measured, not assumed

Measured 2026-11-28 in set-core: four models on five real fixes and four real read-only
subagent tasks, judged blind (set-core `docs/research/token-usage-2026-11-28.md`, section
"Four models on real set-core work"). When you spawn a subagent or start a headless run,
choose the model for the WORK, not by habit:

| work | model |
|---|---|
| read-only search, codebase survey, spec verify, code review | `sonnet` — pass `model: "sonnet"` on the Agent call. It ranked first here, ahead of Opus, with the fewest false claims |
| anything that returns a verdict (PASS/FAIL, approve, ready to archive) | `sonnet` or `fable`, **never Neon or GLM** — GLM returned PASS on a change that could not be archived; Neon has not been measured on verdicts |
| a bounded fix or feature whose test defines "done" | **Gemini Neon on Antigravity is the workhorse** (owner, 2026-12-22: „GLM helyett legyen alap beállítás az agy/neon”): `set-agy -p "<task>" --model gemini-4-neon-high`. One condition, not optional: **every Neon-written change gets a `sonnet` review of the diff before it is committed** (`set-verdict code-reviewer "<the diff>"`), and what the review finds is fixed first. The condition comes from GLM, the workhorse before it: 5 of 14 GLM-written commits were defective, all 5 fail-open, while almost every one had tests that failed without it. Neon's own defect rate has not been measured. Out of quota, or a project that forbids it → `sonnet`, same review |
| bulk mechanical steps whose output a command or Claude checks — gathering, condensing, scans, first drafts, test vectors | Gemini Neon (`set-agy -p --model gemini-4-neon-high`) |
| **reading in bulk** — many files, a log, test output, a large diff, a bus history — inside an Anthropic session | `set-glm-read "<question>" [paths]` (the name is older than the model: it runs on Neon): it reads, only a short digest with `path:line` references enters your context. It has no shell and no git, so save a diff to a file inside the repository first. Exit 3 = not allowed in this project, exit 4 = out of quota → read it yourself or use a `sonnet` subagent. A digest is a lead: check the one line you rely on |
| steering — a desk, a coordinating session, a bus answer | `sonnet` at `medium` effort — the machine default for a new session and for a fleet start since 2026-12-06 (owner: „sonnet vezérlésre”; „betettem sonnet 5.5 medium defaultba”). Call a `fable` subagent for the hard code, and every commit gets a `sonnet` review |
| a hard or cross-cutting fix, design | `opus` or `fable`, chosen explicitly for that piece of work — never the default. Measured 2026-12-06 on the account's usage page: Fable draws on the same weekly limit (capped at half of it), and 18 M price-weighted Fable tokens in 35 minutes moved its bar by 9 %, while the 327 M Opus and Sonnet tokens of the 21 hours before moved the weekly bar by at most 39 % (`docs/research/token-usage-2026-12-06.md` in set-core) |

- **Opus is allowed again** (owner, 2026-12-22: „engedelyeze ismét az opus fejlesztést”,
  „mindenhol engedélyezd az opust”), lifting the 2026-12-06 ban on it in every project. It is an
  explicit choice for development work that needs more than `sonnet`, never the default: the
  default model and the effort level are unchanged. Name it on the piece of work that needs it,
  with the reason next to the choice, never as a blanket. An agent definition with `model: opus`
  starts on Opus whatever the machine default is.
- **Why reading goes to a cheap model** (measured 2026-12-05/06, 24 h, every session on the
  owner's machine): 75–78 % of the Opus cost was re-reading context, at 215–245k tokens per call.
  What a session reads stays in its context for every later call; a digest does not. Bulk jobs
  that can wait run at night: `set-glm-night`.
- **A plain `set-agy -p` can write and run commands**, also with `--sandbox` (measured 2026-12-22).
  For a call that must not, pass the deny list: `--settings '{"permissions":{"deny":["write_file(*)",
  "command(*)","mcp(*)"]}}'`. And agy cuts a message above about 190 KB without an error: point it at
  a file instead of pasting one that long.
- **GLM is no longer the default anywhere** (owner, 2026-12-22). `set-glm` still works when somebody
  names it, and `set-config set bulk_model.provider glm` puts the background readers back on it.
- **In a session that runs on GLM, `model: "sonnet"` is GLM too** — the provider maps every
  alias. A verdict needed there comes from an Anthropic session, not from a subagent:
  `set-verdict <agent> "<prompt>"` (e.g. `openspec-verifier`, `code-reviewer`) runs it
  headless on `sonnet`, with the GLM endpoint, token and alias keys removed.
- **Out of quota or credit** (agy, or GLM's `[1113]`, `[1302]`) → use `sonnet`; do not wait for it to come back.
- **A project whose own rules forbid an outside model on its customer data** — those rules win, always;
  a rule that names only GLM holds for Neon too.
- **A subagent is for one bounded piece of work, and the narrowest agent type that can do it.**
  Measured 2026-12-07 over 24 hours: a `general-purpose` subagent's first request carried 83-88k tokens,
  an `Explore` 18k, a `code-reviewer` 39k; the 36 runs that grew past 200k were 63 % of the day's
  subagent spend, and the costliest made 105-172 requests. Read-only search → `Explore`; a review → the
  reviewer agent. Say in a worker's brief where it stops and what its report must hold. A subagent whose
  context passes 200k is told by the read-run hook to finish its step and report: start a fresh one from
  that report, do not send the old one on.
- Without `model`, a subagent takes its definition's model. A definition without one gets the
  configured default subagent model (`CLAUDE_CODE_SUBAGENT_MODEL`) when the machine sets it, and
  inherits yours only when it does not. A 48 h check of 2026-12-23, on a machine that sets it to
  `sonnet`: 20 of 20 `general-purpose` runs with no `model` ran on Sonnet, plan writers of Opus sessions
  among them; an explicit `model: "opus"` ran on Opus.
  **A plan, design, migration or security-fix subagent therefore names `model: "opus"`.** An agent
  definition with its own `model:` already decides, so leave it.
