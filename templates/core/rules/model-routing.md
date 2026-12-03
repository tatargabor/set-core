# Which model for an agent — measured, not assumed

Measured 2026-11-28 in set-core: four models on five real fixes and four real read-only
subagent tasks, judged blind (set-core `docs/research/token-usage-2026-11-28.md`, section
"Four models on real set-core work"). When you spawn a subagent or start a headless run,
choose the model for the WORK, not by habit:

| work | model |
|---|---|
| read-only search, codebase survey, spec verify, code review | `sonnet` — pass `model: "sonnet"` on the Agent call. It ranked first here, ahead of Opus, with the fewest false claims |
| anything that returns a verdict (PASS/FAIL, approve, ready to archive) | `sonnet` or `opus`, **never GLM** — GLM returned PASS on a change that could not be archived |
| a bounded fix whose test defines "done" | `sonnet`, then a `sonnet` review of the diff — **not GLM**: on 2026-11-29, 5 of 14 GLM-written commits were defective, all 5 fail-open, while almost every one had tests that failed without it (same doc, "The first night on GLM desks, reviewed") |
| bulk mechanical steps whose output a command or Claude checks — gathering, condensing, scans, first drafts, test vectors | GLM-5.3 (`set-glm -p --model glm-5.3`) |
| a hard or cross-cutting fix, design, the session that coordinates | `opus` |

- **GLM writes no code** (owner's decision, 2026-11-29). GLM-5.3-flash is not for investigation
  either: no better than GLM-5.3, at 2.6× the tokens and 3.8× the wall time.
- **In a session that runs on GLM, `model: "sonnet"` is GLM too** — the provider maps every
  alias. A verdict needed there comes from an Anthropic session, not from a subagent:
  `set-verdict <agent> "<prompt>"` (e.g. `openspec-verifier`, `code-reviewer`) runs it
  headless on `sonnet`, with the GLM endpoint, token and alias keys removed.
- **GLM out of credit** (`[1113]`, `[1302]`) → use `sonnet`; do not wait for it to come back.
- **A project whose own rules forbid GLM on its customer data** — those rules win, always.
- Without `model`, a subagent takes its definition's model or inherits yours; an agent
  definition with its own `model:` already decides, so leave it.
