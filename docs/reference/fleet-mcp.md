# Fleet tools of the set-core MCP server

Three read-only tools that answer about every registered project, short enough to be read
aloud (at most 2,000 characters). They read the wave boards, the bus, the session records and
git; they write nothing and call no model.

| Tool | Answers |
|---|---|
| `fleet_overview` | every project with a live session or an open board: what it works on, done/open/blocked, live sessions |
| `fleet_project(name)` | one project: what waits, what is blocked, the current wave, what is in progress, the last commits. A part of the name is enough; accents and case are ignored |
| `fleet_waiting` | what waits for you over all projects, oldest first |

Not covered: the owner queue a project publishes through its own status command.

## Claude Code

`set-project init` registers the server; `claude mcp list` shows it as `set-core`.

## Claude Desktop on Linux

Add the server to `~/.config/Claude/claude_desktop_config.json`, next to the entries already
there, then quit Claude Desktop completely and start it again. Claude Desktop does not expand
`~`, so write full paths (`command -v uv` prints the one of `uv`):

```json
{
  "mcpServers": {
    "set-core": {
      "command": "/home/<you>/.local/bin/uv",
      "args": ["--directory", "/path/to/set-core/mcp-server", "run", "python", "set_mcp_server.py"],
      "env": { "PATH": "/home/<you>/.local/bin:/usr/local/bin:/usr/bin:/bin" }
    }
  }
}
```

The `PATH` line matters: without the folder of the `sac` command the bus is not read, and the
answers then say `Not read: bus-owner`.

The server also offers the other set-core tools. `kb_search` and `kb_get` take `project`, any
registered project's name or a part of it; without it they read the current project, which
under Claude Desktop is set-core itself. A project that was never indexed builds its index on
the first search, which can take a minute or more. The worktree tools see only the current
project.
