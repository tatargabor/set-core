"""One headless call to the bulk model: the cheap reader every background job uses.

Owner, 2026-12-22: „GLM helyett legyen alap beállítás az agy/neon". The bulk reader, the
commit reviewer, the watchdog triage and the thread finder went to GLM through `set-glm`;
they now go to Gemini Neon through `set-agy` unless the `bulk` or `read` route names another model (`set-route show`).

Two walls, both measured on 2026-12-22 with `gemini-4-neon-high`/`-medium`:

* **A namespace (bwrap).** The process sees the system's programs, one read-only folder and an
  empty home that exists only in memory. Without it the same call read files of other projects
  by absolute path, loaded the machine's global instructions, ran the fleet's session hooks and
  left the conversation on disk under `~/.gemini`. The deny list cannot do this: deny outranks
  allow, so "only this folder" cannot be written in it.
* **agy's deny list.** `agy` has no `--tools` flag, and `--sandbox` alone let it write into the
  workspace. The list refuses writing, the shell, MCP and the network, and reading the folder
  that holds the login.

Where bwrap or agy is not available the call does not run: it reports `missing`.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from . import local_config

logger = logging.getLogger(__name__)

AGY = "agy"
GLM = "glm"
DEFAULT_AGY_MODEL = "gemini-4-neon-high"

#: Everything that changes something or leaves the machine.
DENY_ACTIONS = ("write_file(*)", "command(*)", "mcp(*)",
                "read_url(*)", "execute_url(*)", "download_url(*)")
DENY_READING = ("read_file(*)",)

#: Quota errors as Google's APIs word them. NOT measured on `agy` itself (the quota was not
#: exhausted when this was written), so it is only consulted when the call failed.
NO_QUOTA = re.compile(r"RESOURCE_EXHAUSTED|\bquota\b|rate.?limit|\b429\b", re.I)

#: `agy` cuts a longer message and says so only to the model: measured 2026-12-22, 200 078
#: bytes arrived as about 191 600 with "<truncated 8493 bytes>" at the end. A cut diff or
#: digest would read as a complete one, so a longer prompt is refused here instead.
MAX_PROMPT_BYTES = 180_000

#: `agy` renders a reference as a markdown link to an absolute file:// address.
_FILE_LINK = re.compile(r"\[([^\]\n]+)\]\(file://[^)\n]*\)")

Getter = Callable[..., Any]
Runner = Callable[..., subprocess.CompletedProcess]


@dataclass
class BulkResult:
    """`status`: ok | failed | timeout | no-credit | missing | too-large | refused. `detail` is for a person."""
    status: str
    text: str = ""
    detail: str = ""


@dataclass
class Choice:
    """The route of a kind as far as a background caller can follow it: `provider` is agy, glm, or empty with `why`."""
    provider: str
    model: str = ""
    why: str = ""
    later: str = ""


def choice(get: Getter = local_config.get, kind: str = "bulk") -> Choice:
    """What the `kind`'s route says here. These callers can run agy (confined) and GLM; a route that names another
    provider is a decision, not a fault, so they stop and say it instead of going to a model it does not list."""
    from . import routing
    from .providers.errors import ProviderError
    project, root = routing.place(None)
    try:
        route = routing.resolve(kind, project, root, get=get)
    except (routing.RoutingError, ProviderError) as exc:
        logger.warning("bulk model: no route for %s (%s)", kind, exc)
        return Choice("", why=f"no route for {kind}: {exc}")
    later = route.later[0].text if route.later else ""
    if route.chosen.provider not in (AGY, GLM):
        return Choice("", why=f"the {kind} route is {route.chosen.text} on this machine; use that model for it", later=later)
    return Choice(route.chosen.provider, route.chosen.model, later=later)


def provider(get: Getter = local_config.get, kind: str = "bulk") -> str:
    """Which caller to use. A route neither can follow answers agy: `call_agy` refuses there and says why."""
    return choice(get, kind).provider or AGY


def agy_model(get: Getter = local_config.get, kind: str = "bulk") -> str:
    found = choice(get, kind)
    return found.model if found.provider == AGY else DEFAULT_AGY_MODEL


def agy_args(model: str, *, reads: bool, home: Optional[Path] = None) -> List[str]:
    """agy's own arguments; the prompt goes on stdin, so its size has no argv limit."""
    login = _login_dir(home or Path.home())
    deny = ([f"read_file({login})"] if reads else list(DENY_READING)) + list(DENY_ACTIONS)
    return ["--no-server", "--input-format", "stream-json", "--output-format", "stream-json",
            "--disable-slash-commands", "--model", model,
            "--settings", json.dumps({"permissions": {"deny": deny}})]


def _login_dir(home: Path) -> Path:
    return home / ".gemini" / "antigravity-cli"


#: What a name lookup and a TLS connection need, and nothing else of /etc.
_ETC = ("ssl", "ca-certificates", "pki", "resolv.conf", "hosts", "nsswitch.conf", "localtime", "ld.so.cache")
_EMPTY = "/work"
BARE_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}


def confined(bwrap: str, binary: str, folder: Optional[str], *, home: Optional[Path] = None,
             env: Optional[Dict[str, str]] = None) -> List[str]:
    """The bwrap prefix: `folder` read-only (or an empty one), a home in memory, a clean
    environment. The login is there because agy needs it; the deny list keeps the model off it."""
    home = home or Path.home()
    login = _login_dir(home)
    args = [bwrap, "--die-with-parent", "--unshare-pid", "--unshare-ipc", "--new-session",
            "--ro-bind", "/usr", "/usr"]
    for name in ("bin", "lib", "lib64"):
        args += (["--symlink", f"usr/{name}", f"/{name}"] if os.path.islink(f"/{name}")
                 else ["--ro-bind-try", f"/{name}", f"/{name}"])
    for name in _ETC:
        args += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    args += ["--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--tmpfs", "/run",
             "--ro-bind-try", "/run/systemd/resolve", "/run/systemd/resolve",
             "--tmpfs", str(home), "--dir", str(login)]
    for name in ("antigravity-oauth-token", "installation_id"):
        args += ["--ro-bind-try", str(login / name), str(login / name)]
    args += ["--ro-bind", os.path.realpath(binary), "/opt/agy"]
    args += ["--ro-bind", folder, folder, "--chdir", folder] if folder else ["--dir", _EMPTY, "--chdir", _EMPTY]
    args.append("--clearenv")
    for key, value in {**(env or {}), "HOME": str(home), **BARE_ENV}.items():
        args += ["--setenv", key, value]
    return [*args, "/opt/agy"]


def _plan(model: str) -> Any:
    """The provider's own answer for this model: catalogue check, wire name, environment."""
    from .providers import resolve
    from .providers.config import load_or_legacy
    cfg, _notice = load_or_legacy()
    return resolve(provider=AGY, model=model, config=cfg)


def _answer(stdout: str) -> Optional[Dict[str, Any]]:
    """The terminal `result` event, or None."""
    for raw in reversed((stdout or "").splitlines()):
        raw = raw.strip()
        if not raw.startswith("{"):
            continue
        try:
            event = json.loads(raw)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "result" and isinstance(event.get("result"), dict):
            return event["result"]
    return None


def _find(name: str) -> Optional[str]:
    """On PATH, or where agy installs itself: a systemd timer's PATH may hold neither."""
    local = Path.home() / ".local" / "bin" / name
    return shutil.which(name) or (str(local) if os.access(local, os.X_OK) else None)


def call_agy(prompt: str, *, reads: bool, timeout: float, cwd: Optional[str] = None,
             model: Optional[str] = None, get: Getter = local_config.get, kind: str = "bulk",
             run: Runner = subprocess.run) -> BulkResult:
    """Ask the bulk model once. `reads=False` leaves it no tool and an empty folder;
    `reads=True` needs `cwd`, the one folder it may read. Never raises for the call's failure."""
    if reads and not cwd:
        raise ValueError("a reading call needs the folder it reads")
    size = len(prompt.encode("utf-8"))
    if size > MAX_PROMPT_BYTES:
        return BulkResult("too-large", "", f"the prompt is {size} bytes; agy cuts one above {MAX_PROMPT_BYTES}")
    later = ""
    if model is None:
        found = choice(get, kind)
        if found.provider != AGY:
            return BulkResult("missing", "", found.why or f"the {kind} route is {found.provider}/{found.model}")
        model, later = found.model, found.later
    try:
        plan = _plan(model)
    except Exception as exc:                    # noqa: BLE001 — provider refused
        return BulkResult("missing", "", f"the agy provider is not usable ({type(exc).__name__})")
    bwrap, binary = _find("bwrap"), _find(plan.binary)
    if not bwrap or not binary:
        return BulkResult("missing", "", f"{'bwrap' if not bwrap else plan.binary} is not installed here; "
                                         f"agy runs confined or not at all (`set-route set {kind} …` names another model)")
    folder = os.path.realpath(cwd) if reads and cwd else None
    if folder and Path(os.path.realpath(Path.home())).is_relative_to(folder):
        # Mounted, it would cover the empty home with the real one: every project, every key.
        return BulkResult("refused", "", f"{folder} holds the whole home folder, not one project")
    args = [*confined(bwrap, binary, folder, env=dict(plan.env)),
            *agy_args(plan.model_ids.get(plan.model, plan.model), reads=reads)]
    wire = json.dumps({"event": "user", "message": {"content": prompt}}, ensure_ascii=False) + "\n"
    try:
        # bwrap itself is process 1 inside: `--clearenv` cleans its child, and what bwrap was
        # started with stays readable in /proc/1/environ. So it is started with nothing.
        out = run(args, input=wire, capture_output=True, text=True, timeout=timeout, env=dict(BARE_ENV))
    except subprocess.TimeoutExpired:
        return BulkResult("timeout", "", f"no answer within {timeout:.0f} s")
    except OSError as exc:
        return BulkResult("missing", "", f"agy could not be started ({type(exc).__name__})")
    result = _answer(out.stdout)
    text = result.get("response") if result else None
    if out.returncode == 0 and result and result.get("status") == "SUCCESS" and isinstance(text, str) and text.strip():
        return BulkResult("ok", _FILE_LINK.sub(r"\1", text))
    if result is None and "bwrap:" in (out.stderr or ""):
        return BulkResult("missing", "", "bwrap could not build the namespace on this machine")
    # The model's own words are not an error report: an answer may talk about quota.
    said = (out.stderr or "") + "\n" + json.dumps({k: v for k, v in (result or {}).items() if k == "status" or "error" in k})
    status = "no-credit" if NO_QUOTA.search(said) else "failed"
    said_next = f"; next on this route: {later}" if later and status == "no-credit" else ""
    return BulkResult(status, "", f"agy exit {out.returncode}, status {(result or {}).get('status')}{said_next}")
