## IN SCOPE
- Finding finished milestones (archived OpenSpec changes, tags) on registered projects' default branches
- Posting each milestone once to one Discord channel through the question relay's bot
- An explicit announcement command for milestones git cannot show (a deploy)
- Noise bounds: silent baseline, roll-up, cross-machine duplicate check, filters
- Preview without posting; setup, removal, status; a user timer

## OUT OF SCOPE
- Executing or triggering a deployment (the feed only reports one that somebody announces)
- Model-written summaries of a milestone
- Reading a project's bug register or its status contract
- Fetching from remotes: the scan reads what the local clone already holds
- A screen in the fleet dashboard
- Telling other projects' agents to call `announce` (a separate, owner-approved roll-out)

## ADDED Requirements

### Requirement: A scan finds milestones committed on a project's default branch
`set-progress scan` SHALL read every registered project that is not archived in the registry and
whose path is the top level of a git repository; a path registered under two names SHALL be
read once. For each it SHALL resolve one ref: the local branch with the name
`refs/remotes/origin/HEAD` points at when that local branch exists, else the first existing of
local `main`, local `master`, else `HEAD`. A git call that fails or times out while resolving
SHALL skip the project for this scan; it SHALL NOT be read as "the branch does not exist". A milestone of kind `archive` is a directory directly under
`openspec/changes/archive/` in that ref's tree. A milestone of kind `tag` is a tag in the
repository. Uncommitted files SHALL NOT produce a milestone. A project whose path is missing,
is not a git repository, or whose git call fails or times out SHALL be skipped and counted, and
SHALL NOT stop the scan. The scan SHALL only read; it SHALL NOT fetch, write or run hooks in a
project.

#### Scenario: an archived change is committed
- **WHEN** a known project's default branch gains `openspec/changes/archive/2026-12-06-fast-login/` and a scan runs
- **THEN** one `archive` milestone for `fast-login` is found

#### Scenario: an archive that is not committed
- **WHEN** the archive directory exists only in the working tree
- **THEN** no milestone is found

#### Scenario: a registry entry marked archived
- **WHEN** a project carries `archived: true` in the registry
- **THEN** the scan does not read it

#### Scenario: a broken project
- **WHEN** one project's path does not exist and another has a new tag
- **THEN** the tag's milestone is posted and the scan reports one skipped project

### Requirement: The first sight of a project is a silent baseline
When the state holds no record of a project, the scan SHALL record every milestone the project
has at that moment as seen and SHALL post nothing for it. `setup` SHALL take this baseline for
every project before the timer is installed.

#### Scenario: a project with history is registered
- **WHEN** a project with 200 archived changes is scanned for the first time
- **THEN** nothing is posted, and a change archived afterwards is posted on the next scan

### Requirement: One message per milestone, in a fixed short shape
Each milestone SHALL be posted as one message with mentions disabled. The first line SHALL be
`<emoji> **<project>** · <item>`, where `<project>` is the registry name and `<item>` is the
change name with its leading `YYYY-MM-DD-` removed, or the tag name. The emoji SHALL be ✅ for
`archive` and 🏷️ for `tag`. For an archive, a second line SHALL carry the first item under
`## What Changes` of the archived `proposal.md` as committed at the ref: its lines joined, the
list marker removed, cut at 200 characters on a word boundary with `…`; when the proposal or the
section is absent the line SHALL be omitted. For an annotated tag the second line SHALL be the
tag's subject, when it has one and it differs from the tag name. The last line SHALL be
`-# <author> · <hash>`: the author name and the first eight characters of the hash of the oldest
commit on the ref that added a file under the archive directory, or the tagger (else the tagged
commit's author) and the tagged commit's hash. A tag name SHALL be shown whole, a leading date
included. Text that comes from a project (the proposal line, a tag subject, an announcement, an
author) SHALL NOT be able to change the message's structure: a run of three or more backticks
is reduced to one, a line start that Discord reads as a heading, quote or small text is
escaped, and `](` is escaped so no masked link is formed. The commit lookup and the proposal
read SHALL happen only for a milestone that is new, never for one already seen. When that
lookup itself fails (git cannot be started or times out), the milestone SHALL be neither posted
nor recorded in this scan: it stays unseen and is counted as deferred.

#### Scenario: an archived change with a proposal
- **WHEN** `fast-login` is archived in project `shop` by author `ann` in commit `a1b2c3d4…`, and its proposal's first "What Changes" item is "Login takes one step."
- **THEN** the message is `✅ **shop** · fast-login`, then `Login takes one step.`, then `-# ann · a1b2c3d4`

#### Scenario: no proposal
- **WHEN** the archived directory holds no `proposal.md`
- **THEN** the message has the first line and the author line only

#### Scenario: a tag
- **WHEN** project `shop` gains the lightweight tag `v1.4.0` on commit `9f8e7d6c…` authored by `ann`
- **THEN** the message is `🏷️ **shop** · v1.4.0`, then `-# ann · 9f8e7d6c`

#### Scenario: an annotated tag whose subject repeats its name
- **WHEN** the annotated tag `v1.4.0` has the subject `v1.4.0`
- **THEN** the message has no second line

#### Scenario: git times out on the commit lookup
- **WHEN** a new archive is found and the lookup of its adding commit times out
- **THEN** nothing is posted for it, it is not recorded as seen, and the next scan posts it with its author and hash

#### Scenario: a proposal line that opens a code fence
- **WHEN** the proposal's first item starts with three backticks
- **THEN** the author line still renders as the last line of the message, outside any code block

### Requirement: A burst becomes one roll-up message
When one scan finds more milestones of one kind in one project than `progress_feed.rollup_over`
(default 5), it SHALL post one message for them instead of one each: a first line
`<emoji> **<project>** · <N> changes archived` (or `<N> tags`), and a second line listing the
item names separated by `, `, cut at 300 characters with `…`. One scan SHALL post at most 20
messages; milestones beyond that SHALL stay unseen and be posted by a later scan.

#### Scenario: a pull brings twelve archives
- **WHEN** twelve archived changes appear in one project between two scans
- **THEN** one message says `12 changes archived` and lists their names, and all twelve are seen

#### Scenario: five
- **WHEN** five archived changes appear in one project between two scans
- **THEN** five messages are posted

### Requirement: A milestone is marked seen only when it is in the channel
A milestone SHALL be recorded as seen only after its message was accepted by Discord, or after
the duplicate check found it already in the channel, and the record SHALL be written right
after each accepted message, not once at the end of the scan. When a post fails, the scan SHALL
stop posting: that milestone and every one not yet posted SHALL stay unseen, and the scan SHALL
exit non-zero. When no channel or no bot token is configured, every milestone SHALL stay unseen
and the scan SHALL exit non-zero. `scan --dry-run` SHALL print the messages it would post,
SHALL create or change nothing in the state directory, and SHALL call Discord for nothing. A
state file that exists and cannot be parsed SHALL be reported in the log and treated as no
state: every project is baselined again and nothing is posted. What a scan records without a post (a
baseline, a kind that is off) SHALL be written before the first message is sent.

#### Scenario: Discord is down
- **WHEN** a scan finds a milestone and the post fails
- **THEN** the milestone is not recorded, the scan exits non-zero, and the next scan posts it

#### Scenario: the second post fails
- **WHEN** a scan finds two milestones, the first post is accepted and the second fails
- **THEN** the first is seen, the second is not, no further post is tried, and the scan exits non-zero

#### Scenario: an unreadable state file
- **WHEN** the state file holds text that is not JSON and a scan runs
- **THEN** nothing is posted, a warning is logged, and a change archived afterwards is posted

#### Scenario: dry run
- **WHEN** `set-progress scan --dry-run` finds two milestones
- **THEN** it prints both messages, posts nothing, and a following real scan still posts both

### Requirement: A milestone already in the channel is not posted again
Before posting, a scan that found at least one milestone SHALL read the channel's most recent
100 messages once. A milestone SHALL NOT be posted and SHALL be recorded as seen when one of
those messages has the same first line and carries the same commit hash on its author line;
when the milestone's hash could not be read, the first line alone decides. A roll-up SHALL NOT
be posted when one of those messages equals it whole. When the history cannot be read, the scan
SHALL post without the check. An announcement is never checked this way.

#### Scenario: another machine posted it first
- **WHEN** the channel already holds this milestone's message, posted by another machine from the same commit
- **THEN** nothing is posted and the milestone is seen

#### Scenario: the same change name archived again
- **WHEN** the channel holds `✅ **shop** · fast-login` from an earlier commit and a new archive directory with another date and the same change name is committed
- **THEN** the new milestone is posted

#### Scenario: history is not readable
- **WHEN** reading the channel's history fails and a milestone is found
- **THEN** the milestone is posted

### Requirement: An explicit announcement posts one message
`set-progress announce "<text>"` SHALL post `<emoji> **<project>** · <text>` followed by
`-# <author>`, where the kind given with `--kind` selects the emoji: `done` ✅ (the default),
`deploy` 🚀, `release` 🏷️, `milestone` 🏁. The project SHALL be `--project` when given, else the
registry entry whose path holds the current directory, else the current repository's directory
name. The author SHALL be the repository's `git config user.name`, else the login name. The
text SHALL be reduced to one line and cut at 300 characters. It SHALL exit 0 when posted, 2 on
an empty text or unknown kind, 3 when no channel or token is configured, 1 when the post fails,
and SHALL post nothing in the last three cases.

#### Scenario: a deploy is announced
- **WHEN** an agent in project `shop` runs `set-progress announce "fast-login is live on the test system" --kind deploy`
- **THEN** the channel gets `🚀 **shop** · fast-login is live on the test system` and the author line

#### Scenario: no channel
- **WHEN** `announce` runs on a machine with no `progress_feed.channel_id`
- **THEN** it exits 3, prints how to set one up, and posts nothing

### Requirement: Projects and kinds can be filtered
`progress_feed.skip` SHALL hold comma-separated shell-style patterns matched against the registry
name; a matching project SHALL NOT be scanned and an announcement for it SHALL NOT be posted
(exit 0, with a line saying it was filtered). `progress_feed.kinds` SHALL hold the
comma-separated kinds that are posted, by default `archive,tag,announce`; a milestone of a kind
that is off SHALL be recorded as seen without a post, so switching the kind on later does not
replay history. A word in `progress_feed.kinds` that names no kind SHALL be ignored with a
warning; when no valid kind remains the default applies, so a typing error never switches the
feed off silently.

#### Scenario: a project is skipped
- **WHEN** `progress_feed.skip` is `scratch-*` and project `scratch-lab` archives a change
- **THEN** nothing is posted for it

#### Scenario: a mistyped kind
- **WHEN** `progress_feed.kinds` is `archives` and a change is archived
- **THEN** the milestone is posted and a warning is logged

#### Scenario: tags are switched off, then on
- **WHEN** `progress_feed.kinds` is `archive,announce`, a tag is created, and later `tag` is added to the kinds
- **THEN** that tag is never posted, and a tag created afterwards is

### Requirement: A preview shows the feed without posting
`set-progress preview --days N` (default 7) SHALL print, newest first with the commit date, the
message of every archive whose adding commit and every tag whose creation falls inside the last
N days, for the projects and kinds a scan would post. It SHALL call Discord for nothing and
SHALL read and write no state.

#### Scenario: tuning before switching on
- **WHEN** `set-progress preview --days 3` runs on a machine with no channel configured
- **THEN** it prints the last three days' milestones and exits 0

### Requirement: Setup, removal and status
`set-progress setup --channel <id>` SHALL refuse with exit 2 when the channel id is not 5 to
25 digits or the relay's bot token is absent, naming `set-relay-discord setup` in the second case; SHALL verify the bot can read the channel and refuse
with exit 1 when it cannot; and SHALL then store `progress_feed.channel_id`, record every milestone
that every watched project holds at that moment as seen (also for a project the state already
knows), and install and start a systemd user timer `set-progress.timer` that runs
`set-progress scan` every five minutes (`--no-timer` skips the timer). `setup --remove` SHALL
stop and remove the timer and clear the channel, and SHALL keep the state. `set-progress status`
SHALL print whether a channel is set (its last four digits only), whether the timer is active,
how many projects are watched and how many filtered or skipped, and the time and counts
(found, posted, failed) of the last scan. Two scans SHALL NOT run at once: a scan that finds
another holding the lock SHALL exit 0 without scanning.

#### Scenario: setup without the relay bot
- **WHEN** `set-progress setup --channel <a valid id>` runs on a machine with no relay bot token
- **THEN** it exits 2, names `set-relay-discord setup`, and stores nothing

#### Scenario: setup
- **WHEN** `setup --channel <id>` runs with a working bot and 40 projects with history
- **THEN** the channel is stored, nothing is posted, the timer is active, and the next archived change is posted within five minutes

#### Scenario: remove
- **WHEN** `setup --remove` runs
- **THEN** the timer is gone, `status` says no channel is set, and a later `setup` posts no old milestone

### Requirement: Nothing of a project is persisted by the feed
The feed's state SHALL live outside every repository, under the user's state directory
(`progress-feed/`, created with mode 0700, files 0600, written atomically), and SHALL hold only
hashes of project paths and of milestone identities, timestamps and counts. It SHALL NOT hold a
project name, a change name, a tag name, a proposal line or an author. Log lines SHALL carry
counts and error classes only. The bot token SHALL be read through the relay's token reader and
SHALL never be printed or logged.

#### Scenario: the state after a scan
- **WHEN** a scan has posted a milestone for project `shop`, change `fast-login`
- **THEN** neither `shop` nor `fast-login` occurs anywhere in the state directory
