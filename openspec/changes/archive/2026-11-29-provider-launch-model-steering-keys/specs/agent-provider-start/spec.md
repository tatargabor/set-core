## ADDED Requirements

### Requirement: A model-steering key is neutralized on a launch on a provider that does not own the model
The resolver SHALL neutralize `CLAUDE_CODE_SUBAGENT_MODEL` on every launch whose resolved provider
is not `anthropic`, unless that provider declares the key in its own `env`. Neutralize means BOTH:
the key is unset from the child's environment, AND the launch carries a `--settings` JSON whose
`env` sets the key to the provider's own default model — measured (B-272): the user settings file's
`env` block is applied after the process environment, so an unset alone is refilled from settings,
and a present process value is overwritten by it; only `--settings` wins. On the `anthropic`
provider the key SHALL pass through untouched. A caller that passes its own `--settings` wins over
the plan's flag. The key's source (user settings, a calling shell) is not distinguishable at launch
time and SHALL NOT be consulted.

#### Scenario: A machine-wide subagent model on a GLM launch
- **WHEN** `CLAUDE_CODE_SUBAGENT_MODEL=claude-sonnet-5-5` is set machine-wide and a launch resolves to `glm`
- **THEN** the child's subagent requests SHALL carry no Anthropic model id: the key is unset from the environment and overridden through `--settings` with the provider's default model

#### Scenario: The same key on an Anthropic launch
- **WHEN** the same machine-wide key is set and a launch resolves to `anthropic`
- **THEN** the key SHALL NOT be unset by this rule, and no override flag SHALL be added

#### Scenario: The provider declares its own subagent model
- **WHEN** a launch resolves to a provider that declares `CLAUDE_CODE_SUBAGENT_MODEL` in its own `env`
- **THEN** the declared value SHALL be delivered and SHALL NOT be unset, and no override flag SHALL be added
