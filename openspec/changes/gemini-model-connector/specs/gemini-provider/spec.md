## IN SCOPE

- The gateway-backed `gemini` provider declaration: loopback endpoint, local gateway
  credential, absent `model_ids`, 1M-context launch parameters.
- The translating gateway's wiring surface: configuration home paths, loopback port,
  credential file, systemd user unit.
- The `set-gemini` launcher command and its `--print-env` / `--check` behaviour.
- The distinction the check draws between a down gateway and a missing upstream key.

## OUT OF SCOPE

- Usage metering for the Gemini account (a future account-usage source, as exists for the
  other alternative providers).
- Watching Google's published model list for drift (the upstream-model check covers the
  default provider only).
- Which work is routed to Gemini — model choice per task stays a routing-policy decision,
  recorded outside this capability.
- The translating gateway's internals (an off-the-shelf proxy, not framework code).
- Installing the gateway from the framework: the recipe is documented, the operator runs it.
- Vertex AI and service-account authentication paths.

## ADDED Requirements

### Requirement: The Gemini provider is gateway-backed and declared in the machine configuration

The provider SHALL be declared in the machine-level provider configuration in the
documented gateway-backed shape: `credential.base_url` SHALL name the loopback translating
gateway, `credential.token` SHALL be the gateway's local credential (never an upstream
Google credential), the `model_ids` block SHALL be absent because the catalogue names are
the ids the gateway consumes, and `env`/`args` SHALL describe the models' measured context
window and the auto-compact point.

#### Scenario: A launch resolves without any framework change

- **WHEN** the configuration declares the provider and a caller requests it with a
  catalogue model
- **THEN** the resolver returns a launch plan pointing at the loopback gateway with the
  declared context environment and auto-compact arguments, and no framework code named the
  provider

#### Scenario: A launch without a model takes the provider's own default

- **WHEN** no model is requested and no project override names one
- **THEN** the resolved model is the provider's declared default, with provenance naming
  the provider level, not the machine default

### Requirement: The gateway speaks the Anthropic protocol on loopback

The gateway SHALL accept Anthropic Messages requests on its loopback port — including
system block arrays, tool declarations, and streaming — translate them to the vendor's
protocol, and return failures in an Anthropic error envelope. It SHALL be reachable only
from the loopback interface.

#### Scenario: An Anthropic-format request is accepted and dispatched upstream

- **WHEN** a request in Anthropic Messages format (system blocks, a tool declaration,
  streamed) reaches the gateway and the upstream credential is absent
- **THEN** the gateway translates and dispatches the request, and the failure it returns
  is the upstream credential error in an Anthropic error envelope — not a local 404 and
  not a schema rejection

#### Scenario: The gateway is not reachable from outside the machine

- **WHEN** the listening socket is inspected
- **THEN** it is bound to the loopback address only

### Requirement: The launcher resolves through the one resolver

The `set-gemini` command SHALL obtain every launch parameter from the framework's single
resolver and MUST NOT carry a second copy of any mapping, parameter, or credential
handling. It SHALL support one-call, interactive, `--model`, `--print-env` (secrets
masked) and `--check` (a live probe) usage, and SHALL state the resolved provider, model
and provenance on every launch so a frame switch is visible.

#### Scenario: The launcher and the fleet resolve identically

- **WHEN** the launcher and any other caller resolve the same request
- **THEN** both obtain the same environment, arguments and provenance from the resolver

#### Scenario: A printed environment never carries a secret in the clear

- **WHEN** `--print-env` runs
- **THEN** credential-bearing variables are masked and everything else prints as resolved

### Requirement: The check names which half is missing

The `--check` probe SHALL distinguish three states and say which one it measured: the
gateway unreachable (a connection failure naming the address and the unit that should be
running), the gateway reachable but the upstream credential absent or refused (the
upstream error, quoted), and a healthy path (the probe's answer). A missing upstream
credential MUST NOT be reported as a gateway fault, nor a gateway fault as an upstream
one.

#### Scenario: The gateway is down

- **WHEN** nothing listens on the gateway's port and `--check` runs
- **THEN** the failure names the address and the user unit that starts the gateway, and
  does not mention an upstream key

#### Scenario: The gateway is up but the upstream key is missing

- **WHEN** the gateway is reachable and the upstream credential file carries no key
- **THEN** the check says the gateway is healthy, names the credential file, and quotes
  the upstream refusal — pointing at the key, not at the gateway

### Requirement: The upstream credential lives only in the gateway's credential file

The Google API key SHALL be read by the gateway from its own environment file in the
machine's set-core configuration home, created with owner-only permissions. The key MUST
NOT be stored in the repository, in the provider configuration, or in any deployed file.

#### Scenario: The credential file is owner-only

- **WHEN** the gateway's environment file is inspected
- **THEN** its mode grants no permission beyond the owner's

#### Scenario: The repository never carries the key

- **WHEN** any file of this change is committed
- **THEN** it holds at most the documented path of the credential file and the command
  that sets the key, never the key itself

### Requirement: The gateway runs as a supervised user service

The gateway SHALL run as a systemd user unit that restarts it on failure and starts it
with the user session, so an agent launch never depends on a terminal staying open. The
unit SHALL be named after the gateway, and `--check` SHALL name it when the gateway is
unreachable.

#### Scenario: A crashed gateway comes back

- **WHEN** the gateway process exits unexpectedly
- **THEN** the unit restarts it, and the next launch succeeds without operator action
