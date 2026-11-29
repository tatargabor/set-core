## Why

B-271, measured 2026-11-28 by the family platform desk on one of its trees: a repository
with a GitHub origin the gate knows is private plus one non-GitHub remote whose verdict is
"unknown" aggregated to "unknown" (= public), so a push to the private origin was refused
on consumer-name findings. A gate that blocks legitimate pushes in trees somebody actually
works in trains the `--no-verify` habit the release-safety rule forbids — and takes the
public-repo protection down with it.

## What Changes

- `remote_visibility` gains a targeted form: with a URL it judges THAT remote alone,
  through the same per-URL cache. The all-remotes aggregate stays the answer for a bare
  run and for an unresolvable target — there, one public verdict still blocks (the
  audit-safe direction).
- New `--push-url` / `--push-remote` flags. The installed pre-push hook passes its `$2`
  (the URL git itself reports) and `$1`; the PreToolUse gate parses the remote out of the
  `git push` command text (option-aware, `-r/--repo` included, URL accepted directly,
  bare `git push` resolved through the branch's upstream) and falls back to the aggregate
  ANNOUNCED when the target cannot be resolved.
- The report says what was judged: `remote is private (push target)` / `(all remotes)`,
  and `visibility_scope` in the JSON; a fallback prints its note.
- No change to commit modes: a commit is history whoever can see the remote.

## Capabilities

### New Capabilities
- (none)

### Modified Capabilities
- `env-leak-gate`: the publication policy's visibility half now names WHICH remote is
  judged in push mode (delta spec: one added requirement with scenarios).
