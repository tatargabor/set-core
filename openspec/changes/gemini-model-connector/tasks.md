## 1. Gateway wiring (machine-side, recipe documented)

- [x] 1.1 Translate-and-serve gateway installed in a dedicated venv, config and credential file under the set-core configuration home (credential file mode 0600), unit enabled, listening on loopback only [REQ: the-gateway-speaks-the-anthropic-protocol-on-loopback]
- [x] 1.2 Gateway accepts an Anthropic Messages request (system blocks, tools, streaming) and dispatches it upstream, returning failures in an Anthropic error envelope [REQ: the-gateway-speaks-the-anthropic-protocol-on-loopback]
- [x] 1.3 Upstream key file created with owner-only permissions; repository carries only its path and the command that sets the key [REQ: the-upstream-credential-lives-only-in-the-gateways-credential-file]
- [x] 1.4 Gateway runs as a supervised systemd user unit with restart-on-failure [REQ: the-gateway-runs-as-a-supervised-user-service]

## 2. Provider declaration (machine config)

- [x] 2.1 `gemini` provider declared in gateway-backed shape: loopback base_url, local gateway credential, no `model_ids`, 1M-context env and auto-compact args [REQ: the-gemini-provider-is-gateway-backed-and-declared-in-the-machine-configuration]
- [x] 2.2 Resolution verified: catalogue model accepted, default model with provider-level provenance, launch args as declared [REQ: the-gemini-provider-is-gateway-backed-and-declared-in-the-machine-configuration]

## 3. Launcher command

- [x] 3.1 `bin/set-gemini` resolves through the framework resolver and execs the harness with the resolved environment, args and model; states provider, model and provenance on launch [REQ: the-launcher-resolves-through-the-one-resolver]
- [x] 3.2 `--print-env` masks credential-bearing variables; `--check` runs a live probe [REQ: the-launcher-resolves-through-the-one-resolver]
- [x] 3.3 `--check` distinguishes gateway down (names address and unit) from gateway up with missing/refused upstream key (names the credential file, quotes the refusal) from healthy [REQ: the-check-names-which-half-is-missing]

## 4. Tests and docs

- [x] 4.1 Unit tests for the launcher as a resolver caller: print-env masking, launch env delivery, refusal paths, catalogue validation [REQ: the-launcher-resolves-through-the-one-resolver]
- [x] 4.2 Unit tests for the check's three-state classification with a stubbed probe [REQ: the-check-names-which-half-is-missing]
- [x] 4.3 Docs: provider example and gateway recipe in the configuration reference; capability-guide row [REQ: the-gemini-provider-is-gateway-backed-and-declared-in-the-machine-configuration]
- [x] 4.4 Full provider test set green in a runner slot (the host run failed: itldev1 has no project env — B-381; the one failing file outside the new tests is B-337, known open debt)
- [ ] 4.5 Sonnet review of the diff after the Anthropic weekly reset (2026-12-11 14:00); findings get a follow-up fix commit. The commit preceded the review at the owner's word, asked 2026-12-09 [REQ: the-launcher-resolves-through-the-one-resolver]

## 5. Live verification (2026-12-10)

- [x] 5.1 Real key in place; `set-gemini --check` reaches Google and back — the key AUTHENTICATES; the vendor answers HTTP 402 (project prepayment credits depleted), which the check classifies as its own billing state, held as a test (14 passed) [REQ: the-check-names-which-half-is-missing]
- [ ] 5.2 OWNER DECISION: fund the AI Studio project behind the key, or wait for a maintained subscription-backed bridge (none exists as of 2026-12-09 — see design, Open Questions); after either, `set-gemini --check` says "the path is live" [REQ: the-check-names-which-half-is-missing]

## Acceptance Criteria (from spec scenarios)

- Provider resolution: catalogue model accepted, provider-level default provenance, declared env/args delivered (spec scenarios 1–2) — measured by 2.2 and 4.1.
- Gateway: Anthropic-format request dispatched upstream, loopback-only socket (spec scenarios under requirement 2) — measured by 1.1/1.2 probes.
- Launcher: resolver-parity and masked print-env (spec scenarios under requirement 3) — measured by 4.1.
- Check: three-state classification (spec scenarios under requirement 4) — measured by 4.2.
- Credential: owner-only file, key absent from the repository (spec scenarios under requirement 5) — measured by 1.3 and a leak scan.
- Service: restart-on-failure unit (spec scenario under requirement 6) — measured by 1.4.
