"""Bridge the `.claude/` project ecosystem and `sac` agent bus into `agy` sessions.

Antigravity CLI (`agy`) natively discovers `~/.gemini/config/` (global `AGENTS.md`,
`mcp_config.json`, `skills.json`, `hooks.json`) and workspace `AGENTS.md` / `.agents/`.
Existing `set-core` and consumer (`aiplus-*`) repositories keep their project instructions,
rules, agent role definitions, and `sac` (`set-agent-comm`) bus wiring under `CLAUDE.md`
and `.claude/`.

This module bridges those project-local assets cleanly at `SessionStart` / `PostToolUse` /
`Stop` via `bin/set-hook-agy-session` without modifying or duplicating files in any project
working tree.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

#: Caps keep injected project instructions bounded while accommodating full
#: family rule sets (measured 2026-12-25: a single family rule file reaches ~44 KB
#: and combined always-on rules reach ~101 KB). Oversized sections are split into
#: separate `systemMessage` steps under `MAX_SYSTEM_MESSAGE_CHARS` (B-440).
MAX_CLAUDE_MD_CHARS = 28_000
MAX_RULES_CHARS = 120_000
MAX_SINGLE_RULE_CHARS = 60_000
MAX_SKILLS_CHARS = 12_000
MAX_SKILL_DESC_CHARS = 240
#: `agy` truncates a single `systemMessage` step around ~48 KB (measured 2026-12-10).
#: Splitting SessionStart injections into chunks under this cap prevents rules,
#: project skills, or agent indices at the tail from being silently cut off.
MAX_SYSTEM_MESSAGE_CHARS = 30_000
HEARTBEAT_MIN_INTERVAL_S = 30.0

_FRONTMATTER_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
_SAC_ENV_RE = re.compile(r"\b(SET_AGENT_NAME|SET_AGENT_ROOM)=([^\s\"';|&]+)")
_SAC_HOOK_RE = re.compile(r"\bsac\b.*\bhook\s+(session-start|stop|heartbeat|watch-guard)\b")
_SAC_LEGACY_HOOK_RE = re.compile(r"hooks/(session-start|stop|heartbeat|watch-guard)\.mjs")


def project_root_of(cwd: Optional[str]) -> Optional[Path]:
    """Walk up from `cwd` to the nearest repo root (`.git` or `.claude`), or `cwd`."""
    if not cwd:
        return None
    start = Path(cwd)
    if not start.is_dir():
        return None
    cur = start.resolve()
    home = Path.home().resolve()
    for parent in (cur, *cur.parents):
        if (parent / ".git").exists() or (parent / ".claude").is_dir():
            return parent
        if parent == home:
            break
    return cur


def _parse_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Extract lightweight YAML frontmatter key -> raw value and the remaining body.

    Handles single-line values, simple YAML lists (`- item`), and folded/literal
    block scalars (`>`, `>-`, `|`, `|-`) used in `SKILL.md` descriptions.
    """
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text
    meta: Dict[str, str] = {}
    current_key: Optional[str] = None
    block_mode = False
    for raw_line in match.group(1).splitlines():
        line = raw_line.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" in line and not line[0].isspace():
            key, val = line.split(":", 1)
            current_key = key.strip().lower()
            raw_val = val.strip()
            if raw_val in (">", ">-", ">+", "|", "|-", "|+"):
                meta[current_key] = ""
                block_mode = True
            else:
                meta[current_key] = raw_val.strip("\"'")
                block_mode = False
        elif current_key and line[0].isspace():
            if not block_mode and stripped.startswith("- "):
                item = stripped[2:].strip().strip("\"'")
                meta[current_key] = f"{meta[current_key]}, {item}" if meta[current_key] else item
            elif block_mode or meta.get(current_key):
                meta[current_key] = f"{meta[current_key]} {stripped}".strip()
            else:
                meta[current_key] = stripped
    return meta, text[match.end():]


def _is_skipped_skill_part(part: str) -> bool:
    return part.startswith(".") or ".bak-" in part


def _collect_project_skills(root: Path) -> List[str]:
    """Build a compact progressive-disclosure index for `<root>/.claude/skills/**/SKILL.md`.

    Global `~/.gemini/config/skills.json` only accepts absolute paths in `agy`
    (`customization.go` rejects both `~/` and workspace-relative paths such as
    `.claude/skills`), and native `skills.json` entries only scan one level deep
    (missing nested groups such as `.claude/skills/set/*`). Indexing project
    skills here bridges them at `SessionStart` without modifying any repository.
    """
    skills_dir = root / ".claude" / "skills"
    if not skills_dir.is_dir():
        return []
    lines: List[str] = []
    used_chars = 0
    for skill_md in sorted(skills_dir.rglob("SKILL.md")):
        try:
            rel_parts = skill_md.relative_to(skills_dir).parts[:-1]
        except ValueError:
            continue
        if not rel_parts or any(_is_skipped_skill_part(p) for p in rel_parts):
            continue
        try:
            raw = skill_md.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        meta, _ = _parse_frontmatter(raw)
        name = meta.get("name") or ":".join(rel_parts)
        desc = " ".join((meta.get("description") or "").split())
        if len(desc) > MAX_SKILL_DESC_CHARS:
            desc = desc[: MAX_SKILL_DESC_CHARS - 1].rstrip() + "…"
        entry = f"- `{name}` (`{skill_md}`): {desc}" if desc else f"- `{name}` (`{skill_md}`)"
        if used_chars + len(entry) + 1 > MAX_SKILLS_CHARS:
            lines.append(f"- [… additional skills under `{skills_dir}` omitted over index budget]")
            break
        lines.append(entry)
        used_chars += len(entry) + 1
    return lines


def validate_global_skills_json(home: Optional[Path] = None) -> List[str]:
    """Return problems in `~/.gemini/config/skills.json` that stop `agy` loading skills.

    Measured 2026-12-10 against `agy` (`customization.go:694`): global
    `skills.json` rejects both `~/` and relative paths (such as `.claude/skills`)
    with `must be an absolute path: path is not absolute`, causing every skill in
    those entries — including symlinked `set-copilot` skills under
    `~/.claude/skills` — to silently disappear from the session.
    """
    cfg_path = (home or Path.home()) / ".gemini" / "config" / "skills.json"
    if not cfg_path.is_file():
        return []
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"{cfg_path}: could not parse JSON ({type(exc).__name__})"]
    if not isinstance(data, dict):
        return [f"{cfg_path}: root must be a JSON object"]

    issues: List[str] = []
    for section in ("entries", "inherits"):
        items = data.get(section)
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_path = item.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                issues.append(f"{cfg_path}: `{section}` item has empty `path`")
                continue
            if not raw_path.startswith("/"):
                issues.append(
                    f"{cfg_path}: `{section}` path {raw_path!r} is not absolute — "
                    "`agy` rejects `~/` and relative paths in global `skills.json`"
                )
            elif not Path(raw_path).exists():
                issues.append(f"{cfg_path}: `{section}` path {raw_path!r} does not exist")
    return issues


def _latest_aiplus_devkit(home: Optional[Path] = None) -> Optional[Path]:
    cache = (home or Path.home()) / ".claude" / "plugins" / "cache" / "aiplus-devkit" / "aiplus-devkit"
    if not cache.is_dir():
        return None
    candidates = [p for p in cache.iterdir() if p.is_dir() and not p.name.startswith(".")]
    if not candidates:
        return None

    def _ver_key(p: Path):
        return [int(x) if x.isdigit() else x for x in p.name.split(".")]

    candidates.sort(key=_ver_key)
    return candidates[-1]


def _is_aiplus_project(root: Path) -> bool:
    rules_dir = root / ".claude" / "rules"
    if rules_dir.is_dir() and any(rules_dir.glob("aiplus-*.md")):
        return True
    return "aiplus" in root.name.lower() or "ai-plus" in root.name.lower()


def _collect_sections(
    cwd: Optional[str],
    *,
    home: Optional[Path] = None,
) -> Optional[Tuple[str, List[str]]]:
    root = project_root_of(cwd)
    if root is None:
        return None
    # Never inject `~/.claude` as a "project" when launched in `$HOME` itself:
    # `~/.gemini/config/AGENTS.md` already symlinks `~/.claude/CLAUDE.md`.
    resolved_home = (home or Path.home()).resolve()
    if root.resolve() == resolved_home:
        return None

    sections: List[str] = []

    # 1. Project CLAUDE.md (unless native AGENTS.md / GEMINI.md already covers this root)
    claude_md = root / "CLAUDE.md"
    has_native = (root / "AGENTS.md").is_file() or (root / "GEMINI.md").is_file()
    if claude_md.is_file() and not has_native:
        try:
            text = claude_md.read_text(encoding="utf-8", errors="replace").strip()
        except OSError:
            text = ""
        if text:
            if len(text) > MAX_CLAUDE_MD_CHARS:
                text = (
                    text[:MAX_CLAUDE_MD_CHARS].rstrip()
                    + f"\n\n[... truncated at {MAX_CLAUDE_MD_CHARS} chars; read {claude_md} for the rest ...]"
                )
            sections.append(f"## Project instructions (`{claude_md}`)\n\n{text}")

    # 2. Project .claude/rules/**/*.md (always-on inline, path-scoped as pointers)
    rules_dir = root / ".claude" / "rules"
    if rules_dir.is_dir():
        always_on: List[str] = []
        scoped_index: List[str] = []
        used_chars = 0
        for path in sorted(rules_dir.rglob("*.md")):
            try:
                raw = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            meta, body = _parse_frontmatter(raw)
            rel = str(path.relative_to(root))
            scope = meta.get("paths") or meta.get("globs")
            if scope:
                scoped_index.append(f"- `{rel}` (read when touching: {scope})")
                continue
            body = body.strip()
            if not body:
                continue
            if used_chars + min(len(body), MAX_SINGLE_RULE_CHARS) > MAX_RULES_CHARS:
                scoped_index.append(f"- `{rel}` (always-on rule; read file on demand — over inline budget)")
                continue
            snippet = body
            if len(snippet) > MAX_SINGLE_RULE_CHARS:
                snippet = (
                    snippet[:MAX_SINGLE_RULE_CHARS].rstrip()
                    + f"\n[... truncated; read `{rel}` for full rule ...]"
                )
            always_on.append(f"### Rule: `{rel}`\n\n{snippet}")
            used_chars += len(snippet)
        if always_on:
            # Group always-on rules so each chunk stays under MAX_SYSTEM_MESSAGE_CHARS
            chunk: List[str] = []
            chunk_len = 0
            for rule_block in always_on:
                if chunk and chunk_len + len(rule_block) + 2 > MAX_SYSTEM_MESSAGE_CHARS - 200:
                    sections.append("## Project rules (`.claude/rules/`)\n\n" + "\n\n".join(chunk))
                    chunk = []
                    chunk_len = 0
                chunk.append(rule_block)
                chunk_len += len(rule_block) + 2
            if chunk:
                sections.append("## Project rules (`.claude/rules/`)\n\n" + "\n\n".join(chunk))
        if scoped_index:
            sections.append(
                "## Scoped / additional project rules (read with `read_file` when relevant)\n"
                + "\n".join(scoped_index)
            )

    # 3. Project skills (.claude/skills/**/SKILL.md) progressive-disclosure index
    skill_lines = _collect_project_skills(root)
    if skill_lines:
        sections.append(
            "## Project skills (`.claude/skills/` — read `SKILL.md` with `read_file` when relevant)\n"
            + "\n".join(skill_lines)
        )

    # 4. Project agents & aiplus-devkit agents pointer index
    agent_lines: List[str] = []
    proj_agents = root / ".claude" / "agents"
    if proj_agents.is_dir():
        names = sorted(p.stem for p in proj_agents.glob("*.md"))
        if names:
            agent_lines.append(f"- Project agents (`{proj_agents}`): {', '.join(names)}")
    if _is_aiplus_project(root):
        devkit = _latest_aiplus_devkit(home=home)
        if devkit is not None and (devkit / "agents").is_dir():
            names = sorted(p.stem for p in (devkit / "agents").glob("*.md"))
            if names:
                agent_lines.append(f"- aiplus-devkit agents (`{devkit / 'agents'}`): {', '.join(names)}")
    if agent_lines:
        sections.append("## Available agent definitions\n" + "\n".join(agent_lines))

    if not sections:
        return None
    header = (
        f"[set-core .claude ecosystem bridge — project `{root.name}` at `{root}`]\n"
        "The rules, instructions, and project skills below come from this repository's `.claude/` "
        "configuration and apply to this session. Global skills are natively loaded via "
        "`~/.gemini/config/skills.json` (absolute paths), and `set-core` (`kb_search`), "
        "`agent-comm`, and `devauth` MCP tools are available globally."
    )
    return header, sections


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _slice_by_utf8_bytes(text: str, limit: int) -> List[str]:
    """Slice a single string into non-empty chunks each at most `limit` UTF-8 bytes."""
    if _utf8_len(text) <= limit:
        return [text] if text else []
    out: List[str] = []
    buf: List[str] = []
    used = 0
    for ch in text:
        ch_bytes = len(ch.encode("utf-8"))
        if buf and used + ch_bytes > limit:
            out.append("".join(buf))
            buf = [ch]
            used = ch_bytes
        else:
            buf.append(ch)
            used += ch_bytes
    if buf:
        out.append("".join(buf))
    return out


def _split_oversized_section(section: str, max_chars: int) -> List[str]:
    """Split a section that exceeds `max_chars` (UTF-8 bytes) cleanly on line boundaries (B-440).

    `agy` truncates a single `systemMessage` around ~48 KB (bytes), so bounding each chunk by
    UTF-8 byte length (which also bounds character count) prevents multi-byte text from
    exceeding the transport ceiling.
    """
    limit = max(1, int(max_chars))
    if _utf8_len(section) <= limit:
        return [section]
    chunks: List[str] = []
    buf: List[str] = []
    buf_bytes = 0
    for line in section.splitlines(keepends=True):
        line_bytes = _utf8_len(line)
        if line_bytes > limit:
            if buf:
                chunks.append("".join(buf).rstrip("\n"))
                buf = []
                buf_bytes = 0
            pieces = _slice_by_utf8_bytes(line, limit)
            for idx, piece in enumerate(pieces):
                chunks.append(piece.rstrip("\n") if idx == len(pieces) - 1 else piece)
            continue
        if buf and buf_bytes + line_bytes > limit:
            chunks.append("".join(buf).rstrip("\n"))
            buf = [line]
            buf_bytes = line_bytes
        else:
            buf.append(line)
            buf_bytes += line_bytes
    if buf:
        chunks.append("".join(buf).rstrip("\n"))
    return [c for c in chunks if c]


def collect_claude_messages(
    cwd: Optional[str],
    *,
    home: Optional[Path] = None,
    max_chars: int = MAX_SYSTEM_MESSAGE_CHARS,
) -> List[str]:
    """Assemble project `.claude` context split into `systemMessage` chunks under `max_chars` bytes.

    `agy` truncates a single `SessionStart` `systemMessage` at ~48 KB; splitting
    into bounded steps keeps every section — especially large always-on rules,
    project skills, and agent definitions — intact.
    """
    collected = _collect_sections(cwd, home=home)
    if collected is None:
        return []
    header, sections = collected
    limit = max(1, int(max_chars))
    pieces: List[str] = []
    for sec in sections:
        pieces.extend(_split_oversized_section(sec, limit))
    messages: List[str] = []
    if _utf8_len(header) > limit:
        messages.extend(_split_oversized_section(header, limit))
        current = ""
    else:
        current = header
    for piece in pieces:
        if not current:
            current = piece
            continue
        candidate = f"{current}\n\n{piece}"
        if _utf8_len(candidate) > limit:
            messages.append(current)
            current = piece
        else:
            current = candidate
    if current:
        messages.append(current)
    return messages


def collect_claude_context(
    cwd: Optional[str],
    *,
    home: Optional[Path] = None,
) -> Optional[str]:
    """Assemble project `CLAUDE.md`, `.claude/rules/`, `.claude/skills/`, and agent pointers.

    Returns None when the project has no `.claude` assets to bridge (or when `cwd` is
    invalid). Skips `CLAUDE.md` when a native `AGENTS.md` or `GEMINI.md` already exists
    at the project root so instructions are never loaded twice.
    """
    collected = _collect_sections(cwd, home=home)
    if collected is None:
        return None
    header, sections = collected
    return header + "\n\n" + "\n\n".join(sections)


def _hooks_commands_from_file(path: Path) -> List[str]:
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        return []
    commands: List[str] = []
    for groups in hooks.values():
        if not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            for h in group.get("hooks") or []:
                if isinstance(h, dict) and isinstance(h.get("command"), str):
                    commands.append(h["command"])
    return commands


def _settings_commands(root: Path) -> List[str]:
    commands: List[str] = []
    resolved_root = root.resolve()
    roots: List[Path] = [resolved_root]
    main_root = _worktree_main_root(resolved_root)
    if main_root is not None and main_root != resolved_root:
        roots.append(main_root)
    for base in roots:
        for name in ("settings.json", "settings.local.json"):
            commands.extend(_hooks_commands_from_file(base / ".claude" / name))
    return commands


def _is_sac_hook_command(cmd: str) -> bool:
    if _SAC_HOOK_RE.search(cmd):
        return True
    return "set-agent-comm" in cmd and bool(_SAC_LEGACY_HOOK_RE.search(cmd))


def _worktree_main_root(root: Path) -> Optional[Path]:
    """If `root` is a git worktree (`.git` file pointing into `<main>/.git/worktrees/<name>`),
    return `<main>`. Otherwise `None`."""
    git_marker = root / ".git"
    if not git_marker.is_file():
        return None
    try:
        first = git_marker.read_text(encoding="utf-8", errors="replace").splitlines()[0].strip()
    except (OSError, IndexError):
        return None
    if not first.startswith("gitdir:"):
        return None
    raw = first.split(":", 1)[1].strip()
    if not raw:
        return None
    gitdir = Path(raw)
    if not gitdir.is_absolute():
        gitdir = (root / gitdir).resolve()
    else:
        gitdir = gitdir.resolve()
    if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
        return gitdir.parent.parent.parent.resolve()
    return None


def _enabled_plugins_map(paths: Sequence[Path]) -> Optional[Dict[str, bool]]:
    """Merge `enabledPlugins` from settings files in order; `None` if an existing file is unreadable."""
    merged: Dict[str, bool] = {}
    for path in paths:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("agy ecosystem: unreadable settings %s (%s); skipping plugin enrollment",
                           path.name, type(exc).__name__)
            return None
        enabled = data.get("enabledPlugins") if isinstance(data, dict) else None
        if isinstance(enabled, dict):
            for key, val in enabled.items():
                if isinstance(key, str) and isinstance(val, bool):
                    merged[key] = val
    return merged


def _plugin_hook_commands(root: Path, *, claude_dir: Optional[Path] = None) -> List[str]:
    """Hook commands shipped by Claude plugins installed for `root` (or at user scope)."""
    cfg_dir = (
        claude_dir
        if claude_dir is not None
        else (
            Path(os.environ["CLAUDE_CONFIG_DIR"])
            if os.environ.get("CLAUDE_CONFIG_DIR")
            else Path.home() / ".claude"
        )
    )
    installed_path = cfg_dir / "plugins" / "installed_plugins.json"
    if not installed_path.is_file():
        return []
    try:
        installed = json.loads(installed_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("agy ecosystem: unreadable installed_plugins.json (%s)", type(exc).__name__)
        return []
    plugins = installed.get("plugins") if isinstance(installed, dict) else None
    if not isinstance(plugins, dict):
        return []

    resolved_root = root.resolve()
    main_root = _worktree_main_root(resolved_root)
    matching_roots = {resolved_root}
    if main_root is not None:
        matching_roots.add(main_root)

    user_enabled = _enabled_plugins_map([cfg_dir / "settings.json"])
    if user_enabled is None:
        return []
    proj_settings: List[Path] = []
    if main_root is not None and main_root != resolved_root:
        proj_settings.extend([
            main_root / ".claude" / "settings.json",
            main_root / ".claude" / "settings.local.json",
        ])
    proj_settings.extend([
        resolved_root / ".claude" / "settings.json",
        resolved_root / ".claude" / "settings.local.json",
    ])
    project_enabled = _enabled_plugins_map(proj_settings)
    if project_enabled is None:
        return []

    commands: List[str] = []
    for plugin_key, entries in plugins.items():
        if project_enabled.get(plugin_key) is False:
            continue
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            scope = entry.get("scope")
            if scope == "user":
                if user_enabled.get(plugin_key) is False and project_enabled.get(plugin_key) is not True:
                    continue
            else:
                proj_path = entry.get("projectPath")
                if not isinstance(proj_path, str) or not proj_path:
                    continue
                try:
                    entry_root = Path(proj_path).resolve()
                except OSError:
                    continue
                if entry_root not in matching_roots:
                    continue
            install_path = entry.get("installPath")
            if not isinstance(install_path, str) or not install_path:
                continue
            commands.extend(_hooks_commands_from_file(Path(install_path) / "hooks" / "hooks.json"))
    return commands


def sac_bus_env(root: Optional[Path], *, claude_dir: Optional[Path] = None) -> Optional[Dict[str, str]]:
    """Return `SET_AGENT_NAME`/`SET_AGENT_ROOM` overrides for a bus-enrolled project, or `None`.

    Returns `{}` (empty dict, NOT `None`) when the project wires portable `sac hook` lines
    without explicit env vars — either in `.claude/settings*.json` or through an installed
    Claude plugin (`installed_plugins.json`) — so `sac` derives the project name from `cwd`
    (B-430). Returns `None` only when no `sac` hook is wired for the project.
    """
    if root is None:
        return None
    found: Dict[str, str] = {}
    wired = False
    for cmd in _settings_commands(root):
        if _is_sac_hook_command(cmd):
            wired = True
        if "sac" in cmd:
            for key, val in _SAC_ENV_RE.findall(cmd):
                found.setdefault(key, val)
                wired = True
    if wired:
        return found
    for cmd in _plugin_hook_commands(root, claude_dir=claude_dir):
        if _is_sac_hook_command(cmd):
            wired = True
            for key, val in _SAC_ENV_RE.findall(cmd):
                found.setdefault(key, val)
    return found if wired else None


def _invoke_sac_hook(
    hook_name: str,
    *,
    session_id: Optional[str],
    cwd: Optional[str],
    owner_pid: Optional[int] = None,
    extra_payload: Optional[Dict[str, Any]] = None,
    extra_env: Optional[Dict[str, str]] = None,
    root: Optional[Path] = None,
    claude_dir: Optional[Path] = None,
    timeout: float = 8.0,
) -> Optional[Dict[str, Any]]:
    """Invoke `sac hook <hook_name>` if the project uses `sac`; return parsed JSON dict if any.

    Sets `CLAUDE_CODE_SESSION_ID` (required by `sac hook heartbeat`, which reads the session
    from env rather than stdin) and `SET_AGENT_OWNER_PID` when `owner_pid` is known (required
    by `set-agent-comm`'s `ownerPid()`, which only recognises `claude` ancestors otherwise and
    would record the exiting hook PID, marking the seat `gone` immediately — B-430).
    """
    if not session_id or not cwd:
        return None
    proj_root = root or project_root_of(cwd)
    bus_env = sac_bus_env(proj_root, claude_dir=claude_dir)
    if bus_env is None:
        return None
    sac_bin = shutil.which("sac") or str(Path.home() / ".local" / "bin" / "sac")
    if not os.access(sac_bin, os.X_OK):
        logger.warning("agy ecosystem: `sac` binary not found or not executable; skipping `sac hook %s`", hook_name)
        return None
    env = {
        k: v for k, v in os.environ.items()
        if k not in ("SET_AGENT_NAME", "SET_AGENT_ROOM", "CLAUDE_CODE_MESSAGING_SOCKET")
    }
    env.update(bus_env)
    if extra_env:
        env.update(extra_env)
    env["CLAUDE_CODE_SESSION_ID"] = session_id
    env["SET_AGENT_OWNER_PID"] = str(owner_pid) if (owner_pid is not None and owner_pid > 0) else "0"
    if proj_root is not None:
        env["CLAUDE_PROJECT_DIR"] = str(proj_root)
    body: Dict[str, Any] = {"session_id": session_id, "cwd": cwd}
    if extra_payload:
        body.update(extra_payload)
    payload = json.dumps(body)
    try:
        proc = subprocess.run(
            [sac_bin, "hook", hook_name],
            input=payload,
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("agy ecosystem: `sac hook %s` failed (%s)", hook_name, type(exc).__name__)
        return None
    if proc.returncode != 0:
        logger.warning("agy ecosystem: `sac hook %s` exited %d", hook_name, proc.returncode)
        return None
    if not proc.stdout.strip():
        return None
    try:
        data = json.loads(proc.stdout)
    except ValueError:
        logger.warning("agy ecosystem: `sac hook %s` emitted invalid JSON", hook_name)
        return None
    return data if isinstance(data, dict) else None


#: Children of `agy` younger than it by this much are commands it started; the MCP servers come up
#: with it (measured 2026-12-28 on ten live sessions: within one second).
_STARTUP_S = 30.0


def background_commands(pid: int, proc_root: str = "/proc") -> Optional[List[str]]:
    """The command lines an `agy` process is running now, or None when it cannot be read.

    Its session record has no word for it: a turn that ended on a running command reads `idle`.
    """
    def stat(p: str) -> List[str]:
        return Path(proc_root, p, "stat").read_text(errors="replace").rsplit(")", 1)[1].split()

    found: List[str] = []
    try:
        born = int(stat(str(pid))[19])
        hz = os.sysconf("SC_CLK_TCK")
        for entry in os.listdir(proc_root):
            if not entry.isdigit():
                continue
            try:
                fields = stat(entry)
                if int(fields[1]) != pid or (int(fields[19]) - born) / hz < _STARTUP_S:
                    continue
                argv = Path(proc_root, entry, "cmdline").read_bytes().replace(b"\0", b" ")
            except (OSError, IndexError, ValueError):
                continue
            found.append(argv.decode("utf-8", "replace").strip())
    except (OSError, IndexError, ValueError):
        return None
    return found


def run_sac_hook(
    hook_name: str,
    *,
    session_id: Optional[str],
    cwd: Optional[str],
    owner_pid: Optional[int] = None,
    root: Optional[Path] = None,
    claude_dir: Optional[Path] = None,
    timeout: float = 8.0,
) -> Optional[str]:
    """Invoke `sac hook <hook_name>` if the project uses `sac`; return additionalContext if any."""
    data = _invoke_sac_hook(
        hook_name,
        session_id=session_id,
        cwd=cwd,
        owner_pid=owner_pid,
        root=root,
        claude_dir=claude_dir,
        timeout=timeout,
    )
    if isinstance(data, dict):
        specific = data.get("hookSpecificOutput")
        if isinstance(specific, dict) and isinstance(specific.get("additionalContext"), str):
            return specific["additionalContext"].strip() or None
    return None


def run_sac_stop(
    *,
    session_id: Optional[str],
    cwd: Optional[str],
    owner_pid: Optional[int] = None,
    last_assistant_message: Optional[str] = None,
    root: Optional[Path] = None,
    claude_dir: Optional[Path] = None,
    timeout: float = 8.5,
) -> Optional[Dict[str, str]]:
    """Invoke `sac hook stop` and translate a block decision to `agy`'s `Stop` contract (B-433).

    `sac hook stop` emits `{"decision": "block", "reason": "..."}` (Claude Code shape).
    `agy`'s strict protojson `Stop` hook honours `{"decision": "continue", "reason": "..."}`
    to keep the agent in the loop and inject `reason` as a system message.
    """
    extra_payload: Dict[str, Any] = {}
    if isinstance(last_assistant_message, str) and last_assistant_message:
        extra_payload["last_assistant_message"] = last_assistant_message
    # Disable letterbox model weighing on this synchronous Stop path: stop.mjs weighs rooms
    # sequentially AFTER marking each room's nudge spent, so two slow rooms can exceed our
    # subprocess timeout and agy's 10 s hook timeout, silently losing the spent nudges (B-433).
    extra_env = {"SET_AGENT_TRIAGE": "off"}
    data = _invoke_sac_hook(
        "stop",
        session_id=session_id,
        cwd=cwd,
        owner_pid=owner_pid,
        extra_payload=extra_payload or None,
        extra_env=extra_env,
        root=root,
        claude_dir=claude_dir,
        timeout=timeout,
    )
    if not isinstance(data, dict) or data.get("decision") != "block":
        return None
    result: Dict[str, str] = {"decision": "continue"}
    reason = data.get("reason")
    if isinstance(reason, str) and reason.strip():
        result["reason"] = reason.strip()
    return result


def should_send_heartbeat(record_dir: Path, pid: int, now: Optional[float] = None) -> bool:
    """Rate-limit `sac hook heartbeat` to once per HEARTBEAT_MIN_INTERVAL_S per PID."""
    stamp_file = record_dir / f".hb-{pid}"
    t = time.time() if now is None else now
    try:
        if stamp_file.exists() and (t - stamp_file.stat().st_mtime) < HEARTBEAT_MIN_INTERVAL_S:
            return False
        record_dir.mkdir(parents=True, exist_ok=True)
        stamp_file.touch()
        return True
    except OSError:
        return False


_AGY_ARM_TOOL_MAP = {
    "write_file": "Write",
    "edit_file": "Edit",
    "replace_file_content": "Edit",
    "multi_replace_file_content": "MultiEdit",
    "run_command": "Bash",
}
_FIRELOCK_MAX_AGE_MS = 900_000
_CLEARED_FROM_MAX_AGE_MS = 900_000


def _resolve_handoff_cmd(
    root: Optional[Path],
    *,
    hook_name: str,
    local_filename: str,
    require_snippet: Optional[str] = None,
) -> Optional[List[str]]:
    """Locate the node script or `set-claude-handoff` CLI for a handoff hook."""
    local = (root / ".claude" / "hooks" / local_filename) if root else None
    pkg_bin = shutil.which("set-claude-handoff") or str(Path.home() / ".local" / "bin" / "set-claude-handoff")
    has_pkg = os.access(pkg_bin, os.X_OK)

    if local and local.is_file():
        if require_snippet is None:
            return ["node", str(local)]
        try:
            if require_snippet in local.read_text(encoding="utf-8", errors="replace"):
                return ["node", str(local)]
        except OSError:
            pass
        if has_pkg:
            return [pkg_bin, "hook", hook_name]
        return ["node", str(local)]

    if has_pkg:
        return [pkg_bin, "hook", hook_name]
    return None


def _extract_additional_context(stdout: str) -> Optional[str]:
    if not stdout or not stdout.strip():
        return None
    try:
        data = json.loads(stdout)
    except ValueError:
        return None
    if isinstance(data, dict):
        specific = data.get("hookSpecificOutput")
        if isinstance(specific, dict) and isinstance(specific.get("additionalContext"), str):
            return specific["additionalContext"].strip() or None
    return None


def run_handoff_arm(
    payload: Dict[str, Any],
    *,
    cwd: Optional[str],
    root: Optional[Path] = None,
    timeout: float = 8.0,
) -> Optional[str]:
    """Arm `.set/handoff/.written-<session8>` when an `agy` tool writes a handoff sheet.

    Translates `agy`'s camelCase `PostToolUse` payload into Claude Code's `handoff-arm.mjs`
    shape so both upgraded and existing project-local copies of `handoff-arm.mjs` work.
    Fast-paths out with zero subprocesses unless the target path or shell command mentions
    `.set/handoff/`. Returns any warning `additionalContext` emitted by `handoff-arm.mjs`.
    """
    session_id = str(payload.get("conversationId") or "")
    if not session_id or not cwd:
        return None
    tc = payload.get("toolCall")
    if not isinstance(tc, dict):
        return None
    raw_name = str(tc.get("name") or "")
    claude_tool = _AGY_ARM_TOOL_MAP.get(raw_name)
    if not claude_tool:
        return None
    args = tc.get("args") if isinstance(tc.get("args"), dict) else {}
    if claude_tool == "Bash":
        command = str(args.get("CommandLine") or args.get("command") or "")
        if ".set/handoff/" not in command:
            return None
        tool_input = {"command": command}
    else:
        file_path = str(
            args.get("Path")
            or args.get("TargetFile")
            or args.get("path")
            or args.get("file_path")
            or ""
        )
        if ".set/handoff/" not in file_path:
            return None
        tool_input = {"file_path": file_path}

    proj_root = root or project_root_of(cwd)
    cmd = _resolve_handoff_cmd(proj_root, hook_name="arm", local_filename="handoff-arm.mjs")
    if not cmd:
        return None

    claude_payload = {
        "session_id": session_id,
        "cwd": cwd,
        "tool_name": claude_tool,
        "tool_input": tool_input,
    }
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(claude_payload),
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return _extract_additional_context(proc.stdout)


def find_clear_predecessor(
    *,
    pid: Optional[int],
    session_id: str,
    cwd: Optional[str],
    existing_record: Optional[Dict[str, Any]],
    now_ms: Optional[int] = None,
) -> Optional[str]:
    """Return the cleared predecessor session ID when this `SessionStart` follows `/clear`.

    Covers both automatic clears (watcher's `.firelock-<pid>`) and manual `/clear`
    (statusline's `clearedFrom` or an existing same-PID same-cwd record holding the
    previous `sessionId`). Returns `None` on a fresh `agy` startup so unrelated sessions
    never inherit another thread's handoff.
    """
    if not session_id:
        return None
    now = int(time.time() * 1000) if now_ms is None else now_ms

    # 1. Explicit `clearedFrom` written by `set-agy-statusline` when `/clear` reset context to 0.
    if isinstance(existing_record, dict):
        rec_cwd = existing_record.get("cwd")
        same_cwd = not cwd or not rec_cwd or Path(rec_cwd) == Path(cwd)
        cleared_from = existing_record.get("clearedFrom")
        cleared_at = existing_record.get("clearedAt")
        if (
            same_cwd
            and isinstance(cleared_from, str)
            and cleared_from
            and cleared_from != session_id
            and (
                not isinstance(cleared_at, (int, float))
                or (now - cleared_at) <= _CLEARED_FROM_MAX_AGE_MS
            )
        ):
            return cleared_from

        # 2. Same live PID, same cwd, different previous sessionId (fast `/clear` before statusline ran).
        prev_sid = existing_record.get("sessionId")
        updated_at = existing_record.get("updatedAt")
        if (
            same_cwd
            and isinstance(prev_sid, str)
            and prev_sid
            and prev_sid != session_id
            and isinstance(updated_at, (int, float))
            and (now - updated_at) <= 24 * 3600 * 1000
        ):
            return prev_sid

    # 3. Watcher's `.firelock-<pid>` in `<cwd>/.set/handoff` (automatic `/clear`).
    if pid is not None and cwd:
        lock_path = Path(cwd) / ".set" / "handoff" / f".firelock-{pid}"
        if lock_path.is_file():
            try:
                lock = json.loads(lock_path.read_text(encoding="utf-8"))
                sid = str(lock.get("sid") or "")
                at = lock.get("at")
                if sid and sid != session_id and isinstance(at, (int, float)) and (now - at) < _FIRELOCK_MAX_AGE_MS:
                    return sid
            except (OSError, ValueError):
                pass
    return None


def run_handoff_reinject(
    *,
    session_id: Optional[str],
    prev_session_id: Optional[str],
    cwd: Optional[str],
    root: Optional[Path] = None,
    timeout: float = 10.0,
) -> Optional[str]:
    """Reload the cleared session's handoff for `agy` `SessionStart` injection."""
    if not session_id or not prev_session_id or not cwd or session_id == prev_session_id:
        return None
    proj_root = root or project_root_of(cwd)
    cmd = _resolve_handoff_cmd(
        proj_root,
        hook_name="reinject",
        local_filename="handoff-reinject-clear.mjs",
        require_snippet="prev_session_id",
    )
    if not cmd:
        return None
    payload = {
        "source": "clear",
        "session_id": session_id,
        "prev_session_id": prev_session_id,
        "cwd": cwd,
    }
    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(payload),
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return _extract_additional_context(proc.stdout)
