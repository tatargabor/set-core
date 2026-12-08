
## ⚠ ACTIVE TRACK — highest priority while it is open

**The consumer ↔ set-core integration. Its living record is
[`docs/integration/consumer-integration.md`](docs/integration/consumer-integration.md).**
Read it before deciding what to do next, and **update it as part of the work, not after** —
a step that is done but unrecorded is indistinguishable from one that was never taken.
It holds what is shipped and verified, what is agreed with the consumer, the decisions
taken and why, and the ordered next steps. The goals and constraints below outrank it.

**The user has delegated the decisions on this track** (2026-07-24): decide from the
experience already on the record rather than escalating. That is a mandate to choose, not
to guess — a decision made this way names the evidence it rests on and goes in the living
record, so it can be revisited rather than merely inherited.

**Write it down BEFORE the context ends, and read it back after** (user, 2026-07-24). The
danger on this track is not forgetting — it is **compounding**: every hop through a compact,
through the agent channel, or through a scratch file that evaporates loses precision while
keeping confidence, so a diluted claim gets built on as if it were the measurement. Three
consequences, all binding:

- **Record at the moment of the decision or the measurement**, not at the end of the step.
- **On resuming, re-check rather than re-derive** — every claim in the living record names
  how it was verified, and re-running that check costs seconds.
- **A summary is not a source.** When your recollection and the living record disagree, the
  record wins unless you can produce evidence — and then you fix the record immediately.

What counts as knowing something — the defect classes that keep recurring here, and how to
prove a fix is a fix — is in
[`.claude/rules/evidence-discipline.md`](.claude/rules/evidence-discipline.md).

## The goal this work serves — do not lose this across a compact (2026-07-24)

The user has stated this twice, emphatically, because a context boundary is exactly where
an agreed goal quietly turns into whatever the current task happens to be. **The goals below
survive the compact; the task in flight does not outrank them.**

1. **Connect a consumer project and set-core so the link actually works.** This is the whole
   point of the cross-project coordination — the two copilot sessions talk to each other
   *for this*, not as an end in itself.
2. **Register in set-core what a project needs in order to be visible:** bugs, releases, the
   **test system**, the **live system**, settings, accesses, and the surrounding
   information. **MET as of 2026-07-24** — all of it reaches the framework now; see items
   1–3d of "Next, in order" in the living record for what each one cost.

   *System*, not environment: an environment is a place (is it up, what is its URL); a system
   also covers whether its tests run, whether they are green, and when they last ran. Both the
   test system and the live system were reached without one change to the framework. **Goal 2 is
   a closed item; goal 5 is the open one.**

3. **The project supplies the data; set-core supplies the abstraction.** The consumer exposes
   endpoints — a command speaking a versioned contract — and set-core's abstraction layer is
   extended to read them. The layer stays domain-free; the domain stays on the project side.
   The two sides design that extension **together, agreed on the channel**, not in parallel.
4. **The acceptance test is one sentence: open set-core and see the project's development
   status.** Not an API that returns correct JSON — a screen that shows where the project is.
5. **Then bring the manual OpenSpec-change operation back into set-core — but smartly.**
   First round: see everything in set-core, prepare a release, plan bug fixes, manage
   releases. Later round: development itself returns too, and the orchestration will
   need reshaping for it. That reshaping is expected, not a surprise to be avoided.

**Which way the learning flows — stated by the user on 2026-07-24, and it reverses the
usual assumption.** The consumer in this integration is their **flagship**: their newest and
most advanced client project, hand-developed, with an **SDLC far ahead of set-core's**.
set-core has not been developed for a while, and it is **set-core that has to catch up to the
mechanisms already working there** — not the other way around.

Three things follow, and none of them is optional:

- **Do not "correct" the consumer's process toward set-core's shape.** Its development
  foundation is proven and in daily use. The work is to bring that project's further
  development *into* set-core **without damaging that foundation** — extend it, never
  replace it. A design that requires the project to change how it works has failed, not
  the project.
- **Read their mechanism before designing ours.** When their side has already solved
  something (release YAMLs, gate chains, a contract shape, a naming discipline), the
  default is to adopt the shape, generalise it, and give it a home in the framework —
  after asking on the channel what it is actually for. Inventing a parallel mechanism
  because ours would be tidier is the failure mode to watch for.
- **Generalise, because this schema is meant to be reused.** The user wants the same
  pattern carried to other projects. So every piece of it lands as an abstraction with the
  domain on the project's side — which is also what the confidentiality boundary demands.
  If a design only works for one consumer, it is not finished.

**The `set-factory` verdict of 2026-07-19 still governs three things, and they are not open:** no
new repo or layer above set-core; the meetings→requirements pipeline is permanently out; set-core
never *executes* a deployment. What the user has since asked for sits outside those three:
*planning, preparing and managing* releases is not the same act as shipping them. set-core shows
the state and helps decide; the project's own CI remains the only thing that deploys — keep that
line visible in whatever gets built. The verdict's own finding is what the goals above continue:
the missing piece is a **router between differentiated ADWs** (chore / bug / feature / hotfix), an
extension of an existing router, not a new system
(`docs/research/set-factory-verdict-2026-07-19.md`).

**Standing constraint — NEVER deploy a consumer to production. Test environment at most.**
Stated by the user on 2026-07-24 and not time-limited. It binds every path, not just the
obvious one: not a direct deploy command, not a push to a branch whose CI promotes to
production, not a release-management action that ends in a production release, and not a
"just this once to verify the fix". If a piece of work would cause a production deploy as a
*consequence*, that counts and the answer is still no — ask the user instead. The framework
never executes deployments at all (see the factory-verdict note above); this constraint is
the narrower, operational one that also covers merely *triggering* someone else's pipeline.

**The safety track below is finished, and it is a precondition for this, not a substitute.**
Do not let it become the work again. And a shipped commit is not a running system — a
long-lived service holds the code it started with (`systemd ExecMainStartTimestamp`).

## Deploy safety — the operative rules

The 2026-07 safety track is closed; do not reopen it or start research on it. Its record — what
was sealed, the fifth write path through a worktree, what "verified" meant — is in
[`docs/history/claude-md-moved-2026-11-28.md`](docs/history/claude-md-moved-2026-11-28.md).

- **Pushes never use `--no-verify`** (commits may): consumer gate chains commonly hang off the
  pre-push hook, and bypassing it makes every one of them skip silently.
- **`once: true`** in the deploy manifest separates scaffold from knowledge, by OWNERSHIP, not
  file type — a session could undo it by accident; do not.
- **Deploying to a consumer.** Run `set-project init --dry-run` first and read the plan — it is
  honest about its own blast radius, including the bash engine. Then diff-check the consumer's
  `.claude/`, hook config and gate scripts after the real run; an empty diff on hand-authored
  files is the pass condition.

## Release safety — the resident lines

set-core is public: a pushed customer name or credential cannot be taken back. Three gates run
`set-leakscan` — git hooks on a human's commit and push, `set-hook-leakscan` on an agent's
`git commit` and `git push` — and none is redundant.

- **A gate that blocks is never bypassed**: no `--no-verify`, no `-c core.hooksPath=`. Fix the
  finding, move a machine-local value to local config (`set-config set <key> <value>`, read in code
  with `set_orch.local_config.get()`), or record a deliberate exception in
  `~/.config/set-core/leakscan-allow.txt` and say so out loud. A plain allow line does not silence
  a deny-list term: only a `literal:` line does.
- **The deny-list `~/.config/set-core/leakscan-deny.txt` is never committed anywhere** — the list
  is the leak. Nor is any pattern file that names a consumer.
- **Release order:** scan → push `main` → tag → scan the tag message → push the tag. After a
  history scrub push explicit refspecs only, never `--tags`, `--all` or `--mirror`.
- **Already pushed → the credential is compromised: rotate it.** Scrubbing history is cleanup.
- **Read [`.claude/rules/release-safety.md`](.claude/rules/release-safety.md) in full** before a
  release or a tag, before any history rewrite, when a gate blocks and the finding is not obvious,
  and before changing the scanner, its lists or its hooks. It is no longer loaded into every
  session: it loads by itself only when the scanner's own files or `docs/release/` are read.

## "comm" means `set-agent-comm` (`sac`) — stated by the user, 2026-08-19

**When anything in this project says *comm*, *messaging*, or *the bus*, the subject is
[`set-agent-comm`](https://github.com/tatargabor/set-agent-comm) (`sac`).** Three things are
separate, and only the first is *comm*:

- **`sac`** — rooms, typed messages, declared focus; it wakes an idle session. It reaches an agent
  that **enrolled a seat**. An unreachable agent is offered *enrolment*, never a second transport.
- **`/set:msg`, `/set:inbox`, `/set:broadcast`, MCP `send_message` / `get_inbox`** — the older
  git-based path through a `.set-control` worktree. Retired; it errors everywhere. Do not build on
  it, and never quote its numbers as comm's: that describes a working system as a dead one.
- **The runtime's own cross-session socket** — Claude Code's native channel. It reaches every live
  session, and it is not *comm* either.

## Cross-project file channel — superseded by `sac`

Coordination with another project's session runs over `sac` (above); the file channel's last
write was 2026-09-26. To read an old channel, the **`cross-project-channel` skill** has the
protocol. **The git-based control sync (`set-control-sync`, `.set-control`, the ~15 s commit
cycle) is NOT a channel — do not revive it.**

## Framework work goes through OpenSpec again — decided by the user, 2026-07-24

**Settled, not a preference.** OpenSpec was adopted here because set-core's accumulated knowledge
had outgrown what plain agent operations could carry; a capability that lives only in code, commit
messages and a decision log is that failure returning.

**The rule, and the line it draws:**

- **New capability, or a change to a contract → OpenSpec.** Use `/opsx:ff` when the shape is
  already known; it produces every artifact in one pass and costs little against work that
  needs tests and verification anyway.
- **A measured defect fix → a direct commit is fine** — unless it changes contract behaviour,
  in which case it carries a spec delta. This is the same distinction the integration track
  keeps making by hand: *a fix* versus *a mechanism*.
- **Behaviour that shipped without a spec is documented retroactively**, as a change whose
  tasks are already done, then archived so the deltas reach `openspec/specs/`. The first one
  is `2026-07-24-consumer-status-contract` (20 requirements, three capabilities). Do not
  invent a new format for this — that change is the worked example.

**What this does NOT license:** routing a five-minute peer-reported fix through a proposal, or
reopening the research habit the Discipline note below closes. Archive what you add: changes that
pile up unarchived are a measured failure mode here. And the delta parser **ends a section at any
`##` heading**, so a scope block inside `## ADDED Requirements` parses as zero requirements.

**The `/opsx:*` skills and commands are GENERATED — never customize them.**
`.claude/skills/openspec-*/SKILL.md` and `.claude/commands/opsx/*.md` are rewritten wholesale by
every `openspec update`. Put an OpenSpec-native rule in `openspec/schemas/spec-driven/schema.yaml`
or `openspec/config.yaml` (`context:`, `rules:`, `operations.*.guidance`), and a framework rule in
a framework-owned file. Full table and the measurements:
[`.claude/rules/openspec-artifacts.md`](.claude/rules/openspec-artifacts.md).

**Discipline.** Between 2026-07-14 and Phase 0′ this repo produced five research documents and zero lines of code while a six-line guard stood between an orchestration run and a production-data mirror. Research is not the default next step — shipping the listed items is. Before proposing a new investigation, check whether it is already answered in `docs/research/`.

**Known unrelated debt, and how to measure a regression.** This repo has a substantial
pre-existing failure count in `tests/unit`. **A debt figure is a measurement with a
timestamp — never quote a remembered number as a baseline**; every figure written down here
has gone stale within hours at least twice. The only check that works is a **set diff
against a baseline you actually ran**, and building that baseline correctly is subtle enough
to have been got wrong twice: the recipe, the three import roots, the session-end leak
assertion, and why `git stash` must never sit inside a killable command are in the
**`regression-baseline` skill**. Load it before claiming anything about a regression.

## Every reported defect goes into the bug register — stated by the user, 2026-08-19

**A defect that anybody reports — the user, you, a peer session — and that is NOT a
task in an open change goes into [`openspec/bugs/README.md`](openspec/bugs/README.md),
at the moment it is reported.** The user's reason is the one that matters: a session
runs out, and a defect held only in the conversation goes with it.

The line, in the user's own framing (*"olyat ami nem az adott change-be tartozik mint
task"*): in scope for an open change → it is a task in that change's `tasks.md`;
anything else → the register. A register entry leaves by becoming a task or a commit,
never by being deleted.

**Two conditions, and they are what decide whether the file is used or abandoned:**

- **Every entry names how it was MEASURED and what would prove it fixed.** A pile of
  "this looks wrong" is unactionable, which is the same as not having a register. The
  file's own format section carries the shape.
- **Closed with evidence, never removed.** A deleted entry and one that was never
  written are indistinguishable — the same reason a completeness claim must be a
  measurement rather than a summary.

**Verify a relayed report before entering it**, and enter the narrower statement the code
supports: that is the one somebody can act on, and the check costs seconds.

## The product is in ENGLISH — stated by the user, 2026-08-19

**set-core and every open-source `set-*` project are English**: code, identifiers, UI strings,
comments, `.md` documentation, OpenSpec artifacts, and — settled 2026-08-29 — commit messages, PR
bodies, tag messages and release notes. These repositories are public; a framework readable in
one language only is usable in one language only. The consumer projects are the Hungarian ones:
the domain lives on the project's side, and so does its language. The chat language is set in the
global `~/.claude/CLAUDE.md`.

⚠ **Which repositories are public is a MEASUREMENT WITH A DATE, not a list to inherit** — re-run
`gh repo list tatargabor --json name,visibility`.

**The exceptions are the load-bearing half of this rule:**

- **`docs/howitworks/hu/`** — a deliberate translation beside `docs/howitworks/en/`.
- **Test fixtures that simulate a Hungarian consumer** (`tests/e2e/scaffolds/**`). Translating
  them would weaken the test.
- **A verbatim quote of the user stays in the language it was said in**, inside the English
  sentence, comment or commit message: a paraphrase destroys the evidence a quote carries.
- **The domain word stays.** A consumer's business vocabulary is not a technical term to translate.

**History is NOT rewritten.** The older commits and docs are Hungarian, the new ones English; a
mass rewrite would break every sha reference in the bug register, the living record and the
archived changes. Expect a mixed log — deliberate, not drift.

**There is no i18n layer** — UI strings are literals and tests assert them. Translate a file and
its tests in the same commit, and say in the commit which files are still untranslated.

## External Project Confidentiality

**NEVER reference external/private consumer projects by name** in set-core code, comments, commit messages, specs, rules, templates, or documentation. When adopting lessons, patterns, or fixes from consumer projects (E2E runs, harvest, diagnostics), always generalize — describe the pattern, not the source. Consumer project names are private and must not leak into the framework codebase.

**The boundary is persistence, not naming.** set-core may read and display a consumer's data
at runtime — that is the whole point of the abstraction — but it must **persist nothing
derived from it**: not into this repo, not into a committed artifact, and not into any cache,
log, or debug dump that can leave the machine. The interface stays domain-free (`bugs()`,
`changes()`, `releases()`), while what it reads is full of domain: partner names, order
numbers, reporter email addresses, client process descriptions, business rules quoted in
review findings.

Two carriers cross this line without anyone deciding to:
- **The memory system.** A memory written while working on consumer data can capture that
  data verbatim. The automatic session-end extraction that made this routine is gone with
  the removed subsystem, but a hand-written memory carries the same risk. Generalize before saving —
  describe the pattern, never the instance — and treat a memory naming a consumer entity as a
  defect to correct, not as harmless.
- **Diagnostic output.** Error paths that dump a record, a URL, or a row to aid debugging.
  Log the shape, not the content: `db_safety.py` logs a URL's scheme and nothing else, which
  is the pattern to copy.

## Memory — the native layer, and what it does NOT do

**set-core ships no memory subsystem** — the one it had was removed on 2026-08-22 (why: the
history file). Memory is Claude Code's own per-repository directory, indexed by `MEMORY.md`
(see "Persistent Memory" below for how it loads); **do not introduce a second store beside it.**
Prune the index at **150 lines or 20 KB** — past 200 lines / 25 KB it is cut silently.

**Two rules on what may be written, both learned the expensive way:**

- **A memory records a fact, never a claim about the user's state.** No inferred emotion, no
  sentiment label the source text does not support. And **never store a harness artifact
  verbatim** — a task notification, a cross-session message, another agent's system prompt,
  a transcript fragment. Those were 89.8 % of what the old system injected.
- **Confidentiality survives the removal.** No memory file may carry a consumer project
  name, a partner name, a personal name, or content derived from a customer's data.
  Generalise before saving; a memory naming a real entity is a defect to correct, not
  harmless content. See External Project Confidentiality above.

### Memory Safety During Verification
Memory is a hypothesis, not a verdict. During `/opsx:verify`, always check the filesystem
(Glob, Grep, Read) — never skip a check because a memory says "known false positive" or
"same pattern". A memory records what was true when it was written, and it is not
branch- or worktree-aware.


Also read [`templates/core/rules/spec-verify-gate.md`](templates/core/rules/spec-verify-gate.md)
when you run `/opsx:verify` by hand. The generated skill performs neither the framework's
extra checks (traceability matrix, acceptance criteria, scope boundary, overshoot, the
per-change `verify-hook.sh`) nor the two sentinels the gate parses. The orchestrator's gate
resolves and names that file automatically; an interactive run does not.

## Where the longer text went

Rationale, measurements and superseded wording moved out of this file are kept verbatim in
[`docs/history/claude-md-moved-2026-12-08.md`](docs/history/claude-md-moved-2026-12-08.md) and
[`docs/history/claude-md-moved-2026-11-28.md`](docs/history/claude-md-moved-2026-11-28.md). They
are records, not instructions; read one when a rule here seems to lack its reason.

## Auto-Commit After Apply
<!-- set-core:managed — DO NOT edit or remove this section. It is auto-generated by `set-project init`. -->

After a skill-driven apply (e.g. `/opsx:apply`) finishes or pauses, automatically commit all changes. Follow the standard commit flow (stage relevant files, write a concise commit message).

## E2E runs and consumer diagnostics

set-core is developed and battle-tested through consumer projects. Everything about
setting up a run, starting the sentinel, comparing two runs, harvesting framework fixes
from a consumer, and running the web dashboard's Playwright suite is in the
**`e2e-runs` skill** — load it before touching any of that.

**The one rule that stays resident, because breaking it costs a whole run:** NEVER
initialize an E2E run by hand. Use `tests/e2e/runners/*.sh`. If you must init manually,
`--project-type web --template nextjs` is mandatory — without it no `project-type.yaml`
is written, `NullProfile` loads, and every integration gate silently skips.

## Compact Instructions

When compacting context, always preserve:
- Current OpenSpec change name and task progress (e.g., "working on modernize-claude-config, 15/30 tasks done")
- List of files modified in this session
- Active worktree path (if working in a worktree)
- Test commands and their last pass/fail results
- Any unresolved errors or blockers
- The cross-project channel dir (if one is active) and the last entry read on each side — the
  section above names where it lives; the `cross-project-channel` skill carries the protocol
- **The living record's path, and that it is read BACK, not summarised forward.** A compact
  keeps confidence and loses precision; the record is the only carrier that does not. If the
  summary and `docs/integration/consumer-integration.md` disagree, the file wins.
- **That a watch (Monitor, cron) is CHECKED after the compact, not re-armed on reflex.** Both
  survive it, so an unconditional re-arm produces duplicates, and nothing reports a watch's death:
  `CronList` for the cron, `pgrep -af "<watched file>"` for the Monitor — never
  `ps -p <remembered pid>` and never a task registry. Then fill only the real gap.

## Getting Started
<!-- set-core:managed — DO NOT edit or remove this section. It is auto-generated by `set-project init`. -->

See [START.md](START.md) for application startup commands (install, dev server, database, tests).

## Persistent Memory
<!-- set-core:managed — DO NOT edit or remove this section. It is auto-generated by `set-project init`. -->

This project uses Claude Code's own per-repository memory: Markdown files under
`~/.claude/projects/<project-slug>/memory/`, indexed by `MEMORY.md`.

**How it actually loads — the limit matters:**
- Only the **first 200 lines, or 25 KB**, of `MEMORY.md` are injected at session start.
  Content past that cut loads for nobody, and nothing warns you. Keep the index to one
  line per memory.
- The individual topic files are **not** loaded at startup. Read them with ordinary file
  tools when the index says one is relevant.
- Use `/memory` to browse and edit, `/context` to see what actually loaded this session.

**What it does NOT do**, so you reach for a documented absence rather than a missing
feature: no semantic search, no tag filtering, no temporal queries, no full-text search,
no cross-device sync, no version history, and no automatic session-end extraction.
Searching means reading the index and opening the file it points at.

**Writing a memory:** one fact per file, with a `name`, a one-line `description`, and a
`type` of user / feedback / project / reference. Add a one-line pointer to `MEMORY.md`.
Never store a harness artifact verbatim — a task notification, another agent's prompt, a
transcript fragment — and never record a claim about the user's emotional state.

**Confidentiality:** no memory file may carry a consumer project name, a partner name, a
personal name, or content derived from a customer's data. Generalise before saving; a
memory naming a real entity is a defect to correct, not harmless content.
