---
# Loads only when the leak scanner's own files or the release docs are read. The lines every
# session needs are in CLAUDE.md ("Release safety — the resident lines"). Read this file in full
# before a release, a tag or a history rewrite, and when a gate blocks and the finding is unclear.
paths:
  - "bin/set-leakscan"
  - "bin/set-hook-leakscan"
  - "tests/unit/test_leakscan*.py"
  - "docs/release/**"
---

# Release Safety — Pre-Push Sensitive Content Scan

**Before every release** — before `git push`, before `git tag`, before pushing a tag —
scan what is about to leave the repository. set-core is public. A leaked customer name
or credential is not revocable once pushed.

Run the scan on the **release range** (`<last-tag>..HEAD`), not just the last commit.
Nothing is pushed until every check is clean or explicitly cleared.

## Run it, do not re-derive it — `set-leakscan`

**This file used to be a recipe whose commands carried `<name1>|<name2>` placeholders
that somebody had to fill in from memory. Measured 2026-08-19: `grep -rl 'release-safety'`
over the whole repository returned ZERO references, and every public `set-*` repo was
contaminated. A check whose input list has to be reconstructed by hand is a check that
never runs.** The checks below are now implemented:

```bash
set-leakscan                 # the unpushed range — what a push would publish
set-leakscan --staged        # the COMMIT gate — staged added lines, blocks always
set-leakscan --message <file>  # a commit message (the commit-msg hook calls this)
set-leakscan --install-hooks # write/update pre-commit, commit-msg, pre-push
set-leakscan --install-claude-gate # the fail-closed agent gate for another tree (B-270)
set-leakscan --tree          # the whole tracked tree, for an audit
set-leakscan --list-patterns # what it looks for, without printing the values
```

It resolves the consumer-name list **at run time** from `~/.config/set-core/projects.json`,
because a pattern file committed to the repository would itself be the leak — the same trap
this project's rules already describe for `.gitignore`. Deliberate exceptions go in
`~/.config/set-core/leakscan-allow.txt`, one slug per line; the user's own public repos are
already listed there.

Three gates run it, and they bind **different actors** — none is redundant:

| gate | binds | file |
|---|---|---|
| `.git/hooks/pre-commit` + `commit-msg` | a human, at COMMIT time | `set-leakscan --install-hooks` (marker-guarded, idempotent) |
| `.git/hooks/pre-push` | a human, at push time | `set-leakscan --install-hooks`, or by hand |
| `set-hook-leakscan` (`PreToolUse`, matcher `Bash`) | an agent, on `git commit` and `git push` | `.claude/settings.json` |

**The agent gate must fail CLOSED** (B-270). Claude Code still runs a tool call whose hook
crashes or is missing, unless the entry sets `"onFailure": "block"`. In any tree other than
set-core's own, run `set-leakscan --install-claude-gate` and commit both files it writes. It
installs `.claude/hooks/set-leakscan-gate`, which runs the scanner when it is installed. Without
the scanner, it refuses only `git commit` / `git push` and lets every other Bash call run, so a
clone without set-core still works. The flag also rewires the bare `set-hook-leakscan` entry to
the shim, with `onFailure: "block"`. A tree whose own gate is a bare `*hook-leakscan` keeps that gate as the
shim's argument (`--gate-hook <name>` names it explicitly). When that gate is missing, the shim refuses
commit and push. It never runs a different gate in its place.

An agent can pass `-c core.hooksPath=` without meaning any harm, because **an instruction is
not a constraint — what an agent cannot do is decided by the tools it holds.** A human can
disable a Claude hook. Hence both.

## The private deny-list and the public-only classes (2026-10-18)

Measured that day across the public repos: **every confirmed leak passed `--tree` clean.** A
client name that is not a registry slug was never searched for, every `set-*` name was
skipped (private ones included), and nothing looked at transcript files, `.env` files or
licence ids. The gate now also reads, at run time:

- **`~/.config/set-core/leakscan-deny.txt`** — optional; one term per line, `re:<regex>`
  for a pattern, `#` comments; ASCII-folded, case-insensitive, matched on an alphanumeric
  boundary (so `_name_` identifiers fire, a longer word does not). Missing file = no extra
  terms. **It must never be committed anywhere** — the list is the leak.
- **file-name classes**: `docs/inputs/`, `*transcript*.jsonl`, `*-raw-part<N>*.jsonl`,
  dictation dumps (a `dictation-…` or `…-dictation-part<N>…` FILE with a data or audio
  extension — not a feature folder, not a `.mjs`), `owner-inbox`, and tracked `.env` / `.env.*` except `*.example`. A staged
  or ranged DELETION of such a path is the repair, not a finding.
- **content shapes**: a licence id (`L-` + six or more upper-case letters/digits) blocks; a
  price (`… Ft/HUF/EUR/€`) is **advisory only**.
- **private `set-*` names**: decided once per name — the checkout's remotes (a checkout with
  no remote counts as private), or `gh repo view` when the checkout is not on this machine —
  and cached in `~/.cache/set-core/leakscan-name-visibility.json`. Undecidable (offline, a
  non-GitHub remote) keeps the old behaviour, skipped, and is announced unless the deny-list
  covers the name.

These categories **block only when the remote is not private** — in `--staged` and
`--message` too, where visibility is consulted lazily, only when one of them fired. A private
repo that coordinates its clients must be able to name them.

**What is read** (B-398, 2026-12-23): the content that will be published, not the working copy (the
index for a commit, the pushed commit for a range); every commit in a pushed range and its message,
not only the net difference; every category on a line. A merge commit counts only what is new to
EVERY parent (B-460), in the range scan and, while `MERGE_HEAD` exists, in `--staged` (B-466): what `main` brought into a lane is `main`'s, a line typed into the merge is not. A binary file is searched for credentials
only, and the output names it (`info_notes` in `--json`; `gate_notes` holds only faults of the
gate itself, and a release scan may refuse on any of them — B-404). The pre-push base comes from the TARGET remote's refs; with none, the
whole history is the base. A change to the hook text reaches a repository only when
`set-leakscan --install-hooks` is re-run there.

**In push mode the remote judged is the one the push targets** (B-271, measured 2026-11-28:
a private GitHub origin plus one non-GitHub remote cached "unknown" made the aggregate
"unknown" and blocked a push to the private origin). The pre-push hook passes the URL git
itself reports; the agent gate parses `git push <remote>` out of the command. A bare run or
an unresolvable target keeps the all-remotes aggregate — announced, never silently — and one
public verdict among all remotes still blocks.

**A reference to one of the owner's OWN private repositories may leave — a client's name may not**
(owner, 2026-11-24: *„leakscan kivihet hivatkozást privat repora ha az a fejleztséshez kell és nem
ügyfél név hanem ami saját reponk. ezzel nem megy ki privatból adat csak hogy kapcsolat”*). A repo
name in a public file tells the reader that a relationship exists; it carries none of the private
repo's content. So the deny-list's private-repositories section holds only names that may carry a
client's name, and an own-product repo is not listed there. The code's private `set-*` class does
not draw this line yet — see B-225 in the bug register.

**Precedence:** a deny-list term is **not** silenced by a plain allow entry. Plain entries are
registry slugs (the owner's own company names were allowlisted there on 2026-08-24); listing
such a name in the deny-list makes it fire in a public repo again. Only a `literal:` allow
line — deliberate and line-local — silences a deny finding.

**Declared build output** (B-206, 2026-12-06): a minifier hands out two-letter names, and one of
them is sooner or later a machine name token, so a rebuilt bundle blocked at commit by chance.
A line `generated:<glob>` in the allow file (for this repository: `generated:web/dist/assets/*.js`)
declares build output: in those files the staged and the range scan do not match machine
tokens of three characters or fewer (the length a minifier hands out); a longer token (a
surname, a host name) still blocks there, and every other category and the file-name check
still read them. Nothing is exempt
without the line, and only the machine-local allow file can hold it. The glob names a directory,
a `*` never crosses a `/`, and it ends in `.js`, `.mjs` or `.css` (no `.map`: a source map carries
source text); a wider line is ignored and the scan says so. Every use is announced on the output.

**Output is masked:** category, `file:line`, and an excerpt of the matched value (first and
last two characters plus the length). The line is never printed, `--json` carries no raw
text, and names inside a reported path are masked too. Tag messages are scanned for
**annotated** tags only; a lightweight tag's message is its commit's, which the commit-message
scan owns.

## The commit gate — environment-specific identity dies at commit (2026-09-07)

A commit is the unit that accumulates; by push time the only repair is a history rewrite.
So the gate also runs at commit, on BOTH actors, in two modes:

- **`--staged`** — the `pre-commit` scan: staged **added lines**, new files in full, staged
  file names. Blocks EVERYTHING regardless of remote visibility (a commit is history whoever
  can see the remote). Skips the tree-wide checks to stay fast.
- **`--message <file>`** — the `commit-msg` scan: the message text against the same checks.
  The class `dda47de797e4` proves it needed: a consumer name sat in a pushed commit message
  because nothing scanned messages before the commit existed.

**The env-marker category** — the machine's own identity, resolved at run time and never
stored in any repository: name tokens from `git config user.email`'s local part and
`user.name`, the login name, the hostname. Matched ASCII-folded on word boundaries, so a
name written with its diacritics fires. Two properties are RULES, not accidents:

- **The public account handle inside `github.com/<handle>/...` URLs does not fire** — it is
  one unbroken word, and the tree legitimately carries it in clone instructions. Prose uses
  of the name fire. A `literal:` allow entry closes this for anyone who wants it closed.
- **The check measures what a diff ADDS, never what a file already holds** — the tree
  deliberately carries identity in docs, and a whole-file check would block every commit
  touching README and be removed within a week. It also never runs in `--tree` mode.

If the gate blocks a commit over a value that is legitimately machine-local, the fix is to
move the value to **local config** — `set-config set <key> <value> [--project P]`, stored
under `~/.config/set-core/` outside every repository — and have the code read it with
`set_orch.local_config.get()`. That is the layer's whole purpose: the gate says no, the
config says where the value belongs instead.

**If a gate blocks you, do not reach for `--no-verify`.** Fix the finding, move the value
to local config, or record the exception in the allow file and say so out loud. A bypassed
gate and an absent one are the same thing, except the bypassed one also tells you it is fine.

## The checks

1. **Consumer / customer project names** — in the diff, in commit messages, in tag
   messages. See [external project confidentiality](../../CLAUDE.md). Generalize to
   neutral names (`consumer-app`, `the consumer project`) — never the real name.

   ```bash
   git diff <tag>..HEAD | grep -inE "^\+.*(<name1>|<name2>)"
   git log <tag>..HEAD --format="%H %s%n%b" | grep -inE "<name1>|<name2>"
   git tag -l <newtag> -n50 | grep -inE "<name1>|<name2>"
   ```

2. **Credential and key material** — in added lines:

   ```bash
   git diff <tag>..HEAD | grep -E "^\+" | grep -inE \
     "(sk-[a-zA-Z0-9_-]{16,}|ghp_[a-zA-Z0-9]{20,}|github_pat_|AKIA[0-9A-Z]{16}|xox[baprs]-|AIza[0-9A-Za-z_-]{30,}|-----BEGIN [A-Z ]*PRIVATE KEY)"
   ```

3. **Assigned credential literals** — `api_key = "..."`, `password: "..."`. Filter out
   `os.environ` / `getenv` / `process.env` reads, type annotations, regexes, and
   placeholders; whatever survives is a real finding.

4. **Absolute local paths** — `/home/<user>/...` in added lines leaks usernames and
   local layout.

5. **Untracked files that are not gitignored** — anything a future `git add -A` would
   sweep in. Local tool caches are the usual offenders:
   `.wrangler/` (Cloudflare account id), `.env*`, `*.pem`, `*.key`, credential caches.
   Fix by gitignoring the path, not by remembering not to add it.

6. **Whole tracked tree**, not just the diff — a secret committed several releases ago
   is still a secret being republished.

7. **Commit MESSAGES across the whole range, and every ref — not just `main`.** Measured
   2026-07-24: the diff scan and the tree scan both came back clean while two commit
   messages still carried a consumer's name. A message is not in any diff and not in any
   tree, so checks 1–6 are structurally blind to it:

   ```bash
   git log <tag>..HEAD --format='%H%n%s%n%b' | grep -inE "<name1>|<name2>"
   git log --all         --format='%s%n%b'   | grep -inE "<name1>|<name2>"
   ```

8. **The scrub's own leftovers.** After a history rewrite, `refs/original/*`, any backup
   tag or branch, and the reflog still hold exactly what was removed. `git push --tags`,
   `--mirror`, or `--all` republishes them, so a repository can be clean on `main` and
   leak anyway. Either delete them before pushing, or push explicit refspecs only —
   never both a scrub and a blanket push.

   ```bash
   git for-each-ref refs/original --format='%(refname) %(objectname)'
   git tag -l 'backup-*'
   ```

## When something is found

- **Not yet pushed** → rewrite history now (`git filter-branch` / `git rebase`), while it
  is still free. Verify with `git branch -r --contains <old-sha>` that no remote has the
  old commits before concluding a force-push is unnecessary.
- **Already pushed** → the credential is compromised. Rotate it. Scrubbing history is
  cleanup, not remediation.

### Doing the rewrite so the result is checkable

- **Substitute mechanically, judge nothing inside the filter.** One uniform `sed` over the
  paths that carried the name means the outcome is reproducible and a single `grep`
  afterwards proves it. A filter that phrases each site nicely cannot be verified in one
  command, which is the whole point of the pass.
- **`--tag-name-filter cat` rewrites your backup tag too.** It is a tag like any other, so
  the safety net silently becomes a copy of the scrubbed history. Re-point it at
  `refs/original/refs/heads/<branch>` afterwards, and check it — measured here, not
  anticipated.
- **Prove the content did not move.** `git diff <backup-tag> <branch> --stat` must be empty
  when the working tree was already fixed by hand before the rewrite. An empty diff is the
  evidence that the pass touched only what it was aimed at.

## Order of operations

Scan → push `main` → tag → **scan the tag message** → push the tag. The tag message is
written by hand and is the step most likely to reintroduce a name the diff scan cleared.
