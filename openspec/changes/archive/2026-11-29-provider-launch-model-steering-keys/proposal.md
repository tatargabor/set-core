## Why

B-272. A machine-wide `CLAUDE_CODE_SUBAGENT_MODEL=claude-sonnet-5-5` (user settings, set
2026-11-28) outranks the provider's alias map on every non-Anthropic launch: a GLM session's
subagent request carries the Anthropic id but goes to the GLM endpoint, so transcripts and usage
record `claude-sonnet-5-5` for work GLM answered — a false value that corrupts every
by-model measurement and would count a GLM verdict as a Sonnet one, the exact case the routing
rule forbids. Measured: `set-glm -p` with one subagent call shows `modelUsage` keys
`["claude-sonnet-5-5","glm-5.3-flash"]`.

## What Changes

- The resolver neutralizes a model-steering environment key (`CLAUDE_CODE_SUBAGENT_MODEL`) on every
  launch on a provider that does not own the model — concretely: on any non-`anthropic` resolved
  provider, unless that provider declares the key itself. Measured (B-272), neutralize means BOTH
  layers the runtime reads: the key is unset from the child's environment, AND the launch carries a
  `--settings` JSON setting it to the provider's own default model — the user settings file's `env`
  block is applied after the process environment, so an unset alone is refilled and a present
  process value is overwritten; only `--settings` wins.
- On the `anthropic` provider the key passes through untouched (it names a model that provider
  owns), and a provider that declares the key in its own `env` keeps it (a deliberate declaration).
  A caller that passes its own `--settings` keeps it whole.

## Capabilities

### New Capabilities
(none)

### Modified Capabilities
- `agent-provider-start`: one added requirement beside "Another provider's launch parameters are
  removed from a launch".

## Impact

- `lib/set_orch/providers/resolver.py` — the unset assembly gains the model-steering keys for
  non-`anthropic` providers.
- `tests/unit/test_providers_resolver.py` — the new removal, the anthropic pass-through, the
  provider-declared exception.
- The bug register's B-272 closes on the live check: the same `set-glm -p` run shows no Anthropic
  id in `modelUsage`.
