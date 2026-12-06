## ADDED Requirements

### Requirement: Judged threads are a framework source with a daily cap

The card SHALL take open threads of the thread ledger that carry an ask as a framework source,
placed after every other framework source, oldest first. At most `threads.card_max` (default 3)
thread items SHALL enter the card per day; with `threads.card_max` set to 0 none SHALL. A thread
that is `later`, `in-progress` or `handed-over`, a candidate, and a rejected record SHALL NOT
enter the card. The source SHALL stop while the thread push is paused as noisy.

A thread item SHALL show the project, the ask and the thread's age, and SHALL offer **Continue**
(start an agent on the thread), **Not needed** (drop the thread with the one line the owner
writes), **Later** (held by the card, as for any item) and **Delegate** (hand the thread over to
a project the owner names). The card SHALL read the ask from the ledger when it shows the item
and SHALL hold only the thread's id in its own state.

#### Scenario: Five threads waiting and a cap of three
- **WHEN** five open threads carry an ask and `threads.card_max` is 3
- **THEN** three thread items enter the card today, the oldest first, after the other framework sources

#### Scenario: Continue from the card
- **WHEN** the owner chooses Continue on a thread item
- **THEN** an agent starts on that thread and the item leaves the card

#### Scenario: Not needed
- **WHEN** the owner chooses Not needed and writes "done by hand last week"
- **THEN** the thread is closed as dropped with that reason

#### Scenario: A candidate
- **WHEN** the ledger holds only unjudged candidates
- **THEN** no thread item enters the card

#### Scenario: The push is paused
- **WHEN** the thread push is paused as noisy
- **THEN** no new thread item enters the card
