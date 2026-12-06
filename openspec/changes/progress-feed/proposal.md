## Why

The owner and a colleague start many agents across many projects, and nothing shows them, as
it happens, what those agents finished. Stated by the owner on 2026-12-06 (dictated): *"lássuk,
hogy a valójában hogy áll a fejlesztés"*, because *"van rengeteg boardunk, nyilván nem
nézegetjük őket egyfolytában"*; what they asked for is a Discord channel that stays readable,
where *"jönne egy üzenet, hogy … ez a feature elkészült, … ez a feature deployolva lett"*, and
*"aztán finomítanánk, hogy mi menjen ki, mi ne"*.

Every existing surface is a board somebody has to open, or a channel for questions. The
finished work itself is already recorded where it cannot be faked — an OpenSpec change archived
on the default branch, a tag — and the machine already has a Discord bot (the question relay's).
Most registered projects carry archived changes and several carry tags. Nothing reads those
signals and tells anyone.

## What Changes

- **A new tool `set-progress`** that posts one short message per finished milestone into one
  Discord channel, through the question relay's existing bot and token. No second bot.
- **Milestones are measured, not declared**: a change directory that appears under
  `openspec/changes/archive/` on a registered project's default branch, and a new tag. The
  message names the project, the change or tag, one line of the project's own words (the first
  item of the archived proposal's "What Changes"), the author and the commit.
- **`set-progress announce "<text>" --kind deploy|done|release|milestone`** for what git cannot
  show, a deploy above all. One call, one message.
- **Kept readable by construction**: the first sight of a project is a silent baseline; more
  than five milestones of one kind in one project in one scan become one roll-up message; a
  milestone already in the channel (posted by another machine) is not posted again; archived
  registry entries are skipped; `progress_feed.skip` and `progress_feed.kinds` filter the rest.
- **`set-progress preview --days N`** prints what the feed would have shown, without posting
  and without touching state, so the filters can be tuned on real history first.
- **A user timer** runs `set-progress scan` every five minutes; `setup --channel <id>` installs
  it, `setup --remove` takes it away, `status` reports what is measured.
- Not breaking: new and opt-in. Nothing runs until a channel is set.

## Capabilities

### New Capabilities
- `progress-feed`: finding finished milestones in registered projects and posting each once to
  a Discord channel; the explicit announcement; the noise bounds; setup, preview and status.

### Modified Capabilities

None. The relay bridge's `Discord` client and token reader are reused as they are.

## Impact

- New: `lib/set_orch/fleet/progress_feed.py`, `bin/set-progress`,
  `tests/unit/test_progress_feed.py`.
- Reads (never writes) each registered project's git objects with `git` subprocess calls.
- New machine-local config keys under `progress_feed.*`; new state under
  `~/.local/state/set-core/progress-feed/` holding hashes only.
- A new systemd user unit pair `set-progress.{service,timer}`.
- `.claude/rules/capability-guide.md`: one row.
- Sends project names, change names and one proposal line to the configured Discord channel.
  That is the purpose, and the channel is the owner's choice; nothing of it is persisted locally.
