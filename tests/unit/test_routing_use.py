"""Who follows a route: starts, desks, the owner, sessions, verdicts, readers (change work-routing, work-routing-use)."""

import importlib.machinery
import importlib.util
import json
from pathlib import Path

import pytest

from set_orch import bulk_call, routing, rule_refresh
from set_orch.fleet import mandate_delivery, ownerd, provider_record, start_cli
from set_orch.providers import config as providers_config
from set_orch.routing import use
from set_orch.routing.resolver import Candidate, Route

ROOT = Path(__file__).resolve().parents[2]

NEON = Candidate("agy", "gemini-4-neon-high", "high", "agy")
SONNET = Candidate("anthropic", "sonnet", "medium")
OPUS = Candidate("anthropic", "opus", "high")


def route(kind, chosen, **kw):
    return Route(kind, f"what {kind} is for", chosen, "machine", "/m/routing.yaml", **kw)


ROUTES = {"coordinate": route("coordinate", NEON, duties=("Never give a verdict.",)), "hard": route("hard", OPUS),
          "verdict": route("verdict", SONNET), "subagent": route("subagent", SONNET)}


@pytest.fixture
def routed(monkeypatch):
    table = dict(ROUTES)

    def one(kind, project=None, root=None, **_):
        found = table.get(kind)
        if not isinstance(found, Route):
            raise found or routing.RoutingError(f"unknown kind {kind!r}")
        return found

    for place in (use, routing):
        monkeypatch.setattr(place, "resolve", one)
        monkeypatch.setattr(place, "routes", lambda *a, **k: dict(table))
        monkeypatch.setattr(place, "place", lambda cwd: ("shop", "/shop"))
    return table


# -- starts ------------------------------------------------------------------ #

def test_a_start_takes_its_kinds_route_and_nothing_means_coordinate(routed):
    assert use.choose_start("hard", None, None, project=None, root=None) == use.StartChoice(
        "hard", "anthropic", "opus", "high")
    assert use.choose_start(None, None, None, project=None, root=None) == use.StartChoice(
        "coordinate", "agy", "gemini-4-neon-high", "high")


def test_a_named_provider_or_model_wins_over_the_route(routed):
    assert use.choose_start("hard", "glm", None, project=None, root=None) == use.StartChoice("hard", "glm", None, None)
    assert use.choose_start(None, None, "opus", project=None, root=None) == use.StartChoice(None, None, "opus", None)


def test_a_named_provider_does_not_get_past_a_limit():
    for named in (("agy", None), ("glm", "glm-5.3-flash")):
        with pytest.raises(routing.RoutingError, match="verdict limit"):
            use.choose_start("verdict", *named, project=None, root=None)
    assert use.choose_start("verdict", "anthropic", "opus", project=None, root=None).model == "opus"


def test_a_mistyped_kind_is_refused_even_beside_a_provider(routed):
    with pytest.raises(routing.RoutingError, match="harrd"):
        use.choose_start("harrd", "anthropic", None, project=None, root=None)


def test_effort_reaches_a_claude_command_line_once():
    assert ownerd._effort_args("claude", "high", ["claude"]) == ["--effort", "high"]
    assert ownerd._effort_args("claude", "high", ["claude", "--effort", "low"]) == []
    assert ownerd._effort_args("agy", "high", ["agy"]) == []
    assert ownerd._effort_args("claude", None, ["claude"]) == []


def test_kind_and_effort_are_recorded_and_an_older_entry_reads_as_none(tmp_path):
    path = str(tmp_path / "p.json")
    provider_record.record("u", provider="anthropic", model="opus", kind="hard", effort="high", path=path)
    assert {k: provider_record.get("u", path=path)[k] for k in ("kind", "effort")} == {"kind": "hard", "effort": "high"}
    (tmp_path / "p.json").write_text(json.dumps({"agents": {"old": {"provider": "anthropic", "model": "opus"}}}))
    assert provider_record.get("old", path=path)["kind"] is None


def test_an_agent_that_starts_another_has_to_say_what_kind_of_work(monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(start_cli.urllib.request, "urlopen", lambda *a, **k: sent.append(a) or pytest.fail("sent"))
    base = ["w1", "--goal", "g", "--title", "t", "--requested-by", "lead"]
    assert start_cli.main(base) == 2
    assert "--kind" in capsys.readouterr().err and not sent
    body = start_cli.start_body(start_cli._parse_args([*base, "--kind", "hard"]), {"ANTIGRAVITY_AGENT": "1"})
    assert body["kind"] == "hard" and "provider" not in body


# -- what a session is told ---------------------------------------------------- #

def test_the_brief_names_every_kind_and_a_coordinators_duties(routed):
    text = use.brief("/shop", {use.ENV_KIND: "coordinate"})
    assert "coordinate: agy/gemini-4-neon@high" in text and "hard: anthropic/opus@high" in text
    assert "COORDINATOR" in text and "Never give a verdict." in text
    assert "hand out: hard, verdict." in text
    worker = use.brief("/shop", {use.ENV_KIND: "hard"})
    assert "started as `hard`" in worker and "duties" not in worker


def test_the_brief_stays_short(routed):
    routed["coordinate"] = route("coordinate", NEON, duties=tuple(f"duty {i}" for i in range(40)))
    assert len(use.brief("/shop", {use.ENV_KIND: "coordinate"}).splitlines()) == 25


def test_a_broken_configuration_is_said_not_hidden(routed, monkeypatch):
    def broken(*a, **k):
        raise routing.RoutingError("/m/routing.yaml: not valid YAML")
    monkeypatch.setattr(use, "routes", broken)
    text = use.brief("/shop", {})
    assert "NOT AVAILABLE" in text and "/m/routing.yaml" in text


def test_a_hand_started_claude_session_gets_the_routes_and_a_fleet_one_not_twice(routed):
    event = {"hook_event_name": "SessionStart", "cwd": "/shop"}
    told = rule_refresh._with_routes(event, None, {})["hookSpecificOutput"]["additionalContext"]
    assert "hard: anthropic/opus@high" in told
    both = rule_refresh._with_routes(event, rule_refresh._output("SessionStart", "a rule changed"), {})
    assert "a rule changed" in both["hookSpecificOutput"]["additionalContext"]
    assert rule_refresh._with_routes(event, None, {"SET_FLEET_MANDATE": "m-1"}) is None
    assert rule_refresh._with_routes({"hook_event_name": "PostToolUse"}, None, {}) is None


def test_a_fleet_start_without_a_goal_still_gets_its_routes(routed, monkeypatch):
    class Empty:
        def get(self, _):
            return None
    out = mandate_delivery.hook_output({"SET_FLEET_MANDATE": "m-1", use.ENV_KIND: "coordinate"},
                                       json.dumps({"cwd": "/shop"}), Empty())
    assert "COORDINATOR" in json.loads(out)["hookSpecificOutput"]["additionalContext"]


def test_the_committed_rule_is_the_same_everywhere():
    text = (ROOT / "templates/core/rules/model-routing.md").read_text()
    assert text == (ROOT / ".claude/rules/model-routing.md").read_text()
    assert "gemini-4" not in text and "@high" not in text
    for kind in routing.layers()[-1].kinds:
        assert f"`{kind}`" in text


# -- readers and verdicts ------------------------------------------------------- #

def test_a_reader_follows_the_route_and_stops_at_one_it_cannot_run(routed):
    routed["read"] = route("read", NEON, later=(SONNET,))
    assert bulk_call.choice(kind="read") == bulk_call.Choice("agy", "gemini-4-neon-high", "high",
                                                             later="anthropic/sonnet@medium")
    routed["read"] = route("read", Candidate("glm", "glm-5.3", None))
    assert bulk_call.choice(kind="read").provider == "glm"
    routed["read"] = route("read", SONNET)
    got = bulk_call.call_agy("q", reads=False, timeout=1, kind="read", run=lambda *a, **k: pytest.fail("called"))
    assert got.status == "missing" and "anthropic/sonnet@medium" in got.detail


def test_every_reader_stops_when_the_route_is_not_its_to_run(routed, tmp_path, monkeypatch):
    """The finder used to turn "no route I can run" into Neon, and sent session text there."""
    from set_orch import glm_read
    from set_orch.fleet_watchdog import triage
    from set_orch.threads import finder
    routed["bulk"] = routed["read"] = route("read", SONNET)
    never = lambda args, **k: pytest.fail(f"called {args[0]}")  # noqa: E731
    none = lambda key, project=None, default=None: default  # noqa: E731
    assert finder.default_reader(none, tmp_path, run=never)("glm", "x").status == "reader-missing"
    monkeypatch.setattr(triage, "run_glm", lambda *a, **k: pytest.fail("called"))
    assert triage.run_bulk("x", get=none) is None
    monkeypatch.setattr(glm_read, "repo_root", lambda cwd, run=None: "/shop")
    got = glm_read.read("q", cwd="/shop", get=none, run=never, project_of=lambda _: "shop")
    assert got.code == glm_read.EXIT_REFUSED and "anthropic/sonnet@medium" in got.note


def test_a_reader_asks_for_the_route_of_the_project_it_reads(routed, monkeypatch):
    asked = []
    monkeypatch.setattr(routing, "place", lambda cwd: asked.append(cwd) or ("shop", cwd))
    routed["read"] = route("read", SONNET)
    bulk_call.call_agy("q", reads=True, cwd="/elsewhere/shop", timeout=1, kind="read")
    assert asked == ["/elsewhere/shop"]


def verdict_module():
    loader = importlib.machinery.SourceFileLoader("set_verdict_routed", str(ROOT / "bin" / "set-verdict"))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


@pytest.fixture
def verdict(routed, monkeypatch):
    module = verdict_module()
    cfg = providers_config.ProvidersConfig(
        {"anthropic": providers_config.Provider("anthropic", ("sonnet", "opus"), False, None, "sonnet", {}, ())},
        "anthropic", "sonnet", {}, Path("/m/providers.json"))
    monkeypatch.setattr(module, "load_or_legacy", lambda: (cfg, None))
    return module


def test_a_verdict_runs_on_its_route_at_its_effort(verdict, routed):
    routed["verdict"] = route("verdict", OPUS)
    plan, _, argv = verdict.build(["code-reviewer", "look"], {})
    assert plan.model == "opus" and argv[argv.index("--effort") + 1] == "high"
    plan, _, argv = verdict.build(["code-reviewer", "look", "--model", "sonnet"], {})
    assert plan.model == "sonnet" and "--effort" not in argv


def test_a_verdict_is_refused_off_anthropic(verdict, routed):
    routed["verdict"] = route("verdict", NEON)
    with pytest.raises(ValueError, match="agy/gemini-4-neon@high"):
        verdict.build(["code-reviewer", "look"], {})


# -- an owner that was started before routing existed ------------------------------ #

@pytest.mark.parametrize("features,sent", [
    ({"provider-selection", "work-routing"}, {"effort": "high", "kind": "hard"}), ({"provider-selection"}, {})])
def test_an_older_owner_still_starts_the_right_model_and_nothing_false_is_recorded(monkeypatch, caplog, features, sent):
    from set_orch.fleet.owner_client import OwnerClient
    asked = {}
    monkeypatch.setattr(OwnerClient, "health", lambda self: {"features": sorted(features)})
    monkeypatch.setattr(OwnerClient, "request", lambda self, verb, params=None: asked.update(params or {}) or {})
    OwnerClient().start(label="x", cwd="/shop", provider="anthropic", model="opus", effort="high", kind="hard")
    assert asked["env"] == {use.ENV_KIND: "hard"} and asked["model"] == "opus"
    assert {k: asked[k] for k in ("effort", "kind") if k in asked} == sent
    assert ("older than work routing" in caplog.text) is not bool(sent)


# -- the doctor ---------------------------------------------------------------------- #

def test_the_doctor_reports_a_missing_route_an_older_setting_and_a_broken_file(routed, monkeypatch):
    from set_doctor import checks
    monkeypatch.setattr(routing, "legacy_notes", lambda *_: [])
    assert checks.check_routing(None)[0].status == "ok"
    monkeypatch.setattr(routing, "legacy_notes", lambda *_: [("bulk_model.* in x", "set-route set …")])
    assert checks.check_routing(None)[0].status == "warn"
    routed["fix"] = routing.RoutingError("nothing on this machine can do 'fix'")
    failed = checks.check_routing(None)[0]
    assert failed.status == "fail" and "fix" in failed.detail

    def broken(*a, **k):
        raise routing.RoutingError("/m/routing.yaml: not valid YAML")
    monkeypatch.setattr(routing, "routes", broken)
    assert "/m/routing.yaml" in checks.check_routing(None)[0].detail
