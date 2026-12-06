"""The history route: answered from the collector's memory, never a file.

Built the way test_usage_api.py builds its app, and for the same reason: the
route's contract is about states and shape, not about the server that mounts
it. A collector with an injected clock keeps the bucket arithmetic fixed.
"""

from __future__ import annotations

import time

from fastapi import FastAPI
from fastapi.testclient import TestClient

from set_orch.api.usage import router as usage_router
from set_orch.usage.history import UsageHistory

#: One clock reading, placed 150 s into a 5-minute bucket: unaligned, a
#: record at -60 s lands in the neighbouring bucket whenever the clock is
#: 0..60 s past a boundary, and the sum tests would flake on the wall clock.
FIXED = (int(time.time()) // 300) * 300 + 150
SECRET = "-secret-project-name"


def _collector(tmp_path, *, scanned=True):
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    history = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    if scanned:
        import json
        record = {
            "type": "assistant",
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(FIXED - 60)),
            "requestId": "r1",
            "message": {
                "model": "claude-sonnet-5-5",
                "id": "msg_1",
                "usage": {
                    "input_tokens": 10, "cache_read_input_tokens": 0,
                    "cache_creation_input_tokens": 0,
                    "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                       "ephemeral_1h_input_tokens": 0},
                    "output_tokens": 5,
                },
            },
        }
        (projects / "s.jsonl").write_text(json.dumps(record) + "\n")
        history.scan_once()
    return history


def _app(collector) -> FastAPI:
    app = FastAPI()
    app.include_router(usage_router)
    if collector is not None:
        app.state.usage_history = collector
    return app


def test_the_default_range_is_24h(tmp_path):
    with TestClient(_app(_collector(tmp_path))) as client:
        response = client.get("/api/usage/history")

    assert response.status_code == 200
    body = response.json()
    assert body["range"] == "24h"
    assert body["bucket_seconds"] == 1800
    assert len(body["buckets"]) == 48
    assert body["state"] == "ready"
    assert body["families"] == ["sonnet"]


def test_an_unknown_range_is_rejected(tmp_path):
    with TestClient(_app(_collector(tmp_path))) as client:
        response = client.get("/api/usage/history", params={"range": "30d"})

    assert response.status_code == 422


def test_the_scanning_state_answers_200_with_the_bucket_list(tmp_path):
    with TestClient(_app(_collector(tmp_path, scanned=False))) as client:
        response = client.get("/api/usage/history")

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "scanning"
    assert len(body["buckets"]) == 48
    assert body["scanned_at"] is None


def test_no_collector_answers_not_running(tmp_path):
    app = _app(None)  # the attribute is absent, as after a failed startup

    with TestClient(app) as client:
        response = client.get("/api/usage/history")

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "not-running"
    assert body["families"] == []
    assert body["totals"] == {}
    assert body["last_error"] == "collector-not-running"
    assert len(body["buckets"]) == 48


def test_the_response_carries_no_directory_name(tmp_path):
    with TestClient(_app(_collector(tmp_path))) as client:
        text = client.get("/api/usage/history", params={"range": "7d"}).text

    assert "secret-project-name" not in text


def test_reading_the_endpoint_opens_no_transcript(tmp_path):
    """The route answers from memory. Every way of touching the transcript
    tree is replaced by one that raises, so a read that opened, listed or
    scanned anything would fail the request — counting calls to `scan_once`
    alone would pass on a snapshot that opened files by itself."""
    collector = _collector(tmp_path)
    before = collector.snapshot("24h")["totals"]

    def forbidden(*_args, **_kwargs):
        raise AssertionError("the route touched the transcript tree")

    collector.scan_once = forbidden
    collector._iter_files = forbidden
    collector._open = forbidden

    with TestClient(_app(collector)) as client:
        for name in ("1h", "6h", "24h", "7d"):
            response = client.get("/api/usage/history", params={"range": name})
            assert response.status_code == 200
        assert client.get("/api/usage/history").json()["totals"] == before


# ---- source: this machine, one host, or all of them ---------------------------

import json  # noqa: E402
import sys  # noqa: E402
import threading  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

from set_orch.usage.remote import (  # noqa: E402
    ConfigUnreadable, RemoteHost, RemoteUsageHistory, scan_host,
)

#: One clock reading, placed inside a 5-minute bucket the host reports on.
BUCKET = (int(FIXED) // 300) * 300


def _record(request_id, offset=-60):
    return {
        "type": "assistant",
        "timestamp": datetime.fromtimestamp(FIXED + offset, timezone.utc)
            .isoformat().replace("+00:00", "Z"),
        "requestId": request_id,
        "message": {
            "model": "claude-sonnet-5-5",
            "id": f"msg_{request_id}",
            "usage": {
                "input_tokens": 10, "cache_read_input_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_creation": {"ephemeral_5m_input_tokens": 0,
                                   "ephemeral_1h_input_tokens": 0},
                "output_tokens": 5,
            },
        },
    }


def _local_with(tmp_path, count):
    """A scanned local collector holding `count` requests in one bucket."""
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    lines = [json.dumps(_record(f"r{i}")) for i in range(count)]
    (projects / "s.jsonl").write_text("\n".join(lines) + "\n")
    history = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    history.scan_once()
    return history


def _report_json(requests=0, *, unkeyed=0, failed=0):
    return {
        "v": 1,
        "bucket_seconds": 300,
        "buckets": {str(BUCKET): {"sonnet": [requests, requests * 10, 0, 0, 0,
                                             requests * 5]}}
        if requests else {},
        "models": {"sonnet": ["claude-sonnet-5-5"]} if requests else {},
        "unkeyed": unkeyed,
        "unreadable_files": 0,
        "failed_lines": failed,
        "last_error": None,
    }


def _remote(tmp_path, outcomes, hosts=None):
    """A scanned remote with recorded outcomes, one per host in order.

    An outcome is either a report dict (a successful scan) or the scan's own
    `(data, word)` return, so a host can fail EXPLICITLY rather than by the
    injected scan running out of material."""
    import json as _json

    if hosts is None:
        hosts = [RemoteHost("buildbox", "top-secret-alias")]
    calls = []

    def scan(host, stop):
        calls.append(host.name)
        outcome = outcomes.pop(0)
        if isinstance(outcome, dict):
            return (_json.dumps(outcome).encode(), None)
        return outcome

    remote = RemoteUsageHistory(hosts=lambda: hosts, scan=scan)
    remote.scan_round()
    remote.calls = calls
    return remote


def _app_with(collector, remote) -> FastAPI:
    app = FastAPI()
    app.include_router(usage_router)
    if collector is not None:
        app.state.usage_history = collector
    if remote is not None:
        app.state.usage_remote = remote
    return app


def test_the_default_source_is_local(tmp_path):
    local = _local_with(tmp_path, 1)
    with TestClient(_app_with(local, None)) as client:
        body = client.get("/api/usage/history").json()

    assert body["source"] == "local"
    assert body["totals"]["sonnet"]["requests"] == 1
    local_only = local.snapshot("24h")
    assert body["buckets"] == local_only["buckets"]
    assert body["totals"] == local_only["totals"]


def test_one_host_answers_with_its_own_counts_only(tmp_path):
    local = _local_with(tmp_path, 1)
    remote = _remote(tmp_path, [_report_json(requests=3, unkeyed=2)])
    with TestClient(_app_with(local, remote)) as client:
        body = client.get("/api/usage/history",
                          params={"source": "buildbox"}).json()

    assert body["source"] == "buildbox"
    assert body["totals"]["sonnet"]["requests"] == 3
    assert body["totals"]["sonnet"]["input"] == 30, "none of the local counts"
    assert body["unkeyed"] == 2
    assert body["state"] == "ready"


def test_all_sources_are_summed(tmp_path):
    local = _local_with(tmp_path, 5)
    remote = _remote(tmp_path, [_report_json(requests=3)])
    with TestClient(_app_with(local, remote)) as client:
        local_body = client.get("/api/usage/history",
                                params={"source": "local"}).json()
        body = client.get("/api/usage/history", params={"source": "all"}).json()

    filled = [b for b in body["buckets"] if b["by"]]
    assert len(filled) == 1
    figures = filled[0]["by"]["sonnet"]
    assert figures["requests"] == 8
    assert figures["weighted"] == (local_body["totals"]["sonnet"]["weighted"]
                                   + 30 * 1 + 15 * 5)
    assert body["totals"]["sonnet"]["requests"] == 8


def test_all_sources_with_a_scanning_host(tmp_path):
    local = _local_with(tmp_path, 1)
    remote = _remote(tmp_path, [_report_json(), (None, "unreachable")],
                     hosts=[RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")])
    with TestClient(_app_with(local, remote)) as client:
        body = client.get("/api/usage/history", params={"source": "all"}).json()

    assert body["totals"]["sonnet"]["requests"] == 1, "the other sources only"
    named = {s["name"]: s for s in body["sources"]}
    assert named["laptop"]["state"] == "scanning"
    assert named["laptop"]["last_error"] == "unreachable", "the real path, not an accident"


def test_an_unknown_source_is_404(tmp_path):
    local = _local_with(tmp_path, 1)
    with TestClient(_app_with(local, None)) as client:
        response = client.get("/api/usage/history", params={"source": "nowhere"})

    assert response.status_code == 404
    assert response.json()["detail"] == "unknown-source"


def test_a_host_source_before_its_first_scan_ended(tmp_path):
    """The real registration path: `scan_round` runs in a thread whose scan
    blocks, and the endpoint is read while the first scan is still running."""
    local = _local_with(tmp_path, 1)
    entered = threading.Event()
    release = threading.Event()

    def hanging(host, stop):
        entered.set()
        release.wait(30)
        return (None, "stopped")

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=hanging)
    round_thread = threading.Thread(target=remote.scan_round, daemon=True)
    round_thread.start()
    try:
        assert entered.wait(timeout=5), "the first scan is running"
        with TestClient(_app_with(local, remote)) as client:
            response = client.get("/api/usage/history",
                                  params={"source": "buildbox"})

        assert response.status_code == 200
        body = response.json()
        assert body["state"] == "scanning"
        assert body["last_error"] is None
        assert len(body["buckets"]) == 48
        assert all(b["by"] == {} for b in body["buckets"])
    finally:
        release.set()
        round_thread.join(timeout=5)


def test_no_alias_in_any_answer(tmp_path):
    local = _local_with(tmp_path, 1)
    remote = _remote(tmp_path, [_report_json(requests=1)])
    with TestClient(_app_with(local, remote)) as client:
        for source in ("local", "buildbox", "all"):
            text = client.get("/api/usage/history",
                              params={"source": source}).text
            assert "top-secret-alias" not in text


def test_no_local_collector_with_all_answers_not_running(tmp_path):
    remote = _remote(tmp_path, [_report_json(requests=1)])
    with TestClient(_app_with(None, remote)) as client:
        body = client.get("/api/usage/history", params={"source": "all"}).json()

    assert body["state"] == "not-running"
    assert body["last_error"] == "collector-not-running"
    assert body["totals"]["sonnet"]["requests"] == 1, "the host still counts"
    assert body["sources"][0] == {"name": "local", "kind": "local",
                                  "state": "not-running", "scanned_at": None,
                                  "last_error": "collector-not-running"}


def test_every_answer_carries_source_and_sources_local_first(tmp_path):
    local = _local_with(tmp_path, 1)
    remote = _remote(tmp_path, [_report_json(requests=1)],
                     hosts=[RemoteHost("buildbox", "bb"), RemoteHost("laptop", "lap")])
    with TestClient(_app_with(local, remote)) as client:
        for source in ("local", "buildbox", "laptop", "all"):
            body = client.get("/api/usage/history",
                              params={"source": source}).json()
            assert body["source"] == source
            assert [s["name"] for s in body["sources"]] == ["local", "buildbox",
                                                            "laptop"]
            assert body["sources"][0]["kind"] == "local"
            assert all(s["kind"] == "host" for s in body["sources"][1:])


def test_the_route_carries_the_sources_error_word(tmp_path):
    """F-2 over HTTP: a server that started on a broken `usage_history.hosts`
    answers with `sources_error` set — `sources` alone would read exactly
    like "no host configured" — and the word clears when the config is read."""
    local = _local_with(tmp_path, 1)

    def broken():
        raise ConfigUnreadable("usage_history.hosts is not valid JSON")

    def forbidden(host, stop):
        raise AssertionError("no scan runs while the list is unreadable")

    remote = RemoteUsageHistory(hosts=broken, scan=forbidden)
    remote.scan_round()
    with TestClient(_app_with(local, remote)) as client:
        body = client.get("/api/usage/history").json()

    assert [s["name"] for s in body["sources"]] == ["local"]
    assert body["sources_error"] == "config-unreadable"

    remote._hosts = lambda: []
    remote.scan_round()
    with TestClient(_app_with(local, remote)) as client:
        body = client.get("/api/usage/history").json()
    assert body["sources_error"] is None, "a round that read the list clears it"


def test_the_route_answers_sources_error_none_when_all_is_readable(tmp_path):
    local = _local_with(tmp_path, 1)
    remote = _remote(tmp_path, [_report_json(requests=1)])
    with TestClient(_app_with(local, remote)) as client:
        for source in ("local", "buildbox", "all"):
            body = client.get("/api/usage/history",
                              params={"source": source}).json()
            assert body["sources_error"] is None


def test_reading_the_endpoint_calls_no_scan(tmp_path):
    """The route answers from memory on every source: reading it starts no
    scan — counted here, and the scan would also raise, so a read that
    reached it would fail the request outright."""
    local = _local_with(tmp_path, 1)
    calls = []

    def scan(host, stop):
        calls.append(host.name)
        if len(calls) > 1:
            raise AssertionError("the route started a scan")
        return (json.dumps(_report_json(requests=1)).encode(), None)

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=scan)
    remote.scan_round()  # one real round: the host is `ready`, with counts
    assert calls == ["buildbox"]

    with TestClient(_app_with(local, remote)) as client:
        for source in ("local", "buildbox", "all"):
            response = client.get("/api/usage/history",
                                  params={"source": source})
            assert response.status_code == 200
    assert calls == ["buildbox"], "reading the endpoint started no scan"


def test_the_hosts_error_text_is_in_no_http_answer(tmp_path):
    """A failing scan's stderr is never read — the scenario's other half:
    no answer (local, the host, all) may contain any part of that text."""
    quoted = "Traceback (most recent call last): File '/leaky-directory/x.py'"
    local = _local_with(tmp_path, 1)

    def scan(host, stop):
        return scan_host(host, stop, argv=lambda h: [
            sys.executable, "-c",
            f"import sys; sys.stderr.write({quoted!r}); sys.exit(1)"])

    remote = RemoteUsageHistory(hosts=lambda: [RemoteHost("buildbox", "bb")],
                                scan=scan)
    remote.scan_round()
    assert remote.sources()[0]["last_error"] == "scan-failed"

    with TestClient(_app_with(local, remote)) as client:
        for source in ("local", "buildbox", "all"):
            text = client.get("/api/usage/history",
                              params={"source": source}).text
            assert quoted not in text
            assert "leaky-directory" not in text


def test_no_directory_name_in_the_all_or_host_answer(tmp_path):
    local = _local_with(tmp_path, 1)
    remote = _remote(tmp_path, [_report_json(requests=1)])
    with TestClient(_app_with(local, remote)) as client:
        for source in ("local", "buildbox", "all"):
            text = client.get("/api/usage/history",
                              params={"source": source}).text
            assert "secret-project-name" not in text


def test_a_lone_surrogate_model_name_still_answers_200_for_local(tmp_path):
    r"""A transcript line whose model is a `\ud800` escape beside a family
    word: the record counts, the name is dropped where model names are
    collected, and the route's UTF-8 render does not blow the answer up."""
    projects = tmp_path / "projects" / SECRET
    projects.mkdir(parents=True)
    record = _record("r1")
    # Built with chr(): a lone surrogate in a string literal breaks the
    # test file's own compilation under pytest's assertion rewrite.
    record["message"]["model"] = chr(0xD800) + "sonnet"
    line = json.dumps(record)
    assert "\\ud800" in line, "the premise: the escape is in the file bytes"
    (projects / "s.jsonl").write_text(line + "\n")
    collector = UsageHistory(projects_dir=projects, now=lambda: FIXED)
    collector.scan_once()

    with TestClient(_app(collector)) as client:
        response = client.get("/api/usage/history", params={"source": "local"})

    assert response.status_code == 200
    body = response.json()
    assert body["totals"]["sonnet"]["requests"] == 1
    assert body["models"]["sonnet"] == []
