"""`set-fleet-mandate` — read a mandate, declare one, and the session-start hook.

    set-fleet-mandate hook       the framework's SessionStart hook (reads stdin, prints context)
    set-fleet-mandate show       this session's mandate, or that it has none
    set-fleet-mandate declare    give an agent a mandate after the fact (through the dashboard)
    set-fleet-mandate done       end THIS agent's work mandate: tell the requester, end, stop

`hook` and `show` read the store directly: they run inside the agent, where the dashboard may
be restarting. `declare` goes through the dashboard, because that is the process that knows
which agent a label or a session id belongs to.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import urllib.parse
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional

from . import bus_addressed, mandate, mandate_delivery

logger = logging.getLogger(__name__)

DEFAULT_API = "http://127.0.0.1:7400"


def _api_base() -> str:
    return (os.environ.get("SET_WEB_URL") or DEFAULT_API).rstrip("/")


def _hook(_args: argparse.Namespace) -> int:
    """Always exit 0. A session start must not depend on this command succeeding."""
    try:
        text = sys.stdin.read() if not sys.stdin.isatty() else ""
        out = mandate_delivery.hook_output(os.environ, text)
        if out:
            sys.stdout.write(out)
    except Exception as exc:  # noqa: BLE001 — never fail a session start
        logger.warning("set-fleet-mandate hook: %s", type(exc).__name__)
    return 0


def _show(args: argparse.Namespace) -> int:
    mandate_id = (args.id or os.environ.get(mandate.ENV_MANDATE) or "").strip()
    record = None
    if mandate_id:
        try:
            record = mandate.MandateStore().get(mandate_id)
        except mandate.MandateStoreUnreadable as exc:
            print(f"the mandate store could not be read ({exc})", file=sys.stderr)
            return 2
    if args.json:
        print(json.dumps({"mandate": mandate.public(record),
                          "absent": None if record else {"reason": "none-recorded"}}))
        return 0
    if record is None:
        print("This session has no mandate."
              + ("" if mandate_id else " (It was not started by the fleet, or the fleet gave it no id.)"))
        return 0
    print(mandate_delivery.render_context(record))
    return 0


def declare_body(args: argparse.Namespace, environ: Optional[Dict[str, str]] = None) -> Optional[Dict[str, Any]]:
    """The body of a declaration, in the declare route's own field names — or None.

    None means there is nobody to name: no label, no session, and no session of our own.

    This is a function so a test can hold it against the route's model. The first
    version built the body inline, with `kind` and a nested `scope`, while the route
    takes neither — it forbids unknown fields — so every declaration from the command
    line was refused with a 422. Each side had its own tests and both were green; the
    command had simply never been run against the route.
    """
    env = os.environ if environ is None else environ
    body: Dict[str, Any] = {"goal": args.goal}
    if args.label:
        body["label"] = args.label
    if args.session:
        body["session_id"] = args.session
    if not args.label and not args.session:
        own = env.get("CLAUDE_CODE_SESSION_ID")
        if not own:
            return None
        body["session_id"] = own
    if args.done_when:
        body["done_when"] = args.done_when
    if args.path:
        body["paths"] = list(args.path)
    if getattr(args, "change", None):
        body["change"] = args.change
    return body


def _declare(args: argparse.Namespace) -> int:
    body = declare_body(args)
    if body is None:
        print("name the agent: --label <label> or --session <session id>", file=sys.stderr)
        return 2
    request = urllib.request.Request(
        _api_base() + "/api/fleet/mandates", method="POST",
        data=json.dumps(body).encode("utf-8"), headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            answer = json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read() or b"{}").get("detail")
        except ValueError:
            detail = None
        print(f"refused ({exc.code}): {detail or exc.reason}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        print(f"the dashboard could not be reached at {_api_base()}: {exc}", file=sys.stderr)
        return 1
    told = "the agent will be told at its next session start" if answer.get("carrier") \
        else "recorded for the screen only — this agent has no carrier and has NOT been told"
    print(f"mandate {answer.get('id')} declared; {told}")
    return 0


def _sac_bin() -> Optional[str]:
    found = shutil.which("sac")
    if found:
        return found
    fallback = os.path.expanduser("~/.local/bin/sac")
    return fallback if os.access(fallback, os.X_OK) else None


def _pair_room(sac: str, requester: str) -> Optional[str]:
    """The room of two between this session and the requester seat, opened by the channel.

    B-207: a done line sent with `--to <seat>` and no room is refused whenever the two
    seats share more than one room — and two seats of ONE project share every default
    room, so the commonest requester (a sibling session) was never told. The room is
    NOT chosen here: `sac dm` derives it from the two seat names, the same way both sides
    would, which keeps this layer free of any room convention. Only a seat (`name#id`) has
    a room of two; anything else returns None and the caller sends without a room.
    """
    if "#" not in requester:
        return None
    try:
        proc = subprocess.run([sac, "dm", requester], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("set-fleet-mandate done: sac dm %s did not run (%s)", requester, exc)
        return None
    if proc.returncode != 0:
        logger.warning("set-fleet-mandate done: sac dm %s refused: %s", requester,
                       (proc.stderr or proc.stdout or "").strip()[:300])
        return None
    try:
        room = json.loads(proc.stdout).get("room")
    except (ValueError, AttributeError):
        logger.warning("set-fleet-mandate done: sac dm %s gave no usable answer", requester)
        return None
    return str(room) if room else None


def _post_to_requester(requester: str, text: str, *, quiet: bool = False) -> Optional[str]:
    """Send the done line to the requester seat. Returns None on success, else the reason.

    In the room of two with the requester when the channel can open one (B-207), else
    addressed without a room — and a refusal of that is carried back unchanged, never
    retried as a broadcast. `quiet` sends it as a closer (`--quiet`): delivered, waking
    nobody — used when the worker has already addressed the requester itself.
    """
    sac = _sac_bin()
    if sac is None:
        return "the bus client (sac) is not installed"
    room = _pair_room(sac, requester)
    argv = [sac, "send"] + ([room] if room else []) + ["FACT", text, "--to", requester] \
        + (["--quiet"] if quiet else [])
    try:
        proc = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"the bus client did not run: {exc}"
    if proc.returncode != 0:
        return (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
    logger.info("set-fleet-mandate done: told %s in %s%s", requester, room or "the resolved room",
                " (quiet)" if quiet else "")
    return None


def already_reported(record: Dict[str, Any], requester: str,
                     environ: Optional[Dict[str, str]] = None) -> Optional[str]:
    """When this agent's own seat addressed the requester since the mandate was declared,
    the timestamp of that entry; else None.

    Measured 2026-11-30: the done line arrived 4-6 s after the worker's own report to the
    same requester, and each one cost the requester a whole turn. A done line that follows
    a report is a closer, so it goes quiet. Anything unmeasured answers None, which keeps
    the done line waking — a wrong "already reported" would silence the only report.
    """
    env = os.environ if environ is None else environ
    since = record.get("declared_at")
    if not isinstance(since, (int, float)):
        return None
    sessions = list(record.get("session_ids") or [])
    own = env.get("CLAUDE_CODE_SESSION_ID")
    if own and own not in sessions:
        sessions.append(own)
    try:
        seats = bus_addressed.seats_of_sessions(sessions)
        return bus_addressed.addressed_since(seats, requester, float(since))
    except Exception as exc:  # noqa: BLE001 — a failed measurement keeps the line waking
        logger.warning("set-fleet-mandate done: could not tell whether the requester was "
                       "already addressed (%s)", type(exc).__name__)
        return None


def _stop_label(label: str) -> Optional[str]:
    """Stop a label through the dashboard's stop route. Returns None on success, else the reason."""
    request = urllib.request.Request(
        _api_base() + "/api/fleet/agents/" + urllib.parse.quote(label, safe="") + "/stop",
        method="POST", data=b"", headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=60):
            return None
    except urllib.error.HTTPError as exc:
        return f"the stop route refused ({exc.code})"
    except (urllib.error.URLError, OSError) as exc:
        return f"the dashboard could not be reached at {_api_base()}: {exc}"


def _done(args: argparse.Namespace) -> int:
    """fleet-work-agent-done: tell the requester, end the mandate, stop this agent.

    The ORDER is the contract. The post comes first, so a bus that cannot be reached leaves
    everything as it was (nothing ended, nothing stopped). The end comes before the stop:
    the stop ends the caller, and a listing that sees the agent vanish first would end the
    mandate as `ended` and lose the agent's own `agent-done` (measured by the session that
    owns the record: `_settle_mandates` runs on every listing).
    """
    line = (args.line or "").strip()
    if not line:
        print("say in one line what was done: set-fleet-mandate done \"<line>\"", file=sys.stderr)
        return 2
    mandate_id = (os.environ.get(mandate.ENV_MANDATE) or "").strip()
    if not mandate_id:
        print("refused: this session carries no mandate id — it was not started by the fleet "
              "with a mandate, so there is nothing to end", file=sys.stderr)
        return 2
    store = mandate.MandateStore()
    try:
        record = store.get(mandate_id)
    except mandate.MandateStoreUnreadable as exc:
        print(f"refused: the mandate store could not be read ({exc})", file=sys.stderr)
        return 2
    if record is None:
        print(f"refused: mandate {mandate_id} is not in the store", file=sys.stderr)
        return 2
    if record.get("ended"):
        print(f"refused: mandate {mandate_id} already ended ({record['ended'].get('reason')})",
              file=sys.stderr)
        return 2
    if record.get("kind") != "work":
        print(f"refused: mandate {mandate_id} is a {record.get('kind')} mandate — only a work "
              "mandate ends with a done step (a desk closes when it is quiet)", file=sys.stderr)
        return 2
    requester = record.get("requested_by")
    if not requester:
        print(f"refused: mandate {mandate_id} names no requester — the operator started this "
              "agent, and closing it is the operator's call", file=sys.stderr)
        return 2
    label = record.get("label") or os.environ.get(mandate.ENV_LABEL)
    if not label:
        print(f"refused: mandate {mandate_id} names no label, so this agent cannot be stopped "
              "through the fleet", file=sys.stderr)
        return 2

    reported_at = already_reported(record, requester)
    why_not = _post_to_requester(requester, f"[done] {label} (mandate {mandate_id}): {line}",
                                 quiet=reported_at is not None)
    if why_not:
        print(f"not done: the line did not reach {requester} ({why_not}). Nothing was ended "
              "or stopped.", file=sys.stderr)
        return 1
    from . import close_record
    store.end(mandate_id, "agent-done",
              closing=close_record.build("agent-done", mandate=record, done_line=line,
                                         session_id=os.environ.get("CLAUDE_CODE_SESSION_ID") or None))
    logger.info("set-fleet-mandate done: %s ended agent-done, stopping %s", mandate_id, label)
    how = (f"quietly — you already addressed them at {reported_at}" if reported_at else "")
    print(f"told {requester}{(' ' + how) if how else ''}; mandate {mandate_id} ended (agent-done); "
          f"stopping {label}")
    sys.stdout.flush()
    why_not = _stop_label(label)
    if why_not:
        print(f"the mandate is ended but this agent was NOT stopped: {why_not}. Close this "
              "session by hand; the idle-close work bound will also close it.", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="set-fleet-mandate", description="Why an agent was started: read it, declare it.")
    sub = parser.add_subparsers(dest="command")

    h = sub.add_parser("hook", help="the framework's SessionStart hook")
    h.set_defaults(func=_hook)

    s = sub.add_parser("show", help="this session's mandate")
    s.add_argument("--id", help="a mandate id (default: the one in this session's environment)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=_show)

    d = sub.add_parser("declare", help="give an agent a mandate after the fact")
    d.add_argument("goal")
    d.add_argument("--label", help="the agent's fleet label")
    d.add_argument("--session", help="the agent's session id (default: this session)")
    d.add_argument("--done-when", dest="done_when")
    d.add_argument("--path", action="append", help="a path in scope (repeatable)")
    d.add_argument("--change", help="the change this agent works on")
    d.set_defaults(func=_declare)

    f = sub.add_parser("done", help="end this agent's work mandate: tell the requester, end, stop")
    f.add_argument("line", help="one line: what was done")
    f.set_defaults(func=_done)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
