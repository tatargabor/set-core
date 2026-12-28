## Context

The GLM calls went through the `claude` CLI, which has `--tools`. `agy` has no such flag; it has
permission rules, evaluated deny first.

## Decisions

- **Deny list, not a mode.** Measured 2026-12-22: `--sandbox` alone let the model create a file in the
  workspace; `--mode plan` made it decline, by its own reading of a rule. With `write_file(*)` and
  `command(*)` denied, both attempts came back "Permission denied".
- **A namespace around agy (bwrap).** The first version relied on the deny list alone. The review
  found, and a live run confirmed, that it read another project's file by absolute path and left the
  conversation under `~/.gemini`, and that the fleet's session hooks were in reach. Denying every path
  outside the folder was tried and does not scale (121 000 entries for a folder under `/tmp`). In the
  namespace those files do not exist, and the home folder disappears with the call.
- **No bwrap, no call.** The result is `missing`, which no caller counts as an answer or a miss. A
  machine without bwrap (macOS) sets `bulk_model.provider glm`.
- **The whole shell is denied**, not all but `git`: deny outranks allow, so a git exception cannot be
  layered on top. The cost is that the reader has no git.
- **Refuse a long prompt.** 200 078 bytes arrived as about 191 600, with exit 0. A cut diff would be
  recorded as read.
- **Names stay.** `set-glm-read`, `glm_read.deny`, `.set/glm-review/` and the finder's `glm` reader
  label are in other projects' rules and in stored cursors.
- **`glm_read.deny` applies to GLM/z.ai only.** Anthropic and Google (`agy`, `gemini`) are trusted
  for customer data (owner, 2026-12-28), so `agy` bulk reads are allowed even on projects listed in
  `glm_read.deny`, while GLM remains refused.

## Risks

- Neon's quality has not been compared with GLM's on these four jobs. `set-threads eval` can do it for
  the finder; `bulk_model.provider glm` is the way back.
- The quota error of agy has not been seen. Its pattern is an assumption and is consulted only when a
  call failed, so a wrong pattern turns "no quota" into "failed", never into an answer.
