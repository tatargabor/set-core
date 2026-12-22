## MODIFIED Requirements

### Requirement: A GLM read answers a question about the project with a bounded, cited digest
`set-glm-read` SHALL run one headless session of the configured bulk model whose working directory is
the root of the git repository it was started in, pass it the question and any named paths, and print
only the session's final text. The prompt SHALL ask for a digest of at most the configured length
(`glm_read.max_words`, default 600 words) that cites every claim with a `file:line` reference and states
plainly what it could not find. The command SHALL exit 0 when the session answered.

#### Scenario: A question is answered from the tree
- **WHEN** `set-glm-read "where is the takeover round's error handling?"` runs inside a repository
- **THEN** a session of the bulk model runs in the repository root and its final text is printed on stdout
- **AND** the prompt it received names the word limit and the `file:line` citation rule

#### Scenario: Named paths reach the prompt
- **WHEN** `set-glm-read "summarise the failures" logs/run.txt` runs
- **THEN** the prompt names `logs/run.txt` as the material to read first

#### Scenario: A named path the reader cannot see
- **WHEN** a named path does not exist or lies outside the repository, and the bulk model runs on agy
- **THEN** no session starts, stderr names the path, and the exit code is 1

#### Scenario: Not inside a repository
- **WHEN** the command runs on agy in a folder that is not a git repository
- **THEN** no session starts and the exit code is 3

### Requirement: A GLM read cannot change anything
The reading session SHALL be unable to edit files or reach the network. On agy, the deny list SHALL
cover file writes, commands, MCP and network actions, and the prompt SHALL say that there is no shell
and no git. On GLM, only read tools SHALL be allowed (`Read`, `Grep`, `Glob`, and read-only `git`
subcommands: `log`, `show`, `diff`, `status`, `blame`) with every editing and networked tool
disallowed. The prompt SHALL state that the reader gives no verdict and writes nothing.

#### Scenario: The tool list is read-only
- **WHEN** the command builds a GLM session's arguments
- **THEN** `--allowedTools` lists only the read tools above and `--disallowedTools` names `Edit`, `Write`, `NotebookEdit`, `WebFetch` and `WebSearch`

#### Scenario: The deny list on agy
- **WHEN** the command builds an agy session's arguments
- **THEN** its settings deny `write_file(*)`, `command(*)`, `mcp(*)`, `read_url(*)`, `execute_url(*)` and `download_url(*)`

### Requirement: Exhausted GLM credit is a distinct exit, so the caller falls back
When the reading session fails because the provider's credit or quota is used up, `set-glm-read` SHALL
exit with code 4 and print one line telling the caller to use Sonnet instead. Any other failure,
including an empty answer, SHALL exit non-zero.

#### Scenario: Out of credit
- **WHEN** a GLM session fails with an error containing `[1113]`
- **THEN** the exit code is 4 and stderr says GLM is out of credit and to use Sonnet

#### Scenario: Out of quota on agy
- **WHEN** an agy session fails with a quota error
- **THEN** the exit code is 4 and stderr says to use Sonnet

#### Scenario: An empty answer
- **WHEN** an agy session ends without a successful result
- **THEN** the exit code is 1 and stderr says the read did not answer
