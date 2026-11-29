## Context

B-272. The verdict-on-anthropic change already made the resolver remove foreign credentials, alias
keys and other providers' declared launch parameters. `CLAUDE_CODE_SUBAGENT_MODEL` belongs to none
of those classes: nobody's provider config declares it; it arrives from user settings and outranks
the alias map inside the child, so a GLM child sends Anthropic model ids to the GLM endpoint.

## Goals / Non-Goals

**Goals:** the resolver removes the key on non-`anthropic` launches; anthropic and
provider-declared cases untouched; B-272's live check goes green. **Non-Goals:** deciding what the
machine-wide setting should be for Anthropic sessions (that is the setter's intent, kept);
`CLAUDE_CODE_MAIN_MODEL` and any sibling steering keys (not measured; the register entry names the
one key — a sibling goes in when someone measures it).

## Decisions

- **D1 — Neutralize, in both layers the runtime reads (measured, not chosen).** Three live
  measurements on a GLM run with one subagent call: unsetting the key from the child's environment
  does not help (the user settings file's `env` block is applied after the process environment and
  refills it — `modelUsage` still showed `claude-sonnet-5-5`); setting the key as a process
  environment value does not win either (the same block overwrites it); a `--settings` JSON whose
  `env` names the provider's own model DOES win (`modelUsage` became `glm-5.3-flash, glm-5.3`). So
  the plan both unsets the key (the ambient-shell case, the B-115/B-116 class) and appends the
  `--settings` override (the settings-file case). The override value is the provider's declared
  `default_model` — the model the machine already chose for that provider, not a new routing
  decision.
- **D2 — The rule keys on the resolved provider, never on the key's source.** The resolver cannot
  tell user settings from a calling shell, and consulting the source would reintroduce the
  ambient-environment leak the existing unset rules close. Non-`anthropic` + not provider-declared
  → neutralized. Anthropic owns the ids the key names, so it passes through, with no flag added.
- **D3 — One key, listed literally, beside `FOREIGN_KEYS`.** A family regex over
  `CLAUDE_CODE_*_MODEL` would be a substring test wearing a rule's appearance — the exact shape
  the `SECRET_ENV_KEYS` comment forbids. The class grows by naming a measured member.
- **D4 — A caller's own `--settings` wins.** The flag rides the plan's `args`, and
  `launch_args()` already drops a declared flag the caller passed — so a caller that brings its
  own settings JSON keeps it whole, and the plan's override does not splice itself into it.

## Risks / Trade-offs

- [An owner wants GLM subagents pinned to a specific GLM model] → the GLM provider config declares
  the key in its own `env` (D2's exception), which is the deliberate-declaration path the existing
  rules already honour.
- [A teammate's subagent behaviour changes after this] → only on non-Anthropic launches, back to
  the alias-mapped default; the change is the repair of B-272's regression, dated 2026-11-28.

## Migration Plan

One resolver change, no config migration. Verify live with the B-272 run (`set-glm -p`, one
subagent call, no Anthropic id in `modelUsage`).

## Open Questions

(none)
