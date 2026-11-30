## Context

The auto-answer decider (`fleet-auto-answer`) forks the asking session and answers with a choice,
a tier, a one-line `reason`, and `references` — operator quotes and file excerpts — which
`check_references` verifies verbatim. The worker writes a pending record per relayed call; the relay
detail API (`/api/fleet/question-relay/{id}/detail`) reads it for the relay board.

What is lost on the way, measured by reading the code on 2026-11-30:

- `Answer.note` (the model's reason) is parsed in `parse_decision` and never written to the pending
  record — only to nothing; the decision log does not carry it either.
- The pending record keeps every reference with `checked`/`reason`, but `_detail` filters to the
  checked ones and drops `checked`, `reason` and `decision`.
- `DetailQuestion.references` reaches the board's TypeScript and is rendered nowhere.

## Goals / Non-Goals

**Goals:** keep the reason; show every reference with its verdict; a source class a reader can
trust at a glance; one click to the quote in context; one more click to the file itself.

**Non-Goals:** changing what the decider reads or decides; adding transcript timestamps for operator
quotes; showing citations on the chat or Discord channel.

## Decisions

**D1 — Keep the note and all references in the pending record; add `note` to the decision log too.**
The log is where accuracy is judged later (D14 of fleet-auto-answer); a proposal's reason is part of
that evidence. The quote is already stored today, so storing the reason adds no new class of data.

**D2 — Source class from the path's shape, in a fixed order, in `auto_answer.py` (pure).**
Order matters because paths overlap: `operator` kind → *your words*; `auto-answer-taught.md` →
*taught rule*; `.set/handoff/` → *previous session*; `/memory/` under `~/.claude/projects/` →
*memory*; `openspec/bugs/` → *bug register*; `openspec/` → *change or spec*; a reference marked
`decision`, or a file named `CLAUDE.md` → *decision*; `.claude/rules/` → *project rules*; else
*file*. Content is never inspected — a classifier that reads the file could be steered by it.
Alternative rejected: let the model name the class. The class would then be a claim, not a fact,
which is exactly what the tier derivation already refuses to do.

**D3 — Locate the quote at display time, never store the context.** `_detail` resolves the path
against the call's `cwd` (same `_resolve` as the check), reads the file under the same size cap
(`MAX_FILE_BYTES`), and finds the quote with the same normalisation as the check so a quote that
checked out is found. The match is done line-wise: normalise each line, find the first line window
whose joined normalised text contains the normalised quote, return its start line and the window ±3
lines of the raw text. Not found → `line: null` + a note. The context is a local screen's reading
of a local file, like the file view itself; it is never logged (logs carry counts and outcomes).

**D4 — The opener is passed down, not a new global channel.** `Fleet.tsx` already owns
`openFileFor(root, {path, line})`; it is passed as an optional prop `FleetRelay → FleetRelayBoard →
FleetCitation`. The detail API returns `root` (the call's cwd) and `in_tree` per citation, so the
popup offers the link only where the file view can actually open the path. Outside the tree
(`~/.claude/CLAUDE.md`, the memory) the popup still shows the quote in context.

**D5 — The popup is a fixed overlay with its own Esc handler that stops propagation.** The relay
board already closes on Esc; the popup registers a capture-phase keydown listener and stops the
event, so Esc closes the popup first (ui-quality: an overlay never pushes, closable by the reader).

## Risks / Trade-offs

- [The file changed after the decision] → the citation says the file no longer holds the quote; the
  verdict shown is the decision-time one, labelled as such.
- [Wide quotes make the Decider column tall] → chips are one line each with the file's base name; the
  quote is only in the popup.
- [Older pending records lack `note` and keep only what they had] → the board shows no Why line and
  the chips it can; nothing errors.
