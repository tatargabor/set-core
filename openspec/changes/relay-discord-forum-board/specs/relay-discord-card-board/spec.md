## MODIFIED Requirements

### Requirement: Board mode is the default and log mode keeps the old behaviour
The bridge SHALL read `relay_discord.mode` from machine-local config. `log` and `forum` SHALL be
taken as written; an unset or unknown value SHALL mean `board`. `log` SHALL keep every behaviour
of `relay-discord-bridge` that names log mode, unchanged: the message text, the replies under a
post, and posts that stay in the channel. `forum` SHALL behave as `relay-discord-forum-board`
defines. The mode SHALL be read at each run, so switching it takes effect at the next `post` or
`poll`; a post record SHALL carry the mode it was posted in, and `poll` SHALL treat each record by
that recorded mode.

#### Scenario: Nothing configured
- **WHEN** `relay_discord.mode` is unset and a question is posted
- **THEN** it is posted as a card and its record says `board`

#### Scenario: Log mode is unchanged
- **WHEN** `relay_discord.mode` is `log` and the log-mode unit tests of the bridge run
- **THEN** they pass unchanged

#### Scenario: Mode switched with posts open
- **WHEN** a post was made in log mode and the mode is then switched to board
- **THEN** that post keeps its log-mode handling until it ends, and new questions are cards

#### Scenario: Forum is taken as written
- **WHEN** `relay_discord.mode` is `forum` and a question is posted
- **THEN** it becomes a forum post and its record says `forum`
