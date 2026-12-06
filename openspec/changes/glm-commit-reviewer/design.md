## Context

`glm_read.read()` runs one GLM question inside a repository and returns a digest; `set-glm-night` runs a fixed
job list. Neither tracks commits. Measured 2026-11-29: GLM-written code was defective 5 of 14 times, all fail-open,
and it once returned PASS on an unarchivable change. So GLM here is a finder, not a judge.

## Goals / Non-Goals

**Goals:** every new main commit read once, in order; findings that can be checked; a safe resume.
**Non-Goals:** verdicts, code changes, board item creation, branches other than main.

## Decisions

- **State in the reviewed project's `.set/glm-review/`** (`cursor`, `findings.jsonl`, `reads.jsonl`, `triaged.jsonl`). Append-only files, cursor written last, so a crash re-reads a commit rather than skipping it. Alternative, state in set-core: rejected, the data derives from the project's code and must not persist in this repo.
- **One GLM call per commit, diff supplied in the prompt** (truncated per commit at a configured size, the truncation recorded in the marker). Alternative, per-file calls: more calls, no better evidence.
- **Evidence check in code**: the quote must occur as a substring of an added or context line of that commit's diff. Closes "GLM invents a line"; a finding without evidence is dropped, never kept as a hint.
- **No approval vocabulary**: the record schema has no pass/ok field; markers say `read`.
- **Triage through `set-verdict`** with the findings file as input; marks `triaged` only on an answer.
- **Scheduling**: the command is idempotent; the existing night timer or any poll calls it.

## Risks / Trade-offs

- A read marker may be mistaken for approval downstream → the name is `read`, the schema carries no verdict, the spec forbids the words.
- Large diffs get truncated → the marker says so, so a reader knows the commit was only partly read.
- Customer data in a diff → repo code only; the GLM permission check of the project applies and wins.
- Findings volume → triage and a per-run commit cap (`glm_review.max_commits`).

## Open Questions

- Board item fields the consumers expect (asked on the bus); triage output starts as a plain list.
