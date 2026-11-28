## ADDED Requirements

### Requirement: A verdict can be run on the Anthropic provider from any session
`set-verdict <agent> "<prompt>"` SHALL start `claude -p --agent <agent>` on the `anthropic` provider. Its child environment SHALL be built by the provider resolver, so a calling shell that belongs to a session on another provider SHALL NOT reach the child through an endpoint, a credential, an alias key or a launch parameter. The model SHALL be `sonnet` unless `--model` names another one, and `--model` SHALL appear once on the command line. The command SHALL print which provider and model the run uses. `--model` SHALL be accepted as `--model NAME` and as `--model=NAME`. `--print-env` SHALL show what would be set and unset, with credentials masked.

#### Scenario: Started from a GLM session's shell
- **WHEN** `set-verdict code-reviewer "<prompt>"` runs where `ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_DEFAULT_SONNET_MODEL` and `CLAUDE_CODE_MAX_CONTEXT_TOKENS` carry GLM values
- **THEN** none of those keys SHALL reach the child, and the run SHALL be answered by an Anthropic model

#### Scenario: No prompt
- **WHEN** `set-verdict code-reviewer` runs with no prompt
- **THEN** it SHALL exit non-zero with the usage line and start nothing

### Requirement: Another provider's launch parameters are removed from a launch
The resolver SHALL unset every environment key that another configured provider declares in its `env`, unless the resolved provider declares the same key or emits it as an alias.

#### Scenario: An Anthropic launch where GLM declares a context cap
- **WHEN** a launch resolves to `anthropic` and the `glm` provider declares `CLAUDE_CODE_MAX_CONTEXT_TOKENS`
- **THEN** that key SHALL be in the plan's unset list

#### Scenario: The provider's own key
- **WHEN** a launch resolves to `glm`, which declares `CLAUDE_CODE_MAX_CONTEXT_TOKENS`
- **THEN** that key SHALL be delivered in the plan's env and SHALL NOT be unset
