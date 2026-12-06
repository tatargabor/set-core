## Context

The question relay already runs a REST-only Discord bot per machine
(`lib/set_orch/fleet/relay_discord.py`): a `Discord` client with an injectable opener, a token
file read by `read_token()`, and a systemd user timer written by `unit_texts()` /
`install_timer()`. The project registry (`project_registry.load_projects()`) lists every project
with its path and an optional `archived` flag. Machine-local settings live in
`set_orch.local_config`.

The older `lib/set_orch/discord/` package and `lib/set_orch/notifications.py` belong to the
dormant orchestration engine (a gateway bot, its own token). They are not used here.

## Goals / Non-Goals

**Goals:**
- A channel two people can read in a minute and know what was finished, by whom, in which project.
- Signals that cannot be faked or forgotten: what is committed on the default branch.
- Opt-in, per machine, no new credential, no new dependency.
- Tunable before it is switched on (`preview`), and afterwards (`skip`, `kinds`).

**Non-Goals:**
- A model-written summary. The message quotes the project's own proposal line. A summary
  nobody checks, posted as development status, is a claim without evidence; it can come later
  behind a review of real output.
- Deploy detection. Projects deploy in different ways and the framework never executes or
  triggers one. A deploy reaches the feed through `announce`.
- Fetching. A timer that fetches dozens of repositories needs credentials a systemd unit does
  not have and adds load. The scan reads what the clone already holds.

## Decisions

**Milestone = committed archive directory or tag, detected by set difference.** The scan lists
the directories under `openspec/changes/archive/` in the resolved ref's tree
(`git ls-tree -d --name-only <ref> openspec/changes/archive/`) and the tags
(`git for-each-ref refs/tags`), and subtracts the seen set. A time watermark was rejected: a
commit that arrives by pull carries an old date and would be missed. A commit-subject signal
(`feat:`) was rejected: far too many, and the owner asked for a channel that stays readable.

**The commit behind an archive is looked up only for a new milestone.** The seen set is keyed by
a hash of `kind:item`, so the baseline of a project with hundreds of archives costs one
`ls-tree`, not one `git log` each. For a new archive, `git log --diff-filter=A --format=…
<ref> -- <dir>` gives the adding commits; the oldest is used (an archive done with `git mv`
shows as an add under a path-limited log). When that yields nothing, the newest commit touching
the directory is used.

**Seen only after the channel has it.** State is written per milestone after a successful post
or a positive duplicate check. The fail direction is a milestone posted late, never one lost: a
Discord outage, a missing token or a missing channel all leave the milestone for the next scan.

**Cross-machine duplicates are checked against the channel, by first line and commit hash.** Two machines with
clones of one repository both see the same archive once the second one pulls. An author filter
("each machine posts its own user's work") was rejected: a colleague's work would vanish from
the feed whenever their machine does not run it. The first line is deterministic
(`emoji **project** · item`) and the author line carries the first eight characters of the adding
commit's hash, the same on every clone, so one read of the last 100 messages per scan settles it
without an extra token in the message. The first line alone was rejected after review: a change
name archived a second time, under another date, has the same first line and would be swallowed. Two machines scanning in the same second can still both post; accepted.
The check is best effort: unreadable history posts anyway, because a duplicate is cheaper than a
missing milestone.

**Posting stops at the first failure.** A refused or unreachable Discord fails every later post
too, each after its own timeout; a scan that keeps trying holds the lock past the next timer
tick. What was not posted stays unseen and goes out with a later scan.

**Roll-up over five, cap of twenty a scan.** A pull after a week away, or a mass archive, must not
bury the channel. The cap also keeps one scan inside Discord's rate limit; the rest follow five
minutes later.

**A kind that is off is still recorded as seen.** Otherwise switching `tag` on later would
replay every tag created while it was off.

**State holds hashes only.** Project key = SHA-256 of the resolved path, milestone key = SHA-256
of `kind:item`, both truncated to 16 hex characters. The persistence boundary of this
repository forbids keeping anything derived from a consumer's data; names of changes are that.
`status` therefore reports counts, never a list of what was posted.

**One module, one CLI, the relay's client.** `lib/set_orch/fleet/progress_feed.py` imports
`Discord`, `DiscordError`, `read_token` from `relay_discord` and adds no method to it: the
history read is `Discord.call("GET", "/channels/<id>/messages?limit=100")`. Every git and
Discord seam is injectable for tests (a `git` runner callable, the client's `opener`).
`bin/set-progress` is the same thin wrapper as `bin/set-relay-discord`.

**The timer mirrors the relay's.** `set-progress.service` (oneshot) and `set-progress.timer`
(`OnBootSec=120`, `OnUnitActiveSec=300`), written into the user unit directory, carrying
`SET_CONFIG_DIR` when set. A lock file under the state directory (non-blocking `flock`) keeps
two scans apart.

## Risks / Trade-offs

- [The proposal line is technical, not a product sentence] → It is the project's own wording and
  costs nothing; `preview` shows real output before the switch-on, and the line can be replaced
  by a reviewed summary step later without changing the detection.
- [A project that does not use OpenSpec or tags is invisible] → `announce` covers it; telling
  agents to call it is a separate roll-out the owner decides.
- [A project's main checkout sits on a feature branch] → The scan reads the default branch by
  name, not `HEAD`, so what is checked out does not matter.
- [A registry name differs between two machines] → The duplicate check misses and the milestone
  appears twice. Rare; visible; fixed by aligning the name.
- [The channel receives client project and change names] → Chosen by the owner, same class as
  the question relay's cards. `progress_feed.skip` keeps a project out.
- [Local-only tags, e.g. backup tags] → posted as tags. `progress_feed.kinds` can drop tags;
  a tag-name filter is left until real output shows the need.

## Migration Plan

Opt-in: nothing runs until `set-progress setup --channel <id>`. Rollback is
`set-progress setup --remove`.

## Open Questions

- Which channel: a new quiet one, or the relay's existing notify channel. The owner's choice at
  setup; the tool takes any channel id the bot can read and write.
