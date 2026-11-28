## IN SCOPE
- A request sent now and handled later, together with others for the same project
- When a held request is released, and to which desk
- Holding a raw fan-out of requests into many relation rooms
- Showing held requests so none is hidden

## OUT OF SCOPE
- Deciding automatically whether a single request is urgent (the sender decides with `--batch`)
- Batching answers, facts or questions to the person
- Merging several requests into one text — the desk reads each one on the bus

## ADDED Requirements

### Requirement: A batched request is sent now and held
`set-fleet-ask <project> "<request>" --batch [daily|release]` SHALL send the request on the bus at once, from the sender's seat, addressed to the project by name. It SHALL record an engagement in the state `held`, with the hold mode and the time it will be released. It SHALL NOT resolve or start a desk. A `held` engagement SHALL NOT count against the asker's open bound, and SHALL NOT keep a desk alive.

#### Scenario: A batched update
- **WHEN** an agent sends a request with `--batch daily`
- **THEN** the request is on the bus, an engagement in state `held` points at it with the next flush time, and no desk resolution happened

#### Scenario: Batching does not use up the bound
- **WHEN** an asker already holds the maximum number of open engagements
- **THEN** a `--batch` request is still recorded as `held`

### Requirement: A held request goes to a live desk at once
In every takeover round, a held request whose project has a live desk SHALL be released to that desk: its state becomes `open` and the desk is assigned, without starting anything.

#### Scenario: The desk is already running
- **WHEN** a project's desk is live and a request for it is held
- **THEN** the next round assigns the request to that desk and starts no agent

### Requirement: Held requests are released together when due
A held request SHALL become due at its release time: the next daily flush time (local config `fleet_batch_flush_at`, `HH:MM`, default `09:00`) for `daily` and `fanout`, or a safety bound of 7 days after it was held for `release`. When a round finds due requests, it SHALL release all of one project's due requests in that round, and they SHALL be served by one desk start.

#### Scenario: Three updates for one project at the flush time
- **WHEN** three requests for one project are due in the same round and the project has no live desk
- **THEN** exactly one desk is started, and all three engagements are assigned to it

### Requirement: A flush releases a project's held requests now
`set-fleet-ask --flush <project>` SHALL make every held request for that project due now, and SHALL print how many it released. A project with nothing held SHALL be reported as such, and nothing is started.

#### Scenario: Flush at release time
- **WHEN** a sender runs `--flush <project>` with two requests held for it
- **THEN** both are due, and the next round releases them to one desk

### Requirement: A raw fan-out is held, not started
When room adoption finds that one asker posted REQUEST or QUESTION entries into 5 or more distinct relation rooms within 5 minutes, it SHALL record those requests as `held` with mode `fanout`, instead of leaving them to start a desk each. Fewer rooms SHALL be adopted as before.

#### Scenario: A notice to twelve projects
- **WHEN** one seat posts REQUESTs into twelve relation rooms within two minutes
- **THEN** all twelve are adopted as `held` (`fanout`), and no desk is started for them before the flush time unless that project's desk is live

#### Scenario: A request to four projects
- **WHEN** one seat posts REQUESTs into four relation rooms within five minutes
- **THEN** they are adopted as `open` as before

### Requirement: A held request is visible and answerable
A held engagement SHALL appear on the relation map and in `set-fleet-ask --list`, with the state `held` and its release time. A reply linked to a held request SHALL mark it `answered`, as for an open one.

#### Scenario: Answered while held
- **WHEN** a session of the project answers a held request with a linked reply
- **THEN** the engagement becomes `answered`, and no desk is started for it later
