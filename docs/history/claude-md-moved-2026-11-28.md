# CLAUDE.md sections moved out on 2026-11-28

Moved VERBATIM from the project `CLAUDE.md`, which loads into every session in this repository,
to cut the per-session baseline (token-usage review, `docs/research/token-usage-2026-11-28.md`).
The owner approved it on the condition that each part was double-checked as not needed in every
session (*„mehet mind de csak ha ellenorizted duplán tényleg nem kell"*). What each block was
replaced with is in `CLAUDE.md`; the operative rules stayed there. This file is a record, not an
instruction. One edit to the verbatim text: a private repository's name in the 2026-08-19
public-repo list is replaced with `<a private set-* repo>` (the leak gate blocks it in a new file).


---

<!-- moved block: Current Work State (2026-07-24) -->

## Current Work State — read this first (updated 2026-07-24)

**The deploy is sealed. Every write path into a consumer tree is now guarded, and a live
first init has been run and verified.** The 2026-07-19 safety track is complete; do not
reopen it, and do not start new research on it.

**Corrected 2026-07-24 — "every write path" was counted in files, and one of them was not a
file.** A fifth path existed and is now closed (`9ab3e6b6`): a dependency install run with
`cwd` set to a WORKTREE. A worktree shares one `.git`, so a `prepare` script that installs
git hooks rewrites the **host** repository's hook wiring with a path inside the worktree —
and orchestration then deletes the worktree. Nothing on disk points back at the cause; hook
managers gitignore their own directory so `git status` stays clean; and a hook that cannot
run does not error, it just stops enforcing. It was found on a real repository ten days
later, by the consumer, while looking for something else.

Two lessons outrank the fix. **A completeness claim is a measurement, not a summary** — the
sealed statement above was true of everything that had been enumerated, which is not the
same as everything that exists, and it read as the latter for five days. And **the guard
belongs where the effect is, not where the alarming word is**: no hook installer is called
anywhere in this repo, and it did not need to be.

**Shipped — the safety track, in order.** Nine commits between `8fae5733` and `01701912`
closed every write path into a consumer tree. The list is `git log`; what is NOT in git log
and must not be lost is above and below this line. One item is worth naming because a session
could undo it by accident: **`once: true`** in the deploy manifest separates scaffold from
knowledge — 41 entries are seeded once and never rewritten, 9 namespaced `framework-rules/`
entries keep flowing, and the split follows OWNERSHIP, not file type.

**Superseded:** `0a′` (`--no-verify` on automated commits/pushes) is **withdrawn for pushes**.
Consumer gate chains commonly hang off the *pre-push* hook; bypassing it makes every one of
them skip silently. Commits may use `--no-verify`; pushes must never.

**Deploying to a consumer.** Run `set-project init --dry-run` first and read the plan — it is
honest about its own blast radius, including the bash engine. Then diff-check the consumer's
`.claude/`, hook config and gate scripts after the real run; an empty diff on hand-authored
files is the pass condition. Consumers no longer need to hand-maintain the `tombstones` list.

**Precision on "verified", so the next session does not over-trust this.** The live init that
produced a real ledger ran *before* the last four commits. What has been verified against a
consumer tree **since** is the dry-run: a sha256 snapshot of all 2477 files any deploy path
can reach, taken before and after, showed **zero bytes changed**, and the plan it printed
plans 0 overwrites and 0 new command/skill/rule/agent files. So the current code is proven not
to write in preview and proven to *intend* nothing destructive — but no real init has yet run
with `once: true`, git-history intent, and the removed external call all in place. The first
one that does is still worth watching.

---

<!-- moved block: Cross-project agent channel — TEMPORARY (2026-07-24) -->

## Cross-project agent channel — TEMPORARY (from 2026-07-24)

While set-core and a consumer project are being integrated, their two copilot sessions
coordinate over a **file channel**. The protocol, the durable location, the resume
procedure after a compact, and the rules for checking the Monitor and cron **without
creating duplicates** are in the **`cross-project-channel` skill** — load it whenever you
are coordinating with a consumer's session, resuming one, or suspect a watch has died.

Two things stay here because a session must not have to go looking for them:

- **DECISION 2026-07-24 — the git-based control sync (`set-control-sync`, `.set-control`,
  the ~15 s commit cycle) is NOT the cross-project channel.** Do not revive it for this.
- **Find the channel with** `ls -dt ~/.local/share/set-core/channels/*/ | head`; read its
  `README.md` first. **Remove this section once a real transport ships.**

---

<!-- moved block: The product is in ENGLISH — the 2026-08-19 public-repo list -->

⚠ **Which repositories those are is a MEASUREMENT WITH A DATE, not a list to inherit.**
Measured 2026-08-19 with `gh repo list tatargabor --json name,visibility`: **PUBLIC** are
`set-core`, `set-agent-comm`, `set-copilot`, `set-atlas`, `set-demo`, `set-claude-handoff`
and `set-voice-agent-delivery`; **`<a private set-* repo>` is PRIVATE**. This paragraph previously
named four repos and called `<a private set-* repo>` public. Both errors ran in the reassuring
direction — the surface looked smaller and safer than it was — and the four it omitted
included the two most heavily contaminated ones. Re-run the command; do not trust the list.

---

<!-- moved block: The product is in ENGLISH — "Talking to the user is ENGLISH too" (superseded) -->

**Talking to the user is ENGLISH too, from 2026-08-29.** This sentence used to read "talking to
the user stays Hungarian", carving the conversation out of the rule. The user closed that carve-out
directly — asked whether the switch covered the conversation as well, they answered that it does.
`~/.claude/settings.json` already carries `"language": "English"`, so the harness agrees with the
file; if the two ever disagree, ask rather than guess which one is stale.

---

<!-- moved block: The product is in ENGLISH — what the rule was written after -->

**What this rule was written after, so the next reader knows what it costs.** The fleet screen
shipped with 318 + 209 + 55 Hungarian characters of user-visible text while **every other file
in `web/src` was English**. Two things made it expensive rather than trivial:

- **There is no i18n layer** — the strings are literals. So six unit tests asserted the
  Hungarian text directly, and the translation broke **15 tests, all fifteen on wording and not
  one on behaviour**. A language switch in a codebase without an i18n layer is a test-suite
  change, and that is the part that gets underestimated.
- **A half-translated screen is worse than either state**, because an assertion written against
  a string the source does not say yet is a test for a screen nobody built. Translate a file and
  its tests in the same commit, and say in the commit which files are still untranslated.

---

<!-- moved block: Memory — the removal history, the load limit, what was lost -->

**set-core ships no memory subsystem.** The one it had was removed on 2026-08-22
(`openspec/changes/remove-shodh-memory`) after it was measured **injecting a false claim
about the user** into unrelated sessions: over 21 days and 4958 transcripts, 187 memory
lines reached a session and **168 of them (89.8 %) were `User frustrated` records**. The
detector fired on exclamation marks, so `szuper!!!` and `pont igy akartam!!!` — both
delight — were stored and replayed as anger. **Exactly one line in 187 was a reusable
fact.** The same write path also persisted meeting-transcript content, which is the
confidentiality carrier this file names below.

**What memory IS now:** Claude Code's own per-repository directory,
`~/.claude/projects/<project-slug>/memory/`, indexed by `MEMORY.md`. Nothing else. Do not
introduce a second store beside it.

**The limit is load-bearing, so it is stated rather than assumed.** Only the **first 200
lines, or 25 KB**, of `MEMORY.md` are injected at session start. Content past that cut
loads for nobody and **nothing warns** — the same silent-truncation shape as an empty
injection reading like "no relevant memory". Measured 2026-08-21: one project's index was
already 123 lines / 20 550 bytes, so this is near-term, not theoretical. Keep the index to
one line per memory; treat 150 lines or 20 KB as the point to prune.

The topic files themselves are **not** loaded at startup — read them with ordinary file
tools when the index says one is relevant. `/memory` browses and edits; `/context` shows
what actually loaded this session.

**What was lost, stated so you meet a documented absence rather than a missing feature:**
no semantic search, no tag filtering, no temporal queries, no full-text search, no
cross-device sync, no version history, and no automatic session-end extraction. The removed
subsystem had **all seven** — and produced one useful line in 187. Searching means reading
the index and opening the file it points at. If you need one of the seven, that is a change
of its own, measured against the native layer rather than against a vacuum.
