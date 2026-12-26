"""The remote usage scanner: hosts from machine config, the collector's own
file run as the scan, a report checked as untrusted input, and a state per
host that never reads as a quiet host.

The collector-level tests use an injected `scan`; the real `scan_host` is
driven through its `argv` seam with a local interpreter instead of ssh, which
exercises the same reader loop, the same termination paths and the same
report parsing without leaving this machine. The transcripts live under a
directory deliberately named after a project, so the no-leak assertions have
something to catch.
"""

from __future__ import annotations

import inspect
import json
import logging
import os
import resource
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from set_orch import heavy_runs
from set_orch.usage import history as history_module
from set_orch.usage import remote as remote_module
from set_orch.usage.history import UsageHistory
from set_orch.usage.remote import (
    MAX_REPORT_BYTES, CELL_CEILING, REMOTE_INTERVAL_SECONDS, SCAN_TIMEOUT_S,
    ConfigUnreadable, HostListing, MalformedReport, RemoteHost,
    RemoteUsageHistory, UnknownSource, answer_for, configured_hosts,
    hosts_with_skips, parse_report, scan_argv, scan_host,
)

SECRET = "-secret-project-name"


def _config_get(value):
    """A `local_config.get` stand-in serving one key."""
    def get(key, default=None, **kwargs):
        return value if key == "usage_history.hosts" else default
    return get


def _heavy(name="buildbox", ssh="bb"):
    return lambda: [SimpleNamespace(name=name, ssh=ssh)]


def _report_bytes(buckets=None, models=None, *, unkeyed=0, unreadable=0,
                  failed=0, last_error=None, **extra):
    """A well-formed report, except where a test says otherwise."""
    report = {
        "v": 1,
        "bucket_seconds": 300,
        "buckets": {str(start): families for start, families in (buckets or {}).items()},
        "models": models or {},
        "unkeyed": unkeyed,
        "unreadable_files": unreadable,
        "failed_lines": failed,
        "last_error": last_error,
    }
    report.update(extra)
    return json.dumps(report).encode()


def _scan_returning(outcomes):
    """An injected scan that plays back fixed outcomes, one per call."""
    calls = []

    def scan(host, stop):
        calls.append(host.name)
        outcome = outcomes.pop(0)
        if isinstance(outcome, bytes):
            return (outcome, None)
        return outcome

    scan.calls = calls
    return scan


def _host_parts(remote, name):
    """One host's parts, through the production reader `sources_snapshot`
    (N-C: the delegating readers are gone; what the tests asserted of them
    is asserted of the reader the answers actually use)."""
    return remote.sources_snapshot(name)[2]


def _all_parts(remote):
    """Every ready host's parts, through the production reader."""
    return remote.sources_snapshot(None)[3]


# ---- Requirement: hosts come from machine config only -------------------------

def test_no_host_configured():
    assert configured_hosts(get=_config_get(None)) == []
    assert configured_hosts(get=_config_get("")) == []
    assert configured_hosts(get=_config_get("[]")) == []


def test_a_host_named_by_reference():
    hosts = configured_hosts(get=_config_get('["buildbox"]'), heavy_hosts=_heavy())
    assert hosts == [RemoteHost(name="buildbox", ssh="bb")]


def test_a_host_with_its_own_alias():
    hosts = configured_hosts(get=_config_get([{"name": "laptop", "ssh": "lap"}]))
    assert hosts == [RemoteHost(name="laptop", ssh="lap")]


def test_an_entry_that_cannot_be_used(caplog):
    with caplog.at_level(logging.WARNING):
        hosts = configured_hosts(get=_config_get([
            "nowhere",                                   # names no heavy-run host
            {"name": "all", "ssh": "x"},                 # a reserved name
            {"name": "ok", "ssh": "-oProxyCommand=x"},   # an alias that starts with -
            {"name": "fine", "ssh": "bb"},               # the valid one
        ]), heavy_hosts=_heavy())
    assert hosts == [RemoteHost(name="fine", ssh="bb")]
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) >= 3


@pytest.mark.parametrize("entry", [
    {"name": "local", "ssh": "bb"},             # a reserved name
    {"name": "all", "ssh": "bb"},               # the other reserved name
    {"name": "bad name!", "ssh": "bb"},         # a character outside the set
    {"name": "x" * 33, "ssh": "bb"},            # longer than 32 characters
    {"name": 7, "ssh": "bb"},                   # a name that is not a string
    {"name": "ok"},                             # no alias at all
    {"name": "ok", "ssh": ""},                  # an empty alias
    {"name": "ok", "ssh": 5},                   # an alias that is not a string
    5,                                          # neither a string nor an object
])
def test_every_skip_rule(entry):
    assert configured_hosts(get=_config_get([entry])) == []


def test_a_repeated_name_is_skipped():
    hosts = configured_hosts(get=_config_get(
        [{"name": "one", "ssh": "bb"}, {"name": "one", "ssh": "cc"}]))
    assert hosts == [RemoteHost(name="one", ssh="bb")]


def test_invalid_json_config_is_unreadable():
    # Invalid JSON is NOT "no hosts": an unreadable list would silently drop
    # every configured host and its counts, so it raises instead.
    with pytest.raises(ConfigUnreadable):
        configured_hosts(get=_config_get("not json"))


@pytest.mark.parametrize("raw", [
    '{"name": "x"}',   # valid JSON, an object
    "5",               # valid JSON, a number
    "null",            # valid JSON, the literal null
    '"hosts"',         # valid JSON, a string
])
def test_a_non_list_config_is_unreadable_too(raw):
    # The other broken shape behaves the same as invalid JSON: an object, a
    # number or `null` where a list belongs is a broken config, and "no
    # hosts" would silently drop every host's counts.
    with pytest.raises(ConfigUnreadable):
        configured_hosts(get=_config_get(raw))


def _two_key_get(usage, heavy):
    """A `local_config.get` stand-in serving both config keys."""
    def get(key, default=None, **kwargs):
        if key == "usage_history.hosts":
            return usage
        if key == "heavy_runs.hosts":
            return heavy
        return default
    return get


@pytest.mark.parametrize("broken", [
    "not json",           # invalid JSON
    '{"name": "x"}',      # valid JSON, an object
    "5",                  # valid JSON, a number
])
def test_a_broken_heavy_runs_list_is_unreadable_for_a_reference_entry(broken):
    # F-1: `heavy_runs.hosts()` swallows a broken config into "no hosts",
    # which would make every string-entry host vanish with its counts and
    # nothing would name the cause. The raw value is read first; a key that is
    # present but unreadable raises instead.
    with pytest.raises(ConfigUnreadable):
        configured_hosts(get=_two_key_get('["buildbox"]', broken))


def test_an_unset_heavy_runs_list_skips_the_reference_without_raising():
    # An unset `heavy_runs.hosts` is readable and simply has no hosts: the
    # reference is skipped as today, with no exception.
    assert configured_hosts(get=_two_key_get('["buildbox"]', None)) == []
    assert configured_hosts(get=_two_key_get('["buildbox"]', "")) == []


@pytest.mark.parametrize("broken", [
    "not json",           # invalid JSON
    '{"name": "x"}',      # valid JSON, an object
    "5",                  # valid JSON, a number
])
def test_an_all_object_list_ignores_a_broken_heavy_run_list(broken):
    """W-2: the F-1 raw read lives inside the reference branch, so a list of
    object entries never judges the heavy-run key — through the real `get`
    path (not the injected `heavy_hosts`), a broken `heavy_runs.hosts`
    cannot stop the object hosts from being scanned."""
    hosts = configured_hosts(get=_two_key_get('[{"name": "laptop", "ssh": "lap"}]',
                                              broken))
    assert hosts == [RemoteHost(name="laptop", ssh="lap")]


def test_a_shape_skipped_string_entry_does_not_stop_a_later_reference():
    """W-2's other half: the first string entry is skipped for its shape and
    the heavy-run resolution happens on the LATER valid reference, which then
    resolves through the real `get` path."""
    hosts = configured_hosts(get=_two_key_get(
        '["not a host name!", "buildbox"]',
        '[{"name": "buildbox", "ssh": "bb"}]'))
    assert hosts == [RemoteHost(name="buildbox", ssh="bb")]


def test_the_heavy_run_list_is_read_once_for_reference_entries():
    """N-9/N-E: three reference entries read `heavy_runs.hosts` ONCE — the
    raw value the F-1 check validates is the value the hosts are resolved
    from, handed on, so one `get` of the key per call. A second read (the
    one `heavy_runs.hosts` itself used to make) could resolve a DIFFERENT
    value than the one that was validated; per-entry re-resolution would
    make six."""
    reads = []

    def get(key, default=None, **kwargs):
        if key == "heavy_runs.hosts":
            reads.append(1)
            return ('[{"name": "buildbox", "ssh": "bb"},'
                    ' {"name": "laptop", "ssh": "lap"},'
                    ' {"name": "box3", "ssh": "b3"}]')
        if key == "usage_history.hosts":
            return '["buildbox", "laptop", "box3"]'
        return default

    hosts = configured_hosts(get=get)
    assert [host.name for host in hosts] == ["buildbox", "laptop", "box3"]
    assert len(reads) == 1, "the raw read is the only one; the hosts come out of it"


def test_an_unencodable_alias_is_skipped_counted_and_the_valid_host_scanned():
    """W-A: a lone-surrogate ssh alias (valid JSON — `\\ud800` loads as a
    str) is its own counted skip rule, and NOTHING one entry holds stops the
    round: the bad entry comes FIRST, the valid host after it is still
    scanned, and the word is `entries-skipped`."""
    # Built with chr(): a lone surrogate in a literal breaks the file's compile.
    bad = {"name": "bad", "ssh": chr(0xD800)}
    entries = [bad, {"name": "buildbox", "ssh": "bb"}]
    listing = hosts_with_skips(get=_config_get(entries))
    assert listing.hosts == [RemoteHost(name="buildbox", ssh="bb")]
    assert listing.skipped == 1, "the bad entry is counted once, by its own rule"

    scan = _scan_returning([GOOD])
    remote = RemoteUsageHistory(hosts=lambda: hosts_with_skips(get=_config_get(entries)),
                                scan=scan)
    remote.scan_round()  # must not raise

    assert scan.calls == ["buildbox"], "the valid host after the bad entry is scanned"
    assert _host_parts(remote, "buildbox")["state"] == "ready"
    answer = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert answer["sources_error"] == "entries-skipped"
    assert [s["name"] for s in answer["sources"]] == ["local", "buildbox"]


def test_the_alias_digest_never_raises():
    """W-A's second line: `_alias_digest` encodes with `surrogatepass`, so
    even an alias no skip rule caught cannot raise out of the round's locked
    section — the digest of an unencodable alias is still a digest, and a
    different one per alias."""
    unencodable = remote_module._alias_digest(chr(0xD800))
    assert isinstance(unencodable, str) and unencodable
    assert unencodable != remote_module._alias_digest("bb")
    assert unencodable != remote_module._alias_digest(chr(0xD801))


_SKIP_RULE_CASES = [
    ([], "nowhere"),                                   # names no heavy-run host
    ([], {"name": "local", "ssh": "bb"}),              # a reserved name
    ([], {"name": "all", "ssh": "bb"}),                # the other reserved name
    ([{"name": "dup", "ssh": "bb"}], {"name": "dup", "ssh": "cc"}),  # a repeat
    ([], {"name": "x" * 33, "ssh": "bb"}),             # a name longer than 32
    ([], {"name": "bad name!", "ssh": "bb"}),          # a forbidden character
    ([], {"name": "ok", "ssh": ""}),                   # an empty alias
    ([], {"name": "ok", "ssh": "-oProxyCommand=x"}),   # an alias starting with -
    ([], {"name": "ok", "ssh": chr(0xD800)}),          # an unencodable alias
    ([], 5),                                           # neither a string nor an object
    ([], {"ssh": "bb"}),                               # an object with no name
    ([], "not a host name!"),                          # a string of the wrong shape
]


@pytest.mark.parametrize("prefix,entry", _SKIP_RULE_CASES)
def test_every_skip_rule_counts_the_entry_once_and_keeps_the_sibling(prefix, entry):
    """W-D: EVERY skip rule of `configured_hosts` is counted — deleting the
    `_skip` call of any one leaves its entry skipped with no word and no
    count, the fail-open shape. Each row skips exactly its entry and keeps
    the valid sibling."""
    entries = prefix + [entry, {"name": "laptop", "ssh": "lap"}]
    listing = hosts_with_skips(get=_two_key_get(json.dumps(entries),
                                                '[{"name": "buildbox", "ssh": "bb"}]'))
    expected = ([RemoteHost(name="dup", ssh="bb")] if prefix else []) \
        + [RemoteHost(name="laptop", ssh="lap")]
    assert listing.hosts == expected
    assert listing.skipped == 1


def test_a_list_where_every_entry_is_skipped():
    """W-D's other half, the spec case "even when no host is known": a list
    every entry of which is skipped has no hosts, a skip count equal to its
    entry count, and after a round `sources` is local only with
    `sources_error == "entries-skipped"`."""
    entries = [5, {"name": "all", "ssh": "x"}]
    listing = hosts_with_skips(get=_config_get(entries))
    assert listing.hosts == []
    assert listing.skipped == len(entries)

    remote = RemoteUsageHistory(hosts=lambda: hosts_with_skips(get=_config_get(entries)),
                                scan=_scan_returning([]))
    remote.scan_round()
    answer = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert [s["name"] for s in answer["sources"]] == ["local"]
    assert answer["sources_error"] == "entries-skipped"


def test_a_broken_heavy_runs_list_keeps_the_reference_host_and_its_counts():
    # F-1's failure sequence, end to end: after a successful round, the
    # heavy-run key becomes `not json`; the host and its counts must remain,
    # marked `config-unreadable`, instead of being dropped as "unconfigured".
    state = {"heavy": '[{"name": "buildbox", "ssh": "bb"}]'}
    scan = _scan_returning([GOOD, (None, "unreachable")])
    remote = RemoteUsageHistory(
        hosts=lambda: configured_hosts(
            get=_two_key_get('["buildbox"]', state["heavy"])),
        scan=scan)
    remote.scan_round()
    before = _host_parts(remote,"buildbox")
    assert before["state"] == "ready"

    state["heavy"] = "not json"
    remote.scan_round()  # must not drop the host over the broken second key

    after = _host_parts(remote,"buildbox")
    assert after["state"] == "ready"
    assert after["last_error"] == "config-unreadable"
    assert after["buckets"] == before["buckets"], "the counts are kept"
    assert remote.sources() != [], "the host is still a source for this round"
    assert scan.calls == ["buildbox"], "no host was scanned while unreadable"


def test_no_warning_quotes_a_string_entry_that_names_no_host(caplog):
    # A plain word where a host name belongs may be an ssh alias the operator
    # typed in the wrong list; the skip warning names the rule and the
    # entry's position instead of quoting the entry.
    with caplog.at_level(logging.WARNING):
        hosts = configured_hosts(get=_config_get(["bb"]),
                                 heavy_hosts=_heavy(name="laptop", ssh="lap"))
    assert hosts == []
    assert caplog.records, "the premise: the entry was warned about"
    for record in caplog.records:
        assert "bb" not in record.getMessage()


def test_an_unreadable_config_keeps_the_previous_hosts_and_counts():
    state = {"raw": '[{"name": "buildbox", "ssh": "bb"}]'}

    def hosts():
        return configured_hosts(get=_config_get(state["raw"]))

    remote = RemoteUsageHistory(hosts=hosts,
                                scan=_scan_returning([GOOD, (None, "unreachable")]))
    remote.scan_round()
    before = _host_parts(remote,"buildbox")
    assert before["state"] == "ready"

    state["raw"] = "not json"
    remote.scan_round()  # must not raise and must not drop the host

    after = _host_parts(remote,"buildbox")
    assert after["state"] == "ready"
    assert after["buckets"] == before["buckets"]
    assert remote.sources() != [], "the host is still a source for this round"


def test_an_unreadable_host_list_marks_every_known_host_and_recovers():
    """Three unreadable rounds: hosts and counts kept, none scanned, every
    host carrying `config-unreadable`, state and scan time untouched — then
    one readable round scans again and a success clears the word."""
    state = {"raw": '[{"name": "buildbox", "ssh": "bb"}]'}
    clock = {"now": 1700000000.0}
    scan = _scan_returning([GOOD, GOOD])
    remote = RemoteUsageHistory(
        hosts=lambda: configured_hosts(get=_config_get(state["raw"])),
        scan=scan, now=lambda: clock["now"])
    remote.scan_round()
    before = _host_parts(remote,"buildbox")
    assert before["state"] == "ready"
    scanned_at = before["scanned_at"]

    state["raw"] = "not json"
    for _ in range(3):
        clock["now"] += 5000
        remote.scan_round()
        parts = _host_parts(remote,"buildbox")
        assert parts["state"] == "ready", "the state is untouched"
        assert parts["last_error"] == "config-unreadable"
        assert parts["buckets"] == before["buckets"], "the counts are kept"
        assert parts["unkeyed"] == before["unkeyed"]
        assert parts["scanned_at"] == scanned_at, "nothing was scanned"
        entry = remote.sources()[0]
        assert entry["last_error"] == "config-unreadable"
    assert scan.calls == ["buildbox"], "no host was scanned while unreadable"

    state["raw"] = '[{"name": "buildbox", "ssh": "bb"}]'
    clock["now"] += 5000
    remote.scan_round()

    parts = _host_parts(remote,"buildbox")
    assert parts["last_error"] is None, "a success clears the word"
    assert parts["state"] == "ready"
    assert scan.calls == ["buildbox", "buildbox"]


def test_a_failing_host_list_marks_every_known_host_too():
    # Not only ConfigUnreadable: any failure of the host-list callable keeps
    # the hosts and marks them, instead of showing old counts as current.
    def broken():
        raise RuntimeError("no list")

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD]))
    remote.scan_round()
    remote._hosts = broken
    remote.scan_round()
    assert _host_parts(remote,"buildbox")["last_error"] == "config-unreadable"


def test_a_host_whose_registration_raises_does_not_stop_the_others():
    """W-A: an exception raised inside the locked section of `scan_round`
    for ONE host must not leave the round without scans for the others —
    the broken host's registration is skipped with a warning and the valid
    host after it is still scanned."""
    class ExplodingHost:
        name = "boom"

        @property
        def ssh(self):
            raise RuntimeError("no alias to read")

    scan = _scan_returning([GOOD])
    remote = RemoteUsageHistory(
        hosts=lambda: HostListing([ExplodingHost(), RemoteHost("buildbox", "bb")], 0),
        scan=scan)
    remote.scan_round()  # must not raise

    assert scan.calls == ["buildbox"], "the other host was still scanned"
    assert _host_parts(remote, "buildbox")["state"] == "ready"
    assert [s["name"] for s in remote.sources()] == ["buildbox"]


def test_a_round_that_dies_in_the_locked_section_keeps_the_word():
    """W-A's ordering half: the collector-level word is set only AFTER the
    list was fully processed, so a round that dies inside the locked section
    does not first clear it to None — a round that could not read the list
    must not look like one that read it clean."""
    class SecondPassDies:
        """Iterates once for the `names` pass, raises on the locked pass."""

        def __init__(self):
            self.once = False

        def __iter__(self):
            if self.once:
                raise RuntimeError("die")
            self.once = True
            return iter([RemoteHost("buildbox", "bb")])

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD]))
    remote.scan_round()

    def broken():
        raise ConfigUnreadable("usage_history.hosts is not valid JSON")

    remote._hosts = broken
    remote.scan_round()  # sets the word

    remote._hosts = lambda: SecondPassDies()
    with pytest.raises(RuntimeError):
        remote.scan_round()  # dies inside the lock, before the word is set

    assert remote.sources_snapshot(parts=False)[1] == "config-unreadable", \
        "the word was not cleared to None before the round died"


def test_an_injected_hosts_callable_returning_a_plain_list_still_works():
    """N-B: the listing is told from a plain list by the named type — an
    injected `hosts` callable returning a list works with skipped = 0."""
    scan = _scan_returning([GOOD])
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=scan)
    remote.scan_round()
    assert scan.calls == ["buildbox"]
    assert remote.sources_snapshot(parts=False)[1] is None


def test_an_injected_hosts_callable_returning_a_plain_tuple_still_works():
    """N-B: the same, for a plain TUPLE of hosts — the old `isinstance(…,
    tuple)` check unpacked a two-host tuple into (host, count) and the round
    then died on every pass; by the named type it works, skipped = 0."""
    scan = _scan_returning([GOOD, GOOD])
    remote = RemoteUsageHistory(
        hosts=lambda: (RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")),
        scan=scan)
    remote.scan_round()

    assert scan.calls == ["buildbox", "laptop"]
    assert [s["name"] for s in remote.sources()] == ["buildbox", "laptop"]
    assert remote.sources_snapshot(parts=False)[1] is None


def test_the_unreadable_warning_names_the_broken_key_from_the_exception(caplog):
    """N-2: the warning names the rule the exception's own message carries —
    the `ConfigUnreadable` messages hold the config key and no data — so a
    broken `heavy_runs.hosts` (which raises through the same branch after
    F-1) is named as that key, not as the hard-coded `usage_history.hosts`."""
    remote = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(get=_config_get("not json")),
        scan=_scan_returning([]))
    with caplog.at_level(logging.WARNING):
        remote.scan_round()
    assert any("usage_history.hosts" in r.getMessage() for r in caplog.records)

    caplog.clear()
    broken_heavy = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(get=_two_key_get('["buildbox"]',
                                                        "not json")),
        scan=_scan_returning([]))
    with caplog.at_level(logging.WARNING):
        broken_heavy.scan_round()
    assert any("heavy_runs.hosts" in r.getMessage() for r in caplog.records), \
        "the broken key is the one the warning names"
    assert not any("usage_history.hosts" in r.getMessage()
                   for r in caplog.records), "not the other, hard-coded key"


def test_no_warning_quotes_the_alias(caplog):
    with caplog.at_level(logging.WARNING):
        configured_hosts(get=_config_get([
            {"name": "all", "ssh": "top-secret-alias"},
            {"name": "x" * 33, "ssh": "top-secret-alias"},
            {"name": "ok", "ssh": "-top-secret-alias"},
        ]))
    assert caplog.records, "the premise: something was warned about"
    for record in caplog.records:
        assert "top-secret-alias" not in record.getMessage()


def test_a_string_entry_failing_the_name_pattern_is_skipped_unquoted(caplog):
    # An ssh alias mistakenly written where a host name belongs is a string
    # that fails the name pattern; the skip warning must not quote it.
    with caplog.at_level(logging.WARNING):
        hosts = configured_hosts(get=_config_get(["my top-secret alias!"]))
    assert hosts == []
    assert caplog.records, "the premise: the entry was warned about"
    for record in caplog.records:
        assert "top-secret" not in record.getMessage()
        assert "alias" not in record.getMessage()


def test_no_skip_warning_quotes_the_entries_name_or_alias(caplog):
    """S-1: every skip rule names the rule and the entry's INDEX only — no
    warning carries the entry's name or its ssh alias, whichever rule fired."""
    cases = [
        [{"name": "all", "ssh": "zz-alias-a"}],        # a reserved name
        [{"name": "bad zzname!", "ssh": "zz-alias-b"}],  # outside the charset
        [{"name": "ok", "ssh": "-zz-alias-c"}],        # an alias starting with -
        [{"name": "ok", "ssh": ""}],                   # an empty alias
        [{"name": "ok", "ssh": 5}],                    # a non-string alias
        [5],                                           # neither name nor object
        # A repeated name: the SECOND entry is the one skipped.
        [{"name": "zzdup", "ssh": "a"}, {"name": "zzdup", "ssh": "zz-alias-d"}],
    ]
    for entries in cases:
        caplog.clear()
        with caplog.at_level(logging.WARNING):
            accepted = configured_hosts(get=_config_get(entries))
        # The repeat case accepts its FIRST entry; every other case skips all.
        assert accepted in ([], [RemoteHost(name="zzdup", ssh="a")]), entries
        assert caplog.records, f"the premise: {entries!r} was warned about"
        for record in caplog.records:
            message = record.getMessage()
            assert "zz-alias" not in message, message
            assert "zzname" not in message, message
            assert "zzdup" not in message, message
            if entries == [{"name": "all", "ssh": "zz-alias-a"}]:
                assert "all" not in message, "the reserved name is not quoted"


def test_a_host_added_while_the_server_runs():
    listing = {"hosts": [RemoteHost("buildbox", "bb")]}
    scan = _scan_returning([_report_bytes({300: {"sonnet": [1] * 6}}),
                            _report_bytes({300: {"sonnet": [1] * 6}}),
                            _report_bytes({300: {"glm": [1] * 6}})])
    remote = RemoteUsageHistory(hosts=lambda: listing["hosts"], scan=scan)
    remote.scan_round()

    listing["hosts"].append(RemoteHost("laptop", "lap"))
    remote.scan_round()

    assert [s["name"] for s in remote.sources()] == ["buildbox", "laptop"]
    assert _host_parts(remote,"laptop") is not None
    assert scan.calls == ["buildbox", "buildbox", "laptop"]


def test_a_host_removed_while_the_server_runs():
    listing = [RemoteHost("buildbox", "bb")]
    scan = _scan_returning([_report_bytes({300: {"sonnet": [1] * 6}}),
                            _report_bytes({})])
    remote = RemoteUsageHistory(hosts=lambda: listing, scan=scan)
    remote.scan_round()
    assert _host_parts(remote,"buildbox") is not None

    listing.clear()
    remote.scan_round()

    assert remote.sources() == []
    assert _host_parts(remote,"buildbox") is None


def test_a_host_removed_in_one_round_and_re_added_in_a_later_one():
    """S-7: the re-add path. A host the round-after-next sees again starts as
    `scanning` with no counts — its old counts were dropped with the removal
    and do not come back with the name."""
    listing = {"hosts": [RemoteHost("buildbox", "bb")]}
    scan = _scan_returning([GOOD, (None, "unreachable")])
    remote = RemoteUsageHistory(hosts=lambda: listing["hosts"], scan=scan)
    remote.scan_round()
    assert _host_parts(remote,"buildbox")["state"] == "ready"

    listing["hosts"] = []
    remote.scan_round()  # the removal round: no scan runs

    listing["hosts"] = [RemoteHost("buildbox", "bb")]
    remote.scan_round()  # the re-add round: the first scan fails

    parts = _host_parts(remote,"buildbox")
    assert parts["state"] == "scanning", "a re-added host starts over"
    assert parts["scanned_at"] is None
    assert parts["buckets"] == {} and parts["models"] == {}
    assert (parts["unkeyed"], parts["unreadable_files"],
            parts["failed_lines"]) == (0, 0, 0), "the old counts are gone"


def test_a_changed_ssh_alias_under_the_same_name_restarts_the_host():
    """N-j: the alias is the machine; the name is only the operator's label.
    A name whose alias changed between rounds held ANOTHER machine's counts,
    so they are dropped and the host restarts as `scanning`."""
    listing = {"host": RemoteHost("buildbox", "bb")}
    scan = _scan_returning([GOOD, (None, "unreachable")])
    remote = RemoteUsageHistory(hosts=lambda: [listing["host"]], scan=scan)
    remote.scan_round()
    before = _host_parts(remote,"buildbox")
    assert before["state"] == "ready" and before["buckets"]

    listing["host"] = RemoteHost("buildbox", "other-machine")
    remote.scan_round()

    parts = _host_parts(remote,"buildbox")
    assert parts["state"] == "scanning", "the counts were another machine's"
    assert parts["scanned_at"] is None
    assert parts["buckets"] == {} and parts["models"] == {}
    assert (parts["unkeyed"], parts["unreadable_files"],
            parts["failed_lines"]) == (0, 0, 0)
    assert parts["last_error"] == "unreachable", "the new machine was scanned"


def test_the_collector_holds_no_ssh_alias_after_a_round():
    """W-1: the spec forbids the collector's memory carrying an ssh alias.
    After a round, the only trace of the alias is its sha256 digest: every
    attribute, walked recursively through dicts, lists, tuples and sets,
    holds no string that contains the alias."""
    alias = "top-secret-alias"
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", alias)],
                                scan=_scan_returning([GOOD]))
    remote.scan_round()
    assert _host_parts(remote,"buildbox")["state"] == "ready", \
        "the premise: a round ran"

    leaked = []

    def walk(value, where):
        if isinstance(value, str):
            if alias in value:
                leaked.append(where)
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, f"{where}[{key!r}]")
        elif isinstance(value, (list, tuple, set, frozenset)):
            for item in value:
                walk(item, f"{where}[]")

    walk(vars(remote), "remote")
    assert leaked == []


# ---- Requirement: a host is scanned by the same code as this machine ----------

def _fixture(tmp_path):
    """Transcripts under a project-named directory, near the real clock."""
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    now = time.time()
    stamp = datetime.fromtimestamp(now - 60, timezone.utc).isoformat().replace("+00:00", "Z")

    def line(*, model="claude-sonnet-5-5", request_id="r1", message_id="msg_1"):
        message = {"model": model, "usage": {
            "input_tokens": 10, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_creation": {"ephemeral_5m_input_tokens": 0,
                               "ephemeral_1h_input_tokens": 0},
            "output_tokens": 5}}
        if message_id is not None:
            message["id"] = message_id
        record = {"type": "assistant", "timestamp": stamp, "message": message}
        if request_id is not None:
            record["requestId"] = request_id
        return json.dumps(record)

    (projects / "s.jsonl").write_text(
        line(request_id="r1") + "\n"
        + line(model="glm-5.3", request_id=None, message_id="msg_g") + "\n")
    return projects, now


def _scan_locally(host, monkeypatch, **kwargs):
    """The real scan_host, with a local interpreter in ssh's place.

    `-S` as well as `-I`: without it the editable install keeps
    site-packages importable here, and an absolute `set_orch.*` import inside
    history.py would pass the test and fail on the host.
    """
    return scan_host(host, threading.Event(),
                     argv=lambda h: [sys.executable, "-I", "-S", "-"], **kwargs)


def test_the_shipped_script_and_the_collector_agree(tmp_path, monkeypatch):
    projects, now = _fixture(tmp_path)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    collector = UsageHistory(projects_dir=projects, now=lambda: now)
    collector.scan_once()

    data, outcome = _scan_locally(RemoteHost("buildbox", "bb"), monkeypatch,
                                  timeout=60)

    assert outcome is None
    export = collector.export()
    assert parse_report(data) == {
        "buckets": {int(start): families for start, families in export["buckets"].items()},
        "models": export["models"],
        "unkeyed": export["unkeyed"],
        "unreadable_files": export["unreadable_files"],
        "failed_lines": export["failed_lines"],
        "last_error": export["last_error"],
    }


def test_a_request_key_without_a_request_id_on_a_host(tmp_path, monkeypatch):
    projects, _ = _fixture(tmp_path)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))

    data, outcome = _scan_locally(RemoteHost("buildbox", "bb"), monkeypatch,
                                  timeout=60)

    assert outcome is None
    parsed = parse_report(data)
    glm = parsed["buckets"][next(iter(parsed["buckets"]))]["glm"]
    assert glm[0] == 1, "the GLM-style record is counted, once"
    assert parsed["models"]["glm"] == ["glm-5.3"]


def _recording_popen():
    holder = {}

    def popen(argv, **kwargs):
        holder["stdin"] = kwargs.get("stdin")
        holder["process"] = subprocess.Popen(argv, **kwargs)
        holder["stdout"] = holder["process"].stdout
        # Read while the child lives: after the function reaps it, the pid
        # answers nothing (and may have been reused).
        holder["pgid"] = os.getpgid(holder["process"].pid)
        return holder["process"]

    return popen, holder


def _assert_reaped(process):
    """The function itself reaped the child: no zombie, no poll() first —
    `poll()` would reap it and hide exactly what this asserts."""
    with pytest.raises(ProcessLookupError):
        os.kill(process.pid, 0)


def test_a_scan_that_does_not_end():
    popen, holder = _recording_popen()

    data, outcome = scan_host(
        RemoteHost("buildbox", "bb"), threading.Event(),
        argv=lambda h: [sys.executable, "-c", "import time; time.sleep(30)"],
        timeout=0.6, popen=popen)

    assert data is None and outcome == "unreachable"
    _assert_reaped(holder["process"])
    assert holder["stdin"].closed, "the stdin file the function opened is closed"


def test_a_stop_during_a_scan():
    stop = threading.Event()
    threading.Timer(0.4, stop.set).start()
    popen, holder = _recording_popen()

    data, outcome = scan_host(
        RemoteHost("buildbox", "bb"), stop,
        argv=lambda h: [sys.executable, "-c", "import time; time.sleep(30)"],
        timeout=30, popen=popen)

    assert data is None and outcome == "stopped"
    _assert_reaped(holder["process"])
    assert holder["stdin"].closed


def test_the_child_runs_in_its_own_session():
    popen, holder = _recording_popen()

    scan_host(RemoteHost("buildbox", "bb"), threading.Event(),
              argv=lambda h: [sys.executable, "-c", "pass"], popen=popen)

    # Its own process group, so ending the scan can end the whole group —
    # an ssh ProxyCommand grandchild included — without touching this process.
    assert holder["pgid"] == holder["process"].pid
    assert holder["pgid"] != os.getpgrp()


def test_a_child_that_ignores_sigterm_is_killed():
    popen, holder = _recording_popen()

    data, outcome = scan_host(
        RemoteHost("buildbox", "bb"), threading.Event(),
        argv=lambda h: [sys.executable, "-c",
                        "import signal, time; "
                        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                        "time.sleep(30)"],
        timeout=0.5, popen=popen)

    assert data is None and outcome == "unreachable"
    assert holder["process"].returncode is not None, \
        "SIGKILL after the ignored SIGTERM ended the child"
    _assert_reaped(holder["process"])


def _grandchild_argv(pidfile):
    """A child that starts a grandchild (`sleep`) in its own group and blocks;
    the grandchild writes its pid to `pidfile` before the child settles."""
    return lambda h: [sys.executable, "-c",
                      "import subprocess, sys, time\n"
                      "g = subprocess.Popen(['sleep', '300'])\n"
                      f"open({str(pidfile)!r}, 'w').write(str(g.pid))\n"
                      "time.sleep(300)\n"]


def _pid_is_gone(pid, timeout=10):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        time.sleep(0.02)
    return False


def test_ending_the_scan_ends_the_whole_group_grandchild_included(tmp_path):
    """A raising read reaches `scan_host`'s `finally` with the child alive;
    the finally ends the process GROUP there, so a grandchild the child
    started (an ssh ProxyCommand's shape) does not outlive the pipe."""
    pidfile = tmp_path / "grandchild.pid"

    def raising_read(process, stop, deadline, max_bytes):
        waited = time.time() + 10
        while not pidfile.exists() and time.time() < waited:
            time.sleep(0.02)
        raise OSError("the read itself failed")

    popen, holder = _recording_popen()
    with pytest.raises(OSError):
        scan_host(RemoteHost("buildbox", "bb"), threading.Event(),
                  argv=_grandchild_argv(pidfile), timeout=30,
                  popen=popen, read=raising_read)

    grandchild = int(pidfile.read_text())
    assert _pid_is_gone(holder["process"].pid), "the child is gone"
    assert _pid_is_gone(grandchild), "the grandchild ended with the group"


def test_a_timeout_and_a_stop_end_the_grandchild_too(tmp_path):
    for scan_kwargs in (
        {"timeout": 2.0, "stop": threading.Event()},
        {"timeout": 30, "stop": threading.Event()},
    ):
        pidfile = tmp_path / f"grandchild-{scan_kwargs['timeout']}.pid"
        stop = scan_kwargs["stop"]
        if scan_kwargs["timeout"] == 30:
            threading.Timer(1.5, stop.set).start()
        popen, holder = _recording_popen()
        data, outcome = scan_host(
            RemoteHost("buildbox", "bb"), stop,
            argv=_grandchild_argv(pidfile), popen=popen,
            timeout=scan_kwargs["timeout"])
        assert data is None and outcome in ("unreachable", "stopped")
        deadline = time.time() + 10
        while not pidfile.exists() and time.time() < deadline:
            time.sleep(0.02)
        grandchild = int(pidfile.read_text())
        assert _pid_is_gone(holder["process"].pid)
        assert _pid_is_gone(grandchild), "the group ended, not only the leader"


def _pid_gone_or_zombie(pid, timeout=2.0):
    """Poll every 50 ms for up to `timeout` s; a ZOMBIE counts as gone, so a
    slow reaper cannot make a grandchild test flake (T-b)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return True
        try:
            with open(f"/proc/{pid}/stat", "rb") as handle:
                # The state letter is the first field after the comm column,
                # which the kernel writes in parentheses.
                state = handle.read().rsplit(b")", 1)[-1].split()[0]
            if state == b"Z":
                return True
        except (OSError, IndexError):
            return True  # it left between the two probes
        time.sleep(0.05)
    return False


def test_a_grandchild_that_ignores_sigterm_dies_after_a_normal_exit(tmp_path):
    """R-b: the leader starts a grandchild that ignores SIGTERM, prints a
    valid report and exits 0 — the NORMAL path, where nothing used to end the
    group at all. After `scan_host` returns, the grandchild is gone."""
    pidfile = tmp_path / "grandchild-normal-exit.pid"
    popen, holder = _recording_popen()

    data, outcome = scan_host(
        RemoteHost("buildbox", "bb"), threading.Event(),
        argv=lambda h: [sys.executable, "-c",
                        "import subprocess, sys\n"
                        # The grandchild's output is redirected: it must not
                        # inherit the report pipe, or the leader's exit would
                        # not end the stream the reader waits on.
                        "g = subprocess.Popen([sys.executable, '-c', "
                        "'import signal, time; "
                        "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                        "time.sleep(300)'], "
                        "stdout=subprocess.DEVNULL, "
                        "stderr=subprocess.DEVNULL)\n"
                        f"open({str(pidfile)!r}, 'w').write(str(g.pid))\n"
                        "sys.stdout.write('report')\n"
                        "sys.stdout.flush()\n"],
        timeout=30, popen=popen)

    assert outcome is None and data == b"report", "the normal exit-0 path"
    deadline = time.time() + 5
    while not pidfile.exists() and time.time() < deadline:
        time.sleep(0.01)
    grandchild = int(pidfile.read_text())
    assert _pid_gone_or_zombie(holder["process"].pid)
    assert _pid_gone_or_zombie(grandchild), \
        "the group was killed after the leader's exit, not only the leader"


def test_a_process_that_survived_the_first_ending_is_not_ended_twice(monkeypatch):
    """R-a: when an ending helper already ran and the process still did not
    leave, the `finally` must not run a SECOND ending — the total time
    `scan_host` can spend ending one process stays at one 3 s + 5 s attempt."""
    import io

    calls = []
    real_end = remote_module._end_process

    def counting_end(process, name):
        calls.append(1)
        return real_end(process, name)

    monkeypatch.setattr(remote_module, "_end_process", counting_end)

    class Immortal:
        """A process object that survives every signal and every wait."""

        pid = 999999999  # no such process: killpg falls back to send_signal

        def __init__(self):
            self.stdout = io.BytesIO()
            self.returncode = None

        def send_signal(self, sig):
            pass

        def poll(self):
            return None

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired(cmd="scan", timeout=timeout)

    data, outcome = scan_host(
        RemoteHost("buildbox", "bb"), threading.Event(),
        argv=lambda h: ["nothing"], timeout=1,
        popen=lambda argv, **kwargs: Immortal(),
        read=lambda process, stop, deadline, max_bytes: (b"", "unreachable"))

    assert data is None and outcome == "unreachable"
    assert calls == [1], "the ending ran once, not again in the finally"


def test_the_stdout_pipe_and_the_stdin_file_are_closed_on_every_path():
    """Success, timeout, and a read that raises: `scan_host` returns (or
    raises) with both the stdout pipe and the opened stdin file closed."""
    # The success path.
    popen, holder = _recording_popen()
    scan_host(RemoteHost("buildbox", "bb"), threading.Event(),
              argv=lambda h: [sys.executable, "-c", "print('ok')"],
              popen=popen)
    assert holder["stdout"].closed, "the stdout pipe is closed on success"
    assert holder["stdin"].closed, "the stdin file is closed on success"

    # The timeout path.
    popen, holder = _recording_popen()
    scan_host(RemoteHost("buildbox", "bb"), threading.Event(),
              argv=lambda h: [sys.executable, "-c", "import time; time.sleep(30)"],
              timeout=0.5, popen=popen)
    assert holder["stdout"].closed, "the stdout pipe is closed after a timeout"
    assert holder["stdin"].closed, "the stdin file is closed after a timeout"

    # A read that raises.
    def raising_read(process, stop, deadline, max_bytes):
        raise OSError("boom")

    popen, holder = _recording_popen()
    with pytest.raises(OSError):
        scan_host(RemoteHost("buildbox", "bb"), threading.Event(),
                  argv=lambda h: [sys.executable, "-c", "import time; time.sleep(30)"],
                  timeout=30, popen=popen, read=raising_read)
    assert holder["stdout"].closed, "the stdout pipe is closed after a raising read"
    assert holder["stdin"].closed, "the stdin file is closed after a raising read"


def test_exit_255_is_unreachable_and_127_is_scan_failed():
    for code, word in ((255, "unreachable"), (127, "scan-failed")):
        data, outcome = scan_host(
            RemoteHost("buildbox", "bb"), threading.Event(),
            argv=lambda h: [sys.executable, "-c", f"import sys; sys.exit({code})"])
        assert data is None and outcome == word


def test_output_past_the_size_cap_is_report_malformed():
    data, outcome = scan_host(
        RemoteHost("buildbox", "bb"), threading.Event(),
        argv=lambda h: [sys.executable, "-c", "print('x' * 200000)"],
        max_bytes=1000)

    assert data is None and outcome == "report-malformed"


def test_a_scan_reads_stdout_with_a_selector_above_fd_1023():
    """`select.select` fails outright once the pipe's fd is 1024 or higher,
    and this server is a long-lived process full of sockets — the reader must
    work whichever fd the pipe lands on."""
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    original = (soft, hard)
    keep = []
    try:
        # An unlimited soft limit can already hold the descriptor; only a
        # finite one at or under 1024 needs raising, and only when the hard
        # side allows it.
        if soft != resource.RLIM_INFINITY and soft <= 1024 \
                and (hard == resource.RLIM_INFINITY or hard > 1100):
            raised = 4096 if hard == resource.RLIM_INFINITY else min(hard, 4096)
            resource.setrlimit(resource.RLIMIT_NOFILE, (raised, hard))
            soft = raised
        if soft != resource.RLIM_INFINITY and soft <= 1024:
            pytest.skip("this process cannot hold a descriptor above 1023")
        while True:
            handle = open(os.devnull, "rb")
            keep.append(handle)
            if handle.fileno() > 1023:
                break
        data, outcome = scan_host(
            RemoteHost("buildbox", "bb"), threading.Event(),
            argv=lambda h: [sys.executable, "-c", "print('report')"])
        assert outcome is None
        assert data == b"report\n"
    finally:
        for handle in keep:
            handle.close()
        # The limit is this process's, not the test's: leaking a raised limit
        # changes what every later test may open — also on the skip path.
        resource.setrlimit(resource.RLIMIT_NOFILE, original)
    assert resource.getrlimit(resource.RLIMIT_NOFILE) == original, \
        "the raised limit did not leak past this test"


def test_a_child_without_a_process_group_is_signaled_on_its_own():
    """A popen seam without `start_new_session`: `killpg` finds no group and
    the signal falls back to the child itself, so ending the scan is never a
    silent no-op followed by an unbounded wait."""
    def plain_popen(argv, **kwargs):
        kwargs.pop("start_new_session", None)
        return subprocess.Popen(argv, **kwargs)

    result = {}

    def run():
        result["value"] = scan_host(
            RemoteHost("buildbox", "bb"), threading.Event(),
            argv=lambda h: [sys.executable, "-c",
                            "import signal, time; "
                            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                            "time.sleep(30)"],
            timeout=0.5, popen=plain_popen)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout=15)

    assert not thread.is_alive(), "the bounded waits returned"
    data, outcome = result["value"]
    assert data is None and outcome == "unreachable"


def test_an_unopenable_collector_file_is_a_local_fault_not_the_hosts(
        monkeypatch, tmp_path, caplog):
    monkeypatch.setattr(history_module, "__file__", str(tmp_path / "gone-collector.py"))
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=scan_host)
    with caplog.at_level(logging.WARNING):
        remote.scan_round()

    source = remote.sources()[0]
    assert source["state"] == "scanning"
    assert source["last_error"] == "scan-failed-local"
    assert any(r.levelno == logging.WARNING for r in caplog.records), \
        "a fault of this machine is a warning, not an info line"


def test_the_hosts_error_text_is_never_read_nor_logged(tmp_path, caplog):
    quoted = f"Traceback (most recent call last): File '{tmp_path}/secret.py'"
    with caplog.at_level(logging.DEBUG):
        data, outcome = scan_host(
            RemoteHost("buildbox", "bb"), threading.Event(),
            argv=lambda h: [sys.executable, "-c",
                            f"import sys; sys.stderr.write({quoted!r}); sys.exit(1)"])

    assert data is None and outcome == "scan-failed"
    assert caplog.records, "the premise: the scan logged"
    for record in caplog.records:
        assert quoted not in record.getMessage()
        assert str(tmp_path) not in record.getMessage()


# ---- Requirement: the report is checked before use ----------------------------

def _valid_report(**changes):
    report = json.loads(_report_bytes({300: {"sonnet": [1, 2, 3, 4, 5, 6]}},
                                      {"sonnet": ["claude-sonnet-5-5"]}))
    report.update(changes)
    return json.dumps(report).encode()


@pytest.mark.parametrize("data", [
    b"x" * (MAX_REPORT_BYTES + 1),                     # over 16 MB
    b"\xff\xfe{}",                                    # not UTF-8
    b"hello",                                         # not JSON
    b'{"v": 1, "buckets": {}, "models": {}, "unkeyed": NaN, '
    b'"unreadable_files": 0, "failed_lines": 0}',      # NaN
    b'{"v": 1, "buckets": {}, "models": {}, "unkeyed": Infinity, '
    b'"unreadable_files": 0, "failed_lines": 0}',      # Infinity
    b"[1, 2]",                                        # top level not a dict
])
def test_parse_report_rejects_the_wrapper(data):
    with pytest.raises(MalformedReport):
        parse_report(data)


@pytest.mark.parametrize("changes", [
    {"v": 2},                                         # an unknown version
    {"v": True},                                      # a boolean version
    {"v": "1"},                                       # a string version
    {"bucket_seconds": 600},                          # not 300-second buckets (N5)
    {"bucket_seconds": True},                         # a boolean bucket_seconds
    {"bucket_seconds": "300"},                        # a string bucket_seconds
    {"buckets": []},                                  # buckets not a dict
    {"buckets": {"abc": {}}},                         # a key that is not digits
    {"buckets": {"-300": {}}},                        # a negative key
    {"buckets": {"301": {}}},                         # not a multiple of 300
    {"buckets": {"0300": {}}},                        # not the canonical form (W4)
    {"buckets": {"00": {}}},                          # not the canonical form either
    {"buckets": {"9" * 13: {}}},                      # a key longer than 12 digits
    {"buckets": {"300": "x"}},                        # a bucket that is not a dict
    {"buckets": {"300": {"gpt": [0] * 6}}},           # an unknown family
    {"buckets": {"300": {"sonnet": [1, 2, 3]}}},      # too few figures
    {"buckets": {"300": {"sonnet": [1] * 7}}},        # too many figures
    {"buckets": {"300": {"sonnet": "123456"}}},       # a vector that is not a list
    {"buckets": {"300": {"sonnet": [True, 0, 0, 0, 0, 0]}}},   # a boolean figure
    {"buckets": {"300": {"sonnet": [1.0, 0, 0, 0, 0, 0]}}},    # a float figure
    {"buckets": {"300": {"sonnet": [1e400, 0, 0, 0, 0, 0]}}},  # an infinite float
    {"buckets": {"300": {"sonnet": ["1", 0, 0, 0, 0, 0]}}},    # a string figure
    {"buckets": {"300": {"sonnet": [-1, 0, 0, 0, 0, 0]}}},     # below zero
    {"buckets": {"300": {"sonnet": [10 ** 15 + 1, 0, 0, 0, 0, 0]}}},  # over 10^15
    {"buckets": {"300": {"sonnet": [int("1" + "0" * 30), 0, 0, 0, 0, 0]}}},  # 30 digits
    {"models": []},                                   # models not a dict
    {"models": {"gpt": []}},                          # an unknown family
    {"models": {"sonnet": "claude"}},                 # a value that is not a list
    {"models": {"sonnet": ["m"] * 65}},               # more than 64 names
    {"models": {"sonnet": [5]}},                      # a name that is not a string
    {"models": {"sonnet": ["x" * 129]}},              # a name longer than 128
    {"models": {"sonnet": ["a\tb"]}},                 # a name that is not printable
    {"models": {"sonnet": [""]}},                     # an empty name
    {"unkeyed": True},                                # a boolean count
    {"unkeyed": "1"},                                 # a count that is not an int
    {"unkeyed": -1},                                  # a negative count
    {"unkeyed": CELL_CEILING + 1},                    # a count above the cell ceiling (W5)
    {"failed_lines": int("9" * 30)},                  # a 30-digit count
    {"unreadable_files": None},                       # a missing count reads as None
    {"failed_lines": 1.0},                            # a float count
    {"last_error": "some error"},                     # a space in the error
    {"last_error": "x" * 65},                         # an error longer than 64
    {"last_error": 5},                                # an error that is not a string
])
def test_parse_report_rejects_every_malformed_case(changes):
    with pytest.raises(MalformedReport):
        parse_report(_valid_report(**changes))


def test_a_model_name_that_cannot_be_encoded_is_malformed():
    # The "\ud800" escape is ASCII in the JSON bytes and loads as a str; kept,
    # it makes every answer that includes it fail to serialise (Starlette
    # renders with ensure_ascii=False and encodes UTF-8). The name is built
    # with chr(): a lone surrogate in a literal breaks this file's compile.
    data = _report_bytes(models={"sonnet": [chr(0xD800)]})
    assert b"\\ud800" in data, "the premise: the escape is in the JSON bytes"
    with pytest.raises(MalformedReport):
        parse_report(data)


@pytest.mark.parametrize("name", [
    "claude-sonnet-5-5",       # ordinary
    "a model name with spaces",  # a space: printable, so the rule accepts it
    "a\tb",                    # a tab: not printable
    "",                        # empty
    "x" * 129,                 # over the parser's own 128-character cap
    "mödell-5-ü",              # non-ASCII, printable and encodable
])
def test_the_parsers_name_acceptance_is_historys_rule(name):
    """N-7 (replacing the old name test): whether `parse_report` accepts a
    model name is history's `_model_name_ok` — the producer's rule, imported,
    not a re-implementation that could drift — plus the parser's own
    128-character cap. A drifting copy fails a row: a parser that accepted a
    tab, or rejected a space or a printable non-ASCII name, breaks the
    equality."""
    try:
        parse_report(_report_bytes(models={"sonnet": [name]}))
        accepted = True
    except MalformedReport:
        accepted = False
    assert accepted == (history_module._model_name_ok(name)
                        and len(name) <= 128)


def test_a_duplicate_json_key_at_any_depth_is_malformed():
    # `json.loads` keeps the last of a repeated key and silently drops the
    # first — an under-count with no word. A repeated bucket key, a repeated
    # family key inside a bucket and a repeated top-level key are all
    # malformed. The JSON is written by hand: a Python dict literal collapses
    # a repeated key before json.dumps could ever see it. Every case is valid
    # in every OTHER respect (T-a), so only the repetition can reject it.
    head = '{"v": 1, "bucket_seconds": 300, '
    tail = ', "models": {}, "unkeyed": 0, "unreadable_files": 0, "failed_lines": 0}'
    family = json.dumps({"sonnet": [1, 2, 3, 4, 5, 6]})
    # Written in full, without `tail`: the tail would bring a SECOND
    # "unkeyed", and the repetition-removed form below must differ from this
    # one in exactly the repeated key.
    repeated_top = (head + '"buckets": {}, "models": {}, '
                          '"unkeyed": 5, "unkeyed": 7, '
                          '"unreadable_files": 0, "failed_lines": 0}')
    cases = [
        # A repeated bucket key.
        head + '"buckets": {"300": ' + family + ', "300": ' + family + '}' + tail,
        # A repeated family key inside a bucket.
        head + '"buckets": {"300": {"sonnet": [1, 2, 3, 4, 5, 6], '
               '"sonnet": [9, 9, 9, 9, 9, 9]}}' + tail,
        # A repeated top-level key.
        repeated_top,
    ]
    for text in cases:
        with pytest.raises(MalformedReport):
            parse_report(text.encode())
    # T-a: the same report with the repetition removed parses, so the case
    # above fails only because of the repeated key.
    fixed = (head + '"buckets": {}, "models": {}, "unkeyed": 5, '
             '"unreadable_files": 0, "failed_lines": 0}')
    assert parse_report(fixed.encode())["unkeyed"] == 5


def test_a_missing_count_is_malformed():
    report = json.loads(_valid_report())
    del report["failed_lines"]
    with pytest.raises(MalformedReport):
        parse_report(json.dumps(report).encode())


def test_a_missing_bucket_seconds_is_malformed():
    report = json.loads(_valid_report())
    del report["bucket_seconds"]
    with pytest.raises(MalformedReport):
        parse_report(json.dumps(report).encode())


def test_every_json_load_failure_is_a_malformed_report():
    # Deep nesting raises RecursionError in json.loads (a RuntimeError, not a
    # ValueError); an empty payload is valid to load but not a report. Every
    # failure a load can raise must arrive as MalformedReport, because
    # anything else ends the scanning thread for good.
    with pytest.raises(MalformedReport):
        parse_report(b"[" * 200000)
    with pytest.raises(MalformedReport):
        parse_report(b"")


def test_a_5000_digit_bucket_key_is_malformed():
    # Passes `[0-9]+` and is under the size cap; on Python 3.11+ a bare
    # `int(key)` raises ValueError ("Exceeds the limit") out of the parser.
    report = json.loads(_valid_report())
    report["buckets"]["9" * 5000] = {}
    with pytest.raises(MalformedReport):
        parse_report(json.dumps(report).encode())


def test_a_report_with_a_path_in_it_drops_the_unknown_key():
    data = _valid_report(path="/home/someone/projects",
                         directory="/home/someone", session_id="abc",
                         another={"nested": [1, 2]})

    parsed = parse_report(data)

    assert set(parsed) == {"buckets", "models", "unkeyed", "unreadable_files",
                           "failed_lines", "last_error"}
    text = json.dumps(parsed)
    assert "/home/someone" not in text and "session" not in text


def test_parse_report_keeps_a_well_formed_report():
    parsed = parse_report(_report_bytes(
        {300: {"sonnet": [1, 2, 3, 4, 5, 6]}, 900: {"glm": [7, 8, 9, 10, 11, 12]}},
        {"sonnet": ["claude-sonnet-5-5"]}, unkeyed=2, unreadable=3, failed=4))
    assert parsed == {
        "buckets": {300: {"sonnet": [1, 2, 3, 4, 5, 6]},
                    900: {"glm": [7, 8, 9, 10, 11, 12]}},
        "models": {"sonnet": ["claude-sonnet-5-5"]},
        "unkeyed": 2, "unreadable_files": 3, "failed_lines": 4,
        "last_error": None,
    }


# ---- Requirement: a host that was not read is never a quiet host --------------

GOOD = _report_bytes({300: {"sonnet": [3, 30, 0, 0, 0, 15]}},
                     {"sonnet": ["claude-sonnet-5-5"]}, unkeyed=1)


def test_a_host_that_cannot_be_reached_at_start():
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([(None, "unreachable")]))
    remote.scan_round()

    source = remote.sources()[0]
    assert source["state"] == "scanning"
    assert source["last_error"] == "unreachable"
    assert source["scanned_at"] is None
    parts = _host_parts(remote,"buildbox")
    assert parts["buckets"] == {} and parts["models"] == {}
    assert (parts["unkeyed"], parts["unreadable_files"], parts["failed_lines"]) == (0, 0, 0)


def test_a_host_that_drops_out_later():
    # An injected clock, moved between the rounds: with the real clock at
    # one-second resolution, a failed scan that restamped within the same
    # second would pass the time assertion too.
    clock = {"now": 1700000000.0}
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD, (None, "unreachable")]),
                                now=lambda: clock["now"])
    remote.scan_round()
    before = _host_parts(remote,"buildbox")
    assert before["state"] == "ready"
    first_scan = before["scanned_at"]
    assert first_scan is not None

    clock["now"] += 5000
    remote.scan_round()

    after = _host_parts(remote,"buildbox")
    assert after["state"] == "ready"
    assert after["last_error"] == "unreachable"
    assert after["buckets"] == before["buckets"]
    assert after["scanned_at"] == first_scan, "the failed scan does not restamp"


def test_a_host_that_comes_back():
    fresh = _report_bytes({600: {"glm": [1] * 6}}, {"glm": ["glm-5.3"]})
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD, (None, "unreachable"), fresh]))
    remote.scan_round()
    remote.scan_round()
    assert _host_parts(remote,"buildbox")["last_error"] == "unreachable"

    remote.scan_round()

    parts = _host_parts(remote,"buildbox")
    assert parts["last_error"] is None
    assert parts["state"] == "ready"
    assert parts["buckets"] == {600: {"glm": [1] * 6}}
    assert parts["models"] == {"glm": ["glm-5.3"]}


def test_a_host_without_python3():
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([(None, "scan-failed")]))
    remote.scan_round()
    assert remote.sources()[0]["last_error"] == "scan-failed"
    assert _host_parts(remote,"buildbox")["state"] == "scanning"


def test_a_host_whose_user_has_no_transcripts():
    empty = _report_bytes(last_error="transcript-directory-not-found")
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([empty]))
    remote.scan_round()

    source = remote.sources()[0]
    assert source["state"] == "scanning"
    assert source["last_error"] == "transcript-directory-not-found"
    assert _host_parts(remote,"buildbox")["buckets"] == {}


def test_counts_that_left_the_host():
    first = _report_bytes({300: {"sonnet": [1] * 6}, 600: {"glm": [1] * 6}})
    second = _report_bytes({600: {"glm": [2] * 6}})
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([first, second]))
    remote.scan_round()
    assert set(_host_parts(remote,"buildbox")["buckets"]) == {300, 600}

    remote.scan_round()

    assert set(_host_parts(remote,"buildbox")["buckets"]) == {600}
    assert _host_parts(remote,"buildbox")["buckets"][600]["glm"] == [2] * 6


def test_a_malformed_report_keeps_the_hosts_counts():
    # The bad report is GOOD with exactly ONE impossible figure: it is valid
    # in every other respect (version, bucket_seconds, models, counts), so
    # the scenario measures the figure check and nothing else.
    good = json.loads(GOOD)
    bad = json.loads(GOOD)
    start = next(iter(bad["buckets"]))
    bad["buckets"][start]["sonnet"][0] = 10 ** 30  # the one deviation
    for key in ("v", "bucket_seconds", "models", "unkeyed", "unreadable_files",
                "failed_lines", "last_error"):
        assert bad[key] == good[key], "the premise: only the figure differs"

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD, json.dumps(bad).encode()]))
    remote.scan_round()
    before = _host_parts(remote,"buildbox")

    remote.scan_round()  # must not raise

    after = _host_parts(remote,"buildbox")
    assert after["last_error"] == "report-malformed"
    assert after["state"] == "ready"
    assert after["buckets"] == before["buckets"]
    assert after["unkeyed"] == before["unkeyed"]


def test_a_scanning_host_holds_no_counts_even_after_a_rejected_report_with_figures():
    """The invariant itself, not a side effect: a host still `scanning` has
    empty buckets and models and zero counts, even when the report that would
    have counted was rejected while carrying figures."""
    good_figures = json.loads(GOOD)
    bad = json.loads(GOOD)
    bad["buckets"][next(iter(bad["buckets"]))]["sonnet"][0] = 10 ** 30
    assert bad["models"] == good_figures["models"], "the premise: figures were there"

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([json.dumps(bad).encode()]))
    remote.scan_round()

    parts = _host_parts(remote,"buildbox")
    assert parts["state"] == "scanning"
    assert parts["last_error"] == "report-malformed"
    assert parts["buckets"] == {}
    assert parts["models"] == {}
    assert (parts["unkeyed"], parts["unreadable_files"],
            parts["failed_lines"]) == (0, 0, 0)


def test_a_report_that_breaks_the_parser_is_report_malformed_not_a_crash():
    # Deep nesting and a 5000-digit key raise OUT of json.loads/int; through
    # scan_round they must land as the word, with the earlier counts kept.
    hostile = [b"[" * 200000]
    report = json.loads(GOOD)
    report["buckets"]["9" * 5000] = {}
    hostile.append(json.dumps(report).encode())

    for bad in hostile:
        remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                    scan=_scan_returning([GOOD, bad]))
        remote.scan_round()
        remote.scan_round()  # must not raise, whatever the parser raised
        parts = _host_parts(remote,"buildbox")
        assert parts["last_error"] == "report-malformed"
        assert parts["state"] == "ready"
        assert parts["buckets"], "the earlier counts are kept"


def test_exit_zero_with_empty_stdout_is_report_malformed_through_the_round():
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([b""]))
    remote.scan_round()
    assert remote.sources()[0]["last_error"] == "report-malformed"


def test_a_round_that_raises_does_not_end_the_thread():
    rounds = []

    def raising_round():
        rounds.append(1)
        if len(rounds) == 1:
            raise RuntimeError("boom")

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD]), interval=0.05)
    remote.scan_round = raising_round
    thread = threading.Thread(target=remote._run, daemon=True)
    thread.start()
    try:
        deadline = time.time() + 5
        while len(rounds) < 2 and time.time() < deadline:
            time.sleep(0.01)
        assert len(rounds) >= 2, "the thread ran another round after the raise"
    finally:
        remote.stop()
        thread.join(timeout=5)
    assert not thread.is_alive()


def test_the_thread_survives_a_raising_host_list_and_a_deeply_nested_report():
    state = {"broken": True}

    def hosts():
        if state["broken"]:
            state["broken"] = False
            raise RuntimeError("no list")
        return [RemoteHost("buildbox", "bb")]

    calls = []

    def scan(host, stop):
        calls.append(1)
        return (b"[" * 200000, None) if len(calls) == 1 else (GOOD, None)

    remote = RemoteUsageHistory(hosts=hosts, scan=scan, interval=0.05)
    remote.start()
    thread = remote._thread
    try:
        deadline = time.time() + 5
        while (_host_parts(remote,"buildbox") or {}).get("state") != "ready" \
                and time.time() < deadline:
            time.sleep(0.01)
        parts = _host_parts(remote,"buildbox")
        assert parts is not None and parts["state"] == "ready", \
            "the thread survived the raising list AND the hostile report"
    finally:
        remote.stop()
    assert thread is not None and not thread.is_alive()


def test_a_scan_that_raises_sets_scan_failed_and_the_round_survives():
    def exploding(host, stop):
        raise RuntimeError("boom")

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=exploding)
    remote.scan_round()  # must not raise

    assert _host_parts(remote,"buildbox")["last_error"] == "scan-failed"


def test_a_failing_host_list_does_not_end_the_round():
    def broken():
        raise RuntimeError("no list")

    remote = RemoteUsageHistory(hosts=broken, scan=_scan_returning([]))
    remote.scan_round()  # must not raise
    assert remote.sources() == []


def test_start_and_stop_end_the_thread():
    started = threading.Event()
    outer = {}

    def scan(host, stop):
        started.set()
        return (GOOD, None) if not stop.is_set() else (None, "stopped")

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=scan, interval=3600)
    outer["remote"] = remote
    remote.start()
    assert started.wait(timeout=5)
    thread = remote._thread

    remote.stop()

    assert thread is not None and not thread.is_alive()
    assert _host_parts(remote,"buildbox")["state"] == "ready"


def test_the_interval_and_timeout_constants():
    """S-3: "every 300 seconds" and "120 seconds at most" are pinned by an
    assertion, not only stated in the docstrings — and a collector or a scan
    built with defaults actually uses them."""
    assert REMOTE_INTERVAL_SECONDS == 300
    assert SCAN_TIMEOUT_S == 120.0
    assert isinstance(SCAN_TIMEOUT_S, float)
    defaults = RemoteUsageHistory(hosts=lambda: [], scan=_scan_returning([]))
    assert defaults._interval == REMOTE_INTERVAL_SECONDS
    assert inspect.signature(scan_host).parameters["timeout"].default \
        == SCAN_TIMEOUT_S


def test_the_loop_waits_the_interval_between_rounds():
    """S-3: the loop waits the interval between rounds — it does not spin —
    and `stop()` ends it. The upper bound is measured against the ELAPSED
    time on the monotonic clock (N-D), not a fixed round count: a stalled
    test thread must not make a correct loop fail the bound."""
    rounds = []
    interval = 0.05

    def counting_hosts():
        rounds.append(1)
        return []

    remote = RemoteUsageHistory(hosts=counting_hosts, scan=_scan_returning([]),
                                interval=interval)
    remote.start()
    thread = remote._thread
    try:
        started = time.monotonic()
        deadline = time.monotonic() + 5
        while len(rounds) < 2 and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(rounds) >= 2, "the loop ran at least two rounds"
        time.sleep(0.2)
        elapsed = time.monotonic() - started
        # However long the run took, the rounds fit the interval into it,
        # with a small constant for the polling slack and one round already
        # in flight — a loop that waited only half the interval would break
        # this bound (N-8), and a stalled thread only loosens it.
        assert len(rounds) <= elapsed / interval + 2, \
            "the loop waits the interval between rounds"
    finally:
        remote.stop()
    assert thread is not None and not thread.is_alive(), "stop() ends the loop"


# ---- Requirement: the endpoint answers for a chosen source --------------------

FIXED = (int(time.time()) // 300) * 300 + 150
BUCKET = (FIXED // 300) * 300


def _local_collector(tmp_path):
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    record = {
        "type": "assistant",
        "timestamp": datetime.fromtimestamp(FIXED - 60, timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "requestId": "r1",
        "message": {"model": "claude-sonnet-5-5", "id": "msg_1", "usage": {
            "input_tokens": 10, "cache_read_input_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_creation": {"ephemeral_5m_input_tokens": 0,
                               "ephemeral_1h_input_tokens": 0},
            "output_tokens": 5}},
    }
    (projects / "s.jsonl").write_text(json.dumps(record) + "\n")
    collector = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    collector.scan_once()
    return collector


def _answer(**kwargs):
    return answer_for(**kwargs)


def test_the_local_answer_is_the_collectors_own(tmp_path):
    local = _local_collector(tmp_path)
    answer = _answer(source="local", range_name="1h", local=local, remote=None)
    snapshot = local.snapshot("1h")
    for key, value in snapshot.items():
        assert answer[key] == value
    assert answer["source"] == "local"


def test_one_host_answer_carries_only_that_hosts_counts(tmp_path):
    local = _local_collector(tmp_path)
    report = _report_bytes({BUCKET: {"sonnet": [3, 30, 0, 0, 0, 15]}},
                           {"sonnet": ["claude-sonnet-5-5"]}, unkeyed=2)
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([report]))
    remote.scan_round()

    answer = _answer(source="buildbox", range_name="1h", local=local, remote=remote)

    assert answer["totals"]["sonnet"]["requests"] == 3
    assert answer["totals"]["sonnet"]["input"] == 30
    assert answer["unkeyed"] == 2
    assert answer["state"] == "ready"
    assert answer["source"] == "buildbox"


def test_all_sums_the_local_counts_and_the_hosts(tmp_path):
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    lines = []
    for i in range(5):
        record = {
            "type": "assistant",
            "timestamp": datetime.fromtimestamp(FIXED - 60, timezone.utc)
                .isoformat().replace("+00:00", "Z"),
            "requestId": f"r{i}",
            "message": {"model": "claude-sonnet-5-5", "id": f"msg_{i}", "usage": {
                "input_tokens": 10, "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                   "ephemeral_1h_input_tokens": 0},
                "output_tokens": 5}},
        }
        lines.append(json.dumps(record))
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    local = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    local.scan_once()
    # The host holds 3 requests of the same family, same figures per request.
    report = _report_bytes({BUCKET: {"sonnet": [3, 30, 0, 0, 0, 15]}},
                           {"sonnet": ["claude-sonnet-5-5"]}, unkeyed=1, failed=1)
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([report]))
    remote.scan_round()

    local_answer = _answer(source="local", range_name="1h", local=local, remote=remote)
    answer = _answer(source="all", range_name="1h", local=local, remote=remote)

    filled = [b for b in answer["buckets"] if b["by"]]
    assert len(filled) == 1
    figures = filled[0]["by"]["sonnet"]
    assert figures["requests"] == 8
    local_weighted = local_answer["totals"]["sonnet"]["weighted"]
    host_weighted = 30 * 1 + 15 * 5
    assert figures["weighted"] == local_weighted + host_weighted
    assert answer["totals"]["sonnet"]["requests"] == 8
    assert answer["unkeyed"] == 1 and answer["failed_lines"] == 1
    assert answer["state"] == "ready"


def test_all_with_a_host_that_was_never_read(tmp_path):
    local = _local_collector(tmp_path)
    # buildbox's scan succeeded but holds nothing; laptop's first scan failed
    # EXPLICITLY as unreachable — the real path, not an outcome the injected
    # scan produced by accident — so it is still `scanning` and adds nothing.
    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")],
        scan=_scan_returning([_report_bytes({}), (None, "unreachable")]))
    remote.scan_round()

    answer = _answer(source="all", range_name="1h", local=local, remote=remote)

    assert answer["totals"]["sonnet"]["requests"] == 1, "the local counts only"
    assert set(answer["totals"]) == {"sonnet"}
    named = {s["name"]: s for s in answer["sources"]}
    assert named["laptop"]["state"] == "scanning"
    assert named["laptop"]["last_error"] == "unreachable"


def test_all_sums_local_and_the_ready_host_while_the_other_was_never_read(tmp_path):
    """S-4 at answer level: one `ready` host and one `scanning` host — the
    buckets hold the local counts plus the READY host's only, and `sources`
    names the other with state `scanning`."""
    local = _local_collector(tmp_path)
    report = _report_bytes({BUCKET: {"sonnet": [3, 30, 0, 0, 0, 15]}},
                           {"sonnet": ["claude-sonnet-5-5"]})
    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")],
        scan=_scan_returning([report, (None, "unreachable")]))
    remote.scan_round()

    answer = _answer(source="all", range_name="1h", local=local, remote=remote)

    assert answer["totals"]["sonnet"]["requests"] == 1 + 3, \
        "the local counts and the ready host's, and nothing of the scanning one"
    named = {s["name"]: s for s in answer["sources"]}
    assert named["buildbox"]["state"] == "ready"
    assert named["laptop"]["state"] == "scanning"


def test_all_with_a_ready_host_that_later_failed(tmp_path):
    local = _local_collector(tmp_path)
    in_range = _report_bytes({BUCKET: {"sonnet": [3, 30, 0, 0, 0, 15]}},
                             {"sonnet": ["claude-sonnet-5-5"]}, unkeyed=1)
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([in_range, (None, "unreachable")]))
    remote.scan_round()
    remote.scan_round()

    answer = _answer(source="all", range_name="1h", local=local, remote=remote)

    # The host's LAST GOOD counts are still summed; the condition travels in
    # `sources`, where the screen can mark the host as old.
    assert answer["totals"]["sonnet"]["requests"] == 1 + 3
    named = {s["name"]: s for s in answer["sources"]}
    assert named["buildbox"]["state"] == "ready"
    assert named["buildbox"]["last_error"] == "unreachable"


def test_all_clamps_the_union_of_model_names(tmp_path):
    """W-B: the `all` answer sums several sources' name lists, and the union
    is clamped by the same rule every other answer uses — 40 local names
    plus 40 distinct host names in one family give 64 names in the answer,
    and the family's request count is the sum of all 80."""
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    lines = []
    for i in range(40):
        record = {
            "type": "assistant",
            "timestamp": datetime.fromtimestamp(FIXED - 60, timezone.utc)
                .isoformat().replace("+00:00", "Z"),
            "requestId": f"r{i}",
            "message": {"model": f"unk-{i:02d}", "id": f"msg_{i}", "usage": {
                "input_tokens": 10, "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                   "ephemeral_1h_input_tokens": 0},
                "output_tokens": 5}},
        }
        lines.append(json.dumps(record))
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    local = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    local.scan_once()
    host_names = [f"host-{i:02d}" for i in range(40)]
    report = _report_bytes({BUCKET: {"other": [40, 400, 0, 0, 0, 200]}},
                           {"other": host_names})
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([report]))
    remote.scan_round()

    answer = _answer(source="all", range_name="1h", local=local, remote=remote)

    names = answer["models"]["other"]
    assert len(names) == 64, "the union is clamped to the spec's 64"
    assert len(set(names)) == 64, "without repeats"
    assert all(len(name) <= 128 for name in names)
    assert answer["totals"]["other"]["requests"] == 80, \
        "the counts are the sum of all 80, clamped names or not"


def test_mutating_a_sources_snapshot_changes_nothing():
    """N-H: `sources_snapshot` is a copy — mutating the sources list, a
    source entry, or a host's parts leaves the collector's next answer
    unchanged."""
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD]))
    remote.scan_round()

    pristine_sources, pristine_word, _, pristine_parts = \
        remote.sources_snapshot(None)
    assert pristine_parts, "the premise: a ready host's parts came out"

    sources, _, _, parts_list = remote.sources_snapshot(None)
    sources[0]["state"] = "tampered"
    sources[0]["last_error"] = "tampered"
    sources.clear()
    sources.append({"name": "tampered", "kind": "host", "state": "gone",
                    "scanned_at": None, "last_error": "x"})
    start = next(iter(parts_list[0]["buckets"]))
    parts_list[0]["buckets"][start]["sonnet"][0] += 99
    parts_list[0]["models"]["sonnet"].append("tampered-model")
    parts_list[0]["state"] = "not-running"
    parts_list[0]["unkeyed"] += 5

    again_sources, again_word, _, again_parts = remote.sources_snapshot(None)
    assert again_sources == pristine_sources
    assert again_word == pristine_word
    assert again_parts == pristine_parts
    assert again_parts[0]["state"] == "ready"
    assert again_parts[0]["unkeyed"] == 1, "GOOD's own count, not the mutation"


def test_a_host_that_vanished_between_the_checks_is_an_unknown_source(tmp_path):
    class Vanishing:
        def sources_snapshot(self, name=None, *, parts=True):
            # The host left between the sources list and the parts read: the
            # list is empty and the parts are None, out of the one call.
            return [], None, None, []

    with pytest.raises(UnknownSource):
        _answer(source="buildbox", range_name="24h",
                local=_local_collector(tmp_path), remote=Vanishing())


def test_all_reads_the_local_parts_once(tmp_path):
    local = _local_collector(tmp_path)
    calls = []
    real_parts = local.parts

    def counting_parts():
        calls.append(1)
        return real_parts()

    local.parts = counting_parts
    remote = RemoteUsageHistory(hosts=lambda: [], scan=_scan_returning([]))

    answer = _answer(source="all", range_name="1h", local=local, remote=remote)

    assert answer["source"] == "all"
    assert len(calls) == 1, "one snapshot feeds the sources list and the sum"


def test_one_answer_reads_the_remote_state_once_under_one_lock(tmp_path):
    """A host answer and the `all` answer each take the remote's sources,
    parts and host-list word out of ONE `sources_snapshot` call, so one
    answer cannot describe two moments (parts from one pass, sources from
    the next)."""
    local = _local_collector(tmp_path)
    report = _report_bytes({BUCKET: {"sonnet": [1] * 6}})
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([report]))
    remote.scan_round()
    calls = []
    real = remote.sources_snapshot

    def counting(name=None, *, parts=True):
        calls.append(name)
        return real(name, parts=parts)

    remote.sources_snapshot = counting

    answer = _answer(source="buildbox", range_name="1h", local=local, remote=remote)
    assert answer["source"] == "buildbox"
    assert len(answer["sources"]) == 2
    assert calls == ["buildbox"], "one acquisition for the parts AND the sources"

    calls.clear()
    answer = _answer(source="all", range_name="1h", local=local, remote=remote)
    assert answer["source"] == "all"
    assert answer["totals"]["sonnet"]["requests"] == 2
    assert calls == [None], "one acquisition for the all-sum AND the sources"


def test_sources_and_the_word_come_out_of_one_snapshot_on_every_answer(tmp_path):
    """N-1: `sources` and `sources_error` leave the collector in ONE lock
    acquisition on every answer path — local, host and all. Structurally: the
    one snapshot method is called once per answer; the word has no reader of
    its own left to reach (N-C removed `config_error`, whose only role was a
    second acquisition)."""
    local = _local_collector(tmp_path)
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([GOOD]))
    remote.scan_round()

    def broken():
        raise ConfigUnreadable("usage_history.hosts is not valid JSON")

    remote._hosts = broken
    remote.scan_round()  # the word is set, the host and its counts kept

    snap_calls = []
    real_snapshot = remote.sources_snapshot

    def counting_snapshot(name=None, *, parts=True):
        snap_calls.append(1)
        return real_snapshot(name, parts=parts)

    remote.sources_snapshot = counting_snapshot

    for source in ("local", "buildbox", "all"):
        snap_calls.clear()
        answer = _answer(source=source, range_name="1h", local=local, remote=remote)
        assert answer["sources_error"] == "config-unreadable", \
            f"{source}: the word travelled through the snapshot"
        assert len(snap_calls) == 1, \
            f"{source}: sources and the word in one snapshot call"


def test_no_host_configured_calls_no_scan_and_lists_the_local_source_only(tmp_path):
    def forbidden(host, stop):
        raise AssertionError("a scan was started with no host configured")

    remote = RemoteUsageHistory(hosts=lambda: [], scan=forbidden)
    remote.scan_round()

    answer = _answer(source="local", range_name="1h",
                     local=_local_collector(tmp_path), remote=remote)
    assert [s["name"] for s in answer["sources"]] == ["local"]


def test_a_broken_host_list_at_first_start_is_visible_in_every_answer():
    """F-2: with NO host known yet, a broken `usage_history.hosts` is
    invisible in `sources` — that looks exactly like "no host configured".
    The collector-level word travels as `sources_error` in every answer,
    including the local one, and clears when a round reads the list again."""
    state = {"raw": "not json"}
    remote = RemoteUsageHistory(
        hosts=lambda: configured_hosts(get=_config_get(state["raw"])),
        scan=_scan_returning([]))
    remote.scan_round()

    for source in ("local", "all"):
        answer = _answer(source=source, range_name="1h", local=None,
                         remote=remote)
        assert [s["name"] for s in answer["sources"]] == ["local"], \
            "no host is known — exactly the ambiguity the word resolves"
        assert answer["sources_error"] == "config-unreadable"

    state["raw"] = '[{"name": "buildbox", "ssh": "bb"}]'
    remote.scan_round()
    fixed = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert fixed["sources_error"] is None, "a round that read the list clears it"
    assert [s["name"] for s in fixed["sources"]] == ["local", "buildbox"]


def test_a_skipped_entry_sets_entries_skipped_and_keeps_the_valid_host():
    """The word's second value: a round that READ the list and skipped at
    least one entry of it answers `entries-skipped`, while the valid entry is
    still a source; fixing the list clears the word, and a list that breaks
    after that is `config-unreadable` again."""
    state = {"raw": '[{"name": "buildbox", "ssh": "bb"}, '
                    '{"name": "all", "ssh": "x"}]'}
    remote = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(get=_config_get(state["raw"])),
        scan=_scan_returning([GOOD, GOOD]))
    remote.scan_round()

    answer = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert answer["sources_error"] == "entries-skipped"
    assert [s["name"] for s in answer["sources"]] == ["local", "buildbox"], \
        "the valid entry is still a source"

    state["raw"] = '[{"name": "buildbox", "ssh": "bb"}]'
    remote.scan_round()
    fixed = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert fixed["sources_error"] is None, "a round that skipped nothing clears it"

    state["raw"] = "not json"
    remote.scan_round()
    broken = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert broken["sources_error"] == "config-unreadable"


def test_a_reference_entry_naming_no_heavy_host_counts_as_skipped():
    """The skip the spec names explicitly: an entry naming no heavy-run host
    is a skipped entry of the list, so the word is `entries-skipped`."""
    remote = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(get=_two_key_get(
            '["nowhere", {"name": "buildbox", "ssh": "bb"}]',
            '[{"name": "buildbox", "ssh": "bb"}]')),
        scan=_scan_returning([GOOD]))
    remote.scan_round()

    answer = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert answer["sources_error"] == "entries-skipped"
    assert [s["name"] for s in answer["sources"]] == ["local", "buildbox"]


def test_a_host_answer_carries_the_word_while_the_list_is_broken(tmp_path):
    """N-11, the scenario "The word on a host's answer": after a successful
    scan the list breaks, and the HOST's own answer carries
    `sources_error: config-unreadable`."""
    local = _local_collector(tmp_path)
    state = {"raw": '[{"name": "buildbox", "ssh": "bb"}]'}
    remote = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(get=_config_get(state["raw"])),
        scan=_scan_returning([GOOD]))
    remote.scan_round()
    state["raw"] = "not json"
    remote.scan_round()

    answer = _answer(source="buildbox", range_name="1h", local=local, remote=remote)

    assert answer["sources_error"] == "config-unreadable"
    assert answer["state"] == "ready", "the host keeps its counts"


def test_a_damaged_machine_config_file_is_config_unreadable_and_recovers():
    """W-C, the spec scenario "The machine's config file is damaged": a
    config file that exists and cannot be read as a whole must not look
    like "no hosts configured" — through the `config_state` seam (its
    default is `local_config.machine_file_state`, wired only on the real
    config reader's path) an unreadable file is treated exactly like an
    unreadable host list, and the next round that reads a good file clears
    the word."""
    state = {"file": "ok"}
    scan = _scan_returning([GOOD, GOOD])
    remote = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(
            get=_config_get('[{"name": "buildbox", "ssh": "bb"}]')),
        scan=scan, config_state=lambda: state["file"])
    remote.scan_round()
    before = _host_parts(remote, "buildbox")
    assert before["state"] == "ready"

    state["file"] = "unreadable"
    remote.scan_round()

    after = _host_parts(remote, "buildbox")
    assert after["state"] == "ready", "the host is still a source"
    assert after["last_error"] == "config-unreadable"
    assert after["buckets"] == before["buckets"], "the counts are kept"
    assert scan.calls == ["buildbox"], "no host was scanned while unreadable"
    answer = _answer(source="local", range_name="1h", local=None, remote=remote)
    assert answer["sources_error"] == "config-unreadable"
    assert [s["name"] for s in answer["sources"]] == ["local", "buildbox"]

    state["file"] = "ok"
    remote.scan_round()
    fixed = _host_parts(remote, "buildbox")
    assert fixed["last_error"] is None, "a round that read a good file clears it"
    assert scan.calls == ["buildbox", "buildbox"]


@pytest.mark.parametrize("state", ["absent", "ok"])
def test_an_absent_or_ok_machine_config_file_changes_nothing(state):
    """W-C: only "unreadable" acts — an absent file (no hosts configured is
    a readable answer) and an ok one change nothing."""
    scan = _scan_returning([GOOD])
    remote = RemoteUsageHistory(
        hosts=lambda: hosts_with_skips(
            get=_config_get('[{"name": "buildbox", "ssh": "bb"}]')),
        scan=scan, config_state=lambda: state)
    remote.scan_round()

    assert scan.calls == ["buildbox"]
    assert _host_parts(remote, "buildbox")["last_error"] is None
    assert remote.sources_snapshot(parts=False)[1] is None


def test_the_default_collector_asks_the_machine_config_files_state():
    """The wiring the two tests above inject around: a collector built the
    way the server builds it reads the real config file's state. Without
    this a damaged file is "no hosts configured" again and nothing fails."""
    remote = RemoteUsageHistory()
    assert remote._config_state is remote_module.local_config.machine_file_state
    injected = RemoteUsageHistory(hosts=lambda: [])
    assert injected._config_state is None, "an injected reader's file is not ours to judge"


def test_a_damaged_config_file_on_the_real_reader_path(tmp_path, monkeypatch):
    """The same scenario with nothing injected but the scan: the real
    `local_config` reads a real file under `SET_CONFIG_DIR`. A good file
    lists a host; the file is then damaged; the host stays a source with
    its counts and the word; the repaired file clears it."""
    monkeypatch.setenv("SET_CONFIG_DIR", str(tmp_path))
    for key in ("usage_history.hosts", "heavy_runs.hosts"):
        monkeypatch.delenv(remote_module.local_config.env_key(key), raising=False)
    config = tmp_path / "config.json"
    good = json.dumps({"usage_history.hosts": [{"name": "buildbox", "ssh": "bb"}]})
    config.write_text(good)
    scan = _scan_returning([GOOD, GOOD])
    remote = RemoteUsageHistory(scan=scan)
    remote.scan_round()
    before = _host_parts(remote, "buildbox")
    assert before["state"] == "ready"

    config.write_text(good[:-3])                      # cut short: not JSON any more
    remote.scan_round()
    after = _host_parts(remote, "buildbox")
    assert after["state"] == "ready" and after["buckets"] == before["buckets"]
    assert after["last_error"] == "config-unreadable"
    assert remote.sources_snapshot(parts=False)[1] == "config-unreadable"
    assert scan.calls == ["buildbox"], "nothing is scanned off a file that cannot be read"

    config.write_text(good)
    remote.scan_round()
    assert _host_parts(remote, "buildbox")["last_error"] is None
    assert remote.sources_snapshot(parts=False)[1] is None

    config.unlink()                                   # an absent file is "no hosts", no error
    remote.scan_round()
    sources, word = remote.sources_snapshot(parts=False)[:2]
    assert [s["name"] for s in sources] == [] and word is None


def test_sources_error_is_none_without_a_remote_and_with_a_readable_list(tmp_path):
    local = _local_collector(tmp_path)
    none = _answer(source="local", range_name="1h", local=local, remote=None)
    assert none["sources_error"] is None

    remote = RemoteUsageHistory(hosts=lambda: [], scan=_scan_returning([]))
    remote.scan_round()  # a round that read an (empty) list
    assert _answer(source="local", range_name="1h", local=local,
                   remote=remote)["sources_error"] is None


def test_scan_argv_uses_the_heavy_run_options_and_the_alias_after_the_separator():
    host = RemoteHost("buildbox", "bb")
    assert scan_argv(host) == ["ssh", *heavy_runs.SSH_OPTS, "--", "bb", "python3 -"]


def test_two_hosts_are_scanned_one_after_the_other_in_list_order():
    scan = _scan_returning([GOOD, GOOD])
    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("laptop", "lap"), RemoteHost("buildbox", "bb")],
        scan=scan)
    remote.scan_round()
    assert scan.calls == ["laptop", "buildbox"]


def test_a_stop_during_the_first_hosts_scan_means_the_second_is_never_scanned():
    calls = []

    def scan(host, stop):
        calls.append(host.name)
        if host.name == "buildbox":
            stop.set()  # the server stops while this host's scan is running
            return (None, "stopped")
        return (GOOD, None)

    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")],
        scan=scan)
    remote.scan_round()

    assert calls == ["buildbox"], "no further host is scanned after the stop"


def test_an_unknown_source_raises():
    with pytest.raises(UnknownSource):
        _answer(source="nowhere", range_name="24h", local=None, remote=None)


def test_a_stop_between_hosts_ends_the_round_before_the_next_host():
    """The between-hosts stop check on its own: the first host's scan sets the
    stop and returns a GOOD report — an outcome that does not end the round —
    and the second host is still never scanned."""
    calls = []

    def scan(host, stop):
        calls.append(host.name)
        if host.name == "buildbox":
            stop.set()
            return (GOOD, None)
        raise AssertionError("a host was scanned after the stop")

    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")],
        scan=scan)
    remote.scan_round()

    assert calls == ["buildbox"]
    parts = _host_parts(remote,"buildbox")
    assert parts["state"] == "ready", "the good report was still applied"
    assert _host_parts(remote,"laptop")["state"] == "scanning"


def test_sources_follow_the_configured_list_order_after_a_reorder():
    listing = {"hosts": [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")]}
    buildbox_report = _report_bytes({300: {"sonnet": [1] * 6}}, {"sonnet": ["m-s"]})
    laptop_report = _report_bytes({600: {"glm": [2] * 6}}, {"glm": ["m-g"]})
    scan = _scan_returning([buildbox_report, laptop_report,   # round 1
                            laptop_report, buildbox_report])  # round 2, reversed
    remote = RemoteUsageHistory(hosts=lambda: listing["hosts"], scan=scan)
    remote.scan_round()
    assert [s["name"] for s in remote.sources()] == ["buildbox", "laptop"]

    listing["hosts"].reverse()
    remote.scan_round()

    assert [s["name"] for s in remote.sources()] == ["laptop", "buildbox"], \
        "the configured list order of the latest round"
    ready = _all_parts(remote)
    assert [list(parts["models"]) for parts in ready] == [["glm"], ["sonnet"]], \
        "the all-sum reads the hosts in the same order"


def test_a_host_before_its_first_scan_ended(tmp_path):
    """The real registration path, not private state: `scan_round` runs in a
    thread with a scan that blocks, exactly as a slow first scan does, and
    the endpoint is read while it blocks."""
    entered = threading.Event()
    release = threading.Event()

    def hanging(host, stop):
        entered.set()
        release.wait(30)
        return (None, "stopped")

    local = _local_collector(tmp_path)
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=hanging)
    round_thread = threading.Thread(target=remote.scan_round, daemon=True)
    round_thread.start()
    try:
        assert entered.wait(timeout=5), "the first scan is running"
        source = remote.sources()[0]
        assert source["state"] == "scanning"
        assert source["last_error"] is None
        answer = _answer(source="buildbox", range_name="24h", local=local,
                         remote=remote)

        assert answer["state"] == "scanning"
        assert answer["last_error"] is None
        assert len(answer["buckets"]) == 48
        assert all(b["by"] == {} for b in answer["buckets"])
    finally:
        release.set()
        round_thread.join(timeout=5)


def test_no_alias_in_any_answer(tmp_path):
    local = _local_collector(tmp_path)
    report = _report_bytes({BUCKET: {"sonnet": [1] * 6}})
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "top-secret-alias")],
                                scan=_scan_returning([report]))
    remote.scan_round()

    for source in ("local", "buildbox", "all"):
        answer = _answer(source=source, range_name="1h", local=local, remote=remote)
        assert "top-secret-alias" not in json.dumps(answer)


def test_no_local_collector_with_all_answers_not_running():
    report = _report_bytes({BUCKET: {"sonnet": [1] * 6}})
    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=_scan_returning([report]))
    remote.scan_round()

    answer = _answer(source="all", range_name="24h", local=None, remote=remote)

    assert answer["state"] == "not-running"
    assert answer["last_error"] == "collector-not-running"
    assert answer["totals"]["sonnet"]["requests"] == 1, "the host still counts"
    assert answer["sources"][0]["name"] == "local"
    assert answer["sources"][0]["state"] == "not-running"


def test_every_answer_names_its_source_and_the_sources_local_first(tmp_path):
    local = _local_collector(tmp_path)
    report = _report_bytes({BUCKET: {"sonnet": [1] * 6}})
    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")],
        scan=_scan_returning([report]))
    remote.scan_round()

    for source in ("local", "buildbox", "laptop", "all"):
        answer = _answer(source=source, range_name="1h", local=local, remote=remote)
        assert answer["source"] == source
        assert [s["name"] for s in answer["sources"]] == ["local", "buildbox", "laptop"]
        assert answer["sources"][0]["kind"] == "local"
        assert all(s["kind"] == "host" for s in answer["sources"][1:])
        for entry in answer["sources"]:
            assert set(entry) == {"name", "kind", "state", "scanned_at", "last_error"}


def test_b342_host_whose_registration_raises_is_evicted_from_all_maps(monkeypatch):
    """B-342: if a previously scanned host raises during registration in a later round,
    its state, buckets, counts, models, and alias digest must all be removed."""
    from set_orch.usage import remote as remote_mod

    report = _report_bytes({BUCKET: {"sonnet": [1] * 6}})
    remote = RemoteUsageHistory(
        hosts=lambda: [RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")],
        scan=_scan_returning([report, report, report]),
    )
    remote.scan_round()
    assert "buildbox" in remote._state and "buildbox" in remote._buckets and "buildbox" in remote._ssh

    real_digest = remote_mod._alias_digest

    def flaky_digest(alias: str) -> str:
        if alias == "bb":
            raise RuntimeError("boom")
        return real_digest(alias)

    monkeypatch.setattr(remote_mod, "_alias_digest", flaky_digest)
    remote.scan_round()

    assert "buildbox" not in remote._order
    assert "buildbox" not in remote._state
    assert "buildbox" not in remote._scanned_at
    assert "buildbox" not in remote._last_error
    assert "buildbox" not in remote._buckets
    assert "buildbox" not in remote._models
    assert "buildbox" not in remote._counts
    assert "buildbox" not in remote._ssh
    assert "laptop" in remote._order

    # A subsequent healthy round re-adds buildbox fresh without stale old counts
    monkeypatch.setattr(remote_mod, "_alias_digest", real_digest)
    remote._scan = _scan_returning([None, report])  # buildbox unreachable -> must stay scanning with no old counts
    remote.scan_round()
    parts = _host_parts(remote, "buildbox")
    assert parts["state"] == "scanning" and parts["buckets"] == {}


def test_b343_env_host_list_scans_even_when_machine_config_file_is_damaged(tmp_path, monkeypatch):
    """B-343: when SETCORE_USAGE_HISTORY_HOSTS supplies a valid list, a damaged config.json
    must not block scanning or report config-unreadable (while a string reference needing
    heavy_runs.hosts from that damaged config.json still fails closed)."""
    cfg_dir = tmp_path / "cfg"
    cfg_dir.mkdir()
    (cfg_dir / "config.json").write_text("{not valid json", encoding="utf-8")
    monkeypatch.setenv("SET_CONFIG_DIR", str(cfg_dir))
    monkeypatch.setenv("SETCORE_USAGE_HISTORY_HOSTS", json.dumps([{"name": "buildbox", "ssh": "bb"}]))

    report = _report_bytes({BUCKET: {"sonnet": [2] * 6}})
    scan = _scan_returning([report, report])
    remote = RemoteUsageHistory(scan=scan)
    remote.scan_round()

    assert scan.calls == ["buildbox"]
    sources, err, parts, _ = remote.sources_snapshot("buildbox")
    assert err is None
    assert [s["name"] for s in sources] == ["buildbox"]
    assert parts is not None and parts["state"] == "ready" and parts["last_error"] is None

    # A string reference that requires heavy_runs.hosts from the damaged file still fails closed
    monkeypatch.setenv("SETCORE_USAGE_HISTORY_HOSTS", json.dumps(["buildbox"]))
    monkeypatch.delenv("SETCORE_HEAVY_RUNS_HOSTS", raising=False)
    remote.scan_round()
    assert remote.sources_snapshot(parts=False)[1] == "config-unreadable"
    assert scan.calls == ["buildbox"]
    assert _host_parts(remote, "buildbox")["buckets"] == parts["buckets"]

    # When SETCORE_HEAVY_RUNS_HOSTS also supplies the reference, it scans cleanly
    monkeypatch.setenv("SETCORE_HEAVY_RUNS_HOSTS", json.dumps([{"name": "buildbox", "ssh": "bb"}]))
    remote.scan_round()
    assert remote.sources_snapshot(parts=False)[1] is None
    assert scan.calls == ["buildbox", "buildbox"]

