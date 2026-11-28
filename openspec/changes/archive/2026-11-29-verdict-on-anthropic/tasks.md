## 1. Implementation

- [x] 1.1 `resolve()` unsets another provider's declared env keys (Layer 1, `lib/set_orch/providers/resolver.py`). Two tests. The unset test fails without the fix. The own-key test is a guard that passes either way. A set-diff of the five provider test files against the unfixed resolver shows the same 6 pre-existing failures and nothing new [REQ: another-provider-s-launch-parameters-are-removed-from-a-launch]
- [x] 1.2 `bin/set-verdict` + `install.sh` link list + `tests/unit/test_set_verdict.py` (3 tests) [REQ: a-verdict-can-be-run-on-the-anthropic-provider-from-any-session]
- [x] 1.3 The routing rule names the command (both copies, `.claude/rules/model-routing.md` and `templates/core/rules/model-routing.md`) [REQ: a-verdict-can-be-run-on-the-anthropic-provider-from-any-session]

## 2. Verification

- [x] 2.1 Live, 2026-11-29: the GLM env was exported in a shell (`set-glm --print-env`, with a fake token). In it, `set-verdict code-reviewer 'Reply with exactly one word: OK…' --output-format json` returned `{"is_error":false,"result":"OK","models":["claude-sonnet-5-5"]}` [REQ: a-verdict-can-be-run-on-the-anthropic-provider-from-any-session]
- [x] 2.2 `/opsx:verify`, run through `set-verdict openspec-verifier` (answered by claude-sonnet-5-5): `CRITICAL_COUNT: 0`, `VERIFY_RESULT: PASS`. Follow-ups: W1 (`--model=X` was passed twice) fixed, with a test. W2 (the usage error came after resolve) fixed: the arguments are checked first, and a `main()` test covers it. W4 (`--print-env` untraced) is now named in the spec. S1 (`load_module` deprecated) fixed. W3 (no design.md): none written, since the change is two small mechanisms and the archive does not require one [REQ: a-verdict-can-be-run-on-the-anthropic-provider-from-any-session]
