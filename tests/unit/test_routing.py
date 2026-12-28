"""One configuration for which work runs on which model (change work-routing, spec work-routing-config)."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from set_orch import routing
from set_orch.routing import resolver, store

ROOT = Path(__file__).resolve().parents[2]

PROVIDERS = {
    "version": 1, "default": {"provider": "anthropic", "model": "sonnet"},
    "providers": {
        "anthropic": {"models": ["sonnet", "opus", "haiku"], "requires_credential": False, "credential": None,
                      "default_model": "sonnet", "env": {}, "args": []},
        "agy": {"harness": "agy", "models": ["gemini-4-neon-high", "gemini-4-neon-low"], "requires_credential": False,
                "credential": None, "default_model": "gemini-4-neon-high", "env": {}, "args": []},
        "glm": {"models": ["glm-5.3"], "requires_credential": True, "credential": None, "default_model": "glm-5.3",
                "env": {}, "args": []}},
    "projects": {}}


@pytest.fixture
def box(tmp_path, monkeypatch):
    """A machine with claude and a signed-in agy, one project, and no routing file."""
    home, config, project, programs = (tmp_path / n for n in ("home", "config", "project", "bin"))
    for folder in (home / ".gemini" / "antigravity-cli", config, project / ".claude", programs):
        folder.mkdir(parents=True)
    (home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").write_text("x")
    for name in ("claude", "agy"):
        (programs / name).write_text("#!/bin/sh\n")
        (programs / name).chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SET_CONFIG_DIR", str(config))
    monkeypatch.setenv("PATH", f"{programs}:/usr/bin:/bin")

    class Box:
        machine, committed, bin = config / "routing.yaml", project / ".claude" / "routing.yaml", programs
        login = home / ".gemini" / "antigravity-cli" / "antigravity-oauth-token"

        @staticmethod
        def providers(data):
            (config / "providers.json").write_text(json.dumps(data))
            (config / "providers.json").chmod(0o600)

        @staticmethod
        def settings(**keys):
            (config / "config.json").write_text(json.dumps(keys))

        @staticmethod
        def route(kind, **kw):
            return routing.resolve(kind, "shop", project, **kw)

    Box.providers(PROVIDERS)
    return Box


def use(kind, *candidates, extra=""):
    return f"kinds:\n  {kind}:\n    use: [{', '.join(candidates)}]\n{extra}"


# -- the baseline and effort --------------------------------------------- #

def test_a_fresh_machine_resolves_every_kind_from_the_baseline(box):
    found = routing.routes("shop")
    assert set(found) == {"coordinate", "read", "bulk", "fix", "hard", "review", "verdict", "subagent"}
    assert {r.layer for r in found.values()} == {"baseline"}
    assert all(r.purpose for r in found.values())


def test_a_machine_without_any_provider_file_still_has_routes(box):
    (box.machine.parent / "providers.json").unlink()
    route = box.route("coordinate")
    assert route.chosen.text == "anthropic/sonnet@medium"
    assert "not set up" in route.skipped[0].reason


def test_the_coordinator_is_on_neon_and_effort_is_the_models_name_there(box):
    chosen = box.route("coordinate").chosen
    assert (chosen.provider, chosen.model, chosen.effort) == ("agy", "gemini-4-neon-high", "high")
    assert chosen.text == "agy/gemini-4-neon@high"


def test_effort_stays_beside_a_claude_model(box):
    box.machine.write_text(use("fix", "anthropic/opus@xhigh"))
    chosen = box.route("fix").chosen
    assert (chosen.model, chosen.effort) == ("opus", "xhigh")


# -- the layers ----------------------------------------------------------- #

def test_one_changed_kind_leaves_the_others_on_the_baseline(box):
    box.machine.write_text(use("coordinate", "anthropic/sonnet@medium"))
    assert box.route("coordinate").layer == "machine"
    assert box.route("fix").layer == "baseline"


def test_the_order_of_the_layers(box):
    box.machine.write_text(use("fix", "anthropic/haiku"))
    assert box.route("fix").chosen.model == "haiku"
    box.committed.write_text(use("fix", "anthropic/opus"))
    assert box.route("fix").chosen.model == "opus"
    box.machine.write_text(use("fix", "anthropic/haiku",
                               extra="projects:\n  shop:\n    kinds:\n      fix:\n        use: [anthropic/sonnet]\n"))
    assert box.route("fix").chosen.model == "sonnet"
    assert routing.resolve("fix", "other").chosen.model == "haiku"


def test_duties_add_up_across_layers(box):
    shipped = box.route("coordinate").duties
    box.machine.write_text("kinds:\n  coordinate:\n    duties: [Finish what is half done first.]\n")
    route = box.route("coordinate")
    assert route.duties == (*shipped, "Finish what is half done first.")
    assert route.layer == "baseline"


# -- what the machine has -------------------------------------------------- #

@pytest.mark.parametrize("break_it,why", [
    (lambda b: (b.bin / "agy").unlink(), "agy is not installed"),
    (lambda b: b.login.unlink(), "agy is not signed in"),
    (lambda b: b.providers({**PROVIDERS, "providers": {"anthropic": PROVIDERS["providers"]["anthropic"]}}), "not set up"),
])
def test_without_agy_the_next_candidate_is_used_and_said(box, break_it, why):
    break_it(box)
    route = box.route("coordinate")
    assert route.chosen.text == "anthropic/sonnet@medium"
    assert why in route.skipped[0].reason


def test_nothing_available_fails_and_names_every_candidate(box):
    (box.bin / "agy").unlink()
    box.machine.write_text(use("fix", "agy/gemini-4-neon@high", "glm/glm-5.3"))
    with pytest.raises(routing.RoutingError) as err:
        box.route("fix")
    for part in ("'fix'", "agy is not installed", "glm has no credential"):
        assert part in str(err.value)


# -- limits ---------------------------------------------------------------- #

def test_a_verdict_never_runs_on_neon_by_preference(box):
    box.machine.write_text(use("verdict", "agy/gemini-4-neon@high", "anthropic/opus@high"))
    route = box.route("verdict")
    assert route.chosen.model == "opus"
    assert "verdict limit" in route.skipped[0].reason


def test_only_the_machine_can_widen_a_limit_and_only_with_a_reason(box):
    wide = "limits:\n  verdict:\n    only: ['*']\n"
    box.committed.write_text(wide + "    reason: we want it\n")
    with pytest.raises(routing.RoutingError, match="project cannot widen"):
        box.route("verdict")
    box.committed.unlink()
    box.machine.write_text(wide)
    with pytest.raises(routing.RoutingError, match="no `reason`"):
        box.route("verdict")
    box.machine.write_text(wide + "    reason: measured\n" + use("verdict", "agy/gemini-4-neon@high"))
    route = box.route("verdict")
    assert route.chosen.provider == "agy"
    assert route.limits[0]["reason"] == "measured"


def test_a_project_can_narrow_and_a_widened_machine_does_not_undo_it(box):
    box.committed.write_text("limits:\n  fix:\n    only: [anthropic/*]\n  verdict:\n    only: [anthropic/opus]\n")
    box.machine.write_text("limits:\n  verdict:\n    only: ['*']\n    reason: measured\n"
                           + use("verdict", "agy/gemini-4-neon@high", "anthropic/opus"))
    assert box.route("fix").chosen.provider == "anthropic"
    assert box.route("verdict").chosen.text == "anthropic/opus"


def test_customer_data_keeps_any_kind_off_outside_providers(box):
    # Google Gemini Neon (`agy/*`), `gemini/*`, and Anthropic (`anthropic/*`) are trusted for customer data;
    # untrusted providers (`glm/*`, `astra/*`, custom) are skipped with `customer-data` as the reason.
    from set_orch import glm_read as gr
    from set_orch.routing import store as rstore
    baseline_cd = (rstore.read_file(rstore.BASELINE) or {})["limits"]["customer-data"]["only"]
    assert {p.split("/", 1)[0] for p in baseline_cd} == set(gr.TRUSTED_PROVIDERS)

    assert box.route("read").chosen.provider == "agy"
    assert box.route("read", customer_data=True).chosen.provider == "agy"
    box.providers({
        **PROVIDERS,
        "providers": {
            **PROVIDERS["providers"],
            "gemini": {"models": ["gemini-3-pro"], "requires_credential": False, "credential": None,
                       "default_model": "gemini-3-pro", "env": {}, "args": []},
            "astra": {"models": ["x"], "requires_credential": False, "credential": None,
                      "default_model": "x", "env": {}, "args": []},
        },
    })
    box.machine.write_text(use("read", "glm/glm-5.3", "astra/x", "gemini/gemini-3-pro", "anthropic/sonnet@low"))
    route = box.route("read", customer_data=True)
    assert route.chosen.provider == "gemini"
    assert [s.candidate for s in route.skipped] == ["glm/glm-5.3", "astra/x"]
    assert all("customer-data" in s.reason for s in route.skipped)


# -- broken files ----------------------------------------------------------- #

@pytest.mark.parametrize("text,parts", [
    (use("fix", "anthropic/sonet"), ["kinds.fix", "sonet"]),
    (use("fix", "antropic/sonnet"), ["kinds.fix", "antropic"]),
    (use("fix", "anthropic/sonnet@hihg"), ["kinds.fix", "hihg"]),
    (use("fixx", "anthropic/sonnet"), ["fixx"]),
    (use("fix", "sonnet"), ["kinds.fix", "provider/model@effort"]),
    ("kinds:\n  fix:\n    uses: [anthropic/sonnet]\n", ["kinds.fix", "uses"]),
    ("kinds: [\n", ["not valid YAML"]),
    ("limits:\n  fix:\n    only: [anthropic/*]\nlimits: {}\n", ["'limits' is written twice", "line 4"]),
    ("limits:\n  verdit:\n    only: [anthropic/*]\n", ["verdit"]),
])
def test_a_mistake_fails_with_the_file_and_the_entry(box, text, parts):
    box.machine.write_text(text)
    with pytest.raises(routing.RoutingError) as err:
        box.route("fix")
    for part in [str(box.machine), *parts]:
        assert part in str(err.value)


def test_a_broken_section_of_another_project_is_reported_too(box):
    box.machine.write_text("projects:\n  other:\n    kinds:\n      fix: [anthropic/sonnet]\n")
    with pytest.raises(routing.RoutingError, match="projects.other"):
        box.route("fix")


# -- older settings ---------------------------------------------------------- #

def test_the_older_bulk_setting_is_followed_until_the_file_names_the_kind(box):
    box.settings(**{"bulk_model.provider": "agy", "bulk_model.model": "gemini-4-neon-low"})
    assert box.route("read").chosen.effort == "low"
    assert box.route("fix").layer == "baseline"
    assert "bulk_model" in routing.legacy_notes(resolver.provider_settings())[0][0]
    box.machine.write_text(use("read", "anthropic/sonnet"))
    assert box.route("read").chosen.provider == "anthropic"
    assert box.route("bulk").layer == "older setting"


def test_an_older_project_choice_decides_who_coordinates_there(box):
    box.providers({**PROVIDERS, "projects": {"shop": {"provider": "anthropic", "model": "opus"}}})
    assert box.route("coordinate").chosen.model == "opus"
    assert routing.resolve("coordinate", "other").chosen.provider == "agy"
    box.providers({**PROVIDERS, "projects": {"shop": {"model": "opus"}}})
    assert box.route("coordinate").chosen.text == "anthropic/opus"


def test_a_projects_own_credential_makes_its_provider_available_there(box):
    own = {"token": "t", "base_url": "https://gw.invalid"}
    box.providers({**PROVIDERS, "projects": {"shop": {"provider": "glm", "credential": own}}})
    assert box.route("coordinate").chosen.text == "glm/glm-5.3"
    box.machine.write_text(use("fix", "glm/glm-5.3", "anthropic/sonnet"))
    assert box.route("fix").chosen.provider == "glm"
    assert routing.resolve("fix", "other").chosen.provider == "anthropic"


# -- writing ------------------------------------------------------------------ #

BEFORE = """# my notes
kinds:
  # who steers
  coordinate:
    use: [anthropic/sonnet@medium]   # for now
    duties:
      - One.

limits:
  fix:
    only: [anthropic/*]
"""


def test_set_replaces_one_value_and_keeps_every_other_line(box):
    box.machine.write_text(BEFORE)
    store.write_use(box.machine, "coordinate", ["agy/gemini-4-neon@high", "anthropic/sonnet@medium"])
    assert box.machine.read_text() == BEFORE.replace(
        "[anthropic/sonnet@medium]", "[agy/gemini-4-neon@high, anthropic/sonnet@medium]")


@pytest.mark.parametrize("start", ["", BEFORE, "# only a comment\n", "kinds:\n", "projects:\n  other:\n    kinds: {}\n",
                                   "kinds:\n  coordinate:\n    duties: [x]\n", use("fix", "anthropic/opus").rstrip()])
@pytest.mark.parametrize("project", [None, "shop"])
def test_set_adds_what_is_missing_without_touching_the_rest(box, start, project):
    box.machine.write_text(start)
    old = store.read_file(box.machine) or {}
    store.write_use(box.machine, "read", ["anthropic/sonnet@low"], project)
    new = store.read_file(box.machine)
    place = new["projects"][project] if project else new
    assert place["kinds"]["read"]["use"] == ["anthropic/sonnet@low"]
    for line in start.splitlines():
        assert line in box.machine.read_text().splitlines()
    for kind, body in (old.get("kinds") or {}).items():
        assert new["kinds"][kind] == body


@pytest.mark.parametrize("before,after", [
    ("kinds:\n  read:\n    use:\n      - anthropic/opus\n      - anthropic/haiku\n  # why fix is narrow\n  fix:\n    use: [anthropic/opus]\n",
     "kinds:\n  read:\n    use: [anthropic/sonnet@low]\n  # why fix is narrow\n  fix:\n    use: [anthropic/opus]\n"),
    ("kinds:\n  fix:\n    use: [anthropic/opus]   # for now\n\n# about limits\nlimits: {}\n",
     "kinds:\n  fix:\n    use: [anthropic/opus]   # for now\n  read:\n    use: [anthropic/sonnet@low]\n\n# about limits\nlimits: {}\n"),
    ("kinds: ~\n# end\n", "kinds:\n  read:\n    use: [anthropic/sonnet@low]\n# end\n"),
    ("kinds:  # mine\n", "kinds:  # mine\n  read:\n    use: [anthropic/sonnet@low]\n"),
    ('"kinds":\n  "read":\n    "use": ["anthropic/opus"]', '"kinds":\n  "read":\n    "use": [anthropic/sonnet@low]'),
])
def test_set_leaves_comments_where_they_were(box, before, after):
    box.machine.write_text(before)
    store.write_use(box.machine, "read", ["anthropic/sonnet@low"])
    assert box.machine.read_text() == after


# -- the command ---------------------------------------------------------------- #

def cli(box, *args):
    return subprocess.run([sys.executable, str(ROOT / "bin" / "set-route"), *args], capture_output=True, text=True,
                          timeout=30, env={**os.environ, "PYTHONPATH": str(ROOT / "lib")},
                          cwd=box.committed.parents[1])


def test_the_command_answers_sets_and_explains(box):
    assert cli(box, "resolve", "coordinate").stdout.strip() == "agy/gemini-4-neon@high"
    done = cli(box, "set", "coordinate", "anthropic/sonnet@medium")
    assert done.returncode == 0, done.stderr
    answer = json.loads(cli(box, "resolve", "coordinate", "--json").stdout)
    assert (answer["provider"], answer["model"], answer["effort"], answer["layer"]) == (
        "anthropic", "sonnet", "medium", "machine")
    told = cli(box, "explain", "coordinate").stdout
    assert "-> machine" in told and "baseline" in told and "duty:" in told
    assert cli(box, "set", "fix", "anthropic/opus@high", "--in-project").returncode == 0
    assert box.committed.exists()


def test_a_refused_set_changes_nothing(box):
    out = cli(box, "set", "fix", "anthropic/sonet")
    assert out.returncode == 1 and "sonet" in out.stderr
    assert not box.machine.exists()


def test_show_prints_a_widened_limit_with_its_reason_and_check_an_older_setting(box):
    box.machine.write_text("limits:\n  verdict:\n    only: ['*']\n    reason: measured twice\n")
    (box.machine.parent / "config.json").write_text(json.dumps({"bulk_model.provider": "agy"}))
    shown = cli(box, "show").stdout
    assert "WIDENED" in shown and "measured twice" in shown and str(box.machine) in shown
    checked = cli(box, "check")
    assert checked.returncode == 0 and "bulk_model" in checked.stdout and "set-route set read" in checked.stdout


def test_a_kind_without_a_route_exits_non_zero(box):
    box.machine.write_text(use("fix", "glm/glm-5.3"))
    assert cli(box, "resolve", "fix").returncode == 1
    assert cli(box, "show").returncode == 1
