## IN SCOPE
- One Discord post a day with a capped selection of open threads
- What the post carries and what it never carries
- Setup, preview, status, removal
- Pausing the push when the owner drops most of what it shows

## OUT OF SCOPE
- Acting on a thread from Discord
- A model ranking threads
- The now card's own rules (see the `fleet-now-card` delta)

## ADDED Requirements

### Requirement: One post a day lists a capped selection
Once a day at `threads.push.hour`, the push SHALL post one message to the channel given to
`set-threads setup --channel <id>`, through the question relay's bot. The selection SHALL be,
across all projects not matched by `threads.push.skip`, the `threads.push.oldest` (default 3)
oldest and the `threads.push.newest` (default 3) newest open threads that have an ask and are
not `later`, `in-progress` or `handed-over`. The post SHALL also say how many open threads there
are in total. When the selected ids equal those of the last post, nothing SHALL be posted.
Without a channel set, nothing SHALL be posted.

#### Scenario: Forty open threads
- **WHEN** forty open threads have an ask and the defaults apply
- **THEN** the post lists six threads and says "40 open"

#### Scenario: Nothing new since yesterday
- **WHEN** today's selection has the same ids as yesterday's post
- **THEN** no message is posted today

#### Scenario: No channel
- **WHEN** `set-threads setup --channel` was never run
- **THEN** the push posts nothing and `set-threads status` says the push is not set up

### Requirement: The post carries the ask and nothing verbatim
Each line of the post SHALL carry the project's name, the thread's age and its ask. The post
SHALL NOT carry a quote, a pointer, a file path, a session id or a candidate. A project matched
by `threads.push.skip` SHALL NOT be named in the post, and its threads SHALL NOT be counted in
the post's total.

#### Scenario: A thread with a long quote
- **WHEN** a selected thread has a quote of forty words
- **THEN** the post line shows project, age and ask, and no word of the quote that is not also in the ask

#### Scenario: A skipped project
- **WHEN** a project matches `threads.push.skip` and holds the oldest open thread
- **THEN** the post does not name that project and its thread is not selected

### Requirement: The push pauses when most of what it shows is dropped
The push SHALL count the owner's actions on threads it has shown on Discord or the now card.
When more than half of the last 20 such actions were Drop, the Discord post and the now card
source SHALL stop, and `set-threads status` and the fleet header SHALL say that the push is
paused as noisy. `set-threads push --resume` SHALL start them again and reset the count. A pause
SHALL NOT stop the scan, the finder or the judge.

#### Scenario: Eleven drops in the last twenty actions
- **WHEN** eleven of the owner's last twenty actions on pushed threads were Drop
- **THEN** no post is made the next day and the header marks the threads count as paused

#### Scenario: Resume
- **WHEN** the owner runs `set-threads push --resume`
- **THEN** the next daily post is made and the action count starts again

### Requirement: Preview, status and removal
`set-threads push --preview` SHALL print the message that would be posted and post nothing.
`set-threads status` SHALL say whether a channel is set, when the last post was made, and
whether the push is paused. `set-threads setup --channel --remove` SHALL clear the channel.

#### Scenario: Preview
- **WHEN** the owner runs `set-threads push --preview`
- **THEN** the message text is printed and nothing reaches Discord
