"""Tests for bin/set-leakscan — the gate that refuses to publish what must not leave.

Every test here holds a shape that was WRONG at some point, not merely the
behaviour that is right. Two of them exist because the first version of the
scanner fired on them and a noisy gate is a gate that gets bypassed; one exists
because a scan that cannot see a category must say so instead of reporting zero.
"""

import getpass
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

SCANNER = Path(__file__).resolve().parents[2] / "bin" / "set-leakscan"
CONSUMER = "acme-invoicing"          # stands in for a private consumer slug


def git(*args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    r.mkdir()
    git("init", "-q", cwd=r)
    git("config", "user.email", "t@example.com", cwd=r)
    git("config", "user.name", "t", cwd=r)
    return r


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """A project registry holding one private consumer, outside any repository."""
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    reg = cfg / "projects.json"
    reg.write_text(json.dumps({
        "projects": {CONSUMER: {"path": f"/home/{getpass.getuser()}/code/{CONSUMER}"}}
    }))
    return reg


def run(repo, registry, *args, allow=None):
    env = dict(os.environ, HOME=str(registry.parent.parent))
    # the scanner resolves REGISTRY from HOME at import time, so point HOME at
    # a tree shaped like the real one
    cfgdir = registry.parent.parent / ".config" / "set-core"
    cfgdir.mkdir(parents=True, exist_ok=True)
    (cfgdir / "projects.json").write_text(registry.read_text())
    if allow is not None:
        (cfgdir / "leakscan-allow.txt").write_text(allow)
    return subprocess.run([sys.executable, str(SCANNER), *args],
                          cwd=repo, capture_output=True, text=True, env=env)


def commit(repo, name, body, msg="wip"):
    (repo / name).write_text(body)
    git("add", name, cwd=repo)
    git("commit", "-q", "-m", msg, cwd=repo)


class TestItFires:
    def test_a_consumer_name_in_content_is_a_finding(self, repo, registry):
        commit(repo, "notes.md", f"lesson from the {CONSUMER} project\n")
        r = run(repo, registry, "--tree")
        assert r.returncode == 1
        assert "consumer-name" in r.stderr

    def test_a_consumer_name_in_a_commit_message_is_a_finding(self, repo, registry):
        # A message is in no diff and in no tree, so a content-only scan is
        # structurally blind to it.
        commit(repo, "x.md", "clean\n", msg=f"fix: {CONSUMER} reported this")
        r = run(repo, registry, "--tree")
        assert r.returncode == 1
        assert "commit-message" in r.stderr

    def test_a_credential_is_a_finding(self, repo, registry):
        commit(repo, "c.md", "key: sk-ant-api03-" + "A" * 24 + "\n")
        r = run(repo, registry, "--tree")
        assert r.returncode == 1
        assert "secret" in r.stderr

    def test_a_file_tracked_despite_being_gitignored_is_a_finding(self, repo, registry):
        commit(repo, "secret.env", "TOKEN=x\n")
        commit(repo, ".gitignore", "*.env\n")
        r = run(repo, registry, "--tree")
        assert r.returncode == 1
        assert "ignored-but-tracked" in r.stderr


class TestItStaysQuietOnWhatIsNotALeak:
    def test_a_url_path_segment_is_not_a_filesystem_path(self, repo, registry):
        # The unanchored pattern read `https://www.atia.org/home/at-resources/`
        # as a home directory and fired on two ordinary documentation links.
        commit(repo, "links.md", "see https://www.atia.org/home/at-resources/ for more\n")
        r = run(repo, registry, "--tree")
        assert r.returncode == 0, r.stderr

    def test_an_anonymised_example_path_is_not_this_machines_layout(self, repo, registry):
        # A repository that FOLLOWS the confidentiality rule is full of these.
        # Flagging them is how a gate earns its way into `--no-verify`.
        commit(repo, "doc.md",
               "e.g. /home/someone/clients/acme/set/modules.yaml\n"
               "PATH=/home/linuxbrew/.linuxbrew/bin\n")
        r = run(repo, registry, "--tree")
        assert r.returncode == 0, r.stderr

    def test_this_machines_own_home_path_IS_a_finding(self, repo, registry):
        # The other half of the pair above: narrowing must not blind it.
        commit(repo, "doc.md", f"see /home/{getpass.getuser()}/code/x for the script\n")
        r = run(repo, registry, "--tree")
        assert r.returncode == 1
        assert "home-path" in r.stderr

    def test_an_allowlisted_slug_is_suppressed(self, repo, registry):
        commit(repo, "notes.md", f"the {CONSUMER} project\n")
        r = run(repo, registry, "--tree", allow=f"{CONSUMER}\n")
        assert r.returncode == 0, r.stderr


class TestAGapIsNotAZero:
    def test_a_missing_registry_is_announced_not_folded_into_a_clean_result(
            self, repo, tmp_path):
        # Without this, an unreadable registry produces an empty pattern list,
        # every name check silently passes, and the gate reports a clean push
        # for a repository it never examined for names.
        home = tmp_path / "emptyhome"
        (home / ".config" / "set-core").mkdir(parents=True)
        commit(repo, "notes.md", f"the {CONSUMER} project\n")
        r = subprocess.run([sys.executable, str(SCANNER), "--tree"],
                           cwd=repo, capture_output=True, text=True,
                           env=dict(os.environ, HOME=str(home)))
        assert "SKIPPED" in r.stderr, r.stderr


class TestTheScannerDoesNotFindItself:
    def test_its_own_secret_patterns_are_not_findings(self, repo, registry):
        # The measurement is inside the corpus it measures: a file listing
        # credential regexes matches them. Both the scanner and the rule file
        # that documents the same patterns are excluded by path.
        (repo / "bin").mkdir()
        (repo / "bin" / "set-leakscan").write_text(SCANNER.read_text())
        git("add", "-A", cwd=repo)
        git("commit", "-q", "-m", "vendor the scanner", cwd=repo)
        r = run(repo, registry, "--tree")
        assert "secret" not in r.stderr, r.stderr


HOOK = Path(__file__).resolve().parents[2] / "bin" / "set-hook-leakscan"


def _hook(session_dir, command, home):
    return subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps({"tool_name": "Bash", "cwd": str(session_dir),
                          "tool_input": {"command": command}}),
        capture_output=True, text=True, cwd=str(session_dir),
        env=dict(os.environ, HOME=str(home)),
    )


@pytest.fixture
def two_repos(tmp_path, registry):
    """A repository that leaks and one that does not, plus a prepared HOME."""
    home = registry.parent.parent
    cfg = home / ".config" / "set-core"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "projects.json").write_text(registry.read_text())

    dirty, clean = tmp_path / "dirty", tmp_path / "clean"
    for r, body in ((dirty, f"the {CONSUMER} project\n"), (clean, "nothing here\n")):
        r.mkdir()
        git("init", "-q", cwd=r)
        git("config", "user.email", "t@example.com", cwd=r)
        git("config", "user.name", "t", cwd=r)
        (r / "notes.md").write_text(body)
        git("add", "-A", cwd=r)
        git("commit", "-q", "-m", "init", cwd=r)
    return dirty, clean, home


class TestTheHookScansTheRepositoryTheCommandTargets:
    """The hook runs in the SESSION's directory, not the command's.

    Measured on the first live push: it listed findings from an unrelated
    repository and refused a clean one. The fail direction runs both ways — it
    blocks a correct push, and it would PASS a leaking one whenever the session
    directory happens to be clean and the target is not.
    """

    def test_a_leading_cd_decides_which_repository_is_scanned(self, two_repos):
        dirty, clean, home = two_repos
        # Session in the CLEAN repo, push from the DIRTY one. Scanning the
        # session directory would wave this through.
        r = _hook(clean, f"cd {dirty}\ngit " + "push --force origin main", home)
        assert r.returncode == 2, f"the leaking target was not scanned: {r.stderr}"
        # masked since 2026-10-18: the finding is located, the name not printed
        assert "ac…ng (14 chars)" in r.stderr, r.stderr
        assert CONSUMER not in r.stderr.replace(str(home), "")

    def test_and_it_does_not_falsely_block_a_clean_target(self, two_repos):
        dirty, clean, home = two_repos
        r = _hook(dirty, f"cd {clean} && git " + "push origin main", home)
        assert r.returncode == 0, f"a clean push was refused: {r.stderr}"

    def test_without_a_cd_the_session_directory_is_the_target(self, two_repos):
        dirty, _clean, home = two_repos
        r = _hook(dirty, "git " + "push origin main", home)
        assert r.returncode == 2, r.stderr


class TestTheHookIsNotTriggeredByTextThatMerelyMentionsPushing:
    """A heredoc body that WRITES about pushing is not a push.

    Measured while writing this very file: `cat > test.py <<'EOF' … EOF` whose
    body contained the verb was refused by the hook, so the test that hardens
    the gate could not be written through it. That is the measurement sitting
    inside the corpus it measures.
    """

    def test_a_heredoc_body_containing_the_verb_is_not_a_publication(self, two_repos):
        dirty, _clean, home = two_repos
        cmd = "cat > t.py <<'XEOF'\nrun('git " + "push origin main')\nXEOF"
        r = _hook(dirty, cmd, home)
        assert r.returncode == 0, r.stderr

    def test_b179_commit_dash_F_dash_heredoc_is_scanned_and_missing_heredoc_warns(self, two_repos):
        """B-179: `git commit -F - <<'MSG'` scans the heredoc body (exit 2 on leak, exit 0 when
        clean), and `-F -` with no readable heredoc warns on stderr that the message was not scanned."""
        _dirty, clean, home = two_repos
        # 1) Leaking consumer name inside -F - <<'MSG' -> BLOCKED (exit 2)
        leaky_cmd = f"git commit -F - <<'MSG'\nfeat: update {CONSUMER} connector\nMSG"
        r_leak = _hook(clean, leaky_cmd, home)
        assert r_leak.returncode == 2, f"-F - heredoc leak was not blocked: {r_leak.stderr}"

        # 2) Piped heredoc `cat <<'MSG' | git commit -F -` -> BLOCKED (exit 2)
        piped_cmd = f"cat <<'MSG' | git commit -F -\nfeat: update {CONSUMER} connector\nMSG"
        r_pipe = _hook(clean, piped_cmd, home)
        assert r_pipe.returncode == 2, f"piped heredoc leak was not blocked: {r_pipe.stderr}"

        # 3) Clean body inside -F - <<'MSG' -> ALLOWED (exit 0), no unscanned warning
        clean_cmd = "git commit -F - <<'MSG'\nfix: tighten parser edge case\nMSG"
        r_clean = _hook(clean, clean_cmd, home)
        assert r_clean.returncode == 0, r_clean.stderr
        assert "not scanned" not in r_clean.stderr

        # 4) -F - with no readable heredoc -> exit 0 with explicit stderr warning
        r_no_hd = _hook(clean, "git commit -F -", home)
        assert r_no_hd.returncode == 0, r_no_hd.stderr
        assert "not scanned" in r_no_hd.stderr

        # 5) Unrelated heredoc before `&& git commit -F -` does NOT satisfy -F - -> warns
        r_sep2 = _hook(clean, "cat <<'A' > /dev/null && git commit -F -\nhello\nA", home)
        assert r_sep2.returncode == 0
        assert "not scanned" in r_sep2.stderr

        # 6) Attached, bundled, and long `--file=-` spellings scan the heredoc too
        r_attached = _hook(clean, f"git commit -F- <<'MSG'\nfeat: {CONSUMER}\nMSG", home)
        assert r_attached.returncode == 2, r_attached.stderr
        r_bundled = _hook(clean, f"git commit -aF - <<'MSG'\nfeat: {CONSUMER}\nMSG", home)
        assert r_bundled.returncode == 2, r_bundled.stderr
        r_long = _hook(clean, f"git commit --file=- <<'MSG'\nfeat: {CONSUMER}\nMSG", home)
        assert r_long.returncode == 2, r_long.stderr

        # 7) Backslash line continuation before `-F -` and `-F <file>` is scanned
        r_cont_hd = _hook(clean, f"git commit -a \\\n  -F - <<'MSG'\nfeat: {CONSUMER}\nMSG", home)
        assert r_cont_hd.returncode == 2, f"continued -F - heredoc not blocked: {r_cont_hd.stderr}"
        msg_file = clean / "commit-msg.txt"
        msg_file.write_text(f"feat: {CONSUMER}\n", encoding="utf-8")
        r_cont_f = _hook(clean, f"git commit -a \\\n  -F {msg_file}", home)
        assert r_cont_f.returncode == 2, f"continued -F file not blocked: {r_cont_f.stderr}"
        msg_file.unlink()

        # 8) One-word, quoted-with-operator, and multi-line here-strings (`<<<`) are scanned
        r_hs_bare = _hook(clean, f"git commit -F - <<<{CONSUMER}", home)
        assert r_hs_bare.returncode == 2, f"bare here-string not blocked: {r_hs_bare.stderr}"
        r_hs_ops = _hook(clean, f'git commit -F - <<< "fix: a && b {CONSUMER}"', home)
        assert r_hs_ops.returncode == 2, f"quoted here-string with && not blocked: {r_hs_ops.stderr}"
        r_hs_ml = _hook(clean, f'git commit -F - <<< "subject\nbody {CONSUMER}"', home)
        assert r_hs_ml.returncode == 2, f"multiline here-string not blocked: {r_hs_ml.stderr}"

        # 9) Unterminated quote, $VAR, backticks, $'...', bare escapes, or mixed quotes emit not-scanned warning
        for hs_cmd in (
            'git commit -F - <<< "msg $SECRET"',
            'git commit -F - <<< "unterminated',
            "git commit -F - <<< $'a\\nb'",
            'git commit -F - <<< "msg `id`"',
            "git commit -F - <<< a\\ b",
            'git commit -F - <<< "abc"def',
            "git commit -F - <<< 'abc'def",
            'git commit -F - <<< fix:" tail"',
        ):
            r_warn = _hook(clean, hs_cmd, home)
            assert r_warn.returncode == 0 and "not scanned" in r_warn.stderr, hs_cmd

        # 10) Non-commit `-F` in another segment (`grep -F`) is ignored
        r_grep = _hook(clean, "git commit -m 'clean msg' && grep -F - <<'EOF'\n" + CONSUMER + "\nEOF", home)
        assert r_grep.returncode == 0, f"non-commit -F falsely blocked: {r_grep.stderr}"

        # 11) A push on the line AFTER a one-word here-string is NOT swallowed as a heredoc body
        r_after_hs = _hook(two_repos[0], "echo ok <<<word\ngit push origin main", home)
        assert r_after_hs.returncode == 2, f"push after <<< was swallowed: {r_after_hs.stderr}"

    def test_but_a_real_command_after_the_heredoc_still_counts(self, two_repos):
        dirty, _clean, home = two_repos
        cmd = "cat > t.py <<'XEOF'\nx = 1\nXEOF\ngit " + "push origin main"
        r = _hook(dirty, cmd, home)
        assert r.returncode == 2, r.stderr

    def test_a_command_on_the_heredoc_opening_line_still_counts(self, two_repos):
        """B-203. The opening line is a command line; only the body is text.

        The first version kept only what stood BEFORE `<<TAG`, so the push
        after `&&` on the same line was never seen — measured 2026-11-23.
        """
        dirty, _clean, home = two_repos
        cmd = "cat > t.txt <<'XEOF' && git " + "push origin main\nx = 1\nXEOF"
        r = _hook(dirty, cmd, home)
        assert r.returncode == 2, r.stderr

    def test_two_heredocs_on_one_line_are_two_bodies(self, two_repos):
        dirty, _clean, home = two_repos
        body_only = "cat <<A <<B\ngit " + "push a\nA\ngit " + "push b\nB\necho ok"
        assert _hook(dirty, body_only, home).returncode == 0
        after = "cat <<A <<B\na\nA\nb\nB\ngit " + "push origin main"
        assert _hook(dirty, after, home).returncode == 2

    def test_a_wrapper_word_does_not_hide_the_push(self, two_repos):
        """B-204. `command git …` runs the same git; it matched nothing."""
        dirty, _clean, home = two_repos
        r = _hook(dirty, "command git " + "push origin main", home)
        assert r.returncode == 2, r.stderr

    def test_a_local_commit_is_not_a_publication(self, two_repos):
        dirty, _clean, home = two_repos
        r = _hook(dirty, "git commit -m 'wip'", home)
        assert r.returncode == 0, r.stderr

    def test_a_local_tag_is_not_a_publication_either(self, two_repos):
        """B-70. A tag writes a ref into `.git` and reaches nobody.

        The direction is what makes this worth a test rather than a tidy-up: the
        gate blocked `git tag <name> HEAD && git filter-branch --msg-filter …`,
        which is the REPAIR for the findings it had just reported — and
        `release-safety.md` prescribes exactly that backup tag before a history
        rewrite. A guard standing in front of its own rule book's fix is how a
        guard earns its way into `--no-verify`.

        Scanned in the DIRTY repository deliberately: a clean one would pass for
        the wrong reason, and the assertion would hold with `tag` still in the
        pattern.
        """
        dirty, _clean, home = two_repos
        r = _hook(dirty, "git " + "tag leakscan-backup-x HEAD", home)
        assert r.returncode == 0, f"a local tag was refused: {r.stderr}"

    def test_but_pushing_tags_to_a_remote_still_is(self, two_repos):
        """The positive control, and it is not optional.

        Narrowing a safety gate is only allowed to remove a false block; if it
        also opened a hole, this is where it shows. Every route a tag has to a
        remote goes through `push`.
        """
        dirty, _clean, home = two_repos
        for cmd in ("git " + "push --tags",
                    "git " + "push origin v1.2.3",
                    "git " + "push origin refs/tags/v1.2.3"):
            r = _hook(dirty, cmd, home)
            assert r.returncode == 2, f"{cmd!r} was not scanned: {r.stderr}"


class TestARepositoryMayNameItself:
    """The gate ran inside one of the private projects and reported 893 findings
    of its own name. That is not a leak in any direction, and it would make the
    tool unusable exactly where somebody most needs to push."""

    def test_the_repositorys_own_directory_name_is_not_a_finding(
            self, tmp_path, monkeypatch):
        home = tmp_path / "home"
        cfg = home / ".config" / "set-core"
        cfg.mkdir(parents=True)
        (cfg / "projects.json").write_text(json.dumps(
            {"projects": {"acme-shop": {"path": "/somewhere/acme-shop"}}}))

        repo = tmp_path / "acme-shop"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        git("config", "user.email", "t@example.com", cwd=repo)
        git("config", "user.name", "t", cwd=repo)
        (repo / "README.md").write_text("acme-shop is this project\n")
        git("add", "-A", cwd=repo)
        git("commit", "-q", "-m", "init", cwd=repo)

        r = subprocess.run([sys.executable, str(SCANNER), "--tree"],
                           cwd=repo, capture_output=True, text=True,
                           env=dict(os.environ, HOME=str(home)))
        assert r.returncode == 0, r.stderr

    def test_but_a_DIFFERENT_projects_name_still_is(self, tmp_path):
        # The other half: the exclusion must not blind the check.
        home = tmp_path / "home"
        cfg = home / ".config" / "set-core"
        cfg.mkdir(parents=True)
        (cfg / "projects.json").write_text(json.dumps(
            {"projects": {"acme-shop": {"path": "/somewhere/acme-shop"},
                          "other-client": {"path": "/somewhere/other-client"}}}))

        repo = tmp_path / "acme-shop"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        git("config", "user.email", "t@example.com", cwd=repo)
        git("config", "user.name", "t", cwd=repo)
        (repo / "README.md").write_text("we borrowed this from other-client\n")
        git("add", "-A", cwd=repo)
        git("commit", "-q", "-m", "init", cwd=repo)

        r = subprocess.run([sys.executable, str(SCANNER), "--tree"],
                           cwd=repo, capture_output=True, text=True,
                           env=dict(os.environ, HOME=str(home)))
        assert r.returncode == 1
        assert "ot…nt (12 chars)" in r.stderr, r.stderr


# ─── the env-marker category and the commit gate ─────────────────────
# Identity for these fixtures is FICTIONAL on purpose, and derived from the
# fixture repository's own git config rather than from this machine: a test
# file carrying the real user's name is exactly what the gate must refuse at
# commit time — the measurement sitting inside the corpus it measures, again.

@pytest.fixture
def identity_repo(tmp_path):
    """A repo whose git identity is a fictional name with real token shape."""
    r = tmp_path / "proj"
    r.mkdir()
    git("init", "-q", cwd=r)
    git("config", "user.email", "ada.lovelace@example.com", cwd=r)
    git("config", "user.name", "Ada Lovelace", cwd=r)
    return r


def stage(repo, name, body):
    (repo / name).write_text(body)
    git("add", name, cwd=repo)


def run_scan(repo, *args, allow=None, login=None):
    """Run the scanner with a redirected HOME and an EMPTY registry, so the
    env-marker assertions answer only for the env-marker machinery. `login` sets the
    login name the scanner resolves (a short machine token)."""
    home = repo.parent / "home"
    cfg = home / ".config" / "set-core"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "projects.json").write_text(json.dumps({"projects": {}}))
    if allow is not None:
        (cfg / "leakscan-allow.txt").write_text(allow)
    return subprocess.run([sys.executable, str(SCANNER), *args],
                          cwd=repo, capture_output=True, text=True,
                          env=dict(os.environ, HOME=str(home),
                                   **({"LOGNAME": login, "USER": login} if login else {})))


class TestDeclaredBuildOutput:
    """B-206: a minifier's identifier equal to a machine name token.

    Nothing is exempt by default. The owner of the machine declares build output in the
    allow file (`generated:<glob>`), and only the env-marker CONTENT category skips it.
    """

    BUNDLE = "web/dist/assets/index-B5J0vsfq.js"
    #: The machine's login name in these tests: two letters, the length a minifier hands out.
    LOGIN = "zq"
    MINIFIED = "var a=1;function zq(e){return e+a}export{zq as x};\n"
    #: A bundle that carries a LONG machine token (the surname of the fixture identity).
    BAKED_IN = "var a=1;function f(e){return e+a}var who=\"built by lovelace\";export{f as x};\n"
    DECLARED = "generated:web/dist/assets/*.js\n"

    def _scan(self, repo, *args, allow=None):
        return run_scan(repo, *args, allow=allow, login=self.LOGIN)

    def test_a_long_machine_token_in_a_declared_bundle_still_blocks(self, identity_repo):
        """Wrong pattern (the first version, found by a review on 2026-12-06): a declared
        file skipped the WHOLE env-marker category, so a bundle with the owner's surname
        baked in committed. Only the short tokens a minifier can produce are exempt."""
        self._bundle(identity_repo, body=self.BAKED_IN)
        r = self._scan(identity_repo, "--staged", allow=self.DECLARED)
        assert r.returncode == 1, r.stderr
        assert "env-marker (1)" in r.stderr

    def test_a_long_machine_token_in_a_declared_bundle_blocks_in_the_range_scan(self, identity_repo):
        stage(identity_repo, "a.md", "start\n")
        git("commit", "-q", "-m", "start", cwd=identity_repo)
        self._bundle(identity_repo, body="var a=1;\n")
        git("commit", "-q", "-m", "bundle", cwd=identity_repo)
        self._bundle(identity_repo, body=self.BAKED_IN)
        git("commit", "-q", "-m", "bundle again", cwd=identity_repo)
        r = self._scan(identity_repo, "--range", "HEAD~1..HEAD", allow=self.DECLARED)
        assert r.returncode == 1, r.stderr
        assert "env-marker (1)" in r.stderr

    def _bundle(self, repo, body=None, name=None):
        path = repo / (name or self.BUNDLE)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body or self.MINIFIED)
        git("add", name or self.BUNDLE, cwd=repo)

    def test_without_a_declaration_the_bundle_still_blocks(self, identity_repo):
        self._bundle(identity_repo)
        r = self._scan(identity_repo, "--staged")
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr

    def test_a_declared_bundle_commits_and_the_exemption_is_announced(self, identity_repo):
        self._bundle(identity_repo)
        r = self._scan(identity_repo, "--staged", "--quiet", allow=self.DECLARED)
        assert r.returncode == 0, r.stderr
        assert "not applied to 1 declared build file" in r.stderr

    def test_the_same_token_in_a_hand_written_file_still_blocks(self, identity_repo):
        self._bundle(identity_repo)
        stage(identity_repo, "helper.js", self.MINIFIED)
        r = self._scan(identity_repo, "--staged", allow=self.DECLARED)
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr and "helper.js" in r.stderr

    def test_a_star_does_not_cross_a_directory(self, identity_repo):
        """`web/*.js` declares the files directly in web/, not the source tree under it."""
        self._bundle(identity_repo, name="web/src/lib/helper.js")
        r = self._scan(identity_repo, "--staged", allow="generated:web/*.js\n")
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr
        deeper = self._scan(identity_repo, "--staged", allow="generated:web/dist/assets/*.js\n")
        assert deeper.returncode == 1, deeper.stderr

    def test_a_changed_line_of_a_tracked_bundle_is_exempt_too(self, identity_repo):
        self._bundle(identity_repo, body="var a=1;\n")
        git("commit", "-q", "-m", "bundle", cwd=identity_repo)
        self._bundle(identity_repo)
        blocked = self._scan(identity_repo, "--staged")
        assert blocked.returncode == 1 and "env-marker" in blocked.stderr
        r = self._scan(identity_repo, "--staged", allow=self.DECLARED)
        assert r.returncode == 0, r.stderr

    def test_every_other_category_still_reads_a_declared_bundle(self, identity_repo):
        # Built by concatenation: this file must not carry a key shape of its own.
        key = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
        self._bundle(identity_repo, body=f'var k="{key}";function zq(){{}}\n')
        r = self._scan(identity_repo, "--staged", allow=self.DECLARED)
        assert r.returncode == 1, r.stderr
        assert "secret" in r.stderr and "env-marker (" not in r.stderr

    def test_the_range_scan_honours_the_declaration(self, identity_repo):
        stage(identity_repo, "a.md", "start\n")
        git("commit", "-q", "-m", "start", cwd=identity_repo)
        self._bundle(identity_repo)
        git("commit", "-q", "-m", "bundle", cwd=identity_repo)
        blocked = self._scan(identity_repo, "--range", "HEAD~1..HEAD")
        assert blocked.returncode == 1 and "env-marker (1)" in blocked.stderr, blocked.stderr
        r = self._scan(identity_repo, "--range", "HEAD~1..HEAD", allow=self.DECLARED)
        assert r.returncode == 0, r.stderr
        assert "env-marker (" not in r.stderr
        assert "under web/dist/assets/*.js" in r.stderr

    @pytest.mark.parametrize("line", [
        "generated:*", "generated:*.js", "generated:**/*.js", "generated:web/dist/assets/*",
        "generated:web/dist/assets/*.md", "generated:web/dist/assets/*.map", "generated:../x/*.js", "generated:/abs/dist/*.js",
        "generated:"])
    def test_a_declaration_wider_than_build_output_is_ignored_and_said(self, identity_repo, line):
        self._bundle(identity_repo)
        r = self._scan(identity_repo, "--staged", allow=line + "\n")
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr
        assert "allow line(s) ignored" in r.stderr

    def test_the_file_name_check_still_reads_a_declared_path(self, identity_repo):
        name = "web/dist/assets/lovelace-B5J0vsfq.js"
        self._bundle(identity_repo, body="var a=1;\n", name=name)
        r = self._scan(identity_repo, "--staged", allow=self.DECLARED)
        assert r.returncode == 1, r.stderr
        assert "env-marker:filename" in r.stderr


class TestEnvMarkersResolveAtRunTime:
    def test_a_name_with_diacritics_is_still_found(self, tmp_path):
        repo = tmp_path / "proj"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        git("config", "user.email", "iron@test.io", cwd=repo)
        git("config", "user.name", "Írón Teszt", cwd=repo)
        stage(repo, "a.md", "plain text about Írón Teszt\n")
        r = run_scan(repo, "--staged")
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr

    def test_the_account_handle_in_a_url_is_not_the_prose_name(
            self, identity_repo):
        # The word boundary is the rule, and it is stated, not accidental: the
        # tree legitimately carries the author's PUBLIC handle inside clone
        # URLs — one unbroken word — while prose uses of the name must fire.
        stage(identity_repo, "a.md",
              "clone https://github.com/adalovelace/set-core.git\n")
        r = run_scan(identity_repo, "--staged")
        assert r.returncode == 0, r.stderr

    def test_but_the_prose_name_still_fires(self, identity_repo):
        stage(identity_repo, "a.md", "as Ada Lovelace noted\n")
        r = run_scan(identity_repo, "--staged")
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr

    def test_a_stoplisted_identity_token_does_not_fire(self, tmp_path):
        repo = tmp_path / "proj"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        git("config", "user.email", "test.admin@example.com", cwd=repo)
        git("config", "user.name", "Test Admin", cwd=repo)
        stage(repo, "a.md", "Test Admin wrote the test docs\n")
        r = run_scan(repo, "--staged")
        assert r.returncode == 0, r.stderr

    def test_the_username_and_hostname_fire(self, tmp_path):
        # The real login name and hostname are env-specific whatever the git
        # config says — resolved from the machine, not the repository.
        repo = tmp_path / "proj"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        git("config", "user.email", "n@example.com", cwd=repo)
        git("config", "user.name", "n", cwd=repo)
        candidates = [getpass.getuser(),
                      socket.gethostname(), socket.gethostname().split(".")[0]]
        marker = next((c for c in candidates
                       if len(c) >= 2 and c.lower() not in
                       {"user", "admin", "test", "main", "local", "home",
                        "host", "dev", "git", "root", "info", "mail",
                        "gmail", "example", "com", "org", "net"}), None)
        assert marker, "this machine offers no usable identity to test with"
        stage(repo, "a.md", f"configured for {marker} on this box\n")
        r = run_scan(repo, "--staged")
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr

    def test_the_repositorys_own_tokens_are_suppressed(self, tmp_path):
        repo = tmp_path / "lovelace"
        repo.mkdir()
        git("init", "-q", cwd=repo)
        git("config", "user.email", "ada@lovelace.io", cwd=repo)
        git("config", "user.name", "Ada", cwd=repo)
        stage(repo, "a.md", "lovelace is this project\n")
        r = run_scan(repo, "--staged")
        assert r.returncode == 0, r.stderr


class TestDeliberateExceptionsAreRecorded:
    def test_a_literal_allow_entry_suppresses_its_line_only(
            self, identity_repo):
        stage(identity_repo, "a.md", "noted by Ada Lovelace\na clean line\n")
        r = run_scan(identity_repo, "--staged", allow="literal:ada lovelace\n")
        assert r.returncode == 0, r.stderr

    def test_the_exception_is_line_local_not_blanket(self, identity_repo):
        stage(identity_repo, "a.md", "nothing to see\nnoted by Ada Lovelace\n")
        r = run_scan(identity_repo, "--staged", allow="literal:a clean line\n")
        assert r.returncode == 1, "an unrelated literal opened the gate"
        assert "env-marker" in r.stderr

    def test_a_literal_is_seen_next_to_a_match_deep_in_a_long_line(
            self, identity_repo):
        # B-315: the allow literal was matched only against the line's first
        # 160 characters, so a one-line bundle carrying an allowed name past
        # that point failed although the entry was written for it.
        stage(identity_repo, "bundle.json",
              '{"pad": "' + "x" * 600 + '", "by": "Ada Lovelace"}\n')
        r = run_scan(identity_repo, "--staged", allow="literal:ada lovelace\n")
        assert r.returncode == 0, r.stderr

    def test_on_a_long_line_a_far_away_literal_does_not_silence(
            self, identity_repo):
        # The window stays line-LOCAL: an allowed phrase thousands of
        # characters away from the match does not open the gate.
        stage(identity_repo, "bundle.json",
              '{"note": "a clean line", "pad": "' + "x" * 1500
              + '", "by": "Ada Lovelace"}\n')
        r = run_scan(identity_repo, "--staged", allow="literal:a clean line\n")
        assert r.returncode == 1, "a literal far from the match opened the gate"
        assert "env-marker" in r.stderr


class TestAGapInTheEnvironmentIsAnnounced:
    def test_unset_git_identity_is_a_loud_partial_blindness_not_a_clean(
            self, tmp_path, monkeypatch):
        # a run image may name an identity system-wide
        monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
        repo = tmp_path / "proj"
        repo.mkdir()
        git("init", "-q", cwd=repo)          # no user.email / user.name set
        stage(repo, "a.md", "key: sk-ant-api03-" + "A" * 24 + "\n")
        r = run_scan(repo, "--staged")
        assert r.returncode == 1
        assert "partially blind" in r.stderr, r.stderr
        assert "secret" in r.stderr, "the checks that COULD run went silent"


class TestTheCommitGateMeasuresAddedLines:
    def test_a_new_file_carrying_the_hostname_is_refused(self, identity_repo):
        host = socket.gethostname().split(".")[0]
        stage(identity_repo, "a.md", f"server {host} internal\n")
        r = run_scan(identity_repo, "--staged")
        assert r.returncode == 1, r.stderr

    def test_preexisting_contamination_beside_a_clean_edit_does_not_block(
            self, identity_repo):
        commit(identity_repo, "a.md", "as Ada Lovelace noted long ago\n",
               msg="seed")
        stage(identity_repo, "a.md",
              "as Ada Lovelace noted long ago\nan unrelated clean line\n")
        r = run_scan(identity_repo, "--staged")
        assert r.returncode == 0, r.stderr

    def test_an_added_leaking_line_blocks_at_its_own_line(
            self, identity_repo):
        commit(identity_repo, "a.md", "clean seed line\n", msg="seed")
        stage(identity_repo, "a.md", "clean seed line\nadded by Ada Lovelace\n")
        r = run_scan(identity_repo, "--staged")
        assert r.returncode == 1, r.stderr
        assert "a.md:2" in r.stderr, r.stderr

    def test_visibility_is_not_consulted_at_commit(self, identity_repo):
        # A commit is history whoever can see the remote. The JSON reports the
        # decision so the block is distinguishable from a public-remote block.
        host = socket.gethostname().split(".")[0]
        stage(identity_repo, "a.md", f"host {host}\n")
        r = run_scan(identity_repo, "--staged", "--json")
        payload = json.loads(r.stdout)
        assert payload["visibility"].startswith("not consulted")
        assert payload["blocking"], "nothing blocked"


class TestTheCommitMessageGate:
    def test_a_message_naming_the_user_is_refused(self, identity_repo):
        msg = identity_repo / "msg.txt"
        msg.write_text("fix thanks to Ada Lovelace\n")
        r = run_scan(identity_repo, "--message", str(msg))
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr

    def test_a_credential_in_a_message_is_refused(self, identity_repo):
        msg = identity_repo / "msg.txt"
        msg.write_text("key: sk-ant-api03-" + "A" * 24 + "\n")
        r = run_scan(identity_repo, "--message", str(msg))
        assert r.returncode == 1
        assert "secret" in r.stderr

    def test_a_clean_message_passes(self, identity_repo):
        msg = identity_repo / "msg.txt"
        msg.write_text("fix: the tray ignored the release filter\n")
        r = run_scan(identity_repo, "--message", str(msg))
        assert r.returncode == 0, r.stderr


class TestRangeModeKeepsThePublicationPolicy:
    def _with_upstream(self, repo, ref):
        """Point the CURRENT branch's upstream at a local 'remote' ref.

        The branch name is read, not assumed: `git init`'s default is the
        machine's configuration, and `branch.main.*` config on a branch named
        `master` configures a branch nobody is on.
        """
        head = git("rev-parse", "--abbrev-ref", "HEAD", cwd=repo).stdout.strip()
        git("update-ref", f"refs/remotes/origin/{head}", ref, cwd=repo)
        # A remote-tracking ref alone is not enough: @{u} resolves only when
        # the remote itself is configured, so git can validate the mapping.
        git("config", "remote.origin.url", str(repo.parent / "no-such-remote"),
            cwd=repo)
        git("config", "remote.origin.fetch",
            "+refs/heads/*:refs/remotes/origin/*", cwd=repo)
        git("config", f"branch.{head}.remote", "origin", cwd=repo)
        git("config", f"branch.{head}.merge", f"refs/heads/{head}", cwd=repo)

    def test_old_contamination_does_not_block_a_clean_push(
            self, identity_repo):
        commit(identity_repo, "a.md", "as Ada Lovelace noted\n", msg="old")
        commit(identity_repo, "b.md", "a clean new file\n", msg="new")
        self._with_upstream(identity_repo, "HEAD~1")   # range = b.md only
        r = run_scan(identity_repo)
        assert r.returncode == 0, r.stderr

    def test_but_a_range_that_adds_the_name_still_reports(
            self, identity_repo):
        commit(identity_repo, "a.md", "clean\n", msg="seed")
        commit(identity_repo, "b.md", "clean too\n", msg="mid")
        self._with_upstream(identity_repo, "HEAD~1")   # range = mid..HEAD
        commit(identity_repo, "c.md", "noted by Ada Lovelace\n", msg="new")
        r = run_scan(identity_repo)
        assert r.returncode == 1, r.stderr
        assert "env-marker" in r.stderr


class TestTheInstaller:
    def test_fresh_repo_gets_all_three_hooks_then_reports_in_place(
            self, identity_repo):
        r1 = run_scan(identity_repo, "--install-hooks")
        assert r1.returncode == 0, r1.stderr
        hooks = identity_repo / ".git" / "hooks"
        for name in ("pre-commit", "commit-msg", "pre-push"):
            p = hooks / name
            assert p.exists(), name
            assert os.access(p, os.X_OK), f"{name} not executable"
            first = p.read_text(encoding="utf-8").splitlines()[0]
            assert first == "#!/usr/bin/env bash"
        r2 = run_scan(identity_repo, "--install-hooks")
        assert "in place" in r2.stdout
        assert "wrote" not in r2.stdout, "a re-run must not rewrite"

    def test_a_hand_written_hook_is_never_touched(self, identity_repo):
        hooks = identity_repo / ".git" / "hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        (hooks / "pre-commit").write_text("#!/bin/sh\necho mine\n")
        r = run_scan(identity_repo, "--install-hooks")
        assert r.returncode == 0
        assert "LEFT UNTOUCHED" in r.stdout
        assert (hooks / "pre-commit").read_text() == "#!/bin/sh\necho mine\n"


class TestTheHookBindsCommits:
    """The PreToolUse gate's commit branch — the half that binds an agent even
    if it reaches for --no-verify or core.hooksPath."""

    @pytest.fixture
    def commit_repos(self, tmp_path):
        """A repo with fictional identity; nothing staged, one commit in."""
        r = tmp_path / "proj"
        r.mkdir()
        git("init", "-q", cwd=r)
        git("config", "user.email", "ada.lovelace@example.com", cwd=r)
        git("config", "user.name", "Ada Lovelace", cwd=r)
        (r / "a.md").write_text("clean\n")
        git("add", "-A", cwd=r)
        git("commit", "-q", "-m", "seed", cwd=r)
        home = tmp_path / "home"
        cfg = home / ".config" / "set-core"
        cfg.mkdir(parents=True)
        (cfg / "projects.json").write_text(json.dumps({"projects": {}}))
        return r, home

    def test_a_leaking_message_is_blocked_before_git_runs(
            self, commit_repos):
        repo, home = commit_repos
        r = _hook(repo, "git commit -m 'noted by Ada Lovelace'", home)
        assert r.returncode == 2, r.stdout + r.stderr

    def test_leaking_staged_content_is_blocked(self, commit_repos):
        repo, home = commit_repos
        (repo / "b.md").write_text(f"server {socket.gethostname()} \n")
        git("add", "b.md", cwd=repo)
        r = _hook(repo, "git commit -m 'wip'", home)
        assert r.returncode == 2, r.stdout + r.stderr

    def test_a_config_override_form_is_still_a_commit(self, commit_repos):
        # `git -c core.hooksPath=/dev/null commit` walked past the first
        # version of PUBLISH_RX and created the commit this gate exists to
        # refuse — measured live on 2026-09-08. The two-token `-c`/`-C`
        # option forms must gate like plain `git commit` does.
        repo, home = commit_repos
        (repo / "b.md").write_text(f"server {socket.gethostname()} \n")
        git("add", "b.md", cwd=repo)
        r = _hook(
            repo, "git -c core.hooksPath=/dev/null commit -m 'wip'", home)
        assert r.returncode == 2, r.stdout + r.stderr

    def test_a_cd_prefix_is_not_the_finding(self, commit_repos):
        # The whole command string is never scanned: a `cd /home/<user>/...`
        # prefix in a compound command must not become the finding.
        repo, home = commit_repos
        r = _hook(
            repo,
            f"cd /home/{getpass.getuser()}/no-such-dir 2>/dev/null; "
            f"git commit -m 'clean message'",
            home)
        assert r.returncode == 0, r.stdout + r.stderr

    def test_a_heredoc_writing_about_committing_is_not_a_commit(
            self, commit_repos):
        repo, home = commit_repos
        cmd = "cat > t.py <<'XEOF'\nrun('git commit -m x')\nXEOF"
        r = _hook(repo, cmd, home)
        assert r.returncode == 0, r.stdout + r.stderr

    def test_a_clean_commit_passes(self, commit_repos):
        repo, home = commit_repos
        r = _hook(repo, "git commit -m 'clean message'", home)
        assert r.returncode == 0, r.stdout + r.stderr


class TestPublishRxSeesEveryCommitShape:
    """Regex-level, because the failure mode is 'the hook never ran at all' —
    a dead end-to-end assertion (rc 0 with no output) looks identical to the
    bypass it was meant to catch."""

    @staticmethod
    def _mod():
        from importlib.machinery import SourceFileLoader
        return SourceFileLoader("hook_mod", str(HOOK)).load_module()

    def test_the_two_token_option_forms_match(self):
        rx = self._mod().PUBLISH_RX
        assert rx.search("git -c core.hooksPath=/dev/null commit -m x")
        assert rx.search("git -c commit.gpgsign=false commit -m x")
        assert rx.search("git -C /somewhere push origin main")

    def test_the_single_token_forms_still_match(self):
        rx = self._mod().PUBLISH_RX
        assert rx.search("git push origin main")
        assert rx.search("git --no-verify commit -m x")
        assert rx.search("cd /x && git push")

    def test_wrapped_and_spelled_forms_match(self):
        """B-204, at the regex: each form runs git itself."""
        mod = self._mod()
        for cmd in ("command git commit -m x", "exec git push", "env -i git push",
                    "nice -n 5 git commit -m x", "sudo -u me git push",
                    "/usr/bin/git push", "\\git push", "bash -c 'git push'",
                    "eval \"git commit -m x\"", "(cd x && git push)",
                    "x=$(git commit -m y)", "FOO=1 command git push"):
            assert mod.PUBLISH_RX.search(mod.strip_heredocs(cmd)), cmd

    def test_prose_and_neighbours_still_do_not_match(self):
        mod = self._mod()
        for cmd in ("grep -rn 'git commit' .", "ls /tmp/git commit",
                    "git commit-tree abc", "git pushx", "echo \"git push\""):
            assert not mod.PUBLISH_RX.search(mod.strip_heredocs(cmd)), cmd

    def test_non_publishing_git_commands_do_not_match(self):
        rx = self._mod().PUBLISH_RX
        assert not rx.search("git status")
        assert not rx.search("git log --oneline")
        assert not rx.search("echo 'git push later'")


class TestASyntheticPhoneNumberIsNotSomebodysNumber:
    """101 of 101 phone findings across two public repos were E.164 examples and
    demo data. A gate wrong that often is a gate nobody reads — and it loses the
    one real number it exists to find."""

    # Every fixture below is ASSEMBLED FROM PARTS rather than written out.
    # A literal phone number in this file is a phone number in the repository,
    # and the gate — correctly — refused a push because of the first version of
    # these very tests. The measurement sitting inside the corpus it measures,
    # for the third time in one day; the cheap answer is not to write the shape.
    @staticmethod
    def _n(*parts):
        return "".join(parts)

    def _mod(self):
        from importlib.machinery import SourceFileLoader
        return SourceFileLoader("leakscan_mod", str(SCANNER)).load_module()

    def test_placeholders_are_recognised(self):
        mod = self._mod()
        cases = [
            self._n("3630", "123", "4567"),   # an ascending run
            self._n("3630", "100", "0001"),   # four of a kind
            self._n("3630", "555", "1234"),   # reserved-for-fiction prefix
            self._n("3630", "111", "2222"),   # four of a kind, mid-number
        ]
        for digits in cases:
            assert mod._looks_synthetic(digits), digits

    def test_an_ordinary_number_is_not(self):
        mod = self._mod()
        cases = [
            self._n("3620", "938", "4176"),
            self._n("3620", "473", "8291"),
        ]
        for digits in cases:
            assert not mod._looks_synthetic(digits), digits


def _hook_env(home):
    """The installed hook calls `set-leakscan` by name: put the scanner under test
    first on PATH, or the hook tests measure whatever this machine has installed."""
    return dict(os.environ, HOME=str(home),
                PATH=f"{SCANNER.parent}{os.pathsep}{os.environ.get('PATH', '')}")


class TestThePushGateScansWhatThePushPublishes:
    """Two holes measured on 2026-09-08, both failing in the publish direction:

    the pre-push hook derived its range from @{u}, which is unset exactly on
    the FIRST push of a branch — the push that carries every commit — so a
    leaking HEAD pushed unscanned; and an unresolvable range (a stale remote
    ref, a typo) made `git diff` fail into an empty stdout, which reported
    clean. The instrument hit the wall it was built to measure and returned
    a zero, twice in one gate.
    """

    ZEROS = "0" * 40

    @pytest.fixture
    def push_repo(self, tmp_path):
        """A clone with fictional identity, a real origin to merge-base
        against, and the installer's hooks in place."""
        origin = tmp_path / "origin"
        origin.mkdir()
        git("init", "-q", "-b", "main", cwd=origin)
        git("config", "user.email", "ada.lovelace@example.com", cwd=origin)
        git("config", "user.name", "Ada Lovelace", cwd=origin)
        (origin / "seed.md").write_text("seed\n")
        git("add", "-A", cwd=origin)
        git("commit", "-q", "-m", "seed", cwd=origin)

        clone = tmp_path / "clone"
        git("clone", "-q", str(origin), str(clone), cwd=tmp_path)
        git("config", "user.email", "ada.lovelace@example.com", cwd=clone)
        git("config", "user.name", "Ada Lovelace", cwd=clone)
        r = run_scan(clone, "--install-hooks")
        assert r.returncode == 0, r.stderr
        return clone

    def _pre_push(self, repo, *lines):
        home = repo.parent / "home"
        return subprocess.run(
            [str(repo / ".git" / "hooks" / "pre-push")],
            cwd=repo, input="".join(line + "\n" for line in lines),
            capture_output=True, text=True,
            env=_hook_env(home))

    def _commit(self, repo, name, body, msg):
        # The hook bypass is deliberate, not a workaround being smuggled in:
        # these tests exercise the PRE-PUSH gate, and the installed pre-commit
        # gate refusing the setup commit is the other gate doing its job.
        (repo / name).write_text(body)
        git("add", name, cwd=repo)
        git("-c", "core.hooksPath=/dev/null", "commit", "-q", "-m", msg,
            cwd=repo)

    def test_the_first_push_of_a_new_branch_is_scanned(self, push_repo):
        # rsha all zeros and no upstream: the old derivation produced
        # HEAD..HEAD here and scanned nothing while everything was publishing.
        git("checkout", "-q", "-b", "feature", cwd=push_repo)
        self._commit(push_repo, "leak.md", "noted by Ada Lovelace\n", msg="add")
        lsha = git("rev-parse", "HEAD", cwd=push_repo).stdout.strip()
        r = self._pre_push(
            push_repo,
            f"refs/heads/feature {lsha} refs/heads/feature {self.ZEROS}")
        assert r.returncode == 1, r.stdout + r.stderr
        assert "env-marker" in r.stderr

    def test_a_new_branch_with_no_common_history_scans_every_commit(
            self, identity_repo):
        # No ref of the target remote to take a base from: the range starts at
        # the empty tree, so the env-marker category has the whole history to
        # measure instead of being blind.
        r = run_scan(identity_repo, "--install-hooks")
        assert r.returncode == 0, r.stderr
        self._commit(identity_repo, "leak.md", "as Ada Lovelace noted\n",
                     msg="add")
        lsha = git("rev-parse", "HEAD", cwd=identity_repo).stdout.strip()
        r = self._pre_push(
            identity_repo,
            f"refs/heads/main {lsha} refs/heads/main {self.ZEROS}")
        assert r.returncode == 1, r.stdout + r.stderr
        assert "env-marker" in r.stderr

    def test_another_remotes_history_is_not_the_base_for_a_new_target(self, push_repo):
        # The leak is already on origin; the push goes to a second remote that
        # has none of it. Taking origin's ref as base scanned 0 files.
        self._commit(push_repo, "leak.md", "noted by Ada Lovelace\n", msg="add")
        # what a push to origin leaves behind (origin here is non-bare and refuses one)
        git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=push_repo)
        lsha = git("rev-parse", "HEAD", cwd=push_repo).stdout.strip()
        r = subprocess.run(
            [str(push_repo / ".git" / "hooks" / "pre-push"), "mirror", PUBLIC_URL],
            cwd=push_repo, input=f"refs/heads/main {lsha} refs/heads/main {self.ZEROS}\n",
            capture_output=True, text=True,
            env=_hook_env(push_repo.parent / "home"))
        assert r.returncode == 1, r.stdout + r.stderr
        assert "env-marker" in r.stderr

    def test_the_pushed_commit_is_read_not_the_working_tree(self, push_repo):
        rsha = git("rev-parse", "HEAD", cwd=push_repo).stdout.strip()
        self._commit(push_repo, "k.md", "key: " + FAKE_TOKEN + "\n", msg="add")
        lsha = git("rev-parse", "HEAD", cwd=push_repo).stdout.strip()
        (push_repo / "k.md").write_text("clean\n")
        r = self._pre_push(push_repo, f"refs/heads/main {lsha} refs/heads/main {rsha}")
        assert r.returncode == 1, r.stdout + r.stderr
        assert "secret:github" in r.stderr

    def test_an_ordinary_push_keeps_its_exact_range(self, push_repo):
        self._commit(push_repo, "leak.md", "noted by Ada Lovelace\n", msg="add")
        lsha = git("rev-parse", "HEAD", cwd=push_repo).stdout.strip()
        rsha = git("rev-parse", "@{u}", cwd=push_repo).stdout.strip()
        r = self._pre_push(
            push_repo, f"refs/heads/main {lsha} refs/heads/main {rsha}")
        assert r.returncode == 1, r.stdout + r.stderr

    def test_a_clean_push_still_passes(self, push_repo):
        self._commit(push_repo, "ok.md", "a clean line\n", msg="add")
        lsha = git("rev-parse", "HEAD", cwd=push_repo).stdout.strip()
        rsha = git("rev-parse", "@{u}", cwd=push_repo).stdout.strip()
        r = self._pre_push(
            push_repo, f"refs/heads/main {lsha} refs/heads/main {rsha}")
        assert r.returncode == 0, r.stdout + r.stderr

    def test_a_push_that_only_deletes_publishes_nothing(self, push_repo):
        r = self._pre_push(
            push_repo,
            f"refs/heads/gone {self.ZEROS} refs/heads/gone "
            f"{git('rev-parse', 'HEAD', cwd=push_repo).stdout.strip()}")
        assert r.returncode == 0, r.stdout + r.stderr

    def test_an_unresolvable_range_refuses_blind(self, identity_repo):
        # A stale remote ref or a typo made `git diff` fail into an empty
        # stdout, which the old code reported as a clean, zero-file scan.
        r = run_scan(identity_repo, "--range", "refs/heads/nope..HEAD")
        assert r.returncode == 2, r.stdout + r.stderr
        assert "refus" in r.stderr.lower(), r.stderr

    def test_an_empty_but_valid_range_is_still_clean(self, identity_repo):
        # The refusal is for a range that cannot RESOLVE, not for one that
        # resolves to nothing — a no-op push publishes nothing.
        commit(identity_repo, "ok.md", "clean\n", msg="seed")
        r = run_scan(identity_repo, "--range", "HEAD..HEAD")
        assert r.returncode == 0, r.stderr


# ─── the private deny-list, the public-only classes, masked output ───────
# 2026-10-18: every confirmed leak in the public repos passed the tree scan
# clean. Every name below is FICTIONAL, and the shapes the gate itself blocks
# (a licence id, a price) are assembled from parts, so this file does not
# trip the gate it tests.

DENY_A = "globex-corp"              # stands in for a client name
DENY_B = "initech"                  # stands in for a second one
FAKE_LICENCE = "L-" + "QX7" + "Z9K2"
FAKE_PRICE = "12" + " 500 " + "Ft"


def _gate_home(tmp_path, *, deny=None, allow=None, projects=None, vis=None):
    home = tmp_path / "home"
    cfg = home / ".config" / "set-core"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "projects.json").write_text(json.dumps({"projects": projects or {}}))
    if deny is not None:
        (cfg / "leakscan-deny.txt").write_text(deny, encoding="utf-8")
    if allow is not None:
        (cfg / "leakscan-allow.txt").write_text(allow, encoding="utf-8")
    if vis is not None:
        import time
        cache = home / ".cache" / "set-core"
        cache.mkdir(parents=True, exist_ok=True)
        # a bare verdict means "measured just now"; a dict is written as given
        fresh = {u: (v if isinstance(v, dict) else {"v": v, "t": time.time()}) for u, v in vis.items()}
        (cache / "leakscan-visibility.json").write_text(json.dumps(fresh))
    return home


def _scan(repo, home, *args):
    return subprocess.run([sys.executable, str(SCANNER), *args],
                          cwd=repo, capture_output=True, text=True,
                          env=dict(os.environ, HOME=str(home)))


PRIVATE_URL = "https://github.com/example/fictional-private.git"
PUBLIC_URL = "https://github.com/example/fictional-public.git"


def _set_remote(repo, url):
    git("remote", "add", "origin", url, cwd=repo)


class TestTheDenyList:
    def test_a_deny_term_in_content_blocks(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"# private\n{DENY_A}\n")
        commit(repo, "notes.md", f"lessons from {DENY_A} go here\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "deny-term" in r.stderr

    def test_a_missing_deny_list_is_no_terms_and_no_error(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        commit(repo, "notes.md", f"lessons from {DENY_A} go here\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr
        assert "deny" not in r.stderr.lower(), r.stderr

    def test_matching_is_folded_and_case_insensitive(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "notes.md", "the Ínitech team said so\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "deny-term" in r.stderr

    def test_an_underscore_identifier_is_caught(self, repo, tmp_path):
        # `\b` counts `_` as a word character; `_INITECH_DIGEST` walked past it.
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "t.py", "_INITECH_DIGEST = 1\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr

    def test_but_a_longer_word_is_not(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "t.md", "initechnology is a different word\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr

    def test_a_regex_entry_and_its_exception(self, repo, tmp_path):
        # The LAN-address shape with a documented example allowed.
        home = _gate_home(tmp_path,
                          deny=r"re:\b10\.77\.(?!1\.50\b)\d{1,3}\.\d{1,3}\b" + "\n")
        commit(repo, "ok.md", "connect to 10.77.1.50 in the example\n")
        assert _scan(repo, home, "--tree").returncode == 0
        commit(repo, "bad.md", "the box sits at 10.77.3.14\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "bad.md:1" in r.stderr

    def test_a_broken_regex_is_announced_not_dropped(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny="re:([unclosed\n")
        commit(repo, "ok.md", "clean\n")
        r = _scan(repo, home, "--tree")
        assert "does not compile" in r.stderr, r.stderr

    def test_the_deny_list_wins_over_a_plain_allow_entry(self, repo, tmp_path):
        # The owner's own company names are allowlisted as slugs; listing one
        # in the deny-list must make it fire in a public repo again.
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n", allow=f"{DENY_A}\n")
        commit(repo, "notes.md", f"see {DENY_A}\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "deny-term" in r.stderr

    def test_a_literal_allow_entry_still_silences_its_line(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n",
                          allow=f"literal:{DENY_A} is fictional\n")
        commit(repo, "notes.md", f"{DENY_A} is fictional\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr

    def test_a_deny_term_in_a_commit_message_is_found(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "x.md", "clean\n", msg=f"fix: what {DENY_B} reported")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "deny-term:commit-message" in r.stderr

    def test_a_deny_term_in_a_file_name_is_found_and_masked(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        commit(repo, f"{DENY_A}-notes.md", "clean\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "deny-term:filename" in r.stderr
        assert DENY_A not in r.stderr.replace(str(home), ""), r.stderr

    def test_a_range_that_deletes_a_deny_named_file_is_the_repair(self, repo, tmp_path):
        # Measured 2026-11-24: untracking a generated file whose path carried a
        # deny term left the push blocked on the DELETION itself — the one
        # change that takes the name out of the tree.
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        commit(repo, f"{DENY_A}-notes.md", "clean\n", msg="seed")
        base = git("rev-parse", "HEAD", cwd=repo).stdout.strip()
        git("rm", "-q", f"{DENY_A}-notes.md", cwd=repo)
        git("commit", "-q", "-m", "untrack", cwd=repo)
        r = _scan(repo, home, "--range", f"{base}..HEAD")
        assert r.returncode == 0, r.stderr
        assert "deny-term:filename" not in r.stderr, r.stderr

    def test_a_range_that_adds_a_deny_named_file_still_blocks(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        commit(repo, "seed.md", "clean\n", msg="seed")
        base = git("rev-parse", "HEAD", cwd=repo).stdout.strip()
        commit(repo, f"{DENY_A}-notes.md", "clean\n", msg="add")
        r = _scan(repo, home, "--range", f"{base}..HEAD")
        assert r.returncode == 1, r.stderr
        assert "deny-term:filename" in r.stderr

    def test_a_staged_deletion_of_a_deny_named_file_is_the_repair(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        commit(repo, f"{DENY_A}-notes.md", "clean\n", msg="seed")
        git("rm", "-q", "--cached", f"{DENY_A}-notes.md", cwd=repo)
        r = _scan(repo, home, "--staged")
        assert "deny-term:filename" not in r.stderr, r.stderr


class TestPublicOnlyCategoriesRespectVisibility:
    def test_a_private_remote_reports_but_does_not_block(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n", vis={PRIVATE_URL: "private"})
        _set_remote(repo, PRIVATE_URL)
        commit(repo, "notes.md", f"see {DENY_A}\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr
        assert "advisory" in r.stderr

    @pytest.mark.parametrize("stale", [{"v": "private", "t": 0}, "private"], ids=["expired", "legacy"])
    def test_a_stale_private_verdict_is_asked_again(self, repo, tmp_path, stale):
        """2026-11-23: a repository made public after its first scan stayed "private" in the
        cache for ever, so the gate passed private names into it. An expired or legacy
        verdict is re-asked; a fictional repository cannot be confirmed private, so the
        re-ask yields unknown, which blocks."""
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        cache = home / ".cache" / "set-core"
        cache.mkdir(parents=True, exist_ok=True)
        (cache / "leakscan-visibility.json").write_text(json.dumps({PRIVATE_URL: stale}))
        _set_remote(repo, PRIVATE_URL)
        commit(repo, "notes.md", f"see {DENY_A}\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        written = json.loads((cache / "leakscan-visibility.json").read_text())[PRIVATE_URL]
        assert isinstance(written, dict) and written["t"] > 0

    def test_a_public_remote_blocks(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n", vis={PUBLIC_URL: "public"})
        _set_remote(repo, PUBLIC_URL)
        commit(repo, "notes.md", f"see {DENY_A}\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr

    def test_the_commit_gate_lets_a_private_repo_name_its_clients(
            self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n", vis={PRIVATE_URL: "private"})
        _set_remote(repo, PRIVATE_URL)
        stage(repo, "notes.md", f"meeting with {DENY_A}\n")
        assert _scan(repo, home, "--staged").returncode == 0
        msg = repo / "msg.txt"
        msg.write_text(f"notes from {DENY_A}\n")
        assert _scan(repo, home, "--message", str(msg)).returncode == 0

    def test_but_refuses_the_same_commit_in_a_public_repo(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n", vis={PUBLIC_URL: "public"})
        _set_remote(repo, PUBLIC_URL)
        stage(repo, "notes.md", f"meeting with {DENY_A}\n")
        r = _scan(repo, home, "--staged")
        assert r.returncode == 1, r.stderr
        msg = repo / "msg.txt"
        msg.write_text(f"notes from {DENY_A}\n")
        assert _scan(repo, home, "--message", str(msg)).returncode == 1

    def test_a_secret_still_blocks_a_private_commit(self, repo, tmp_path):
        # The positive control: making the new classes visibility-aware must
        # not have made the old commit gate visibility-aware too.
        home = _gate_home(tmp_path, vis={PRIVATE_URL: "private"})
        _set_remote(repo, PRIVATE_URL)
        stage(repo, "c.md", "key: sk-ant-api03-" + "A" * 24 + "\n")
        assert _scan(repo, home, "--staged").returncode == 1


class TestPrivateFileClasses:
    @pytest.mark.parametrize("path,kind", [
        ("docs/inputs/call.md", "inputs-dir"),
        ("logs/meeting-transcript-1.jsonl", "transcript"),
        ("notes/2026-01-02-call-raw-part1.jsonl", "raw-part"),
        ("dictation-2026-01-02.txt", "dictation"),
        ("notes/2026-01-02-dictation-part3-abcd1234.md", "dictation"),
        ("docs/owner-inbox.md", "owner-inbox"),
    ])
    def test_a_private_file_shape_blocks(self, repo, tmp_path, path, kind):
        home = _gate_home(tmp_path)
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        commit(repo, path, "x\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert f"private-path:{kind}" in r.stderr, r.stderr

    def test_dictation_CODE_and_feature_folders_are_not_dumps(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        for p in ("openspec/changes/dictation-output/spec.md",
                  "scripts/dictation-archive.mjs"):
            (repo / p).parent.mkdir(parents=True, exist_ok=True)
            commit(repo, p, "x\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr

    def test_its_file_name_is_masked_in_the_report(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        name = "2026-01-02-somebody-raw-part1.jsonl"
        commit(repo, name, "x\n")
        r = _scan(repo, home, "--tree")
        assert "somebody" not in r.stderr, r.stderr

    def test_a_tracked_env_file_blocks_but_the_example_does_not(
            self, repo, tmp_path):
        home = _gate_home(tmp_path)
        commit(repo, ".env.example", "KEY=\n")
        assert _scan(repo, home, "--tree").returncode == 0
        commit(repo, ".env.local", "KEY=x\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "env-file" in r.stderr

    def test_staging_a_private_file_is_refused(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        (repo / "docs" / "inputs").mkdir(parents=True)
        stage(repo, "docs/inputs/x.md", "x\n")
        r = _scan(repo, home, "--staged")
        assert r.returncode == 1, r.stderr

    def test_but_staging_its_DELETION_is_the_repair(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        (repo / "docs" / "inputs").mkdir(parents=True)
        commit(repo, "docs/inputs/x.md", "x\n")
        git("rm", "-q", "docs/inputs/x.md", cwd=repo)
        r = _scan(repo, home, "--staged")
        assert r.returncode == 0, r.stderr


class TestContentShapes:
    def test_a_licence_id_blocks(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        commit(repo, "l.md", f"activated with {FAKE_LICENCE} today\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "licence-id" in r.stderr

    def test_a_price_is_advisory_only(self, repo, tmp_path):
        home = _gate_home(tmp_path)
        commit(repo, "p.md", f"the package costs {FAKE_PRICE} a month\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr
        assert "price" in r.stderr and "advisory" in r.stderr

    def test_an_advisory_price_on_a_public_remote_is_not_called_private(
            self, repo, tmp_path):
        # 2026-10-25: a push range holding only a price read "remote is public"
        # and then "Every remote of this repository is private".
        home = _gate_home(tmp_path, vis={PUBLIC_URL: "public"})
        _set_remote(repo, PUBLIC_URL)
        commit(repo, "p.md", f"the package costs {FAKE_PRICE} a month\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr
        assert "remote is public" in r.stderr, r.stderr
        assert "is private" not in r.stderr, r.stderr
        assert "Every finding above is advisory" in r.stderr, r.stderr

    def test_an_advisory_price_at_commit_is_not_called_private(
            self, repo, tmp_path):
        home = _gate_home(tmp_path, vis={PUBLIC_URL: "public"})
        _set_remote(repo, PUBLIC_URL)
        (repo / "p.md").write_text(f"the package costs {FAKE_PRICE} a month\n")
        git("add", "p.md", cwd=repo)
        r = _scan(repo, home, "--staged")
        assert r.returncode == 0, r.stderr
        assert "commit allowed, findings are advisory" in r.stderr, r.stderr
        assert "is private" not in r.stderr, r.stderr

    def test_a_price_does_not_shadow_a_blocking_finding_on_its_line(
            self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "p.md", f"{DENY_B} pays {FAKE_PRICE}\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr


class TestOutputIsMasked:
    def test_neither_the_value_nor_the_line_is_printed(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        secret = "sk-ant-api03-" + "B" * 24
        commit(repo, "a.md", f"the {DENY_A} account uses {secret}\n"
                             f"the {DENY_A} contract, line two\n")
        r = _scan(repo, home, "--tree")
        out = r.stderr.replace(str(home), "")
        assert r.returncode == 1
        assert DENY_A not in out and secret not in out, out
        assert "contract, line two" not in out, out
        assert "gl…rp (11 chars)" in out, out
        assert "a.md:1" in out and "a.md:2" in out

    def test_the_json_carries_no_raw_text(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_A}\n")
        commit(repo, "a.md", f"the {DENY_A} account\n")
        r = _scan(repo, home, "--tree", "--json")
        payload = json.loads(r.stdout)
        assert payload["findings"], payload
        assert DENY_A not in r.stdout.replace(str(home), "")
        f = payload["findings"][0]
        assert "text" not in f and f["excerpt"] == "gl…rp (11 chars)"
        assert f["length"] == len(DENY_A)

    def test_mask_shapes(self):
        from importlib.machinery import SourceFileLoader
        mod = SourceFileLoader("leakscan_mask", str(SCANNER)).load_module()
        assert mod.mask("abcdefghij") == "ab…ij (10 chars)"
        assert mod.mask("abcde") == "a…e (5 chars)"
        assert mod.mask("ab") == "… (2 chars)"


class TestPrivateSetNames:
    """Every `set-*` registry name used to be skipped, so the private ones
    were never flagged. Visibility decides now, cached per name."""

    def _checkout(self, tmp_path, name, url=None):
        d = tmp_path / "co" / name
        d.mkdir(parents=True)
        git("init", "-q", cwd=d)
        if url:
            git("remote", "add", "origin", url, cwd=d)
        return d

    def test_a_private_set_name_fires_a_public_one_does_not(self, repo, tmp_path):
        priv = self._checkout(tmp_path, "set-fictional-private")       # no remote
        pub = self._checkout(tmp_path, "set-fictional-public", PUBLIC_URL)
        home = _gate_home(
            tmp_path, vis={PUBLIC_URL: "public"},
            projects={"set-fictional-private": {"path": str(priv)},
                      "set-fictional-public": {"path": str(pub)}})
        commit(repo, "a.md", "see set-fictional-public for the code\n")
        assert _scan(repo, home, "--tree").returncode == 0
        commit(repo, "b.md", "and set-fictional-private for the plan\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "private-repo-name" in r.stderr
        assert "b.md:1" in r.stderr and "a.md:1" not in r.stderr
        cache = json.loads((home / ".cache" / "set-core" /
                            "leakscan-name-visibility.json").read_text())
        assert cache["set-fictional-private"]["v"] == "private"
        assert cache["set-fictional-public"]["v"] == "public"

    def test_an_undecidable_name_keeps_the_old_behaviour(self, repo, tmp_path):
        # A non-GitHub remote cannot be asked; the name stays skipped, and the
        # gap is announced rather than folded into a clean.
        co = self._checkout(tmp_path, "set-fictional-elsewhere",
                            "ssh://git@git.example.invalid/x/y.git")
        home = _gate_home(tmp_path,
                          projects={"set-fictional-elsewhere": {"path": str(co)}})
        commit(repo, "a.md", "see set-fictional-elsewhere\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 0, r.stderr
        assert "unknown visibility" in r.stderr

    def test_a_name_the_deny_list_covers_is_no_gap(self, repo, tmp_path):
        co = self._checkout(tmp_path, "set-fictional-elsewhere",
                            "ssh://git@git.example.invalid/x/y.git")
        home = _gate_home(tmp_path, deny="set-fictional-elsewhere\n",
                          projects={"set-fictional-elsewhere": {"path": str(co)}})
        commit(repo, "a.md", "see set-fictional-elsewhere\n")
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "unknown visibility" not in r.stderr


class TestTagMessages:
    def test_an_annotated_tag_message_is_scanned(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "a.md", "clean\n")
        git("tag", "-a", "v1", "-m", f"release for {DENY_B}", cwd=repo)
        r = _scan(repo, home, "--tree")
        assert r.returncode == 1, r.stderr
        assert "deny-term:tag-message" in r.stderr

    def test_a_lightweight_tag_is_its_commit_and_not_scanned_twice(
            self, repo, tmp_path):
        # A long-published lightweight tag whose COMMIT message carried a
        # term blocked every later push in range mode — a finding no push can
        # fix. The commit-message scan owns that message.
        home = _gate_home(tmp_path, deny=f"{DENY_B}\n")
        commit(repo, "a.md", "clean\n", msg=f"for {DENY_B}")
        git("tag", "v1", cwd=repo)
        commit(repo, "b.md", "clean too\n", msg="next")
        r = _scan(repo, home, "--range", "HEAD~1..HEAD")
        assert r.returncode == 0, r.stderr


class TestTheHookFollowsTheWholeCdChain:
    """Measured 2026-11-13 in a consumer session, twice: `cd openspec/changes/<x> &&
    … && cd ../../.. && git commit`. Only the LAST cd was taken and resolved against
    the session directory — three levels above the repository — so the scanner said
    "not inside a git repository" and a correct commit was refused. Fixed by applying
    every cd in order; the leaking case below proves the fix did not open a hole."""

    def _staged(self, repo, body):
        sub = repo / "a" / "b" / "c"
        sub.mkdir(parents=True, exist_ok=True)
        (sub / "proposal.md").write_text(body)
        git("add", "-A", cwd=repo)
        return "cd a/b/c && cat proposal.md >/dev/null && cd ../../.. && git " + "commit -q -m wip"

    def test_a_relative_cd_chain_back_to_the_root_is_scanned_there(self, two_repos):
        _dirty, clean, home = two_repos
        r = _hook(clean, self._staged(clean, "nothing to see\n"), home)
        assert r.returncode == 0, f"a clean commit was refused: {r.stderr}"

    def test_and_a_leaking_commit_through_the_same_chain_is_still_refused(self, two_repos):
        _dirty, clean, home = two_repos
        r = _hook(clean, self._staged(clean, f"the {CONSUMER} project\n"), home)
        assert r.returncode == 2, f"the staged leak was not scanned: {r.stderr}"

    def test_git_dash_C_decides_the_repository(self, two_repos):
        # Session in the CLEAN repo: scanning the session directory would wave the
        # leaking -C target through, so only a followed -C makes this refuse.
        dirty, clean, home = two_repos
        r = _hook(clean, f"git -C {dirty} " + "push origin main", home)
        assert r.returncode == 2, f"the -C target was not scanned: {r.stderr}"

    def test_a_certain_target_outside_any_repository_is_not_refused(self, two_repos, tmp_path):
        _dirty, clean, home = two_repos
        plain = tmp_path / "plain"
        plain.mkdir()
        r = _hook(clean, f"cd {plain} && git " + "commit -m x", home)
        assert r.returncode == 0, r.stderr
        assert "not inside a git repository" in r.stderr

    def test_an_unfollowable_cd_never_fails_open(self, two_repos, tmp_path):
        """`cd $UNSET` cannot be followed, so the target is unknown — the real command
        may well run in a repository. Fail-open is reserved for a CERTAIN resolution;
        here the session directory is no repository either, and it is still refused."""
        _dirty, _clean, home = two_repos
        plain = tmp_path / "plain-session"
        plain.mkdir()
        r = _hook(plain, "cd $LEAKSCAN_TEST_UNSET_DIR && git " + "commit -m x", home)
        assert r.returncode == 2, r.stderr


class TestAScannerCrashIsNamedAsACrash:
    """Measured 2026-11-13: a traceback inside set-leakscan reached the agent as
    "this commit would carry content that must not enter the repository's history".
    It stays refused (a scan that did not finish must not report clean), but the
    message now says it is a scanner bug, not a finding."""

    def test_a_crash_is_refused_and_says_so(self, two_repos, tmp_path):
        _dirty, clean, home = two_repos
        fake = tmp_path / "fakebin"
        fake.mkdir()
        tool = fake / "set-leakscan"
        tool.write_text("#!/usr/bin/env python3\nraise RuntimeError('boom')\n")
        tool.chmod(0o755)
        r = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps({"tool_name": "Bash", "cwd": str(clean),
                              "tool_input": {"command": "git " + "commit -m x"}}),
            capture_output=True, text=True, cwd=str(clean),
            env=dict(os.environ, HOME=str(home), PATH=f"{fake}:{os.environ['PATH']}"),
        )
        assert r.returncode == 2, r.stderr
        assert "CRASHED" in r.stderr and "not a finding" in r.stderr, r.stderr


class TestANonUtf8StagedFileIsScannedNotCrashedOn:
    """Measured 2026-11-13: a staged CSV in a single-byte legacy encoding made the
    strict UTF-8 decode of `git diff` raise, and the scan died. The ASCII around an
    undecodable byte must still be scanned."""

    def test_a_name_inside_a_legacy_encoded_file_is_still_found(self, repo, registry):
        (repo / "data.csv").write_bytes(f"{CONSUMER};k".encode() + b"\xf6rte\n")
        git("add", "data.csv", cwd=repo)
        r = run(repo, registry, "--staged")
        assert "Traceback" not in r.stderr, r.stderr
        assert r.returncode != 0, f"the name was missed: {r.stdout}{r.stderr}"

    def test_a_clean_legacy_encoded_file_passes(self, repo, registry):
        (repo / "data.csv").write_bytes(b"n\xe9v;k\xf6rte\n")
        git("add", "data.csv", cwd=repo)
        r = run(repo, registry, "--staged")
        assert "Traceback" not in r.stderr, r.stderr
        assert r.returncode == 0, r.stdout + r.stderr


class TestPushModeJudgesTheRemoteThePushTargets:
    """B-271, measured 2026-11-28 by a peer project's desk: a repository with a
    GitHub origin the gate knows is PRIVATE plus one non-GitHub remote whose
    verdict is "unknown" aggregated to "unknown" (= public), so `git push
    origin main` was refused on consumer-name findings. A push publishes to the
    remote it names; the other remotes are not the readers of that push. The
    aggregate stays the answer for a bare run and for a target that cannot be
    resolved — there, one public verdict still blocks, the audit-safe
    direction.

    `gh` never runs in these tests: the per-URL cache is pre-seeded with fresh
    timestamps, which is also what keeps the verdicts deterministic.
    """

    ORIGIN = "ssh://git@github.com/acme/private-target.git"
    OTHER = "ssh://git@git.example.dev/acme/mirror.git"

    @pytest.fixture
    def push_repo(self, tmp_path, registry):
        home = registry.parent.parent
        cfg = home / ".config" / "set-core"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "projects.json").write_text(registry.read_text())
        cache_dir = home / ".cache" / "set-core"
        cache_dir.mkdir(parents=True, exist_ok=True)
        (cache_dir / "leakscan-visibility.json").write_text(json.dumps(
            {self.ORIGIN: {"v": "private", "t": time.time()},
             self.OTHER: {"v": "unknown", "t": time.time()}}))

        r = tmp_path / "push-repo"
        r.mkdir()
        git("init", "-q", cwd=r)
        git("config", "user.email", "t@example.com", cwd=r)
        git("config", "user.name", "t", cwd=r)
        (r / "README.md").write_text("clean\n")
        git("add", "-A", cwd=r)
        git("commit", "-q", "-m", "init", cwd=r)
        base = git("rev-parse", "HEAD", cwd=r).stdout.strip()
        (r / "notes.md").write_text(f"lesson from the {CONSUMER} project\n")
        git("add", "-A", cwd=r)
        git("commit", "-q", "-m", "lesson", cwd=r)
        git("remote", "add", "origin", self.ORIGIN, cwd=r)
        git("remote", "add", "mirror", self.OTHER, cwd=r)
        return r, home, base, registry

    def test_the_bare_aggregate_still_blocks_the_leak(self, push_repo):
        r, home, base, registry = push_repo
        out = run(r, registry, "--range", f"{base}..HEAD")
        assert out.returncode == 1, out.stdout + out.stderr
        assert "all remotes" in out.stderr, out.stderr

    def test_a_push_to_the_private_origin_is_judged_by_it_alone(self, push_repo):
        r, home, base, registry = push_repo
        out = run(r, registry, "--range", f"{base}..HEAD",
                  "--push-url", self.ORIGIN)
        assert out.returncode == 0, out.stdout + out.stderr
        assert "push target" in out.stderr, out.stderr

    def test_a_push_to_the_unknown_mirror_still_blocks(self, push_repo):
        r, home, base, registry = push_repo
        out = run(r, registry, "--range", f"{base}..HEAD",
                  "--push-url", self.OTHER)
        assert out.returncode == 1, out.stdout + out.stderr

    def test_a_named_remote_is_resolved_through_the_repository(self, push_repo):
        r, home, base, registry = push_repo
        ok = run(r, registry, "--range", f"{base}..HEAD", "--push-remote", "origin")
        assert ok.returncode == 0, ok.stdout + ok.stderr
        blocked = run(r, registry, "--range", f"{base}..HEAD", "--push-remote", "mirror")
        assert blocked.returncode == 1, blocked.stdout + blocked.stderr

    def test_an_unresolvable_remote_name_falls_back_and_says_so(self, push_repo):
        r, home, base, registry = push_repo
        out = run(r, registry, "--range", f"{base}..HEAD", "--push-remote", "nope")
        assert out.returncode == 1, out.stdout + out.stderr
        assert "did not resolve" in out.stderr, out.stderr

    def test_the_gate_judges_the_remote_its_command_names(self, push_repo):
        r, home, base, registry = push_repo
        allowed = _hook(r, "git push origin main", home)
        assert allowed.returncode == 0, allowed.stdout + allowed.stderr
        blocked = _hook(r, "git push mirror main", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_the_gate_falls_back_on_a_bare_push_without_upstream(self, push_repo):
        r, home, base, registry = push_repo
        blocked = _hook(r, "git push", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_the_gate_falls_back_on_an_unknown_remote_name(self, push_repo):
        r, home, base, registry = push_repo
        blocked = _hook(r, "git push ghost main", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    # B-283 — the remote git PUSHES to, not the fetch URL or the upstream. Each
    # shape below targets the unknown mirror while the private origin is what a
    # fetch-URL / upstream reading sees; measured 2026-11-29 to exit 0 after the
    # B-271 fix. Each must block.

    @staticmethod
    def _track_origin(r):
        branch = git("symbolic-ref", "--short", "HEAD", cwd=r).stdout.strip()
        git("config", f"branch.{branch}.remote", "origin", cwd=r)
        git("config", f"branch.{branch}.merge", f"refs/heads/{branch}", cwd=r)
        # the scanner's range is @{u}..HEAD: the tracking ref must exist
        base = git("rev-parse", "HEAD~1", cwd=r).stdout.strip()
        git("update-ref", f"refs/remotes/origin/{branch}", base, cwd=r)
        return branch

    def test_a_pushurl_on_the_named_remote_is_what_is_judged(self, push_repo):
        r, home, base, registry = push_repo
        git("config", "remote.origin.pushurl", self.OTHER, cwd=r)
        blocked = _hook(r, "git push origin main", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr
        scan = run(r, registry, "--range", f"{base}..HEAD", "--push-remote", "origin")
        assert scan.returncode == 1, scan.stdout + scan.stderr

    def test_a_dash_c_in_the_git_invocation_judges_all_remotes(self, push_repo):
        r, home, base, registry = push_repo
        blocked = _hook(r, f"git -c remote.origin.pushurl={self.OTHER} push origin main", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_a_bare_push_follows_push_default_not_the_upstream(self, push_repo):
        r, home, base, registry = push_repo
        self._track_origin(r)
        git("config", "remote.pushDefault", "mirror", cwd=r)
        blocked = _hook(r, "git push", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_a_bare_push_follows_the_branch_push_remote(self, push_repo):
        r, home, base, registry = push_repo
        branch = self._track_origin(r)
        git("config", f"branch.{branch}.pushRemote", "mirror", cwd=r)
        blocked = _hook(r, "git push", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_repo_equals_names_the_remote(self, push_repo):
        r, home, base, registry = push_repo
        self._track_origin(r)
        blocked = _hook(r, "git push --repo=mirror", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_an_insteadof_rewrite_judges_all_remotes(self, push_repo):
        r, home, base, registry = push_repo
        git("config", f"url.{self.OTHER}.pushInsteadOf", self.ORIGIN, cwd=r)
        blocked = _hook(r, "git push origin main", home)
        assert blocked.returncode == 2, blocked.stdout + blocked.stderr

    def test_a_bare_push_to_the_private_upstream_still_passes(self, push_repo):
        """The B-271 half must hold: with nothing redirecting it, a bare push
        goes to the tracked private origin and is judged by it alone."""
        r, home, base, registry = push_repo
        self._track_origin(r)
        allowed = _hook(r, "git push", home)
        assert allowed.returncode == 0, allowed.stdout + allowed.stderr


# ─── 2026-12-24: content a commit or push carried and the scan never read ─

FAKE_TOKEN = "ghp_" + "Q7x" * 12


def _staged(repo, *args):
    return run_scan(repo, "--staged", "--json", *args)


def _categories(result):
    return {f["category"] for f in json.loads(result.stdout)["blocking"]}


class TestEveryCategoryOfALineIsReported:
    def test_a_deny_term_does_not_hide_a_token_in_a_private_repo(self, repo, tmp_path):
        home = _gate_home(tmp_path, deny=DENY_A + "\n", vis={PRIVATE_URL: "private"})
        _set_remote(repo, PRIVATE_URL)
        stage(repo, "n.md", f"{DENY_A} deploy k={FAKE_TOKEN}\n")
        r = _scan(repo, home, "--staged", "--json")
        assert r.returncode == 1, r.stdout + r.stderr
        assert _categories(r) == {"secret:github token"}


class TestADiffIsReadWhateverGitIsConfiguredToPrint:
    @pytest.mark.parametrize("name", ["\u00e1rak.md", "a b.md", 'q"u.md', "plain.md"])
    @pytest.mark.parametrize("setting", [None, "diff.noprefix", "diff.mnemonicPrefix", "-diff"])
    def test_a_token_added_to_a_tracked_file(self, identity_repo, name, setting):
        commit(identity_repo, name, "one\n")
        if setting == "-diff":
            (identity_repo / ".git" / "info" / "attributes").write_text("*.md -diff\n")
        elif setting:
            git("config", setting, "true", cwd=identity_repo)
        stage(identity_repo, name, f"one\nk={FAKE_TOKEN}\n")
        r = _staged(identity_repo)
        assert r.returncode == 1, r.stdout + r.stderr

    @pytest.mark.parametrize("sep", ["\r", "\u2028"])
    def test_text_after_a_line_separator_in_an_added_line(self, identity_repo, sep):
        commit(identity_repo, "s.md", "one\n")
        (identity_repo / "s.md").write_bytes(f"one\nx{sep}k={FAKE_TOKEN}\n".encode())
        git("add", "s.md", cwd=identity_repo)
        assert _staged(identity_repo).returncode == 1


class TestTheIndexIsWhatIsCommitted:
    @pytest.mark.parametrize("after", ["clean\n", None])
    def test_a_new_file_cleaned_or_deleted_after_staging(self, identity_repo, after):
        stage(identity_repo, "n.md", f"k={FAKE_TOKEN}\n")
        if after is None:
            (identity_repo / "n.md").unlink()
        else:
            (identity_repo / "n.md").write_text(after)
        r = _staged(identity_repo)
        assert r.returncode == 1, r.stdout + r.stderr


class TestUnusualContentIsNotCleanByDefault:
    @pytest.mark.parametrize("body", [
        f"k={FAKE_TOKEN}\n".encode("utf-16"),
        f"k={FAKE_TOKEN}\n".encode("utf-16-le"),
        b"a\0b\nk=" + FAKE_TOKEN.encode() + b"\n",
        b"x " * 4000 + b"k=" + FAKE_TOKEN.encode() + b"\n",
        f"k={FAKE_TOKEN}\n".encode("utf-32"),
        b"\xff\xfe then k=" + FAKE_TOKEN.encode() + b"\n",
        ("k=sk-" + "proj-" + "aB3-_" * 8 + "\n").encode(),
    ], ids=["utf16", "utf16-no-bom", "after-nul", "deep-in-line", "utf32", "false-bom", "project-key"])
    @pytest.mark.parametrize("tracked", [False, True])
    def test_a_token_in_it_is_found(self, identity_repo, body, tracked):
        if tracked:
            commit(identity_repo, "f.txt", "one\n")
        (identity_repo / "f.txt").write_bytes(body)
        git("add", "f.txt", cwd=identity_repo)
        r = _staged(identity_repo)
        assert r.returncode == 1, r.stdout + r.stderr
        assert any(c.startswith("secret:") for c in _categories(r))

    def test_a_binary_file_is_named_in_the_report(self, identity_repo):
        (identity_repo / "i.bin").write_bytes(b"\0\1\2")
        git("add", "i.bin", cwd=identity_repo)
        r = _staged(identity_repo)
        assert r.returncode == 0, r.stdout + r.stderr
        report = json.loads(r.stdout)
        assert any("i.bin" in n for n in report["info_notes"])
        # a release scan refuses on any gate_note: an image is not a gate fault
        assert report["gate_notes"] == []

    def test_a_symlink_target_is_scanned(self, identity_repo):
        target = f"/home/{getpass.getuser()}/nowhere/file"
        os.symlink(target, identity_repo / "ln")
        git("add", "ln", cwd=identity_repo)
        r = _staged(identity_repo)
        assert r.returncode == 1, r.stdout + r.stderr
        assert "home-path" in _categories(r)


class TestOnlyGitHubIsGitHub:
    @pytest.mark.parametrize("url", [
        "https://notgithub.com/o/r", "https://git.example.org/github.com/o/r",
        "git@github.com.example.org:o/r"])
    def test_a_lookalike_host_is_not_asked_about(self, url):
        rx = _scanner_module().GITHUB_URL_RX
        assert not rx.match(url)

    @pytest.mark.parametrize("url", [
        "https://github.com/o/r.git", "git@github.com:o/r.git",
        "ssh://git@ssh.github.com:443/o/r", "https://x:t@github.com/o/r"])
    def test_github_is_recognised(self, url):
        assert _scanner_module().GITHUB_URL_RX.match(url)


def _scanner_module():
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    loader = SourceFileLoader("set_leakscan_under_test", str(SCANNER))
    mod = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(mod)
    return mod


class TestAPushPublishesEveryCommitAndMessage:
    def _ranged(self, repo):
        return run_scan(repo, "--range", "HEAD~2..HEAD", "--json")

    def _seed(self, repo):
        commit(repo, "seed.md", "seed\n")

    def test_a_token_added_and_removed_inside_the_range(self, identity_repo):
        self._seed(identity_repo)
        commit(identity_repo, "k.md", f"k={FAKE_TOKEN}\n")
        commit(identity_repo, "k.md", "gone\n")
        r = self._ranged(identity_repo)
        assert r.returncode == 1 and "secret:github token" in _categories(r), r.stdout

    def test_a_token_in_a_commit_message_and_in_a_tag_message(self, identity_repo):
        self._seed(identity_repo)
        commit(identity_repo, "a.md", "a\n", msg=f"deploy {FAKE_TOKEN}")
        commit(identity_repo, "b.md", "b\n")
        assert "secret:github token" in _categories(self._ranged(identity_repo))
        git("tag", "-a", "v1", "-m", f"sk-ant-api03-{'A' * 24}", cwd=identity_repo)
        assert "secret:anthropic key" in _categories(self._ranged(identity_repo))

    def test_a_named_target_without_a_range_is_not_measured_against_upstream(self, tmp_path, identity_repo):
        commit(identity_repo, "k.md", f"k={FAKE_TOKEN}\n")
        commit(identity_repo, "k.md", "gone\n")
        git("remote", "add", "origin", "https://example.org/o.git", cwd=identity_repo)
        git("remote", "add", "public", "https://example.org/p.git", cwd=identity_repo)
        git("update-ref", "refs/remotes/origin/main", "HEAD", cwd=identity_repo)
        git("config", "branch.main.remote", "origin", cwd=identity_repo)
        r = run_scan(identity_repo, "--push-url", "https://example.org/p.git", "--json")
        assert r.returncode == 1 and "secret:github token" in _categories(r), r.stdout


class TestAnIntermediateCommitIsReadLikeTheTip:
    def _two(self, repo, name, body: bytes):
        commit(repo, "seed.md", "seed\n")
        (repo / name).write_bytes(body)
        git("add", "-f", name, cwd=repo)
        git("commit", "-q", "-m", "add", cwd=repo)
        git("rm", "-q", name, cwd=repo)
        git("commit", "-q", "-m", "remove", cwd=repo)
        return run_scan(repo, "--range", "HEAD~2..HEAD", "--json")

    @pytest.mark.parametrize("name,body,category", [
        ("m.md", b"noted by Ada Lovelace\n", "env-marker"),
        ("u.txt", f"k={FAKE_TOKEN}\n".encode("utf-16"), "secret:github token"),
        (".env", b"A=1\n", "env-file"),
    ], ids=["env-marker", "utf16", "env-file"])
    def test_what_was_removed_again_is_still_found(self, identity_repo, name, body, category):
        r = self._two(identity_repo, name, body)
        assert category in _categories(r), r.stdout

    def test_a_binary_file_is_judged_for_credentials_only(self, identity_repo):
        r = self._two(identity_repo, "i.png", b'\x89PNG\0 "12345678901" Ada Lovelace \0\n')
        assert r.returncode == 0, r.stdout


def test_an_allowed_literal_does_not_hide_a_later_token(identity_repo):
    allowed = "ghp_" + "EXAMPLE" * 4
    stage(identity_repo, "l.md", f"{allowed} {'x ' * 200}{FAKE_TOKEN}\n")
    r = run_scan(identity_repo, "--staged", "--json", allow=f"literal:{allowed.lower()}\n")
    assert r.returncode == 1, r.stdout


def test_a_placeholder_number_does_not_hide_the_real_one_after_it(identity_repo):
    real = "+36 70 " + "829 " + "4613"            # assembled: the gate reads this file
    stage(identity_repo, "p.md", f'"+36301234567" or {real}\n')
    assert "phone" in _categories(_staged(identity_repo))


class TestAMergeAddsOnlyWhatNoParentHolds:
    """B-460: a lane that merged `main` was charged with everything `main` had gained."""

    @pytest.fixture
    def lane(self, identity_repo):
        """`main` gained a token and a private-looking file after the lane left it; the lane
        is about to merge it. Everything on `main` is already published."""
        r = identity_repo
        git("checkout", "-q", "-B", "main", cwd=r)
        (r / ".gitattributes").write_text("*.dat -diff\n")
        git("add", ".gitattributes", cwd=r)
        commit(r, "shared.md", "one\ntwo\n")
        git("checkout", "-q", "-b", "lane", cwd=r)
        commit(r, "lane.md", "lane\n")
        git("checkout", "-q", "main", cwd=r)
        commit(r, "shared.md", f"k={FAKE_TOKEN}\none\ntwo\n")
        commit(r, ".env", "A=1\n")
        # main dropped both again, so only the history holds them
        git("rm", "-q", ".env", cwd=r)
        commit(r, "shared.md", "one\ntwo\nthree\n")
        git("checkout", "-q", "lane", cwd=r)
        return r

    def _merge(self, repo, target, extra=None):
        git("merge", "-q", "--no-ff", "--no-commit", target, cwd=repo)
        for name, body in (extra or {}).items():
            (repo / name).write_bytes(body)
            git("add", "-f", name, cwd=repo)
        git("commit", "-q", "-m", "merge main", cwd=repo)

    def _scan(self, repo):
        return run_scan(repo, "--range", "main..HEAD", "--json")

    def _with_published_token(self, lane):
        """Merge the commit of `main` that still holds the token and the .env file."""
        self._merge(lane, "main~1")

    def test_what_main_brought_in_is_not_a_finding(self, lane):
        self._with_published_token(lane)
        self._merge(lane, "main")
        r = self._scan(lane)
        assert r.returncode == 0 and not _categories(r), r.stdout

    @pytest.mark.parametrize("name", ["typed.md", "shared.md", "typed.dat"])
    def test_a_token_typed_into_the_merge_and_removed_later_is_found(self, lane, name):
        self._merge(lane, "main", {name: f"one\nk={FAKE_TOKEN}\n".encode()})
        commit(lane, name, "one\ntwo\nthree\n")
        r = self._scan(lane)
        assert r.returncode == 1 and "secret:github token" in _categories(r), r.stdout

    def test_a_private_file_that_only_the_merge_adds_is_found(self, lane):
        self._merge(lane, "main", {".env.local": b"A=1\n"})
        git("rm", "-q", ".env.local", cwd=lane)
        git("commit", "-q", "-m", "remove", cwd=lane)
        assert "env-file" in _categories(self._scan(lane))

    def test_a_token_of_a_merged_side_branch_is_found(self, lane):
        """The other parent is not published: its own commit is in the range and is read."""
        git("checkout", "-q", "-b", "side", cwd=lane)
        commit(lane, "s.md", f"k={FAKE_TOKEN}\n")
        commit(lane, "s.md", "gone\n")
        git("checkout", "-q", "lane", cwd=lane)
        self._merge(lane, "side")
        assert "secret:github token" in _categories(self._scan(lane))

    # --- the same rule at the commit itself, `--staged` with MERGE_HEAD present ---

    def _open_merge(self, repo, target="main~1", extra=None):
        """A merge that waits to be committed; `main~1` still holds the token and the .env."""
        git("merge", "-q", "--no-ff", "--no-commit", target, cwd=repo)
        for name, body in (extra or {}).items():
            (repo / name).write_bytes(body)
            git("add", "-f", name, cwd=repo)
        path = git("rev-parse", "--git-path", "MERGE_HEAD", cwd=repo).stdout.strip()
        assert (repo / path).exists()

    def test_a_staged_merge_is_not_charged_with_main(self, lane):
        self._open_merge(lane)
        assert FAKE_TOKEN in git("diff", "--cached", cwd=lane).stdout    # it is there vs HEAD
        r = _staged(lane)
        assert r.returncode == 0 and not _categories(r), r.stdout

    def test_a_staged_conflict_resolution_keeps_mains_lines_out_of_it(self, lane):
        commit(lane, "shared.md", "one\nlane\n")
        self._open_merge(lane, extra={"shared.md": f"k={FAKE_TOKEN}\none\nlane\ntwo\n".encode()})
        assert _staged(lane).returncode == 0

    @pytest.mark.parametrize("name", ["typed.md", "shared.md", "lane.md", "typed.dat"])
    def test_a_token_typed_into_a_staged_merge_is_found(self, lane, name):
        other = "ghp_" + "Z9y8X7w6V5u4T3s2R1q0" + "P9o8N7m6L5k4J3h2"
        self._open_merge(lane, extra={name: f"one\nk={other}\ntwo\n".encode()})
        r = _staged(lane)
        assert r.returncode == 1 and "secret:github token" in _categories(r), r.stdout

    def test_a_token_typed_into_a_file_only_main_had_is_found(self, lane):
        """New to HEAD, known to the other parent: its added lines are read, not skipped."""
        git("checkout", "-q", "main", cwd=lane)
        commit(lane, "fresh.md", "a\nb\n")
        git("checkout", "-q", "lane", cwd=lane)
        self._open_merge(lane, "main", {"fresh.md": f"a\nk={FAKE_TOKEN}\nb\n".encode()})
        assert "secret:github token" in _categories(_staged(lane))

    def test_a_private_file_only_the_staged_merge_adds_is_found(self, lane):
        self._open_merge(lane, extra={".env.local": b"A=1\n"})
        r = _staged(lane)
        assert [f["file"] for f in json.loads(r.stdout)["blocking"]] == [".env.local"]

    def test_a_staged_merge_in_a_linked_worktree_finds_its_own_merge_head(self, lane):
        wt = lane.parent / "wt"
        git("worktree", "add", "-q", "-b", "lane2", str(wt), "lane", cwd=lane)
        self._open_merge(wt)
        assert _staged(wt).returncode == 0

    def test_a_staged_octopus_merge_counts_what_none_of_them_holds(self, lane):
        for name in ("s1", "s2"):
            git("checkout", "-q", "-b", name, "lane", cwd=lane)
            commit(lane, f"{name}.md", f"{name} k={FAKE_TOKEN}\n")
        git("checkout", "-q", "lane", cwd=lane)
        git("merge", "-q", "--no-ff", "--no-commit", "s1", "s2", cwd=lane)
        assert len((lane / ".git" / "MERGE_HEAD").read_text().split()) == 2
        assert _staged(lane).returncode == 0
        stage(lane, "typed.md", f"k={FAKE_TOKEN}\n")
        assert _staged(lane).returncode == 1

    def test_a_squash_merge_is_one_commit_and_adds_it_all(self, lane):
        git("merge", "-q", "--squash", "main~1", cwd=lane)
        assert "secret:github token" in _categories(_staged(lane))

    @pytest.mark.parametrize("content", ["", "main\n", "0" * 40 + "\n"])
    def test_a_merge_head_that_cannot_be_used_refuses(self, lane, content):
        (lane / ".git" / "MERGE_HEAD").write_text(content)
        stage(lane, "n.md", "harmless\n")
        r = _staged(lane)
        assert r.returncode == 2 and "refusing blind" in r.stderr

    def test_a_staged_list_git_could_not_give_is_not_an_empty_one(self, monkeypatch):
        mod = _scanner_module()
        monkeypatch.setattr(mod, "git_bytes", lambda cwd, args: None)
        assert mod.staged_entries("/x") is None

    def test_gits_own_merge_setting_does_not_blind_the_scan(self, lane):
        git("config", "log.diffMerges", "first-parent", cwd=lane)
        self._merge(lane, "main", {"typed.md": f"k={FAKE_TOKEN}\n".encode()})
        commit(lane, "typed.md", "gone\n")
        assert "secret:github token" in _categories(self._scan(lane))

    def test_a_merge_of_three_parents_counts_what_none_of_them_holds(self, lane):
        for name in ("s1", "s2"):
            git("checkout", "-q", "-b", name, "lane", cwd=lane)
            commit(lane, f"{name}.md", "side\n")
        git("checkout", "-q", "lane", cwd=lane)
        git("merge", "-q", "--no-ff", "--no-commit", "s1", "s2", cwd=lane)
        (lane / "typed.md").write_text(f"k={FAKE_TOKEN}\n")
        git("add", "typed.md", cwd=lane)
        git("commit", "-q", "-m", "octopus", cwd=lane)
        assert len(git("log", "-1", "--format=%P", cwd=lane).stdout.split()) == 3
        commit(lane, "typed.md", "gone\n")
        assert "secret:github token" in _categories(self._scan(lane))

    def test_a_file_of_the_first_commit_is_named_whatever_showroot_says(self, identity_repo):
        r = identity_repo
        git("config", "log.showRoot", "false", cwd=r)
        (r / ".env").write_text("A=1\n")
        git("add", "-f", ".env", cwd=r)
        git("commit", "-q", "-m", "root", cwd=r)
        git("rm", "-q", ".env", cwd=r)
        git("commit", "-q", "--allow-empty", "-m", "gone", cwd=r)
        empty = git("hash-object", "-t", "tree", os.devnull, cwd=r).stdout.strip()
        assert "env-file" in _categories(run_scan(r, "--range", f"{empty}..HEAD", "--json"))

    @pytest.mark.parametrize("output", [None, b"gpg: Good signature\nA\0.env\0", b"A\0"])
    def test_a_name_list_that_cannot_be_read_is_not_an_empty_one(self, monkeypatch, output):
        mod = _scanner_module()
        monkeypatch.setattr(mod, "git_bytes", lambda cwd, args: output)
        assert mod.history_added_names("/x", "a..b") is None
