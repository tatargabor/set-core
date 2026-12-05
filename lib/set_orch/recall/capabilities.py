"""The machine capability map (recall-delivery, design D1–D3).

``capabilities.yaml`` lives in the set-core config dir beside the role file and the registry.
It names the operator's own tools, some of them private, so it is never committed anywhere and
set-core ships only an empty example (``templates/capabilities.example.yaml``).

Shape::

    version: 1
    capabilities:
      - need: signing in to a test account, a password or a one-time code
        use: the login tool (MCP `devauth_run`)
        how: one line — the call, or which steps stay the owner's
        keywords: [password, sign in, login, MFA]
        projects: [only-these]      # optional; default every project

The file is appended to by ``set-recall accept --capability`` (``append_entry``), which writes
text at the end and never rewrites what the operator wrote.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

FILE_NAME = "capabilities.yaml"
REQUIRED = ("need", "use")
OPTIONAL = ("how", "keywords", "projects")
#: Above this many entries `--check` warns: the map is a list of tools, not a manual.
MAX_ENTRIES = 30

HEADER = """# Machine capability map — machine-local, NEVER commit it (it names private tools).
# `set-project roles` renders it into every project's generated .claude/rules/project-role.md,
# so every session on this machine knows which tool to use before handing a step to the owner.
# One entry = one tool. Keep `how` to one line; the procedure belongs in the tool's own docs.
version: 1
capabilities:
"""


class MapError(ValueError):
    """The map file exists but cannot be used. The message names the entry and the key."""


@dataclass
class Capability:
    need: str
    use: str
    how: str = ""
    keywords: List[str] = field(default_factory=list)
    projects: List[str] = field(default_factory=list)
    index: int = 0

    def applies_to(self, project: str) -> bool:
        return not self.projects or project in self.projects


def map_path(env: Optional[dict] = None) -> Path:
    from set_kb.lifecycle import config_dir  # the one config-dir resolver (B-175)

    return Path(config_dir(env)) / FILE_NAME


def fold(text: str) -> str:
    """Lower-case, diacritics removed, whitespace collapsed: the form every matcher compares."""
    norm = unicodedata.normalize("NFKD", str(text or ""))
    norm = "".join(c for c in norm if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", norm).strip().lower()


def _str_list(value, where: str) -> List[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    if isinstance(value, list) and all(isinstance(x, str) for x in value):
        return list(value)
    raise MapError(f"{where}: expected a list of strings")


def parse(data) -> List[Capability]:
    """Entries from loaded YAML. Raises MapError naming the entry index and the key."""
    if data is None:
        return []
    if not isinstance(data, dict):
        raise MapError("capabilities.yaml: expected a mapping with a 'capabilities' list")
    items = data.get("capabilities")
    if items is None:
        return []
    if not isinstance(items, list):
        raise MapError("capabilities: expected a list")
    out: List[Capability] = []
    for i, item in enumerate(items):
        where = f"capabilities[{i}]"
        if not isinstance(item, dict):
            raise MapError(f"{where}: expected a mapping with 'need' and 'use'")
        for key in REQUIRED:
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise MapError(f"{where}.{key}: missing (each entry needs 'need' and 'use')")
        unknown = sorted(set(item) - set(REQUIRED) - set(OPTIONAL))
        if unknown:
            raise MapError(f"{where}: unknown key(s) {', '.join(unknown)} (allowed: {', '.join(REQUIRED + OPTIONAL)})")
        how = item.get("how") or ""
        if not isinstance(how, str):
            raise MapError(f"{where}.how: expected one line of text")
        out.append(Capability(need=item["need"].strip(), use=item["use"].strip(), how=how.strip(),
                              keywords=_str_list(item.get("keywords"), f"{where}.keywords"),
                              projects=_str_list(item.get("projects"), f"{where}.projects"), index=i))
    return out


def load(path: Optional[Path] = None) -> List[Capability]:
    """The map's entries; [] when the file is absent. An unreadable or invalid file RAISES —
    silently treating it as empty would hide every entry from every session."""
    path = path or map_path()
    if not path.is_file():
        return []
    import yaml

    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise MapError(f"{path}: unreadable ({type(e).__name__}: {e})") from None
    return parse(data)


def load_or_warn(path: Optional[Path] = None) -> List[Capability]:
    """For hooks and renderers that must not fail: an invalid map logs a warning and reads empty."""
    try:
        return load(path)
    except MapError as e:
        logger.warning("capability map not used: %s", e)
        return []


def check(path: Optional[Path] = None) -> tuple:
    """(state, sentences) for `set-project roles --check`: state is absent | valid | invalid."""
    path = path or map_path()
    if not path.is_file():
        return "absent", [f"no capability map ({path}) — the role rules carry no capability section"]
    try:
        caps = load(path)
    except MapError as e:
        return "invalid", [str(e)]
    notes = [f"capability map {path}: {len(caps)} entr{'y' if len(caps) == 1 else 'ies'}"]
    if len(caps) > MAX_ENTRIES:
        notes.append(f"warning: {len(caps)} entries (> {MAX_ENTRIES}) — the map is loaded by every "
                     "session; keep it to one line per tool")
    return "valid", notes


def render_section(caps: List[Capability], project: str) -> List[str]:
    """Lines of the role-rule section for one project; [] when no entry applies.

    The `projects` scope is never printed (design D3): a public tree must not name a private
    sibling, and the scope is a routing fact, not something the agent needs.
    """
    mine = [c for c in caps if c.applies_to(project)]
    if not mine:
        return []
    lines = ["", "## This machine's own tools — use them before handing a step to the owner", "",
             "Each line is a need this machine already automates. When your work needs one of these, use",
             "the tool. Do not ask the owner to do it by hand. If the tool cannot do it in this case, say",
             "why in one line, then ask.", ""]
    for c in mine:
        line = f"- **{c.need}** → {c.use}"
        if c.how:
            line += f" — {c.how}"
        lines.append(line)
    lines += ["", "More: `set-kb search \"<words>\"` searches this project's docs and its saved memory."]
    return lines


def _yaml_scalar(text: str) -> str:
    import json

    return json.dumps(str(text), ensure_ascii=False)  # a JSON string is a valid YAML scalar


def append_entry(need: str, use: str, how: str = "", keywords: Optional[List[str]] = None,
                 projects: Optional[List[str]] = None, path: Optional[Path] = None) -> Path:
    """Append one entry as text; the operator's existing lines and comments stay byte-identical.

    Creates the file (0600, header included) when absent. The result is re-parsed, and an
    entry that would make the file invalid is not written.
    """
    if not need.strip() or not use.strip():
        raise MapError("an entry needs 'need' and 'use'")
    path = path or map_path()
    block = [f"  - need: {_yaml_scalar(need.strip())}", f"    use: {_yaml_scalar(use.strip())}"]
    if how.strip():
        block.append(f"    how: {_yaml_scalar(how.strip())}")
    if keywords:
        block.append("    keywords: [" + ", ".join(_yaml_scalar(k) for k in keywords) + "]")
    if projects:
        block.append("    projects: [" + ", ".join(_yaml_scalar(p) for p in projects) + "]")
    current = path.read_text(encoding="utf-8") if path.is_file() else HEADER
    if current and not current.endswith("\n"):
        current += "\n"
    candidate = current + "\n".join(block) + "\n"
    import yaml

    try:
        before = len(parse(yaml.safe_load(current))) if path.is_file() else 0
        after = parse(yaml.safe_load(candidate))
    except yaml.YAMLError:
        after = None
    if after is None or len(after) != before + 1:
        raise MapError(f"{path}: appending would not add exactly one entry (the file does not end "
                       "inside the 'capabilities' list) — add the entry by hand")
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    new = not path.exists()
    path.write_text(candidate, encoding="utf-8")
    if new:
        path.chmod(0o600)
    logger.info("capability map: entry %d appended to %s", len(after) - 1, path)
    return path
