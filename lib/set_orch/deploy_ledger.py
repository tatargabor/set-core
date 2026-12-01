from __future__ import annotations

"""Deploy provenance ledger — shared by both deploy engines.

set-core deploys into a consumer project from two engines: the bash one
(`lib/project/deploy.sh` — commands, skills, core rules, agents) and the Python one
(`profile_deploy.py` — manifest-driven template files). Both used to be *stateless*:
they compared only what is on disk right now, which cannot answer the two questions
that decide whether a redeploy is safe.

    1. "The file differs from the template — did the PROJECT edit it, or did the
       TEMPLATE move on since we deployed?" Without history, an engine must either
       overwrite (destroying consumer work) or never update (freezing the project).

    2. "The file is missing — is it NEW to this project, or did the project DELETE
       it on purpose?" Without history, every run resurrects deliberately removed
       files. Measured: a consumer deleted three `set-*` rules because their content
       had gone stale and wrong; a stateless deploy re-armed those false rules on
       every single init.

This module records what set-core actually wrote, in `<project>/set/.deploy-manifest.json`,
so both questions have a factual answer:

    files      — path → sha256 of the content we deployed
    tombstones — paths we deployed once and the project then removed

Decision table (`decide()`):

    tombstoned                          → SKIP  (project deleted it deliberately)
    dst missing, deleted in git history → SKIP  + tombstone (deliberate, pre-ledger)
    dst missing, no ledger entry        → DEPLOY (genuinely new)
    dst missing, has ledger entry       → SKIP  + tombstone (project deleted it)
    dst exists, no ledger entry         → SKIP  (unknown provenance — never guess)
    dst exists, hash == recorded        → DEPLOY (untouched; the update lands)
    dst exists, hash != recorded        → SKIP  (the project owns it now)

The "unknown provenance" rule is what makes adoption safe on projects that predate
the ledger: the first run after this lands records nothing it did not verify, so no
pre-existing file is clobbered.

The git-history rule covers the mirror-image blind spot for *absent* files. The
ledger only knows what set-core wrote, so on a first init every deleted file reads
as new and comes back. The project's own history already recorded the decision;
`git_intent` reads it. Measured: 11 files resurrected on one live first init, all of
them deletions the project had committed on purpose.

The bash engine writes the same schema (`lib/project/deploy_provenance.sh`); keep the
two in step.
"""

import hashlib
import json
import logging
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, FrozenSet, List, Optional, Set, Tuple

from .git_intent import deleted_paths as git_deleted_paths

logger = logging.getLogger(__name__)

LEDGER_REL = os.path.join("set", ".deploy-manifest.json")
SCHEMA_VERSION = 2

_HELP = (
    "Written by `set-project init`. 'files' maps a project-relative path to the sha256 "
    "of the content set-core deployed there; a file whose hash still matches is treated "
    "as untouched and may be updated, one that differs belongs to the project and is left "
    "alone. 'tombstones' lists paths the project deleted on purpose — set-core will not "
    "recreate them. To accept the framework version of a tombstoned path again, remove its "
    "entry from the 'tombstones' list and re-run the init."
)


def _same_except_timestamp(path: Path, payload: Dict[str, Any]) -> bool:
    """Does `path` already hold this payload, ignoring the `updated` field?

    Shared by both deploy engines through the same comparison rule: the timestamp
    records when the content last changed, so it must not be what makes it change.
    A missing or unreadable file is not a match — write it.
    """
    try:
        with open(path) as fh:
            existing = json.load(fh)
    except (OSError, ValueError):
        return False
    if not isinstance(existing, dict):
        return False
    return {k: v for k, v in existing.items() if k != "updated"} == \
           {k: v for k, v in payload.items() if k != "updated"}


def sha256_file(path: Path) -> Optional[str]:
    """sha256 hex digest of a file, or None if it cannot be read."""
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError as exc:
        logger.debug("deploy_ledger: cannot hash %s: %s", path, exc)
        return None


class DeployLedger:
    """Provenance record for one consumer project.

    Load, consult during a deploy pass, then `save()`. A missing or corrupt ledger
    degrades to "know nothing", which makes every decision conservative (skip) rather
    than destructive — never let a bad ledger authorise an overwrite.
    """

    def __init__(self, project_root: Path) -> None:
        self.project_root = Path(project_root)
        self.path = self.project_root / LEDGER_REL
        self.files: Dict[str, str] = {}
        self.tombstones: Set[str] = set()
        self._dirty = False
        # Loaded on first use, not at construction: a deploy that never asks about an
        # absent file should not pay for a history scan.
        self._git_deleted: Optional[FrozenSet[str]] = None
        self._git_asked = False
        self._ignored_cache: Dict[str, bool] = {}
        #: Keys some declaration in THIS deploy pass ships (parent and leaf share the
        #: ledger). A retired path among them is never removed: it would be written and
        #: removed again on every run. Not persisted.
        self.declared_this_pass: Set[str] = set()

    # ── loading ──────────────────────────────────────────────────────────────

    @classmethod
    def load(cls, project_root: Path) -> "DeployLedger":
        ledger = cls(project_root)
        if not ledger.path.is_file():
            return ledger
        try:
            with open(ledger.path) as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            logger.warning(
                "deploy_ledger: unreadable ledger at %s (%s) — treating as empty, "
                "every existing file will be preserved",
                ledger.path, exc,
            )
            return ledger

        if not isinstance(data, dict):
            logger.warning("deploy_ledger: ledger at %s is not an object — ignoring", ledger.path)
            return ledger

        raw_files = data.get("files")
        if isinstance(raw_files, dict):
            ledger.files = {
                k: v for k, v in raw_files.items()
                if isinstance(k, str) and isinstance(v, str)
            }
        raw_tombs = data.get("tombstones")
        if isinstance(raw_tombs, list):
            ledger.tombstones = {t for t in raw_tombs if isinstance(t, str)}
        return ledger

    # ── decisions ────────────────────────────────────────────────────────────

    def rel_key(self, dst: Path) -> str:
        """Project-relative, forward-slashed key for a destination path."""
        try:
            return Path(dst).resolve().relative_to(self.project_root.resolve()).as_posix()
        except ValueError:
            return Path(dst).as_posix()

    def is_tombstoned(self, key: str) -> bool:
        return key in self.tombstones

    def deleted_in_history(self, key: str) -> bool:
        """Did the project's git history record a deletion of this path?

        Only meaningful for a path that is absent right now — one deleted and later
        re-added is on disk, so this is never consulted for it.
        """
        if not self._git_asked:
            self._git_deleted = git_deleted_paths(self.project_root)
            self._git_asked = True
        if self._git_deleted is None:
            return False
        return key in self._git_deleted

    def is_git_ignored(self, key: str) -> bool:
        """Would git ignore this path? Cached per ledger; False when git cannot say.

        Failing to False keeps the previous behaviour on a non-git target: absence
        still reads as a deletion there, which is the only signal available.
        """
        if key in self._ignored_cache:
            return self._ignored_cache[key]
        result = False
        try:
            proc = subprocess.run(
                ["git", "-C", str(self.project_root), "check-ignore", "-q", "--", key],
                capture_output=True, timeout=10,
            )
            # 0 = ignored, 1 = not ignored, anything else = git could not answer.
            result = proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            result = False
        self._ignored_cache[key] = result
        return result

    def decide(self, key: str, dst: Path) -> Tuple[bool, str]:
        """Return (should_deploy, reason). Tombstones a path the project deleted."""
        if key in self.tombstones:
            return False, "removed by the project (tombstoned)"

        if not Path(dst).exists():
            # Neither absence rule applies to a path git currently ignores. `git clean
            # -fdx` removes it and so does every fresh clone, and a deletion in its
            # history is about the era when it WAS tracked — not about today.
            if self.is_git_ignored(key):
                return True, "absent but git-ignored — absence carries no intent"
            if key in self.files:
                self.tombstone(key)
                return False, "deleted by the project — recorded as tombstone"
            # The ledger has never seen this path. Before calling it new, ask the one
            # source that predates the ledger: did the project commit its removal?
            if self.deleted_in_history(key):
                self.tombstone(key, source="git history")
                return False, "deleted in the project's git history — recorded as tombstone"
            return True, "new"

        known = self.files.get(key)
        if known is None:
            return False, "unknown provenance (predates the ledger)"

        current = sha256_file(Path(dst))
        if current is None:
            return False, "unreadable destination"
        if current == known:
            return True, "untouched since the last deploy"
        return False, "modified by the project"

    # ── mutations ────────────────────────────────────────────────────────────

    def record(self, key: str, src: Path) -> None:
        """Record the hash a destination carries after we copied `src` onto it."""
        digest = sha256_file(Path(src))
        if digest is None:
            return
        if self.files.get(key) != digest:
            logger.debug("deploy_ledger: record %s -> %s", key, digest[:12])
        self.files[key] = digest
        self.tombstones.discard(key)
        self._dirty = True

    def tombstone(self, key: str, source: str = "the install ledger") -> None:
        """Mark a path as deliberately removed by the project."""
        if key in self.tombstones:
            return
        logger.info(
            "deploy_ledger: tombstoning %s — deletion evidenced by %s; "
            "set-core will not recreate it", key, source,
        )
        self.tombstones.add(key)
        self.files.pop(key, None)
        self._dirty = True

    def forget(self, key: str) -> bool:
        """Drop a path's recorded hash WITHOUT tombstoning it: the framework stopped
        shipping the file (a retirement), which is not the project removing it."""
        if key not in self.files:
            return False
        self.files.pop(key, None)
        self._dirty = True
        logger.info("deploy_ledger: forgot %s — retired, no longer shipped", key)
        return True

    def untombstone(self, key: str) -> bool:
        """Explicit restore path: allow a tombstoned file to deploy again."""
        if key not in self.tombstones:
            return False
        self.tombstones.discard(key)
        self._dirty = True
        logger.info("deploy_ledger: untombstoned %s — it will deploy on the next run", key)
        return True

    # ── persistence ──────────────────────────────────────────────────────────

    def save(self) -> bool:
        """Write the ledger atomically. Returns True when something was written."""
        if not self._dirty:
            return False
        payload = {
            "version": SCHEMA_VERSION,
            "_help": _HELP,
            "updated": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "files": dict(sorted(self.files.items())),
            "tombstones": sorted(self.tombstones),
        }

        # An init that changed nothing must leave nothing to commit. `_dirty` only means
        # "record() was called", not "the content differs" — re-recording an unchanged
        # file sets it. Without this check the timestamp alone rewrote the ledger on
        # every run, so `git status` could never be the proof that a deploy was a no-op:
        # a consumer had to filter one line by hand to see it.
        if _same_except_timestamp(self.path, payload):
            logger.debug("deploy_ledger: %s unchanged, not rewritten", self.path)
            self._dirty = False
            return False

        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            with open(tmp, "w") as fh:
                # ensure_ascii=False: the bash engine writes this same file. With the
                # em dash escaped on one side and literal on the other, identical
                # content produced a diff on every init.
                json.dump(payload, fh, indent=2, ensure_ascii=False)
                fh.write("\n")
            os.replace(tmp, self.path)
            logger.info(
                "deploy_ledger: wrote %s (%d file(s), %d tombstone(s))",
                self.path, len(self.files), len(self.tombstones),
            )
            self._dirty = False
            return True
        except OSError as exc:
            logger.warning("deploy_ledger: failed to write %s: %s", self.path, exc)
            return False


def tombstoned_paths(project_root: Path) -> List[str]:
    """Convenience read-only accessor for reporting."""
    return sorted(DeployLedger.load(Path(project_root)).tombstones)
