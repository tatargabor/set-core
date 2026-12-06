"""get_git_root must survive a repository with many worktrees (B-335).

`git worktree list --porcelain | grep | head -1` closes the pipe early; with `set -o pipefail`
and a list longer than the pipe buffer the caller died with exit 141 and printed nothing.
"""
import os
import subprocess
from pathlib import Path

COMMON = Path(__file__).resolve().parents[2] / "bin" / "set-common.sh"

SCRIPT = r"""
set -euo pipefail
git() {  # a repository with very many worktrees
    local i
    for i in $(seq 1 "$N"); do
        printf 'worktree /repo/wt-%s\nHEAD 0000000000000000000000000000000000000000\nbranch refs/heads/b%s\n\n' "$i" "$i"
    done
}
source "$COMMON"
root=$(get_git_root)
echo "root=$root"
"""


def _run(n, common=COMMON):
    return subprocess.run(["bash", "-c", SCRIPT], env={**os.environ, "N": str(n), "COMMON": str(common)},
                          capture_output=True, text=True, timeout=60)


def test_many_worktrees_do_not_kill_the_caller():
    r = _run(20000)
    assert r.returncode == 0, r.stderr[-300:]
    assert r.stdout.strip() == "root=/repo/wt-1"


def test_the_first_worktree_is_the_root():
    r = _run(3)
    assert r.returncode == 0
    assert r.stdout.strip() == "root=/repo/wt-1"


def test_no_worktree_list_gives_an_empty_root():
    r = subprocess.run(["bash", "-c", 'set -euo pipefail; git() { return 1; }; source "$COMMON"; '
                        'root=$(get_git_root); echo "root=[$root]"'],
                       env={**os.environ, "COMMON": str(COMMON)}, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0
    assert r.stdout.strip() == "root=[]"
