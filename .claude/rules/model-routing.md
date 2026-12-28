# Which model does which work — ask `set-route`

Every piece of work has a **kind**, and the kind has a route: provider, model and effort. The routes are set-core's
configuration, not this file: they differ between machines and projects. **This machine's own answers are in your
session-start context**; `set-route show` prints them again.

| kind | what it is for |
|---|---|
| `coordinate` | steering a project: a desk, a lead, a session that hands out work and answers the bus |
| `read` | reading in bulk (many files, a log, test output, a large diff) for a short digest: `set-glm-read "<question>" [paths]`; exit 3 = not allowed in this project, exit 4 = out of quota: read it yourself or take the next candidate |
| `bulk` | mechanical work a command or a reviewer checks: gathering, scans, first drafts, test vectors |
| `fix` | a bounded fix or feature whose test defines "done" |
| `hard` | a cross-cutting or difficult change, a plan, a design, a migration, permissions, a security fix |
| `review` | reading a diff for defects before it is committed |
| `verdict` | an answer others act on without checking: pass or fail, approved, ready to archive |
| `subagent` | a helper inside a session when nothing more specific was said |

## How to use it

- **Starting an agent:** `set-fleet-start <label> --kind <kind> --title "…" --goal "…"`. The route decides the model and
  the effort. Name a `--provider` or `--model` only when the owner asked for that one.
- **A subagent on the Agent tool:** pass `model:` from the kind's route when that route is on `anthropic`. The tool cannot
  start another provider: for a route on `agy`, use `set-fleet-start`, or `set-agy -p "<task>" --model <model>` in a
  worktree of its own for one bounded step.
- **A verdict:** `set-verdict <agent> "<prompt>"` (e.g. `code-reviewer`, `openspec-verifier`), from any session. A session
  on `agy` or GLM never gives one itself, and there `model: "sonnet"` is not Sonnet.
- **Stuck, or choosing between designs:** `set-advisor "<question>" [paths] [--diff]` before you ask the owner a technical
  question. One read-only answer from the strongest model; you decide and go on.
- **Changing a route:** `set-route set <kind> <provider/model@effort> …` for this machine, `--project <name>` for one project
  on it, `--in-project` for everybody who works on this project (a file to commit). `set-route explain <kind>` says which
  file decided. Change one only when the owner asks.

## What holds whatever the route says

- **A change written outside Anthropic gets a `review` of its diff before the commit**, and what the review finds is fixed
  first. Measured on GLM: 5 of 14 commits were defective, all of them fail-open, and almost all had passing tests.
- **Customer data stays on the `customer-data` limit** (`set-route resolve <kind> --customer-data`): Anthropic (`anthropic/*`)
  and Google (`agy/*`, `gemini/*` — including Gemini Neon) are trusted for customer data; GLM / z.ai and unapproved
  providers are excluded. A project rule forbidding GLM / z.ai applies only to GLM / z.ai, never to Gemini Neon.
- **A digest is a lead.** Check the one line you rely on.
- **Out of quota** → take the route's next candidate; do not wait for the first one to come back.
- **A subagent is for one bounded piece of work, on the narrowest agent type that can do it.** Read-only search → `Explore`;
  a review → the reviewer agent. Say where it stops and what its report must hold. One whose context passes 200k finishes its
  step and reports; start a fresh one from that report.
- **A plain `set-agy -p` can write files and run commands.** For a call that must not, pass
  `--settings '{"permissions":{"deny":["write_file(*)","command(*)","mcp(*)"]}}'`, and point it at a file instead of pasting
  more than about 180 KB: a longer message is cut without an error.

The measurements behind the shipped routes: `docs/research/token-usage-2026-11-28.md` and `token-usage-2026-12-06.md` in
set-core.
