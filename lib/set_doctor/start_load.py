"""The per-project `start-load` check: what every session of this tree reads before it does anything.

Written 2026-11-28 after a clean-up the owner asked to stay clean (*„a projektek tartsák fejben,
hogyan ne szaporodjon el megint"*). Measured that day with `claude -p "Reply OK"`:

- a rule without frontmatter loads in full into every session;
- a rule with `paths:` frontmatter costs ~20 tokens at start and loads on the first Read of a
  matching file;
- `globs:` is IGNORED by Claude Code, so a rule "scoped" with it loads in full (B-261: five web
  consumers started at ~70 k tokens, ~44 k after the fix).

So the check reports two things, and never `fail`s — a heavy start costs tokens, not correctness:

1. every rule whose frontmatter scopes with `globs:` and has no `paths:` → `warn`. The fix is
   `set-project migrate-rule-scope` for a rule set-core shipped, or renaming the key by hand;
2. the always-loaded instruction size (CLAUDE.md + every rule without `paths:`), in characters,
   against a budget (`doctor_start_load_budget_chars`, default 80 000 ≈ 20 k tokens) → `warn`
   above it, naming the largest files. Under it, `ok` with the number, so the figure is visible
   on every doctor run and a creeping start is seen before it hurts.
"""

from __future__ import annotations

import glob
import logging
import os
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

CONFIG_BUDGET = "doctor_start_load_budget_chars"
DEFAULT_BUDGET = 80_000
#: How many of the largest always-loaded files a warning names.
NAME_LARGEST = 3

__all__ = ["frontmatter_keys", "measure", "check", "CONFIG_BUDGET", "DEFAULT_BUDGET"]


def frontmatter_keys(text: str) -> set:
    if not text.startswith("---\n"):
        return set()
    end = text.find("\n---", 4)
    if end == -1:
        return set()
    return {line.split(":", 1)[0].strip() for line in text[4:end].splitlines()
            if line and not line.startswith((" ", "\t", "#", "-")) and ":" in line}


def measure(tree: str) -> Tuple[int, List[Tuple[int, str]], List[str]]:
    """(always-loaded chars, [(chars, rel path)] largest first, [rules scoped with globs: only])."""
    total = 0
    loaded: List[Tuple[int, str]] = []
    globs_only: List[str] = []
    candidates = glob.glob(os.path.join(tree, ".claude", "rules", "**", "*.md"), recursive=True)
    claude_md = os.path.join(tree, "CLAUDE.md")
    if os.path.isfile(claude_md):
        candidates.append(claude_md)
    for path in candidates:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                text = handle.read()
        except OSError as exc:
            logger.warning("start-load: %s unreadable (%s)", path, type(exc).__name__)
            continue
        rel = os.path.relpath(path, tree)
        keys = frontmatter_keys(text)
        if "paths" in keys:
            continue
        # Same rule as the migration: only a `globs:` with a real pattern. An empty one (the
        # cross-cutting checklist ships its examples commented out) is an always-loaded rule
        # by intent, and flagging it in every tree would bury the real findings.
        from set_orch.rule_scope_migrate import needs_migration
        if "globs" in keys and needs_migration(text):
            globs_only.append(rel)
        total += len(text)
        loaded.append((len(text), rel))
    loaded.sort(reverse=True)
    return total, loaded, sorted(globs_only)


def _budget(env: Optional[dict] = None) -> int:
    try:
        from set_orch import local_config
        raw = local_config.get(CONFIG_BUDGET)
    except Exception:  # noqa: BLE001 — a doctor check must not die on config
        raw = None
    try:
        value = int(raw) if raw is not None else DEFAULT_BUDGET
    except (TypeError, ValueError):
        logger.warning("start-load: local config %s=%r is not a number; using %d", CONFIG_BUDGET, raw, DEFAULT_BUDGET)
        value = DEFAULT_BUDGET
    return value if value > 0 else DEFAULT_BUDGET


def check(name: str, tree: str, *, budget: Optional[int] = None):
    from set_doctor.checks import Check, sh

    budget = _budget() if budget is None else budget
    total, loaded, globs_only = measure(tree)
    tokens = total // 4
    if globs_only:
        shown = ", ".join(globs_only[:4]) + (f" (+{len(globs_only) - 4})" if len(globs_only) > 4 else "")
        return Check("project", "start-load", "warn",
                     f"{len(globs_only)} rule(s) scoped with globs:, which Claude Code ignores, so they load "
                     f"into every session: {shown}. Always-loaded: {total:,} chars (~{tokens:,} tokens)",
                     sh(f"set-project migrate-rule-scope {name}   # shipped rules; rename globs: -> paths: by hand in your own"))
    if total > budget:
        top = ", ".join(f"{rel} {size:,}" for size, rel in loaded[:NAME_LARGEST])
        return Check("project", "start-load", "warn",
                     f"always-loaded instructions {total:,} chars (~{tokens:,} tokens) over the {budget:,} budget; "
                     f"largest: {top}",
                     sh("scope narrow rules with paths: frontmatter (never globs:), move procedures into skills"))
    return Check("project", "start-load", "ok",
                 f"always-loaded instructions {total:,} chars (~{tokens:,} tokens), budget {budget:,}")
