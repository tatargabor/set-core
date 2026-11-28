## Why

The owner approved a routing rule on 2026-11-28 (*„Mehet így"*): a verdict (spec verify, review
PASS/FAIL) is never produced on GLM. The rule is `templates/core/rules/model-routing.md`, commit
`b2a3c419`. The evidence is set-core's four-model benchmark, in `docs/research/token-usage-2026-11-28.md`,
section "Four models on real set-core work". Both GLM models returned PASS / CRITICAL 0 on a change
that could not be archived, where Sonnet and Opus said FAIL.

The set-* desks run on GLM (R11 of `docs/research/claude-practices-review-2026-11-28.md`). On a GLM
desk, no path gives that verdict:
- A subagent with `model: sonnet` runs on GLM, because the provider maps every alias
  (`ANTHROPIC_DEFAULT_SONNET_MODEL`).
- A plain `claude -p` started from the desk's shell inherits the GLM endpoint and token, and runs on GLM too.

The resolver can already build an Anthropic environment. Measured 2026-11-29, it still let one GLM
value through: GLM's own launch parameter, `CLAUDE_CODE_MAX_CONTEXT_TOKENS`. Only credentials and
alias keys were removed.

## What Changes

- `set-verdict <agent> "<prompt>"` runs `claude -p --agent <agent>` on the `anthropic` provider, with
  `sonnet` unless `--model` is given. It builds the environment through the same `resolve()` as
  `set-glm` and the agent owner, and prints which provider and model it runs on.
- `resolve()` also unsets every key that another provider declares in its `env`, when the resolved
  provider does not declare that key itself.

## Capabilities

### Modified Capabilities
- `agent-provider-start`: two added requirements.

## Impact

- `bin/set-verdict` (new), `install.sh`, `lib/set_orch/providers/resolver.py` (Layer 1, domain-free).
- `tests/unit/test_set_verdict.py`, `tests/unit/test_providers_resolver.py`.
- The routing rule names the command.
