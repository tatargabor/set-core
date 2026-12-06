"""post-tool-hook-entry: one process serves both PostToolUse hooks of the framework.

`rule_refresh` (an always-loaded instruction file changed) and `read_run` (single read-only lookups
in a deep session) used to run as two programs on every tool call. This module runs both handlers in
one process and prints ONE hook output: the two texts joined by a blank line, rule-refresh first.

Each handler is isolated: an exception in one is logged and never stops or changes the other. Each
keeps its own kill switch and its own semantics; the program `bin/set-hook-post-tool` checks both
switches BEFORE this module loads, and a handler module is loaded only when its hook is enabled.

Size: Claude Code moves a hook string over 10 000 characters to a file. The rule text alone is capped
below that by `rule_refresh.MAX_DELIVERED_CHARS`; when the joined text would pass `MAX_CHARS`, the
read-run text (advisory) is dropped for that call and the rule text is kept whole. The dropped
reminder is not re-sent: read-run has already counted it.

Nothing here may reach stdout or stderr except the one JSON line, and with `SET_LOG_LEVEL=DEBUG` a
one-line reason on stderr for each anomaly (as the old programs printed): a broken hook must never
cost a tool call. Loaded by file path from the program, because importing the `set_orch` package
costs ~20 ms per call.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
from typing import Optional

# Same bound as rule_refresh.MAX_DELIVERED_CHARS, kept here so the cap needs no module import.
MAX_CHARS = 9500


class _Logger:
    """The module `logger`, with the `logging` import deferred to the first anomaly.

    Measured 2026-12-06: `import logging` costs ~11 ms of a ~34 ms hook call, and the two handler
    modules deliberately avoid it. The happy path never logs, so it never pays. A NullHandler keeps
    the stdlib last-resort handler from printing a WARNING to stderr; `SET_LOG_LEVEL=DEBUG` writes
    the one-line reason there instead, as the old programs did."""

    def warning(self, message: str, *args) -> None:
        import logging

        log = logging.getLogger(__name__)
        if not log.handlers:
            log.addHandler(logging.NullHandler())
        log.warning(message, *args)
        if os.environ.get("SET_LOG_LEVEL", "").upper() == "DEBUG":
            try:
                print(message % args if args else message, file=sys.stderr)
            except Exception:  # noqa: BLE001 — a diagnostic must not cost the tool call
                pass


logger = _Logger()

# Order is the order of the joined text: rule-refresh first. label -> (module name, file).
HANDLERS = {"rule-refresh": ("_rule_refresh", "rule_refresh.py"),
            "read-run": ("_read_run", "read_run.py")}
_HERE = os.path.dirname(os.path.abspath(__file__))
_LIB = os.path.dirname(_HERE)


def _load(label: str):
    """The handler module for `label`, loaded by file path and registered in sys.modules."""
    module_name, filename = HANDLERS[label]
    if _LIB not in sys.path:
        sys.path.insert(0, _LIB)  # rule_refresh imports set_doctor lazily on a change
    spec = importlib.util.spec_from_file_location(module_name, os.path.join(_HERE, filename))
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    return module


def _text(out) -> Optional[str]:
    if not out:
        return None
    text = out["hookSpecificOutput"]["additionalContext"]
    return text if isinstance(text, str) and text else None


def run(event: dict, rule_refresh: bool = True, read_run: bool = True, env: Optional[dict] = None) -> Optional[dict]:
    """The combined decision for one PostToolUse event; None when neither handler has anything to say."""
    if event.get("hook_event_name") != "PostToolUse":
        return None
    enabled = {"rule-refresh": rule_refresh, "read-run": read_run}
    texts = []
    for label in HANDLERS:
        if not enabled[label]:
            continue
        try:
            text = _text(_load(label).handle(event, env=env))
        except BaseException as exc:  # noqa: BLE001 — one handler failing must not touch the other
            logger.warning("post-tool: %s handler failed open: %s: %s", label, type(exc).__name__, exc)
            continue
        if text:
            texts.append((label, text))
    if not texts:
        return None
    joined = "\n\n".join(text for _label, text in texts)
    if len(joined) > MAX_CHARS and len(texts) > 1:
        logger.warning("post-tool: joined text of %d chars is over %d; dropped the %s text",
                       len(joined), MAX_CHARS, texts[-1][0])
        joined = "\n\n".join(text for _label, text in texts[:-1])
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": joined}}


def main(stdin=None, stdout=None, rule_refresh: bool = True, read_run: bool = True) -> int:
    try:
        event = json.load(stdin or sys.stdin)
        out = run(event, rule_refresh, read_run) if isinstance(event, dict) else None
        if out:
            print(json.dumps(out, ensure_ascii=True), file=stdout or sys.stdout)
    except BaseException as exc:  # noqa: BLE001 — never block or fail a tool call
        logger.warning("post-tool failed open: %s: %s", type(exc).__name__, exc)
    return 0
