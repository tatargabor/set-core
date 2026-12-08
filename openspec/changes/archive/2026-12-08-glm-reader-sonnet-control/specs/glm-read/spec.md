## IN SCOPE
- `set-glm-read "<question>" [paths…]`: one headless GLM session in the current project tree
- Read-only tools only; the answer is a bounded digest with `file:line` references
- Refusal in a project whose owner forbids GLM; a distinct exit code when GLM has no credit
- The deployed model-routing rule names it as the way to read in bulk

## OUT OF SCOPE
- Writing code, editing files, committing, or returning a verdict (PASS/FAIL, approve)
- Choosing which model a fleet session runs on (machine-local `providers.json`)
- Projects that hold customer data unless their owner opts in

## ADDED Requirements

### Requirement: A GLM read answers a question about the project with a bounded, cited digest
`set-glm-read` SHALL run one headless GLM session whose working directory is the root of the
git repository it was started in, pass it the question and any named paths, and print only the
session's final text. The prompt SHALL ask for a digest of at most the configured length
(`glm_read.max_words`, default 600 words) that cites every claim with a `file:line` reference
and states plainly what it could not find. The command SHALL exit 0 when the session answered.

#### Scenario: A question is answered from the tree
- **WHEN** `set-glm-read "where is the takeover round's error handling?"` runs inside a repository
- **THEN** a GLM session runs in the repository root and its final text is printed on stdout
- **AND** the prompt it received names the word limit and the `file:line` citation rule

#### Scenario: Named paths reach the prompt
- **WHEN** `set-glm-read "summarise the failures" logs/run.txt` runs
- **THEN** the prompt names `logs/run.txt` as the material to read first

### Requirement: A GLM read cannot change anything
The GLM session SHALL be started with only read tools allowed (`Read`, `Grep`, `Glob`, and
read-only `git` subcommands: `log`, `show`, `diff`, `status`, `blame`) and with every editing and
networked tool disallowed. The prompt SHALL state that the reader gives no verdict and writes
nothing.

#### Scenario: The tool list is read-only
- **WHEN** the command builds the GLM session's arguments
- **THEN** `--allowedTools` lists only the read tools above and `--disallowedTools` names `Edit`, `Write`, `NotebookEdit`, `WebFetch` and `WebSearch`

### Requirement: A project whose owner forbids GLM is refused
`set-glm-read` SHALL refuse, before any GLM call, when the project is listed in the machine-local
`glm_read.deny` (a list of project names or `prefix*` patterns), printing the reason on stderr and
exiting with code 3. The project name SHALL be resolved the same way the heavy-run runner resolves
it (registered name, the main checkout of a worktree, else the directory name).

#### Scenario: A denied project
- **WHEN** `glm_read.deny` holds `client-*` and the command runs in a checkout registered as `client-books`
- **THEN** no GLM session starts, stderr names the deny entry, and the exit code is 3

### Requirement: Exhausted GLM credit is a distinct exit, so the caller falls back
When the GLM session's output or error stream carries the provider's out-of-credit codes
(`1113` or `1302`), `set-glm-read` SHALL exit with code 4 and print one line telling the caller
to use Sonnet instead. Any other GLM failure SHALL exit with the session's own non-zero code.

#### Scenario: Out of credit
- **WHEN** the GLM session fails with an error containing `[1113]`
- **THEN** the exit code is 4 and stderr says GLM is out of credit and to use Sonnet

### Requirement: The model-routing rule names the GLM reader
The deployed rule `templates/core/rules/model-routing.md` SHALL contain a row that sends bulk
reading — many files, logs, test output, a large diff — to `set-glm-read`, and a row that names
the steering split: Sonnet for coordinating sessions and desks, Opus as a subagent for hard code,
and a Sonnet review of every commit.

#### Scenario: The rule carries both rows
- **WHEN** the deployed rule is read
- **THEN** it names `set-glm-read` for bulk reading and Sonnet for steering sessions
