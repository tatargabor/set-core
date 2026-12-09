# gemini-model-connector

## Why

The framework can launch agents on any provider that speaks the Anthropic protocol, and on
vendors that do not through a gateway-backed provider. Google's current top-tier models
(the Gemini 4 family and the Flash line) are reachable through no existing path: Google
serves them over its native and OpenAI-compatible protocols only — an Anthropic-protocol
route does not exist on their API (measured 2026-12-09: `POST /v1beta/messages` and
`POST /v1/messages` both return 404), and the OAuth login of the vendor's own CLI is
refused by the public API (401 UNAUTHENTICATED on the OpenAI-compatible surface, 403
ACCESS_TOKEN_SCOPE_INSUFFICIENT on the native one). The framework's own promise — adding a
provider is a data edit — holds; what is missing is the connector itself: the translating
gateway recipe, the provider declaration, a launcher command, and the checks that say
which half is not configured yet.

## What Changes

- A **gateway-backed `gemini` provider** following the documented gateway-backed shape:
  `base_url` is a loopback translating gateway, the token is the local gateway's own
  credential, `model_ids` stays absent (the catalogue names are the wire names), and
  `env`/`args` describe the models' 1M context.
- A **translating gateway recipe** (a maintained off-the-shelf Anthropic-to-provider proxy
  — LiteLLM — in a dedicated venv, config and credential file under the machine's set-core
  configuration home, one systemd user unit) so the wiring is repeatable and inspectable;
  the framework neither ships nor installs the gateway, exactly as for the existing
  gateway-backed provider.
- A new launcher command **`set-gemini`**, sibling of the existing alternative-provider
  launcher: resolves through the one resolver, `--print-env` masks secrets, `--check`
  probes the path and names which half is missing (gateway down / upstream key absent).
- Unit tests for the launcher as a resolver caller, and documentation rows (configuration
  reference, capability guide).
- No change to the generic provider contracts: precedence, catalogue validation, refusal
  direction, and the config-file rules are untouched.

## Capabilities

### New Capabilities

- `gemini-provider`: the Gemini connector as a whole — the gateway-backed provider shape,
  the gateway's wiring surface (paths, port, credential home, unit), the launcher command's
  behaviour, and the check that distinguishes a down gateway from a missing upstream key.

### Modified Capabilities

<!-- none: agent-provider-config / agent-provider-resolution behaviour is unchanged -->

## Impact

- New: `bin/set-gemini`, `tests/unit/test_set_gemini_cli.py`.
- Docs: `docs/reference/configuration.md` (provider example + gateway recipe),
  `docs/reference/capabilities.md` (one row).
- Machine-side (documented, not deployed by the framework): the gateway venv, its config
  and credential file under the set-core configuration home, the systemd user unit, and
  the `gemini` entry in the machine's provider configuration.
- Upstream credential: one AI Studio API key, supplied by the operator; nothing in the
  repository ever carries it.
