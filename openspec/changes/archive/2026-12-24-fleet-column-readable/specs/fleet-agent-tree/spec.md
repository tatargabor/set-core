## ADDED Requirements

### Requirement: A project and each of its agents take one line
A project row SHALL be one line: the name, the state counts, and how long its stillest agent has been still. What is wired into the project and which sources know it SHALL be shown under the selected project only; that these could not be measured SHALL be marked on every row it is true of. A sub-row SHALL be one line, naming the worktree or a branch other than the trunk; the open agent's sub-row SHALL say its branch in full. A line that does not fit the column's width SHALL wrap, and SHALL NOT drop a count.

#### Scenario: Two agents, one in a worktree
- **WHEN** a project has one agent in its root checkout on `main` and one in a worktree, and neither is open
- **THEN** the first shows only its name and stage, and the second also names its worktree

## MODIFIED Requirements

### Requirement: Each agent sub-row renders its stage as a numbered-circle pipeline

The sub-row of the OPEN agent SHALL render the agent's resolved flow on its own line beneath the
agent's name, and every other sub-row SHALL say in short, on the name's line, the number of the
current stage, how many there are, and the stage's name (amended 2026-12-24 at the user's request:
the list was still too tall). The flow is rendered as NUMBERED CIRCLES connected in declared order — circle 1 is the flow's first stage,
the highest number its last (amended 2026-08-30 at the user's request: *"little circles like
1-2-3-4-5-6-7 where 1 is the start and the last is the final — more representative than just
the name"*). Completed circles, the current circle, and pending circles SHALL be visually
distinct at a glance (one visual weight per meaning — one style means done, one means running,
one means pending, consistently across every sub-row). The current stage's NAME SHALL be
rendered beside the circles, so nothing load-bearing depends on hover; every circle SHALL carry
its stage name as hover text. A value outside the flow SHALL be marked, never dropped. The
pipeline SHALL stay legible at sub-row height and SHALL NOT depend on hover or expansion to
show the current stage.

#### Scenario: Mid-flow agent reads at a glance

- **WHEN** the open agent is resolved at position `apply` of the flow `[proposal, design, apply, verify, archive]`
- **THEN** the pipeline renders five circles numbered 1–5 with connectors, circles 1 and 2 in
  the completed style, circle 3 (apply) in the running style, circles 4 and 5 in the pending
  style, and the name `apply` rendered beside the circles

#### Scenario: An agent that is not open says it in short

- **WHEN** an agent that is not open is resolved at position `apply` of the same flow
- **THEN** its line ends with `3/5 apply` and no circles are drawn

#### Scenario: Nothing started renders the empty state

- **WHEN** an agent carries a gap because nothing was ever started for it
- **THEN** the strip renders the empty state — visibly different from any resolved position, and
  different again from a gap caused by a resolution failure

#### Scenario: An outside-the-flow value is marked on the strip

- **WHEN** an agent's stage value does not appear in its flow
- **THEN** the strip shows the value distinctly marked as outside the flow, alongside the full
  declared flow, and never drops either the value or the flow

#### Scenario: A declared flow renders in the producer's own stages

- **WHEN** a project declares a flow whose stage names are not OpenSpec stages
- **THEN** the open agent's pipeline renders one circle per producer stage in the declared order,
  each carrying its producer stage name, with the same done/running/pending mechanics as the
  derived flow, and the current stage's producer name rendered beside the circles
