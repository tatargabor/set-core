# Env Leak Gate Specification

## Purpose

Refuse, at COMMIT time and on both actors (git hooks and the agent-side PreToolUse gate), content that must not enter a repository's history: the machine's own identity, consumer names, credentials — and say loudly what it could not check.

## Requirements

### Requirement: The environment's identity is resolved at run time, never from the repository
`set-leakscan` SHALL derive its env-marker patterns only from the machine at run time: tokens of four or more characters from the local part of `git config user.email` and from `git config user.name`, the local username, and the hostname (full and its first label). It SHALL match ASCII-folded and case-insensitively on word boundaries, SHALL exclude generic tokens carried on a built-in stoplist, and SHALL suppress a token that is part of the repository's own name or remotes. No marker value SHALL be read from, or written to, any file inside a repository.

#### Scenario: A name written with diacritics is still found
- **WHEN** an added line contains the user's name in its accented form
- **THEN** the folded match SHALL report it as an `env-marker` finding

#### Scenario: The public account handle inside a URL is not the prose name
- **WHEN** an added line contains the account handle as one unbroken word inside a `github.com/...` URL
- **THEN** no env-marker finding SHALL be produced, because the handle carries no token boundary — and this SHALL be documented behaviour, not an accident of the regex

#### Scenario: A generic token from the stoplist does not fire
- **WHEN** an added line contains a word carried on the built-in stoplist that also happens to be an identity token
- **THEN** no finding SHALL be produced for that token

### Requirement: A source that cannot be resolved is reported, never silently zero
When an identity source cannot be read (missing git identity, absent hostname), the scan SHALL state that the category is partially blind, in the same direction as its existing registry-skip warning. It SHALL NOT fold the gap into a clean result.

#### Scenario: Git identity is unset
- **WHEN** `git config user.email` and `user.name` are both unset in the scanned repository
- **THEN** the scan SHALL warn that the name-token check is skipped AND still run every check whose sources resolved

### Requirement: The env-marker check measures what a diff adds, never what a file already holds
The env-marker category SHALL be evaluated only against added lines — in staged mode the staged added lines plus the full content of newly added files plus staged file names, in range mode the added lines of the range — and SHALL NOT be applied in tree mode. A file that already carries an env-marker and is modified elsewhere SHALL NOT block on the old lines.

#### Scenario: Pre-existing contamination next to an unrelated edit
- **WHEN** a staged modification touches a file whose unchanged lines contain the user's name
- **THEN** the commit SHALL NOT be refused because of those unchanged lines

#### Scenario: A new line carrying the name
- **WHEN** a staged change adds a line containing the user's name, email, username or hostname
- **THEN** the staged scan SHALL report an `env-marker` finding naming the token class

### Requirement: A staged commit carrying environment-specific content is refused regardless of remote visibility
In staged mode the gate SHALL block on every finding — env-marker included — without consulting remote visibility, because a commit is history and publication is only one of the ways it escapes. Staged mode SHALL skip the tree-wide checks (such as ignored-but-tracked) so that a pre-commit hook stays fast, and its report SHALL point at the local-config layer as the legitimate home for a machine-specific value.

#### Scenario: A hostname in a new file on a private remote
- **WHEN** a new staged file contains the hostname and every remote of the repository is private
- **THEN** the commit SHALL still be refused, with the finding named and the local-config escape described

### Requirement: A commit message carrying environment-specific content is refused before the commit exists
`set-leakscan --message <file>` SHALL scan the text of a commit message against the same checks, and block unconditionally. A `commit-msg` hook SHALL invoke it so that a message carrying the identity, a consumer name, or a credential never becomes a commit.

#### Scenario: A message naming the user
- **WHEN** a commit message contains the user's name
- **THEN** the `commit-msg` hook SHALL exit non-zero and the commit SHALL NOT be created

#### Scenario: A credential pasted into a message
- **WHEN** a commit message contains a credential-shaped string
- **THEN** the `commit-msg` hook SHALL refuse it under the same checks the push gate uses

### Requirement: Both actors are bound at commit time
`set-leakscan --install-hooks` SHALL write `pre-commit` and `commit-msg` hook scripts (and refresh `pre-push`) into the repository's hook directory, guarded by an installer marker: it SHALL write a hook only when the file is absent or begins with the installer's own marker, and SHALL refuse to touch a hook it did not write. The agent-side PreToolUse gate SHALL additionally fire on `git commit` — including commands carrying git's two-token option forms such as `-c <key>=<value>` and `-C <path>` — running the staged scan and scanning any `-m` or `-F` message text, so an agent is bound at commit the way it already is at push.

The agent-side gate SHALL scan the directory the command will run in: every `cd` and `pushd` before the publishing verb applied in order, each relative to the one before it, then the verb's own `-C <path>`, with `~` and variables assigned earlier in the same command or set in the environment expanded. A resolution is CERTAIN only when every step could be followed. When a certain resolution lands outside any git repository the gate SHALL NOT refuse — git refuses the command itself — and SHALL say on standard error that it did not scan. An uncertain resolution (an unresolved variable, `cd -`, `popd`, a directory that does not exist yet) SHALL NEVER fail open: the gate falls back to the session directory and refuses when it cannot scan. When the scanner itself crashes, the gate SHALL still refuse, and SHALL say that the scanner crashed rather than report a finding.

#### Scenario: A fresh clone with no hooks
- **WHEN** `--install-hooks` runs in a repository whose hook directory has no `pre-commit`
- **THEN** the hooks SHALL be created and a re-run SHALL report them already in place rather than rewriting

#### Scenario: A hand-written pre-commit hook
- **WHEN** `--install-hooks` runs where `pre-commit` exists without the installer marker
- **THEN** the installer SHALL leave it untouched and say so

#### Scenario: An agent committing a leaking message
- **WHEN** a session runs `git commit -m "..."` whose message text carries an env-marker
- **THEN** the PreToolUse gate SHALL block the command before git runs

#### Scenario: A commit behind a config override is still gated
- **WHEN** a session runs `git -c <key>=<value> commit` whose staged content or message carries an env-marker
- **THEN** the PreToolUse gate SHALL block the command before git runs

#### Scenario: A relative cd chain back to the repository root
- **WHEN** a session in a repository's root runs `cd a/b/c && … && cd ../../.. && git commit`
- **THEN** the gate SHALL scan that repository's staged content, passing a clean commit and refusing a leaking one

#### Scenario: A followed path outside any repository
- **WHEN** every `cd` of the command can be followed and the result is not inside a git repository
- **THEN** the gate SHALL exit 0 and say on standard error that it did not scan

#### Scenario: An unfollowable cd never fails open
- **WHEN** the command's `cd` names an unset variable and the session directory is not a repository
- **THEN** the gate SHALL refuse the command

#### Scenario: A scanner crash is named as a crash
- **WHEN** `set-leakscan` exits with a traceback
- **THEN** the gate SHALL refuse the command and its message SHALL say the scanner crashed, not that content must not enter the history

### Requirement: Outside commit mode, env-marker findings follow the publication policy, measured over what the push publishes
In range (push) mode, env-marker findings SHALL be reported and SHALL block per the existing remote-visibility policy — the same policy as consumer names. In tree mode the category SHALL NOT run at all. The range SHALL be derived from the refs the push actually publishes (the pre-push hook's stdin), never from the branch's upstream configuration alone: each pushed ref SHALL contribute its remote-side SHA as the range base; a ref whose remote side does not exist yet SHALL be scanned from the merge-base with the nearest remote-tracking ref; a push that only deletes refs SHALL be treated as publishing nothing. A range that cannot resolve SHALL refuse the scan as unrun (exit 2) — never report a clean zero. When no base is derivable at all, the whole-tree checks SHALL still run and block as usual, and the env-marker category's blindness SHALL be announced in the report.

#### Scenario: Old contamination does not block a clean push
- **WHEN** a push range contains no added env-marker lines while the wider tree does
- **THEN** the push SHALL NOT be refused by the env-marker category

#### Scenario: The first push of a branch is scanned
- **WHEN** a branch is pushed whose remote-side ref does not exist yet, so no upstream configuration covers the push
- **THEN** the scan SHALL cover the commits unique to the local side, derived from the merge-base with a remote-tracking ref, and SHALL refuse a leaking HEAD

#### Scenario: An unresolvable range refuses blind
- **WHEN** a range names a ref that does not resolve
- **THEN** the scan SHALL exit 2 with a refusal naming the range, and SHALL NOT report a clean result

#### Scenario: A push with no derivable base announces its blindness
- **WHEN** a push has neither an upstream range nor a common history with any remote-tracking ref
- **THEN** the whole-tree checks SHALL still run and block per the publication policy, and the report SHALL state that the env-marker check has no base for this push

### Requirement: In push mode the visibility judged is the remote the push targets
In push (range) mode the gate SHALL judge the visibility of the remote the push will
publish to, not the aggregate over every remote of the repository: the pre-push hook SHALL
pass the remote name and URL git reports for the push (`$1`/`$2`), the PreToolUse gate
SHALL parse the remote out of the command text (skipping options; `-r`/`--repo` names it;
a URL token is used directly; a bare `git push` is resolved through the branch's upstream)
and resolve the name to a URL in the target repository. A target that cannot be resolved
SHALL fall back to the all-remotes aggregate and SAY so in the report — never a silent
change of subject. A bare run (no target given) SHALL keep the all-remotes aggregate, and
any public verdict among all remotes SHALL still block. Commit modes are unchanged: a
commit is history whoever can see the remote.

#### Scenario: A push to a verified-private remote is judged by that remote alone

- **WHEN** a repository has a private GitHub origin and another remote whose verdict is
  "unknown", and a consumer-name finding is in the pushed range
- **THEN** a push targeting the origin SHALL NOT be refused, and the report SHALL state
  the visibility was judged over the push target

#### Scenario: The bare aggregate still blocks

- **WHEN** the same range is scanned without a push target
- **THEN** the aggregate over all remotes decides, "unknown" is treated as public, and
  the consumer-name finding blocks; the report names the scope as all remotes

#### Scenario: The gate parses the command's remote and falls back announced

- **WHEN** the agent gate intercepts `git push <remote> …`
- **THEN** the scan is judged against that remote's URL resolved in the target
  repository; when the remote does not resolve, the scan falls back to the aggregate and
  its report announces the miss

### Requirement: Deliberate exceptions are recorded in the allow file, not remembered
A `literal:` entry in the existing allow file SHALL suppress any env-marker finding whose line contains that literal, and the refusal message SHALL name the file. The exception SHALL apply line-locally: other lines keep firing.

#### Scenario: A deliberately published identity string
- **WHEN** the allow file carries a `literal:` entry matching a line that would otherwise fire
- **THEN** that line SHALL not block, and a line without the literal SHALL still block

### Requirement: Declared build output skips short machine tokens, and nothing else
The scanner SHALL read lines of the form `generated:<glob>` from the machine-local allow file
only, and SHALL treat a repository-relative path that matches such a glob as declared build
output. A glob SHALL be matched segment by segment, so that a wildcard never crosses a
directory separator, and case-folded like the rest of the allow file. For a declared path the
staged scan and the range scan SHALL NOT match machine tokens of three characters or fewer in
the file's content, and SHALL still match every longer machine token there; every other
category and the file-name check SHALL run on it as on any other file. With no
such line the scanner SHALL behave exactly as before. A glob SHALL be accepted only when it
names a directory, is not absolute, has no `..` segment, does not begin with a wildcard, and
ends in `.js`, `.mjs` or `.css`; any other `generated:` line SHALL be ignored, and the scan
SHALL say that it ignored one. When the exemption was used, the scan SHALL say so on its
output, with the number of files and the globs they fell under, in quiet mode too. A
`generated:` line SHALL NOT silence any finding of any other kind.

#### Scenario: No declaration
- **WHEN** a staged bundle under `web/dist/assets/` holds an identifier equal to a machine name token and the allow file has no `generated:` line
- **THEN** the staged scan reports an `env-marker` finding and blocks

#### Scenario: A declared bundle
- **WHEN** the allow file holds `generated:web/dist/assets/*.js` and the same bundle is staged
- **THEN** the staged scan passes and its output says the env-marker content check was not applied to one declared build file

#### Scenario: A long machine token in a declared bundle
- **WHEN** a declared bundle carries a machine token longer than three characters, such as a surname or the host name
- **THEN** the staged scan and the range scan block it under the env-marker category

#### Scenario: The same token in a file nobody declared
- **WHEN** the allow file holds `generated:web/dist/assets/*.js` and a file outside that directory with the same content is staged
- **THEN** the staged scan reports an `env-marker` finding for that file and blocks

#### Scenario: A changed line of a tracked bundle
- **WHEN** a declared bundle is already tracked and a staged change adds a line holding the token
- **THEN** the staged scan passes

#### Scenario: Another category in a declared bundle
- **WHEN** a declared bundle holds a credential shape
- **THEN** the staged scan reports the credential finding and blocks

#### Scenario: The range scan
- **WHEN** a commit in the scanned range adds a declared bundle holding the token
- **THEN** the range scan reports no `env-marker` finding for it

#### Scenario: A wildcard does not cross a directory
- **WHEN** the allow file holds `generated:web/*.js` and a file `web/src/lib/helper.js` holding the token is staged
- **THEN** the staged scan reports an `env-marker` finding and blocks

#### Scenario: A declaration wider than build output
- **WHEN** the allow file holds `generated:*`, `generated:*.js`, a glob without a bundle suffix, a `.map` glob, an absolute glob or one with a `..` segment
- **THEN** the line is ignored, the scan says so, and a bundle holding the token still blocks

#### Scenario: The name of a declared file
- **WHEN** a declared file's NAME holds a machine name token
- **THEN** the staged scan reports an `env-marker:filename` finding and blocks
