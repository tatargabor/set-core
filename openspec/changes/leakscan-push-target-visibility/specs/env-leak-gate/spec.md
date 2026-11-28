# env-leak-gate — push-target visibility (B-271)

## ADDED Requirements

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
