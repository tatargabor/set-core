## Why

The finder (`thread-ledger-find`) was built to find work that was asked for and never finished.
Measured on 2026-12-07 on the real ledger, it finds something narrower: of the 95 stored
candidates, **86 quote the agent's closing text, 7 quote the person, and none quotes a
dictation**. So the ledger holds what an agent said it left open. An instruction the person gave
and the agent never mentioned again is the case the owner asked for, and it is the case the
candidates miss.

The owner's request, the same evening, by dictation: „mik azok a utasítások, diktálások,
parancsok, amiket végül nem vittünk végig megakadtak valahol … az adott sessionökön belül
konkrét gondolatokra gondolok", and for each of them „hogyan csatlakozik ott egy diktált parancs,
mondjuk a milyen projekthez köt, azon belül milyen funkcióhoz". He asked for it as part of the
system, not as a study: „rendszerbe foglaláva akarom nem egseri kutatással".

Two more facts from the same evening make this the moment to do it. The finder had never run
over any project but this one (the night timer was switched off the morning it was installed),
and the research behind it lists as not measured exactly the two things this needs: recall, and
sessions that are mostly Hungarian dictation.

This change builds on `thread-ledger-find` and comes before `thread-ledger-judge-act`: the judge
then reads candidates that already say who asked and what they are about.

## What Changes

- **Who said it, by script.** Every stored candidate records where its quote stands in the
  digest: a typed prompt of the person, a dictation, the agent's closing text, or the header.
  The finder computes it from the digest; the model's answer is not asked for it.
- **The person's instructions are listed one by one.** The finder's prompt asks for every
  separate piece of work in the person's own lines, with its state. An instruction the digest
  shows finished is answered with a quote that shows it, and is counted, not stored. The run
  summary then has a denominator: instructions listed, finished, open, dropped.
- **A long session keeps the person's words.** When a digest must be shortened, the agent's
  closing text goes first; a person's line that had to be cut says so in the digest and is
  counted in the run summary.
- **What a thread is about.** By script, with no model call: the project the instruction names
  (the session's own project when it names none), and up to three places in that project's own
  knowledge index (an OpenSpec capability, a change, a document section) found by searching the
  instruction's words there. A link is a lead and is shown as one.
- **Two views.** `set-threads list --asks` prints the person's open instructions, newest first,
  by project and by what they are about. `set-threads list --about <project>` prints what was
  asked about one project, from whichever project's session it was said in.
- **Recall and link quality are measured by a command, on a labelled sample kept on this
  machine.** `set-threads eval` compares the finder's output for a set of sessions with a list
  of instructions written by hand, and the links with the place named by hand. The link figures
  are reported apart for dictated and typed instructions, because a Hungarian dictation is
  searched against mostly English text. Whether the knowledge index needs a semantic lane is
  decided on that figure, in a change of its own; this change adds no dependency.

Not in this change: deciding which candidate is real, merging the same instruction across
sessions, and anything that starts work (`thread-ledger-judge-act`); recordings that never
entered a session (`thread-ledger-meetings`).

## Capabilities

### New Capabilities
- `thread-asks`: the person's instructions as the unit the finder lists — who said a quote, the
  per-instruction answer with a finished/open state, what a shortened digest keeps, the two
  listing views, and the labelled-sample measurement of recall.
- `thread-links`: what a thread is about — the project an instruction names, the places in that
  project's knowledge index, how an unsearchable project is reported, and the measurement of
  link quality that the technology decision rests on.

### Modified Capabilities

None. `thread-finder` (from `thread-ledger-find`) is not in `openspec/specs/` yet, so its text
cannot be changed by a delta; what this change adds to the finder is stated as requirements of
`thread-asks`.

## Impact

- `lib/set_orch/threads/digest.py`: the shortening order, the cut marker, line positions for
  the who-said-it lookup.
- `lib/set_orch/threads/finder.py`, `finder_prompt.txt`: the per-instruction answer line, its
  admissibility checks, the `said_by` / `said_at` fields, the run summary's instruction counts.
- `lib/set_orch/threads/links.py` (new): the project and knowledge-index lookup, through
  `set-kb`'s own search in the target project's index.
- `lib/set_orch/threads/cli.py`, `view.py`, `lib/set_orch/api/fleet_threads.py`: `list --asks`,
  `list --about`, `eval`, and the same fields in the fleet threads panel's data.
- `web/`: the candidates block of the threads panel marks the person's instructions and shows
  what each is about.
- Local state only: the labelled sample and every new field live under
  `~/.local/state/set-core/threads/`. Nothing derived from a session is written into any
  repository.
- Cost: no new model call. The answer grows by one short line per finished instruction; whether
  the GLM reader at low effort still returns admissible lines with the longer prompt is a
  measured task before the night run uses it.
