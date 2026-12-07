## Context

Step two and three of the thread ledger: a cheap model reads session digests and names
candidates, a script checks whether each candidate has been finished since. The prototype is in
`docs/research/scripts/` (`thread_session_digest.py`, `thread_finder_prompt.txt`) and was run
on three sessions.

What the probe measured, and what it did not:

- 19 of 25 candidates carried an exact quote; the other 6 are dropped by a string comparison.
- Of 10 candidates checked by hand, 5 were still open and 5 had been closed by a trace a script
  can read. One of the 5 still-open ones had an inexact quote: the gate drops a true item.
- About 16 000 of the 20 000 input tokens per call were the harness, not the digest.
- **Recall was not measured**, nor a session that is mostly dictated Hungarian, nor any project
  other than this one.

The model-routing rule binds this change: GLM reads and never returns a verdict; a project whose
rules forbid GLM is not read by GLM; a verdict comes from Anthropic.

## Goals / Non-Goals

**Goals:**

- Every settled person-driven session is read once, by the model its project allows.
- What the finder returns can be checked by a string comparison before it is stored.
- A candidate that was finished since closes by itself.
- The owner can read the candidates for a week and say whether they are worth pushing.

**Non-Goals:**

- Deciding that a candidate is real, merging duplicates, writing the one-line ask
  (`thread-ledger-judge-act`).
- The header count, the now card, Discord.
- Reading tool output, file contents or subagent transcripts: the digest leaves them out.

## Decisions

**D1 — The digest is built by script and is the only thing a model sees.** Person prompts with
`promptSource` `typed` or `queued`; the text a dictation hands over (it arrives as the result of
a tool call, not as a prompt — the first prototype dropped every dictation); the last text block
of each agent turn; paths of files written or edited; commit subjects; the end state. Subagent
records are left out. Per-item length caps keep a pasted document from filling the digest.

**D2 — A commit is counted only at command position.** The prototype counted a script body that
contained the words `git commit` as a commit. The pattern anchors on the start of the command or
after a separator, and the wrong input is a test fixture.

**D3 — Sessions of one project share a call, up to `threads.find.batch_tokens`.** The harness
floor was 16 100 tokens per call against 4 000 to 8 000 of digest. Each digest in a batch is
fenced with its session id and every candidate names the session it came from; the quote is
checked against that session's digest only. Alternative considered: a direct API call without
the harness — rejected for now, because the deny rule, the credit-exhaustion handling and the
credentials already live in the `glm_read` runner, and a second path would have to copy them.

**D4 — The reader is chosen per project by an existing rule, not a new one.** GLM-5.3 unless
`glm_read.deny` matches the project; then Sonnet through the Anthropic-only headless runner
(the one `set-verdict` uses, which removes the GLM endpoint, token and alias keys);
`threads.find.skip` reads nothing. The owner's decision of 2026-12-06 is the Sonnet branch.
GLM-5.3-flash is not used: it measured no better at more tokens and more time.

**D5 — The quote rule is the admissibility gate, and it is allowed to drop true items.** A
candidate is stored only when its quote, with whitespace normalised, is a substring of the
digest of the session it names. The probe shows this costs some true items. The other
direction — storing what cannot be checked — is how the removed memory subsystem filled with
noise. The dropped count is reported per run so the cost stays visible.

**D6 — A candidate is not a thread yet.** It is stored in the same ledger with origin `found`
and state `candidate`, carrying the quote, the model's state word, the trace text and the
session id. It does not count on the header and is not pushed. `thread-ledger-judge-act` turns
candidates into threads or rejects them.

**D7 — The cursor moves only past a session that was read.** A call that fails, times out or
returns no parseable line leaves every session of that batch unread. GLM out of credit
(`[1113]`, `[1302]`) ends the GLM part of the night; the Sonnet part still runs. A session
unread for three nights is read by Sonnet. Sonnet is allowed wherever GLM is, so this fallback
never sends a tree to a model its rules forbid; the reverse fallback, to GLM, does not exist.

**D8 — A session is read when it is settled, and again when it grows.** Settled means quiet for
two hours. A session that grows later is digested again whole; candidates are keyed by session
and quote, so the same finding is the same record.

**D9 — Only a specific trace closes.** Closing traces: the named change is archived; every task
of the named change is ticked; the named task is ticked; the named register entry's state line
says fixed or closed; a commit after the session's end whose subject contains the change name or
the bug id as a whole word. A file that exists and a commit matching a free word are recorded as
hints and close nothing. The fail direction that matters is closing real work as done.

**D9a — When readings disagree, open wins.** A trace can name several things, and one name can
give two readings: a commit subject carries a bug id on the same day the register still calls
that entry open (an addendum commit does exactly this). The thread closes only when at least one
closing observation was read and no named thing reads `still-open` or `unreadable`. A named
change with unticked tasks reads `still-open` unless the trace names one of its tasks, in which
case that task's tick is the reading. This leaves a commit as the closing observation only where
nothing more specific can be read (a bug id the register has no entry for, a change without a
task list), which is the direction D9 asks for.

**D9b — What the first review of the trace check narrowed (2026-12-07).** Each is the same
fail direction, closing real work as done: a commit that names a CHANGE is only a hint (the
commit that creates a change names it too), so a commit closes only through a bug id the
register has no entry for; "every task ticked" counts every checkbox line, because an
unnumbered open checkbox was invisible; a number is a task number only after the word `task`;
a change name without a hyphen counts only in backticks (`relay`, `docs`); a record without a
usable `first_seen` gets no commit reading, since every commit in history is "after" zero. The
check reads only records the finder stored: a thread a source collects carries no trace text
today, and two writers closing and reopening the same record would flap.

**D9c — The reference time is the session's end, not the night it was read (2026-12-07).** A
session is read hours or weeks after it ended, and the work it left open is often finished in
between. Measured against `first_seen` — the night the finder ran — that finishing commit or
archive is "before" and closes nothing, and the candidate list fills with work that is done.
The finder therefore stores the end of the session on the candidate, and the trace check
measures from it. An archive closes only when dated a later DAY than that reference: an archive
of the same day may be one the session already knew of when it left the work open. A real scan
into a sandbox copy of the ledger with ten planted candidates read as designed: archived change
closed, ticked task closed, closed register entry closed, open register entry and its
lower-case spelling still open, a task list ending in a dot still open, `utf-8` no trace.
Seen there and left for the owner's week: the "a commit mentions a word of the trace" hint
fires on ordinary words (2 of 10), so `hint` says little; it closes nothing.

**D10 — The bug register is read through a declared shape.** Default: a Markdown file with one
`### <ID> —` heading per entry and a `- **state:**` line below it, at the path in
`threads.bug_register` (per project), falling back to `openspec/bugs/README.md`. A file that
does not match is `unreadable`, and an unreadable trace leaves the candidate open.

**D11 — One call at a time, at night.** A measurement fan-out saturated this machine once. The
run is sequential, starts at `threads.find.hour`, and stops at `threads.find.max_calls`.

**D12 — Recall is measured before the candidates are trusted.** A labelled set of ten sessions
(three projects, at least two dictation-heavy) is listed for open work by an independent Sonnet
pass over the full digest and reviewed by hand; the finder's result on the same ten is compared
and the numbers go into this change. No threshold is set in advance; the owner reads the result.

**D13 — What the finder adds to make the night run bounded and checkable.** Decided while
writing the implementation brief, each for a stated reason:

- A session is read only when its last record is younger than `threads.find.window_days`
  (default 30). Without a window the first night would queue every transcript on the machine.
- A whole digest is cut at `threads.find.digest_chars` (default 48 000): the header, the first
  fifth and the last four fifths of the budget, with a line saying how many items were left
  out. The per-item caps alone do not bound a session with hundreds of turns. The quote rule
  checks against the text as cut, because that is what the model saw.
- Calls are ordered round-robin across projects, so one project's backlog cannot use the whole
  night's `max_calls`.
- A quote needs at least four words. A one-word quote is a substring of nearly any digest and
  would make the gate pass an invented item.
- In a batch call that succeeded, a session the answer never names (no candidate line, no
  "none" line) stays unread with reason `not-answered`; its batch neighbours are read.
- The finder has its own run lock and takes the scan lock only for each ledger write, so an
  hours-long night run does not make the hourly scan skip.
- The prompt and the digests go to the reader on standard input, never in the argument list
  (visible to every process); the reader runs in an empty directory under the local state
  directory, with session persistence off, so a headless run leaves no transcript that holds a
  digest and loads no project's instructions.

**D14 — What three review rounds and one own read changed (2026-12-06/07).** GLM-5.3 wrote the
finder from a brief; Sonnet reviewed each round (12, 13 and 16 findings, one critical in the
first), and the owner asked for a strong-model read before anything was committed. What that
changed in the design, each because of a measured or read defect:

- The deny decision consults every name a tree goes by, not the one registry label the walk
  kept: all registry names of the path, the directory name, and for a worktree the main
  checkout's names. The first draft sent a denied project to GLM when it was also registered
  under a plain name. Known blindness: a separate clone under plain names.
- Out-of-credit is recognised only on the GLM reader, and only when the call failed or gave no
  answer line. The provider's codes are four-digit numbers, a session id is a UUID with
  four-digit groups, and a short correct answer read as "out of credit" — for Sonnet too.
- A reader whose program cannot be started is its own outcome. Counted as an ordinary failure
  it gave every session a miss a night, and after three nights moved the whole backlog to
  Sonnet, which failed the same way. The find timer's unit also carries the installing
  shell's `PATH`.
- A project whose session store cannot be read is named in the summary and in `status` and
  does not fail the run: a registry entry whose folder is gone reads that way every night, and
  a unit that is always red hides the night that matters.
- The cursor is saved after every call and read again under the run lock; the finder never
  writes the transcript-facts cache (the hourly scan owns it under its own lock).
- A stored title, quote and trace have control characters replaced by a space; a quote is
  stored whitespace-normalised and is refused above 600 characters.
- Commit detection: quoted spans and shell comments are blanked before the command-position
  test; only git options known to take an argument consume one; the subject is searched inside
  the commit's own command; a heredoc message gives its first line. Known blindness:
  `bash -c 'git commit …'`, and a heredoc opener inside a comment.
- A candidate cannot be postponed with `later` (it would reach the header after its date); it
  can only be dropped.

**D15 — The GLM reader runs at low effort, and a candidate line names its session by key (2026-12-07).**
Decided from the first real calls, not from the plan:

- The first real call with the default batch (four sessions) timed out after 15 minutes and read
  nothing. Measured on one 12 000-character prompt with the usage the CLI reports: 125 s and
  9 342 output tokens for a 1 900-character answer at the CLI's default effort — the wall time is
  reasoning, at about 75 tokens a second. `MAX_THINKING_TOKENS=0` does not switch it off (181 s).
  `--effort medium` took 107 s, `--effort low` 9 s.
- At `medium` and `low` every candidate came back without a `session` key and was dropped as
  `unknown-session`: the prompt's key list named title, quote, state and trace, and said only in
  prose that a line names its session. The key list now starts with `"session"`, and the none
  line is given as a JSON shape.
- With the corrected prompt, on this repository's four labelled sessions (50 labels, 13 marked
  sure): `low` found 24 (10 sure) in 64 s, `medium` 26 (9 sure) in 269 s, the CLI default 34
  (10 sure) in 1 156 s with the old prompt; Sonnet 36 (11 sure) in 53 s. One run each, so the
  differences between `low` and `medium` are inside the noise; the gap to the default is not.
- So `threads.find.glm_effort` defaults to `low`: the items marked sure are found as often, and
  the night ends. The price is stated: about a third fewer of the doubtful items, and more
  candidates lost to the quote rule (20 of 123 in the first real three-call run at `low`,
  against 2 of 134 in the measurement at the default). The setting takes any level the CLI
  knows; the word `default` passes no `--effort`; an unknown word falls back to `low` with a
  warning rather than reaching argv, where the CLI would refuse every call of the night.
- The Sonnet reader is never given the setting.
- The run summary prints, per reader, the calls, the wall time in all and the longest call
  against the timeout, and `last_run.wall_s` keeps them: a reader that slows down shows there
  before it shows as a night of timeouts.

## Risks / Trade-offs

- [GLM invents an item] → the quote rule; the item is dropped and counted.
- [GLM paraphrases a true item] → dropped; visible in the dropped count; a rising share is a
  reason to change the prompt, not the gate.
- [A session's words leave the machine to a second provider] → only where `glm_read.deny` does
  not match; the deny list is the existing, owner-maintained boundary.
- [The digest is written somewhere] → it is piped to the runner; where a temporary file is
  unavoidable it is under the local state directory, mode 600, removed after the call.
- [The same item in ten sessions] → ten candidates until the judge merges them; they are not
  pushed anywhere in this change.
- [The night run does not finish] → the cursor; the next night continues; `status` shows the
  unread count.

## Migration Plan

Additive. Without `set-threads setup --find` no model is called. Removing the timer stops it;
candidates already stored stay in the ledger and can be dropped in bulk.

## Open Questions

- Whether the three-night Sonnet fallback is worth its cost, or an unread session should simply
  wait for GLM credit. Decided after the first weeks of unread counts.
