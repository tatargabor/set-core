# efficiency-review — periodic measured review of how finished work was produced

## IN SCOPE

- The trigger: after archiving a change (or every third archived change on a fix-heavy
  run), and at a wave close.
- The measured packet: what the review may read, and that every field carries its
  measurement.
- The reviewer lane: no-tools reviewer on the cheapest allowed model, with an explicit,
  recorded fallback (never silent).
- The output contract: few lines, ONE proposal, the number behind it, and a named owner for
  the proposal.
- The routing: a family/framework proposal leaves the tree over the bus; a project-local
  one stays in the tree.
- Deployment to consumer trees through the existing skill deploy.

## OUT OF SCOPE

- A compiled packet-builder CLI (a `set-usage --change` view or `set-efficiency` tool) — a
  named follow-up; v1 gathers the packet with tools that already ship.
- Automating the trigger (a hook or cron that runs the review) — v1 measures compliance of
  the written trigger instead.
- Any deployment execution or production action the proposal might imply — the framework
  never ships; it proposes.
- Blocking gates: the review is advisory; nothing may merge-block on its output.

## ADDED Requirements

### Requirement: The review runs at defined, written triggers

The framework SHALL define when an efficiency review runs: after archiving a change — or
after every third archived change when the run is fix-heavy — and at the close of a wave.
The trigger SHALL be written in a rule every consumer tree loads, pointing at the skill
that carries the procedure. The trigger is advisory: it SHALL NOT block an archive that
skips it.

#### Scenario: A change is archived

- **WHEN** a session archives an OpenSpec change in a tree that carries the deployed rules
- **THEN** the loaded rule names the efficiency review and its skill, and states the
  cadence (per archive, every third on a fix-heavy run, wave close)

#### Scenario: The review is skipped

- **WHEN** a session archives without running the review
- **THEN** nothing blocks the archive, and the next review still covers the skipped change
  (its measurements stay in git and the transcripts)

### Requirement: The packet is measured input only

The review's input SHALL be a packet of measured fields, and the skill SHALL carry the
command that produces each field. The packet SHALL align, field for field, with the family
baseline's packet (commits by class; window commits/changes/tags; per-change task/proof
evidence; session token totals, deduplicated per request id, with per-model split when the
transcript scan is run). Fields whose source a plain tree lacks (an apply-cycle ledger)
SHALL be marked optional, not invented. The review SHALL NOT read free text of the work
itself as a substitute for a measurement.

#### Scenario: The packet is built on a plain set-* tree

- **WHEN** the review runs in a tree with no apply-cycle ledger
- **THEN** the packet contains the measured fields that tree can produce, names the tool
  for each, and leaves the ledger fields out rather than approximating them from prose

#### Scenario: A field's number is questioned

- **WHEN** any line of the output states a cost or a count
- **THEN** the packet's field for it names the command that produced the number, so the
  claim can be re-run rather than trusted

### Requirement: The reviewer runs without tools, on the cheapest allowed model

The reviewer SHALL receive the packet as its only input (a no-tools run) so the review
measures the packet, not the reviewer's own browsing. The reviewer SHALL run on the
cheapest model the tree is allowed to use — GLM first where the tree is GLM-allowed (the
public set-* trees), and never on customer content. A fallback to the next model SHALL be
explicit and recorded in the output; a silent fallback SHALL NOT happen.

#### Scenario: GLM is allowed and has credit

- **WHEN** the review runs in a GLM-allowed tree and the GLM check passes
- **THEN** the reviewer runs on GLM without tool access, and the output records the model

#### Scenario: GLM fails

- **WHEN** the GLM run exits with its defined failure code (empty credit, rate limit)
- **THEN** the review re-runs the same packet on the fallback model and the output says
  which model produced it and why GLM was skipped

### Requirement: The output is few lines and exactly one proposal

Each review SHALL produce a short findings file: the pattern that cost the most (a tool, a
method, a missing framework piece, or a misuse), and exactly ONE proposed change to the
framework or the process, with the number behind it. The proposal SHALL name its owner:
the project's own tree, the family baseline, or the set-* framework. The file SHALL land in
`docs/efficiency/` named by date and subject.

#### Scenario: The review found two candidate proposals

- **WHEN** the measurements support more than one improvement
- **THEN** the file records the runner-up in one line and proposes exactly one, so each
  review stays decision-grade

### Requirement: A proposal for shared machinery leaves the tree

A proposal whose owner is the family baseline or the set-* framework SHALL be sent over the
bus to the owning project's desk as a batched request; the findings file SHALL record that
it was sent. A proposal owned by the tree itself SHALL become a task or a change in the
tree, never an open loop in a chat.

#### Scenario: The proposal belongs to the framework

- **WHEN** the review concludes the cost lives in framework machinery another project owns
- **THEN** the session sends the proposal to that owner's desk over the bus (batched) and
  the findings file names the bus entry

### Requirement: The no-cd habit is written where every tree reads it

Because a compound `cd <dir>; <cmd>` can trip Claude Code's own Bash permission check even
when every configured hook allows the command — measured to stop an operator's phone while
permissions were bypassed — the deployed efficiency rule SHALL carry the habit: start at the
project root, address another tree with `git -C <path>` or absolute paths, and never prefix
a command with `cd`.

#### Scenario: An agent composes a command for another tree

- **WHEN** the loaded rule is in effect and the agent needs a command against a sibling
  checkout
- **THEN** the written habit it reads is `git -C <path>` / absolute paths, not a `cd`
  prefix
