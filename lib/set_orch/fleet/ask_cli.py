"""`set-fleet-ask` — ask another project for something, in one command.

    set-fleet-ask <project> "<request>" [--subject "…"] [--question]
    set-fleet-ask <project> "<text>" --fact [--re <ts>]
    set-fleet-ask <project> "<request>" --batch [daily|release]
    set-fleet-ask --flush <project>
    set-fleet-ask --list

What it replaces: opening the other project by hand, telling that session to wait on the
bus, and then talking. What it does, in order:

1. finds this session's own bus seat;
2. asks the dashboard to resolve the project's desk — the one session that answers for the
   project — starting it when none is live, and to open an engagement;
3. sends the request on the bus **as this session**, addressed to the desk's seat, so the
   reply comes back here through the bus's own rule;
4. reports where the request is on the bus, which turns the engagement `open`.

The request text goes to the bus and nowhere else. The dashboard is told only a short
subject, and only if one is given.

`--fact` is the other route, for a message that asks for nothing — a report, a thank-you, a
notice. It sends a FACT addressed to the project by name and does none of the above: no
resolution, no engagement, and so no desk is ever started for it (B-259, fleet-ask-fact).
Measured 2026-11-28: a "done, thanks" report sent as a request cold-started two desks to
answer "nothing to do", and a fleet-wide notice sent as 30 requests started about a dozen.

`--batch` is for a request that can wait (fleet-ask-batch): an update of another project's page,
registry or docs after each change, say. It goes on the bus at once, addressed to the project,
and is recorded as `held` — no desk is started for it. The fleet hands it to the project's desk
the moment one is live, and otherwise at the daily flush time (`fleet_batch_flush_at`), all of
that project's held requests to ONE desk. `--batch release` waits for `--flush <project>`, which
a sender runs at its release (7 days at most). Measured 2026-11-28: 110 cold desk starts in
five days would have been at most 61 with one start per project per day.

Exit codes: 0 sent · 1 not sent (the reason is printed) · 2 usage · 3 this session has no
bus seat.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import bus_addressed

logger = logging.getLogger(__name__)

DEFAULT_API = "http://127.0.0.1:7400"
SAC = "sac"

#: Resolution may start a desk and wait for its bus seat (bounded at 60 s on the other side).
RESOLVE_TIMEOUT_SECONDS = 100
SUBJECT_MAX = 80

Http = Callable[[str, str, Optional[Dict[str, Any]], float], Tuple[int, Any]]
Run = Callable[..., Any]


def _api_base() -> str:
    return (os.environ.get("SET_WEB_URL") or DEFAULT_API).rstrip("/")


def _http(method: str, path: str, body: Optional[Dict[str, Any]], timeout: float) -> Tuple[int, Any]:
    """(status, json). Status 0 means the dashboard could not be reached at all."""
    request = urllib.request.Request(
        _api_base() + path, method=method,
        data=json.dumps(body).encode("utf-8") if body is not None else None,
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read() or b"{}")
        except ValueError:
            return exc.code, {"detail": exc.reason}
    except (urllib.error.URLError, OSError) as exc:
        return 0, {"detail": f"the dashboard could not be reached at {_api_base()}: {exc}"}


def own_seat(session_id: Optional[str], *, run: Run = subprocess.run,
             cwd: Optional[str] = None) -> Optional[str]:
    """This session's seat on the bus, from the bus's own machine-readable list.

    The bus's `self` field wins when it is there: the bus names the caller's seat by the
    owning window, which survives a `/clear`, while the session id does not (B-260, measured
    2026-11-28: after a clear the id was new and the seat still carried the old one, so the
    id match found nothing). Without `self` the session id is matched, as before.
    """
    try:
        kw: Dict[str, Any] = {"cwd": cwd} if cwd else {}
        done = run([SAC, "agents", "--json"], capture_output=True, text=True, timeout=20, **kw)
        data = json.loads(done.stdout or "{}") if getattr(done, "returncode", 1) == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    self_seat = data.get("self")
    if isinstance(self_seat, str) and "#" in self_seat:
        return self_seat
    if not session_id:
        # B-469: an `agy` caller has no session id in its environment, so the bus knows it by
        # the bare name. That seat reads and answers; only a name the bus really holds counts.
        return bus_addressed.sessionless_seat(name=self_seat) if isinstance(self_seat, str) else None
    for agent in data.get("agents") or []:
        for seat in agent.get("seats") or []:
            if seat.get("session") == session_id and seat.get("seat"):
                return str(seat["seat"])
    return None


def session_root(env: Optional[Dict[str, str]] = None,
                 record_dir: Optional[str] = None) -> Optional[str]:
    """The directory this session was started in, from its native session record.

    `sac` names the caller from its cwd, so a call from a scratch directory outside the
    project tree finds no seat even though the project is enrolled (B-262, measured
    2026-11-28 and again 2026-11-29). `CLAUDE_PID` reaches every Bash call, and the record
    `~/.claude/sessions/<pid>.json` carries the session's own `cwd`. None when unknown.
    """
    env = os.environ if env is None else env
    pid = (env.get("CLAUDE_PID") or "").strip()
    if not pid.isdigit():
        return None
    base = record_dir or os.path.join(os.path.expanduser("~"), ".claude", "sessions")
    try:
        with open(os.path.join(base, f"{pid}.json"), encoding="utf-8") as fh:
            cwd = json.load(fh).get("cwd")
    except (OSError, ValueError, AttributeError) as exc:
        logger.debug("set-fleet-ask: no session record for pid %s: %s", pid, type(exc).__name__)
        return None
    return cwd if isinstance(cwd, str) and os.path.isdir(cwd) else None


def find_seat(session_id: Optional[str], *, run: Run = subprocess.run,
              env: Optional[Dict[str, str]] = None,
              record_dir: Optional[str] = None) -> Tuple[Optional[str], Optional[str]]:
    """`(seat, outside)`: the seat from here, else from the session's own root.

    `outside` names the session root when the call came from a different directory and
    the seat still could not be found, so the refusal can say where the caller is instead
    of telling an enrolled project to enrol.
    """
    seat = own_seat(session_id, run=run)
    if seat:
        return seat, None
    root = session_root(env, record_dir)
    try:
        here = os.path.realpath(os.getcwd())
    except OSError:
        here = None
    if not root or os.path.realpath(root) == here:
        return None, None
    seat = own_seat(session_id, run=run, cwd=root)
    if seat:
        logger.info("set-fleet-ask: seat %s found from the session root %s (cwd %s)", seat, root, here)
        return seat, None
    return None, root


def _detail(payload: Any) -> Dict[str, Any]:
    """A refusal's `{reason, detail, …}` whether FastAPI wrapped it in `detail` or not."""
    inner = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(inner, dict):
        return inner
    return {"reason": None, "detail": inner if isinstance(inner, str) else str(payload)}


#: What the bus says when the addressee shares several rooms with the sender.
ROOM_REQUIRED = "`room` is required"
#: B-380: the bus picked the pair's project room, and the desk's new seat is not in it.
SEAT_NOT_IN_ROOM = "send: nobody in "


def _dm_room(seat: str, *, run: Run) -> Optional[str]:
    """The room of two between this session and `seat` (opened if needed), or None."""
    try:
        done = run([SAC, "dm", seat], capture_output=True, text=True, timeout=30)
        if getattr(done, "returncode", 1) != 0:
            return None
        room = json.loads(done.stdout or "{}").get("room")
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError) as exc:
        logger.warning("set-fleet-ask: opening a room of two raised %s", type(exc).__name__)
        return None
    return room if isinstance(room, str) and room else None


def _send_with_room_fallback(
    send_args: List[str], target: str, *, run: Run, tail_flags: Optional[List[str]] = None
) -> Tuple[Any, Optional[Dict[str, Any]]]:
    """Send on the bus addressed to `target`, falling back to a DM room if needed (B-338, B-380).

    When `sac send` refuses with `ROOM_REQUIRED` or `SEAT_NOT_IN_ROOM`, opens a room of two
    via `sac dm <target>` and retries inside it. If that newly-created `dm-` room still has
    `(nobody yet)` and refuses `--to <target>`, retries in that two-party `dm-` room without
    `--to` (as `sac` itself instructs for an empty room of two).
    """
    extra = list(tail_flags or [])
    done = run([SAC, "send", *send_args, "--to", target, *extra],
               capture_output=True, text=True, timeout=60)
    refused = (getattr(done, "stderr", "") or "") if getattr(done, "returncode", 1) != 0 else ""
    if ROOM_REQUIRED in refused or SEAT_NOT_IN_ROOM in refused:
        room = _dm_room(target, run=run)
        if room:
            logger.info("set-fleet-ask: the bus needed a room; sending in a room of two")
            done = run([SAC, "send", room, *send_args, "--to", target, *extra],
                       capture_output=True, text=True, timeout=60)
            refused2 = (getattr(done, "stderr", "") or "") if getattr(done, "returncode", 1) != 0 else ""
            if SEAT_NOT_IN_ROOM in refused2 and "(nobody yet)" in refused2 and room.startswith("dm-"):
                logger.info("set-fleet-ask: room of two has no member yet; sending without --to (B-338)")
                done = run([SAC, "send", room, *send_args, *extra],
                           capture_output=True, text=True, timeout=60)
    sent = json.loads(done.stdout or "{}") if getattr(done, "returncode", 1) == 0 else None
    return done, sent


def ask(project: str, text: str, *, seat: str, kind: str = "REQUEST", subject: Optional[str] = None,
        http: Http = _http, run: Run = subprocess.run, out=None, err=None) -> int:
    """Resolve, send as the asker, report. Returns the exit code."""
    # Resolved at call time: a default bound at definition would keep the stream that
    # existed at import, which is not the one a caller (or a test) is reading.
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    body: Dict[str, Any] = {"project": project, "requested_by": seat, "kind": kind}
    if subject:
        body["subject"] = " ".join(subject.split())[:SUBJECT_MAX]
    status, payload = http("POST", "/api/fleet/desks/resolve", body, RESOLVE_TIMEOUT_SECONDS)
    if status != 200:
        refusal = _detail(payload)
        reason = refusal.get("reason")
        print(f"not sent — {reason or 'refused'}: {refusal.get('detail')}", file=err)
        for item in refusal.get("open") or []:
            print(f"  open: {item.get('id')} → {item.get('project')} "
                  f"({item.get('state')}, {int(item.get('age_seconds') or 0)} s) {item.get('subject') or ''}",
                  file=err)
        return 1

    engagement_id = payload["engagement_id"]
    desk = payload["desk"]
    try:
        done, sent = _send_with_room_fallback([kind, text], desk["seat"], run=run)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("set-fleet-ask: the bus send raised %s", type(exc).__name__)
        done, sent = None, None
    if not isinstance(sent, dict) or not sent.get("room") or not sent.get("ts"):
        http("POST", f"/api/fleet/engagements/{engagement_id}/failed", {"reason": "send-failed"}, 20)
        why = (getattr(done, "stderr", "") or "").strip().splitlines()[-1:] if done is not None else []
        print(f"not sent — the bus refused the send to {desk['seat']}"
              + (f": {why[0]}" if why else ""), file=err)
        return 1

    status, _ = http("POST", f"/api/fleet/engagements/{engagement_id}/sent",
                     {"room": sent["room"], "ts": sent["ts"]}, 20)
    if status != 200:
        # The request IS on the bus; only the record is behind. Say so rather than fail.
        print(f"sent, but the engagement {engagement_id} was not recorded as open "
              f"(the dashboard answered {status})", file=err)
    how = "started for this request" if desk.get("started") else "already running"
    print(f"{engagement_id}: sent to {project}'s desk {desk['seat']} ({how}). "
          "The reply arrives on the bus, linked to your request.", file=out)
    return 0


def batch(project: str, text: str, *, seat: str, mode: str = "daily", kind: str = "REQUEST",
          subject: Optional[str] = None, http: Http = _http, run: Run = subprocess.run,
          out=None, err=None) -> int:
    """Send the request now, record it as held. Resolves nothing, starts nothing."""
    import datetime as _dt

    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    body: Dict[str, Any] = {"project": project, "requested_by": seat, "kind": kind, "mode": mode}
    if subject:
        body["subject"] = " ".join(subject.split())[:SUBJECT_MAX]
    status, payload = http("POST", "/api/fleet/engagements/hold", body, 30)
    if status != 200:
        refusal = _detail(payload)
        print(f"not sent — {refusal.get('reason') or 'refused'}: {refusal.get('detail')}", file=err)
        return 1
    engagement_id = payload["engagement_id"]
    # A held request must wake nobody until it is released. Sent as a REQUEST it woke a live,
    # mandate-bound session of the project, which declined it (measured 2026-11-28, 20:2x). So
    # it travels as a quiet FACT carrying a marker line; the engagement stays a REQUEST and the
    # desk it is released to is pointed at this entry.
    body_text = (f"[held {kind} for {project}'s desk — engagement {engagement_id}; the fleet hands "
                 f"it over when the desk is live. Not for any other session.]\n{text}")
    try:
        done, sent = _send_with_room_fallback(["FACT", body_text], project, run=run, tail_flags=["--quiet"])
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("set-fleet-ask --batch: the bus send raised %s", type(exc).__name__)
        done, sent = None, None
    if not isinstance(sent, dict) or not sent.get("room") or not sent.get("ts"):
        http("POST", f"/api/fleet/engagements/{engagement_id}/withdraw", None, 20)
        why = (getattr(done, "stderr", "") or "").strip().splitlines()[-1:] if done is not None else []
        print(f"not sent — the bus refused the request to {project}" + (f": {why[0]}" if why else ""),
              file=err)
        return 1
    status, _ = http("POST", f"/api/fleet/engagements/{engagement_id}/sent",
                     {"room": sent["room"], "ts": sent["ts"]}, 20)
    if status != 200:
        print(f"sent, but the engagement {engagement_id} did not record where (the dashboard "
              f"answered {status})", file=err)
    until = (payload.get("engagement") or {}).get("hold_until")
    when = (_dt.datetime.fromtimestamp(until).strftime("%Y-%m-%d %H:%M")
            if isinstance(until, (int, float)) else "its release")
    how = ("until you run `set-fleet-ask --flush " + project + "`" if mode == "release"
           else f"until {when}")
    print(f"{engagement_id}: on the bus for {project}, held {how} — or until its desk is live. "
          "No desk was started for it.", file=out)
    return 0


def flush(project: str, *, http: Http = _http, out=None, err=None) -> int:
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    status, payload = http("POST", "/api/fleet/engagements/flush", {"project": project}, 30)
    if status != 200:
        print(f"could not flush {project}: {_detail(payload).get('detail')}", file=err)
        return 1
    ids = payload.get("released") or []
    if not ids:
        print(f"nothing is held for {project}; nothing was started.", file=out)
    else:
        print(f"{len(ids)} held request(s) for {project} are due now; the fleet hands them to one "
              "desk within a minute.", file=out)
    return 0


def tell(project: str, text: str, *, seat: str, re_ts: Optional[str] = None,
         quiet: Optional[bool] = None, run: Run = subprocess.run, out=None, err=None) -> int:
    """Send a FACT to `project`, as this session. Never resolves, records or starts anything.

    Addressed to the project by NAME, not to a desk seat: finding the seat is resolution, and
    resolution is what starts a desk. The bus routes a project-addressed entry into the
    relation room (opening it if needed), where the project's next session reads it.
    """
    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    tail_flags: List[str] = []
    if re_ts:
        tail_flags += ["--re", re_ts]
    # A closer (`--re`) wakes nobody: the bus delivers it at the next read (`--quiet`, measured
    # 2026-11-28: a "nothing to do" answer woke a 470 k-token asker twice). A fact without
    # `--re` keeps the bus's waking rule, because a notice may need to interrupt.
    if quiet if quiet is not None else bool(re_ts):
        tail_flags.append("--quiet")
    try:
        done, sent = _send_with_room_fallback(["FACT", text], project, run=run, tail_flags=tail_flags)
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.warning("set-fleet-ask --fact: the bus send raised %s", type(exc).__name__)
        done, sent = None, None
    if not isinstance(sent, dict) or not sent.get("room") or not sent.get("ts"):
        why = (getattr(done, "stderr", "") or "").strip().splitlines()[-1:] if done is not None else []
        print(f"not sent — the bus refused the fact to {project}" + (f": {why[0]}" if why else ""),
              file=err)
        return 1
    logger.info("set-fleet-ask --fact: %s -> %s in %s", seat, project, sent["room"])
    print(f"fact sent to {project} in {sent['room']} at {sent['ts']} — no desk was started, "
          "nothing waits for an answer.", file=out)
    return 0


def list_own(seat: str, *, http: Http = _http, out=None, err=None, as_json: bool = False) -> int:
    from urllib.parse import quote

    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err

    status, payload = http("GET", f"/api/fleet/engagements?asker={quote(seat, safe='')}", None, 30)
    if status != 200:
        print(f"could not list engagements: {_detail(payload).get('detail')}", file=err)
        return 1
    if as_json:
        print(json.dumps(payload), file=out)
        return 0
    rows = payload.get("engagements") or []
    if not rows:
        print("(no engagements)", file=out)
    for row in rows:
        mark = " ⚠ waiting" if row.get("waiting") else ""
        if row.get("state") == "held" and isinstance(row.get("hold_until"), (int, float)):
            import datetime as _dt
            mark = f" (until {_dt.datetime.fromtimestamp(row['hold_until']).strftime('%m-%d %H:%M')})"
        if row.get("state") == "answered" and row.get("answer_ts"):
            # B-311: an answer read before a /clear is not in `sac inbox` afterwards.
            mark = f"  at {row['answer_ts']} — read it: set-fleet-ask --show {row.get('id')}"
        age = int(row.get("age_seconds") or 0)
        print(f"{row.get('id')}  {row.get('state'):<10} {row.get('project'):<24} {age:>6} s"
              f"{mark}  {row.get('subject') or ''}", file=out)
    if payload.get("measured") is False:
        print("(the bus could not be read: states shown as unmeasured were not checked)", file=out)
    return 0


def show_own(seat: str, engagement_id: str, *, http: Http = _http, out=None, err=None,
             store_root: Optional[Any] = None) -> int:
    """One engagement of this seat: its state, where it was asked and answered, and the answer.

    B-311: a session cleared after reading an answer cannot see it in `sac inbox`; this is the
    one call that shows whether its wait is over, and what the answer said.
    """
    from urllib.parse import quote
    from . import engagement as engagement_mod

    out = sys.stdout if out is None else out
    err = sys.stderr if err is None else err
    status, payload = http("GET", f"/api/fleet/engagements?asker={quote(seat, safe='')}", None, 30)
    if status != 200:
        print(f"could not read engagements: {_detail(payload).get('detail')}", file=err)
        return 1
    row = next((r for r in payload.get("engagements") or [] if r.get("id") == engagement_id), None)
    if row is None:
        print(f"{engagement_id}: not an engagement of {seat} (see set-fleet-ask --list)", file=err)
        return 1
    print(f"{row['id']}  {row.get('state')}  {row.get('kind')} to {row.get('project')}"
          f"  desk {row.get('desk_seat') or row.get('desk_label') or '-'}", file=out)
    print(f"asked     {row.get('ts') or '-'}  in {row.get('room') or '-'}", file=out)
    if row.get("state") != "answered" or not row.get("answer_ts") or not row.get("room"):
        print("answered  not yet — the wait is still open", file=out)
        return 0
    print(f"answered  {row['answer_ts']}  — the wait is OVER", file=out)
    try:
        text = engagement_mod.answer_entry(row["room"], row["answer_ts"], store_root=store_root)
    except engagement_mod.BusUnreadable as exc:
        print(f"(the room could not be read: {exc}; try `sac history {row['room']}`)", file=out)
        return 0
    print("", file=out)
    print(text if text else f"(no entry headed {row['answer_ts']} found; try `sac history {row['room']}`)",
          file=out)
    return 0


def main(argv: Optional[List[str]] = None, *, http: Http = _http, run: Run = subprocess.run) -> int:
    parser = argparse.ArgumentParser(
        prog="set-fleet-ask",
        description="Ask another project for something: finds or starts its desk and sends your request.")
    parser.add_argument("project", nargs="?")
    parser.add_argument("request", nargs="?")
    parser.add_argument("--subject", help="a short label for the map (never the request itself)")
    parser.add_argument("--question", action="store_true", help="send a QUESTION instead of a REQUEST")
    parser.add_argument("--fact", action="store_true",
                        help="a report, thanks or notice that asks for nothing: sent as a FACT, "
                             "starts no desk, records nothing")
    parser.add_argument("--re", help="with --fact: the timestamp of the entry this notice refers to "
                                      "(sent --quiet: it wakes nobody; does not close an open engagement — "
                                      "send a linked ANSWER to close a request)")
    parser.add_argument("--quiet", action="store_true",
                        help="with --fact: wake nobody; read at the recipient's next inbox")
    parser.add_argument("--batch", nargs="?", const="daily", choices=("daily", "release"),
                        help="a request that can wait: sent now, handed to the desk at the daily "
                             "flush or when the desk is live; starts nothing now")
    parser.add_argument("--flush", metavar="PROJECT",
                        help="hand every held request for PROJECT to its desk now")
    parser.add_argument("--list", action="store_true", help="this session's engagements")
    parser.add_argument("--show", metavar="ID",
                        help="one of this session's engagements: state, room, and the answer's text")
    parser.add_argument("--json", action="store_true", help="with --list: machine-readable")
    parser.add_argument("--from", dest="seat",
                        help="this session's bus seat (default: looked up). A caller with no "
                             "session (a timer, a script) passes its own name here; when "
                             "SET_AGENT_NAME is unset it also becomes the bus identity of the sends")
    # Intermixed: with plain parse_args an option between the project and the text made argparse
    # give the text up as "unrecognized arguments" (B-471).
    args = parser.parse_intermixed_args(argv)
    if args.seat and not os.environ.get("SET_AGENT_NAME"):
        # Measured 2026-12-05: a systemd timer inside the asker's own project passed --from,
        # but sac took it for the project itself, so the send to that project's desk needed a
        # room and the room-of-two fallback answered "that is you". --from only reached the
        # engagement record. The bus identity is the seat's name part.
        from .engagement import project_of
        os.environ["SET_AGENT_NAME"] = project_of(args.seat)
        logger.info("set-fleet-ask: --from %s sets the bus identity %s", args.seat,
                    os.environ["SET_AGENT_NAME"])
    if args.flush:
        if args.project or args.request or args.fact or args.batch:
            print("--flush takes only the project", file=sys.stderr)
            parser.print_usage(sys.stderr)
            return 2
        return flush(args.flush, http=http)
    if args.batch and args.fact:
        print("--batch is a request held for later; --fact asks for nothing — pick one", file=sys.stderr)
        parser.print_usage(sys.stderr)
        return 2
    if args.fact and (args.question or args.subject):
        print("--fact asks for nothing, so it takes neither --question nor --subject", file=sys.stderr)
        parser.print_usage(sys.stderr)
        return 2
    if (args.re or args.quiet) and not args.fact:
        print("--re goes with --fact", file=sys.stderr)
        parser.print_usage(sys.stderr)
        return 2

    if args.fact and args.project and (args.request or "").strip():
        # A fact needs no seat of ours: the bus names the sender itself, and nothing here
        # records who sent it (B-260 — a cleared session must still be able to report).
        return tell(args.project, args.request, seat=args.seat or "(the bus decides)",
                    re_ts=args.re, quiet=True if args.quiet else None, run=run)
    outside = None
    seat = args.seat
    if not seat:
        seat, outside = find_seat(os.environ.get("CLAUDE_CODE_SESSION_ID"), run=run)
    if not seat:
        if outside:
            print(f"no seat on the bus from {os.getcwd()}, nor from this session's own directory "
                  f"{outside}. Run it from inside an enrolled project, or pass --from <seat>.",
                  file=sys.stderr)
        else:
            print("this session has no seat on the bus, so it cannot be answered. Enrol the project "
                  "(`sac install`), or pass --from <seat>.", file=sys.stderr)
        return 3
    if args.show:
        return show_own(seat, args.show, http=http)
    if args.list:
        return list_own(seat, http=http, as_json=args.json)
    if not args.project or not (args.request or "").strip():
        parser.print_usage(sys.stderr)
        return 2
    if args.batch:
        return batch(args.project, args.request, seat=seat, mode=args.batch,
                     kind="QUESTION" if args.question else "REQUEST", subject=args.subject,
                     http=http, run=run)
    return ask(args.project, args.request, seat=seat,
               kind="QUESTION" if args.question else "REQUEST", subject=args.subject,
               http=http, run=run)


if __name__ == "__main__":
    sys.exit(main())
