## 1. Hook

- [x] 1.1 `rule_refresh.py`: tracked files (reusing `start_load.frontmatter_keys`), baseline with stat, hash and text, comparison, rendering with diff or full text and a character cap
- [x] 1.2 `bin/set-hook-rule-refresh`: thin entry point, always exit 0, no output on error
- [x] 1.3 Per-agent baseline, silent baseline when none exists, kill switch `rule_refresh`
- [x] 1.4 Tests in `tests/unit/test_rule_refresh.py`

## 2. Wiring

- [x] 2.1 set-core's `.claude/settings.json`: three events
- [x] 2.2 `set-deploy-hooks`: hook list, canonical check; deploy tests extended
- [x] 2.4 Review fixes: non-blocking lock, private modes and symlink guard, index never rewritten on the no-change path, own edit not echoed, project-change rebaseline, ASCII output, subagent hashes only, guarded consumer command, stdlib-only fast path
- [x] 2.3 `install.sh` command list; capability-guide row

## 3. Proof

- [x] 3.1 Live: one headless session process, rule edited between two messages; hook on answers with the new text, hook off with the old
- [x] 3.2 Re-measure after a Claude Code upgrade: `--resume` re-reads instruction files by itself, so only a single running process proves delivery — a standing follow-up, not work of this change: moved to `docs/research/token-usage-2026-12-06.md`, "Measurements still owed"
