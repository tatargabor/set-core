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

FIXED = time.time()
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
