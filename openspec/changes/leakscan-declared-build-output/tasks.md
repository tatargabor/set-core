## 1. The scanner (`bin/set-leakscan`)

- [x] 1.1 `generated_globs(allow)`: the accepted and the refused `generated:` lines; `generated_by(path, globs)`: segment-wise, case-folded match [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [x] 1.2 `checks_for(path)` in the staged scan (new files and added lines) and the skip in the range scan; both notes on the output [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [x] 1.3 Tests: `TestDeclaredBuildOutput` in `tests/unit/test_leakscan.py`, one per scenario [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]

## 2. Checks and records

- [x] 2.1 A `sonnet` review of the diff; its two required findings fixed (the range test's exit codes, no `.map`) [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [x] 2.2 Mutation run: accept any glob, treat every path as declared, drop the range skip, drop the announcement — each fails a test [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [x] 2.3 `.claude/rules/release-safety.md` names the line type; B-206 says what shipped and what is still the owner's [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [x] 2.5 Review asked for by the owner before he adds the line (2026-12-06): the exemption dropped the whole env-marker category for a declared file, so a bundle with a surname or the host name baked in would have committed. Narrowed to tokens of three characters or fewer (`GENERATED_TOKEN_MAX`); longer tokens still block in the staged and the range scan. Measured on the rebuilt bundle the same day: 82 matches in 4 files, all of the two-character token; the four longer tokens (5, 5, 9 and 21 characters) match nowhere [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [x] 2.6 The build-output tests use a two-letter login as the minifier's name (the first fixture used the eight-letter surname, which no minifier produces); two new tests hold the long token, staged and range; mutation: exempting every length again fails both [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]
- [ ] 2.4 The owner adds `generated:web/dist/assets/*.js` to the machine's allow file; the rebuilt `web/dist` is then committed and B-206 closed with that commit [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a staged bundle under `web/dist/assets/` holds an identifier equal to a machine name token and the allow file has no `generated:` line THEN the staged scan reports an `env-marker` finding and blocks [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: no-declaration]
- [x] AC-2: WHEN the allow file holds `generated:web/dist/assets/*.js` and the same bundle is staged THEN the staged scan passes and its output says the env-marker content check was not applied to one declared build file [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: a-declared-bundle]
- [x] AC-3: WHEN the allow file holds `generated:web/dist/assets/*.js` and a file outside that directory with the same content is staged THEN the staged scan reports an `env-marker` finding for that file and blocks [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: the-same-token-in-a-file-nobody-declared]
- [x] AC-4: WHEN a declared bundle is already tracked and a staged change adds a line holding the token THEN the staged scan passes [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: a-changed-line-of-a-tracked-bundle]
- [x] AC-5: WHEN a declared bundle holds a credential shape THEN the staged scan reports the credential finding and blocks [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: another-category-in-a-declared-bundle]
- [x] AC-6: WHEN a commit in the scanned range adds a declared bundle holding the token THEN the range scan reports no `env-marker` finding for it [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: the-range-scan]
- [x] AC-7: WHEN the allow file holds `generated:web/*.js` and a file `web/src/lib/helper.js` holding the token is staged THEN the staged scan reports an `env-marker` finding and blocks [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: a-wildcard-does-not-cross-a-directory]
- [x] AC-8: WHEN the allow file holds `generated:*`, `generated:*.js`, a glob without a bundle suffix, a `.map` glob, an absolute glob or one with a `..` segment THEN the line is ignored, the scan says so, and a bundle holding the token still blocks [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: a-declaration-wider-than-build-output]
- [x] AC-9: WHEN a declared file's NAME holds a machine name token THEN the staged scan reports an `env-marker:filename` finding and blocks [REQ: declared-build-output-skips-short-machine-tokens-and-nothing-else, scenario: the-name-of-a-declared-file]
