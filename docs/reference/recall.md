# Recall: making the machine's own tools known to every session

Change `recall-delivery` (B-313). An agent should not hand the owner a step this machine already
automates, such as a test-account sign-in, a password, a code from a test mailbox or a test-machine
click-through. Knowledge kept in one project's memory never reached the others. This feature adds
four mechanisms, and a fifth measures them.

## 1. The capability map, which is always loaded

`<set-core config dir>/capabilities.yaml` (usually `~/.config/set-core/capabilities.yaml`) is
machine-local. It names private tools, so it is **never committed**. Start from
`templates/capabilities.example.yaml`.

```yaml
version: 1
capabilities:
  - need: a test-account sign-in, a password or a one-time code typed into a field
    use: the login tool (its MCP server)
    how: one line, for example which steps stay the owner's
    keywords: [password, jelszó, one-time code, test account]   # optional, for the guard
    projects: [only-these]                                       # optional, default all
```

`set-project roles` renders every applicable entry into each project's git-excluded
`.claude/rules/project-role.md` under *"This machine's own tools"*. Claude Code loads that file
at session start, so the knowledge needs no hook and no search. After editing the map, run
`set-project roles`. `set-project roles --check` validates it: a missing `need` or `use` is
reported with the entry index, and more than 30 entries draw a warning. One entry is one tool,
and the procedure belongs in the tool's own docs.

## 2. Correction capture (`UserPromptSubmit`)

`set-hook-recall-correction` recognises an owner prompt that corrects the agent toward existing
automation, for example *„miért kellek én egy teszt fiókhoz?”*, *„ne viccelj, le tudod
futtatni”* or *"we already have a tool for that"*. The same turn tells the agent to check the
map and `set-kb search`, and queues a **candidate**. It never blocks.

- Extra patterns go in `<config dir>/recall-patterns.txt`, one regex per line, matched on folded
  text (lower case, no diacritics).
- Switch: `set-config set recall.correction_hook false`.

## 3. The handback guard (`Stop`)

`set-hook-handback` reads the end of the agent's final text, the last 700 characters. If a
request to the owner ("NEED INPUT", "kérlek írd be", "please enter") sits within 160 characters
of an entry's keyword, it blocks the stop once. The block quotes the entry, and the agent uses
the tool or says in one line why it cannot.

- It stays silent when the text already names the tool, because then the agent knows it and the
  step is probably the owner's own.
- It fires at most once per entry per session, and never on a stop-hook continuation.
- Switch: `set-config set recall.handback_guard false`.

## 4. Candidates (`set-recall`)

```bash
set-recall candidates            # waiting groups, most recurrent first
set-recall candidates --all      # also decided and one-session relay-answer groups
set-recall collect               # add relayed questions the owner answered by hand
set-recall accept <id> --capability --need "…" --use "…" [--how "…"] [--keywords a,b]
set-recall accept <id> --taught [--question …] [--answer …] [--why …]
set-recall dismiss <id>
```

The queue is `<data dir>/set-core/recall/candidates.jsonl`: machine-local, append-only, and
mode 0600. Decisions are appended lines, so nothing is ever deleted. Groups form per project by
token similarity and are ranked by count, because recurrence is what predicts a useful rule.
The count is the number of distinct sessions: a question relayed twice in one session is one
occurrence. A relay answer seen in only one session is a one-off decision, not a lesson, so the
list and the doctor leave it out and say how many they left out. A correction shows from its
first occurrence, because the owner correcting an agent is the signal itself.

- `--capability` appends to the map and regenerates the role rules.
- `--taught` writes the project's `.claude/rules/auto-answer-taught.md` through the relay's teach
  path (main checkout, pathspec commit, never pushed).
- `set-doctor` shows a `recall` line while groups are waiting.

## 5. The memory source in `set-kb`

The project's Claude Code native memory directory is indexed as source `@memory`, in channel
`memory`, so `set-kb search` finds what a past session saved. To turn it off, put
`"memory": false` in the project's `kb.json`. `set-kb get @memory/<file>` reads a memory file.

## Measuring it: `set-recall audit`

```bash
set-recall audit --days 21                  # counts only
set-recall audit --days 21 --replay-guard   # + how often the guard would fire
set-recall audit --days 21 --show           # + excerpts, on the terminal only
```

It counts over interactive sessions: owner corrections, handback turns, knowledge-base searches
and memory reads. It excludes compaction summaries, artifact text, harness notices and agent
briefs. The baseline (2026-12-05, 21 days) and the guard's measured precision are recorded in
B-313.
