## 1. Implementation

- [x] 1.1 The shim template and `install_claude_gate()` in `bin/set-leakscan`, wired to `--install-claude-gate` and documented in the docstring [REQ: the-agent-side-gate-fails-closed-for-publication-in-every-tree]
- [x] 1.2 Tests (`tests/unit/test_leakscan_claude_gate.py`, 12 pass; against HEAD's scanner all 12 fail — one first passed on HEAD because dash exits 2 on a missing script, fixed by asserting the install and using exit 7): rewire beside a sibling hook, idempotent re-run, a hand-written shim left alone, shim with the scanner missing (push → 2, ls → 0), shim with a stub scanner (its status passes through). The new tests must fail on HEAD [REQ: the-agent-side-gate-fails-closed-for-publication-in-every-tree]
- [x] 1.3 `release-safety.md` gate table names the flag [REQ: the-agent-side-gate-fails-closed-for-publication-in-every-tree]

## 2. Rollout

- [x] 2.1 Live reproduction: in a scratch repository, install the gate, put the scanner out of reach, and confirm that a headless session's `git commit` is refused and its `touch` runs [REQ: the-agent-side-gate-fails-closed-for-publication-in-every-tree] — 2026-11-28, Claude Code 2.1.332 on GLM, `--setting-sources ""`. The installed entry was run with `env PATH=/usr/bin:/bin HOME=/nonexistent` in front, so the shim file was the installed one and the scanner could not be found. Result: `TOUCH=ok COMMIT=blocked`, `marker.txt` existed, `git log` showed no commits. With the unmodified installed entry (scanner found), `git commit --allow-empty` ran: `COMMIT=ok`, one commit
- [ ] 2.2 Ask, batched, the desks of the trees that wire the bare command to run the flag in their own tree [REQ: the-agent-side-gate-fails-closed-for-publication-in-every-tree]
