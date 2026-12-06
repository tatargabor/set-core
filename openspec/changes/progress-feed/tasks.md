## 1. Reading milestones from git

- [x] 1.1 `progress_feed.py`: project list from the registry (archived entries out), ref resolution (origin/HEAD's branch → main → master → HEAD), injectable git runner with a timeout [REQ: a-scan-finds-milestones-committed-on-a-projects-default-branch]
- [x] 1.2 Archive directories from `git ls-tree` on the ref, tags from `git for-each-ref`; a failing project is skipped and counted [REQ: a-scan-finds-milestones-committed-on-a-projects-default-branch]
- [x] 1.3 For a new milestone: the adding commit (oldest add, fallback newest touch), tagger or commit author, proposal line from `git show <ref>:…/proposal.md` [REQ: one-message-per-milestone-in-a-fixed-short-shape]

## 2. State

- [x] 2.1 State directory (0700), atomic 0600 state file, hashed project and milestone keys, lock file with non-blocking flock [REQ: nothing-of-a-project-is-persisted-by-the-feed]
- [x] 2.2 Baseline on first sight of a project [REQ: the-first-sight-of-a-project-is-a-silent-baseline]

## 3. Messages and posting

- [x] 3.1 Message formatter for archive, tag, announce and roll-up; lengths and the word-boundary cut [REQ: one-message-per-milestone-in-a-fixed-short-shape]
- [x] 3.2 Roll-up above `progress_feed.rollup_over`, cap of 20 messages a scan [REQ: a-burst-becomes-one-roll-up-message]
- [x] 3.3 Channel-history duplicate check by first line, best effort [REQ: a-milestone-already-in-the-channel-is-not-posted-again]
- [x] 3.4 Post through the relay's `Discord` client; mark seen only on success or duplicate; non-zero exit on any failure; `--dry-run` [REQ: a-milestone-is-marked-seen-only-when-it-is-in-the-channel]
- [x] 3.5 `progress_feed.skip` and `progress_feed.kinds`; an off kind is recorded as seen [REQ: projects-and-kinds-can-be-filtered]

## 4. Commands

- [x] 4.1 `announce` with kinds, project resolution, exit codes [REQ: an-explicit-announcement-posts-one-message]
- [x] 4.2 `preview --days N` from `git log --since` and tag creation dates, no state, no Discord [REQ: a-preview-shows-the-feed-without-posting]
- [x] 4.3 `setup --channel`, `--no-timer`, `--remove`; timer unit texts and install; `status` [REQ: setup-removal-and-status]
- [x] 4.4 `bin/set-progress` wrapper with a usage docstring [REQ: setup-removal-and-status]

## 5. Tests and docs

- [x] 5.1 `tests/unit/test_progress_feed.py`: real temporary git repositories, a fake Discord opener, a sandboxed state and config directory; one test per scenario below [REQ: a-milestone-is-marked-seen-only-when-it-is-in-the-channel]
- [x] 5.2 A row for `set-progress` in `.claude/rules/capability-guide.md` [REQ: setup-removal-and-status]
- [x] 5.3 A `sonnet` review of the diff, findings fixed, before the commit [REQ: nothing-of-a-project-is-persisted-by-the-feed]
- [x] 5.4 `set-progress preview --days 7` run on the real registry and its output read [REQ: a-preview-shows-the-feed-without-posting]

## Acceptance Criteria (from spec scenarios)

- [x] AC-1: WHEN a known project's default branch gains an archive directory and a scan runs THEN one `archive` milestone is found [REQ: a-scan-finds-milestones-committed-on-a-projects-default-branch, scenario: an-archived-change-is-committed]
- [x] AC-2: WHEN the archive directory exists only in the working tree THEN no milestone is found [REQ: a-scan-finds-milestones-committed-on-a-projects-default-branch, scenario: an-archive-that-is-not-committed]
- [x] AC-3: WHEN a project carries `archived: true` THEN the scan does not read it [REQ: a-scan-finds-milestones-committed-on-a-projects-default-branch, scenario: a-registry-entry-marked-archived]
- [x] AC-4: WHEN one project's path does not exist and another has a new tag THEN the tag is posted and one skipped project is reported [REQ: a-scan-finds-milestones-committed-on-a-projects-default-branch, scenario: a-broken-project]
- [x] AC-5: WHEN a project with history is scanned for the first time THEN nothing is posted, and a change archived afterwards is posted on the next scan [REQ: the-first-sight-of-a-project-is-a-silent-baseline, scenario: a-project-with-history-is-registered]
- [x] AC-6: WHEN `fast-login` is archived by `ann` with a proposal THEN the message has the three fixed lines [REQ: one-message-per-milestone-in-a-fixed-short-shape, scenario: an-archived-change-with-a-proposal]
- [x] AC-7: WHEN the archived directory holds no `proposal.md` THEN the message has the first line and the author line only [REQ: one-message-per-milestone-in-a-fixed-short-shape, scenario: no-proposal]
- [x] AC-8: WHEN a project gains a lightweight tag THEN the message is the tag line and the author line [REQ: one-message-per-milestone-in-a-fixed-short-shape, scenario: a-tag]
- [x] AC-9: WHEN twelve archives appear between two scans THEN one roll-up message is posted and all twelve are seen [REQ: a-burst-becomes-one-roll-up-message, scenario: a-pull-brings-twelve-archives]
- [x] AC-10: WHEN five archives appear between two scans THEN five messages are posted [REQ: a-burst-becomes-one-roll-up-message, scenario: five]
- [x] AC-11: WHEN the post fails THEN the milestone is not recorded, the scan exits non-zero, and the next scan posts it [REQ: a-milestone-is-marked-seen-only-when-it-is-in-the-channel, scenario: discord-is-down]
- [x] AC-12: WHEN `scan --dry-run` finds two milestones THEN both are printed, nothing is posted, and a real scan still posts both [REQ: a-milestone-is-marked-seen-only-when-it-is-in-the-channel, scenario: dry-run]
- [x] AC-13: WHEN the channel already holds the milestone's first line THEN nothing is posted and the milestone is seen [REQ: a-milestone-already-in-the-channel-is-not-posted-again, scenario: another-machine-posted-it-first]
- [x] AC-14: WHEN reading the history fails THEN the milestone is posted [REQ: a-milestone-already-in-the-channel-is-not-posted-again, scenario: history-is-not-readable]
- [x] AC-15: WHEN `announce … --kind deploy` runs in a project THEN the channel gets the 🚀 line and the author line [REQ: an-explicit-announcement-posts-one-message, scenario: a-deploy-is-announced]
- [x] AC-16: WHEN `announce` runs with no channel configured THEN it exits 3 and posts nothing [REQ: an-explicit-announcement-posts-one-message, scenario: no-channel]
- [x] AC-17: WHEN `progress_feed.skip` matches a project that archives a change THEN nothing is posted for it [REQ: projects-and-kinds-can-be-filtered, scenario: a-project-is-skipped]
- [x] AC-18: WHEN tags are off, a tag is created, and tags are switched on THEN that tag is never posted and a later one is [REQ: projects-and-kinds-can-be-filtered, scenario: tags-are-switched-off-then-on]
- [x] AC-19: WHEN `preview --days 3` runs with no channel configured THEN it prints the last three days' milestones and exits 0 [REQ: a-preview-shows-the-feed-without-posting, scenario: tuning-before-switching-on]
- [x] AC-20: WHEN `setup --channel` runs with no relay bot token THEN it exits 2, names `set-relay-discord setup`, and stores nothing [REQ: setup-removal-and-status, scenario: setup-without-the-relay-bot]
- [x] AC-21: WHEN `setup --channel <id>` runs with a working bot THEN the channel is stored, nothing is posted, and the timer is active [REQ: setup-removal-and-status, scenario: setup]
- [x] AC-22: WHEN `setup --remove` runs THEN the timer is gone, status says no channel, and a later setup posts no old milestone [REQ: setup-removal-and-status, scenario: remove]
- [x] AC-23: WHEN a scan has posted a milestone THEN neither the project name nor the change name occurs in the state directory [REQ: nothing-of-a-project-is-persisted-by-the-feed, scenario: the-state-after-a-scan]
- [x] AC-24: WHEN an annotated tag's subject equals its name THEN the message has no second line [REQ: one-message-per-milestone-in-a-fixed-short-shape, scenario: an-annotated-tag-whose-subject-repeats-its-name]
- [x] AC-25: WHEN the proposal's first item starts with three backticks THEN the author line still renders as the last line, outside any code block [REQ: one-message-per-milestone-in-a-fixed-short-shape, scenario: a-proposal-line-that-opens-a-code-fence]
- [x] AC-26: WHEN the first post is accepted and the second fails THEN the first is seen, the second is not, no further post is tried, and the scan exits non-zero [REQ: a-milestone-is-marked-seen-only-when-it-is-in-the-channel, scenario: the-second-post-fails]
- [x] AC-27: WHEN the state file is not JSON and a scan runs THEN nothing is posted, a warning is logged, and a later archive is posted [REQ: a-milestone-is-marked-seen-only-when-it-is-in-the-channel, scenario: an-unreadable-state-file]
- [x] AC-28: WHEN the channel holds the same change name from an earlier commit and it is archived again under another date THEN the new milestone is posted [REQ: a-milestone-already-in-the-channel-is-not-posted-again, scenario: the-same-change-name-archived-again]
- [x] AC-29: WHEN the lookup of a new archive's adding commit times out THEN nothing is posted for it, it is not seen, and the next scan posts it with author and hash [REQ: one-message-per-milestone-in-a-fixed-short-shape, scenario: git-times-out-on-the-commit-lookup]
- [x] AC-30: WHEN `progress_feed.kinds` is `archives` and a change is archived THEN the milestone is posted and a warning is logged [REQ: projects-and-kinds-can-be-filtered, scenario: a-mistyped-kind]
