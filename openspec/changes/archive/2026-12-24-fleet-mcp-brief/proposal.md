## Why

The owner wants to talk about the projects of his fleet during a meeting with an assistant that
reaches set-core only through MCP. The server answers about one project at a time
(`get_team_status`, `list_worktrees`), so "what is waiting for me" or "where is project X" cannot
be answered at all.

## What Changes

- Three read-only MCP tools: `fleet_overview`, `fleet_project(name)`, `fleet_waiting`.
- Each answer is short enough to be spoken from (at most 2,000 characters, most urgent first),
  built from files that already exist, with no model call, in about one second.
- `fleet_project` matches the project name loosely (case and accents ignored, part of the name
  is enough).
- The documentation says how to add the server to Claude Desktop on Linux.

## Capabilities

### New Capabilities
- `fleet-mcp-brief`: spoken-length, read-only answers over the whole fleet through MCP.

### Modified Capabilities
<!-- None: the mcp-server requirements (read-only, file-based state) already cover these tools. -->

## Impact

- `lib/set_orch/fleet/brief.py` (new): collects and formats the three answers.
- `mcp-server/set_mcp_server.py`: registers the three tools.
- `docs/`: the Claude Desktop setup.
- No new dependency, no write, no change to an existing tool.
