"""The `kb_search` / `kb_get` MCP tools.

The MCP server runs under `uv` with fastmcp, which the unit venv does not
carry — so the server module is imported HERE with a stub fastmcp whose
`@mcp.tool` decorator passes functions through. The tool bodies then run for
real: they shell out to `bin/set-kb --json` with `cwd = CLAUDE_PROJECT_DIR`,
and the tests hold them to the contract — hits from the project's own index,
and the engine's error text returned verbatim instead of an empty result."""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import types
from pathlib import Path

from conftest_kb import make_repo, write

SERVER = Path(__file__).resolve().parents[2] / "mcp-server" / "set_mcp_server.py"

BODY = "\n\n" + "word " * 30 + "\n"


def load_server():
    """Import the server module with fastmcp stubbed — the decorator must not
    wrap the function, so the tests call the real body."""
    stub = types.ModuleType("fastmcp")

    class _FakeMCP:
        def __init__(self, name=None):
            self.name = name

        def tool(self, fn=None, **kwargs):
            def deco(f):
                return f

            return deco(fn) if fn is not None else deco

        def resource(self, *args, **kwargs):
            def deco(f):
                return f

            return deco

    stub.FastMCP = _FakeMCP
    saved = sys.modules.get("fastmcp")
    sys.modules["fastmcp"] = stub
    try:
        spec = importlib.util.spec_from_file_location("set_mcp_server_under_test", SERVER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        if saved is not None:
            sys.modules["fastmcp"] = saved
        else:
            del sys.modules["fastmcp"]
    return mod


def indexed_project(tmp_path) -> str:
    from test_kb_cli import run_cli

    root = make_repo(tmp_path, "mcpproj")
    write(root / "notes" / "team.md", "# Team note\n\nmcpword content" + BODY)
    r = run_cli(["search", "mcpword"], cwd=root)  # build the index
    assert r.returncode == 0
    return str(root)


def test_kb_search_returns_hits_from_the_project_index(tmp_path, monkeypatch):
    """AC: WHEN an agent in an initialized project calls kb_search THEN it
    receives the hits from that project's own index, as the JSON contract."""
    root = indexed_project(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", root)
    mod = load_server()
    out = mod.kb_search("mcpword")
    d = json.loads(out)
    assert d["version"] == 1
    assert d["hits"] and d["hits"][0]["path"] == "notes/team.md"


def test_kb_search_error_surfaces_verbatim(tmp_path, monkeypatch):
    """AC: WHEN set-kb fails THEN kb_search returns the error text, not an
    empty hit list."""
    root = make_repo(tmp_path, "broken")
    write(root / "set" / "knowledge" / "kb.json", json.dumps({"language": "xx"}))  # unknown pack
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", root)
    mod = load_server()
    out = mod.kb_search("anything")
    assert "not valid JSON" not in out
    assert "config.language" in out and "available packs" in out, "the engine's own words come through"


def test_kb_search_missing_project_is_not_an_empty_hit_list(tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(plain))
    mod = load_server()
    out = mod.kb_search("anything")
    assert "no project" in out and '"hits"' not in out


def test_project_parameter_searches_and_reads_a_registered_project(tmp_path, monkeypatch):
    """AC: WHEN kb_search names another registered project THEN the hits are
    that project's, and kb_get with the same name reads them."""
    other = indexed_project(tmp_path)
    here = make_repo(tmp_path, "here")
    registry = tmp_path / "projects.json"
    registry.write_text(json.dumps({"projects": {"shop-mcpproj": {"path": other}, "shop-other": {"path": str(here)}, "old-shop": {"path": str(here), "archived": True}, "sub": {"path": str(Path(other) / "notes")}}}))
    monkeypatch.setenv("SET_CORE_REGISTRY", str(registry))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(here))
    mod = load_server()
    page = json.loads(mod.kb_search("mcpword", project="mcpproj"))
    assert page["project"] == "shop-mcpproj"
    hit = page["hits"][0]
    assert hit["path"] == "notes/team.md"
    assert "mcpword content" in mod.kb_get(hit["path"], project="mcpproj")
    assert "no registered project" in mod.kb_search("mcpword", project="nothing")
    ambiguous = mod.kb_get("notes/team.md", project="shop")
    assert "say which one" in ambiguous and "old-shop" not in ambiguous
    assert "not a repository of its own" in mod.kb_search("mcpword", project="sub")


def test_kb_get_accepts_a_hit_path_unchanged(tmp_path, monkeypatch):
    root = indexed_project(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", root)
    mod = load_server()
    hits = json.loads(mod.kb_search("mcpword"))["hits"]
    out = mod.kb_get(hits[0]["path"], section=hits[0]["headingPath"])
    d = json.loads(out)
    assert d["found"] is True and "mcpword content" in d["body"]


def test_kb_get_error_surfaces(tmp_path, monkeypatch):
    root = indexed_project(tmp_path)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", root)
    mod = load_server()
    out = mod.kb_get("notes/absent.md")
    assert "not in the index" in out


def test_b389_no_docket_lifespan_sets_current_server_without_worker(monkeypatch):
    """AC (B-389): _NoDocketFastMCP._docket_lifespan preserves _current_server
    ContextVar without starting Docket or any background worker."""
    import asyncio
    from contextvars import ContextVar

    mod = load_server()
    assert isinstance(mod.mcp, mod._NoDocketFastMCP)

    fake_var = ContextVar("_current_server", default=None)
    deps = types.ModuleType("fastmcp.server.dependencies")
    deps._current_server = fake_var
    srv = types.ModuleType("fastmcp.server")
    srv.dependencies = deps
    pkg = types.ModuleType("fastmcp")
    pkg.server = srv
    monkeypatch.setitem(sys.modules, "fastmcp", pkg)
    monkeypatch.setitem(sys.modules, "fastmcp.server", srv)
    monkeypatch.setitem(sys.modules, "fastmcp.server.dependencies", deps)

    seen_inside = []

    async def _exercise():
        assert fake_var.get() is None
        async with mod.mcp._docket_lifespan():
            ref = fake_var.get()
            seen_inside.append(ref() if ref is not None else None)
        assert fake_var.get() is None

    asyncio.run(_exercise())
    assert seen_inside == [mod.mcp]
    assert getattr(mod.mcp, "_docket", None) is None
    assert getattr(mod.mcp, "_worker", None) is None


def test_b389_no_docket_lifespan_handles_missing_dependencies_module(monkeypatch, caplog):
    """If a future fastmcp removes fastmcp.server.dependencies, lifespan logs a warning and yields."""
    import asyncio
    import logging

    mod = load_server()
    monkeypatch.setitem(sys.modules, "fastmcp.server.dependencies", None)

    entered = []

    async def _exercise():
        async with mod.mcp._docket_lifespan():
            entered.append(True)

    with caplog.at_level(logging.WARNING):
        asyncio.run(_exercise())
    assert entered == [True]
    assert "_current_server unavailable" in caplog.text


def test_b389_real_fastmcp_uses_override_and_leaves_docket_none():
    """Verify against the real mcp-server/.venv fastmcp (skipped when that venv is absent)."""
    import subprocess
    import pytest

    venv_py = SERVER.parent / ".venv" / "bin" / "python"
    if not venv_py.is_file():
        pytest.skip("mcp-server/.venv not installed in this checkout")

    probe = (
        "import asyncio, sys\n"
        f"sys.path.insert(0, {str(SERVER.parent)!r})\n"
        "from fastmcp import Client, FastMCP\n"
        "import set_mcp_server as srv\n"
        "assert '_docket_lifespan' in FastMCP.__dict__, 'FastMCP renamed _docket_lifespan'\n"
        "async def main():\n"
        "    async with Client(srv.mcp) as client:\n"
        "        tools = await client.list_tools()\n"
        "        assert len(tools) >= 12, f'expected >=12 tools, got {len(tools)}'\n"
        "        assert srv.mcp._docket is None and srv.mcp._worker is None\n"
        "asyncio.run(main())\n"
    )
    res = subprocess.run([str(venv_py), "-c", probe], capture_output=True, text=True, timeout=30)
    assert res.returncode == 0, res.stderr or res.stdout
