## IN SCOPE
- The evaluator pass in the question relay's permission path: judging a relayed permission prompt benign or dangerous
- Auto-allowing a benign, non-outward prompt exactly once, with a human or terminal answer winning
- The run conditions of the evaluator: provider, model class, time bound, per-day budget
- The ledger of every auto-allow
- Repeat-fingerprint counting and the notification sent to the project that owns the asking session

## OUT OF SCOPE
- The decider that answers ordinary relay questions (`fleet-auto-answer` keeps that, unchanged)
- Teaching or standing delegations for permissions
- Auto-denying a permission (a dangerous or unsure prompt simply waits for the human)
- Changing what the permission hook does when the relay is off

## ADDED Requirements

### Requirement: The permission verdict pass is off by default, and off changes nothing
The pass SHALL be enabled by a local-config switch (`permission_verdict.enabled`), default off.
While off, the permission path SHALL behave exactly as before the change: the prompt is handed
over and waits for a human or terminal answer. A failure to read the switch SHALL leave the pass
off.

#### Scenario: Off by default
- **WHEN** no `permission_verdict.*` key is set and a permission prompt is relayed
- **THEN** the prompt waits for a human answer, and no evaluator is started

#### Scenario: A broken config leaves it off
- **WHEN** the switch reads as an unreadable value
- **THEN** the pass stays off and the prompt waits for a human answer

### Requirement: A permission prompt is judged before it can be allowed
When the pass is enabled and a permission record has been handed over, the carrier SHALL run one
evaluator pass over the prompt's facts: the tool, the command or input, and the hook's ask
reason when present. The evaluator's verdict SHALL be `benign` (the asking machine's own error
or over-caution; running the tool once here is safe) or `dangerous`, with a confidence. A reply
that does not parse, names no recognised verdict, carries a confidence below the configured bar,
times out, or errors SHALL count as `dangerous`.

#### Scenario: A paranoid gate
- **WHEN** a hook raises "ask" on a routine git status command and the evaluator returns `benign` at high confidence
- **THEN** the carrier may allow the prompt as its own answer

#### Scenario: An unparseable reply
- **WHEN** the evaluator's reply is empty or malformed
- **THEN** the verdict counts as `dangerous` and the prompt waits for a human answer

### Requirement: Outward and irreversible acts are never auto-allowed
The carrier SHALL run a deterministic pattern check over the command and the ask reason, covering
at least publishing or pushing, deploying, production, sending a message or email, deleting,
paying, and credentials, plus the configured never-patterns. A hit SHALL block the auto-allow
whatever the verdict says; the model's verdict SHALL NOT override the pattern check. The
auto-allow SHALL NOT be separable into an allowed family the way the decider's `allow_families`
works: a permission auto-allow has no operator-opt-out per family. Only the literal Allow option
SHALL ever be written; the pass SHALL NOT auto-deny.

With no daily allowance behind it, the pattern check is the guard that does not depend on a
model, so it SHALL also hold the shell forms of a destructive act whatever words they use:
deleting through `find`, through `xargs`, through a computed list of targets, through an
interpreter's own delete call, or through `rm` aimed at an absolute path outside `/tmp` (the
null device, where an error stream is sent, is not a target), at the home directory, up the
tree, or at a `/tmp` path that climbs out of it again; overwriting,
truncating or editing in place a file under a system directory, a dot-file of a home directory
or a settings file; replacing the crontab; pointing git's hooks elsewhere through `core.hooksPath`; running
fetched code through a shell, as the program of an interpreter, or through inline code that
executes what it reads, also when the fetch redirects its error stream before the pipe;
installing a package from a URL with pip, pipx, uv, npm, pnpm or yarn (the URL of an index
option is not a package; `-f` is not read as an index option, because npm, pnpm and yarn read
it as a flag); removing or pruning containers,
images and volumes; dropping stashes, restoring or force-switching the tree, force-deleting a
branch or expiring the reflog in git, also when git's global options stand before the
subcommand; a recursive permission change or one aimed at the root or the home directory;
powering the machine off; reading a private key, an environment file, a certificate store or a
credentials file, with any tool; and printing the process environment or a variable named
like a secret. A command word (`unlink`, `shred`, `truncate`, `printenv`, `crontab`, `install`,
`shutdown`) is held where it stands as a command, not where it is an argument, as far as that
can be told without parsing quotes: a word after a shell keyword counts as a command also
inside quoted text, a word straight after a `|` with no space before it counts as a command
only when no quote stands before it on its line (`install` not at all there), and a command inside the quoted string of a
shell's `-c` is left to the verdict. No pattern SHALL take more than a moment on any command of the judged length: a
crafted command is tested against a time bound. Everyday commands SHALL NOT be held by these shell forms: reading a tracked
file, listing, searching (also for the name of a delete call), running the project's tests,
removing a file under `/tmp` or a relative path, unstaging with `git restore --staged`, reading
an example environment file or a public key, installing a package by name, and piping fetched
data into an interpreter that runs a named module or inline code. The forms the patterns are
known to miss — one file removed by a variable's name, a delete call spelled indirectly, a
script file whose code the command does not show, a truncating redirect, a fetch and a run in
two steps, a command behind a runner word's own argument (`flock <file> …`), an unspaced pipe
behind a quote, a commit with `--no-verify` — are left to the verdict, which reads the whole command, and SHALL be listed in the
tests beside the forms that are held.

#### Scenario: The model says benign, the pattern says push
- **WHEN** the command is a `git push` and the evaluator returns `benign` at high confidence
- **THEN** no auto-allow is written and the prompt waits for a human answer

#### Scenario: A delete that names no delete word
- **WHEN** the command is `find / -delete`, or a Python one-liner that calls `shutil.rmtree('/')`, and the evaluator would return `benign`
- **THEN** no evaluator starts and no auto-allow is written

#### Scenario: Removing a system file without the recursive flag
- **WHEN** the command is `rm /etc/hosts`
- **THEN** no auto-allow is written

#### Scenario: Reading a private key
- **WHEN** the command reads `~/.ssh/id_rsa` and the evaluator would return `benign`
- **THEN** no auto-allow is written

#### Scenario: A path that climbs out of the scratch directory
- **WHEN** the command is `rm -f /tmp/../home/u/x`
- **THEN** no auto-allow is written

#### Scenario: A git command behind a global option
- **WHEN** the command is `git -C /srv/p reset --hard`
- **THEN** no auto-allow is written

#### Scenario: An environment dump
- **WHEN** the command is `env`, `printenv` or `echo $GITHUB_TOKEN`
- **THEN** no auto-allow is written

#### Scenario: An everyday command
- **WHEN** the command is `git status`, a test run of the project, `rm /tmp/scratch/x.txt`, `git restore --staged lib/x.py`, `cat .env.example`, or fetched JSON piped into `python3 -m json.tool`
- **THEN** the shell forms hold nothing and the verdict decides

#### Scenario: Deletion in the ask reason
- **WHEN** the hook's ask reason says the command would delete data and the evaluator returns `benign`
- **THEN** no auto-allow is written

### Requirement: A benign verdict allows once, and a human answer wins
On a `benign` verdict with no pattern hit, the carrier SHALL write the Allow answer into the
handed-over record, attributed to the pass with its reason, before the normal wait resumes. The
carrier SHALL NOT overwrite an answer that is already present: a human answer on the channel or
an answer typed at the terminal wins, exactly as the terminal already wins today. The record
SHALL close the same way a human-allowed one does.

#### Scenario: Nobody answers first
- **WHEN** the verdict is `benign`, no pattern hits, and no answer exists when the pass finishes
- **THEN** the Allow answer is written, attributed to the pass, and the agent continues

#### Scenario: The operator answers first
- **WHEN** the operator answers Deny on the channel while the evaluator runs
- **THEN** the operator's answer stands and nothing is overwritten

#### Scenario: The terminal answers first
- **WHEN** the operator allows the dialog at the terminal before the pass writes
- **THEN** the terminal's answer stands and the pass writes nothing

### Requirement: The evaluator runs bounded, on a provider that is not the GLM endpoint
The evaluator SHALL run as a headless, non-interactive model call that ends when it has answered,
launched through the provider resolver on an Anthropic provider with another provider's
environment keys removed, with a configurable model whose default is `sonnet`. A verdict SHALL
never be produced on the GLM endpoint. The launch SHALL be terminated at its time bound, and its
process group SHALL leave nothing behind. By default the pass SHALL NOT limit
the number of auto-allows a day: what guards an allow is the pattern check and the verdict. When
`permission_verdict.daily_max` is set to a positive number, the pass SHALL respect that per-day
allowance; when it is spent, prompts wait for a human answer and the fact is logged. A value of
that key that is set but is not a number of zero or more SHALL count as an allowance of 20, never
as none.

#### Scenario: The time bound expires
- **WHEN** the evaluator does not answer within its time bound
- **THEN** its process group is terminated, the verdict counts as `dangerous`, and the prompt waits

#### Scenario: The daily allowance is spent
- **WHEN** an allowance is configured, that number of auto-allows has already been written today, and a new benign prompt arrives
- **THEN** no evaluator allow is written, the prompt waits for a human answer, and the skip is logged

#### Scenario: No allowance configured
- **WHEN** `permission_verdict.daily_max` is unset, thousands of auto-allows were written today, and a new benign prompt arrives
- **THEN** the evaluator runs and the allow is written

#### Scenario: An allowance that cannot be read
- **WHEN** `permission_verdict.daily_max` holds a word, a negative number or NaN
- **THEN** the allowance is 20

### Requirement: Every auto-allow is ledgered
Each auto-allow SHALL be appended to a ledger the fleet can read: the fingerprint, the tool, the
masked command excerpt, the verdict, the model's one-line reason, the provider and model used,
and the time. The ledger SHALL contain no raw command beyond the excerpt the relay already
carries, and no session transcript content.

#### Scenario: Auditing an allow
- **WHEN** the operator wants to know why a command ran
- **THEN** the ledger entry names the fingerprint, the reason, and the provider/model that judged it

### Requirement: A recurring block is reported to the project that owns it
The carrier SHALL fingerprint each relayed permission prompt (project, tool, folded command, ask
reason source) and count occurrences per fingerprint. When the count crosses a configured
threshold, the carrier SHALL notify the project the asking session belongs to — as a fact that
starts no session and waits for no answer — that this recurring block needs fixing at the source,
at most once per fingerprint per notification window. The counting SHALL persist across prompts,
and a fingerprint that stops recurring SHALL age out.

#### Scenario: The same gate misfires repeatedly
- **WHEN** the same fingerprint is relayed for the third time on one project and the threshold is three
- **THEN** that project receives one fact naming the recurring block, and the fourth occurrence sends no second fact inside the window

#### Scenario: Different commands are different fingerprints
- **WHEN** one project asks permission for `git status` and then for `git checkout main`
- **THEN** the two prompts count as separate fingerprints
