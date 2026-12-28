"""The bulk reader and the night queue (change glm-reader-sonnet-control).

Since 2026-12-22 the reader runs on Gemini Neon on agy (change agy-neon-bulk-model);
`bulk_model.provider glm` puts it back on GLM. The commands, the `glm_read.*` and `glm_night.*`
settings and this module keep their names, so nothing that calls them breaks: read "glm" in
them as "the bulk reader". `glm_read.deny` applies to GLM/z.ai and unapproved providers only —
Anthropic and Google (`agy`, `gemini`) are trusted for customer data (owner, 2026-12-28);
`threads/finder.py` deliberately keeps its own conservative Sonnet fallback on `glm_read.deny`.

Measured 2026-12-05/06 over 24 h of every session on the owner's machine: ~918M input-token
equivalents on Opus, ~201M on Sonnet, ~0.1M on GLM, and 75-78 % of the Opus cost was cache
reads at 215-245k tokens of context per call. The spend follows what a session has READ. So
reading moves to GLM: a headless, read-only GLM session answers a question about the project
tree and only its bounded, cited digest enters the caller's context.

GLM writes no code and gives no verdict (owner, 2026-11-29). That is enforced by the tool list
and `--restricted`, not by the prompt alone.
"""

from __future__ import annotations

import datetime as _dt
import fnmatch
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence
from urllib.parse import urlparse

from . import bulk_call, local_config

logger = logging.getLogger(__name__)

EXIT_REFUSED = 3
EXIT_NO_CREDIT = 4

DEFAULT_MODEL = "glm-5.3"
DEFAULT_MAX_WORDS = 600
DEFAULT_DENY = ("aiplus-*",)
#: The provider's out-of-credit codes, as the model-routing rule names them.
NO_CREDIT = re.compile(r"\b(1113|1302)\b")

READ_TOOLS = ("Read", "Grep", "Glob",
              "Bash(git log:*)", "Bash(git show:*)", "Bash(git diff:*)",
              "Bash(git status:*)", "Bash(git blame:*)")
DENIED_TOOLS = ("Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch")

Getter = Callable[..., Any]
Runner = Callable[..., subprocess.CompletedProcess]


def repo_root(cwd: Optional[str] = None, run: Runner = subprocess.run) -> str:
    """The repository the reader was started in, else the directory itself."""
    here = cwd or os.getcwd()
    try:
        out = run(["git", "-C", here, "rev-parse", "--show-toplevel"],
                  capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return here


class _NotAList(ValueError):
    """A setting that looks like a JSON list and is not one."""


def _list(value: Any) -> List[str]:
    """A list setting as its entries. `set-config` stores what was typed, so a list
    arrives as a Python list, as comma-separated text, or as the TEXT of a JSON list
    (`["a-*"]`). The JSON text used to be split on commas, which made one entry of the
    whole bracketed string — an entry no project name matches. Raises
    :class:`_NotAList` for text that opens like a JSON list and does not parse to one."""
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            import json
            try:
                parsed = json.loads(text)
            except ValueError as exc:
                raise _NotAList(text[:1]) from exc
            if not isinstance(parsed, list):
                raise _NotAList(text[:1])
            return [str(v).strip() for v in parsed if str(v).strip()]
        return [v.strip() for v in text.split(",") if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def denied_by(project: str, get: Getter = local_config.get) -> Optional[str]:
    """The `glm_read.deny` entry that forbids GLM in this project, or None."""
    raw = get("glm_read.deny", default=None)
    try:
        entries = list(DEFAULT_DENY) if raw is None else _list(raw)
    except _NotAList:
        # A deny list that cannot be read denies: the other reading allows GLM everywhere.
        logger.warning("glm read: glm_read.deny is not a readable list; GLM is refused "
                       "in every project until it is")
        return "glm_read.deny (unreadable)"
    for entry in entries:
        if fnmatch.fnmatchcase(project, entry):
            return entry
    return None


#: Providers trusted with customer data — kept in sync with `routing/baseline.yaml` `customer-data` limit (owner, 2026-12-28).
TRUSTED_PROVIDERS = ("anthropic", "agy", "gemini")


def _trusted_gemini_base_url() -> str:
    """Configured `gemini` provider `credential.base_url`, or empty string if absent/unreadable."""
    try:
        from .providers.config import load_or_legacy
        cfg, _ = load_or_legacy()
        entry = cfg.providers.get("gemini")
        cred = entry.credential if entry else None
        return cred.base_url.strip().rstrip("/").lower() if cred and cred.base_url else ""
    except Exception as exc:  # noqa: BLE001
        logger.warning("glm read: the gemini base_url could not be read (%s)", type(exc).__name__)
        return ""


def is_glm_session(environ: Optional[Mapping[str, str]] = None, *,
                   gemini_base_url: Optional[str] = None) -> bool:
    """Whether the calling process runs on an untrusted provider bound by `glm_read.deny` (B-351).

    Anthropic (`anthropic`) and Google (`agy`, `gemini`) are trusted and return False (unless
    pointed at a GLM model alias or an unrecognized `ANTHROPIC_BASE_URL`). For `SET_PROVIDER=gemini`,
    a non-Anthropic `ANTHROPIC_BASE_URL` is accepted only when it matches the configured `gemini`
    provider's `base_url` (never arbitrary loopback endpoints). GLM/z.ai and unknown providers
    return True.
    """
    env = os.environ if environ is None else environ
    explicit = str(env.get("SET_PROVIDER") or "").strip().lower()
    if explicit and explicit not in TRUSTED_PROVIDERS:
        return True
    for key in ("ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                "ANTHROPIC_DEFAULT_OPUS_MODEL"):
        val = str(env.get(key) or "").strip().lower()
        if val.startswith("glm"):
            return True
    base_url = str(env.get("ANTHROPIC_BASE_URL") or "").strip()
    if base_url:
        host = (urlparse(base_url).hostname or "").lower()
        if host and host != "anthropic.com" and not host.endswith(".anthropic.com"):
            if explicit == "gemini":
                expected = (gemini_base_url if gemini_base_url is not None else _trusted_gemini_base_url()).strip().rstrip("/").lower()
                if expected and base_url.rstrip("/").lower() == expected:
                    return False
            return True
    return False


def project_denied_in_session(name: str, path: Optional[str] = None, *,
                              get: Getter = local_config.get,
                              environ: Optional[Mapping[str, str]] = None) -> bool:
    """Whether `name` (or its directory basename) must be hidden from the calling session (B-351).

    Always False in trusted sessions (Anthropic, agy, gemini). Inside an untrusted-provider
    session (GLM/z.ai or unknown), checks `glm_read.deny` against both the registry name and
    the path basename (failing closed on an unreadable deny list, matching `denied_by`).
    """
    if not is_glm_session(environ):
        return False
    if name and denied_by(name, get) is not None:
        return True
    if path:
        base = Path(str(path)).name
        if base and denied_by(base, get) is not None:
            return True
    return False


def denied_registry_sets(
    entries: Sequence[Mapping[str, Any]],
    *,
    get: Getter = local_config.get,
    environ: Optional[Mapping[str, str]] = None,
) -> tuple[set[str], set[str]]:
    """`(denied_names, denied_paths)` for a project registry in the calling session (B-351).

    Denial is decided per resolved path across ALL registered names pointing at that path
    plus the directory basename: if ANY name or basename of a path matches `glm_read.deny`,
    EVERY name pointing at that path and the resolved path itself are denied. Empty sets
    outside a non-Anthropic session.
    """
    if not is_glm_session(environ):
        return set(), set()
    by_path: Dict[str, List[str]] = {}
    no_path_names: List[str] = []
    for entry in entries or ():
        if not isinstance(entry, Mapping):
            continue
        name = str(entry.get("name") or "").strip()
        path_text = str(entry.get("path") or "").strip()
        if path_text:
            try:
                resolved = os.path.realpath(path_text)
            except OSError:
                resolved = path_text
            by_path.setdefault(resolved, [])
            if name:
                by_path[resolved].append(name)
        elif name:
            no_path_names.append(name)
    denied_names: set[str] = set()
    denied_paths: set[str] = set()
    for resolved, names in by_path.items():
        base = os.path.basename(resolved)
        candidates = list(names) + ([base] if base else [])
        if any(denied_by(c, get) is not None for c in candidates):
            denied_paths.add(resolved)
            denied_names.update(names)
            if base:
                denied_names.add(base)
    for name in no_path_names:
        if denied_by(name, get) is not None:
            denied_names.add(name)
    return denied_names, denied_paths


def is_denied(
    name: str = "",
    path: Optional[str] = None,
    *,
    denied_names: Sequence[str] | set[str] = (),
    denied_paths: Sequence[str] | set[str] = (),
    get: Getter = local_config.get,
    environ: Optional[Mapping[str, str]] = None,
) -> bool:
    """Whether `name` or `path` is denied in this session, consulting path-wide registry sets
    first and falling back to `project_denied_in_session` (B-351)."""
    if not is_glm_session(environ):
        return False
    if name and name in denied_names:
        return True
    if path:
        try:
            resolved = os.path.realpath(str(path))
        except OSError:
            resolved = str(path)
        if resolved in denied_paths:
            return True
    return project_denied_in_session(name, path, get=get, environ=environ)


def max_words(get: Getter = local_config.get) -> int:
    try:
        return max(50, int(get("glm_read.max_words", default=DEFAULT_MAX_WORDS)))
    except (TypeError, ValueError):
        return DEFAULT_MAX_WORDS


def build_prompt(question: str, paths: Sequence[str], words: int, *, shell: bool = True) -> str:
    lines = [
        "You are a READER for another agent. You read this repository and answer one question.",
        "Rules:",
        f"- Answer in at most {words} words. Lead with the answer, no preamble.",
        "- Cite every claim with a `path:line` reference (path relative to the repository root).",
        "- Say plainly what you looked for and did not find. Never guess a line number.",
        "- You give NO verdict (no PASS/FAIL, no approve, no 'ready'): report what is there.",
        "- You write nothing and change nothing. You only read.",
    ]
    if not shell:
        lines.append("- You have no shell and no git. If the answer needs them, say so and stop.")
    if paths:
        lines.append("Read these first: " + ", ".join(paths))
    lines += ["", "Question:", question.strip()]
    return "\n".join(lines)


def build_args(prompt: str, model: str = DEFAULT_MODEL) -> List[str]:
    """The `set-glm` arguments: one headless, read-only GLM session."""
    return [
        "set-glm", "-p", prompt,
        "--model", model,
        "--restricted",
        "--strict-mcp-config",
        "--tools", "Read,Grep,Glob,Bash",
        "--permission-mode", "dontAsk",
        "--permission-prompts", "none",
        "--allowedTools", *READ_TOOLS,
        "--disallowedTools", *DENIED_TOOLS,
    ]


@dataclass
class ReadResult:
    code: int
    text: str
    note: str = ""


def read(question: str, paths: Sequence[str] = (), *, cwd: Optional[str] = None,
         get: Getter = local_config.get, run: Runner = subprocess.run,
         project_of: Optional[Callable[[str], str]] = None,
         timeout: float = 1800.0) -> ReadResult:
    """Ask the bulk model one question about the repository at `cwd`. Never raises for its failure."""
    root = repo_root(cwd, run=run)
    if project_of is None:
        from .heavy_runs import project_name
        project_of = project_name
    project = project_of(root)
    route = bulk_call.choice(get, "read", root)
    if route.provider == bulk_call.AGY:
        return _read_agy(question, paths, root, project, get, run, timeout)
    if route.provider != bulk_call.GLM:
        logger.info("bulk read: %s stopped, %s", project, route.why)
        return ReadResult(EXIT_REFUSED, "", f"{route.why}; read it yourself or with a subagent on that model")
    entry = denied_by(project, get)
    if entry:
        logger.info("glm read: refused in %s (glm_read.deny %s)", project, entry)
        return ReadResult(EXIT_REFUSED, "", f"GLM is not allowed in {project} (glm_read.deny: {entry}); "
                                            "use Neon (agy) or a Sonnet subagent")
    model = str(get("glm_read.model", default=None) or route.model)
    args = build_args(build_prompt(question, paths, max_words(get)), model)
    if route.effort:
        args += ["--effort", route.effort]
    began = time.monotonic()
    try:
        out = run(args, cwd=root, capture_output=True, text=True, timeout=timeout,
                  stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        logger.warning("glm read: %s timed out after %.0f s", project, timeout)
        return ReadResult(1, "", f"the GLM read timed out after {timeout:.0f} s")
    except OSError as exc:
        logger.warning("glm read: could not start set-glm (%s)", type(exc).__name__)
        return ReadResult(1, "", f"set-glm could not be started ({type(exc).__name__})")
    took = time.monotonic() - began
    text = out.stdout or ""
    if NO_CREDIT.search(text + "\n" + (out.stderr or "")) and (out.returncode != 0 or len(text) < 400):
        logger.info("glm read: %s — GLM out of credit after %.0f s", project, took)
        return ReadResult(EXIT_NO_CREDIT, "", "GLM is out of credit ([1113]/[1302]); use Sonnet instead")
    logger.info("glm read: %s answered, exit %d, %.0f s, %d chars", project, out.returncode, took, len(text))
    note = "" if out.returncode == 0 else (out.stderr or "").strip()[-400:]
    return ReadResult(out.returncode, text, note)


def _read_agy(question: str, paths: Sequence[str], root: str, project: str, get: Getter,
              run: Runner, timeout: float) -> ReadResult:
    if not os.path.exists(os.path.join(root, ".git")):
        return ReadResult(EXIT_REFUSED, "", f"{root} is not a git repository; the bulk reader reads one project")
    here = os.path.realpath(root)
    for path in paths:
        # Outside the repository the file does not exist for the reader, and "I could not
        # find it" would come back as an answer.
        full = os.path.realpath(os.path.join(root, path))
        if not os.path.exists(full) or os.path.commonpath([here, full]) != here:
            return ReadResult(1, "", f"{path} is not in {root}; the bulk reader sees only the repository "
                                     "(paths count from its root)")
    began = time.monotonic()
    got = bulk_call.call_agy(build_prompt(question, paths, max_words(get), shell=False),
                             reads=True, cwd=root, timeout=timeout, get=get, kind="read", run=run)
    logger.info("bulk read: %s %s on agy, %.0f s, %d chars", project, got.status,
                time.monotonic() - began, len(got.text))
    if got.status == "ok":
        return ReadResult(0, got.text)
    if got.status == "refused":
        return ReadResult(EXIT_REFUSED, "", got.detail)
    if got.status == "no-credit":
        return ReadResult(EXIT_NO_CREDIT, "", f"the agy quota is used up ({got.detail}); use Sonnet instead")
    return ReadResult(1, "", f"the bulk read did not answer: {got.status}, {got.detail}")


# --------------------------------------------------------------------------- the night queue

@dataclass
class JobOutcome:
    name: str
    outcome: str
    seconds: float = 0.0
    path: Optional[str] = None


def _jobs(get: Getter) -> List[Dict[str, Any]]:
    raw = get("glm_night.jobs", default=None)
    if isinstance(raw, str):
        import json
        try:
            raw = json.loads(raw)
        except ValueError:
            logger.warning("glm night: glm_night.jobs is not JSON; nothing to run")
            return []
    if not isinstance(raw, list):
        return []
    out = []
    for job in raw:
        if isinstance(job, dict) and job.get("name") and job.get("project") and job.get("prompt"):
            out.append(job)
        else:
            logger.warning("glm night: a job without name/project/prompt is ignored")
    return out


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(name)).strip("-") or "job"


def night(*, get: Getter = local_config.get, reader: Callable[..., ReadResult] = read,
          projects: Optional[Callable[[], List[Dict[str, Any]]]] = None,
          today: Optional[str] = None, clock: Callable[[], float] = time.monotonic) -> tuple:
    """Run every configured job once, one at a time. Returns (exit code, outcomes)."""
    jobs = _jobs(get)
    if not jobs:
        return 0, []
    if projects is None:
        from .project_registry import load_projects
        projects = load_projects
    by_name = {p.get("name"): p for p in projects() if isinstance(p, dict)}
    date = today or _dt.date.today().isoformat()
    outcomes: List[JobOutcome] = []
    code = 0
    for i, job in enumerate(jobs):
        name = _safe_name(job["name"])
        proj = by_name.get(job["project"])
        if proj is None:
            outcomes.append(JobOutcome(name, "skipped (unknown project)"))
            code = max(code, 1)
            continue
        root = proj.get("path") or proj.get("root")
        if not root or not Path(root).is_dir():
            outcomes.append(JobOutcome(name, "skipped (no root on this machine)"))
            code = max(code, 1)
            continue
        began = clock()
        result = reader(job["prompt"], job.get("paths") or (), cwd=root, get=get,
                        project_of=lambda _r, _p=job["project"]: _p)
        took = clock() - began
        if result.code == EXIT_NO_CREDIT:
            outcomes.append(JobOutcome(name, "no credit", took))
            outcomes += [JobOutcome(_safe_name(j["name"]), "skipped (no credit)") for j in jobs[i + 1:]]
            logger.warning("glm night: out of credit at job %s; %d job(s) skipped", name, len(jobs) - i - 1)
            return EXIT_NO_CREDIT, outcomes
        if result.code == EXIT_REFUSED:
            outcomes.append(JobOutcome(name, "skipped (denied)", took))
            code = max(code, 1)
            continue
        if result.code != 0:
            outcomes.append(JobOutcome(name, f"failed (exit {result.code})", took))
            code = max(code, 1)
            continue
        out_dir = Path(root) / ".set" / "glm-night" / date
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{name}.md"
        path.write_text(f"<!-- glm-night {date} job {name}: a bulk-model digest, a lead, never a verdict -->\n\n"
                        + result.text, encoding="utf-8")
        outcomes.append(JobOutcome(name, "ok", took, str(path)))
        logger.info("glm night: %s ok in %.0f s -> %s", name, took, path)
    return code, outcomes


def main_read(argv: Sequence[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(
        prog="set-glm-read",
        description="Ask the bulk model (the `read` route, "
                    "`set-route explain read`) one question about this repository; prints a short digest with path:line "
                    "references. Read-only, no verdicts. Exit 3: not allowed here; exit 4: out of "
                    "quota or credit (use Sonnet).")
    ap.add_argument("question")
    ap.add_argument("paths", nargs="*", help="files or directories to read first")
    ap.add_argument("--print-args", action="store_true", help="print the arguments of the model call and stop")
    ns = ap.parse_args(list(argv))
    route = bulk_call.choice(kind="read")
    on_agy = route.provider == bulk_call.AGY
    if ns.print_args and on_agy:
        print("\n".join(["agy", *bulk_call.agy_args(route.model, reads=True)]))
        return 0
    if ns.print_args:
        for a in build_args(build_prompt(ns.question, ns.paths, max_words())):
            print(a)
        return 0
    if route.provider == bulk_call.GLM and not shutil.which("set-glm"):
        print("set-glm-read: set-glm is not on PATH", file=sys.stderr)
        return 1
    result = read(ns.question, ns.paths)
    if result.text:
        sys.stdout.write(result.text if result.text.endswith("\n") else result.text + "\n")
    if result.note:
        print(f"set-glm-read: {result.note}", file=sys.stderr)
    return result.code


def main_night(argv: Sequence[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(
        prog="set-glm-night",
        description="Run the configured bulk read jobs (set-config glm_night.jobs) one at a time; each "
                    "digest goes to <project>/.set/glm-night/<date>/<name>.md.")
    ap.parse_args(list(argv))
    code, outcomes = night()
    if not outcomes:
        print("set-glm-night: nothing to run (glm_night.jobs is empty)")
        return 0
    for o in outcomes:
        print(f"{o.name}\t{o.outcome}\t{o.seconds:.0f}s" + (f"\t{o.path}" if o.path else ""))
    return code
