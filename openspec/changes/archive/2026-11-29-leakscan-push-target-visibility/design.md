# Design — leakscan-push-target-visibility (B-271)

## Context

Measured 2026-11-28 by a peer project's desk: `remote_visibility()` judged the
aggregate over EVERY remote of a checkout. A tree with a private GitHub origin plus
one non-GitHub remote (verdict "unknown") aggregated to "unknown" — treated as
public — so `git push origin main` was refused on consumer-name findings although
the push would publish only to the private origin. A gate that blocks legitimate
pushes in trees people actually work in trains the `--no-verify` habit the
release-safety rule forbids, and takes the public-repo protection down with it.

## Goals / Non-Goals

**Goals:** in push (range) mode, judge the visibility of the remote the push
targets; keep the audit-safe aggregate everywhere else.

**Non-Goals:** no change to commit modes (`--staged`, `--message`) — a commit is
history whoever can see the remote; no change to what the private deny-list and
public-only classes match, only to WHICH remote's visibility decides.

## Decisions

1. **Targeted judgment through the same cache.** `remote_visibility(cwd, url=...)`
   judges one URL alone, reusing the per-URL cache and its freshness logic. No new
   verdict source, no second cache — the aggregate is simply what the function
   returns when no URL is given.
2. **Fail direction preserved.** A target that cannot be resolved falls back to the
   all-remotes aggregate AND announces the miss on stderr / in `gate_notes` — never
   a silent change of subject. A bare run keeps the aggregate; one public verdict
   among all remotes still blocks. The loosening is exactly one remote wide: the one
   git itself reports for this push.
3. **Two carriers, one source of truth.** The installed pre-push hook template
   passes its `$1`/`$2` (remote name and URL as git reports them) as
   `--push-remote` / `--push-url` on every ranged call. The PreToolUse agent gate
   parses the remote out of the `git push` command text — options skipped,
   `-r`/`--repo` honoured, a URL token used directly, a bare push resolved through
   the branch's upstream — and resolves the name in the TARGET repository (a `cd`
   earlier in the command relocates the push; the parse honours it).
4. **The report names what was judged.** `(push target)` / `(all remotes)` in the
   summary line, `visibility_scope` in the JSON — a reader can tell a targeted pass
   from an aggregate pass without re-deriving it.

## Risks / Trade-offs

- A hostile or mistyped remote name that resolves to a private URL loosens the
  judgment for that one push; accepted, because git publishes to exactly that URL
  regardless — the aggregate was never the readership of the push.
- Tests pre-seed the visibility cache with fresh timestamps so `gh` never runs and
  verdicts stay deterministic.

## Migration Plan

`set-leakscan --install-hooks` rewrites the marker-guarded hooks, so existing
installations pick up the passing `$1`/`$2` on their next hook refresh. No data
migration.

## Open Questions

None — the change shipped as commit 1b339ff3 and was verified against its three
acceptance criteria on 2026-11-29 (see tasks.md).
