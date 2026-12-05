"""recall-delivery, group 1: the machine capability map and its section in the role rule."""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import yaml

from set_orch import project_roles as pr
from set_orch.recall import capabilities as cm

REPO = Path(__file__).resolve().parents[2]


def repo(tmp_path: Path, name: str) -> Path:
    p = tmp_path / name
    p.mkdir()
    subprocess.run(["git", "init", "-q", str(p)], check=True)
    return p


SIGNIN = cm.Capability(need="signing in to a test account", use="the login tool",
                       how="call it; install stays the owner's", keywords=["password"])


def test_absent_map_reads_empty_and_check_says_absent(tmp_path):
    p = tmp_path / "capabilities.yaml"
    assert cm.load(p) == []
    state, notes = cm.check(p)
    assert state == "absent" and "no capability map" in notes[0]


def test_invalid_entry_names_index_and_key(tmp_path):
    p = tmp_path / "capabilities.yaml"
    p.write_text("capabilities:\n  - need: x\n    use: y\n  - need: only need\n")
    state, notes = cm.check(p)
    assert state == "invalid" and "capabilities[1].use" in notes[0]
    with pytest.raises(cm.MapError):
        cm.load(p)
    assert cm.load_or_warn(p) == []


def test_unknown_key_is_refused(tmp_path):
    p = tmp_path / "capabilities.yaml"
    p.write_text("capabilities:\n  - need: x\n    use: y\n    usse: z\n")
    assert cm.check(p)[0] == "invalid"


def test_too_many_entries_warns(tmp_path):
    p = tmp_path / "capabilities.yaml"
    p.write_text("capabilities:\n" + "".join(f"  - {{need: n{i}, use: u{i}}}\n" for i in range(31)))
    state, notes = cm.check(p)
    assert state == "valid" and any("warning" in n for n in notes)


def test_section_reaches_a_project_that_never_used_the_tool(tmp_path):
    reg = {"p": {"path": str(repo(tmp_path, "p"))}}
    out = pr.generate(reg, None, vis=lambda _: "private", caps=[SIGNIN])
    assert out.written == ["p"]
    text = (Path(reg["p"]["path"]) / pr.RULE_REL).read_text()
    assert "## This machine's own tools" in text
    assert "**signing in to a test account** → the login tool — call it; install stays the owner's" in text


def test_scoped_entry_only_in_its_projects(tmp_path):
    reg = {n: {"path": str(repo(tmp_path, n))} for n in ("a", "b")}
    scoped = cm.Capability(need="cutting a release", use="the release tool", projects=["a"])
    pr.generate(reg, {}, vis=lambda _: "private", caps=[scoped])
    assert "the release tool" in (Path(reg["a"]["path"]) / pr.RULE_REL).read_text()
    assert "the release tool" not in (Path(reg["b"]["path"]) / pr.RULE_REL).read_text()


def test_public_tree_renders_entry_but_never_the_scope(tmp_path):
    reg = {"pub": {"path": str(repo(tmp_path, "pub"))}}
    scoped = cm.Capability(need="a sign-in", use="the login tool", projects=["pub", "secret-client-app"])
    pr.generate(reg, {}, vis=lambda _: "public", caps=[scoped])
    text = (Path(reg["pub"]["path"]) / pr.RULE_REL).read_text()
    assert "the login tool" in text
    assert "secret-client-app" not in text
    assert "This repository is public" in text


def test_archived_project_still_gets_the_section(tmp_path):
    reg = {"old": {"path": str(repo(tmp_path, "old")), "archived": True}}
    pr.generate(reg, {}, vis=lambda _: "private", caps=[SIGNIN])
    text = (Path(reg["old"]["path"]) / pr.RULE_REL).read_text()
    assert "ARCHIVED" in text and "the login tool" in text


def test_no_entries_no_section(tmp_path):
    reg = {"p": {"path": str(repo(tmp_path, "p"))}}
    pr.generate(reg, {"p": {"role": "x"}}, vis=lambda _: "private", caps=[])
    assert "This machine's own tools" not in (Path(reg["p"]["path"]) / pr.RULE_REL).read_text()


def test_append_keeps_operator_text_and_adds_one_entry(tmp_path):
    p = tmp_path / "capabilities.yaml"
    original = "# my note — keep me\nversion: 1\ncapabilities:\n  - need: a\n    use: b  # inline\n"
    p.write_text(original)
    cm.append_entry('mail "out"', "the mail desk", how="ask it", keywords=["email", "levél"], path=p)
    text = p.read_text()
    assert text.startswith(original)
    caps = cm.load(p)
    assert [c.need for c in caps] == ["a", 'mail "out"'] and caps[1].keywords == ["email", "levél"]


def test_append_creates_the_file_private(tmp_path):
    p = tmp_path / "cfg" / "capabilities.yaml"
    cm.append_entry("x", "y", path=p)
    assert cm.load(p)[0].use == "y" and (p.stat().st_mode & 0o077) == 0


def test_append_refuses_when_the_list_is_not_last(tmp_path):
    p = tmp_path / "capabilities.yaml"
    p.write_text("capabilities:\n  - need: a\n    use: b\nother: 1\n")
    with pytest.raises(cm.MapError):
        cm.append_entry("x", "y", path=p)
    assert "need: x" not in p.read_text()


def test_example_file_is_valid():
    caps = cm.parse(yaml.safe_load((REPO / "templates" / "capabilities.example.yaml").read_text()))
    assert len(caps) == 1 and caps[0].keywords


def test_check_cli_reports_invalid_map(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    (cfg / "capabilities.yaml").write_text("capabilities:\n  - use: y\n")
    assert pr.main(["--check"]) == 1
    assert "capabilities[0].need" in capsys.readouterr().out


def test_rule_state_warns_when_the_map_is_newer(tmp_path, monkeypatch):
    import os
    import time
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg))
    reg = {"p": {"path": str(repo(tmp_path, "p"))}}
    pr.generate(reg, {}, vis=lambda _: "private", caps=[SIGNIN])
    target = Path(reg["p"]["path"]) / pr.RULE_REL
    old = time.time() - 100
    os.utime(target, (old, old))
    (cfg / "capabilities.yaml").write_text("capabilities: []\n")
    state, detail = pr.rule_state(reg["p"]["path"])
    assert state == "warn" and "capability map (capabilities.yaml)" in detail
