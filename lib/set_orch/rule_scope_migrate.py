"""Rename `globs:` to `paths:` in rule files set-core shipped and nobody edited (B-261).

Claude Code scopes a rule by its `paths:` frontmatter and ignores `globs:`, so a rule
scoped with `globs:` loads into every session in full. Measured 2026-11-28: the six web
framework rules cost +14 968 tokens per session with `globs:` and 0 with `paths:`; nine web
consumers carried ~65 k chars of such rules each.

`set-project init` updates framework-owned `set-*` rules, but it seeds scaffold rules once
and never rewrites them, because they belong to the project. This module touches a rule only
when its content is **byte-identical to a version set-core shipped**, judged by the git history
of the template files in set-core's own checkout. An edited rule, a rule set-core never
shipped, and a rule that already has `paths:` are left alone. The only change is the
frontmatter key: the glob lines stay as they are.
"""

from __future__ import annotations

import argparse
import hashlib
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterable, List, Optional, Set

logger = logging.getLogger(__name__)

#: Where set-core keeps rule templates, relative to its root.
TEMPLATE_GLOBS = ("templates/**/*.md", "modules/*/*/templates/**/*.md")

__all__ = ["shipped_hashes", "needs_migration", "migrate", "main"]


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _frontmatter(text: str) -> Optional[str]:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---", 4)
    return text[4:end] if end != -1 else None


def needs_migration(text: str) -> bool:
    """A frontmatter that scopes with `globs:` and has no `paths:` key."""
    fm = _frontmatter(text)
    if fm is None:
        return False
    lines = fm.splitlines()
    keys = {line.split(":", 1)[0].strip() for line in lines
            if line and not line.startswith((" ", "\t", "#", "-")) and ":" in line}
    if "globs" not in keys or "paths" in keys:
        return False
    # Only a key with at least one real pattern: an empty `globs:` (examples commented out)
    # loads the rule always today, and renaming it could change that in an unmeasured way.
    start = next(i for i, line in enumerate(lines) if line.startswith("globs:"))
    if lines[start][len("globs:"):].strip() not in ("", "[]"):
        return True
    for line in lines[start + 1:]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if line.startswith((" ", "\t", "-")):
            if stripped.startswith("-"):
                return True
            continue
        break
    return False


def _rename_key(text: str) -> str:
    fm_end = text.find("\n---", 4)
    head, rest = text[:fm_end], text[fm_end:]
    lines = head.split("\n")
    for i, line in enumerate(lines):
        if line.rstrip() == "globs:" or line.startswith("globs:"):
            lines[i] = "paths:" + line[len("globs:"):]
            break
    return "\n".join(lines) + rest


def shipped_hashes(set_core_root: Path, *, run=subprocess.run) -> Set[str]:
    """sha256 of every committed version of every template file that ever had `globs:`."""
    root = Path(set_core_root)
    hashes: Set[str] = set()
    candidates: List[str] = []
    for pattern in TEMPLATE_GLOBS:
        for path in root.glob(pattern):
            candidates.append(str(path.relative_to(root)))
    for rel in sorted(set(candidates)):
        try:
            revs = run(["git", "-C", str(root), "rev-list", "HEAD", "--", rel],
                       capture_output=True, text=True, timeout=60).stdout.split()
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("rule scope: git history unreadable for %s (%s)", rel, type(exc).__name__)
            continue
        for rev in revs:
            done = run(["git", "-C", str(root), "show", f"{rev}:{rel}"], capture_output=True, timeout=60)
            if done.returncode == 0 and b"globs:" in done.stdout:
                hashes.add(_sha(done.stdout))
    logger.info("rule scope: %d shipped template version(s) with globs: from %d file(s)",
                len(hashes), len(set(candidates)))
    return hashes


def migrate(project_root: Path, shipped: Set[str], *, dry_run: bool = False) -> List[str]:
    """Rename the key in every unedited shipped rule under `.claude/rules/`. Returns the paths."""
    rules = Path(project_root) / ".claude" / "rules"
    changed: List[str] = []
    if not rules.is_dir():
        return changed
    for path in sorted(rules.rglob("*.md")):
        try:
            data = path.read_bytes()
        except OSError as exc:
            logger.warning("rule scope: %s unreadable (%s)", path, type(exc).__name__)
            continue
        text = data.decode("utf-8", errors="replace")
        if not needs_migration(text):
            continue
        rel = str(path.relative_to(project_root))
        if _sha(data) not in shipped:
            logger.info("rule scope: %s scopes with globs: but is not a shipped version; left alone", rel)
            continue
        if not dry_run:
            path.write_text(_rename_key(text), encoding="utf-8")
        changed.append(rel)
        logger.info("rule scope: %s globs: -> paths:%s", rel, " (dry run)" if dry_run else "")
    return changed


def main(argv: Optional[Iterable[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="set-project migrate-rule-scope",
                                     description="Rename globs: to paths: in unedited shipped rules (B-261).")
    parser.add_argument("roots", nargs="+", help="project roots")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--set-core", default=os.environ.get("SET_TOOLS_ROOT")
                        or str(Path(__file__).resolve().parents[2]))
    args = parser.parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    shipped = shipped_hashes(Path(args.set_core))
    if not shipped:
        print("rule scope: no shipped template history found; nothing migrated", file=sys.stderr)
        return 1
    for root in args.roots:
        changed = migrate(Path(root), shipped, dry_run=args.dry_run)
        verb = "would rename" if args.dry_run else "renamed"
        print(f"{root}: {verb} globs: -> paths: in {len(changed)} rule(s)")
        for rel in changed:
            print(f"  {rel}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
