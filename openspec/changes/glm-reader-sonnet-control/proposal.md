## Why

The Anthropic budget runs out while the GLM subscription sits unused. Measured over 24 h on
2026-12-05/06 across every session on the owner's machine: about 918M input-token equivalents
on Opus, 201M on Sonnet, 0.1M on GLM. 75–78 % of the Opus cost is **cache reads**, at an average
of 215–245k tokens of context per call. So the spend is driven by what the sessions have READ
into their context — files, logs, test output, diffs, bus history — not by the code they write.
GLM may not write code or return a verdict (owner, 2026-11-29: 5 of 14 GLM-written commits were
defective), but reading and condensing is exactly the work it was kept for. The owner approved
the plan on 2026-12-06: GLM reads, Sonnet steers, Opus writes only the hard code.

## What Changes

- **New `set-glm-read`**: a question about the current project tree is answered by a headless
  GLM session with read-only tools, and only a bounded digest with `file:line` references comes
  back. The calling Anthropic session never holds the raw material. It never edits, never
  returns a verdict, refuses in a project whose owner forbids GLM, and exits with a distinct
  code when GLM is out of credit so the caller falls back to Sonnet.
- **New `set-glm-night`**: a configured list of bulk jobs (project + prompt) runs one after
  another through `set-glm-read` at night on the work host; each digest is written to a dated
  file in the project, and the run stops on an out-of-credit answer. An Anthropic session judges
  the output in the morning.
- **The model-routing rule** (deployed to every project) gains the reading row: before reading
  many files, logs, test output or a large diff, ask `set-glm-read`. It also names the steering
  split — Sonnet for coordinating sessions and desks, Opus as a subagent for hard code, a
  Sonnet review per commit.
- **Machine-local, not in the repository**: the set-* projects' fleet sessions resolve to
  Anthropic Sonnet through a per-project override in `providers.json`; the night timer is a
  systemd user unit on the work host.

## Capabilities

### New Capabilities
- `glm-read`: a read-only GLM question about a project tree that returns a bounded, cited digest,
  with refusal for GLM-forbidden projects and a fall-back exit code.
- `glm-night-queue`: a sequential nightly run of configured GLM read jobs into dated digest files,
  stopping on exhausted credit.

### Modified Capabilities
<!-- none: provider resolution already supports a per-project override; no requirement changes -->

## Impact

- New: `bin/set-glm-read`, `bin/set-glm-night`, `lib/set_orch/glm_read.py`, unit tests.
- Changed: `templates/core/rules/model-routing.md` and its `.claude/rules/` copy (deployed by
  `set-project init`); `capability-guide` row.
- Machine-local only: `~/.config/set-core/providers.json` project overrides (mode 600 kept),
  `set-config` keys `glm_read.*` and `glm_night.*`, a systemd user timer on the work host.
- No consumer project changes; AI+ customer-data trees stay out until their family agrees.
