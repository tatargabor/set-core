# Design: worker-lead-consultation

- **The lead's session is forked, not asked.** The plan was a message to the lead over the bus, with a
  bounded wait. That wakes an agent with a large context for each question, interrupts what it is doing,
  needs a protocol for its answer, and hides the picker while it is busy. A fork reads the same
  conversation in seconds and disturbs nobody.
- **It may repeat what the person said, not decide for itself.** An answer
  counts only with a checked quote of a line the person typed there. Files, rules and the lead's own
  inference are not carried over, and an outward step is never answered. A real choice
  that nobody made yet stays with the person. If leads should get to make such choices, that is a decision
  about authority for the owner, and not part of this change.
- **Same repository only.** A lead in another project would bring that project's rules and words into
  this one, possibly a public one.
- **One step up.** Not the lead's own starter: each step costs another call and is further from the work.
- **No desk on either side of "starter".** A desk's recorded starter is who woke it last, and the person
  does not steer a project through its desk.
- **Urgent and batch lanes** are left out. `auto_answer.away_until` already defers what can wait.
