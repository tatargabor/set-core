---
# Loads only when instruction files are read or edited: it costs nothing at session start.
paths:
  - ".claude/**"
  - "CLAUDE.md"
  - "**/CLAUDE.md"
---

# Rule hygiene — keep the session start small

Every session of this project reads its instruction files before it does anything, and every
later request reads them again. Measured on 2026-11-28 across the fleet: the median start was
~50 k characters of instructions. The heaviest trees started at 70–100 k tokens, and the
cache reads of those tokens were most of the week's spend.

When you add or change an instruction file:

- **A rule that applies to some files gets `paths:` frontmatter.** It then costs ~20 tokens at
  start and loads on the first Read of a matching file. Measured: a 38 k-char rule cost +11 k
  tokens without it and +21 with it.
- **Never `globs:`.** Claude Code ignores that key, so the rule loads in full into every session
  while it looks scoped (B-261: +15 k tokens per session in web projects).
- **A procedure is a skill, not a rule.** Only a skill's one-line description loads at start;
  the steps load when the skill is used.
- **CLAUDE.md holds what every session needs.** History, superseded decisions and worked
  examples go to a doc that the file points at.
- **Check before you commit:** `set-doctor` prints a `start-load` line for each project, with the
  always-loaded size against a budget (`doctor_start_load_budget_chars`, default 80 000 chars).
  A warning there names the largest files and any rule scoped with `globs:`.
