## 1. Resolver (Layer 1)

- [x] 1.1 `resolver.py`: on a non-`anthropic` resolved provider, neutralize `CLAUDE_CODE_SUBAGENT_MODEL` unless the provider declares it in its own `env` — unset from the environment AND overridden through `--settings` with the provider's default model (measured: unset alone is refilled by the user settings env block) [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model]

## 2. Tests

- [x] 2.1 Unit: a non-`anthropic` plan unsets the key and carries the `--settings` override; an `anthropic` plan does neither; a provider that declares it keeps it in `env` with no override [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model]
- [x] 2.2 Live (B-272's fixed-when): `set-glm -p` with one subagent call shows `modelUsage: ['glm-5.3-flash']` — no Anthropic id [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model]
- [x] 2.3 The existing resolver suite and `test_set_verdict.py` stay green [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN `CLAUDE_CODE_SUBAGENT_MODEL=claude-sonnet-5-5` is set machine-wide and a launch resolves to `glm` THEN that key SHALL be in the plan's unset list, and the child's subagent requests SHALL carry no Anthropic model id [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model, scenario: a-machine-wide-subagent-model-on-a-glm-launch] — `test_a_model_steering_key_is_neutralized_on_a_launch_on_another_provider` + live `set-glm -p` `modelUsage: ['glm-5.3-flash']` (task 2.2)
- [x] AC-2: WHEN the same machine-wide key is set and a launch resolves to `anthropic` THEN the key SHALL NOT be unset by this rule [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model, scenario: the-same-key-on-an-anthropic-launch] — `test_a_model_steering_key_passes_through_on_the_anthropic_provider`
- [x] AC-3: WHEN a launch resolves to a provider that declares `CLAUDE_CODE_SUBAGENT_MODEL` in its own `env` THEN the declared value SHALL be delivered and SHALL NOT be unset [REQ: a-model-steering-key-is-removed-from-a-launch-on-a-provider-that-does-not-own-the-model, scenario: the-provider-declares-its-own-subagent-model] — `test_a_model_steering_key_the_provider_declares_is_delivered_not_unset`; resolver suite 69 passed on 2026-11-29
