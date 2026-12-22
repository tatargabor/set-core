"""B-382: set-doctor's github/gh check must not report a network outage as a logout.

`gh auth status` validates the token over the network and, when GitHub cannot be reached,
prints the same "The token in keyring is invalid" with rc 1 as for a revoked token (measured
2026-12-13 with HTTPS_PROXY pointed at a dead port). The fake gh below prints that output.
"""
import stat
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib"))

from set_doctor import checks as ck  # noqa: E402

FAILED = """github.com
  X Failed to log in to github.com account someone (keyring)
  - Active account: true
  - The token in keyring is invalid.
"""


def fake_gh(tmp_path, out, rc):
    b = tmp_path / "bin"
    b.mkdir()
    g = b / "gh"
    g.write_text(f"#!/bin/sh\ncat <<'X'\n{out}X\nexit {rc}\n")
    g.chmod(g.stat().st_mode | stat.S_IEXEC)
    return ck.Context(root=str(REPO), home=str(tmp_path), env={"PATH": f"{b}:/usr/bin:/bin"})


def test_unreachable_github_is_a_warn_not_a_logout(tmp_path):
    ctx = fake_gh(tmp_path, FAILED, 1)
    [c] = ck.check_github(ctx, reachable=lambda env: False)
    assert c.status == "warn" and "could not be validated" in c.detail


def test_reachable_github_with_a_failing_token_is_still_a_fail(tmp_path):
    ctx = fake_gh(tmp_path, FAILED, 1)
    [c] = ck.check_github(ctx, reachable=lambda env: True)
    assert c.status == "fail" and "not logged in" in c.detail


def test_logged_in_is_ok_and_never_probes_the_network(tmp_path):
    ctx = fake_gh(tmp_path, "  ✓ Logged in to github.com account someone (keyring)\n", 0)

    def boom(env):
        raise AssertionError("reachability probed on a passing check")

    [c] = ck.check_github(ctx, reachable=boom)
    assert c.status == "ok" and "someone on github.com" in c.detail


def test_reachable_reads_the_proxy_from_the_given_env():
    assert ck.github_reachable({"HTTPS_PROXY": "http://127.0.0.1:9"}, timeout=5) is False
