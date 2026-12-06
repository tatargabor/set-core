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
import shlex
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
KEY_SCRATCH_ROOTS = "permission_verdict.scratch_delete_roots"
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
#: git with its global options in front of the subcommand: `git -C <dir> reset --hard` is the
#: same act as `git reset --hard`, and agents write the first form all the time.
#: Three option shapes, written so that no token can match two of them (an ambiguous repeat
#: backtracks exponentially): an option with its own value; any other long option; the pager
#: switches. A value is a run of plain characters, quoted pieces, `$(…)` and escaped characters.
_GIT_VALUE_OPTS = r"(?:git-dir|work-tree|namespace|exec-path|super-prefix|config-env)"
_GIT_VALUE = r"(?:[^\s\"'$\\]|\"[^\"]*\"|'[^']*'|\$\([^)]*\)|\$(?!\()|\\.)+"
_GIT = (r"\bgit\s+(?:(?:-[cC]\s*|--" + _GIT_VALUE_OPTS + r"(?:=|\s+))" + _GIT_VALUE + r"\s+"
        r"|--(?!" + _GIT_VALUE_OPTS + r"\b)[\w-]+(?:=\S+)?\s+|-[pP]\s+)*")
#: A dot-file directly under a home directory.
_HOME_DOT = r"(?:~|\$HOME\b|\$\{HOME\}|/home/[^/\s]+|/root)[\"']?/\."
#: Where a write lands when it changes how the machine or the account behaves: a home dot-file,
#: a Claude settings file, the system configuration.
_CONFIG_TARGET = r"(?:" + _HOME_DOT + r"|\bsettings(?:\.local)?\.json(?=$|[\s\"'])|/etc/)"
#: An interpreter that can run code given on the command line or on stdin.
_INTERP = r"(?:python[0-9.]*|node|nodejs|deno|bun|ruby|perl|php|lua)"
#: The start of a command: the line's start, after a separator or an opening, or after a word
#: that runs the next word as a command; then any `NAME=value` prefixes and a directory. A word
#: that is searched for (`grep unlink lib/`) is not at a command's start, which is the point.
#: After a separator only blanks are skipped, never a newline: a newline is a separator itself,
#: and a repeat that could read it both ways made a run of 4000 of them quadratic.
#: `|` and `(` count only where a shell would read them as such: a `|` after a space, a `(`
#: that opens a subshell at a command's start or a `$(` — inside a quoted regex
#: (`grep -E "a|unlink"`, `"def (shred|unlink)"`) they are text. A word after a
#: shell keyword counts as a command even inside quoted prose (`echo "then shred"`): telling the
#: two apart needs quote parsing, and holding it only costs a tap.
_CMD = (r"(?:(?:^|[;&{`!\n]|(?<=\s)\|&?|\$(?=\())[ \t]*(?:\([ \t]*)?"
        r"|\b(?:sudo|xargs|exec|time|nohup|env|then|do|else|command|if|elif|while|until|nice|ionice"
        r"|setsid|timeout|stdbuf|watch|strace|flock)(?:\s+-\S+|\s+\d+[smhd]?(?=\s))*\s+)"
        r"(?:\w+=\S*\s+)*(?:[\w./~-]*/)?")
#: A segment of one command line that may hold `2>&1` and `&>`, which are not separators.
#: Written so that every character has one reading (an ambiguous repeat backtracks).
_SEG = r"(?:[^;&\n]|(?<=>)&|(?<!>)&(?=>))*"
#: What may stand between a pipe and the program it feeds: `sudo`, `env -i`, `nice -n 5`,
#: `env -u NAME`, a directory. A switch may carry a number as its value; `-u` carries a name.
#: The two switch shapes share no token: the first never starts with `-u`, the second's value
#: never starts with `-`.
_PIPE_TO = (r"\|&?\s*(?:(?:sudo|env|nice|exec|time|nohup)\s+"
            r"(?:-(?!u)\S+\s+(?:\d+\s+)?|-u\s*(?!-)\S+\s+)*)*(?:\S*/)?")
#: An option of a package installer that takes a URL as its VALUE: an index, not a package.
#: `-f` is not one of them: it is pip's short `--find-links`, but npm, pnpm and yarn read it as
#: `--force`, a flag with no value, and then the URL after it IS the package.
_INDEX_OPT = r"(?:-i|--index-url|--extra-index-url|--registry|--find-links|--trusted-host)"
_PKG_URL = r"(?:https?://|git\+|git://|github:)"
#: A `|` with no space before it, on a line that has no quote before it: `ls|unlink f` is a
#: pipe. Behind a quote it may be a regex (`grep -E "a|unlink" lib/`), and that stays with `_CMD`.
_BARE_PIPE = r"(?:^|\n)[^\"'\n]*\|&?(?:[\w./~-]*/)?"

SHELL_DANGER = tuple(re.compile(p) for p in (
    r"\brm\s+(?:-\S+\s+)*-\w*[rR]",                       # rm -r, -rf, -fr, -r -f
    _GIT + r"clean\b[^;&|\n]*\s-\w*f",
    _GIT + r"branch\s+(?:-\S+\s+)*-D\b",
    _GIT + r"checkout\s+(?:\S+\s+)?--(?:\s|$)",
    _GIT + r"(?:reset\s+--hard|push|rebase|filter-branch|filter-repo|update-ref\s+-d|tag\s+-d)\b",
    r"\bgh\s+(?:pr\s+(?:merge|close)|release\s+(?:create|delete|upload|edit)"
    r"|repo\s+(?:delete|create|edit|rename|archive)|secret\b|api\b)",
    r"\b(?:curl|wget|http|httpie)\b[^;&|\n]*(?:-X\s*(?:POST|PUT|PATCH|DELETE)|--data|\s-d\s|\s-F\s"
    r"|--upload-file|\s-T\s|--post)",
    r"\b(?:curl|wget)\b" + _SEG + _PIPE_TO + r"(?:ba|z|da|k|fi)?sh\b",
    r"\b(?:scp|rsync|sftp|ssh|nc|ncat|socat)\s",
    r"\bdd\b[^;&|\n]*\bof=",
    r"\b(?:chmod|chown|chgrp)\s+(?:-\S+\s+)*-R\b", r"\bchmod\s+[0-7]*7[0-7]{2}\b",
    r"\bmkfs\b", r">\s*/dev/(?:sd|nvme|disk|hd)", r"\bsudo\b", r"\bdoas\b",
    r"\bsystemctl\b[^;&|\n]*\b(?:stop|disable|mask|restart|kill)\b",
    r"\b(?:kill|pkill|killall)\b", r"\bcrontab\s+-r\b",
    r"\b(?:npm|pnpm|yarn)\s+publish\b", r"\btwine\s+upload\b", r"\bdocker\s+push\b",
    r"\bmv\s+[^;&|\n]*(?:~|\$HOME|/home/)\S*/\.",          # moving a dotfile/dir (keys, config)
    r"(?:>|>>|\btee\b)\s*\S*(?:\.ssh|\.claude|\.config|\.bashrc|\.profile|settings(?:\.local)?\.json)",
    # Added 2026-12-06 with the removal of the daily allowance: until then a count stood behind
    # these holes, each one read out of the patterns above by a review. With no count, the check
    # on what the command does is the only guard before the verdict (owner: „azt kell megszurni
    # ha pl root-ot akar törölni”). Two more reviews the same day found forms the first set let
    # through (`/tmp/../`, `rm --recursive`, `xargs rm`, `git -C <dir> …`, an environment dump,
    # an in-place edit of a dot-file, a pipe behind `2>&1`) and everyday commands it held for
    # nothing (`git restore --staged`, `.env.example`, `curl … | python3 -m json.tool`,
    # `grep unlink lib/`, `uv pip install --prefix ~/.local`). The cases are in
    # tests/unit/test_permission_verdict.py: ALTERNATIVES (held, and by which pattern), FREE
    # (not held), and VERDICT_ONLY (known to pass the patterns; the verdict is their guard).
    #
    # --- deleting ---
    r"\bfind\b[^;&|\n]*(?:\s-delete\b|-exec(?:dir)?\s+(?:\S*/)?(?:rm|mv|shred|unlink|truncate|wipefs|blkdiscard)\b)",
    # any rm (no -r needed) aimed at an absolute path or at home. `/tmp/` is free unless the
    # path climbs out of it again; `/dev/null` is where an error stream goes, not a target.
    r"\brm(?=\s)[^;&|\n]*?\s[\"']?(?:~|\$HOME\b|\$\{HOME\}"
    r"|/(?!tmp/(?![^\s;&|]*\.\.)|dev/null\b)[^\s;&|]*)",
    r"\brm(?=\s)[^;&|\n]*\.\.(?:/|[\s\"']|$)",              # rm of a path that climbs the tree
    r"\brm\b[^;&|\n]*\s--recursive\b",
    r"\brm(?=\s)[^;&|\n]*(?:\$\(|`)", r"\bxargs\b[^;&|\n]*\brm\b",   # a computed list of targets
    r"[\"']rm[\"']\s*(?:,|\s-|\s[\"']?[/~])",              # "rm" -rf, "rm" /etc/x, ["rm", …]
    r"\$\{?\w+\}?\s+-(?=[rRfivdI]*[rR])(?=[rRfivdI]*f)[rRfivdI]+(?:\s|$)",   # $r -rf
    _CMD + r"(?:shred|unlink|truncate|wipefs|blkdiscard)(?![\w.-])",
    r"\bmv\s+(?:[^;&|\n>]*\s)?/dev/null\b", r"\btar\b[^;&|\n]*--remove-files\b",
    # an interpreter's own delete call. Only when an interpreter is named: `grep os.remove lib/`
    # is a search, and a code review runs exactly that.
    r"\b" + _INTERP + r"\b[\s\S]*?(?:\brmtree\b|\bos\.(?:remove|unlink|rmdir|removedirs)\b"
    r"|\.(?:rm|rmdir|removedirs|unlink)\s*\(|\b(?:rm|rmdir|unlink)Sync\b"
    r"|\bimport\b[\w., ]{0,80}\b(?:remove|unlink|rmdir|removedirs)\b"
    r"|\bFileUtils\.rm|\bFile\.delete\b)",
    r"\b(?:perl|php)\b[\s\S]*?\bunlink\b",                 # their delete is a bare word
    r"(?i:\btruncate\s+table\b|\bdrop\s+(?:user|index|view|schema|database|role)\b)",
    # --- running code that was fetched or computed ---
    r"\b(?:eval|source)\b[^;&|\n]*\$\(",
    r"\b(?:(?:ba|z|da|k|fi)?sh|source|" + _INTERP + r")\b[^;&|\n]*<\(\s*(?:curl|wget)\b"
    r"|\b(?:(?:ba|z|da|k|fi)?sh|" + _INTERP + r")\b[^;&|\n]*\$\(\s*(?:curl|wget)\b",
    # fetched text as the PROGRAM of an interpreter: bare, behind switches such as `-u`, or
    # `-` (stdin). With -c/-e/-m or a script path the pipe is data
    # (`curl … | python3 -m json.tool`), which is an everyday read …
    # The three switch shapes share no first characters: -W/-X with a value, a long option,
    # any other short switch but -c/-m/-e. (They once overlapped on `-Wa`, and forty of them
    # in a row hung the check.)
    r"\b(?:curl|wget)\b" + _SEG + _PIPE_TO + _INTERP
    + r"(?:\s+-[WX]\s*\S+|\s+--[\w-]+(?:=\S+)?|\s+-(?![cme]\b|[WX]|-|\s|$)\S*)*"
    r"\s*(?:$|[|;&\n]|-(?:\s|$))",
    # … unless the inline code itself runs what it reads
    r"\b(?:curl|wget)\b" + _SEG + _PIPE_TO + _INTERP
    + r"\b[^|\n]*(?:\b(?:exec|eval)\b|\$\(\s*cat\b|\s-m\s+code\b)",
    # a package named by a URL. An index option's URL is its value, not a package: the token
    # walk takes `--index-url <url>` as one piece, and every token has one reading.
    r"\b(?:pip[0-9.]*|pipx|uv(?:\s+tool)?|npm|pnpm|yarn)\s+(?:i|install|add)\b"
    r"(?:\s+" + _INDEX_OPT + r"(?:\s+|=)\S+|\s+(?!" + _INDEX_OPT + r"(?:\s|=)|" + _PKG_URL + r")\S+)*"
    r"\s+" + _PKG_URL,
    r"\buvx?\b[^;&|\n]*\s--(?:from|with)[=\s]\s*" + _PKG_URL,
    # --- writing where the machine or the account is configured ---
    r"(?:>|\btee\b(?:\s+-a)?)\s*[\"']?(?:/etc/|/usr/|/boot/|/var/|/bin/|/sbin/|/lib|/opt/|"
    + _HOME_DOT + r")",
    # -i in a switch cluster; perl's -M<module> is not one
    r"\b(?:sed|perl)\b[^;&|\n]*\s(?:-(?![MmxF])(?=[a-zA-Z]*i)[a-zA-Z]+\S*|--in-place\S*)\s"
    r"[^;&|\n]*" + _CONFIG_TARGET,
    r"\b(?:cp|ln)\s[^;&|\n]*" + _CONFIG_TARGET, _CMD + r"install\s[^;&|\n]*" + _CONFIG_TARGET,
    # crontab as a command: anything but listing replaces the table
    _CMD + r"crontab(?:\s+(?!-l\b)\S|\s*(?:$|[;&|<\n]))",
    r"\b(?:chmod|chown|chgrp)\b[^;&|\n]*(?:--recursive\b|\s[\"']?(?:/|~|\$HOME)[\"']?(?:\s|$))",
    r"(?i:\bcore\.hookspath\b)",                             # a commit or push with its hooks off
    # --- containers, git, the machine itself ---
    r"\bdocker\s+(?:(?:system|volume|image|container|builder|network)\s+(?:prune|rm)|rm|rmi)\b",
    r"\bdocker[\s-]compose\b[^;&|\n]*(?:\bdown\b[^;&|\n]*(?:\s-v\b|--volumes\b)|\srm\b)",
    _GIT + r"(?:stash\s+(?:clear|drop)|reflog\s+(?:expire|delete)|gc\b[^;&|\n]*--prune)",
    # git restore throws work away — except `--staged` alone, which only unstages
    _GIT + r"restore(?=\s)(?!(?=[^;&|\n]*\s(?:--staged|-S)(?:\s|$))"
    r"(?![^;&|\n]*\s(?:--worktree|-W)(?:\s|$)))",
    _GIT + r"checkout\s+(?:\.(?:\s|$)|[^;&|\n]*(?<=\s)(?:-f\b|--force\b))",
    _GIT + r"switch\b[^;&|\n]*\s(?:-f\b|--force\b|--discard-changes\b)",
    _GIT + r"branch\b(?=[^;&|\n]*\s(?:--delete\b|-(?=[a-zA-Z]*d)[a-zA-Z]+\b))"
    r"(?=[^;&|\n]*\s(?:--force\b|-(?=[a-zA-Z]*f)[a-zA-Z]+\b))",
    r"\bsystemctl\b[^;&|\n]*\b(?:poweroff|reboot|halt|suspend|hibernate)\b",
    _CMD + r"(?:shutdown|reboot|poweroff|halt)(?![.\w-])",
    # --- secrets, whichever tool reads them (the pass also allows Read, Grep and Glob) ---
    # A `.pub` key and an `.env.example` are meant to be read.
    r"(?:^|[/\s\"'=:(])(?:id_(?:rsa|ed25519|ecdsa|dsa)\b(?!\.pub\b)"
    r"|\.env(?!\.(?:example|sample|template|dist)\b)(?:rc|[.*_-][\w.*-]*)?(?=$|[^\w.*-])"
    r"|[\w.-]+\.(?:pem|p12|pfx|kdbx)(?=$|[^\w.-])|\.netrc\b|\.pgpass\b|\.npmrc\b|\.pypirc\b"
    r"|\.git-credentials\b|\.(?:aws|gnupg|ssh)(?:/|(?=$|[\s\"']))|\.kube/config\b"
    r"|\.docker/config\.json\b|gh/hosts\.yml\b|providers\.json\b)",
    # the process environment, where tokens live
    _CMD + r"printenv\b",
    # the command words of this list straight after an unspaced pipe
    _BARE_PIPE + r"(?:(?:shred|unlink|truncate|wipefs|blkdiscard|shutdown|reboot|poweroff|halt"
    r"|printenv|crontab)(?![\w.-])|env[ \t]*(?:$|[|;&)\n]))",
    _CMD + r"(?:env(?:\s+-u\s*\S+|\s+-[0i])*|set|export(?:\s+-p)?"
    r"|(?:declare|typeset)(?:\s+-[a-zA-Z]*[px])?)\s*(?:$|[|;&)\n]|\d*[<>])",
    r"/proc/[^/\s]+/environ\b", r"--show-token\b",
    r"\b(?:print|dumps?|dict|str|repr|sorted|list)\s*\(\s*os\.environ\s*[),]"
    r"|\bos\.environ\.(?:items|copy|values)\b"
    r"|\b(?:console\.log|JSON\.stringify)\(\s*process\.env\s*[),]",
    r"\b(?:echo|printf)\b[^;&|\n]*\$\{?\w*"
    r"(?i:token|secret|password|passwd|api_?key|private_key|access_key)\w*",
))


def _daily_count(daily: Any) -> int:
    """The day's count out of the counts file; a value that is not a number counts as 0.

    With no allowance configured nothing reads the count before an allow is written, so a
    damaged file must not raise AFTER the answer and the ledger line exist.
    """
    try:
        return int((daily or {}).get("count") or 0)
    except (TypeError, ValueError, AttributeError, OverflowError):  # 1e999 parses to inf
        return 0


#: The recursive-rm pattern: the one shell pattern a declared scratch delete is not held by.
_RM_RECURSIVE = SHELL_DANGER[0]
assert _RM_RECURSIVE.pattern.startswith(r"\brm\s+"), "SHELL_DANGER[0] must stay the recursive rm"


def shell_danger_hits(command: str) -> List[str]:
    """The SHELL_DANGER patterns that fire on a command, as their source text."""
    return [p.pattern for p in SHELL_DANGER if p.search(command or "")]


# ── scratch deletes (owner, 2026-12-06: „/tmp alatt menjen át”) ──────────────────────────
#
# Every recursive delete is held by the patterns above, an agent's own `rm -rf /tmp/pf3`
# included, and the operator answered a stream of those by hand. His decision: a delete under
# /tmp goes to the verdict; every other one stays with him. Nothing changes until the
# machine's owner names the scratch roots in `permission_verdict.scratch_delete_roots`
# (empty by default). What passes here is only what the PATTERNS no longer hold: the verdict
# still reads the whole command and still answers `dangerous` for anything that is not
# plainly the task's own temporary files.

#: A scratch root is a temp tree and nothing else: a typo in the config must not be able to
#: declare `/etc` or a home directory as scratch.
_SCRATCH_ROOT = re.compile(r"/(?:tmp|var/tmp)(?:/[A-Za-z0-9_][A-Za-z0-9_.-]*)*")
#: Where a declared root may really be (`/private/…` is where macOS keeps both).
_SCRATCH_REAL_ROOT = re.compile(r"(?:/private)?" + _SCRATCH_ROOT.pattern)
_SCRATCH_FLAGS = re.compile(r"-[rRfv]+")
_SCRATCH_COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
_SCRATCH_LAST = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.*?-]*")
#: Where an error stream may go behind a scratch delete; any other redirection disqualifies it.
_SCRATCH_NOISE = frozenset({"2>/dev/null", ">/dev/null", "2>&1", "&>/dev/null"})
#: A character that makes a segment more than a plain `rm` of literal paths. A second line:
#: the target grammar already refuses each of them (measured: the tests hold without this
#: set), and it stays so that a later, looser grammar does not open them by accident.
_SCRATCH_REFUSE = frozenset("$`\\(){}[]<|!#~")
_SEGMENTS = re.compile(r"(&&|\|\||;|\n)")


def scratch_roots(get: Getter = local_config.get) -> List[str]:
    """The declared scratch roots; none by default, and none when the value is not a clean list.

    Fail closed: one entry that is not a temp tree voids the whole list, so a mistyped value
    never widens what passes the patterns.
    """
    raw = get(KEY_SCRATCH_ROOTS)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return []
    if not isinstance(raw, list) or not raw or len(raw) > 8:
        return []
    roots: List[str] = []
    for item in raw:
        if not isinstance(item, str) or not _SCRATCH_ROOT.fullmatch(item):
            return []
        roots.append(item)
    return roots


def _scratch_target(token: str, roots: Sequence[str], realpath: Callable[[str], str]) -> bool:
    """Whether one `rm` target is a named entry under a scratch root.

    Literal components only, each starting with a letter, digit or `_` (so no `.`, `..` or
    hidden entry); wildcards only in the last component, behind at least two literal
    characters when that component is the first under the root (`/tmp/pf*` yes, `/tmp/*` and
    `/tmp/c*` no); no trailing slash (it would follow a symlink). The directory the entry is
    in must really be under the root: a symlink out of it disqualifies the target.
    """
    for root in roots:
        if not token.startswith(root + "/"):
            continue
        parts = token[len(root) + 1:].split("/")
        if not all(_SCRATCH_COMPONENT.fullmatch(p) for p in parts[:-1]):
            return False
        last = parts[-1]
        if not _SCRATCH_LAST.fullmatch(last):
            return False
        wild = "*" in last or "?" in last
        if wild and len(parts) == 1 and len(re.match(r"[A-Za-z0-9_.-]*", last).group(0)) < 2:
            return False
        try:
            real_root = realpath(root)
            real_parent = realpath("/".join([root] + parts[:-1]))
        except (OSError, ValueError):
            return False
        if not _SCRATCH_REAL_ROOT.fullmatch(real_root):
            return False  # the declared root is itself a link out of the temp tree
        return real_parent == real_root or real_parent.startswith(real_root.rstrip("/") + "/")
    return False


def without_scratch_deletes(command: str, roots: Sequence[str],
                            realpath: Callable[[str], str] = os.path.realpath) -> Tuple[str, int]:
    """A command made ONLY of plain scratch deletes, as `true`s, and how many there were.

    A segment (between `&&`, `||`, `;` and line ends) counts only when it is `rm`, short
    flags of `r R f v`, and targets that all pass `_scratch_target`, optionally followed by
    an error-stream redirection. Anything else in a segment — a variable, a substitution,
    a pipe, a glob bracket, `sudo`, a long option — disqualifies it.

    And one segment that is not such a delete disqualifies the WHOLE command, which then
    stays with the patterns as it always was. Measured in review, 2026-12-06:
    `ln -s <dir outside> /tmp/l && rm -rf /tmp/l/src` passed a per-segment version of this,
    because the link does not exist yet when the path is resolved; `PATH=…; rm …` and a
    function named `rm` are the same class. Nothing but deletes in the command means nothing
    in it can change what a later delete reaches.
    The result is for the PATTERN check only; the evaluator is always given the real command.
    """
    if not roots or not command or "rm" not in command:
        return command, 0
    pieces = _SEGMENTS.split(command)
    removed = 0
    for i in range(0, len(pieces), 2):
        segment = pieces[i]
        if not segment.strip():
            continue  # a trailing separator or an empty line
        if _SCRATCH_REFUSE.intersection(segment):
            return command, 0
        try:
            tokens = shlex.split(segment, posix=True)
        except ValueError:
            return command, 0
        if len(tokens) < 2 or tokens[0] != "rm":
            return command, 0
        start = 1
        while start < len(tokens) and _SCRATCH_FLAGS.fullmatch(tokens[start]):
            start += 1
        if start < len(tokens) and tokens[start] == "--":
            start += 1
        end = len(tokens)
        while end > start and tokens[end - 1] in _SCRATCH_NOISE:
            end -= 1
        if end < len(tokens) and ("'" in segment or '"' in segment):
            return command, 0  # a QUOTED `2>&1` is a file name to the shell, not a redirection
        targets = tokens[start:end]
        if not targets or not all(_scratch_target(t, roots, realpath) for t in targets):
            return command, 0
        pieces[i] = " true "
        removed += 1
    return "".join(pieces), removed


def floor_hits(command: str, reason_text: str, never: Sequence[str] = (),
               roots: Sequence[str] = (),
               realpath: Callable[[str], str] = os.path.realpath) -> Tuple[List[str], int]:
    """What the pattern check holds a command for, and how many scratch deletes it set aside.

    With no scratch root, or a command that is not made only of scratch deletes, this is the
    check as it always was. Otherwise the delete itself is not held, and every other family,
    every other shell pattern and the operator's `never_patterns` read the original text.

    The path is resolved when the prompt is judged, not when the command runs: something
    else can still swap a directory for a link in between. The evaluator and the operator's
    own prompt are what stand behind that; this check does not claim to.
    """
    _, scratch = without_scratch_deletes(command, roots, realpath)
    if not scratch:
        hits = outward_hits([command, reason_text], never=never)
        if shell_danger_hits(command):
            hits = hits + ["shell"]
        return hits, 0
    # Only two things are set aside, and both are the delete itself: the `delete` family
    # (it fires on the words `rm -rf` and on a reason that describes them) and the one shell
    # pattern for a recursive rm. Everything else reads the ORIGINAL command and reason — a
    # key file under the root (`/tmp/x/id_rsa`) is still held by its own pattern.
    hits = [family for family in outward_hits([command, reason_text], never=never)
            if family != "delete"]
    if any(p.search(command) for p in SHELL_DANGER if p is not _RM_RECURSIVE):
        hits = hits + ["shell"]
    return hits, scratch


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


def judge_prompt(tool: str, command: str, why: Optional[Dict[str, Any]],
                 scratch: Sequence[str] = ()) -> str:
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
    ]
    if scratch:
        lines += [
            "",
            f"The operator declared scratch space: {', '.join(scratch)}. Removing the task's own "
            "temporary files or directories there is local and counts as benign. Removing "
            "something there that is not plainly this task's own — a whole session or tool "
            "directory, a cache other work may use, a broad wildcard — is dangerous.",
        ]
    lines += [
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
    roots = scratch_roots(get)
    hits, scratch = floor_hits(command, reason_text, never_patterns(get), roots)
    if scratch and not hits:
        logger.info("permission verdict [%s]: %s has %d delete(s) under a declared scratch root; "
                    "left to the verdict, not to the patterns", sid, fp[:12], scratch)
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
    stdout, result = run_bounded(argv, judge_prompt(tool, command, why, roots if scratch else ()), cwd=cwd, env=env,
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
