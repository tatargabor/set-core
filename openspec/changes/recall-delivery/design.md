## Context

B-313: knowledge of the machine's own automation does not reach a session in another project.
Measured over 21 days of transcripts (1 212 interactive sessions):

- The knowledge existed. It sat in per-repository native memory (the `MEMORY.md` index plus
  topic files), which Claude Code loads only for the repository it belongs to.
- A per-family "for X use our product Y" rule, loaded at session start, worked. Corrections of
  this class stopped in the trees that had it, and an agent offered the tool unprompted.
- The trees without such a rule had nothing.
- `set-kb` indexes only the repository root. The MCP `kb_search` was called once in that
  window, the CLI in 270 sessions.
- The auto-answer decider abstained on 881 of 2 127 relayed questions. The owner answered 578
  of them by hand, and those answers became rules only through a manual *teach*.

An upstream project with the same problem measured the same shape. Search-based recall helped
at best in 20% of cases. Their memory files were written 461 times and searched 66 times. A
stored "do X before Y" cannot be enforced by search. Their answer was a small, human-only,
always-injected standing file, plus guards that fire at the moment of the mistake. Their
labelling work also found that recurrence predicts the usefulness of a lesson (about 0.75 AUC)
while a model's judgement of "lesson-ness" does not (about 0.5).

## Goals / Non-Goals

**Goals:**
- One place where the operator writes "for this need, use this tool", and every session on the
  machine loads it at start.
- A correction costs the owner one sentence once. Next time it is a reviewed line, not a
  repeat.
- A cue at the moment of the specific mistake (a handback that the map covers), at zero cost
  otherwise.
- A command that measures whether any of this worked.

**Non-Goals:**
- A new memory store beside the native one. This repo removed one in 2026-08 and the rules
  forbid a second.
- Automatic writing of rules. Every line is accepted by the owner.
- Per-turn retrieval injection on the prompt. Upstream measured it as the weakest lever, at a
  real token cost.
- A web panel (follow-up, once the CLI shows what the review needs).

## Decisions

**D1. The map is a separate machine-local file, `capabilities.yaml`, not a key in
`project-roles.yaml`.** The accept path appends to it programmatically. Appending to the
hand-maintained role file would risk its comments and layout, and a YAML round-trip loses
both. An append-only list file keeps the operator's edits intact. It lives in the same
directory as the role file for the same reason: it names private tools and must never be
committed. *Alternative rejected:* a committed file per family repository. That is exactly
the per-family silo B-313 measured.

**D2. The carrier is the generated role rule, not a hook.** The generated rule is already
written into every registered project, git-excluded, regenerated on demand, and loaded by
Claude Code at session start. That is the only carrier this repo has measured working for this
class. A `SessionStart` hook would add a second carrier for the same text. *Cost:* a few
hundred bytes per entry in every session. Keep the map short: an entry is a tool, not a
procedure. The procedure stays in the tool's own docs or skill, and `how` holds one line.

**D3. Visibility.** The role rule already prints no private sibling names into a public tree.
For an entry, the `projects` scope follows that rule. The `need`/`use`/`how` text is rendered
verbatim, because a tool's name is what the agent must call. The tool's MCP name is already
visible in every session's tool list. The file is git-excluded, and the commit and push leak
gates still block a private name from being committed in a public tree.

**D4. The correction hook adds context and writes a candidate; it never blocks.** A false
positive costs one extra paragraph of context in that turn, so the patterns can be broad. The
candidate queue is the record the owner reviews. Patterns come from the measured corrections
(Hungarian with and without diacritics, and English), plus a machine-local extra-patterns file.

**D5. Hand-answered relayed questions are collected from the decision log, not by changing the
decider.** The decision log already carries `outcome`, `reason` and `human_answer`. A collector
with a cursor is idempotent and leaves the decider untouched. Permission and outward-step
decisions are excluded, because they are approvals, not knowledge.

**D6. Ranking by recurrence, not by a model's judgement.** Candidates are grouped by project and
by token-set similarity (Jaccard over normalised, diacritic-folded tokens, threshold 0.5), and
ordered by count. This follows the upstream measurement that recurrence predicts a useful
lesson and model judgement does not.

**D7. The accept path reuses what exists.** `--capability` appends to the map and runs the role
regeneration. `--taught` calls `relay_teach.append_rule` and `commit_rule` in the candidate's
project, the same path the fleet panel's *teach* uses, with its pathspec commit and no push.

**D8. The handback guard needs two signals, close together, at the end, and fires once.** It
reads only the last 700 characters of the final text, where a turn asks for something. It needs a
request-shaped phrase ("NEED INPUT", "kérlek írd be", "please enter") and an entry keyword within
160 characters of it, not overlapping it. Both are case- and diacritic-folded. It stays silent
when the text already names the entry's tool, because then the agent knows the tool and the step
is likely the owner's own. It fires at most once per entry per session (state in the runtime
dir) and is never active when `stop_hook_active` is set. Measured with `set-recall audit
--replay-guard` on 21 days against the first map:
- With the two signals anywhere in the text, it fired 314 times, and about 35–40% of a sample of
  24 were real. This matches upstream's 25–35% for a prose trigger.
- With "sign in" as a phrase as well as a keyword, every mention of a sign-in fired.
- The final shape fires 76 times, and a sample of 20 held 12 real covered handbacks, 3 borderline
  cases and 5 false fires.

**D9. `set-kb` memory source.** It is an implicit `AtomicIndexSource` with id `@memory`, whose
directory is the native memory path derived from the project root. It is placed in channel
`memory` so a result says where it came from. It is on by default because the content is the
project's own, and the index already lives in the git-ignored `.set/kb/`. It is turned off with
`"memory": false`.

**D10. The audit is the B-313 miner, productised.** It scans the JSONL transcripts in parallel
with the same exclusions that were measured to be needed: compaction summaries, artifact text,
harness notices and agent briefs. Without them, "already have" matched 222 compaction summaries
out of 242 hits. It prints counts by default and excerpts only with `--show`, to the terminal,
never to a file in a repository.

## Risks / Trade-offs

- [The map grows into a manual nobody reads] → The guidance and the `--check` validation keep
  an entry to one line. A count above 30 entries is reported by `--check`.
- [The correction patterns over-match] → They only add context and queue a candidate, which the
  owner can dismiss. The audit counts matches, so drift is visible.
- [The handback guard nags] → It needs two signals, fires once per entry per session, has a
  machine switch, and is replayed over 21 days before it is trusted.
- [A candidate holds private text] → The queue lives in the machine-local data dir and leaves
  the machine only through an explicit accept into a file the owner chose. Log lines carry ids
  only.
- [The memory source indexes stale memories] → They were already loaded into sessions as the
  index anyway. Search shows the source, so the reader can weigh it.

## Migration Plan

1. Ship the code with the switch defaults: map rendering on (an empty map renders nothing), the
   correction hook on, the guard on, and the memory source on.
2. The operator writes the first map entries. The measured corrections give the first ones: the
   test-account sign-in tool, the test-machine tool, outbound mail, a paid model API, and asking
   another project.
3. `set-project roles` regenerates every project's role rule. `set-project init`, or
   `set-deploy-hooks`, puts the two hooks into each tree. Both write into other projects' trees,
   so both run after the owner's go-ahead.
4. Re-run `set-recall audit --days 21` after two weeks and compare it with the B-313 baseline.

Rollback: delete `capabilities.yaml` and regenerate, set `recall.handback_guard` false, and
remove the two hook entries with the next deploy.

## Open Questions

- Should the candidate count also reach the fleet header and the relay channel? That waits for
  the first weeks of the CLI.
