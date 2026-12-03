## Context

`fleet-auto-answer` forks the asking session, hands it ranked `set-kb` hits plus fixed decision
locations, and derives the tier (`decided` / `found` / `likely`) from references it checks
verbatim (`check_references`, `lib/set_orch/fleet/auto_answer.py`). For a closed option list, a choice
outside the options counts as no decision (`parse_decision`). The relay's answer store already accepts
free text (`deliver_answers` writes `{"valasz": text}`, the same thing the chat bridge writes), so
a designed answer needs no relay change.

The requester's own side already applies the same triage BEFORE a question is asked: its question
guard requires a "why asked" line. This change is the decider's half of that discipline, and it
follows the consumer's shape rather than inventing a parallel one (CLAUDE.md, "read their mechanism
before designing ours").

## Decisions

### D1. `designed` is a tier, not an option
A designed answer is free text and lies outside the options by nature. Adding it as a pseudo-option
would also put it on every channel post. So the model returns `tier: "designed"`, a free-text
`choice` that states the behaviour, and a required `not_a_question` line that says why the question is
product behaviour the session can settle. `parse_decision` accepts a choice outside the options
only with this tier, and only for `ask` kinds. A `designed` entry without `not_a_question` is
treated as no decision.

**Why a tier:** the tier is what the log, the headline and the allow rule already branch on, so a
designed answer reaches every one of them through an existing seam.

### D2. When a designed answer may be written
`designed` is derived, like the other tiers: the model's claim is kept only if the answer passes the
same checks. It is **allowed** (proposed, then written after `window_s` unless a human answers)
when it carries at least one checked file reference, which is the case the request describes (the
answer sat in a research note), or when its confidence is at or above `likely_min`. Otherwise it is
forwarded with the `🔴 YOU DECIDE` mark and the design attached as the recommendation.
The outward pattern check runs over the design text like any answer. The model is told to abstain,
not design, on strategy, taste, money, people and public statements, which is the delegation
prompt's list.

**Rejected: never write `designed`, only recommend it.** The owner's complaint is that they were
asked at all. A proposal they must still answer is the status quo with a nicer post. The window and
the human-wins rule already give them the veto.

### D3. The mark
In the headline from `auto-answer-owner-marker`, an allowed designed answer starts
`🧩 NOT A QUESTION — «<design>» will be answered at <HH:MM> unless you answer first`, followed by the
`not_a_question` line. The envelope field stays `status: "auto"` (a poster routes on status), and
gains `tier: "designed"`, so a poster that wants to can show it differently.

### D4. Lookup commands: the `set-kb` contract, generalised
`auto_answer.lookup_commands` is a list of argv strings, split with `shlex` and run with no shell.
It is read machine-wide and from the asking project's scoped config (the project name comes from the
session's cwd through the runtime resolver). The two lists are concatenated and duplicates dropped.
Each command:
- gets the question query (the same string `kb_candidates` builds) as its LAST argument and as
  `SET_AUTO_ANSWER_QUERY`, with stdin `/dev/null`, cwd = the asking session's directory;
- is bounded by `auto_answer.lookup_timeout_s` (default 10 s, the `set-kb` bound). All commands run
  in parallel with the `set-kb` search, so the lookup costs the slowest one, not the sum;
- must print the `set-kb search --json` shape: `{"hits": [{"path", "headingPath"|"heading",
  "snippet", "project"?}]}`. Anything else, a non-zero exit or a timeout means "not used", with
  the reason in the decision notes;
- contributes at most `KB_LIMIT` hits, labelled with the command's name. A relative `path` is
  resolved against the asking cwd, and a command for another tree must print absolute paths,
  because `check_references` verifies an excerpt against the file it names.

"Read-only" is the operator's contract with the command, not something the decider can enforce. The
trust level is the same as `forward_command`, which is also an operator-configured command on this
machine. Logs carry the command's name and the hit count, never hit text.

**Rejected: more `extra_paths`.** The request says why: the right file is found by ranking, and a
family of projects can hold thousands of notes.
**Rejected: linking more indexes into `set-kb`.** `kb-linked-projects` already does that for one
corpus with set-kb's own index. A family search with its own ranking and its own index format is not
a set-kb index. A command is the seam that needs nothing from either side.

### D5. Not now: scheduled re-triage of open-question lists
A timer that walks a project's open decision rows and proposes designs for the ones that are not
questions is a different actor. It has no waiting call and no window, and its input format belongs
to the project. It needs a declared "open questions" source (likely a status-contract command, in the
same way bugs and releases reach the framework). The requester is running a one-off triage of 39 rows
today. Its outcome is the evaluation set for D1's prompt, and it stays on the machine: only synthetic
fixtures are committed.

## Risks

- **A wrong design is written.** Mitigations: the window, the `🧩` headline on the channel, the
  human-wins rule, the outward check over the design text, and the project's never file. The decision
  log records `tier: designed`, so a run of overruled designs shows up in the panel's recent list.
- **A slow lookup command delays every decision.** It is bounded per command and runs in parallel.
  The bound is counted outside the fork's `decide_timeout_s`, as the kb search already is.
