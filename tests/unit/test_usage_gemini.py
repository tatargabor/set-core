"""The Antigravity / Gemini plan as a usage source — what it reports and refuses to guess.

`agy usage --json` reports REMAINING quota fractions across model groups
(`Gemini Models`, `Claude and GPT models`). Consumption is `(1 - remaining) * 100`,
primary Gemini windows are account-wide (with `session` ordered before `weekly`),
third-party model buckets carry `WindowScope`, and a missing `agy` binary yields
no account rather than an unreachable one.
"""

from __future__ import annotations

import json
import os

import pytest

from set_orch.usage.accounts import Account
from set_orch.usage.client import (
    OUTCOME_MEASURED,
    OUTCOME_UNMEASURED,
    OUTCOME_UNREACHABLE,
)
from set_orch.usage.gemini import (
    ACCOUNT_NAME,
    KIND_GEMINI,
    GeminiUsageClient,
    discover_gemini_account,
)


#: The live shape, measured 2026-12-10 against `agy usage --json`.
LIVE = {
    "conversation_id": "",
    "status": "SUCCESS",
    "response": "Gemini Models\tWeekly Limit Remaining\t100%\t2026-12-16T22:35:32Z\n",
    "command": {
        "name": "usage",
        "data": {
            "groups": [
                {
                    "name": "Gemini Models",
                    "description": "Models within this group: Gemini 4 Neon, ...",
                    "buckets": [
                        {
                            "id": "gemini-weekly",
                            "name": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remaining_fraction": 0.9965,
                            "reset_time": "2026-12-16T22:35:32Z",
                        },
                        {
                            "id": "gemini-5h",
                            "name": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remaining_fraction": 0.93,
                            "reset_time": "2026-12-10T14:17:19Z",
                        },
                    ],
                },
                {
                    "name": "Claude and GPT models",
                    "description": "Models within this group: Claude Opus 5.5, ...",
                    "buckets": [
                        {
                            "id": "3p-weekly",
                            "name": "Weekly Limit Remaining",
                            "window": "weekly",
                            "remaining_fraction": 1,
                        },
                        {
                            "id": "3p-5h",
                            "name": "Five Hour Limit Remaining",
                            "window": "5h",
                            "remaining_fraction": 0.75,
                        },
                    ],
                },
            ],
        },
    },
}


def _fake_binary(tmp_path):
    exe = tmp_path / "agy"
    exe.write_text("#!/bin/sh\nexit 0\n")
    os.chmod(exe, 0o755)
    return str(exe)


class TestDiscovery:
    def test_an_executable_agy_binary_is_an_account(self, tmp_path):
        exe = _fake_binary(tmp_path)
        accounts = discover_gemini_account(binary=exe)
        assert len(accounts) == 1
        assert accounts[0].name == ACCOUNT_NAME
        assert accounts[0].kind == KIND_GEMINI
        assert getattr(accounts[0], "binary") == exe

    def test_no_binary_is_no_account_not_a_dead_one(self, tmp_path):
        assert discover_gemini_account(binary=str(tmp_path / "missing-agy")) == []


class TestTransport:
    def test_the_binary_path_reaches_the_transport(self, tmp_path):
        seen = {}

        def fake(binary):
            seen["binary"] = binary
            return LIVE

        exe = _fake_binary(tmp_path)
        account = discover_gemini_account(binary=exe)[0]
        GeminiUsageClient(transport=fake).fetch(account)
        assert seen["binary"] == exe


class TestParsing:
    def _fetch(self, document):
        client = GeminiUsageClient(transport=lambda binary: document)
        acc = Account(name=ACCOUNT_NAME, kind=KIND_GEMINI, credential="")
        setattr(acc, "binary", "/fake/agy")
        return client.fetch(acc)

    def test_live_shape_measures_primary_then_scoped_windows_with_session_first(self):
        usage = self._fetch(LIVE)
        assert usage.outcome == OUTCOME_MEASURED
        assert len(usage.windows) == 4

        # Primary Gemini Models group: account-wide (scope=None), 5h before weekly.
        g5, g7 = usage.windows[0], usage.windows[1]
        assert g5.group == "session"
        assert g5.kind == "gemini-5h"
        assert g5.window_seconds == 5 * 3600
        assert g5.utilization == pytest.approx(7.0, abs=1e-2)
        assert g5.scope is None
        assert g5.resets_at == "2026-12-10T14:17:19+00:00"

        assert g7.group == "weekly"
        assert g7.kind == "gemini-weekly"
        assert g7.window_seconds == 7 * 24 * 3600
        assert g7.utilization == pytest.approx(0.35, abs=1e-2)
        assert g7.scope is None
        assert g7.resets_at == "2026-12-16T22:35:32+00:00"

        # Secondary group: scoped so compact header stays clean while detail shows it.
        t5, t7 = usage.windows[2], usage.windows[3]
        assert t5.group == "session"
        assert t5.utilization == pytest.approx(25.0, abs=1e-2)
        assert t5.scope is not None and t5.scope.model == "Claude and GPT models"
        assert t7.group == "weekly"
        assert t7.utilization == pytest.approx(0.0, abs=1e-2)
        assert t7.scope is not None and t7.scope.model == "Claude and GPT models"

    @pytest.mark.parametrize("remaining,expected", [
        (0.90, None),       # 10% consumed
        (0.30, "warning"),  # 70% consumed
        (0.11, "warning"),  # 89% consumed
        (0.10, "critical"), # 90% consumed
        (0.0, "critical"),  # 100% consumed
    ])
    def test_severity_band_matches_glm_and_astra(self, remaining, expected):
        doc = {
            "status": "SUCCESS",
            "command": {"name": "usage", "data": {"groups": [{
                "name": "Gemini Models",
                "buckets": [{"id": "gemini-5h", "window": "5h", "remaining_fraction": remaining}],
            }]}},
        }
        assert self._fetch(doc).windows[0].severity == expected

    def test_missing_remaining_fraction_is_none_never_zero(self):
        doc = {
            "status": "SUCCESS",
            "command": {"name": "usage", "data": {"groups": [{
                "name": "Gemini Models",
                "buckets": [{"id": "gemini-5h", "window": "5h"}],
            }]}},
        }
        usage = self._fetch(doc)
        assert usage.windows[0].utilization is None
        assert usage.outcome == OUTCOME_UNMEASURED

    def test_non_success_status_is_unreachable(self):
        doc = {"status": "ERROR", "command": {"name": "usage", "data": {"groups": []}}}
        assert self._fetch(doc).outcome == OUTCOME_UNREACHABLE

    def test_no_answer_is_unreachable(self):
        assert self._fetch(None).outcome == OUTCOME_UNREACHABLE

    def test_empty_groups_is_unmeasured_not_unreachable(self):
        doc = {"status": "SUCCESS", "command": {"name": "usage", "data": {"groups": []}}}
        assert self._fetch(doc).outcome == OUTCOME_UNMEASURED

    def test_unparseable_reset_time_is_dropped_not_guessed(self):
        doc = {
            "status": "SUCCESS",
            "command": {"name": "usage", "data": {"groups": [{
                "name": "Gemini Models",
                "buckets": [{"id": "gemini-5h", "window": "5h",
                             "remaining_fraction": 0.5, "reset_time": "soon"}],
            }]}},
        }
        assert self._fetch(doc).windows[0].resets_at is None


class TestPollerContract:
    def test_fetch_all_isolates_exceptions(self):
        def boom(_binary):
            raise RuntimeError("cli failed")

        acc = Account(name=ACCOUNT_NAME, kind=KIND_GEMINI, credential="")
        setattr(acc, "binary", "/fake/agy")
        out = GeminiUsageClient(transport=boom).fetch_all([acc])
        assert len(out) == 1
        assert out[0].outcome == OUTCOME_UNREACHABLE

    def test_the_source_is_registered_in_default_sources(self):
        from set_orch.usage import default_sources

        names = [getattr(s.discover, "__name__", "") for s in default_sources()]
        assert "discover_gemini_account" in names
