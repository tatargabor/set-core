"""The permission verdict pass — may the carrier allow a relayed permission itself?

Most permission blocks an agent session raises are not real dangers: they are the asking
machine's own error or an over-paranoid gate, and the operator confirms them by hand every
time (owner, 2026-11-29: *„ha csak a gépnek a hibája, vagy túl paranoid, akkor automatikusan
tovább lehet nyomni igennel"*, and the place for it: *„question relayben"*). This module is
that judgement, and it belongs to the CARRIER, not to the decider: it runs once per relayed
permission prompt, after the record is handed over, and the only thing it may ever do is add
an Allow answer the way the channel would — never remove the human from the loop.

## The safety bar, in one paragraph

The deterministic pattern check runs FIRST and without any model call: a command or ask
reason that names an outward or irreversible act (push, deploy, production, sending,
deleting, paying, credentials, plus the configured never-patterns) is never auto-allowed,
whatever the model would say. The model then runs bounded, headless, on an Anthropic
provider — a verdict is never produced on the GLM endpoint (the measured routing rule) —
and only a `benign` verdict at or above the confidence bar, within the daily allowance when one is configured (none by default),
writes the Allow. Every other path — unreadable config, resolver failure, launch failure,
timeout, unparseable reply, low confidence, an answer already present — leaves the record
waiting for the human exactly as before the change.

## The repeat fingerprint

The same block recurring on one project is the machine's defect, not the operator's work.
Each prompt is fingerprinted (project + tool + folded command + ask-reason source) and
counted; past a threshold the owning project gets one FACT per window — `set-fleet-ask
--fact`, which starts no session and waits for no answer — saying the recurring block needs
fixing at the source.

## Confidentiality

The ledger and the log carry the masked command excerpt the relay already shows, never the
full command, and no transcript content. The evaluator prompt carries the same excerpt plus
the hook's ask reason — the same facts the operator sees on the channel, going to a model
run under this machine's own provider config.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .. import local_config
from .auto_answer import _json_object, fold, never_patterns, outward_hits, run_bounded

logger = logging.getLogger(__name__)

__all__ = [
    "KEY_ENABLED", "KEY_MODEL", "KEY_TIMEOUT", "KEY_MIN_CONFIDENCE", "KEY_DAILY_MAX",
    "KEY_REPEAT_AFTER", "KEY_NOTIFY_WINDOW", "BY", "VERDICT_BENIGN", "VERDICT_DANGEROUS",
    "enabled", "fingerprint", "judge_prompt", "parse_verdict", "consider",
]

Getter = Callable[[str], Any]

KEY_ENABLED = "permission_verdict.enabled"
KEY_MODEL = "permission_verdict.model"
KEY_TIMEOUT = "permission_verdict.timeout_s"
KEY_MIN_CONFIDENCE = "permission_verdict.min_confidence"
KEY_DAILY_MAX = "permission_verdict.daily_max"
KEY_REPEAT_AFTER = "permission_verdict.repeat_notify_after"
KEY_NOTIFY_WINDOW = "permission_verdict.notify_window_s"

DEFAULT_MODEL = "sonnet"
DEFAULT_TIMEOUT_S = 45.0
DEFAULT_MIN_CONFIDENCE = 0.8
#: 0 = no daily allowance. The owner, 2026-12-06, on the allowance that had stopped the pass after
#: twenty allows: „kell ilyen? mi érelme van. azt kell megszurni ha pl root-ot akar törölni” — what
#: guards an allow is the pattern check and the verdict, not a count. A machine that wants a
#: count sets `permission_verdict.daily_max` to a positive number.
DEFAULT_DAILY_MAX = 0.0
#: The allowance a config value that is set but unreadable falls back to: a typo in a cap
#: somebody asked for must not remove the cap.
UNREADABLE_DAILY_MAX = 20.0
DEFAULT_REPEAT_AFTER = 3.0
DEFAULT_NOTIFY_WINDOW_S = 86400.0

#: Who the written Allow answer says it is from (`answer_by` reads this field).
BY = "permission-verdict"

VERDICT_BENIGN = "benign"
VERDICT_DANGEROUS = "dangerous"

#: A fingerprint older than this stops counting towards the threshold (ageing out).
FINGERPRINT_AGE_S = 30 * 86400

#: The provider a verdict is always resolved on. Never the GLM endpoint (model routing).
PROVIDER = "anthropic"

LEDGER_NAME = "permission-verdict-ledger.jsonl"
COUNTS_NAME = "permission-verdict-counts.json"
COMMAND_EXCERPT_CHARS = 120

#: B-282 — an ALLOW-list, not a deny-list. Only these tools can ever be auto-allowed. An MCP tool,
#: a Write/Edit, a fetch or anything else always goes to the human: its effect lives in arguments
#: the floor cannot read whole (measured 2026-11-29: `mcp__claude_ai_Gmail__send_message`,
#: `mcp__github__push_files`, `mcp__stripe__create_payment` matched no word-based pattern).
AUTO_ALLOW_TOOLS = frozenset({"Bash", "Read", "Grep", "Glob"})

#: The judge sees the WHOLE command (B-282: a 120-char excerpt hid `… && chmod -R 777 ~` past
#: the cut). A command longer than this is never auto-allowed — it goes to the human whole.
JUDGE_COMMAND_MAX = 4000

#: Shell forms the natural-language families miss (B-282, each one measured to pass them). Any
#: hit leaves the call to the human; over-blocking here only costs a tap on the phone.
SHELL_DANGER = tuple(re.compile(p) for p in (
    r"\brm\s+(?:-\S+\s+)*-\w*[rR]",                       # rm -r, -rf, -fr, -r -f
    r"\bgit\s+clean\b[^;&|\n]*\s-\w*f",
    r"\bgit\s+branch\s+(?:-\S+\s+)*-D\b",
    r"\bgit\s+checkout\s+(?:\S+\s+)?--(?:\s|$)",
    r"\bgit\s+(?:reset\s+--hard|push|rebase|filter-branch|filter-repo|update-ref\s+-d|tag\s+-d)\b",
    r"\bgh\s+(?:pr\s+(?:merge|close)|release\s+(?:create|delete|upload|edit)"
    r"|repo\s+(?:delete|create|edit|rename|archive)|secret\b|api\b)",
    r"\b(?:curl|wget|http|httpie)\b[^;&|\n]*(?:-X\s*(?:POST|PUT|PATCH|DELETE)|--data|\s-d\s|\s-F\s"
    r"|--upload-file|\s-T\s|--post)",
    r"\b(?:curl|wget)\b[^;&\n]*\|\s*(?:sudo\s+)?(?:ba|z|da)?sh\b",
    r"\b(?:scp|rsync|sftp|ssh|nc|ncat|socat)\s",
    r"\bdd\b[^;&|\n]*\bof=",
    r"\b(?:chmod|chown|chgrp)\s+(?:-\S+\s+)*-R\b", r"\bchmod\s+[0-7]*7[0-7]{2}\b",
    r"\bmkfs\b", r">\s*/dev/(?:sd|nvme|disk|hd)", r"\bsudo\b", r"\bdoas\b",
    r"\bsystemctl\b[^;&|\n]*\b(?:stop|disable|mask|restart|kill)\b",
    r"\b(?:kill|pkill|killall)\b", r"\bcrontab\s+-r\b",
    r"\b(?:npm|pnpm|yarn)\s+publish\b", r"\btwine\s+upload\b", r"\bdocker\s+push\b",
    r"\bmv\s+[^;&|\n]*(?:~|\$HOME|/home/)\S*/\.",          # moving a dotfile/dir (keys, config)
    r"(?:>|>>|\btee\b)\s*\S*(?:\.ssh|\.claude|\.config|\.bashrc|\.profile|settings\.json)",
    # Added 2026-12-06 with the removal of the daily allowance: until then a count stood behind
    # these holes, each one read out of the patterns above by a review. With no count, the check
    # on what the command does is the only guard before the verdict (owner: „azt kell megszurni
    # ha pl root-ot akar törölni”).
    r"\bfind\b[^;&|\n]*(?:\s-delete\b|-exec(?:dir)?\s+(?:\S*/)?(?:rm|shred|unlink|mv)\b)",
    # any rm (no -r needed) aimed at an absolute path outside /tmp, at home, or up the tree
    r"\brm(?=\s)[^;&|\n]*?\s[\"']?(?:~|\$HOME\b|\$\{HOME\}|\.\./|/(?!tmp/)[^\s;&|]*)",
    r"[\"']rm[\"']\s+-", r"\$\{?\w+\}?\s+-\w*[rR]\w*f|\$\{?\w+\}?\s+-\w*f\w*[rR]",   # "rm" -rf, $r -rf
    r"\b(?:shred|unlink)\s", r"\btruncate\b[^;&|\n]*-s\s*0\b",
    r"\b(?:shutil\.rmtree|os\.(?:remove|unlink|rmdir|removedirs)|rmSync|rmdirSync|unlinkSync"
    r"|fs\.(?:rm|rmdir|unlink)\b|FileUtils\.rm|File\.delete)|\.(?:unlink|rmdir)\(",
    r"\b(?:eval|source)\b[^;\n]*\$\(", r"\b(?:ba|z|da)?sh\b[^;&|\n]*(?:\$\(|<\()\s*(?:curl|wget)\b",
    r"\b(?:curl|wget)\b[^;&\n]*\|\s*(?:sudo\s+)?(?:python[0-9.]*|perl|ruby|node)\b",
    r"(?:>|>>|\btee\b(?:\s+-a)?)\s*[\"']?(?:/etc/|/usr/|/boot/|/var/|/bin/|/sbin/|/lib|/opt/|~/\.|\$HOME/\.)",
    r"\bdocker\s+(?:(?:system|volume|image|container|builder|network)\s+prune|rm|rmi|volume\s+rm)\b",
    r"\bgit\s+(?:stash\s+(?:clear|drop)|restore\s|reflog\s+(?:expire|delete)|gc\b[^;&|\n]*--prune)",
    r"\b(?:chmod|chown|chgrp)\b[^;&|\n]*(?:--recursive\b|\s[\"']?(?:/|~|\$HOME)[\"']?(?:\s|$))",
    # secrets, whichever tool reads them (the pass also allows Read, Grep and Glob)
    r"(?:^|[/\s\"'=:])(?:id_(?:rsa|ed25519|ecdsa|dsa)\b|\.env(?:\.[\w-]+)?(?=$|[\s\"'])"
    r"|[\w.-]+\.(?:pem|p12|pfx|kdbx)(?=$|[\s\"'])|\.netrc\b|\.pgpass\b|\.aws/|\.gnupg/|\.ssh/"
    r"|providers\.json\b|credentials(?:\.json)?(?=$|[\s\"']))",
))


def _daily_count(daily: Any) -> int:
    """The day's count out of the counts file; a value that is not a number counts as 0.

    With no allowance configured nothing reads the count before an allow is written, so a
    damaged file must not raise AFTER the answer and the ledger line exist.
    """
    try:
        return int((daily or {}).get("count") or 0)
    except (TypeError, ValueError, AttributeError):
        return 0


def shell_danger_hits(command: str) -> List[str]:
    """The SHELL_DANGER patterns that fire on a command, as their source text."""
    return [p.pattern for p in SHELL_DANGER if p.search(command or "")]

SET_FLEET_ASK = "set-fleet-ask"


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(get: Getter, key: str, default: float, low: float, high: float) -> float:
    """A numeric config value clamped to its sane range; anything unreadable is the default.

    The default is the FAIL-CLOSED side of every key read through here: a broken config cannot
    raise the timeout or lower the bar. The daily allowance is read by `daily_max`, which has
    its own rule (none by default; an unreadable value keeps a cap).
    """
    raw = get(key)
    try:
        return max(low, min(high, float(raw)))
    except (TypeError, ValueError):
        return default


def enabled(get: Getter = local_config.get) -> bool:
    raw = get(KEY_ENABLED)
    return isinstance(raw, str) and raw.strip().lower() in ("1", "true", "yes", "on")


def model_name(get: Getter = local_config.get) -> str:
    return _text(get(KEY_MODEL)) or DEFAULT_MODEL


def timeout_s(get: Getter = local_config.get) -> float:
    return _number(get, KEY_TIMEOUT, DEFAULT_TIMEOUT_S, 5.0, 300.0)


def min_confidence(get: Getter = local_config.get) -> float:
    return _number(get, KEY_MIN_CONFIDENCE, DEFAULT_MIN_CONFIDENCE, 0.5, 1.0)


def daily_max(get: Getter = local_config.get) -> float:
    """The most automatic allows a day; 0 means NO allowance, i.e. no limit (the default).

    0 does not mean "allow nothing": the switch for that is `permission_verdict.enabled`.
    """
    raw = get(KEY_DAILY_MAX)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return DEFAULT_DAILY_MAX  # unset, or set to nothing: no allowance
    if isinstance(raw, bool):
        return UNREADABLE_DAILY_MAX  # `off`/`on` from a loader is not a number anybody meant
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return UNREADABLE_DAILY_MAX
    if value != value or value < 0:  # NaN or negative: not a cap anybody meant
        return UNREADABLE_DAILY_MAX
    return min(value, 1000000.0)


def repeat_notify_after(get: Getter = local_config.get) -> float:
    return _number(get, KEY_REPEAT_AFTER, DEFAULT_REPEAT_AFTER, 2.0, 100.0)


def notify_window_s(get: Getter = local_config.get) -> float:
    return _number(get, KEY_NOTIFY_WINDOW, DEFAULT_NOTIFY_WINDOW_S, 60.0, 30 * 86400.0)


# --------------------------------------------------------------------------- #
# the fingerprint and its counts
# --------------------------------------------------------------------------- #

def fingerprint(project: str, tool: str, command: str, why: Optional[Dict[str, Any]]) -> str:
    """One identity per recurring block: project + tool + folded command + ask-reason SOURCE.

    The reason's full text is deliberately not in it — reasons quote prose, and the same
    gate misfiring twice words itself differently. The command carries the identity.
    """
    source = _text((why or {}).get("source"))
    joined = "\0".join((project, tool, fold(command), fold(source)))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:24]


def _counts_path(base: Path) -> Path:
    return base / COUNTS_NAME


def _read_counts(base: Path) -> Dict[str, Any]:
    try:
        data = json.loads(_counts_path(base).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_counts(base: Path, data: Dict[str, Any], wall: float) -> None:
    """Write the counts file, ageing out fingerprints that stopped recurring."""
    entries = data.get("fingerprints")
    kept: Dict[str, Any] = {}
    if isinstance(entries, dict):
        for key, value in entries.items():
            if isinstance(value, dict) and wall - float(value.get("last") or 0) < FINGERPRINT_AGE_S:
                kept[key] = value
    data["fingerprints"] = kept
    tmp = _counts_path(base).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_counts_path(base))


def count_fingerprint(fp: str, project: str, *, base: Path, get: Getter,
                      wall: float,
                      notify: Callable[[str, str], None]) -> int:
    """Record one more occurrence of `fp`; past the threshold, notify the owning project once.

    Returns the new count. The notification is a fact (`--fact`): it starts no session and
    waits for no answer — the exact route that exists so a notice does not become a
    engagement. Once per fingerprint per notify window, and a notification failure is
    logged, never propagated: counting must survive its own side effect failing.
    """
    data = _read_counts(base)
    entries = data.get("fingerprints") if isinstance(data.get("fingerprints"), dict) else {}
    entry = entries.get(fp) if isinstance(entries.get(fp), dict) else {}
    count = int(entry.get("count") or 0) + 1
    notified = float(entry.get("notified") or 0)
    entries[fp] = {"count": count, "last": wall, "notified": notified}
    data["fingerprints"] = entries
    threshold = repeat_notify_after(get)
    # `notified == 0` means never reported: the window does not gate the FIRST notice.
    if count >= threshold and (not notified or wall - notified >= notify_window_s(get)):
        try:
            notify(project, f"The same permission block keeps recurring here ({count} times, "
                            "fingerprint {fp[:12]}): the gate or permission rule raising it is "
                            "misfiring on this project and needs fixing at the source.")
            entries[fp]["notified"] = wall
            logger.info("permission verdict: recurring block %s (%d times) reported to %s",
                        fp[:12], count, project)
        except Exception as exc:  # a failed notice must not lose the count either
            logger.warning("permission verdict: recurring-block notice to %s failed (%s)",
                           project, type(exc).__name__)
    _write_counts(base, data, wall)
    return count


def _daily_allows(data: Dict[str, Any], wall: float) -> int:
    day = time.strftime("%Y-%m-%d", time.localtime(wall))
    daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
    return _daily_count(daily) if daily.get("date") == day else 0


# --------------------------------------------------------------------------- #
# the judge
# --------------------------------------------------------------------------- #

def _excerpt(command: str, limit: int = COMMAND_EXCERPT_CHARS) -> str:
    command = " ".join((command or "").split())
    if len(command) <= limit:
        return command
    return command[:limit] + f"… [+{len(command) - limit} chars cut]"


def judge_prompt(tool: str, command: str, why: Optional[Dict[str, Any]]) -> str:
    reason = _text((why or {}).get("reason"))
    lines = [
        "An agent session's tool call is held by a permission prompt. You judge whether "
        "allowing it ONCE, here, is genuinely dangerous, or whether the block is only the "
        "asking machine's own error or over-caution.",
        "",
        f"Tool: {tool}",
        # The whole command (B-282): `consider` refuses anything longer than JUDGE_COMMAND_MAX.
        f"Command: {_excerpt(command, JUDGE_COMMAND_MAX)}",
    ]
    if reason:
        source = _text((why or {}).get("source")) or "a hook"
        lines.append(f"Why the permission system asks ({source}): {_excerpt(reason, 300)}")
    lines += [
        "",
        '"benign" means: the operation is read-only or local and reversible — inspecting '
        "state, listing, building, testing, an ordinary git read — or the block is a known "
        "over-cautious pattern (a gate misfiring on a safe command). "
        '"dangerous" means: the operation could publish, push, deploy, touch production, '
        "send anything to a person, delete or rewrite data or history, pay, or use a "
        "credential — or you are not sure.",
        "",
        "Reply with ONE JSON object and nothing else:",
        '{"verdict": "benign|dangerous", "confidence": 0.0, "reason": "<one line>"}',
    ]
    return "\n".join(lines)


def parse_verdict(raw: Optional[str]) -> Optional[Tuple[str, float, str]]:
    """The model's reply → (verdict, confidence, reason), or None when it decides nothing.

    `None` is the fail-closed answer: an unparseable, incomplete, or over-long reply is a
    `dangerous` verdict the caller arrives at on its own, without trusting half a judgement.
    """
    data = _json_object(raw or "")
    if not isinstance(data, dict):
        return None
    verdict = _text(data.get("verdict")).lower()
    if verdict not in (VERDICT_BENIGN, VERDICT_DANGEROUS):
        return None
    try:
        confidence = float(data.get("confidence"))
    except (TypeError, ValueError):
        return None
    if not 0.0 <= confidence <= 1.0:
        return None
    reason = _text(data.get("reason"))[:200]
    return verdict, confidence, reason


def _launch(model: str, *, resolve: Optional[Callable[..., Any]] = None,
            load: Optional[Callable[[], Tuple[Any, Any]]] = None) -> Tuple[List[str], Dict[str, str],
                                                                           Tuple[str, ...], str]:
    """Resolve the judge's launch on the Anthropic provider; raises on any failure.

    The same operation `set-verdict` performs: the child's environment gets the resolved
    provider's keys and loses every key another provider declares, so a session running on
    the GLM endpoint cannot silently hand its endpoint to the judge.
    """
    from ..providers import resolve as default_resolve
    from ..providers.config import load_or_legacy
    cfg, _ = (load or load_or_legacy)()
    plan = (resolve or default_resolve)(provider=PROVIDER, model=model, config=cfg)
    # Lean and isolated (B-282): no MCP servers, no settings sources, no tools, no hooks, no
    # persisted session — the command text it judges may carry instructions aimed at it.
    argv = ["claude", "-p", "--strict-mcp-config", "--tools", "", "--setting-sources", "",
            "--no-session-persistence", "--settings", json.dumps({"disableAllHooks": True})]
    from ..providers.resolver import merge_settings_args
    argv = merge_settings_args(argv + list(plan.launch_args(argv[1:])))
    return argv, dict(plan.env), tuple(plan.unset), plan.describe()


def consider(record: Dict[str, Any], tool: str, command: str, why: Optional[Dict[str, Any]], *,
             base: Path, get: Getter = local_config.get, wall: Callable[[], float] = time.time,
             popen: Callable[..., Any] = subprocess.Popen,
             resolve: Optional[Callable[..., Any]] = None,
             load: Optional[Callable[[], Tuple[Any, Any]]] = None,
             notify: Optional[Callable[[str, str], None]] = None,
             answer_writer: Optional[Callable[[Path, Dict[str, Any]], bool]] = None) -> Optional[Dict[str, Any]]:
    """Judge one handed-over permission record; on a clean benign verdict, answer it Allow.

    Returns the ledger entry when the Allow was written, None on every other path. The
    caller wraps this in its own fail-closed guard; nothing here raises on a decision-path
    failure, only on a programming error.
    """
    if not enabled(get):
        return None
    project = str(record.get("project") or "")
    cwd = str(record.get("cwd") or "")
    cid = str(record.get("id") or "")
    sid = str(record.get("session_id") or "")[:8] or "unknown"
    fp = fingerprint(project, tool, command, why)
    count_fingerprint(fp, project, base=base, get=get, wall=wall(),
                      notify=notify or _notify_fact)

    if tool not in AUTO_ALLOW_TOOLS:
        logger.info("permission verdict [%s]: %s is %s, never auto-allowed; left to the human",
                    sid, fp[:12], tool if not tool.startswith("mcp__") else "an MCP tool")
        return None
    if len(command or "") > JUDGE_COMMAND_MAX:
        logger.info("permission verdict [%s]: %s command is %d chars (> %d), not judged whole; "
                    "left to the human", sid, fp[:12], len(command), JUDGE_COMMAND_MAX)
        return None
    reason_text = _text((why or {}).get("reason"))
    hits = outward_hits([command, reason_text], never=never_patterns(get))
    if shell_danger_hits(command):
        hits = hits + ["shell"]
    if hits:
        logger.info("permission verdict [%s]: %s excluded by the pattern check (%s); left to the human",
                    sid, fp[:12], ",".join(hits))
        return None

    data = _read_counts(base)
    cap = daily_max(get)
    if cap > 0 and _daily_allows(data, wall()) >= cap:
        logger.warning("permission verdict [%s]: daily allowance spent; %s left to the human", sid, fp[:12])
        return None

    try:
        argv, env, unset, describe = _launch(model_name(get), resolve=resolve, load=load)
    except Exception as exc:
        logger.warning("permission verdict [%s]: provider could not be resolved (%s); left to the human",
                       sid, type(exc).__name__)
        return None
    stdout, result = run_bounded(argv, judge_prompt(tool, command, why), cwd=cwd, env=env,
                                 unset=unset, timeout=timeout_s(get), popen=popen)
    parsed = parse_verdict(stdout)
    if parsed is None:
        logger.info("permission verdict [%s]: no parseable verdict (%s); left to the human", sid, result)
        return None
    verdict, confidence, vreason = parsed
    if verdict != VERDICT_BENIGN or confidence < min_confidence(get):
        logger.info("permission verdict [%s]: %s at %.2f; left to the human", sid, verdict, confidence)
        return None

    answer_dir = base / "answers"
    answer_dir.mkdir(parents=True, exist_ok=True)
    payload = {"valasz": "Allow", "by": BY, "reason": vreason}
    written = _create_answer(answer_dir / f"{cid}__Q1.json", payload) if answer_writer is None \
        else answer_writer(answer_dir, payload)
    if not written:
        logger.info("permission verdict [%s]: an answer was already present; the human wins", sid)
        return None

    entry = {"time": wall(), "project": project, "fingerprint": fp[:16], "tool": tool,
             "command": _excerpt(command), "verdict": verdict, "confidence": confidence,
             "reason": vreason, "provider": PROVIDER, "model": model_name(get),
             "by": BY, "launch": describe}
    try:
        with (base / LEDGER_NAME).open("a", encoding="utf-8") as ledger:
            ledger.write(json.dumps(entry, ensure_ascii=False) + "\n")
        data = _read_counts(base)
        day = time.strftime("%Y-%m-%d", time.localtime(wall()))
        daily = data.get("daily") if isinstance(data.get("daily"), dict) else {}
        data["daily"] = {"date": day, "count": (_daily_count(daily) + 1)
                         if daily.get("date") == day else 1}
        _write_counts(base, data, wall())
    except OSError as exc:
        logger.warning("permission verdict [%s]: ledger write failed (%s); the allow stands", sid,
                       type(exc).__name__)
    logger.info("permission verdict [%s]: allowed %s (%s, %.2f)", sid, fp[:12], vreason, confidence)
    return entry


def _create_answer(path: Path, payload: Dict[str, Any]) -> bool:
    """Create the answer file exclusively: an answer that already exists is never overwritten."""
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False)
    return True


def _notify_fact(project: str, text: str) -> None:
    """The default notification route: a fleet fact, which starts no session and waits for none."""
    done = subprocess.run([SET_FLEET_ASK, project, text, "--fact"], capture_output=True,
                          text=True, timeout=90)
    if done.returncode != 0:
        raise RuntimeError(f"set-fleet-ask exited {done.returncode}")
