# agent-question-relay Specification

## Purpose
An interactive agent's blocking question (`AskUserQuestion`) relayed, while this machine's
switch is on, to an operator-configured outbound — a two-way command that brings the answer
back, or a notify-only webhook — with the terminal as the fallback in every failure, and the
fleet header carrying the switch, what is waiting, and a release back to the terminal.

## Requirements

### Requirement: The relay is off by default, and off changes nothing

The relay SHALL be enabled only by the machine's local configuration key
`question_relay.enabled`. When it is not `true` and automatic answers are off as well, the hook
SHALL exit 0 with no output and without starting any other process, so the question is shown at the
terminal as it would be without the hook. When it is not `true` and automatic answers are on, the
hook SHALL act as `local-auto-mode` says, and nothing SHALL be sent to a configured outbound.

#### Scenario: Switch off

- **WHEN** an agent calls `AskUserQuestion` and neither `question_relay.enabled` nor `auto_answer.enabled` is true
- **THEN** the hook exits 0 with no output and the picker appears at the terminal

#### Scenario: Relay off, automatic answers on

- **WHEN** an agent calls `AskUserQuestion` with the relay off and automatic answers on
- **THEN** the configured outbound is not run

### Requirement: An incomplete configuration is reported, never completed by guess

The relay SHALL read its outbound from local configuration only: `question_relay.target`
(`command` or `webhook`), and for `command` the command line in `question_relay.command` and
the audience in `question_relay.audience`; for `webhook` the URL in
`question_relay.webhook_url`. The framework SHALL NOT supply a default audience, command or
URL. A configuration missing a required key SHALL be reported by name, and the hook SHALL
release the question, unless Auto Mode is on: then the question is decided in local mode
(`local-auto-mode`), and the missing key is still reported by the switch and the dashboard.

#### Scenario: Audience missing

- **WHEN** the relay is on with target `command` and no `question_relay.audience`, and Auto Mode is off
- **THEN** the hook releases the question, logs the missing key, and the fleet's readiness
  names `question_relay.audience` as missing

### Requirement: A two-way outbound receives an envelope and the answer comes back

For target `command`, the hook SHALL pass the outbound, on stdin, a JSON object
`{"questions": [...]}` with one entry per question in the tool call, each carrying `id` (the
same for every question of one call, unique per call), `key` (`Q1`, `Q2`, …), `question`,
`optionsList` (the option labels as an array, never a joined string), `multi`, `audience`
(from configuration), `source` (the project and agent label), and `valasz_tar` (the local
directory where this relay expects the answer). The hook SHALL then wait until a file
`<valasz_tar>/<id>__<key>.json` with a non-empty `valasz` field exists for every question,
and SHALL answer the tool call by returning `permissionDecision: "allow"` with the original
input plus `answers`, mapping each question's text to its answer text.

An answer file MAY carry `forras` (where the answer came from, e.g. `discord`), `by` (an
automated writer, e.g. `auto-answer`), `reason` (for an automated writer, why it chose the
answer, B-362), and `hogyan` (how it was decided, e.g. `reply`). When
a question's answer file carries a non-empty `forras` (or `by` when `forras` is absent), the
delivered `answers` value for that question SHALL mark it — the answer text with a short
provenance suffix (`[via <source>]`, or `[via auto-answer — <reason>]` when `by` is
`auto-answer` and `reason` is present) — so a session and the fleet state reader can tell an
answer that arrived through a channel or the auto-answer decider from one typed at the
terminal. Operator files without those fields are delivered verbatim. Delivery helpers
(`deliver_answer` and `deliver_answers`) SHALL accept `call_id` and refuse to write when the
session's current waiting record has moved on to a different call (B-346).

#### Scenario: Answered on the channel

- **WHEN** the relay is on, the outbound accepts the envelope, and answer files arrive for
  every question
- **THEN** the hook returns the answers and the agent continues without a picker

#### Scenario: Several questions in one call

- **WHEN** a call carries two questions and only the first answer has arrived
- **THEN** the hook keeps waiting

#### Scenario: A provenance-marked answer is distinguishable

- **WHEN** an answer file carries `{"valasz": "Yes", "forras": "discord", "hogyan": "reply"}`
  and another question's file carries only `{"valasz": "No"}`
- **THEN** the delivered answers carry the provenance suffix on "Yes" and none on "No"

#### Scenario: An auto-answer decider reply carries its writer mark

- **WHEN** an answer file carries `{"valasz": "TEAL", "by": "auto-answer"}`
- **THEN** the delivered answer carries `[via auto-answer]` so the session and fleet state
  reader distinguish it from an operator answer

### Requirement: Every failure releases the question to the terminal

The hook SHALL release the question (exit 0, no output, so the picker appears) when: the
outbound command is missing or exits non-zero; the wait reaches
`question_relay.timeout_s` (default 3300 s, below the hook's own timeout; 150 s in local mode); the switch is
turned off while waiting; or the waiting record's release marker is set. A released question
SHALL never be answered by the relay afterwards, and an answer arriving later SHALL be
ignored. Diagnostics SHALL name the reason and the counts, never the question text.

#### Scenario: Outbound fails

- **WHEN** the outbound command exits non-zero
- **THEN** the hook releases at once and the picker appears

#### Scenario: Switch turned off while waiting

- **WHEN** a question is waiting on the channel and the switch is turned off
- **THEN** the hook releases within its poll interval

#### Scenario: Released from the fleet

- **WHEN** the reader chooses "answer here instead" on a waiting question
- **THEN** the hook releases within its poll interval and the picker appears

### Requirement: A waiting question is recorded where the fleet can read it

While a question waits on a two-way outbound, the hook SHALL keep a waiting record under the
relay's state directory naming the session id, the project, the working directory, the number
of questions, the target, and when it started — and SHALL NOT write the question or option
text into it. The record SHALL be removed when the question is answered or released.

#### Scenario: Waiting record lifecycle

- **WHEN** a question is handed to a two-way outbound
- **THEN** a waiting record exists for its session until the answer arrives or the question
  is released, and it holds no question text

### Requirement: A webhook outbound notifies and releases

For target `webhook`, the hook SHALL post one message to `question_relay.webhook_url` and
release the question at once. By default (`question_relay.webhook_detail` unset or
`minimal`) the message SHALL name the project, the agent label and each question's short
`header`, and SHALL NOT carry the question text or options; with `full` it SHALL also carry
them. A failed post SHALL be logged and SHALL NOT delay the release.

#### Scenario: Minimal notice

- **WHEN** an agent asks with the relay on and target `webhook` at the default detail
- **THEN** the webhook receives the project, agent and headers only, and the picker appears

### Requirement: The fleet header carries the switch and what is waiting

The fleet header SHALL show the relay switch with its state. When the configuration is
incomplete, the switch SHALL be shown as not ready and name the missing keys; turning it on
SHALL be refused. While questions wait on the channel, the header SHALL show their count
without opening anything, and a list SHALL name each waiting question's project and session
age, with a control that releases it to the terminal.

#### Scenario: Turning the relay on

- **WHEN** the configuration is complete and the reader turns the switch on
- **THEN** `question_relay.enabled` becomes true and the header shows it on

#### Scenario: Not ready

- **WHEN** the configuration lacks a required key
- **THEN** the switch cannot be turned on and its title names the missing key

#### Scenario: Waiting count

- **WHEN** two questions wait on the channel
- **THEN** the closed header shows 2 waiting

### Requirement: The hook reaches every project

`set-deploy-hooks` SHALL add the relay hook as a `PreToolUse` entry with matcher
`AskUserQuestion` and a timeout of 3600 s, merged by matcher like the other base hooks, and
idempotently.

#### Scenario: Deploy twice

- **WHEN** hooks are deployed to a project twice
- **THEN** its settings hold exactly one relay hook entry

### Requirement: The header names the projects the relay cannot reach

The relay payload SHALL carry `unwired`: every registered, non-archived project whose
directory exists and whose settings — the project's `.claude/settings.json`, its
`.claude/settings.local.json`, or the user-level `~/.claude/settings.json` — do not wire
`set-hook-question-relay` as a `PreToolUse` hook whose matcher covers `AskUserQuestion`, or
`set-hook-wait-detect` as a `Stop` hook, each entry naming the project and which hooks are
missing. A settings file that cannot be parsed SHALL count as wiring nothing. `ready` SHALL
keep its meaning. While the relay is on and the list is not empty, the closed fleet header
SHALL show the count, the switch's title SHALL NOT describe the relay as reaching every
agent, and the relay detail SHALL list each project with its missing hooks. A payload
without the field SHALL render as an empty list.

#### Scenario: A project with a hand-authored hook chain

- **WHEN** the relay is on and one registered project's settings wire neither hook
- **THEN** the payload's `unwired` names that project with both hooks missing, and the closed
  header shows 1 unwired project

#### Scenario: Wired at user level

- **WHEN** the user-level settings wire both hooks
- **THEN** no project is listed as unwired

#### Scenario: Relay off

- **WHEN** the relay is off and a project is unwired
- **THEN** the closed header shows no unwired marker

### Requirement: A project taken into the fleet is wired machine-locally

`set-project register` and `POST /api/projects` SHALL, after registering a project whose
directory exists, add each relay hook it lacks — the `AskUserQuestion` relay hook and the
wait-detect `Stop` hook — to the project's `.claude/settings.local.json`, merged into that
file's existing content. A hook already wired in the user-level, project or local settings
SHALL NOT be added again. The project's tracked `.claude/settings.json` and `.gitignore`
SHALL NOT be written; the local file SHALL be kept out of git through the clone's
`.git/info/exclude` when no ignore rule already covers it. A local file that cannot be parsed
SHALL NOT be overwritten. A wiring failure SHALL NOT fail the registration.
`set-relay-wire` SHALL apply the same wiring to named directories or, with `--registered`,
to every registered project the relay lists as unwired.

#### Scenario: Registering a repository without deploy

- **WHEN** a git repository with no `.claude/` directory is registered with
  `set-project register`
- **THEN** its `.claude/settings.local.json` wires both hooks, `git status` shows no change,
  and the relay lists no unwired project for it

#### Scenario: The project already wires one hook

- **WHEN** the project's `settings.json` already wires the relay hook
- **THEN** only the wait-detect hook is added to the local file

#### Scenario: An unreadable local file

- **WHEN** the project's `.claude/settings.local.json` is not valid JSON
- **THEN** it is left byte-for-byte unchanged and the registration still succeeds
