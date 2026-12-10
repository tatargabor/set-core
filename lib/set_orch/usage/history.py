"""Token usage over time, read from the local Claude Code transcripts.

The account poller in this package answers "what is spent right now"; this
module answers "how it moved". The source is the same one the by-hand
measurements used: every assistant record in a `*.jsonl` transcript carries
`message.model` and `message.usage`.

Three properties are behaviour, not implementation detail:

- **A request is counted once.** Resumed sessions repeat lines, and one
  request spans many lines; the collector keys on `requestId`, falling back
  to `message.id`. Measured 2026-12-06, GLM records carry `message.id` and no
  `requestId`, so a `requestId`-only key reads GLM as unused — a false
  absence, which is why the fallback is a requirement and not a nicety.
- **Nothing is written to disk.** The transcripts are the source, a cold scan
  is seconds, and a persisted aggregate would have to persist the request keys
  too (otherwise a restart double-counts the last tail of every file). No
  state file also means nothing to leak and nothing to migrate.
- **The answer carries counts only.** Bucket times, families, model names,
  token and request counts. No project name, no directory, no transcript
  path, no session id — the transcripts live under directories named after
  projects, so the shape is drawn to have no field those could occupy.
"""

from __future__ import annotations


import hashlib
import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple, Union

logger = logging.getLogger(__name__)

__all__ = ["UsageHistory", "not_running_snapshot", "REPORT_VERSION", "build_answer",
           "report"]

#: The version of the report `export()` writes and `parse_report` (on the
#: server side, in `remote.py`) checks. Bumped when the report's shape changes:
#: an older report then reads as malformed instead of being counted under a
#: shape it does not have.
REPORT_VERSION = 1

#: One pass every minute. The buckets it fills are half-hour wide at the
#: default range; a minute of latency is invisible there.
DEFAULT_INTERVAL_SECONDS = 60

#: Eight days, so a 7-day range survives a clock that has drifted or a pass
#: that was late.
DEFAULT_RETENTION_SECONDS = 8 * 86400

#: The collection granularity. Every range's buckets are multiples of this.
BUCKET_SECONDS = 300

#: The order families appear in the answer — largest expected first.
FAMILY_ORDER = ("opus", "sonnet", "fable", "haiku", "glm", "gemini", "other")

#: The order `family_of` matches in — the first family whose name the model
#: contains wins. Distinct from FAMILY_ORDER on purpose: matching order is
#: about precedence, answer order about reading.
_MATCH_FAMILIES = ("opus", "sonnet", "haiku", "fable", "glm", "gemini")

#: range name -> (bucket seconds, bucket count).
RANGES: Dict[str, Tuple[int, int]] = {
    "1h": (300, 12),
    "6h": (900, 24),
    "24h": (1800, 48),
    "7d": (10800, 56),
}

#: The weighted unit's ratios. Price ratios INSIDE one model; they say
#: nothing across models and nothing about how a quota is counted.
WEIGHTS = {"input": 1, "cache_read": 0.1, "cache_write_5m": 1.25,
           "cache_write_1h": 2, "output": 5}
WEIGHTS_NOTE = "API price ratios inside one model: an assumption."

# Indices into a count vector [requests, input, cache_read, cw5, cw1h, output].
_REQUESTS, _INPUT, _CACHE_READ, _CW5, _CW1H, _OUTPUT = range(6)

#: The error a pass records when the transcript directory is not there. Without
#: it a wrong `CLAUDE_CONFIG_DIR` reads as a quiet machine: an empty listing is
#: a "successful" pass, and the chart would say nothing was spent.
ERROR_NO_DIRECTORY = "transcript-directory-not-found"


class TranscriptDirectoryMissing(RuntimeError):
    """The projects directory does not exist — a failed pass, not an empty one."""


#: The largest figure taken at face value — see `_count`.
_FIGURE_CEILING = 10 ** 12

#: The most DISTINCT names one family's set ever holds in memory. The answer
#: and the export clamp to 64 anyway (see `_clamp_names`), so names beyond
#: this bound could never travel; holding them is pure memory cost.
_MAX_FAMILY_NAMES = 256


def _model_name_ok(name: str) -> bool:
    """A model name an answer can carry: non-empty, printable, encodable.

    A lone surrogate in a transcript's model field loads out of a `\\udXXX`
    escape, passes `isinstance(name, str)` — and makes
    `json.dumps(..., ensure_ascii=False).encode("utf-8")` raise, which is
    how every HTTP answer that includes the name is rendered. Such a name is
    dropped where model names are collected for output, so one garbled
    record cannot take the whole answer down.
    """
    if not name or not name.isprintable():
        return False
    try:
        name.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _clamp_names(names) -> List[str]:
    """Model names an answer or a report can carry — ONE rule (R-e).

    Cut a name to 128 characters, drop the cut that is empty or not
    printable, de-duplicate, sort, keep the first 64 — in that order, so
    two names that share their first 128 characters merge into one here
    (N-A), the cut is deterministic and the list never shows one name
    twice. This mirrors what the server side's `parse_report` accepts, so
    good local data is never rejected as a malformed report, and the LOCAL
    answer is bounded the same way the export is: one transcript record
    with a model id of any length must not make every later answer carry it.
    """
    return sorted({cut for cut in (name[:128] for name in names)
                   if _model_name_ok(cut)})[:64]


def _count(value: object) -> int:
    """A token figure, or zero when the field is absent or not a number.

    Raises `ValueError` for a number that cannot be a figure: `json.loads`
    accepts Infinity, NaN, 1e400, 1e308 and a 400-digit integer. `int()` raises
    on the first three, five times the fourth overflows a float in `_figures`
    and takes the whole endpoint down with a 500, and `math.isfinite` itself
    raises on the last. No request carries a trillion tokens. Such a record is
    not counted with a silent zero in that field — the pass counts it as a line
    it could not ingest, which the answer shows.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("figure-not-finite")
    if value > _FIGURE_CEILING:
        raise ValueError("figure-out-of-range")
    return max(0, int(value))


def _parse_epoch(value: object) -> Optional[int]:
    """A record timestamp as epoch seconds, or None when unparsable."""
    if not isinstance(value, str) or not value:
        return None
    text = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return int(moment.timestamp())


def _iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat()


def _figures(vals: List[int]) -> Dict[str, object]:
    """One family's answer shape: the seven figures of a bucket or a total."""
    cache_write = vals[_CW5] + vals[_CW1H]
    raw = vals[_INPUT] + vals[_CACHE_READ] + cache_write + vals[_OUTPUT]
    weighted = float(
        vals[_INPUT] * WEIGHTS["input"]
        + vals[_CACHE_READ] * WEIGHTS["cache_read"]
        + vals[_CW5] * WEIGHTS["cache_write_5m"]
        + vals[_CW1H] * WEIGHTS["cache_write_1h"]
        + vals[_OUTPUT] * WEIGHTS["output"]
    )
    return {
        "requests": vals[_REQUESTS],
        "input": vals[_INPUT],
        "cache_read": vals[_CACHE_READ],
        "cache_write": cache_write,
        "output": vals[_OUTPUT],
        "raw": raw,
        "weighted": weighted,
    }


class UsageHistory:
    """Collects token counts per bucket and model family, in memory.

    Same life cycle as `UsagePoller`: `start()` spawns one daemon thread that
    scans on an interval, `snapshot()` reads under a lock, and nothing on the
    read path ever touches a file.
    """

    def __init__(self, projects_dir: Optional[Path] = None, interval: int = DEFAULT_INTERVAL_SECONDS,
                 retention_seconds: int = DEFAULT_RETENTION_SECONDS,
                 now: Callable[[], float] = time.time,
                 agy_dir: Optional[Path] = None):
        if projects_dir is None:
            base = os.environ.get("CLAUDE_CONFIG_DIR")
            root = Path(base) if base else Path.home() / ".claude"
            projects_dir = root / "projects"
            if agy_dir is None:
                agy_override = os.environ.get("AGY_BRAIN_DIR")
                if agy_override:
                    agy_dir = Path(agy_override)
                elif not base:
                    # Only include the machine's Antigravity brain directory by
                    # default when the caller has not redirected the transcript
                    # root via CLAUDE_CONFIG_DIR (e.g. hermetic script tests).
                    agy_dir = Path.home() / ".gemini" / "antigravity-cli" / "brain"
        self._projects_dir = Path(projects_dir)
        self._agy_dir: Optional[Path] = Path(agy_dir) if agy_dir is not None else None
        self._interval = interval
        self._retention = retention_seconds
        self._now = now

        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None

        #: bucket start (epoch, multiple of 300) -> family -> count vector.
        self._buckets: Dict[int, Dict[str, List[int]]] = {}
        #: request key -> (bucket it was first counted in, output counted).
        self._seen: Dict[object, Tuple[int, int]] = {}
        #: path -> (inode, offset after the last complete line). Never leaves
        #: this object; the answer carries none of it.
        self._files: Dict[str, Tuple[int, int]] = {}
        #: family -> exact model names seen.
        self._models: Dict[str, set] = {}

        self._unkeyed = 0
        #: Files and directories the LAST pass could not read — a condition
        #: that can end, so it is the last pass's count. Lines that could not
        #: be ingested are counted SINCE START: the position has moved past
        #: such a line and it is never read again, so a count that reset every
        #: pass would show a complete chart a minute after losing a request.
        #: Counts only — the names never leave the pass.
        self._unreadable_files = 0
        self._failed_lines = 0
        self._walk_errors = 0
        self._state = "scanning"
        self._scanned_at: Optional[str] = None
        self._last_error: Optional[str] = None
        self._current_file_key: Optional[str] = None

    # ---- classification --------------------------------------------------

    @staticmethod
    def family_of(model: object) -> Optional[str]:
        """The family a model name belongs to, or None when it carries none.

        None — not `other` — for a missing or `<synthetic>` model: those are
        "nothing to count", which is a different thing from "a model we do
        not recognise".
        """
        if not isinstance(model, str) or not model or model == "<synthetic>":
            return None
        low = model.lower()
        for name in _MATCH_FAMILIES:
            if name in low:
                return name
        return "other"

    # ---- ingestion -------------------------------------------------------

    def _record_counts(self, *, key: str, bucket: int, family: str, model_name: str,
                       input_tokens: int, cache_read: int, cw5: int, cw1h: int,
                       output: int) -> None:
        with self._lock:
            previous = self._seen.get(key)
            if previous is not None:
                # A later line of a request already counted: only a larger
                # output grows, and it grows in the bucket the request was
                # first put in — not in whatever bucket the later line wears.
                prev_bucket, counted_output = previous
                delta = max(0, output - counted_output)
                if delta > 0:
                    slot = self._buckets.setdefault(prev_bucket, {}).setdefault(family, [0] * 6)
                    slot[_OUTPUT] += delta
                    self._seen[key] = (prev_bucket, max(counted_output, output))
                return
            slot = self._buckets.setdefault(bucket, {}).setdefault(family, [0] * 6)
            slot[_REQUESTS] += 1
            slot[_INPUT] += input_tokens
            slot[_CACHE_READ] += cache_read
            slot[_CW5] += cw5
            slot[_CW1H] += cw1h
            slot[_OUTPUT] += output
            self._seen[key] = (bucket, output)
            # R-e: a family stops ADDING names once it holds 256 distinct ones.
            # The answer keeps at most 64 of them anyway, so a memory bound on
            # the collector's set loses nothing that could ever be shown.
            family_names = self._models.setdefault(family, set())
            if len(family_names) < _MAX_FAMILY_NAMES:
                # N-4 / N-A: the name is cut to 128 characters BEFORE it is
                # checked and before it enters the set — the 256-name bound
                # then bounds memory too — and the printable check runs on
                # the cut name, the exact string an answer could carry. The
                # cut comes FIRST, so a long name whose only unprintable
                # character lies past position 128 is stored and shown cut
                # (before N-4 such a name was dropped whole), and two names
                # that share their first 128 characters merge into one slot
                # here instead of two.
                stored_name = model_name[:128]
                if _model_name_ok(stored_name):
                    family_names.add(stored_name)

    def ingest_line(self, line: Union[str, bytes]) -> None:
        """Parse one transcript line into the counts.

        Reads both Claude Code assistant records (`type == "assistant"`,
        `message.usage`) and Antigravity (`agy`) planner responses
        (`type == "PLANNER_RESPONSE"`, top-level `input_tokens`,
        `cache_read_tokens`, `output_tokens`).

        Malformed JSON is skipped silently — a transcript's last line can be
        half-written, and a bad line in the middle is not worth a pass. A
        record whose figures cannot be figures raises `ValueError`; the pass
        catches it, counts the line, and goes on.
        """
        try:
            record = json.loads(line)
        except Exception:
            return
        if not isinstance(record, dict):
            return
        rec_type = record.get("type")

        if rec_type == "PLANNER_RESPONSE":
            if not any(k in record for k in ("input_tokens", "cache_read_tokens", "output_tokens")):
                return
            model = record.get("model")
            family = self.family_of(model)
            if family is None:
                return
            epoch = _parse_epoch(record.get("created_at"))
            if epoch is None:
                return
            if epoch + BUCKET_SECONDS <= self._now() - self._retention:
                return
            step_index = record.get("step_index")
            if isinstance(step_index, bool) or not isinstance(step_index, int):
                with self._lock:
                    self._unkeyed += 1
                return
            file_key = self._current_file_key
            key = (f"agy:{file_key}:{step_index}" if file_key
                   else f"agy:{record.get('created_at')}:{step_index}:{model}")
            bucket = int(epoch // BUCKET_SECONDS) * BUCKET_SECONDS
            self._record_counts(
                key=key,
                bucket=bucket,
                family=family,
                model_name=str(model),
                input_tokens=_count(record.get("input_tokens")),
                cache_read=_count(record.get("cache_read_tokens")),
                cw5=0,
                cw1h=0,
                output=_count(record.get("output_tokens")),
            )
            return

        if rec_type != "assistant":
            return
        message = record.get("message")
        if not isinstance(message, dict):
            return
        usage = message.get("usage")
        if not isinstance(usage, dict):
            return
        family = self.family_of(message.get("model"))
        if family is None:
            return
        epoch = _parse_epoch(record.get("timestamp"))
        if epoch is None:
            return

        # Older than the window: it would be counted and pruned again at the end
        # of the pass. Skipping it here keeps a cold scan's memory to the window.
        if epoch + BUCKET_SECONDS <= self._now() - self._retention:
            return

        key = record.get("requestId") or message.get("id")
        # A key must be a string: a list or a dict here is unhashable and would
        # raise out of the pass.
        if not isinstance(key, str) or not key:
            with self._lock:
                self._unkeyed += 1
            return

        bucket = int(epoch // BUCKET_SECONDS) * BUCKET_SECONDS
        input_tokens = _count(usage.get("input_tokens"))
        cache_read = _count(usage.get("cache_read_input_tokens"))
        output = _count(usage.get("output_tokens"))
        creation = usage.get("cache_creation")
        cw5 = cw1h = 0
        if isinstance(creation, dict):
            cw5 = _count(creation.get("ephemeral_5m_input_tokens"))
            cw1h = _count(creation.get("ephemeral_1h_input_tokens"))
        stated_total = _count(usage.get("cache_creation_input_tokens"))
        # A write of unstated kind counts as 5-minute (the spec's rule); the
        # measured transcripts always state the split, so this is the rare path.
        if cw5 == 0 and cw1h == 0 and stated_total > 0:
            cw5 = stated_total

        self._record_counts(
            key=key,
            bucket=bucket,
            family=family,
            model_name=str(message.get("model")),
            input_tokens=input_tokens,
            cache_read=cache_read,
            cw5=cw5,
            cw1h=cw1h,
            output=output,
        )

    # ---- scanning --------------------------------------------------------

    def _open(self, path: str):
        """The seam an unreadable file is injected through in tests."""
        return open(path, "rb")

    def _iter_files(self) -> List[str]:
        """Every transcript file under the configured directories, in a fixed order.

        Reads `*.jsonl` under the Claude projects directory, plus compact
        `transcript.jsonl` files under the Antigravity (`agy`) brain directory
        when present (`transcript_full.jsonl` is skipped because it duplicates
        the exact same `PLANNER_RESPONSE` token counts).
        """
        root = self._projects_dir
        has_projects = root.is_dir()
        has_agy = self._agy_dir is not None and self._agy_dir.is_dir()
        if not has_projects and not has_agy:
            raise TranscriptDirectoryMissing(ERROR_NO_DIRECTORY)
        # `os.walk`, not `rglob`: a recursive glob swallows a directory it may
        # not list, and every transcript under it would vanish with no count.
        self._walk_errors = 0

        def unlistable(_error: OSError) -> None:
            self._walk_errors += 1

        found: List[str] = []
        if has_projects:
            for directory, _subdirs, names in os.walk(root, onerror=unlistable):
                found.extend(os.path.join(directory, name) for name in names
                             if name.endswith(".jsonl"))
        if has_agy and self._agy_dir is not None:
            for directory, _subdirs, names in os.walk(self._agy_dir, onerror=unlistable):
                if "transcript.jsonl" in names:
                    found.append(os.path.join(directory, "transcript.jsonl"))
        return sorted(found)

    def scan_once(self) -> None:
        """One pass. Reads only what was appended since the previous pass.

        A file is re-read from the start when it shrank or when a different
        file appeared under the same path (a new inode). A file that cannot
        be read or stat'ed is skipped and the pass continues.
        """
        cutoff = self._now() - self._retention
        files = self._iter_files()
        listed = set(files)
        unreadable = self._walk_errors
        for path in files:
            # A stop asked for mid-pass is honoured between files: a cold scan
            # is many seconds, and the shutdown's join does not wait that long.
            if self._stop.is_set():
                return
            try:
                stat = os.stat(path)
            except FileNotFoundError:
                continue  # it left between the listing and now — not a failure
            except OSError:
                unreadable += 1
                continue
            if stat.st_mtime < cutoff:
                continue
            remembered = self._files.get(path)
            if remembered is not None:
                inode, offset = remembered
                if inode != stat.st_ino or stat.st_size < offset:
                    remembered = None  # truncated or replaced: read again
            offset = remembered[1] if remembered is not None else 0
            try:
                with self._open(path) as handle:
                    handle.seek(offset)
                    data = handle.read()
            except Exception as exc:
                # Not only OSError: a read that runs out of memory would end the
                # pass here and starve every file sorted after this one.
                unreadable += 1
                logger.warning("usage history: one file could not be read (%s)",
                               type(exc).__name__)
                continue
            last_newline = data.rfind(b"\n")
            if last_newline < 0:
                continue  # nothing complete yet; the next pass reads the line
            self._files[path] = (stat.st_ino, offset + last_newline + 1)
            self._current_file_key = hashlib.sha256(
                path.encode("utf-8", errors="surrogatepass")
            ).hexdigest()[:16]
            try:
                for raw in data[:last_newline + 1].split(b"\n"):
                    if not raw.strip():
                        continue
                    if b'"usage"' not in raw and b'"PLANNER_RESPONSE"' not in raw:
                        continue  # a cheap pre-filter; parsing still decides
                    # The offset above already moved past this chunk, so a line that
                    # raised would take the REST of the chunk with it, for good. One
                    # bad line costs one line, and it is counted.
                    try:
                        self.ingest_line(raw)
                    except Exception as exc:
                        # Counted at once, under the lock, and not at the end of the
                        # pass: a pass that is stopped or fails later has already
                        # moved past this line, and a count kept in a local would be
                        # lost with it.
                        with self._lock:
                            self._failed_lines += 1
                        logger.warning("usage history: one line could not be ingested (%s)",
                                       type(exc).__name__)
            finally:
                self._current_file_key = None

        # Files that left the DISK: forget their offsets. A file that is merely
        # older than the window, or whose stat failed this once, keeps its
        # position — dropping it would read the whole file again on its next
        # write, and count its unkeyed and unparsable lines a second time.
        for path in [p for p in self._files if p not in listed]:
            del self._files[path]

        now_epoch = self._now()
        with self._lock:
            self._scanned_at = _iso(int(now_epoch))
            self._last_error = None
            self._unreadable_files = unreadable
            if self._state == "scanning":
                self._state = "ready"
            # Retention: a bucket entirely older than the window goes, and its
            # request keys with it — beyond the window a key would otherwise
            # pin memory for a request whose lines have stopped arriving.
            for start in [s for s in self._buckets if s + BUCKET_SECONDS <= cutoff]:
                del self._buckets[start]
            for key in [k for k, (b, _) in self._seen.items() if b + BUCKET_SECONDS <= cutoff]:
                del self._seen[key]
            logger.debug("usage history pass: %d bucket(s), %d request key(s)",
                         len(self._buckets), len(self._seen))

    # ---- lifecycle -------------------------------------------------------

    def _pass(self) -> None:
        """One pass inside the loop's failure boundary.

        A failed pass is recorded and the loop continues; a good earlier pass
        keeps its counts, because a true-but-old count beats none.
        """
        try:
            self.scan_once()
        except Exception as exc:
            # The type's name, never the text: a message can quote a path, and the
            # transcript tree is named after projects. The one text kept is our own.
            message = (ERROR_NO_DIRECTORY if isinstance(exc, TranscriptDirectoryMissing)
                       else type(exc).__name__)
            with self._lock:
                self._last_error = message
            logger.warning("usage history pass failed (%s)", message)

    def _run(self) -> None:
        while not self._stop.is_set():
            self._pass()
            self._stop.wait(self._interval)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="usage-history", daemon=True)
        self._thread.start()
        logger.info("usage history started: interval=%ss", self._interval)

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        self._thread = None
        if thread is not None:
            thread.join(timeout=5)
        logger.info("usage history stopped")

    # ---- reading ---------------------------------------------------------

    def parts(self) -> Dict[str, object]:
        """A copy of the collector's counts, taken under the lock.

        This is the shape `build_answer` takes, and it is the SAME shape for
        this machine's collector, for a remote host's counts and for the
        merged `all` answer (see `remote.py`), so the three answers come out
        of one mould and cannot drift in shape. A copy, not a view: the caller
        may fold, sum and mutate what it holds without touching the collector.
        """
        with self._lock:
            return {
                "buckets": {start: {family: list(vals) for family, vals in families.items()}
                            for start, families in self._buckets.items()},
                # R-e: the LOCAL answer bounds model names the same way the
                # export does — one rule, `_clamp_names`, on the one path
                # every local answer and the export read. A name that cannot
                # survive the answer's JSON encoding, a name of any length,
                # and a family with unboundedly many names all stop here.
                "models": {family: _clamp_names(names)
                           for family, names in self._models.items()},
                "state": self._state,
                "scanned_at": self._scanned_at,
                "last_error": self._last_error,
                "unkeyed": self._unkeyed,
                "unreadable_files": self._unreadable_files,
                "failed_lines": self._failed_lines,
            }

    def snapshot(self, range_name: str = "24h") -> Dict[str, object]:
        """The collected counts for a named range. Reads no file.

        The bucket list carries every bucket of the range, empty ones
        included, so a gap is drawn as a gap and not as a missing bar.
        """
        parts = self.parts()
        return build_answer(buckets=parts["buckets"], models=parts["models"],
                            state=parts["state"], scanned_at=parts["scanned_at"],
                            last_error=parts["last_error"], unkeyed=parts["unkeyed"],
                            unreadable_files=parts["unreadable_files"],
                            failed_lines=parts["failed_lines"],
                            range_name=range_name, now_epoch=self._now())

    def export(self) -> Dict[str, object]:
        """The report a remote scan reads: counts only, no place and no time.

        Exactly the fields the server side's `parse_report` accepts, so one
        builder's output is the other's checked input. Bucket starts become
        decimal strings because JSON keys are strings. No `scanned_at`: the
        receiving side stamps its OWN clock (a scan time from another
        machine's clock would not be comparable with the local one), and no
        path, directory or file name — the shape has no field they could
        occupy, same as the endpoint's answer.
        """
        parts = self.parts()
        # R-e: `parts()` already clamps the model lists through `_clamp_names`
        # — the one rule the local answer and this export share — to exactly
        # what the server side's `parse_report` accepts: one transcript record
        # with a model id longer than 128 characters, or more than 64 distinct
        # names in one family, would otherwise make every report from this
        # host `report-malformed` for as long as the retention window holds
        # the record — good data, rejected.
        models = parts["models"]
        return {
            "v": REPORT_VERSION,
            "bucket_seconds": BUCKET_SECONDS,
            "buckets": {str(start): {family: list(vals) for family, vals in families.items()}
                        for start, families in parts["buckets"].items()},
            "models": models,
            "unkeyed": parts["unkeyed"],
            "unreadable_files": parts["unreadable_files"],
            "failed_lines": parts["failed_lines"],
            "last_error": parts["last_error"],
        }


def build_answer(*, buckets, models, state, scanned_at, last_error, unkeyed,
                 unreadable_files, failed_lines, range_name,
                 now_epoch) -> Dict[str, object]:
    """Fold 5-minute collection buckets into one range's answer.

    The one builder behind the local `snapshot()`, behind a single host's
    answer and behind the merged `all` answer, so the three cannot differ in
    shape. `buckets` is `{bucket_start_epoch: {family: [6 ints]}}`; `models`
    maps a family to any iterable of names, sorted here so a caller cannot
    order them differently than the local collector does.

    The bucket list carries every bucket of the range, empty ones included,
    so a gap is drawn as a gap and not as a missing bar.
    """
    if range_name not in RANGES:
        raise ValueError(f"unknown range: {range_name!r}")
    bucket_seconds, bucket_count = RANGES[range_name]
    last_start = int(now_epoch // bucket_seconds) * bucket_seconds
    first_start = last_start - (bucket_count - 1) * bucket_seconds

    # Fold the 5-minute collection buckets into the range's buckets. The
    # range check runs on the FOLDED target: with a 30-minute range bucket
    # a 5-minute start can sit after `last_start` and still belong to it.
    folded: Dict[int, Dict[str, List[int]]] = {}
    for start, families in buckets.items():
        target = int(start // bucket_seconds) * bucket_seconds
        if target < first_start or target > last_start:
            continue
        for family, vals in families.items():
            slot = folded.setdefault(target, {}).setdefault(family, [0] * 6)
            for index in range(6):
                slot[index] += vals[index]

    totals_acc: Dict[str, List[int]] = {}
    for families in folded.values():
        for family, vals in families.items():
            slot = totals_acc.setdefault(family, [0] * 6)
            for index in range(6):
                slot[index] += vals[index]

    bucket_list = []
    for index in range(bucket_count):
        start = first_start + index * bucket_seconds
        families = folded.get(start, {})
        bucket_list.append({
            "t": _iso(start),
            "by": {family: _figures(families[family])
                   for family in FAMILY_ORDER if family in families},
        })

    sorted_models = {family: sorted(names) for family, names in models.items()}
    families_list = [f for f in FAMILY_ORDER
                     if any(totals_acc.get(f, [0] * 6))]
    return {
        "state": state,
        "range": range_name,
        "bucket_seconds": bucket_seconds,
        "from": _iso(first_start),
        "to": _iso(last_start + bucket_seconds),
        "families": families_list,
        "models": {family: sorted_models.get(family, []) for family in families_list},
        "buckets": bucket_list,
        "totals": {family: _figures(totals_acc[family])
                   for family in families_list},
        "weights": dict(WEIGHTS),
        "weights_note": WEIGHTS_NOTE,
        "scanned_at": scanned_at,
        "last_error": last_error,
        "unkeyed": unkeyed,
        "unreadable_files": unreadable_files,
        "failed_lines": failed_lines,
    }


def not_running_snapshot(range_name: str = "24h") -> Dict[str, object]:
    """The answer a server with no collector gives.

    The bucket list is still present — the reader must be able to tell from
    `state` alone that an empty bucket here is not a measurement.
    """
    # One clock reading, so from/to and the buckets agree.
    return build_answer(buckets={}, models={}, state="not-running", scanned_at=None,
                        last_error="collector-not-running", unkeyed=0,
                        unreadable_files=0, failed_lines=0,
                        range_name=range_name, now_epoch=time.time())


def report(projects_dir=None, agy_dir=None) -> Dict[str, object]:
    """One pass over a transcripts directory, as the `__main__` block runs it.

    This is the form a remote host's usage is read in: the collector's own
    source file, shipped to `python3 -` over ssh, makes one pass and prints
    `export()` as JSON. The failure boundary is `_pass` on purpose: a missing
    transcript directory becomes the report's error word instead of a
    traceback on stdout, which the reader would count as a malformed report
    and lose the reason for.
    """
    collector = UsageHistory(projects_dir=projects_dir, agy_dir=agy_dir)
    collector._pass()
    return collector.export()


if __name__ == "__main__":
    import sys
    sys.stdout.write(json.dumps(report()))
    sys.stdout.write("\n")
