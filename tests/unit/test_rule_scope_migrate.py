"""B-261: rename `globs:` to `paths:` only in rules that are byte-identical to a shipped version."""

from __future__ import annotations

import subprocess
from pathlib import Path

from set_orch import rule_scope_migrate as m

SHIPPED = '---\ndescription: web security\nglobs:\n  - "src/**/*.{ts,tsx}"\n---\n\n# Security\n\nBody.\n'


def _set_core(tmp_path: Path) -> Path:
    root = tmp_path / "set-core"
    rules = root / "modules" / "web" / "set_project_web" / "templates" / "nextjs" / "rules"
    rules.mkdir(parents=True)
    run = lambda *a: subprocess.run(["git", "-C", str(root), *a], check=True, capture_output=True)
    run("init", "-q")
    run("config", "user.email", "t@example.invalid")
    run("config", "user.name", "t")
    (rules / "security.md").write_text(SHIPPED)
    run("add", ".")
    run("commit", "-qm", "shipped")
    # The template is fixed later, as in set-core; the OLD version must still count as shipped.
    (rules / "security.md").write_text(SHIPPED.replace("globs:", "paths:"))
    run("commit", "-qam", "fixed")
    return root


def _consumer(tmp_path: Path, files: dict) -> Path:
    root = tmp_path / "consumer"
    for rel, text in files.items():
        path = root / ".claude" / "rules" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return root


def test_an_unedited_shipped_rule_is_renamed_and_nothing_else_changes(tmp_path):
    shipped = m.shipped_hashes(_set_core(tmp_path))
    root = _consumer(tmp_path, {"security.md": SHIPPED})
    assert m.migrate(root, shipped) == [".claude/rules/security.md"]
    assert (root / ".claude/rules/security.md").read_text() == SHIPPED.replace("globs:", "paths:", 1)


def test_an_edited_rule_is_left_alone(tmp_path):
    shipped = m.shipped_hashes(_set_core(tmp_path))
    edited = SHIPPED + "\nOur own addition.\n"
    root = _consumer(tmp_path, {"security.md": edited})
    assert m.migrate(root, shipped) == []
    assert (root / ".claude/rules/security.md").read_text() == edited


def test_a_rule_that_already_has_paths_or_no_frontmatter_is_left_alone(tmp_path):
    shipped = m.shipped_hashes(_set_core(tmp_path))
    root = _consumer(tmp_path, {"a.md": SHIPPED.replace("globs:", "paths:"), "b.md": "# plain\n"})
    assert m.migrate(root, shipped) == []


def test_a_dry_run_writes_nothing(tmp_path):
    shipped = m.shipped_hashes(_set_core(tmp_path))
    root = _consumer(tmp_path, {"web/set-security.md": SHIPPED})
    assert m.migrate(root, shipped, dry_run=True) == [".claude/rules/web/set-security.md"]
    assert (root / ".claude/rules/web/set-security.md").read_text() == SHIPPED


def test_a_globs_line_in_the_body_is_not_frontmatter():
    assert not m.needs_migration("# Title\n\nglobs: are ignored by Claude Code\n")
    assert m.needs_migration(SHIPPED)


def test_an_empty_globs_list_is_not_migrated():
    empty = "---\n# populated later\nglobs:\n  # Example:\n  # - src/i18n/*.json\n---\n\n# Checklist\n"
    assert not m.needs_migration(empty)
