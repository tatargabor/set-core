"""`set-fleet-start` — start a new fleet agent through the dashboard API.

    set-fleet-start <label> --goal "<what the new agent is for>" [options]

Calls `POST /api/fleet/agents` (never `OwnerClient` directly), so the start goes
through the same location guard, provider resolver, mandate store and owner
handshake as the Fleet UI.

Which model: `--kind` names the kind of work and its route decides provider, model
and effort on this machine (`set-route show`). A named `--provider` or `--model`
wins over the route. An agent that starts another has to give one of them.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from typing import Any, Dict, Mapping, Optional, Sequence

from .mandate_cli import _api_base

__all__ = ["start_body", "default_cwd", "default_provider", "default_requester", "main"]


def default_cwd(cwd: Optional[str] = None) -> str:
    """Resolve the working tree root when `--cwd` was omitted.

    `POST /api/fleet/agents` accepts a registered project root or one of its git
    worktrees and refuses ordinary subdirectories. Resolving `git rev-parse
    --show-toplevel` when `--cwd` is omitted lets an agent run `set-fleet-start`
    from any subdirectory inside its repo without hitting a 400 refusal. An
    explicit `--cwd` is honoured verbatim (expanded) so callers stay in control.
    """
    if cwd:
        return os.path.abspath(os.path.expanduser(cwd))
    here = os.getcwd()
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=here, capture_output=True, text=True, timeout=5, check=False,
        )
        top = (res.stdout or "").strip()
        if res.returncode == 0 and top and os.path.isdir(top):
            return os.path.realpath(top)
    except OSError:
        pass
    return os.path.realpath(here)


def _provider_for_model(model: str) -> Optional[str]:
    """Find a declared provider whose catalogue contains `model` (best-effort)."""
    try:
        from ..providers import config as providers_config
        cfg = providers_config.load()
    except Exception:
        return None
    hits = [name for name in cfg.provider_names() if model in cfg.providers[name].models]
    if len(hits) == 1:
        return hits[0]
    return None


def default_provider(
    explicit: Optional[str],
    environ: Mapping[str, str],
    *,
    model: Optional[str] = None,
) -> Optional[str]:
    """Resolve the provider field to send on `POST /api/fleet/agents`.

    - Explicit `--provider default` -> `None` (let the server resolve machine/project default).
    - Any other explicit `--provider <name>` -> that name.
    - Omitted `--provider` with an explicit `--model`: if that model belongs uniquely to
      one declared provider (e.g. `opus-5-6` -> `anthropic`, `glm-5.3` -> `glm`,
      `claude-opus-5-5-high` -> `agy`), pick that provider so `--model opus-5-6` works
      even when called from an `agy` session.
    - Otherwise -> `None`: the kind of work decides (`--kind`, `set-route show`). A caller on `agy` used to
      hand its own provider on; a coordinator there must be able to start a `hard` piece on another one.
    """
    if explicit is not None:
        val = explicit.strip()
        if not val or val.lower() == "default":
            return None
        return val
    if model and model.strip():
        matched = _provider_for_model(model.strip())
        if matched:
            return matched
    return None


def default_requester(
    explicit: Optional[str],
    *,
    bare: bool,
    environ: Mapping[str, str],
) -> Optional[str]:
    """Identify the calling agent for `requested_by`, or None for a bare/human start."""
    if bare:
        return None
    if explicit is not None:
        val = explicit.strip()
        return val or None
    label = (environ.get("SET_FLEET_LABEL") or "").strip()
    if label:
        return label
    if environ.get("ANTIGRAVITY_AGENT"):
        conv = (environ.get("ANTIGRAVITY_CONVERSATION_ID") or "").strip()
        return f"agy:{conv[:8]}" if conv else "agy"
    if environ.get("CLAUDECODE") or environ.get("CLAUDE_CODE_SESSION_ID"):
        sid = (environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
        return f"claude:{sid[:8]}" if sid else "claude"
    return None


def start_body(
    args: argparse.Namespace,
    environ: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Build the `POST /api/fleet/agents` JSON payload in the route's exact schema.

    Held against `StartAgentBody.model_validate` in tests (`extra="forbid"`), so
    a schema mismatch fails at test time rather than returning 422 at runtime.
    """
    env = os.environ if environ is None else environ
    body: Dict[str, Any] = {
        "label": args.label.strip(),
        "cwd": default_cwd(args.cwd),
    }
    requester = default_requester(args.requested_by, bare=args.bare, environ=env)
    if requester:
        body["requested_by"] = requester
    model = (args.model or "").strip() or None
    provider = default_provider(args.provider, env, model=model)
    if provider:
        body["provider"] = provider
    if model:
        body["model"] = model
    kind = (getattr(args, "kind", None) or "").strip()
    if kind:
        body["kind"] = kind
    for name in ("title", "work"):
        value = (getattr(args, name, None) or "").strip()
        if value:
            body[name] = value

    goal = (args.goal or "").strip()
    paths = [p for p in (args.path or []) if p and p.strip()]
    change = (args.change or "").strip() or None
    done_when = (args.done_when or "").strip() or None
    if goal or paths or change or done_when:
        mandate_obj: Dict[str, Any] = {}
        if goal:
            mandate_obj["goal"] = goal
        if paths:
            mandate_obj["paths"] = paths
        if change:
            mandate_obj["change"] = change
        if done_when:
            mandate_obj["done_when"] = done_when
        body["mandate"] = mandate_obj
    return body


def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="set-fleet-start",
        description="Start a new fleet terminal agent through the set-core dashboard API.",
    )
    parser.add_argument("label", help="unique label for the new fleet agent (e.g. myproj-worker)")
    parser.add_argument("--goal", help="what the new agent is for (required when started by another agent)")
    parser.add_argument("--title", help="what it does, in a few words, for the fleet's work view "
                                        "(required when started by another agent)")
    parser.add_argument("--work", help="the work it is part of; left out, it is shown with the agent "
                                       "that starts it")
    parser.add_argument("--cwd", help="project root or worktree directory (default: current git checkout root)")
    parser.add_argument(
        "--provider",
        help="provider name (e.g. agy, anthropic, glm), over the kind's route",
    )
    parser.add_argument("--kind", help="the kind of work: coordinate, read, bulk, fix, hard, review, verdict or subagent "
                                       "(set-route show). Its route gives provider, model and effort. An agent that "
                                       "starts another must give it, or a provider")
    parser.add_argument("--model", help="model name from the provider's catalogue (e.g. gemini-4-neon-high, opus-5-6)")
    parser.add_argument("--path", action="append", default=[], help="scope path for the mandate (repeatable)")
    parser.add_argument("--change", help="OpenSpec change name for the mandate")
    parser.add_argument("--done-when", dest="done_when", help="completion criterion for the mandate")
    parser.add_argument("--requested-by", dest="requested_by", help="requester identity (auto-detected inside an agent)")
    parser.add_argument(
        "--bare", action="store_true",
        help="start a bare terminal with no requester (allows omitting --goal even from an agent)",
    )
    parser.add_argument("--json", action="store_true", help="print the raw JSON response from the dashboard")
    return parser.parse_args(list(argv) if argv is not None else None)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    if not args.label.strip():
        print("refused: label must not be empty", file=sys.stderr)
        return 2
    body = start_body(args)
    if body.get("requested_by") and not (body.get("mandate") or {}).get("goal"):
        print(
            "refused: starting a peer agent requires --goal \"<what it is for>\" "
            "(or pass --bare to open an empty terminal for the operator)",
            file=sys.stderr,
        )
        return 2
    if body.get("requested_by") and not body.get("title"):
        print(
            "refused: starting a peer agent requires --title \"<what it does, in a few words>\", "
            "e.g. --title \"Backup and restore\". The operator reads it in the fleet's work view; "
            "the goal stays the full instruction.",
            file=sys.stderr,
        )
        return 2
    if body.get("requested_by") and not (body.get("kind") or body.get("provider") or body.get("model")):
        print(
            "refused: starting a peer agent requires --kind <kind of work>, which decides its model and effort: "
            "fix (a bounded change whose test defines done), hard (cross-cutting, design, migration, security), "
            "review, read, bulk, or coordinate (it hands work out itself). See `set-route show`.",
            file=sys.stderr,
        )
        return 2
    url = _api_base() + "/api/fleet/agents"
    request = urllib.request.Request(
        url,
        method="POST",
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            answer = json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read() or b"{}").get("detail")
        except ValueError:
            detail = None
        print(f"refused ({exc.code}): {detail or exc.reason}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as exc:
        print(f"the dashboard could not be reached at {_api_base()}: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(answer, ensure_ascii=False))
        return 0

    label = answer.get("label") or body["label"]
    pid = answer.get("pid")
    harness = answer.get("harness") or body.get("provider") or "default"
    mandate_id = (answer.get("mandate") or {}).get("id")
    parts = [f"started {label} (pid {pid}, harness {harness})"]
    if answer.get("kind"):
        effort = f" at {answer['effort']}" if answer.get("effort") else ""
        parts.append(f"{answer['kind']} on {answer.get('provider')}/{answer.get('model')}{effort}")
    if mandate_id:
        parts.append(f"mandate {mandate_id}")
    print(" — ".join(parts))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
