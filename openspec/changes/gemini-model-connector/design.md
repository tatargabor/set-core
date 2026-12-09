# Design — gemini-model-connector

## Context

The framework launches every agent as the same harness pointed at an Anthropic-protocol
endpoint, resolved from one machine-level provider configuration; providers that do not
speak that protocol are reached through a local translating gateway, and the framework
treats the gateway as the endpoint. Two providers exist as of this change: a direct one
(a vendor-hosted Anthropic-compatible API) and a gateway-backed one (a local
OpenAI-plan gateway). Google's Gemini top models were reachable through neither.

## Goals / Non-Goals

**Goals:**

- The Gemini top models launchable through the standard paths: the resolver, the fleet,
  and a launcher command — with the provider added as data plus one thin CLI, per the
  framework's own promise that adding a provider is a data edit.
- The wiring repeatable and inspectable on the next machine: documented paths, one unit,
  one credential file, one check that names the missing half.

**Non-Goals:** usage metering for the Gemini account; upstream model-list watching for
Google; routing policy (which work belongs on Gemini); the gateway's internals; a
framework command that installs the gateway.

## Decisions

### 1. A translating gateway is required — measured, not assumed

- `POST https://<vendor-host>/v1beta/messages` and `/v1/messages`: **404** — no
  Anthropic-protocol route exists.
- `POST /v1beta/openai/chat/completions` without auth: **400 "Missing or invalid
  Authorization header"** — the OpenAI-compatible surface exists (the control probe).
- The vendor CLI's OAuth login (`oauth-personal`, cloud-platform scope, token live at
  probe time) against the public API: **401 UNAUTHENTICATED** on the OpenAI-compatible
  surface; **403 ACCESS_TOKEN_SCOPE_INSUFFICIENT** on the native surface. The CLI login
  authenticates the CLI's own endpoint only.

So the connector must translate, and the operator-confirmed credential is an AI Studio
API key.

### 2. Off-the-shelf translation (LiteLLM), not a hand-rolled translator

The live translation cannot be verified until the key exists; shipping our own
streaming/tool-call translator with zero live tests would be an unverified claim in the
critical path. LiteLLM's proxy speaks the Anthropic Messages format as a first-class
endpoint and is maintained against the live vendor API. Precedent: the machine already
runs a third-party local gateway for the other gateway-backed provider. Alternatives:
the existing gateway's own tool (its provider templates are a fixed list — no vendor
entry, measured in its source; its custom-URL path exists only for retained legacy
providers), a from-scratch proxy (rejected per above).

Measured acceptance probes against the running gateway (LiteLLM 1.113.0, key absent):

- Anthropic-format request — system block array with `cache_control`, a tool declaration,
  `stream:false` — returned the upstream credential error in an Anthropic error envelope:
  the route, the request shape and the model routing all verified; only the live
  credential is unverified.
- Same with `stream:true`: same envelope, dispatched into the vendor module.

### 3. Native upstream route, API-key auth

LiteLLM's `gemini/` route (the vendor's first-party API, which their own agent tooling
uses) over the OpenAI-compatibility shim, authenticated by `GEMINI_API_KEY` read from the
gateway's environment file. The CLI's OAuth login stays the CLI's own; two credentials
serve two surfaces, deliberately.

### 4. Gateway layout mirrors the existing gateway-backed provider

| Thing | Value |
|---|---|
| venv | `~/.local/share/gemini-gateway/venv` |
| config | `~/.config/set-core/gemini-gateway/config.yaml` |
| credential file | `~/.config/set-core/gemini-gateway/env` (mode 0600: `GEMINI_API_KEY`, `LITELLM_MASTER_KEY`) |
| address | `http://127.0.0.1:17646`, loopback only |
| unit | `~/.config/systemd/user/gemini-gateway.service` (`Restart=on-failure`) |

### 5. The loopback gateway has a real local credential

LiteLLM 1.113 refuses to start with an unset master key (measured: unit failed with
status 3 until a key was set). So the gateway runs WITH a generated master key, and the
provider declaration carries it as `credential.token` — providers.json is the designed
home for "the credential presented to the resolved endpoint", it is owner-only, and it
never leaves the machine. This is a real secret, unlike the placeholder pattern of the
open gateway; the difference is stated in the docs.

### 6. Catalogue: the measured top tier

From the machine's vendor-model snapshot (fetched 2026-12-07): the Gemini 4 family —
`gemini-4-neon` (newest, $3/$15), `gemini-4-carbon` and `gemini-4-argon` (joint top
price $4/$20), `gemini-4-hydrogen` ($1.5/$7.5) — plus `gemini-3.8-flash` as the cheap
workhorse ($0.75/$3.75). All five: 1M context, tool calls, reasoning. Default:
`gemini-4-neon` (newest of the near-top tier). Aliases by tier: `opus`/`fable` →
`gemini-4-carbon`, `sonnet` → `gemini-4-neon`, `haiku` → `gemini-3.8-flash`. Catalogue
and aliases are data in providers.json; re-pinning is an edit, not a release.

### 7. Launch parameters: initial values, flagged unmeasured

`CLAUDE_CODE_MAX_CONTEXT_TOKENS=1000000` and `--autocompact 800k` mirror the measured
ratio on the other 1M-context alternative provider (900k cap / 700k compact). They are
initial values carried as data, to be re-measured like that provider's were; nothing in
code hardcodes them.

### 8. The launcher is a sibling, not a generalization

`bin/set-gemini` copies `bin/set-glm`'s structure (resolve → exec `claude`, `--check`
probe, `--print-env` masking, lost-environment guard) with the provider name changed.
The legacy-tier hint (a repository `.env` that is no longer read) is dropped: no legacy
Gemini tier ever existed. Generalizing both commands into one provider-parameterized tool
is a later cleanup, not this change.

## Risks / Trade-offs

- [Upstream auth errors arrive as envelope type `api_error`, HTTP 500] → `--check` keys
  on the message text, not the envelope type; re-verified live when the key lands.
- [The brand-new 4-family names may be absent from the proxy's bundled model table] →
  offline probe shows dispatch succeeds regardless; if live calls reveal context/pricing
  misses, register model info in the gateway config — a data edit.
- [`gemini-4-carbon`/`argon` cap output at 32k] → the context env and auto-compact point
  govern input; watch the first live run for output truncation and re-pin the default if
  it bites.
- [`cache_control` blocks are dropped, so no Anthropic-style prompt caching] → the vendor
  caches implicitly; acceptable for round one, revisit if usage shows cost pain.
- [Two Google credentials (CLI OAuth, API key) can drift — the key is not in `gcloud`]
  → the check names exactly which credential file feeds the gateway.

## Migration Plan

Machine wiring (done on this machine, documented for the next): create venv, config,
credential file (key pending), unit; enable the unit; add the provider entry to the
machine configuration (backup taken: `providers.json.pre-gemini`). Rollback: restore the
backup, `systemctl --user disable --now gemini-gateway.service`. The repository changes
are additive (one CLI, one test file, docs); removing them reverts cleanly.

## Open Questions

- ~~The final live verification~~ — **measured 2026-12-10**: with a real key pasted into
  the gateway's credential file, the check reaches Google and back; the key AUTHENTICATES
  (the refusal is not auth), and the answer is HTTP 402 "Your prepayment credits are
  depleted" — the AI Studio project behind the key has no spendable credits. The check
  classifies this as its own state (upstream billing, `ai.studio/projects` named) rather
  than unknown; held as a test.
- **Open, the owner's:** fund the AI Studio project (pay-per-token, the working path) or
  wait for a maintained subscription-backed bridge — measured 2026-12-09 that none exists
  (the maintained gateway's current release still ships no Google template, and its own
  data marks the Antigravity surface "Interactions API only; coding agents send multiturn
  chat via the standard Gemini path"). If the bridge appears, adopt it as done for the
  other gateway-backed provider.
