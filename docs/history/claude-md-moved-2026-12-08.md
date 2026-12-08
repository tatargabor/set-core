# CLAUDE.md sections moved out on 2026-12-08

Moved VERBATIM from the project `CLAUDE.md`, which loads into every request of every session in
this repository. Measured on 2026-12-08 (`docs/research/token-usage-2026-12-06.md`, section "What
the fixed part of a request consists of"): the repository's own text was 37 758 of the 72 086
tokens a first request carried. The owner chose to have the resident set shortened. What each block
was replaced with is in `CLAUDE.md`; the operative rules stayed there. This file is a record, not
an instruction. It continues `claude-md-moved-2026-11-28.md`.

The blocks are in the order they had in the file.

---

<!-- moved block: goal 2: the two corrections of 2026-07-24 -->

   *Corrected 2026-07-24 after the consumer's side caught it:* this said "test environment"
   and "live environment", which is narrower than what was asked for and produces a
   different next step. An environment is a place — is it up, what is its URL. A **system**
   also covers whether its tests run, whether they are green, and when they last ran.

   *Corrected again the same day, because this paragraph was stale in the direction that
   causes wasted work:* it said the second "needs its own contract command and is not
   built", and a session reading only this file would have gone off to build one. Both are
   done — the test system through a `commitsSince`-carrying answer that deliberately has no
   `ok` field, the live system through a separate `health` command — and **neither cost the
   framework a single change**, which is the seventh time the declaration-driven design has
   held. Goal 2 is a closed item; goal 5 is the open one.

---

<!-- moved block: the set-factory verdict note -->

**On the `set-factory` verdict, which this partly supersedes.** The user has asked for a
factory layer directly, so the 2026-07-19 "no" no longer settles the question — but read
what it actually rejected before treating this as a reversal, because most of it still
holds and the distinction is what keeps the work honest:

- **Still rejected, and nothing above asks for it:** a new repo or layer above set-core;
  the meetings→requirements pipeline (permanently out); set-core *executing* deployments.
- **The verdict's own finding, which the goals above are a direct continuation of:** the
  factory frame *is already* the set-core ↔ project split, the OpenSpec chain *is* one
  ADW, and the genuinely missing piece is a **router between differentiated ADWs**
  (chore / bug / feature / hotfix) — an extension of an existing router, not a new system.
- **The one real tension, and how it resolves:** the verdict said delegate release and
  promotion to the tools that already do them. The goal above is to *plan, prepare and
  manage* releases, which is not the same act as shipping them. set-core shows the state
  and helps decide; the project's own CI remains the only thing that deploys. Keep that
  line visible in whatever gets built — it is also the consumer's own iron rule.

---

<!-- moved block: the "comm means sac" section with its measured table -->

## "comm" means `set-agent-comm` (`sac`) — stated by the user, 2026-08-19

**When anything in this project says *comm*, *messaging*, or *the bus*, the default subject is
[`set-agent-comm`](https://github.com/tatargabor/set-agent-comm) (`sac`, `~/code2/set-agent-comm`)
— the newer external system, and the good one.** Written down because a session got it wrong in
exactly the way that costs a decision: it read a review finding's "framework bus" column as the
**git-based** `/set:msg` path and merged that path's measurement into `sac`'s, which made a
working system look dead.

The three things are separate and only one of them is *comm*:

| | what it is | measured state |
|---|---|---|
| **`sac`** — THIS is comm | file channel + registry, rooms, typed messages, declared focus, appending writes, and it solved waking an idle session | 2026-08-19: **2 of 4** live agents reachable — see the enrolment note below |
| `/set:msg`, `/set:inbox`, `/set:broadcast`, MCP `send_message`/`get_inbox` | the **older git-based** path through a `.set-control` worktree | 2026-08-19: **0 of 39** registered projects have that worktree, so these error everywhere. Do not build on it; do not quote its numbers as comm's. |
| the runtime's own cross-session socket | Claude Code's native channel, `/run/user/1000/cc-socks/<pid>.sock` | reaches every live session because a session does not opt into existing |

**Why `sac`'s coverage is not a defect, and what follows from it — the user's answer, 2026-08-19:**
`sac` knows an agent that **enrolled a seat**; it cannot message one that has not. That is not a
gap to route around with a second channel — **enrolling an agent is its own module**, and the way
to 4-of-4 is to enrol, not to keep two transports alive forever. So a surface that finds an
unreachable agent offers *enrolment*, never a parallel path.

**And the older path's number must not be borrowed.** `0/39` is a fact about the git-based
worktree bus. Stating it about "comm" describes a working system as a dead one — the same
defect class as measuring a proxy instead of the thing, with the fail direction that abandons
something that works.

---

<!-- moved block: OpenSpec: why it was reopened -->

**On the set-core side this is settled, not a preference.** It was reopened because a day's
work slipped past it unnoticed: **81 commits, zero through an OpenSpec change**, and set-core's
largest new capability — the consumer status contract — had **no capability spec at all**.
The user's reason is the one that matters and it is not process hygiene: OpenSpec was adopted
here because set-core's accumulated knowledge had outgrown what plain agent operations could
carry. A capability that lives only in code, commit messages and a decision log is exactly
that failure returning.

---

<!-- moved block: OpenSpec: what it does not license, and the generated skills -->

**What this does NOT license.** It is not a reason to route a five-minute peer-reported fix
through a proposal, and it does not reopen the research habit the Discipline note below
closes. Two measured cautions, both current: **10 of 28 existing changes fail
`openspec validate --strict`**, and the last archive before 2026-07-24 was in April — so
adding changes without archiving them is a real failure mode here, not a hypothetical one.
The delta parser also **ends a section at any `##` heading**, so scope blocks written inside
`## ADDED Requirements` parse as zero requirements and validate as an empty change.

**The `/opsx:*` skills and commands are GENERATED — never customize them (2026-08-17).**
`.claude/skills/openspec-*/SKILL.md` and `.claude/commands/opsx/*.md` carry
`generatedBy: "<cli-version>"` and are rewritten wholesale by every `openspec update` — no
preserve marker, no merge. An update from 1.1.1 to 1.9.0 took with it the spec-verify
sentinels the gate parses, the `input.md` pre-read and the domain-knowledge loading; two
unit tests noticed and nothing else did. The direction matters: the new upstream versions
were **better**, so reverting was never the answer — only the carrier was wrong. Put an
OpenSpec-native rule in `openspec/schemas/spec-driven/schema.yaml` or `openspec/config.yaml`
(`context:`, `rules:`, `operations.*.guidance` — all three measured to reach the agent), and
a framework rule in a framework-owned file. Full table and the measurements:
[`.claude/rules/openspec-artifacts.md`](.claude/rules/openspec-artifacts.md).

---

<!-- moved block: the second set-factory paragraph -->

**Partly superseded — see the goals section at the top of this file.** The 2026-07-19
verdict (`docs/research/set-factory-verdict-2026-07-19.md`) still governs three things and
they are not open: no new repo or layer above set-core, the meetings→requirements pipeline
is permanently excluded, and set-core never *executes* a deployment. What the user has since
asked for — seeing project status in set-core, and planning/preparing/managing releases —
sits outside those three, and the verdict's own finding (the missing piece is a router
between differentiated ADWs) is what it continues.

---

<!-- moved block: bug register: the relayed-report case -->

**And verify a relayed report before entering it.** The first three entries came from
three different reporters and one was wider than the code: "the screen cannot stop an
agent at all" was really "stopping is reachable only through an open terminal". The
narrower statement is the one somebody can act on, and the checking cost seconds.

---

<!-- moved block: the English-product section -->

## The product is in ENGLISH — stated by the user, 2026-08-19

**set-core and every open-source `set-*` project are English.** Code, identifiers, UI strings,
comments, `.md` documentation, OpenSpec artifacts — all of it. The reason is not taste: these
repositories are public, and a framework nobody outside one language can read
is a framework nobody outside it can use.

⚠ **Which repositories are public is a MEASUREMENT WITH A DATE, not a list to inherit** — re-run
`gh repo list tatargabor --json name,visibility`; a remembered list has been wrong in the
reassuring direction before.

**The consumer projects are the Hungarian ones** —
which is the same split the abstraction already draws: the domain lives on the project's side,
and so does its language.

**The chat language is set in the global `~/.claude/CLAUDE.md`** (Hungarian chat, owner's
decision 2026-10-29, confirmed 2026-11-03); this file's 2026-08-29 "talking to the user is
English" line was superseded by it and moved to the history file.

**The exceptions do not follow the conversation into English.** A verbatim quote of the user stays
in the language they said it in — inside an English sentence — for the same reason it does in a
commit message: a paraphrase destroys the evidence a quote carries. Same for the domain word.

**The exceptions are the load-bearing half of this rule**, because a rule stated without them
is either ignored or applied to things it would damage. Measured on 2026-08-19: **130 `.md`
files under this repo carry Hungarian**, and most of them are one of these:

- **`docs/howitworks/hu/`** — a deliberate translation living beside `docs/howitworks/en/`.
  A translated doc set is not a breach of an English-first rule; it is the rule succeeding.
- **Test fixtures that simulate a Hungarian consumer** (`tests/e2e/scaffolds/**`). Translating
  them would make the fixture stop resembling what it stands for, and weaken the test.
- **Verbatim quotes of the user inside English comments.** A quote is a quote because it is
  what was actually said; paraphrasing it into English destroys the evidence it carries.

Everything else — a UI string, a doc, a spec, an error message — is English.

**There is no i18n layer** — UI strings are literals and tests assert them. Translate a file and
its tests in the same commit, and say in the commit which files are still untranslated.

**SETTLED 2026-08-29 by the user: commit messages are ENGLISH from now on.** This paragraph
used to say the question was deliberately left open, and it is now closed in the English
direction — the user's words were *"tell agents here in the project to switch to english"*, and
the consumer side is switching in the same round.

**What changes:** every commit message written from now on, in this repo and in every public
`set-*` repo. Same for anything else an agent writes that lands in the repository or in a
published artifact — a PR body, a tag message, a release note.

**What does NOT change, and both halves are load-bearing:**

- **History is NOT rewritten.** Measured 2026-08-29: 38 of the last 40 subjects carry Hungarian
  diacritics, out of **2641 commits total**. Converting a history is a different act from writing
  the next message; a mass rewrite would break every sha reference in the bug register, the living
  record and the archived changes, for no reader's benefit. So expect a mixed log — deliberate,
  not drift.
- **The three exceptions above still hold.** A verbatim quote of the user stays verbatim, inside
  an English message; `docs/howitworks/hu/` stays translated; the Hungarian-consumer test fixtures
  stay Hungarian. A commit message quoting the user says what was actually said.
- **The domain word stays.** The consumer's business vocabulary is not a technical term to
  translate — that rule is unaffected by which language the surrounding sentence is in.

---

<!-- moved block: compact instructions: the channel-watch bullet -->

- **That the channel watches must be CHECKED after the compact, not re-armed on reflex.**
  Both the Monitor and the cron survive it (verified), so an unconditional re-arm produces
  duplicates — two notifications per entry, two answers to one question. Nothing reports a
  watch's death either, and a peer waiting on an answer looks exactly like a peer with
  nothing to say: `CronList` for the cron, `pgrep -af "<watched file>"` for the Monitor —
  never `ps -p <remembered pid>` and never a task registry, both of which answer a
  different question than the one being asked. Then fill only the real gap.
