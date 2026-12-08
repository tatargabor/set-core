## Decisions

**D1 — Defer, never choose.** The deferral is free text, not one of the options. A question the
decider could not answer is still the owner's; the night only changes what the agent does while
it waits. The text names that nobody chose, so the agent does not read it as a decision.

**D2 — Time-boxed by a moment, not a flag.** `away_until` is an end time. A forgotten flag would
keep deferring the owner's questions on a working day; a time ends by itself. An unparseable value
means not away (fail toward today's behaviour).

**D3 — Same exclusions as the writer.** Permission prompts (their answer is an approval) and calls
the project's never file keeps are not deferred: the project asked for a person there. An outward
question IS deferred, because the deferral forbids the outward step instead of taking it.

**D4 — The owner still answers first.** The deferral comes `away_after_s` after the forward, and the
post says when. A human answer in the meantime wins, through the same exclusive-create file write
the automatic answer uses. The deferral is capped one minute below the relay hook's own timeout.

**D5 — A done continuation stays closed.** Forcing a wake on a turn the decider judged complete
would loop an idle agent every few minutes for nothing; that path is unchanged.
