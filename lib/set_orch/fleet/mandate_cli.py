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
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import bus_addressed, mandate, mandate_delivery, requester as requester_mod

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


def _live_listing() -> Dict[str, Any]:
    """The fleet's own listing, or {} — an unreachable dashboard narrows the lookup only."""
    try:
        with urllib.request.urlopen(f"{_api_base()}/api/fleet/agents", timeout=30) as resp:
            answer = json.loads(resp.read().decode("utf-8"))
        return answer if isinstance(answer, dict) else {}
    except (OSError, ValueError) as exc:
        logger.info("set-fleet-mandate done: the fleet listing was not read (%s)",
                    type(exc).__name__)
        return {}


def _requester_seat(requester: str, records: Dict[str, Dict[str, Any]],
                    since: Optional[float] = None) -> str:
    """The bus seat of the recorded requester, or the name unchanged when none is known.

    B-402: `set-fleet-start` records the starter's fleet LABEL, and the bus delivers to a
    seat. Sent to the bare label, the done line went out without a room and was refused, so
    an agent that had finished could not end itself. The same held for a starter outside the
    fleet, recorded by its runtime id `claude:<prefix>` (B-461). A requester that is not running keeps
    its seat in the registry: the line then waits in the room, which is a delivery.
    """
    if "#" in requester:
        return requester
    listing = _live_listing()
    directory = requester_mod.Directory(requester_mod.live_from_listing(listing),
                                        records, requester_mod.recorded_sessions())
    for session_id in directory.sessions_of(requester, since):
        seats = bus_addressed.seats_of_sessions([session_id])
        if seats:
            logger.info("set-fleet-mandate done: requester resolved to a seat")
            return seats[0]
    if requester_mod.names_a_session(requester):
        # `resolve` may arrive at whoever has the label today: fine to show, not to address.
        return requester
    # B-469: an `agy` requester may be on the bus without a session id.
    found = directory.resolve(requester, since)
    rows = [row for group in listing.get("projects") or [] for row in group.get("agents") or []]
    asker = next((r for r in rows if found["pid"] is not None and r.get("pid") == found["pid"]), None)
    seat = bus_addressed.sole_sessionless_seat(asker, rows) if asker else None
    if seat:
        logger.info("set-fleet-mandate done: requester resolved to a seat without a session")
        return seat
    return requester


def _pair_room(sac: str, requester: str) -> Optional[str]:
    """The room of two between this session and the requester seat, opened by the channel.

    B-207: a done line sent with `--to <seat>` and no room is refused whenever the two
    seats share more than one room — and two seats of ONE project share every default
    room, so the commonest requester (a sibling session) was never told. The room is
    NOT chosen here: `sac dm` derives it from the two seat names, the same way both sides
    would, which keeps this layer free of any room convention. Only a seat has one: a
    `name#id`, or a bare name the registry holds as a seat without a session (B-469).
    Anything else returns None and the caller sends without a room.
    """
    if "#" not in requester and bus_addressed.sessionless_seat(name=requester) is None:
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


#: Done-line wording that claims results were already delivered elsewhere (B-302).
#: Requires a delivery-claim shape (artifact + delivery verb/location, or delivery verb +
#: recipient/bus/room) rather than bare "sent" or "on the bus", so ordinary descriptions
#: like "fixed mail being sent twice" or "fixed routing on the bus" pass through.
_CLAIMS_SENT_ELSEWHERE = re.compile(
    r"\b(?:"
    r"(?:findings|report|results?|summary|review|verdict|details|answer|analysis|output|notes)"
    r"\s+(?:were\s+|have\s+been\s+|are\s+|is\s+)?"
    r"(?:(?:sent|posted|delivered|shared|reported)\b|(?:on|over)\s+the\s+bus\b|in\s+the\s+(?:room|dm|channel)\b)"
    r"|(?:sent|posted|delivered|shared|reported)"
    r"\s+(?:the\s+|my\s+|our\s+|full\s+|all\s+|a\s+)?"
    r"(?:findings|report|results?|summary|review|verdict|details|answer|analysis|reply|response)\b"
    r"|(?:sent|posted|delivered|reported|replied)"
    r"\s+(?:(?:it|them|this|that)\s+)?"
    r"(?:to\s+(?:the\s+)?(?:requester|coordinator|desk|caller|sender|owner|room|channel|dm|[A-Za-z0-9_.-]+#[0-9a-f]+)\b"
    r"|(?:on|over)\s+the\s+bus\b|in\s+the\s+(?:room|dm|channel)\b)"
    r"|(?:reported|replied)\s+to\s+(?!(?:the\s+)?(?:bug|issue|defect|error|crash|failure)\b)"
    r"(?:the\s+)?[A-Za-z0-9_.-]+"
    r")",
    re.IGNORECASE,
)

#: Negation immediately before any delivery phrase ("findings NOT sent", "have not posted
#: findings") so we do not mistake a negation for a delivery claim.
_NEGATION_PREFIX = re.compile(
    r"\b(?:not|never|no|didn't|did\s+not|haven't|have\s+not|hasn't|has\s+not|without"
    r"|failed\s+to|unable\s+to)\s+(?:been\s+|yet\s+)?$",
    re.IGNORECASE,
)

#: Defect noun immediately before "reported/replied to X" ("fixed bug reported to set-core").
#: Applied ONLY when the match starts with "reported"/"replied", never to artifact claims
#: like "bug report sent to requester" or "crash analysis posted to the room".
_DEFECT_NOUN_PREFIX = re.compile(
    r"\b(?:bug|issue|defect|error|crash|failure)\s+$",
    re.IGNORECASE,
)


def _claims_sent_elsewhere(line: str) -> bool:
    text = line or ""
    for match in _CLAIMS_SENT_ELSEWHERE.finditer(text):
        prefix = text[max(0, match.start() - 32):match.start()]
        if _NEGATION_PREFIX.search(prefix):
            continue
        if (match.group(0).lower().startswith(("reported", "replied"))
                and _DEFECT_NOUN_PREFIX.search(prefix)):
            continue
        return True
    return False


def _check_already_reported(record: Dict[str, Any], requester: str,
                            environ: Optional[Dict[str, str]] = None) -> Tuple[Optional[str], bool]:
    """`(timestamp_or_None, measured)` — whether this agent's own seat addressed the requester
    since the mandate was declared, and whether the bus measurement succeeded.

    Measured 2026-11-30: the done line arrived 4-6 s after the worker's own report to the
    same requester, and each one cost the requester a whole turn. A done line that follows
    a report is a closer, so it goes quiet. Anything unmeasured answers `(None, False)`,
    which keeps the done line waking — a wrong "already reported" would silence the only
    report, and an unmeasured bus never triggers the B-302 unverified-claim refusal.
    """
    env = os.environ if environ is None else environ
    since = record.get("declared_at")
    if not isinstance(since, (int, float)):
        return None, False
    sessions = list(record.get("session_ids") or [])
    own = env.get("CLAUDE_CODE_SESSION_ID")
    if own and own not in sessions:
        sessions.append(own)
    try:
        seats = bus_addressed.seats_of_sessions(sessions, strict=True)
        own_seat = bus_addressed.sessionless_seat(record.get("cwd"))  # B-469
        if own_seat and own_seat != requester:
            seats.append(own_seat)
        return bus_addressed.addressed_since(seats, requester, float(since), strict=True), True
    except Exception as exc:  # noqa: BLE001 — a failed measurement keeps the line waking
        logger.warning("set-fleet-mandate done: could not tell whether the requester was "
                       "already addressed (%s)", type(exc).__name__)
        return None, False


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


# -- running commands of the calling session (fleet-work-agent-done) -------------------------
#
# Measured 2026-12-06 on a live session (see tasks.md 1.2 of mandate-done-open-work): the
# process that holds `~/.claude/sessions/<pid>.json` is the session; each tool call runs in a
# child `/bin/bash -c source <home>/.claude/shell-snapshots/snapshot-bash-... && ...`, which
# lives exactly as long as the command does. MCP servers are other children and never match.
# The step's own shell is an ancestor of the step and is excluded. The wrapper's last two
# links are `... && eval '<the command, single-quoted>' && pwd -P >| <cwd file>` (read from
# /proc/<pid>/cmdline of a live tool shell the same day).

SHELL_SNAPSHOT = re.compile(r"shell-snapshots/snapshot-(?:bash|zsh)-")
#: The framework's own inbox waiter. It is armed to live as long as the session (it is what
#: wakes an idle agent), so counting it would make the done step refuse for every agent that
#: has one — the step could then never be called.
#: Matched against the WHOLE command the agent ran (so `npm run dev & sac wait` is counted):
#: optional `NAME=value` words, an optional node binary, `sac` or `sac.mjs`, then `wait`.
INBOX_WAITER = re.compile(
    r"""\A\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:\S*node\S*\s+)?["']?\S*\bsac(?:\.mjs)?["']?"""
    r"""\s+wait\b[^;&|`$()<>\n]*(?:\s+(?:[12]?>\s*/dev/null|2>&1))*\s*\Z""")
#: Only for a shell whose wrapper was not recognised: there the command cannot be cut out.
_INBOX_WAITER_ANYWHERE = re.compile(r"\bsac(?:\.mjs)?[\"']?\s+wait\b")
_WRAPPED = re.compile(r"&&\s+eval\s+'(.*)'\s+(?:<\s*/dev/null\s+)?&&\s+pwd\s+-P\b[^']*\Z", re.DOTALL)
#: `measure_running_commands` answers this when there is no session process to look under.
NO_SESSION = "the process of the calling session was not found"
_MAX_HOPS = 64
_MAX_PROCESSES = 5000
_MAX_DEPTH = 32

#: The reasons that mean "nothing is declared to measure". Every other reason (an unsafe
#: change name, a file that is there and unreadable, an error) is a FAILED measurement.
_REFUSED_UNMEASURED_OK = ("not-declared", "no-cwd", "change-not-found")


def _claude_dir() -> str:
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def _parse_stat_ppid(text: str) -> Optional[int]:
    """The parent pid out of a `/proc/<pid>/stat` line. The comm field may hold spaces and
    parentheses, so the split is at the LAST `)`."""
    try:
        return int(text.rsplit(")", 1)[1].split()[1])
    except (IndexError, ValueError):
        return None


def _proc_parent(pid: int) -> Optional[int]:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as fh:
            return _parse_stat_ppid(fh.read())
    except OSError:
        return None


def _proc_index() -> Dict[int, List[int]]:
    """parent pid -> child pids, from one pass over /proc."""
    index: Dict[int, List[int]] = {}
    for name in os.listdir("/proc"):
        if name.isdigit():
            parent = _proc_parent(int(name))
            if parent is not None:
                index.setdefault(parent, []).append(int(name))
    return index


def _proc_cmdline(pid: int) -> Optional[str]:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\0", b" ").decode("utf-8", "replace").strip()
    except OSError:
        return None


def _proc_children(pid: int, index: Optional[Dict[int, List[int]]] = None) -> List[Tuple[int, str]]:
    """The direct children of `pid` with their command lines (those that vanished are left out)."""
    out: List[Tuple[int, str]] = []
    for child in (_proc_index() if index is None else index).get(pid, []):
        cmd = _proc_cmdline(child)
        if cmd is not None:
            out.append((child, cmd))
    return out


def _session_record_exists(pid: int) -> bool:
    return os.path.isfile(os.path.join(_claude_dir(), "sessions", f"{pid}.json"))


def _is_tool_shell(cmd: str) -> bool:
    head = cmd.split(" ", 2)
    return (len(head) >= 2 and os.path.basename(head[0]) in ("bash", "zsh") and head[1] == "-c"
            and SHELL_SNAPSHOT.search(cmd) is not None)


def _inner_command(cmd: str) -> Optional[str]:
    """The command the agent ran, cut out of the tool shell's wrapper; None when the wrapper
    is not the measured one (`... && eval '<command>' && pwd -P >| <file>`)."""
    found = _WRAPPED.search(cmd)
    if found is None:
        return None
    # Inside the single-quoted word a `'` is written as `'"'"'`.
    return found.group(1).replace("'\"'\"'", "'").strip()


def _command_text(cmd: str) -> str:
    """What the agent itself ran, at most 100 characters; the tail of an unrecognised line."""
    inner = _inner_command(cmd)
    return (cmd[-100:].strip() if inner is None else inner)[:100]


def _is_inbox_waiter(cmd: str) -> bool:
    inner = _inner_command(cmd)
    if inner is None:
        return _INBOX_WAITER_ANYWHERE.search(cmd) is not None
    return INBOX_WAITER.match(inner) is not None


def is_inbox_wait(cmd: str) -> bool:
    """Is this bare command line (no tool-shell wrapper) the framework's own inbox waiter?"""
    return INBOX_WAITER.match(cmd) is not None


def measure_running_commands(
    pid_of_self: Optional[int] = None, *,
    parent_of: Callable[[int], Optional[int]] = _proc_parent,
    children_of: Optional[Callable[[int], List[Tuple[int, str]]]] = None,
    has_record: Callable[[int], bool] = _session_record_exists,
) -> Tuple[Optional[int], str, List[Tuple[int, str]]]:
    """(count, why, [(pid, command)]): the other tool shells under the calling session, or
    (None, reason, []).

    Descendants of the session process, not only its children, minus every ancestor of the
    step itself and minus the inbox waiter. Never raises: any failure is "not measured".
    """
    try:
        me = os.getpid() if pid_of_self is None else pid_of_self
        ancestors: List[int] = []
        session: Optional[int] = None
        pid: Optional[int] = me
        for _ in range(_MAX_HOPS):
            if pid is None or pid <= 1:
                break
            if has_record(pid):
                session = pid
                break
            ancestors.append(pid)
            pid = parent_of(pid)
        if session is None:
            return None, NO_SESSION, []
        if children_of is None:
            index = _proc_index()
            children_of = lambda p: _proc_children(p, index)  # noqa: E731
        found: List[Tuple[int, str]] = []
        seen = 0
        level = [session]
        for _depth in range(_MAX_DEPTH):
            nxt: List[int] = []
            for parent in level:
                for child, cmd in children_of(parent):
                    seen += 1
                    if seen > _MAX_PROCESSES:
                        return None, "process tree too large", []
                    nxt.append(child)
                    if (child not in ancestors and _is_tool_shell(cmd)
                            and not _is_inbox_waiter(cmd)):
                        found.append((child, cmd))
            if not nxt:
                return len(found), "", found
            level = nxt
        return None, "process tree too large", []
    except Exception as exc:  # noqa: BLE001 — a failed measurement is "not measured"
        logger.warning("set-fleet-mandate done: running commands not measured (%s)",
                       type(exc).__name__)
        return None, f"reading the process table failed ({type(exc).__name__})", []


def running_commands(pid_of_self: Optional[int] = None, **readers: Any) -> Optional[int]:
    """How many other commands of the calling session are still running; None = not measured."""
    return measure_running_commands(pid_of_self, **readers)[0]


def _refuse_open_work(record: Dict[str, Any], open_work: Dict[str, Any],
                      running: Optional[int], commands: List[Tuple[int, str]]) -> int:
    from . import close_record
    mandate_id = record.get("id")
    value = open_work.get("value") if isinstance(open_work, dict) else None
    unticked = value.get("unticked") if isinstance(value, dict) else 0
    if not _positive(unticked):
        unticked = 0
    print(f"refused: mandate {mandate_id} is not finished — nothing was posted, ended or stopped.",
          file=sys.stderr)
    if unticked > 0:
        print(f"- {unticked} task(s) unticked in change {value.get('change')}:", file=sys.stderr)
        for task in close_record.unticked_lines(record, limit=5, width=160):
            print(f"    {task}", file=sys.stderr)
    if running:
        print(f"- {running} other command(s) of this session are still running:", file=sys.stderr)
        for pid, cmd in commands:
            # The agent's own command, printed back to it and never logged.
            print(f"    pid {pid}: {_command_text(cmd)}", file=sys.stderr)
        print("  A command started in parallel with this step counts too — run the done step "
              "alone. A background command that is meant to keep running has to be stopped "
              "first, or report with --partial.", file=sys.stderr)
    print("Finish them, or report a partial result with "
          "`set-fleet-mandate done --partial \"<what is left>\"`, which tells the requester and "
          "keeps this session open.", file=sys.stderr)
    logger.info("set-fleet-mandate done: %s refused (unticked=%s, running=%s)", mandate_id,
                unticked, running)
    return 3


def _positive(n: Any) -> bool:
    return isinstance(n, (int, float)) and not isinstance(n, bool) and n > 0


def _open_work_mandate(store: "mandate.MandateStore"):
    """The calling agent's open work mandate as (record, id, requester, label), or an exit code."""
    mandate_id = (os.environ.get(mandate.ENV_MANDATE) or "").strip()
    if not mandate_id:
        print("refused: this session carries no mandate id — it was not started by the fleet "
              "with a mandate, so there is nothing to end", file=sys.stderr)
        return 2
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

    return record, mandate_id, _requester_seat(requester, store.all(), record.get("declared_at")), label


def _partial(store: "mandate.MandateStore", mandate_id: str, requester: str, label: str,
             line: str) -> int:
    """fleet-work-agent-done: tell the requester a partial result; end and stop nothing."""
    why_not = _post_to_requester(requester, f"[partial] {label} (mandate {mandate_id}): {line}",
                                 quiet=False)
    if why_not:
        print(f"not reported: the line did not reach {requester} ({why_not}). Nothing was kept.",
              file=sys.stderr)
        return 1
    try:
        kept = store.add_partial(mandate_id, line)
    except Exception as exc:  # noqa: BLE001 — the post is out; a store error is said, not raised
        logger.warning("set-fleet-mandate done: partial line not kept (%s)", type(exc).__name__)
        kept = f"the mandate store could not be written: {type(exc).__name__}"
    if kept:
        print(f"told {requester}, but the line was not kept on the mandate ({kept})",
              file=sys.stderr)
        return 0
    print(f"told {requester}; mandate {mandate_id} stays open and this session goes on")
    return 0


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
    store = mandate.MandateStore()
    checked = _open_work_mandate(store)
    if isinstance(checked, int):
        return checked
    record, mandate_id, requester, label = checked

    if getattr(args, "partial", False):
        return _partial(store, mandate_id, requester, label, line)

    from . import close_record
    # fleet-work-agent-done: measure BEFORE anything is posted, ended or stopped.
    try:
        open_work = close_record.open_work(record)
    except Exception as exc:  # noqa: BLE001 — a failed measurement refuses, below
        logger.warning("set-fleet-mandate done: open work measurement failed (%s)",
                       type(exc).__name__)
        open_work = {"unmeasured": f"error-{type(exc).__name__}"}
    work_value = open_work.get("value") if isinstance(open_work, dict) else None
    why = open_work.get("unmeasured") if isinstance(open_work, dict) else "malformed"
    if not isinstance(work_value, dict) and why not in _REFUSED_UNMEASURED_OK:
        # Only "nothing to measure" goes on. A measurement that FAILED says nothing about
        # the work, so it must not read as "none open".
        print(f"refused: open work could not be measured ({why}); nothing was ended. "
              + ("The change name on this mandate is not a plain folder name: declare the "
                 "change again (`set-fleet-mandate declare \"<goal>\" --change <name>`), or report "
                 "with --partial and ask the requester to end the mandate."
                 if why == "unsafe-change-name"
                 else "Report with --partial or fix the cause."), file=sys.stderr)
        logger.info("set-fleet-mandate done: %s refused (open work not measurable: %s)",
                    mandate_id, why)
        return 3
    unticked = work_value.get("unticked") if isinstance(work_value, dict) else 0
    running, running_why, commands = measure_running_commands()
    if _positive(unticked) or _positive(running):
        return _refuse_open_work(record, open_work, running, commands)
    if running is None and running_why != NO_SESSION:
        # There IS a session process and its commands could not be counted (a process tree
        # past the bounds, a failed read). A large tree is what heavy work looks like, so
        # this must not read as "nothing running".
        print(f"refused: background work could not be measured ({running_why}); nothing was "
              "ended. Report with --partial, or run the done step again when the session's "
              "commands have ended.", file=sys.stderr)
        logger.info("set-fleet-mandate done: %s refused (background work not measurable)",
                    mandate_id)
        return 3
    if not isinstance(work_value, dict):
        print(f"open work was not measured ({why}"
              + ("; no change is declared on this mandate" if why == "not-declared" else "") + ")")
    if running is None:
        print(f"background work was not measured ({running_why})")

    reported_at, report_measured = _check_already_reported(record, requester)
    if report_measured and reported_at is None and _claims_sent_elsewhere(line):
        # B-302: measured 2026-12-03 — review workers posted "[done] ... findings sent to
        # requester on the bus" without ever sending a message, then stop-on-done ended
        # the sessions and lost the findings. Refuse so the session stays alive to send them.
        print(
            f"refused: your done line claims results were delivered elsewhere, but no bus message "
            f"from this session to {requester} was found since mandate {mandate_id} started. "
            f"Nothing was posted, ended or stopped. Send the full result to {requester} on "
            f"the bus first, write the concrete outcome directly without claiming a separate bus "
            f"post, or report unfinished work with `set-fleet-mandate done --partial \"<what is left>\"`.",
            file=sys.stderr,
        )
        logger.info("set-fleet-mandate done: %s refused (unverified claimed report)", mandate_id)
        return 3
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
    f.add_argument("line", help="one line: what was done (with --partial: what is left)")
    f.add_argument("--partial", action="store_true",
                   help="report a partial result: tell the requester, keep the mandate and session")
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
