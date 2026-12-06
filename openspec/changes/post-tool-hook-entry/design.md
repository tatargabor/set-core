## Context

On PostToolUse every tool call ran `set-hook-rule-refresh` and `set-hook-read-run`, one process each.
Both are small programs that load their module by file path to avoid importing the `set_orch`
package. The owner's decision (2026-12-06): merge them behind one entry.

## Decisions

1. **One program, handlers called in-process.** `bin/set-hook-post-tool` reads stdin once, decides
   which hooks are on, loads `lib/set_orch/post_tool.py` by file path and calls its `main`. `run()`
   calls `rule_refresh.handle(event)` then `read_run.handle(event)`: no logic is copied and neither
   module changed.
2. **Isolation.** Each handler call sits in its own `try/except BaseException`; a failure is logged and
   skipped, and the other handler still runs and speaks. The output is the two `additionalContext`
   texts joined by a blank line, rule-refresh first; nothing to say prints nothing. Claude Code moves
   a hook string over 10 000 characters to a file and rule-refresh's text may already be 9 500, so a
   joined text over `MAX_CHARS` (9 500) keeps the rule text whole and drops the read-run text for that
   call; read-run has already counted that reminder, so it is not re-sent.
3. **Switches before imports.** The program checks both switches with a minimal json read, the
   pattern `set-hook-read-run` already used, mirroring each module's own rule exactly:
   - rule-refresh: env `SETCORE_RULE_REFRESH`, else the first value found in the project file then
     the machine file; off only when the value is `off`; an unreadable file is "unset".
   - read-run: env `SETCORE_READ_RUN`, else the first value found; off for `off/0/false/no`; a config
     file that exists but cannot be read or parsed is OFF (fail closed).
   A module is loaded only when its hook is on; both off exits without loading `post_tool` or either
   module and creates no state. The modules re-check their own switch, which stays authoritative.
4. **Lazy logger.** `post_tool.logger` imports `logging` on the first anomaly only. Measured:
   `import logging` is ~11 ms of the call; the happy path never logs. A NullHandler keeps the stdlib
   from printing to stderr. With `SET_LOG_LEVEL=DEBUG` the one-line reason also goes to stderr, in the
   module and in the program, as the old programs printed it; otherwise silence.
5. **Wiring and migration.** The deployed command is the guarded form
   `command -v set-hook-post-tool >/dev/null 2>&1 || exit 0; exec set-hook-post-tool`. The deploy's
   jq merge, when the desired set carries the one command, removes the framework's own
   rule-refresh and read-run commands from PostToolUse (recognised by the existing `canon`, so bare,
   guarded and project-bin forms match) from EVERY PostToolUse entry, also one with a matcher (they
   are framework commands wherever they sit), drops an entry left empty, and adds the one to the first
   matcher-less entry; the deploy prints one info line when it removed an old command from an entry
   with a matcher. The added command is the guarded bare form, except that a tree whose own
   `bin/set-hook-post-tool` is executable and which wired the old two in project-bin form gets the
   project-bin form: an unguarded command for a program the tree does not have would exit 127 after
   every tool call and silently drop both hooks. It does nothing of this for the
   `--auto-clear` merge, whose desired set lacks the one command. The "already canonical" check
   treats a tree still holding either old command as not canonical, so migration happens on the
   next deploy; a second run changes nothing.

## Measurements (2026-12-06, this machine, 40 runs, same PostToolUse event on stdin, temp HOME / state / config, both hooks enabled)

Wall ms/call (user+sys CPU within 0.5 ms of it). Two passes each; the machine was not idle, so read
the differences, not the digits.

| | no config file | a `config.json` present (no relevant key) |
|---|---|---|
| (a) old two, one after the other | 38.1 / 36.4 / 43.0 / 40.2 | 56.8 / 58.0 |
| (b) new one | 19.9 / 21.3 / 22.6 / 20.8 | 35.9 / 37.7 |
| (c) new one, both off | 15.9 / 19.1 | 16.9 |
| `python3 -c pass` (floor) | 15.7 | 15.7 |

With a config file present, `rule_refresh._disabled` loads `local_config`, which imports `logging`,
on every call, in the old program and in the new one alike. The saving is therefore about 17-20 ms
per call in both cases, but the new call is ~37 ms there, not ~21: the earlier "38 to 20 ms" held only
for a machine with no config file, which is not this machine. The first version of (b), with a
module-level `import logging`, saved only ~4 ms; the lazy logger (decision 4) is what makes the
merge pay.

## Risks / Trade-offs

- A bug in `post_tool` now affects both hooks. Mitigation: each handler is isolated and the program
  fails open (prints nothing, exits 0).
- The switch rules exist twice (program and modules). Mitigation: tests cover each switch on the
  real program, and the modules re-check their own switch.
