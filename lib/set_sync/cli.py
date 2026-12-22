"""Command line for set-sync."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from set_orch import local_config
from set_sync.core import FAIL, INFO, OK, SKIP, UPDATED, Settings, run

MARK = {OK: "ok   ", UPDATED: "DONE ", INFO: "note ", SKIP: "SKIP ", FAIL: "FAIL "}


def _list(value) -> list[str]:
    """A config value as a list: a JSON list, or comma/whitespace-separated text."""
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    text = str(value).strip()
    if text.startswith("["):
        try:
            return [str(v).strip() for v in json.loads(text) if str(v).strip()]
        except ValueError:
            pass
    return [p for p in text.replace(",", " ").split() if p]


def settings_from(args) -> Settings:
    roots = [Path(p).expanduser() for p in _list(local_config.get("sync.roots"))] or [Path.home() / "projects"]
    clone_dir = Path(str(local_config.get("sync.clone_dir") or roots[0])).expanduser()
    return Settings(
        roots=roots,
        clone_dir=clone_dir,
        allow=_list(local_config.get("sync.allow")),
        ignore=_list(local_config.get("sync.ignore")),
        active_days=int(local_config.get("sync.active_days") or 7),
        dry_run=args.dry_run,
        redeploy=not args.no_redeploy,
        clone=not args.no_clone,
    )


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(
        prog="set-sync",
        description="Fetch and safely pull every local checkout, clone allowlisted repositories "
                    "missing locally, and redeploy set-core into the active projects. Never pushes, "
                    "stashes, rebases or resets.",
        epilog="Config (machine-local, set-config set <key> <value>): sync.allow, sync.ignore "
               "(owner/name globs), sync.roots, sync.clone_dir, sync.active_days.")
    ap.add_argument("--dry-run", action="store_true", help="fetch and plan; change nothing")
    ap.add_argument("--no-redeploy", action="store_true", help="skip set-project init")
    ap.add_argument("--no-clone", action="store_true", help="list missing repositories, clone none")
    ap.add_argument("--json", action="store_true", help="the set-sync/1 report")
    ap.add_argument("--all", action="store_true", help="also list checkouts that are up to date")
    args = ap.parse_args(argv)

    s = settings_from(args)
    registry = local_config.config_dir() / "projects.json"
    core_repo = Path(__file__).resolve().parents[2]
    report = run(s, registry, core_repo)

    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return report["exit"]

    title = "set-sync" + (" (dry run — nothing changed)" if s.dry_run else "")
    print(f"{title} — roots: {', '.join(str(r) for r in s.roots)}")
    for section, label in (("repositories", "REPOSITORIES"), ("missing", "MISSING LOCALLY"),
                           ("redeploy", "REDEPLOY"), ("services", "SERVICES")):
        rows = report[section]
        shown = [r for r in rows if args.all or r["kind"] != OK]
        ups = len(rows) - len(shown)
        print(f"\n{label}" + (f"  ({ups} up to date, hidden; --all shows them)" if ups else ""))
        if not shown:
            print("  (nothing)")
        for r in shown:
            print(f"  {MARK[r['kind']]} {r['name']:<34} {r['detail']}")
    print(f"\n{report['seconds']} s; exit {report['exit']}"
          + (" — something was skipped or failed, see SKIP/FAIL above" if report["exit"] else ""))
    return report["exit"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
