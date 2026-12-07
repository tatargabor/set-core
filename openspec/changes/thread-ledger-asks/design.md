## Context

`thread-ledger-find` reduces a settled session to a digest by script (the person's typed
prompts, dictations, the closing text of each agent turn, edited files, commit subjects), gives
batches of digests to a reader (GLM-5.3, or Sonnet where the project's rules deny GLM) and
stores what comes back as candidates under a quote rule. Its prompt already asks for "every
piece of work the person asked for, or the agent promised".

Measured 2026-12-07 on the real ledger, by rebuilding each candidate's digest and locating its
quote: 95 candidates, 86 with the quote in an `AGENT` line, 7 in a `PERSON` line, 2 in the
header, 0 in a dictation. The reader quotes the agent's own summary of what is open, because
that is where an open item is stated most plainly. An instruction the agent dropped without a
word has no such sentence, so it is the least likely to be returned.

Three more facts shape the design:

- A digest is cut to `threads.find.digest_chars` by keeping the first fifth and the last four
  fifths of its lines, whoever said them. A typed prompt is cut at 2 500 characters and a
  dictation at 6 000, without a mark.
- A candidate has no field for who said its quote, and none for what it is about beyond the
  project of the session it was found in. An instruction dictated in one project about another
  is stored under the first.
- The knowledge search (`set-kb`) indexes a project's markdown by section, with the project's
  own language and stemming settings, and a project may already be searched from another one
  (`kb-linked-projects`). Its text match is lexical.

The owner asked for this as part of the system and not as a study, so every measurement below
is a command that stays, not a script in a research folder.

## Goals / Non-Goals

**Goals:**
- The person's own instructions are the unit that is listed, each with a state.
- Who said a quote is a fact read by script, never a model's claim.
- A thread says which project and which function it is about, as a lead that can be checked.
- Recall and link quality have a figure, printed by a command, on a sample the owner labels once.
- No new model call and no new dependency.

**Non-Goals:**
- Judging, merging across sessions, pushing to the now card or Discord, starting work
  (`thread-ledger-judge-act`).
- A semantic index. This change produces the figure that decides whether one is needed.
- Reading tool output or file contents to find instructions.

## Decisions

### D1 — `said_by` comes from the digest line, not from the answer

The digest's lines already carry a label (`PERSON:`, `PERSON (dictated):`, `AGENT (closing text
of the turn):`). The builder returns, next to the text, the start offset, label and time of
each line; the finder finds the stored quote's offset with the same whitespace-normalised match
the quote rule uses, and reads the label of the line that offset falls in.

Alternative: ask the model for a `from` key. Rejected: the model's claim would need the same
check to be trusted, so the check alone is enough, and one key fewer leaves the low-effort GLM
reader less to get wrong (a missing key cost every candidate once, `thread-ledger-find` 5.6).

A quote that starts in one line and ends in the next takes the label of the line it starts in.
The quote rule already demands one unbroken substring, so this is rare; the test names it.

### D2 — One call, two kinds of answer line

The answer keeps the candidate line as it is and gains a finished line:
`{"session": …, "ask": "<words from a PERSON line>", "done": "<words from the digest that show it>"}`.
The prompt is reordered to start from the person's lines: first every separate instruction of
the person, then what the agent promised or named as next.

Why finished lines at all, when only open work is stored: without them an instruction that is
missing from the answer reads the same as one that was done. With them, each run has a
denominator (listed, finished, open), and the labelled sample can tell a miss from a finish.

Why an unproven finish becomes a candidate and is not dropped: the two ways of being wrong are
not equal. A finish accepted without proof hides open work quietly; a finished instruction
shown as open costs the owner one glance, and the hourly trace check can still close it. The
instruction quote must stand in a `PERSON` line either way, so the reader cannot create an
instruction from its own words.

Where the proof may stand (added after the review of the first implementation): only in the
subject of a commit, or in an agent's closing text that comes after the instruction. That a
quote exists somewhere in the digest shows nothing — the header line that says no commit was
made exists too, and so does the rest of the person's own line. The person's later words are
not accepted either: to a script a repeated instruction reads the same as a confirmation.

Which reader (decided on task 3.5's figures): Sonnet. On the same sessions the new prompt
raised the person-said candidates from 1 to 16 on Sonnet with nothing dropped, and on GLM at
low effort the stored candidates fell from 65 to 18. `threads.find.asks_reader project` hands
the choice back to the project's rules. A session already read by the older prompt is read
once more, inside the nightly budget: the backlog is the place the dropped instructions are.

Alternative: a second call that reads only the person's lines. Rejected: it doubles the calls
of a run whose budget is the bound the owner set, and the state of an instruction cannot be
read without the rest of the digest.

### D3 — Shortening drops the agent's text first

When the lines exceed the budget: agent closing texts are left out, from the middle of the
session outward, until the digest fits; each run of left-out lines becomes one marker line, as
today. Only when the person's lines alone exceed the budget is a person's line cut, the longest
first, and the cut carries `[cut: N characters]`. The per-line caps stay (they bound a pasted
document) and get the same marker. A quote that includes a marker is refused, so a cut cannot
be quoted as if it were said.

The first task measures how many digests reach the cap today and how many person lines are
cut, before the order changes: the size of this problem is not known, and the default size may
be the better lever.

### D4 — The project is named by an exact name or a configured alias, never by a part

`about_project` is found by whole-word match of registry names and of the keys of
`threads.links.aliases` (machine-local config: alias → registry name), compared without
diacritics and case. Hungarian suffixes are handled by letting a match end at a word boundary
or at a hyphen-less suffix of up to four letters directly after an **alias** (so the alias
`billing` matches `billingbe`); a registry name is matched exactly.

Alternative: match the last part of a hyphenated registry name. Rejected: those parts are
common words (`web`, `office`, `platform`), and a wrong project is worse than none, because the
link search then runs in the wrong index and returns plausible places. The alias list is the
owner's vocabulary for his projects; it is short, it lives outside every repository, and
`set-threads status` reports an alias that points nowhere.

### D5 — Links come from the target project's own index, through `set-kb`

The finder calls the knowledge search for the target project with that project's configuration
(the path `kb-linked-projects` already takes: the other project's index, not a copy), with the
instruction's title and quote as the query, the index as it stands (no rebuild in a find run),
and a time limit per search. Results under the OpenSpec specification and change folders are
taken first; the kind is read from the path. Three links at most, as path and heading only.

A search costs no model call, so it runs for every person-said candidate at store time, and
again on a later run for a candidate whose state is `not-searched`. The run has one bound for
all link searches together; what is over it is left `not-searched` with the reason `budget`.

Alternative: let the reader name the capability. Rejected: the reader sees the digest, not the
project's specifications, so it could only guess a name.

### D6 — The sample is the owner's, on the machine

`~/.local/state/set-core/threads/sample.json`: a list of sessions (project key and session id),
each with instructions written by hand: an id, a few identifying words copied from the session,
whether it was typed or dictated, whether it was finished in that session, and optionally the
project and the place (path, or path and heading) it is about. `set-threads eval` matches a
returned line to a label when the label's words stand in the returned quote or the other way
round. Without `--read` it uses the ledger and the last run's finished lines for those
sessions, so measuring costs nothing; `--read` reads exactly the sample's sessions again.

The finished lines of a run are kept for the sample's sessions only, as the instruction's quote
with the time it was kept. (First written as "the quote's hash"; changed while building: a hash
cannot be matched to a label by its words, and the sample that sits beside it already holds the
person's words for the same sessions.) A session with no such entry was read before it joined
the sample and is reported as `not-kept`, in neither count, until `eval --read` reads it again.

Matching is one to one and by word sequence: a returned instruction satisfies at most one label,
punctuation and case are folded, and a label needs at least three words. The link figures keep
every labelled instruction with a place in their group — also the ones the finder never
returned — so a link share cannot look better because recall was worse.

The sample is not in the repository because its words come from sessions of projects whose
content must not be persisted here.

### D7 — The technology question is decided by `eval --links`, on a stated figure

The owner asked whether an indexing technology should be added so that relations between the
projects' information can be seen. This change does not add one. It adds the links with the
search that exists and measures them, apart for dictated (Hungarian speech against mostly
English specifications) and typed instructions. The decision rule, written before the figure
exists: with at least twenty labelled instructions in a group, if the right place is among the
three links for fewer than six in ten of the dictated group, a change for a semantic lane in
the knowledge search is proposed, with these figures as its baseline; otherwise none is. The
outcome is recorded in this change's tasks.

### D8 — Nothing new leaves the ledger

The new fields are in the same machine-local ledger files as the candidates. The log and the
run summary keep to the existing rule: counts, project keys, reader kinds and reason words,
never a quote, a title, a path of another project or an alias.

## Risks / Trade-offs

- [The longer prompt lowers what the GLM reader returns at low effort] → Task 3.5 reads the same
  sessions with the old and the new prompt before the night run uses the new one; if admissible
  candidates fall, the instruction pass is given to the Sonnet reader only.
- [The reader lists finished instructions in bulk and the answer hits the output limit] → the
  finished line has two keys besides the session; the summary prints lines that were no object,
  which is where a cut answer shows.
- [An alias list nobody maintains] → without aliases the feature still records the session's
  project and exact names; `eval --links` prints how many labelled instructions named a project
  the finder did not record.
- [A link is read as a fact] → it is printed with `likely about`, its quality figure is printed
  by `eval`, and no action in this change uses it.
- [The sample is small] → the figure is printed with its count, and the decision rule in D7
  does not apply under twenty in a group.
- [More person-said candidates make the unjudged list longer] → they are listed apart
  (`--asks`), and the header count still excludes candidates until `thread-ledger-judge-act`.

## Migration Plan

1. Measure (group 1), then ship `said_by` alone: it changes no answer and backfills the stored
   candidates on the next run.
2. Ship the new prompt behind `threads.find.asks` (default `on` after task 3.5 passes; `off`
   restores the old prompt and answer handling).
3. Links and views, then the sample and `eval`.

Rollback: `threads.find.asks off` and `threads.links off`. The new fields are additive; an
older reader of the ledger ignores them.

## Open Questions

- Should a finished instruction be visible anywhere (a count per session on the panel)? Left
  out until the owner has read the first week of `--asks`.
- Whether the same instruction said in two sessions should be shown once is
  `thread-ledger-judge-act`'s merge; until then `--asks` shows both.
