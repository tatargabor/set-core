## Context

`providers.resolver.resolve()` turns a provider and a model into a launch. Nothing decides WHICH provider and model a piece of
work gets, except prose. `local_config` already has machine and project levels; the fleet already records who started whom
(mandates, cards, Connections).

Measured 2026-12-25 on the owner's machine: `~/.gemini/config/hooks.json` wires the fleet session hook and `set-hook-disk-scan`
only. The checkout, leak-scan, heavy-run and irreversible-command guards never run in an `agy` window, and fleet `agy`
windows start with `--dangerously-skip-permissions`.

## Goals / Non-Goals

**Goals:** one place to read and change routing; the same baseline for every developer with their own differences on top; an
answer that always says where it came from; coordinators on Neon behind the same guards as on Claude.

**Non-Goals:** routing by measured price or remaining quota; moving a running or resumed session to another provider (a Claude
session cannot be resumed in `agy`); editing routes in the dashboard; subagents inside a session as graph nodes.

## Decisions

**1. A YAML file of its own, not keys in `config.json`.** `config.json` is a flat key store that prints names only, because it
holds private values. Routes are meant to be read, reviewed and committed.

| layer (strongest first) | where | who sees it |
|---|---|---|
| this start | `--kind`, `--provider`, `--model` | one agent |
| project on this machine | `projects.<name>` in `~/.config/set-core/routing.yaml` | this developer |
| project | `.claude/routing.yaml`, committed | all its developers |
| machine | `~/.config/set-core/routing.yaml` | this developer |
| baseline | shipped with set-core | everybody |

The project stands above the machine because it is the more specific statement; a developer who disagrees for one project has
the layer above it. A kind's `use` list is replaced whole: merging two ordered lists gives an order nobody wrote.

**2. A candidate is one string, `provider/model@effort`.** `agy` carries effort in the model name, so
`agy/gemini-4-neon@high` becomes `gemini-4-neon-high`; for Claude it becomes `--effort`. A name the catalogue lacks is an error.

**3. Availability is checked, quota is not.** Available means: provider declared, credential present where required, its
program on PATH, and for `agy` its login file. Quota is known only from a failed call, which the callers already handle; they
move to the next candidate then.

**4. Limits are patterns over `provider/model`, kept apart from preferences.** `verdict` and `review` carry
`only: ["anthropic/*"]`. A layer may tighten freely. Only the machine file may loosen, with a `reason`; without one the file is
refused. A project file that loosens is refused too: a commit by one developer must not widen where another's data goes.

**5. The rule text is static, the answers are injected.** A generated table in a committed file would differ between two
developers' machines and change back and forth in git. So the committed rule names the kinds and says to ask `set-route`, and
the session-start hook adds this machine's resolved table (at most 25 lines).

**6. Existing keys keep working for one step.** `bulk_model.*` and a `projects.<name>` choice in `providers.json` are read as
if written in the machine file, below what that file says; `set-route check` lists them with the command that moves them.
Alternative: migrate silently. Rejected: the file holds decisions the owner made by hand.

**7. One adapter for the `agy` guards, no second list.** `set-hook-agy-guards` turns `agy`'s `toolCall` into the Claude payload
and runs the existing guards. The irreversible-command list lives in the AI+ devkit plugin; the adapter runs that file when it is
installed instead of copying it. Its "ask" becomes a refusal in `agy`, because nobody watches a fleet window for a prompt.
A guard that crashes or is missing does not block work, and is reported once per session.

**8. The baseline is today's table plus the owner's new decision:** `coordinate` → `agy/gemini-4-neon@high`, then
`anthropic/sonnet@medium`. "Finish what is half done before starting anything new" is an order for now, so it is written in
the owner's machine file as a coordinator duty, not shipped.

## Risks / Trade-offs

- [Neon coordinates worse than Sonnet, unmeasured] → kinds with a verdict stay on Anthropic; one command returns the default;
  the graph shows which coordinator ran on what, so the comparison can be made afterwards.
- [A guard bug refuses normal work in every `agy` window] → crash means allow; the adapter is tried in a throwaway `agy` session
  before it is wired machine-wide; removing one block in `hooks.json` turns it off.
- [Two truths during the transition] → decision 6, and `set-route check` in `set-doctor`.

## Migration Plan

1. The guards, wired and tried live. 2. The configuration and `set-route`, read by nobody. 3. The consumers, one commit each.
4. The rule text and session context. 5. The coordinator default on the owner's machine, then the note to the other developer.
Rollback: `set-route set coordinate anthropic/sonnet@medium`.

## Open Questions

None that block. Whether Neon's coordination is good enough is a measurement for after the switch.
