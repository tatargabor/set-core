"""The per-project start-load check (2026-11-28 clean-up, B-261)."""

from __future__ import annotations

from set_doctor import start_load


def _tree(tmp_path, files):
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return str(tmp_path)


def test_paths_scoped_rules_do_not_count_and_others_do(tmp_path):
    tree = _tree(tmp_path, {
        "CLAUDE.md": "x" * 100,
        ".claude/rules/always.md": "y" * 50,
        ".claude/rules/web/scoped.md": '---\npaths:\n  - "src/**"\n---\n' + "z" * 5000,
    })
    total, loaded, globs_only = start_load.measure(tree)
    assert total == 150 and globs_only == []
    assert {rel for _, rel in loaded} == {"CLAUDE.md", ".claude/rules/always.md"}


def test_a_globs_scoped_rule_is_counted_and_named(tmp_path):
    tree = _tree(tmp_path, {".claude/rules/web/set-x.md": '---\nglobs:\n  - "src/**"\n---\nbody\n'})
    rec = start_load.check("proj", tree, budget=10_000)
    assert rec.status == "warn" and "globs:" in rec.detail and ".claude/rules/web/set-x.md" in rec.detail
    assert "migrate-rule-scope proj" in rec.fix


def test_over_budget_names_the_largest(tmp_path):
    tree = _tree(tmp_path, {"CLAUDE.md": "a" * 900, ".claude/rules/b.md": "b" * 200})
    rec = start_load.check("proj", tree, budget=1000)
    assert rec.status == "warn" and "CLAUDE.md 900" in rec.detail and "over the 1,000 budget" in rec.detail


def test_under_budget_is_ok_and_shows_the_number(tmp_path):
    tree = _tree(tmp_path, {"CLAUDE.md": "a" * 400})
    rec = start_load.check("proj", tree, budget=1000)
    assert rec.status == "ok" and "400 chars" in rec.detail


def test_a_globs_word_in_the_body_is_not_frontmatter(tmp_path):
    tree = _tree(tmp_path, {".claude/rules/note.md": "# Note\n\nglobs: is ignored\n"})
    assert start_load.measure(tree)[2] == []


def test_an_empty_globs_checklist_is_not_flagged(tmp_path):
    tree = _tree(tmp_path, {".claude/rules/set-cross-cutting-checklist.md":
                            "---\n# later\nglobs:\n  # - src/i18n/*.json\n---\n# Checklist\n"})
    assert start_load.measure(tree)[2] == []
