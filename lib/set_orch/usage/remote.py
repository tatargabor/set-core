"""Token usage of remote hosts, read over ssh with the collector's own file.

The local collector (`history.py`) answers "how it moved on this machine";
this module answers the same question for hosts named in machine config. The
counting is ONE implementation, not two: a scan ships `history.py` itself to
the host's `python3 -` as standard input and reads one JSON report back, so a
host and this machine cannot drift apart on what "a request counted once"
means (the by-hand research script had already drifted once — it keyed on
`requestId` only and read GLM as unused).

Four properties are behaviour, not implementation detail:

- **A host name is machine config, never code or a committed file.** The list
  comes from `usage_history.hosts` and is re-read before every round, so a
  change takes effect without a restart. Nothing is installed, written or
  kept on the host; the scan writes nothing there.
- **The report is untrusted input.** It feeds the same arithmetic an
  unbounded figure once took a 500 down with, so `parse_report` checks all of
  it before any part is counted, and one bad cell rejects the whole report —
  a partly counted report is an under-count nobody can see.
- **A host that was not read is never a quiet host.** `scanning` until one
  scan succeeded, `ready` after; a failed scan keeps the last good counts and
  names its error word, so "old counts" and "nothing was spent" cannot fold
  into each other.
- **The alias never travels.** It lives in machine config and in the argv of
  the scan; the answers carry the operator's own label for the host and
  nothing else, and what the host writes to its error stream is never read —
  a traceback can quote a directory, and what is never read cannot be logged.
"""

from __future__ import annotations


import hashlib
import json
import logging
import os
import re
import selectors
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional, Tuple

from .. import heavy_runs, local_config
from . import history
from .history import FAMILY_ORDER, REPORT_VERSION, UsageHistory, _iso

logger = logging.getLogger(__name__)

#: One round every five minutes. A round is a FULL pass on the host (see the
#: design: an incremental scan would double-count a request whose later lines
#: land after the cut), and a cold pass over a heavy user's transcripts took
#: about 15 s — finer than the chart's 5-minute buckets would be invisible.
REMOTE_INTERVAL_SECONDS = 300

#: A scan ends after this at most, counted on this machine's monotonic clock.
SCAN_TIMEOUT_S = 120.0

#: The report's size cap. A report is eight days of 5-minute buckets; 16 MB
#: is orders of magnitude above that, and anything bigger is a host printing
#: something that is not a report.
MAX_REPORT_BYTES = 16 * 1024 * 1024

#: The ceiling of one figure in a report — above the per-record 10^12 because
#: a cell is a SUM, and below anything a float overflow could hide behind.
CELL_CEILING = 10 ** 15

#: A host name: the operator's own label, and all the answer ever carries.
_NAME_RE = re.compile(r"[A-Za-z0-9._-]{1,32}")

#: A report's error word: one word, no text from the host.
_ERROR_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


@dataclass(frozen=True)
class RemoteHost:
    """One configured host: the operator's label and the ssh alias for it.

    The alias crosses no boundary this module draws: it stays in machine
    config, in the scan's argv, and in this object — never in an answer, a
    log line or a report.
    """
    name: str
    ssh: str


def configured_hosts(get: Callable = local_config.get,
                     heavy_hosts: Optional[Callable] = None,
                     skipped: Optional[List[int]] = None) -> List[RemoteHost]:
    """`usage_history.hosts` as usable hosts: a JSON string or a parsed list.

    An entry is either a string naming a `heavy_runs.hosts` entry — whose ssh
    alias is reused, so the alias lives in one place — or an object with
    `name` and `ssh` of its own. The list is its own opt-in on purpose: a
    heavy-run host is not always a host where Claude runs, and scanning every
    one of them costs an ssh each round.

    Every skip warns, naming the reason and at most the entry's NAME — never
    its alias, which is the one thing here that is not the operator's label.
    `skipped`, when a list, receives the INDEX of every entry skipped by any
    rule (a reference naming no heavy-run host included): its length is the
    skip count, which `hosts_with_skips` hands to the collector so a partly
    unusable list can show as `entries-skipped`. What the function RETURNS to
    a caller that passes no `skipped` is unchanged.
    """
    raw = get("usage_history.hosts", default=None)
    if raw in (None, ""):
        return []
    try:
        items = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        # Not a warning-and-empty: an unreadable list is the operator's config
        # being broken, and "no hosts" would silently drop every host's counts.
        raise ConfigUnreadable("usage_history.hosts is not valid JSON")
    if not isinstance(items, list):
        # The same reasoning as invalid JSON, for the other broken shape: valid
        # JSON that is not a list (an object, a number, `null`) is a broken
        # config, not "no hosts" — the two broken cases must behave the same.
        raise ConfigUnreadable("usage_history.hosts is not a list")

    def _skip(index: int) -> None:
        """Report a skipped entry to the caller that asked for the count."""
        if skipped is not None:
            skipped.append(index)

    accepted: List[RemoteHost] = []
    seen = set()
    # N-9: the heavy-run resolution (the raw read, the parse and the alias
    # map) happens ONCE per call, on the first reference entry, and later
    # reference entries reuse it — two entries of one read cannot see
    # different heavy-run values.
    aliases: Optional[Dict[str, str]] = None
    for index, item in enumerate(items):
        if isinstance(item, str):
            # The pattern is checked BEFORE anything can quote the entry: a
            # string that is not a host-shaped name may be anything (an ssh
            # alias the operator put in the wrong list), and the log quoting
            # it would carry it out of machine config.
            if not _NAME_RE.fullmatch(item):
                logger.warning("usage remote: host entry %d that is not 1-32 "
                               "characters of letters, digits, '.', '_' or "
                               "'-' is skipped", index)
                _skip(index)
                continue
            # Resolved lazily — on the first reference, not on import — so a
            # list of object entries never reads the heavy-run config at all.
            if aliases is None:
                if heavy_hosts is None:
                    # F-1: the raw heavy-run list is read HERE, not only through
                    # `heavy_runs.hosts()`: that reader swallows a broken config
                    # into "no hosts", which would make every reference host
                    # vanish with its counts and nothing would name the cause —
                    # an under-count that looks like a complete one. A key that
                    # is present but unreadable (invalid JSON, or valid JSON
                    # that is not a list) raises instead; an unset key is
                    # readable and simply has no hosts, so the reference is
                    # skipped as today.
                    #
                    # N-E: the key is read ONCE per call. The raw value the
                    # check above validated is the value the hosts are
                    # resolved from, handed back to `heavy_runs.hosts`
                    # through a getter that serves it — so an edit between
                    # two reads cannot validate one value and resolve
                    # another (every reference skipped, counts wiped).
                    raw_heavy = get(heavy_runs.K + "hosts", default=None)
                    if raw_heavy not in (None, ""):
                        try:
                            heavy_items = (json.loads(raw_heavy)
                                           if isinstance(raw_heavy, str) else raw_heavy)
                        except ValueError:
                            raise ConfigUnreadable(
                                "heavy_runs.hosts is not valid JSON")
                        if not isinstance(heavy_items, list):
                            raise ConfigUnreadable(
                                "heavy_runs.hosts is not a list")
                        heavy_list = heavy_runs.hosts(
                            lambda key, default=None, **kwargs: raw_heavy)
                    else:
                        if (get is local_config.get
                                and os.environ.get(local_config.env_key(heavy_runs.K + "hosts")) is None
                                and local_config.machine_file_state() == "unreadable"):
                            raise ConfigUnreadable(
                                "the machine's config file cannot be read as a whole")
                        heavy_list = []
                else:
                    heavy_list = heavy_hosts()
                aliases = {host.name: host.ssh for host in heavy_list}
            name = item
            if name not in aliases:
                # The entry itself is never quoted: a string that names no
                # heavy-run host may be an ssh alias the operator typed in the
                # wrong list, and the log quoting it would carry it out of
                # machine config. The rule and the position say which entry.
                logger.warning("usage remote: host entry %d names no "
                               "heavy_runs host; skipped", index)
                _skip(index)
                continue
            alias = aliases[name]
        elif isinstance(item, dict):
            name = item.get("name")
            alias = item.get("ssh")
        else:
            logger.warning("usage remote: host entry %d that is neither a "
                           "name nor an object is skipped", index)
            _skip(index)
            continue
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name):
            logger.warning("usage remote: host entry %d with a name that is "
                           "not 1-32 characters of letters, digits, '.', '_' "
                           "or '-' is skipped", index)
            _skip(index)
            continue
        if name in ("local", "all"):
            # Reserved source names; a host taking one would shadow a source
            # the endpoint promises. The rule and the index say which entry;
            # the name itself is never quoted (S-1).
            logger.warning("usage remote: host entry %d with a reserved name "
                           "is skipped", index)
            _skip(index)
            continue
        if name in seen:
            logger.warning("usage remote: host entry %d repeats an earlier "
                           "entry; skipped", index)
            _skip(index)
            continue
        if not isinstance(alias, str) or not alias or alias.startswith("-"):
            logger.warning("usage remote: host entry %d with no usable ssh "
                           "alias is skipped", index)
            _skip(index)
            continue
        try:
            alias.encode("utf-8")
        except UnicodeEncodeError:
            # W-A: a lone surrogate loads out of VALID JSON; kept, it would
            # raise out of the alias digest inside the round's locked
            # section and stop every host from being scanned. Its own
            # counted rule, so the round can say `entries-skipped`; the rule
            # and the index say which entry, never the alias itself.
            logger.warning("usage remote: host entry %d with an ssh alias "
                           "that cannot be encoded is skipped", index)
            _skip(index)
            continue
        seen.add(name)
        accepted.append(RemoteHost(name=name, ssh=alias))
    return accepted


class ConfigUnreadable(RuntimeError):
    """`usage_history.hosts` exists but cannot be parsed.

    A config that cannot be read is NOT an empty list: an empty list means
    "no hosts", an unreadable one means "the operator's config is broken",
    and dropping every host over it would erase counts that are still good.
    The caller keeps the previous host list for the round.
    """


class HostListing(NamedTuple):
    """What one read of the host list produced: the usable hosts, and how
    many entries of the list that read skipped (N-B).

    A small NAMED type on purpose: the collector tells it from a plain list
    or tuple an injected `hosts` callable may return — by the type, never by
    `isinstance(…, tuple)`, which a plain tuple of two hosts would satisfy
    and then unpack into nonsense.
    """
    hosts: List[RemoteHost]
    skipped: int


def hosts_with_skips(get: Callable = local_config.get,
                     heavy_hosts: Optional[Callable] = None) -> HostListing:
    """`configured_hosts` plus the count of entries its read skipped.

    The form the collector reads the list in: the hosts AND the skip count
    out of one call, so a list that was read but is partly unusable can show
    as `entries-skipped` without a second config read. Raises exactly what
    `configured_hosts` raises — an unreadable list never reaches the count.
    """
    skipped: List[int] = []
    hosts = configured_hosts(get=get, heavy_hosts=heavy_hosts, skipped=skipped)
    return HostListing(hosts, len(skipped))


def _alias_digest(alias: str) -> str:
    """A one-way digest of an ssh alias (W-1): the collector's memory must
    not carry the alias itself, only enough to notice that the machine under
    a host's name changed — sha256 of the alias bytes, hex, kept whole.
    `errors="surrogatepass"` so the digest can NEVER raise (W-A): the skip
    rule keeps an unencodable alias out of the collector, and this is the
    second line, not the first."""
    return hashlib.sha256(
        alias.encode("utf-8", errors="surrogatepass")).hexdigest()


class MalformedReport(ValueError):
    """A report that is not well formed; fixed word, never the report's text."""


def _reject_constant(_name: str) -> None:
    raise ValueError("json-constant")


def _reject_duplicate_keys(pairs):
    """`json.loads` keeps the LAST of repeated keys and drops the rest.

    A repeated key at any depth is a report whose one part was counted and
    another silently discarded — an under-count with no word. Raising here
    makes the whole scan `report-malformed`, as any deviation must.
    """
    seen = set()
    for key, _value in pairs:
        if key in seen:
            raise MalformedReport("report-duplicate-key")
        seen.add(key)
    return dict(pairs)


def _figure(item: object, word: str) -> int:
    if isinstance(item, bool) or not isinstance(item, int):
        raise MalformedReport(word)
    if item < 0 or item > CELL_CEILING:
        raise MalformedReport(word)
    return item


def parse_report(data: bytes) -> Dict[str, object]:
    """One host's report, checked as untrusted input before any part is used.

    Every failure raises `MalformedReport` with a fixed short word — never
    text from the report, which is the host's to write and ours to distrust.
    The checks follow the spec's requirement exactly: known version, bucket
    starts that are non-negative multiples of 300, known families, six
    integers from 0 to 10^15 and not booleans per vector, bounded model name
    lists, non-negative integer counts, an absent-or-one-word error. A key
    the report does not define is dropped silently; a dropped key is the one
    deviation that does not reject the whole report.
    """
    if len(data) > MAX_REPORT_BYTES:
        raise MalformedReport("report-too-large")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise MalformedReport("report-not-utf8")
    try:
        # `parse_constant` raises on NaN/Infinity: json.loads would otherwise
        # accept them as floats, and a "figure" of NaN is not a figure.
        # `object_pairs_hook` raises on a repeated key at any depth, which the
        # loader would otherwise collapse into the last value.
        report = json.loads(text, parse_constant=_reject_constant,
                            object_pairs_hook=_reject_duplicate_keys)
    except MalformedReport:
        raise
    except Exception:
        # Not only ValueError: deeply nested text (b"[" * 200000 is well
        # under the size cap) makes the parser raise RecursionError. Whatever
        # the load raised, the host did not send a report.
        raise MalformedReport("report-not-json")
    if not isinstance(report, dict):
        raise MalformedReport("report-not-an-object")

    version = report.get("v")
    if isinstance(version, bool) or not isinstance(version, int) \
            or version != REPORT_VERSION:
        raise MalformedReport("report-version")

    # N5: `bucket_seconds` is stated and checked, not assumed. A report with
    # 600-second buckets counted as 300-second ones would fold wrong.
    stated = report.get("bucket_seconds")
    if isinstance(stated, bool) or not isinstance(stated, int) \
            or stated != history.BUCKET_SECONDS:
        raise MalformedReport("report-bucket-seconds")

    raw_buckets = report.get("buckets")
    if not isinstance(raw_buckets, dict):
        raise MalformedReport("report-buckets")
    buckets: Dict[int, Dict[str, List[int]]] = {}
    for key, families in raw_buckets.items():
        # At most 12 digits before `int()`: on Python 3.11+ a longer digit
        # string raises a plain ValueError ("Exceeds the limit"), and the
        # canonical form (`str(int(key)) == key`) rejects "0300", which would
        # otherwise silently overwrite the bucket "300" it duplicates.
        if not isinstance(key, str) or not re.fullmatch(r"[0-9]{1,12}", key) \
                or str(int(key)) != key:
            raise MalformedReport("report-bucket-key")
        start = int(key)
        if start % history.BUCKET_SECONDS != 0:
            raise MalformedReport("report-bucket-key")
        if not isinstance(families, dict):
            raise MalformedReport("report-bucket-value")
        checked: Dict[str, List[int]] = {}
        for family, vector in families.items():
            if family not in FAMILY_ORDER:
                raise MalformedReport("report-family")
            if not isinstance(vector, list) or len(vector) != 6:
                raise MalformedReport("report-vector")
            checked[family] = [_figure(item, "report-figure") for item in vector]
        buckets[start] = checked

    raw_models = report.get("models")
    if not isinstance(raw_models, dict):
        raise MalformedReport("report-models")
    models: Dict[str, List[str]] = {}
    for family, names in raw_models.items():
        if family not in FAMILY_ORDER:
            raise MalformedReport("report-models")
        if not isinstance(names, list) or len(names) > 64:
            raise MalformedReport("report-models")
        for name in names:
            # W-b / R-f: the ONE name rule is history's `_model_name_ok` — the
            # producer's and the parser's rules cannot drift apart. A name
            # that is not a non-empty printable string is rejected with the
            # whole report: kept, it would make every answer that includes it
            # fail to serialise (`"\ud800"`.isprintable() is already False,
            # so the lone-surrogate case needs no separate encode check).
            if not isinstance(name, str) or len(name) > 128 \
                    or not history._model_name_ok(name):
                raise MalformedReport("report-models")
        models[family] = list(names)

    counts: List[int] = []
    for key in ("unkeyed", "unreadable_files", "failed_lines"):
        value = report.get(key)
        # Bounded by the same ceiling as a cell: a count of thousands of
        # digits would flow into the sums and out of the JSON answer, where
        # serializing it raises on Python 3.11+.
        if isinstance(value, bool) or not isinstance(value, int) \
                or value < 0 or value > CELL_CEILING:
            raise MalformedReport("report-count")
        counts.append(value)

    last_error = report.get("last_error")
    if last_error is not None:
        if not isinstance(last_error, str) or not _ERROR_RE.fullmatch(last_error):
            raise MalformedReport("report-error")
    # Unknown top-level keys never reach the result: the result is built from
    # exactly the fields above, nothing copied across.
    return {
        "buckets": buckets,
        "models": models,
        "unkeyed": counts[0],
        "unreadable_files": counts[1],
        "failed_lines": counts[2],
        "last_error": last_error,
    }


def scan_argv(host: RemoteHost) -> List[str]:
    """The scan's argv: the collector's file over ssh, batch mode, bounded.

    The same ssh options as the heavy-run probe, and the alias after `--` so
    a name that starts with `-` cannot be read as an option.
    """
    return ["ssh", *heavy_runs.SSH_OPTS, "--", host.ssh, "python3 -"]


def _signal_group(process: subprocess.Popen, sig: int) -> None:
    """Signal the child's whole process group.

    The child runs in its own session (`start_new_session=True`), so an ssh
    `ProxyCommand` grandchild — not a child of ours, but in the group — ends
    with it instead of outliving the pipe it was given. `ProcessLookupError`
    from `killpg` means the GROUP is gone; the child itself may still be
    there (a popen without `start_new_session`), so the signal falls back to
    it and termination never becomes a silent no-op.
    """
    try:
        os.killpg(process.pid, sig)
    except OSError:
        try:
            process.send_signal(sig)
        except (OSError, ValueError):
            pass


def _end_process(process: subprocess.Popen, host_name: str) -> None:
    """Terminate the group, then kill it if it has not left within 3 s.

    Every wait is bounded: a process in uninterruptible sleep survives even
    SIGKILL, and an unbounded wait here would hold the scanning thread for
    good, freezing every host at its last state with no error word.
    """
    _signal_group(process, signal.SIGTERM)
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        _signal_group(process, signal.SIGKILL)
        _wait_after_kill(process, host_name)


def _wait_after_kill(process: subprocess.Popen, host_name: str) -> None:
    """Wait at most 5 s after SIGKILL; a survivor is warned about, not waited on."""
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        logger.warning("usage remote: scan of %s: pid %s did not end after "
                       "SIGKILL", host_name, process.pid)


def _exit_status(process: subprocess.Popen, host_name: str) -> Optional[int]:
    """The exit status, waited for bounded; killed if it does not come."""
    try:
        return process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        _signal_group(process, signal.SIGKILL)
        try:
            return process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            logger.warning("usage remote: scan of %s: pid %s did not end "
                           "after SIGKILL", host_name, process.pid)
            return process.returncode


def _read_report(process: subprocess.Popen, stop: threading.Event,
                 deadline: float, max_bytes: int) -> Tuple[bytes, Optional[str]]:
    """Read stdout until EOF, watching the stop, the deadline and the size.

    One loop holds all three limits: each turn checks the stop event and the
    deadline even when the pipe is quiet, and the bytes read so far even when
    it is not. Returns `(data, None)` on EOF, or `(b"", outcome)` when a
    limit was hit — the caller ends the process in that case.

    `selectors.DefaultSelector`, not `select.select`: this server is a
    long-lived process full of sockets, and `select()` fails outright once
    the pipe's fd is 1024 or higher. The output is collected in a bytearray:
    `bytes += chunk` is quadratic up to 16 MB while holding the GIL.
    """
    fd = process.stdout.fileno()
    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        while True:
            if stop.is_set():
                return b"", "stopped"
            if time.monotonic() >= deadline:
                return b"", "unreachable"
            if not selector.select(timeout=0.2):
                continue
            chunk = os.read(fd, 65536)
            if not chunk:
                return bytes(data), None
            data.extend(chunk)
            if len(data) > max_bytes:
                return b"", "report-malformed"


def scan_host(host: RemoteHost, stop: threading.Event, *,
              argv: Callable[[RemoteHost], List[str]] = scan_argv,
              timeout: float = SCAN_TIMEOUT_S,
              max_bytes: int = MAX_REPORT_BYTES,
              popen=subprocess.Popen,
              read: Callable[..., Tuple[bytes, Optional[str]]] = _read_report
              ) -> Tuple[Optional[bytes], Optional[str]]:
    """Run the collector's own file on one host; its report, or an error word.

    `stdin` is the opened source file, not a pipe this side writes: no
    pipe-buffer limit to think about, no writer thread. `stderr` is
    `/dev/null` and is never read — a traceback can quote a directory, and
    what is never read cannot be logged. Log lines carry the host's name, the
    outcome word and the exit status only; never the alias, the argv or any
    output. `read` is the seam the reader loop is injected through in tests.
    """
    deadline = time.monotonic() + timeout
    try:
        source = open(Path(history.__file__), "rb")
    except OSError:
        # A fault of THIS machine (the collector's own file cannot be
        # opened), not of the host: the word says so, so the screen does not
        # blame a reachable host. This word is reserved for exactly this —
        # a fault of the local machine, never of the host.
        logger.warning("usage remote: the collector's own file could not be "
                       "opened; scan of %s did not start", host.name)
        return (None, "scan-failed-local")
    try:
        try:
            process = popen(argv(host), stdin=source,
                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True)
        except OSError:
            logger.info("usage remote: scan of %s did not start", host.name)
            return (None, "unreachable")
        logger.info("usage remote: scanning %s (pid %s)", host.name, process.pid)
        # R-a: set before either ending helper runs, so the `finally` below
        # never ends a process that already went through one — a survivor of
        # SIGKILL would otherwise cost a SECOND bounded 3 s + 5 s attempt, and
        # the total time one process can be ended stays at one attempt.
        ended = False
        try:
            data, outcome = read(process, stop, deadline, max_bytes)
            if outcome is not None:
                ended = True
                _end_process(process, host.name)
                logger.info("usage remote: scan of %s ended %s (exit %s)",
                            host.name, outcome, process.returncode)
                return (None, outcome)
            ended = True
            status = _exit_status(process, host.name)
            if status == 0:
                logger.info("usage remote: scan of %s ended ok (exit 0)", host.name)
                return (data, None)
            outcome = "unreachable" if status == 255 else "scan-failed"
            logger.info("usage remote: scan of %s ended %s (exit %s)",
                        host.name, outcome, status)
            return (None, outcome)
        finally:
            # No leaked fd, no zombie, on every path — including the returns
            # above, whose outcomes have already waited for the process, and
            # a read that RAISED, which reaches this with the child still
            # alive. The GROUP ends here, not only the leader: a raising read
            # on a scan with a ProxyCommand grandchild would otherwise leave
            # the grandchild alive beside its dead pipe.
            try:
                process.stdout.close()
            except OSError:
                pass
            if process.poll() is None and not ended:
                _end_process(process, host.name)
            # R-b: after the leader has exited — on EVERY path, a normal
            # exit-0 included — the process GROUP is killed once, so a
            # grandchild that ignored SIGTERM, or that simply outlives a
            # leader which exited on its own, cannot survive the scan. The
            # leader runs in its own session, so its pid is the group id; a
            # group that is already gone, or one this user cannot signal,
            # is exactly the outcome this wants.
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    finally:
        source.close()


class RemoteUsageHistory:
    """Keeps every configured host's last good report, one thread for them all.

    Hosts are scanned one after the other — an unreachable host costs its
    connect timeout per round, and serial scans keep that cost off the other
    hosts' freshness. Reading (`sources`, `sources_snapshot`) never touches
    a file or starts a process.
    """

    def __init__(self, hosts: Callable = hosts_with_skips,
                 scan: Callable = scan_host,
                 interval: int = REMOTE_INTERVAL_SECONDS,
                 now: Callable[[], float] = time.time,
                 config_state: Optional[Callable[[], str]] = None):
        self._hosts = hosts
        self._scan = scan
        self._interval = interval
        self._now = now
        #: W-C: a machine config file that EXISTS and cannot be read as a
        #: whole must not look like "no hosts configured" — `get` reads a
        #: damaged file as unset. The check runs only on the real config
        #: reader's path: an injected `hosts` callable stands for a reader
        #: whose file state is not this collector's to judge, so there the
        #: seam stays None unless a test injects it.
        if config_state is None:
            self._config_state: Optional[Callable[[], str]] = (
                local_config.machine_file_state
                if hosts is hosts_with_skips else None)
        else:
            self._config_state = config_state

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        #: host name -> its state, in list order; the counts of its last
        #: successful report. A host in `scanning` holds no counts at all.
        self._order: List[str] = []
        self._state: Dict[str, str] = {}
        self._scanned_at: Dict[str, Optional[str]] = {}
        self._last_error: Dict[str, Optional[str]] = {}
        self._buckets: Dict[str, Dict[int, Dict[str, List[int]]]] = {}
        self._models: Dict[str, Dict[str, List[str]]] = {}
        self._counts: Dict[str, Tuple[int, int, int]] = {}
        #: host name -> a DIGEST of the ssh alias it was last scanned under
        #: (W-1: never the alias itself — the spec forbids the collector's
        #: memory carrying one). A name whose alias changed is another
        #: machine: its counts are not this host's.
        self._ssh: Dict[str, str] = {}
        #: F-2: a collector-level config word, so a broken `usage_history.hosts`
        #: is visible even when NO host is known yet — without it, a first
        #: start on a broken config is indistinguishable from "no hosts".
        #: None, "config-unreadable" (the list could not be read), or
        #: "entries-skipped" (the list was read and at least one entry of it
        #: was skipped); set by every round that reads the list.
        self._config_error: Optional[str] = None

    # ---- one round --------------------------------------------------------

    def _unreadable_round(self, reason: str) -> None:
        """End a round whose config could not be read, failing loud not empty.

        The config is broken, not empty: this round keeps the previous host
        list and counts, instead of dropping every host over a config file
        that a later round will read again. But keeping the counts silently
        is the "old counts shown as current" defect, so every known host is
        marked with the word — a host that was healthy must not look healthy
        through a round that read nothing.
        """
        logger.warning("usage remote: %s; the known hosts and counts "
                       "are kept for this round", reason)
        with self._lock:
            self._config_error = "config-unreadable"
            for name in self._order:
                self._last_error[name] = "config-unreadable"

    def _drop_host_locked(self, name: str) -> None:
        """Remove every per-host entry for `name`; caller holds `self._lock` (B-342)."""
        if name in self._order:
            self._order.remove(name)
        self._state.pop(name, None)
        self._scanned_at.pop(name, None)
        self._last_error.pop(name, None)
        self._buckets.pop(name, None)
        self._models.pop(name, None)
        self._counts.pop(name, None)
        self._ssh.pop(name, None)

    def scan_round(self) -> None:
        """Scan every configured host once, one after the other.

        The host list is read here, at the start of every round, so a config
        change takes effect without a restart. A host that left the list
        loses its counts; a host that joined is visible as `scanning` before
        its first scan ends. A failed scan keeps the last good counts: a
        true-but-old count beats none. An exception from the list, from one
        host's registration or from a scan is logged and swallowed — this
        runs in the server's own thread, and one bad round (or one bad host)
        must not cost the others their scans.
        """
        env_hosts_set = (
            os.environ.get(local_config.env_key("usage_history.hosts")) is not None
        )
        if not env_hosts_set and self._config_state is not None \
                and self._config_state() == "unreadable":
            # W-C / B-343: the machine's config FILE cannot be read as a whole —
            # `get` reads that as "unset", which would make every host look
            # unconfigured unless `SETCORE_USAGE_HISTORY_HOSTS` supplies the list.
            self._unreadable_round(
                "the machine's config file cannot be read as a whole")
            return
        try:
            listing = self._hosts()
        except ConfigUnreadable as exc:
            # N-2: the warning names the rule the exception's own message
            # carries (which config key is broken, and no data) — after F-1 a
            # broken `heavy_runs.hosts` raises through here too, and a
            # hard-coded key name would send the operator to the wrong one.
            self._unreadable_round(str(exc))
            return
        except Exception as exc:
            self._unreadable_round(f"the host list failed ({type(exc).__name__})")
            return
        # The default `hosts` callable (`hosts_with_skips`) reports the entries
        # its read skipped as a `HostListing`; an injected one returns a plain
        # list or tuple and no entry is reported skipped (N-B: told by the
        # named type, never by `isinstance(…, tuple)`).
        if isinstance(listing, HostListing):
            host_list, skipped_count = listing.hosts, listing.skipped
        else:
            host_list, skipped_count = listing, 0
        names = {host.name for host in host_list}
        scan_list: List[RemoteHost] = []
        with self._lock:
            for gone in [name for name in self._order if name not in names]:
                self._order.remove(gone)
                self._drop_host_locked(gone)
            # The list's OWN order, not the order hosts were first seen in:
            # after a reorder, or a remove and a re-add, `sources` and the
            # `all` sum follow the configured list of the LATEST round.
            fresh: List[str] = []
            for host in host_list:
                # W-A: nothing a single entry holds may stop the round. A
                # host whose registration raises is skipped for this round
                # with a warning (the type's name, never a message that
                # could quote the alias) and the OTHERS are still scanned.
                try:
                    # W-1: the alias itself lives only in this round's locals
                    # and argv; the collector keeps its digest, compared as
                    # digests.
                    digest = _alias_digest(host.ssh)
                    if host.name in self._state \
                            and self._ssh.get(host.name) != digest:
                        # N-j: the alias changed under the same name — the
                        # counts still held are ANOTHER machine's, so the
                        # host restarts as `scanning` with nothing, exactly
                        # as a re-add does.
                        self._state[host.name] = "scanning"
                        self._scanned_at[host.name] = None
                        self._last_error[host.name] = None
                        self._buckets.pop(host.name, None)
                        self._models.pop(host.name, None)
                        self._counts.pop(host.name, None)
                    if host.name not in self._state:
                        self._state[host.name] = "scanning"
                        self._scanned_at[host.name] = None
                        self._last_error[host.name] = None
                    self._ssh[host.name] = digest
                except Exception as exc:
                    logger.warning("usage remote: registering %s failed (%s)",
                                   host.name, type(exc).__name__)
                    if host.name not in fresh:
                        self._drop_host_locked(host.name)
                    continue
                if host.name not in fresh:
                    fresh.append(host.name)
                scan_list.append(host)
            self._order = fresh
            # A round that READ the list sets the collector-level word from
            # what that read found: `entries-skipped` while at least one entry
            # of it was skipped (any rule — the sources list is shorter than
            # the config says), None when it was read whole. Even an empty
            # list is a READ (F-2: "no hosts" is readable). Set only AFTER
            # the list was fully processed (W-A): a round that dies above
            # must not first have cleared the word to None, or the round it
            # could not read looks like one that read the list clean.
            self._config_error = "entries-skipped" if skipped_count else None

        for host in scan_list:
            # Between hosts, so a stop during one host's scan ends the round
            # before the next one starts.
            if self._stop.is_set():
                return
            try:
                data, outcome = self._scan(host, self._stop)
            except Exception as exc:
                logger.warning("usage remote: the scan of %s raised (%s)",
                               host.name, type(exc).__name__)
                with self._lock:
                    self._last_error[host.name] = "scan-failed"
                continue
            if outcome == "stopped":
                # A stop is not a failure: change nothing, end the round.
                return
            if outcome is not None:
                with self._lock:
                    self._last_error[host.name] = outcome
                continue
            try:
                parsed = parse_report(data)
            except Exception:
                # `MalformedReport` is the expected word. Anything else — a
                # check that raised its own type — is still a bad report and
                # never a reason to end the round or the thread.
                with self._lock:
                    self._last_error[host.name] = "report-malformed"
                continue
            if parsed["last_error"] is not None:
                # The host's own pass failed (a user with no transcript
                # directory reports `transcript-directory-not-found`): the
                # state and the counts stay as they were.
                with self._lock:
                    self._last_error[host.name] = parsed["last_error"]
                continue
            with self._lock:
                # Replaced as a whole: a bucket the new report no longer
                # holds is gone, not merged over the old counts.
                self._buckets[host.name] = parsed["buckets"]
                self._models[host.name] = parsed["models"]
                self._counts[host.name] = (parsed["unkeyed"],
                                           parsed["unreadable_files"],
                                           parsed["failed_lines"])
                self._state[host.name] = "ready"
                # This machine's clock, not the host's: the scan times have
                # to line up with the local collector's to be comparable.
                self._scanned_at[host.name] = _iso(int(self._now()))
                self._last_error[host.name] = None

    # ---- lifecycle --------------------------------------------------------

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.scan_round()
            except Exception as exc:
                # `scan_round` swallows what it knows about; this guard is for
                # what it does not. A thread that dies here leaves every host
                # looking `ready` with counts that never move and no error
                # word — old counts shown as current, the worst failure shape.
                logger.warning("usage remote: a scan round failed (%s)",
                               type(exc).__name__)
            self._stop.wait(self._interval)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run,
                                        name="usage-history-remote", daemon=True)
        self._thread.start()
        logger.info("usage remote: started: interval=%ss", self._interval)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=5)
        logger.info("usage remote: stopped")

    # ---- reading ----------------------------------------------------------

    def _sources_locked(self) -> List[Dict[str, object]]:
        """The sources list; the caller holds the lock."""
        return [{"name": name, "kind": "host", "state": self._state[name],
                 "scanned_at": self._scanned_at[name],
                 "last_error": self._last_error[name]}
                for name in self._order]

    def _parts_locked(self, name: str) -> Dict[str, object]:
        """One host's parts; the caller holds the lock."""
        buckets = {start: {family: list(vals) for family, vals in families.items()}
                   for start, families in self._buckets.get(name, {}).items()}
        models = {family: list(names)
                  for family, names in self._models.get(name, {}).items()}
        unkeyed, unreadable_files, failed_lines = self._counts.get(name, (0, 0, 0))
        return {"buckets": buckets, "models": models, "state": self._state[name],
                "scanned_at": self._scanned_at[name],
                "last_error": self._last_error[name],
                "unkeyed": unkeyed, "unreadable_files": unreadable_files,
                "failed_lines": failed_lines}

    def sources(self) -> List[Dict[str, object]]:
        """Every host in list order: name, kind, state, scan time, error.

        No alias — the operator's label is the answer's whole vocabulary.
        """
        return self.sources_snapshot(parts=False)[0]

    def sources_snapshot(self, name: Optional[str] = None, *, parts: bool = True
                         ) -> Tuple[List[Dict[str, object]], Optional[str],
                                    Optional[Dict[str, object]],
                                    List[Dict[str, object]]]:
        """The sources list AND the host-list word (and the parts asked for),
        under ONE lock acquisition (N-1).

        `sources` and the word read in two acquisitions can straddle a round:
        one answer saying `config-unreadable` in its `sources` entries while
        its `sources_error` still says None, or the reverse. `name=None` with
        `parts` asks for every `ready` host's parts (the `all` sum) instead of
        one host's; a name this collector does not know gives `None` parts;
        `parts=False` asks for neither — the local answer needs only the list
        and the word.
        """
        with self._lock:
            sources = self._sources_locked()
            if not parts:
                return sources, self._config_error, None, []
            if name is None:
                return (sources, self._config_error, None,
                        [self._parts_locked(host) for host in self._order
                         if self._state[host] == "ready"])
            if name not in self._state:
                return sources, self._config_error, None, []
            return sources, self._config_error, self._parts_locked(name), []


class UnknownSource(LookupError):
    """A source name that is neither `local`, `all`, nor a configured host."""


def answer_for(source: str, range_name: str, local: Optional[UsageHistory],
               remote: Optional[RemoteUsageHistory],
               now: Callable[[], float] = time.time) -> Dict[str, object]:
    """The history endpoint's answer for a chosen source.

    `local` is the local collector's own answer, unchanged. A host's name is
    answered from that host's counts with the same builder, so the shape is
    the same wherever the counts came from. `all` sums the buckets vector by
    vector over the local counts and every ready host's; its top-level state
    is the LOCAL collector's (the existing chart marks keep their meaning —
    the hosts' conditions travel in `sources`).

    For `local` the local collector's own clock decides the buckets, as
    today; for a host and for `all` the same clock is used when there is one,
    so the bucket edges of one answer line up with the others'.
    """
    if source == "local":
        answer = (local.snapshot(range_name) if local is not None
                  else history.not_running_snapshot(range_name))
        answer["source"] = "local"
        answer["sources"] = [{"name": "local", "kind": "local",
                              "state": answer["state"],
                              "scanned_at": answer["scanned_at"],
                              "last_error": answer["last_error"]}]
        if remote is not None:
            # N-1: the host entries and the collector-level word come out of
            # ONE snapshot read — two acquisitions can straddle a round and
            # make one answer's `sources` and `sources_error` disagree.
            host_sources, sources_error, _, _ = remote.sources_snapshot(parts=False)
            answer["sources"].extend(host_sources)
        else:
            sources_error = None
        # F-2: the collector-level config word travels in EVERY answer, so a
        # broken host list is visible even when no host is known yet. None
        # when there is no remote collector or the list is readable.
        answer["sources_error"] = sources_error
        return answer

    # One read of the local collector's state, taken once and used for the
    # `sources` list, for `all`'s top-level state and for its sum: two reads
    # can disagree across a pass boundary, and the list and the answer must
    # not do that.
    local_parts = local.parts() if local is not None else None
    if local_parts is not None:
        local_entry = {"name": "local", "kind": "local",
                       "state": local_parts["state"],
                       "scanned_at": local_parts["scanned_at"],
                       "last_error": local_parts["last_error"]}
    else:
        local_entry = {"name": "local", "kind": "local", "state": "not-running",
                       "scanned_at": None, "last_error": "collector-not-running"}

    # The host's counts, the sources list and the host-list word come out of
    # ONE lock acquisition (`sources_snapshot`): separate reads can straddle a
    # pass and make one answer say `scanning` in its parts and `ready` in its
    # `sources`, or carry a word the list no longer matches. A host that left
    # the config between the check and the read is an unknown source (404),
    # never a half-built answer that raises on its own shape.
    parts = None
    host_parts_list: List[Dict[str, object]] = []
    sources: List[Dict[str, object]] = [local_entry]
    if remote is not None:
        if source == "all":
            host_sources, sources_error, _, host_parts_list = \
                remote.sources_snapshot(None)
        else:
            host_sources, sources_error, parts, _ = \
                remote.sources_snapshot(source)
        sources.extend(host_sources)
    else:
        sources_error = None

    if source == "all":
        summed: Dict[int, Dict[str, List[int]]] = {}
        models_union: Dict[str, set] = {}
        unkeyed = unreadable_files = failed_lines = 0
        participants = ([local_parts] if local_parts is not None else [])
        participants.extend(host_parts_list)
        for one in participants:
            for start, families in one["buckets"].items():
                for family, vals in families.items():
                    slot = summed.setdefault(start, {}).setdefault(family, [0] * 6)
                    for index in range(6):
                        slot[index] += vals[index]
            for family, names in one["models"].items():
                models_union.setdefault(family, set()).update(names)
            unkeyed += one["unkeyed"]
            unreadable_files += one["unreadable_files"]
            failed_lines += one["failed_lines"]
        if local_parts is not None:
            state = local_parts["state"]
            scanned_at = local_parts["scanned_at"]
            last_error = local_parts["last_error"]
        else:
            state, scanned_at, last_error = "not-running", None, "collector-not-running"
        now_epoch = local._now() if local is not None else now()
        answer = history.build_answer(
            buckets=summed,
            # W-B: the union of several sources' name lists is clamped by the
            # ONE rule every other answer goes through — the local list (at
            # most 64) folded with every host's (at most 64 each) is up to
            # 65+ names without this, against the spec's at-most-64.
            models={family: history._clamp_names(names)
                    for family, names in models_union.items()},
            state=state, scanned_at=scanned_at, last_error=last_error,
            unkeyed=unkeyed, unreadable_files=unreadable_files,
            failed_lines=failed_lines, range_name=range_name, now_epoch=now_epoch)
        answer["source"] = "all"
        answer["sources"] = sources
        answer["sources_error"] = sources_error
        return answer

    if parts is not None:
        now_epoch = local._now() if local is not None else now()
        answer = history.build_answer(
            buckets=parts["buckets"], models=parts["models"], state=parts["state"],
            scanned_at=parts["scanned_at"], last_error=parts["last_error"],
            unkeyed=parts["unkeyed"], unreadable_files=parts["unreadable_files"],
            failed_lines=parts["failed_lines"], range_name=range_name,
            now_epoch=now_epoch)
        answer["source"] = source
        answer["sources"] = sources
        answer["sources_error"] = sources_error
        return answer

    raise UnknownSource(source)
