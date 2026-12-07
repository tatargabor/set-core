# Which model for an agent — measured, not assumed

Measured 2026-11-28 in set-core: four models on five real fixes and four real read-only
subagent tasks, judged blind (set-core `docs/research/token-usage-2026-11-28.md`, section
"Four models on real set-core work"). When you spawn a subagent or start a headless run,
choose the model for the WORK, not by habit:

| work | model |
|---|---|
| read-only search, codebase survey, spec verify, code review | `sonnet` — pass `model: "sonnet"` on the Agent call. It ranked first here, ahead of Opus, with the fewest false claims |
| anything that returns a verdict (PASS/FAIL, approve, ready to archive) | `sonnet` or `fable`, **never GLM** — GLM returned PASS on a change that could not be archived |
| a bounded fix or feature whose test defines "done" | **GLM-5.3 is the workhorse**: `set-glm -p --model glm-5.3 "<task>"` (owner, 2026-12-06: „glmet is jó lenne kihasználni 5.3 és 5.3 flash azért nem hasztalan jó lenne igáslónak, szerintem kodolni is tud csak javítgatni kell max”). One condition, not optional: **every GLM-written change gets a `sonnet` review of the diff before it is committed** (`set-verdict code-reviewer "<the diff>"`), and what the review finds is fixed first. On 2026-11-29, 5 of 14 GLM-written commits were defective, all 5 fail-open, while almost every one had tests that failed without it — a green test does not clear GLM code (same doc, "The first night on GLM desks, reviewed"). GLM out of credit, or a project that forbids GLM → `sonnet`, same review |
| bulk mechanical steps whose output a command or Claude checks — gathering, condensing, scans, first drafts, test vectors | GLM-5.3 (`set-glm -p --model glm-5.3`) |
| **reading in bulk** — many files, a log, test output, a large diff, a bus history — inside an Anthropic session | `set-glm-read "<question>" [paths]`: GLM reads, only a short digest with `path:line` references enters your context. Exit 3 = GLM not allowed in this project, exit 4 = GLM out of credit → read it yourself or use a `sonnet` subagent. A digest is a lead: check the one line you rely on |
| steering — a desk, a coordinating session, a bus answer | `sonnet` at `medium` effort — the machine default for a new session and for a fleet start since 2026-12-06 (owner: „sonnet vezérlésre”; „betettem sonnet 5.5 medium defaultba”). Call a `fable` subagent for the hard code, and every commit gets a `sonnet` review |
| a hard or cross-cutting fix, design | `fable`, chosen explicitly for that piece of work — never the default. Measured 2026-12-06 on the account's usage page: Fable draws on the same weekly limit (capped at half of it), and 18 M price-weighted Fable tokens in 35 minutes moved its bar by 9 %, while the 327 M Opus and Sonnet tokens of the 21 hours before moved the weekly bar by at most 39 % (`docs/research/token-usage-2026-12-06.md` in set-core) |

- **No Opus, anywhere** (owner, 2026-12-06: „fontos hogy opus high ne hasznaáljunk mert azt nem
  tudom resetelnim azért van fable”): no session, subagent, headless run or agent definition names
  `opus`. An agent definition with `model: opus` starts on Opus whatever the machine default is —
  on 2026-12-06 a grep found 25 of them in 13 trees after every session had already been moved
  off Opus. Where the work needs more than `sonnet`, the explicit choice is `fable` — decided per
  piece of work by the level of ability it needs („a mi milyne modellre megy a tudásszinet alapján
  kell eldönteni”), with the reason written next to the choice, never as a blanket. Check a tree
  with `grep -rlE '^model: *(opus|claude-opus)' .claude/agents .claude/skills .claude/commands`.
- **Why reading goes to GLM** (measured 2026-12-05/06, 24 h, every session on the owner's
  machine): 75–78 % of the Opus cost was re-reading context, at 215–245k tokens per call, while
  GLM carried 0.1 % of the volume. What a session reads stays in its context for every later
  call; a digest does not. Bulk jobs that can wait run at night: `set-glm-night`.
- **GLM codes again, always reviewed** (owner, 2026-12-06, reversing the 2026-11-29 decision —
  he rates GLM-5.3 at about Opus 5 level: „olyan opus 5 szinten volt /van”). It still returns no
  verdict. Use GLM-5.3; GLM-5.3-flash measured no better at 2.6× the tokens and 3.8× the wall time.
- **In a session that runs on GLM, `model: "sonnet"` is GLM too** — the provider maps every
  alias. A verdict needed there comes from an Anthropic session, not from a subagent:
  `set-verdict <agent> "<prompt>"` (e.g. `openspec-verifier`, `code-reviewer`) runs it
  headless on `sonnet`, with the GLM endpoint, token and alias keys removed.
- **GLM out of credit** (`[1113]`, `[1302]`) → use `sonnet`; do not wait for it to come back.
- **A project whose own rules forbid GLM on its customer data** — those rules win, always.
- **A subagent is for one bounded piece of work, and the narrowest agent type that can do it.**
  Measured 2026-12-07 over 24 hours: a `general-purpose` subagent's first request carried 83-88k tokens,
  an `Explore` 18k, a `code-reviewer` 39k; the 36 runs that grew past 200k were 63 % of the day's
  subagent spend, and the costliest made 105-172 requests. Read-only search → `Explore`; a review → the
  reviewer agent. Say in a worker's brief where it stops and what its report must hold. A subagent whose
  context passes 200k is told by the read-run hook to finish its step and report: start a fresh one from
  that report, do not send the old one on.
- Without `model`, a subagent takes its definition's model or inherits yours; an agent
  definition with its own `model:` already decides, so leave it.
