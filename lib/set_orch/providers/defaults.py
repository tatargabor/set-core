"""The shipped-default Anthropic model data: the catalogue and its CLI ids.

ONE body of data, read by every consumer — the model-name validator, the
resolver's launch-plan translation, the migration's generated Anthropic
declaration, and `resolve_model_id` for the framework's own launches. The
spec (`agent-provider-config`, "The mapping has one source") forbids a second
private copy, because two copies drift without either looking wrong.

This module is a LEAF: it imports nothing from set_orch, so both
`set_orch.config` and `set_orch.subprocess_utils` can read it without an
import cycle.

These values are configuration DEFAULTS, not constants. A provider declaration
in `providers.json` may carry its own `model_ids` block, which replaces the
default WHOLE for that provider (no merge — a partial table silently missing
one pin delivers that name untranslated, a wrong value rather than an error).
The default applies only to a provider the configuration DECLARES; it never
conjures one the file does not name.
"""

from __future__ import annotations

from typing import Dict

#: The short model names set-core accepts for the Anthropic provider. Moved
#: verbatim from `set_orch.config` (which re-exports it — the public import
#: path is unchanged), comments included; the ordering note below still holds.
#:
#: measured 2026-08-29, `glm-5.3` and `glm-5.3-flash` fail the model-name
#: regex, so an alternative provider's names did not hit a missing entry, they
#: hit a wall.
#:
#: Order is preserved deliberately: the derived pattern is asserted
#: byte-for-byte against the literal it once replaced, and reordering would
#: break that check for a reason that has nothing to do with behaviour.
ANTHROPIC_MODEL_NAMES: tuple[str, ...] = (
    "haiku", "sonnet", "opus", "sonnet-1m", "opus-1m",
    "opus-4-6", "opus-4-7", "opus-4-8", "opus-5",
    "opus-4-6-1m", "opus-4-7-1m", "opus-5-1m",
    # Opus 5.5 — the `opus` default since 2026-09-24; explicit pins alongside `opus-5`.
    "opus-5-5", "opus-5-5-1m",
    # `fable` — CLI-native: measured 2026-08-29 with an unreachable endpoint,
    # `--model fable` in a clean environment produced no unrecognized_model and
    # attempted the call, while `--model sonnet-1m` was refused under its own
    # name. It is therefore deliberately NOT in DEFAULT_MODEL_IDS below —
    # pass-through is the correct delivery, and B-118's anchor accepts it.
    "fable",
    # Sonnet 5.5 and Haiku 5.5 — the `sonnet` / `haiku` defaults since 2026-11-22.
    # The older releases stay reachable as explicit pins, as `opus-5` does for Opus.
    "sonnet-5-5", "sonnet-5-5-1m", "haiku-5-5",
    "sonnet-4-6", "sonnet-4-6-1m", "haiku-4-5",
    # Opus 5.6 & Sonnet 5.6 — the `opus` / `sonnet` defaults since 2026-12-22;
    # explicit pins alongside the 5.5 releases.
    "opus-5-6", "opus-5-6-1m",
    "sonnet-5-6", "sonnet-5-6-1m",
)

#: The shipped-default id mapping for the Anthropic catalogue: short name ->
#: the model id the agent CLI consumes. Moved verbatim from
#: `subprocess_utils._MODEL_MAP`, comments included.
DEFAULT_MODEL_IDS: Dict[str, str] = {
    "haiku": "claude-haiku-5-5",
    "sonnet": "claude-sonnet-5-6",
    "opus": "claude-opus-5-6",
    "opus-1m": "claude-opus-5-6[1m]",
    "sonnet-1m": "claude-sonnet-5-6[1m]",
    # Explicit version pins — bypass the shorthand default.
    "opus-4-6": "claude-opus-4-6",
    "opus-4-7": "claude-opus-4-7",
    "opus-4-8": "claude-opus-4-8",
    "opus-5": "claude-opus-5",
    "opus-5-5": "claude-opus-5-5",
    "opus-5-6": "claude-opus-5-6",
    "opus-4-6-1m": "claude-opus-4-6[1m]",
    "opus-4-7-1m": "claude-opus-4-7[1m]",
    "opus-5-1m": "claude-opus-5[1m]",
    "opus-5-5-1m": "claude-opus-5-5[1m]",
    "opus-5-6-1m": "claude-opus-5-6[1m]",
    "sonnet-5-5": "claude-sonnet-5-5",
    "sonnet-5-5-1m": "claude-sonnet-5-5[1m]",
    "sonnet-5-6": "claude-sonnet-5-6",
    "sonnet-5-6-1m": "claude-sonnet-5-6[1m]",
    "haiku-5-5": "claude-haiku-5-5",
    "sonnet-4-6": "claude-sonnet-4-6",
    "sonnet-4-6-1m": "claude-sonnet-4-6[1m]",
    "haiku-4-5": "claude-haiku-4-5-20251001",
}

#: Every value set-core has SHIPPED for a name and since moved away from, read
#: from git history on 2026-11-22. It tells a machine's COPY of an old default
#: (which a migration used to write) from a deliberate pin: an entry whose value
#: appears here for its name is a stale copy, and `set-providers refresh` may
#: replace it; any other value is the owner's choice and is never touched.
#:
#: ⚠ When a shorthand moves, add its previous value here in the same commit.
#: Forgetting fails safe — the old copy then reads as an override and is kept —
#: but the machine stays on the old release until someone notices.
PREVIOUSLY_SHIPPED_IDS: Dict[str, tuple] = {
    "haiku": ("claude-haiku-4-5-20251001",),
    "sonnet": ("claude-sonnet-4-6", "claude-sonnet-5-5"),
    "sonnet-1m": ("claude-sonnet-4-6[1m]", "claude-sonnet-5-5[1m]"),
    "opus": ("claude-opus-4-6", "claude-opus-4-7", "claude-opus-5", "claude-opus-5-5"),
    "opus-1m": ("claude-opus-4-6[1m]", "claude-opus-4-7[1m]", "claude-opus-5[1m]", "claude-opus-5-5[1m]"),
}

#: Which provider name the default mapping belongs to. A provider whose
#: catalogue holds real ids (`glm`) must never have it applied: translating
#: there would send a Claude id at that provider's endpoint — a wrong value
#: delivered silently (B-118). A DECLARED provider without a default entry and
#: without its own `model_ids` block gets NO translation.
DEFAULT_MODEL_IDS_PROVIDER = "anthropic"
