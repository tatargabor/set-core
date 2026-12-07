## ADDED Requirements

### Requirement: A run of single read-only lookups in a deep session is reminded once
On `PostToolUse` the hook SHALL keep, per session and per `agent_id`, the length of the current run of consecutive read-only steps, and SHALL emit one notice when ALL hold: the run has reached `read_run.min_run` (default 3); the session's context is at least `read_run.min_context_tokens` (default 150000); and no notice was given in the last `read_run.cooldown_calls` (default 12) tool calls. After a notice the run counter SHALL reset. A call from a subagent SHALL be counted in its own state and SHALL NOT produce a notice. Otherwise the hook SHALL exit 0 with no output.

#### Scenario: three single reads in a large context
- **WHEN** three consecutive `Read` calls arrive, each more than 1.5 s after the previous, and the context is 200000 tokens
- **THEN** the third call's output is one `PostToolUse` JSON object carrying the notice, and the following call prints nothing

#### Scenario: below the context floor
- **WHEN** the same three calls arrive in a session whose context is 50000 tokens
- **THEN** nothing is printed

#### Scenario: work breaks the run
- **WHEN** an `Edit`, a test run or any other non-read-only call falls between two reads
- **THEN** the run counter is zero afterwards and no notice is given for those reads

### Requirement: What counts as read-only is an allowlist at command position
A call SHALL be read-only when the tool is `Read`, `Grep` or `Glob`, or `Bash` with a command every segment of which is read-only. A command SHALL be split into segments, quote-aware, on `|`, `;`, `&`, `&&`, `||`, newlines, parentheses and backticks. A segment SHALL be read-only only when its first word (after leading `VAR=value` assignments) is a known reader: `cat ls grep egrep fgrep rg head tail wc stat file find jq sed diff sort echo printf pwd which cut tr nl basename dirname realpath readlink du cd tree curl uniq column date ps df uname id md5sum sha256sum zcat` (also by absolute path under `/bin/`, `/usr/bin/` or `/usr/local/bin/`), `git` with a read subcommand (`log show diff status blame ls-files ls-tree rev-parse rev-list describe shortlog cat-file name-rev`, `branch` that lists and does not create, delete, move or copy, `remote -v`, `worktree list`, `stash list`, `tag` that lists, `config --get`), `sac inbox`, `sac history`, `set-kb search`, `set-kb get`. A command whose first word is anything else SHALL NOT be read-only: unknown is work. The word matched SHALL be the one at command position, never a word elsewhere in the line (`grep -rn docker lib/` is read-only). Further, a segment SHALL NOT be read-only when: `find` carries `-delete`, `-exec`, `-execdir`, `-ok`, `-okdir`, `-fls` or `-fprint*`; `sed` is in-place (`-i` in any short cluster, or `--in-place`); `sort` writes (`-o`, `--output`); `git` carries `--output*`; `curl` carries a write method other than GET or HEAD, or a data, form, upload, json, output, cookie-jar, dump-header, trace, stderr, config, libcurl, hsts, alt-svc or etag-save option, in long form or inside a compact short cluster (`-sd`, `-sSo`, `-sc`, `-XPOST`); `sed` has a `w` or `e` command or flag in a script, or a script file; `tree -o`, `file -C`, `sort --compress-program`, `rg --pre`, `git diff --ext-diff`, `uniq` with an output operand and `date -s` are not read-only. `awk`, `test`, `[` and `env` are not allowlisted. A redirect SHALL make the command not read-only unless its target is `/dev/null` or it duplicates a descriptor (`2>&1`, `>&2`, `>&-`); `>&file`, `&>file`, `>|file` and `>> file` write. A heredoc, ANSI-C quoting (`$'...'`, `$"..."`), a command substitution inside double quotes, an unclosed quote, or an empty command SHALL NOT be read-only. A non-dict `tool_input`, or a `command` that is not a string, SHALL NOT be read-only. Every other tool SHALL break the run. A write that is wrongly read as read-only costs at most one unneeded notice; a read wrongly read as work breaks a run and costs at most one missing notice.

#### Scenario: classification
- **WHEN** the commands `git log`, `cat x | grep y`, `ls 2>/dev/null`, `grep -rn docker lib/` and `cd d && git log -3` are classified
- **THEN** all are read-only, and `grep foo > out.txt`, `grep foo >&out.txt`, `sed -i s/a/b/ f`, `pytest -q`, `curl -sd a=b http://x`, `python3 scripts/x.py`, `git fetch`, `find . -delete` and a `python3 - <<'EOF'` script are not

### Requirement: Batched calls count as one step
Because the hook cannot see how many tool calls an assistant message carried, two events of one session less than `read_run.batch_seconds` (default 1.5 s) apart SHALL be treated as one batched message and SHALL count as one step of the run. A write-class call batched with reads SHALL break the run. This approximation SHALL be stated in the module documentation, with its known false negatives (fast single calls merged) and false positives (a slow parallel batch counted as separate steps).

#### Scenario: a parallel batch
- **WHEN** two reads arrive 0.5 s apart after two single reads
- **THEN** the run length is still 2 and no notice is given

### Requirement: The context size is looked up only at the threshold
The hook SHALL read the context size only when the run has just reached the threshold and the cooldown allows a notice: first from the statusline snapshot `<project>/.set/handoff/.context-tokens-<session8>` when its `updatedAt` is at most 120 s old, otherwise from the last record with `message.usage` in the last 256 KB of the transcript named in the hook input, summing `input_tokens`, `cache_creation_input_tokens` and `cache_read_input_tokens`. When neither source gives a number the hook SHALL NOT emit a notice, and a lookup that finds the context too small or unknown SHALL NOT be repeated for the next 10 calls.

#### Scenario: no source
- **WHEN** the run reaches 3 and there is no snapshot and no readable transcript
- **THEN** nothing is printed

### Requirement: The notice is short, concrete and never stops the work
The notice SHALL be shorter than 600 characters and English. It SHALL say that it is automatic, that the last N calls were single read-only lookups and each re-read the whole context of about X k tokens, and SHALL offer in this order: put independent lookups into one message or join shell commands; hand a longer investigation to a subagent, naming `check-runner` only when `.claude/agents/check-runner.md` exists in the project and a `sonnet` Explore or general-purpose subagent otherwise; use `set-glm-read` for bulk reading, only when it is on `PATH` at that moment. It SHALL end by telling the agent to carry on with the task and SHALL NOT tell it to stop or to ask the user.

#### Scenario: optional lines
- **WHEN** the agent file is absent and `set-glm-read` is not on `PATH`
- **THEN** the notice names the `sonnet` subagent and has no `set-glm-read` line

### Requirement: Compliance is measurable through a ledger
For each notice the hook SHALL append to `<state dir>/ledger.jsonl` one line with exactly the keys `at`, `project` (the directory basename), `run` and `context`. When the 12 tool calls following a notice have passed it SHALL append one line with exactly the keys `at`, `project`, `followup_single_reads` and `of`. The ledger SHALL NOT carry a session id or any command text.

#### Scenario: a notice and its follow-up
- **WHEN** a notice is given, one single read follows within 12 calls, and the 12th call passes
- **THEN** the ledger holds the notice line and a follow-up line with `followup_single_reads` 1 and `of` 12

### Requirement: The hook never costs a tool call
State SHALL live under the user's state directory (mode 0700 for the directory, 0600 for each file), be written atomically, and be separate per session and per agent. The hook SHALL hold an exclusive lock on a per-state lock file while it updates state, taking it with a non-blocking attempt retried for about 30 ms (2 ms steps). An event that still finds the lock busy SHALL produce no output and SHALL NOT be counted: the dropped event is neither a read nor a write for the run. The state SHALL be persisted before any ledger line is appended, so a failing ledger cannot repeat a line on every call, and a ledger write failure SHALL NOT lose the notice. Corrupt state, and a state value that is not a finite number, SHALL be treated as new. The hook SHALL always exit 0, print nothing on any error, print ASCII-only JSON, and use only the standard library on the ordinary path.

#### Scenario: corrupt state
- **WHEN** a session's state file holds invalid JSON
- **THEN** the call prints nothing, exits 0 and the state is rewritten valid

#### Scenario: a write event meets a briefly busy lock
- **WHEN** a write call arrives while another process holds the state lock for 12 ms
- **THEN** the write is counted after the lock frees and the run is reset

#### Scenario: the lock stays busy
- **WHEN** the lock is held longer than the retry window
- **THEN** the call returns without output, within half a second, and its step is not counted

### Requirement: The kill switch is cheap and fails closed
The hook SHALL be disabled by `read_run` set to `off`, `0`, `false` or `no` (case-insensitive, surrounding blanks ignored; a JSON `false` or `0` too) in, in order of precedence, the environment variable `SETCORE_READ_RUN`, the project file `<config dir>/projects/<project directory name>.json`, or the machine file `<config dir>/config.json`; the config directory SHALL resolve as `local_config` resolves it. The entry point SHALL check it BEFORE loading the hook module, with a minimal json read of those files, without importing `local_config` or loading the hook module (which itself does not import `shutil` or `local_config` at load), so a disabled hook costs one interpreter start and two small file reads per tool call and creates no state, lock or ledger file. A config file that exists but cannot be read or parsed, or is not a JSON object, SHALL disable the hook (fail closed). A file that does not exist SHALL leave the hook enabled. The entry point and the module SHALL agree on every case; a test SHALL run both on the same files. The per-call cost of a DISABLED hook is not zero and is not specified beyond that it avoids loading the module; the cost of an enabled hook is the module load plus the state update. The project name SHALL be the directory name also for a path with a trailing slash.

#### Scenario: kill switch
- **WHEN** `SETCORE_READ_RUN=off` is set, or the machine config holds `{"read_run": "off"}`
- **THEN** no state directory, state file, lock file or ledger line is created and nothing is printed

#### Scenario: a config that cannot be read
- **WHEN** the machine config file holds invalid JSON
- **THEN** the hook is disabled and prints nothing

### Requirement: A subagent never gets the read-run reminder, and how it is recognised is stated
The hook SHALL rely on the `agent_id` field of the PostToolUse input to recognise a subagent's event, because without it a subagent shares the parent's session id, state and transcript and would be judged by the parent's context size. An event with no `agent_id` whose `transcript_path` contains `/subagents/` SHALL also be treated as a subagent event, with its own state named from the transcript file. A subagent event SHALL reach neither the parent's context lookup nor the read-run reminder. A non-string `agent_id` SHALL be handled as its string form. The measured shape of a real subagent payload is recorded in the change's design.

#### Scenario: a subagent with a large parent context
- **WHEN** six single reads arrive carrying an `agent_id` and the parent's context is above the floor
- **THEN** no read-run reminder is printed and the parent's context size is never looked up

### Requirement: A subagent whose own context passes a bound is told to hand back
The hook SHALL read the tail of the subagent's OWN transcript every `read_run.agent_bound_every_calls` (default 5) tool calls of that subagent. The transcript SHALL be the path the hook input names when it contains `/subagents/`, else `<parent transcript without .jsonl>/subagents/agent-<agent_id>.jsonl`; an `agent_id` that is not a plain file name SHALL derive no path. When the last recorded request of that transcript carried at least `read_run.agent_bound_tokens` (default 200000) input tokens, the hook SHALL print one notice that states the size, tells the subagent to finish the step in hand and return a report of what is done, what remains and what the next agent needs, and tells it not to begin another piece of work. The notice SHALL be repeated only after 25 further tool calls. A value of `0` or an off word SHALL disable the bound. An unknown size SHALL give no notice. The main session SHALL never get this notice. Each notice SHALL write a ledger line `{at, project, agent_bound, notice}`.

#### Scenario: a worker that grew
- **WHEN** a subagent's transcript shows 250000 tokens of context at one of its looked-at tool calls
- **THEN** the notice is printed once, names about 250k, and the ledger holds `agent_bound: 250000, notice: 1`

#### Scenario: a small subagent under a huge parent
- **WHEN** the parent's transcript shows 900000 tokens and the subagent's own shows 50000
- **THEN** nothing is printed

#### Scenario: the bound is switched off
- **WHEN** `read_run.agent_bound_tokens` is `0` or `off` and the subagent's context is 400000
- **THEN** nothing is printed

### Requirement: State housekeeping, volume and privacy are stated
State files of a session SHALL be pruned after 14 days and those of an agent after 24 hours, by modification time, when a new state file is first created; the ledger SHALL never be pruned. A lock file is never rewritten, so a lock SHALL be pruned only when its own state file is stale, or missing and the lock itself stale, by the same limit; a lock whose state file is fresh SHALL be kept. The hook SHALL NOT cap the number of notices per session: a session that ignores a notice receives it again after the cooldown (12 calls), and each notice is about 150 tokens that stay in context. Privacy: state files hold counters only; the ledger holds the project DIRECTORY NAME and no session id or command text and is local, mode 0600; the state and lock FILE NAMES contain the sanitised session id and agent id, so the state directory itself is private (mode 0700) and is never to be copied to a shared place.

#### Scenario: ledger content
- **WHEN** a notice is given
- **THEN** the ledger line holds exactly `at`, `project`, `run` and `context`, and no session id appears in its text

### Requirement: Consumer projects get the hook through set-deploy-hooks
`set-deploy-hooks` SHALL add a guarded `PostToolUse` command (`command -v set-hook-read-run >/dev/null 2>&1 || exit 0; exec set-hook-read-run`) to a project's first matcher-less `PostToolUse` entry once, SHALL count it in its "already canonical" check, SHALL leave hand-authored entries untouched, and SHALL add no twin on a second run or next to the project-bin form of the same hook. `install.sh` SHALL link the command.

#### Scenario: a tree canonical before this hook
- **WHEN** `set-deploy-hooks` runs on a tree that lacks the hook, twice
- **THEN** the guarded command is present exactly once and the second run changes nothing
