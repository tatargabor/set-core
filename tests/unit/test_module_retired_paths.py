"""module-retired-paths: a module's manifest retires a file it used to deploy.

Every case runs the real deploy (`_deploy_single_template`, the function both `set-project
init` and `install_module` go through) against a temp project, and asserts the file AND the
ledger, because the ledger is what decides the next run.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from set_orch.deploy_ledger import DeployLedger
from set_orch.module_declaration import load_declaration
from set_orch.module_install import install_module
from set_orch.profile_deploy import ManifestValidationError, _deploy_single_template

OLD = ".claude/rules/fam-old.md"


def _template(root: Path, manifest: dict, files: dict) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body, encoding="utf-8")
    (root / "manifest.yaml").write_text(yaml.safe_dump(manifest), encoding="utf-8")
    return root


V1 = {"version": "1.0.0", "core": [{"path": "rules/fam-old.md", "replace": True}]}
V2 = {"version": "2.0.0", "core": [{"path": "rules/fam-new.md", "replace": True}],
      "retired": ["rules/fam-old.md"]}


@pytest.fixture
def deployed(tmp_path):
    """A project that got v1 (fam-old.md, ledgered), and the v2 template that retires it."""
    proj = tmp_path / "proj"
    (proj / "set").mkdir(parents=True)
    v1 = _template(tmp_path / "v1", V1, {"rules/fam-old.md": "old rule\n"})
    _deploy_single_template(v1, proj, force=True)
    assert (proj / OLD).is_file() and OLD in DeployLedger.load(proj).files
    v2 = _template(tmp_path / "v2", V2, {"rules/fam-new.md": "new rule\n"})
    return proj, v2


def test_an_untouched_retired_copy_is_removed_and_forgotten_not_tombstoned(deployed):
    proj, v2 = deployed
    msgs = _deploy_single_template(v2, proj, force=True)
    assert not (proj / OLD).exists()
    assert (proj / ".claude/rules/fam-new.md").is_file()
    ledger = DeployLedger.load(proj)
    assert OLD not in ledger.files and OLD not in ledger.tombstones
    assert f"  Removed (retired): {OLD}" in msgs


def test_an_edited_retired_copy_is_kept_with_a_warning(deployed):
    proj, v2 = deployed
    (proj / OLD).write_text("old rule\nplus a local line\n", encoding="utf-8")
    msgs = _deploy_single_template(v2, proj, force=True)
    assert (proj / OLD).read_text(encoding="utf-8") == "old rule\nplus a local line\n"
    assert f"  Kept (retired, locally edited): {OLD}" in msgs


def test_a_copy_the_ledger_never_recorded_is_kept(tmp_path):
    proj = tmp_path / "proj"
    (proj / ".claude/rules").mkdir(parents=True)
    (proj / OLD).write_text("old rule\n", encoding="utf-8")
    v2 = _template(tmp_path / "v2", V2, {"rules/fam-new.md": "new rule\n"})
    msgs = _deploy_single_template(v2, proj, force=True)
    assert (proj / OLD).is_file()
    assert f"  Kept (retired, unknown provenance): {OLD}" in msgs


def test_a_dry_run_reports_and_changes_nothing(deployed):
    proj, v2 = deployed
    before = DeployLedger.load(proj).files.copy()
    msgs = _deploy_single_template(v2, proj, force=True, dry_run=True)
    assert (proj / OLD).is_file()
    assert DeployLedger.load(proj).files == before
    assert f"  Would remove (retired): {OLD}" in msgs


def test_an_absent_retired_path_is_forgotten_silently(deployed):
    proj, v2 = deployed
    (proj / OLD).unlink()
    msgs = _deploy_single_template(v2, proj, force=True)
    ledger = DeployLedger.load(proj)
    assert OLD not in ledger.files and OLD not in ledger.tombstones
    assert not any("retired" in m for m in msgs)


def test_deploying_and_retiring_the_same_path_is_refused_before_any_write(tmp_path):
    proj = tmp_path / "proj"
    (proj / "set").mkdir(parents=True)
    bad = {"version": "1.0.0", "core": [{"path": "rules/x.md", "replace": True}],
           "retired": ["rules/x.md"]}
    tpl = _template(tmp_path / "bad", bad, {"rules/x.md": "x\n"})
    with pytest.raises(ManifestValidationError) as exc:
        _deploy_single_template(tpl, proj, force=True)
    assert any(e.code == "retired-and-deployed" for e in exc.value.errors)
    assert not (proj / ".claude/rules/x.md").exists()


def test_the_install_report_counts_a_removal_as_a_change(deployed):
    proj, v2 = deployed
    decl = load_declaration(V2, name="v2", source=v2 / "manifest.yaml")
    report = install_module(decl, proj, force=True)
    assert OLD in report.removed
    assert any(line.startswith(f"removed  {OLD}") for line in report.as_lines())


def test_a_path_a_parent_still_ships_is_not_retired_by_the_leaf(tmp_path):
    """Verify finding: with `inherits`, the parent and the leaf share one ledger. A leaf that
    retires what the parent ships must not remove it, or every init writes and removes it."""
    proj = tmp_path / "proj"
    (proj / "set").mkdir(parents=True)
    parent = _template(tmp_path / "parent", V1, {"rules/fam-old.md": "old rule\n"})
    leaf = _template(tmp_path / "leaf", V2, {"rules/fam-new.md": "new rule\n"})
    ledger = DeployLedger.load(proj)
    _deploy_single_template(parent, proj, force=True, ledger=ledger)
    msgs = _deploy_single_template(leaf, proj, force=True, ledger=ledger)
    assert (proj / OLD).is_file()
    assert f"  Kept (retired, but still shipped in this run): {OLD}" in msgs


def test_a_retired_spelling_of_a_deployed_target_is_not_removed(tmp_path):
    """Verify finding: `rules/x.md` deployed and `.claude/rules/x.md` retired name one target."""
    proj = tmp_path / "proj"
    (proj / "set").mkdir(parents=True)
    m = {"version": "1.0.0", "core": [{"path": "rules/x.md", "replace": True}],
         "retired": [".claude/rules/x.md"]}
    tpl = _template(tmp_path / "t", m, {"rules/x.md": "x\n"})
    _deploy_single_template(tpl, proj, force=True)
    _deploy_single_template(tpl, proj, force=True)
    assert (proj / ".claude/rules/x.md").is_file()
