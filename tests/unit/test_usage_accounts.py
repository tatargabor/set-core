"""Who counts as a measurable account, and what an entry without a credential is.

The store shapes are real ones — two of them still exist on disk — but every
name and key here is invented. A fixture carrying a real address would put a live
account into a public repository, which is the leak this module is meant to
prevent.
"""

from __future__ import annotations

import json
from pathlib import Path

from set_orch.usage.accounts import KIND_CC, KIND_WEB, discover_accounts


def _write(directory: Path, name: str, payload) -> None:
    (directory / name).write_text(json.dumps(payload))


def test_both_stores_are_discovered_with_their_kinds(tmp_path):
    _write(tmp_path, "claude-session.json", {
        "accounts": [{"name": "alpha@example.invalid", "sessionKey": "sk-web-1"}],
    })
    _write(tmp_path, "cc-accounts.json", {
        "active": "beta@example.invalid",
        "accounts": [{
            "email": "beta@example.invalid",
            "credentials": {"claudeAiOauth": {"accessToken": "tok-1"}},
        }],
    })

    accounts = discover_accounts(tmp_path)

    assert [a.kind for a in accounts] == [KIND_WEB, KIND_CC]
    assert {a.name for a in accounts} == {"alpha@example.invalid", "beta@example.invalid"}
    assert accounts[1].active is True


def test_an_entry_without_a_credential_is_not_an_account(tmp_path):
    """A row that can never carry a figure is worse than no row at all.

    On screen it is indistinguishable from an account that failed today, so the
    reader is told a failure happened where none did.
    """
    _write(tmp_path, "claude-session.json", {
        "accounts": [
            {"name": "alpha@example.invalid", "sessionKey": "sk-web-1"},
            {"name": "gamma@example.invalid", "sessionKey": ""},
            {"name": "delta@example.invalid"},
        ],
    })
    _write(tmp_path, "cc-accounts.json", {
        "accounts": [
            {"email": "beta@example.invalid", "credentials": {"claudeAiOauth": {}}},
            {"email": "epsilon@example.invalid"},
        ],
    })

    accounts = discover_accounts(tmp_path)

    assert [a.name for a in accounts] == ["alpha@example.invalid"]


def test_no_credentials_at_all_is_an_empty_list(tmp_path):
    assert discover_accounts(tmp_path) == []


def test_the_legacy_single_key_shape_is_still_read(tmp_path):
    _write(tmp_path, "claude-session.json", {"sessionKey": "sk-legacy"})

    accounts = discover_accounts(tmp_path)

    assert len(accounts) == 1
    assert accounts[0].kind == KIND_WEB


def test_a_scanned_duplicate_does_not_double_the_list(tmp_path):
    """Same key, two entries — one account, and the manual one wins.

    The scanned copy is the one that disappears when the browser profile is
    cleared, so it is the wrong half to keep.
    """
    _write(tmp_path, "claude-session.json", {
        "accounts": [
            {"name": "scanned", "sessionKey": "sk-same", "source": "chrome-scan"},
            {"name": "manual", "sessionKey": "sk-same", "source": "manual"},
        ],
    })

    accounts = discover_accounts(tmp_path)

    assert [a.name for a in accounts] == ["manual"]


def test_an_unreadable_store_does_not_take_the_other_one_with_it(tmp_path):
    (tmp_path / "claude-session.json").write_text("{ not json")
    _write(tmp_path, "cc-accounts.json", {
        "accounts": [{
            "email": "beta@example.invalid",
            "credentials": {"claudeAiOauth": {"accessToken": "tok-1"}},
        }],
    })

    accounts = discover_accounts(tmp_path)

    assert [a.kind for a in accounts] == [KIND_CC]


def test_the_credential_is_not_in_the_repr(tmp_path):
    """The leak that needs no decision to happen: an object printed in a log."""
    _write(tmp_path, "claude-session.json", {
        "accounts": [{"name": "alpha@example.invalid", "sessionKey": "sk-secret-value"}],
    })

    account = discover_accounts(tmp_path)[0]

    assert "sk-secret-value" not in repr(account)
    assert account.credential == "sk-secret-value"


def test_the_active_cc_token_comes_from_the_live_cli_store(tmp_path):
    """The stored cc token is a snapshot of a credential the CLI keeps rotating.

    Measured 2026-09-07: the snapshot 403'd at the organization lookup for
    hours while the live store answered. Discovery reads the live store for
    the active account, so the figure rides the rotation.
    """
    _write(tmp_path, "cc-accounts.json", {
        "active": "beta@example.invalid",
        "accounts": [{
            "email": "beta@example.invalid",
            "credentials": {"claudeAiOauth": {"accessToken": "tok-stored"}},
        }],
    })
    live = tmp_path / "live-credentials.json"
    live.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok-rotated"}}))

    accounts = discover_accounts(tmp_path, live_path=live)

    cc = [a for a in accounts if a.kind == KIND_CC][0]
    assert cc.credential == "tok-rotated"


def test_without_a_live_store_the_snapshot_still_discovers(tmp_path):
    """The live store is machine state; its absence must not lose the account."""
    _write(tmp_path, "cc-accounts.json", {
        "active": "beta@example.invalid",
        "accounts": [{
            "email": "beta@example.invalid",
            "credentials": {"claudeAiOauth": {"accessToken": "tok-stored"}},
        }],
    })

    accounts = discover_accounts(tmp_path, live_path=tmp_path / "nincs-ilyen.json")

    cc = [a for a in accounts if a.kind == KIND_CC][0]
    assert cc.credential == "tok-stored"


def test_a_non_active_cc_entry_keeps_its_stored_token(tmp_path):
    """Only the account the CLI is holding rides the live store.

    An inactive entry's snapshot is the best fact available about it —
    substituting someone else's live token would measure the wrong account
    and print it under this name.
    """
    _write(tmp_path, "cc-accounts.json", {
        "active": "beta@example.invalid",
        "accounts": [
            {"email": "beta@example.invalid",
             "credentials": {"claudeAiOauth": {"accessToken": "tok-stored-beta"}}},
            {"email": "gamma@example.invalid",
             "credentials": {"claudeAiOauth": {"accessToken": "tok-stored-gamma"}}},
        ],
    })
    live = tmp_path / "live-credentials.json"
    live.write_text(json.dumps({"claudeAiOauth": {"accessToken": "tok-rotated"}}))

    accounts = discover_accounts(tmp_path, live_path=live)

    by_name = {a.name: a for a in accounts if a.kind == KIND_CC}
    assert by_name["beta@example.invalid"].credential == "tok-rotated"
    assert by_name["gamma@example.invalid"].credential == "tok-stored-gamma"


def test_the_live_token_is_named_by_who_is_logged_in(tmp_path):
    # B-410: the store still named the account of August while the CLI was logged in as another,
    # so the second one's figures were shown under the first one's name.
    (tmp_path / "cc-accounts.json").write_text(json.dumps({"active": "old@example.invalid", "accounts": [
        {"email": "old@example.invalid", "credentials": {"claudeAiOauth": {"accessToken": "stored-old"}}},
        {"email": "now@example.invalid", "credentials": {"claudeAiOauth": {"accessToken": "stored-now"}}},
    ]}))
    live, who = tmp_path / "live.json", tmp_path / "claude.json"
    live.write_text(json.dumps({"claudeAiOauth": {"accessToken": "live"}}))
    who.write_text(json.dumps({"oauthAccount": {"emailAddress": "now@example.invalid"}}))

    found = discover_accounts(tmp_path, live_path=live, identity_path=who)
    assert [(a.name, a.credential, a.active) for a in found] == [
        ("now@example.invalid", "live", True), ("old@example.invalid", "stored-old", False)]

    # Where the CLI does not say who it is, the store's own mark still decides.
    for nobody in ("{}", '{"oauthAccount": null}', "not json"):
        who.write_text(nobody)
        found = discover_accounts(tmp_path, live_path=live, identity_path=who)
        assert [(a.name, a.credential, a.active) for a in found] == [
            ("old@example.invalid", "live", True), ("now@example.invalid", "stored-now", False)]
