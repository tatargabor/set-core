"""Reading and writing the routing layers.

Strongest first: the machine file's section for the project, the project's committed file, the machine file, the
shipped baseline. Settings that existed before this package (`bulk_model.*`, a project's choice in `providers.json`)
are read as a layer just below the file that replaces them, so nothing the owner set stops working.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import yaml

from .. import local_config
from .errors import RoutingError

logger = logging.getLogger(__name__)

BASELINE = Path(__file__).with_name("baseline.yaml")
FILE_NAME = "routing.yaml"

SHIPPED = "baseline"
MACHINE = "machine"
PROJECT = "project"
MACHINE_PROJECT = "machine, this project"
OLDER = "older setting"


@dataclass(frozen=True)
class Kind:
    use: Optional[Tuple[str, ...]] = None
    purpose: Optional[str] = None
    duties: Tuple[str, ...] = ()


@dataclass(frozen=True)
class Limit:
    only: Tuple[str, ...]
    reason: Optional[str] = None


@dataclass(frozen=True)
class Layer:
    name: str
    source: str
    kinds: Dict[str, Kind] = field(default_factory=dict)
    limits: Dict[str, Limit] = field(default_factory=dict)


def machine_file() -> Path:
    return local_config.config_dir() / FILE_NAME


def project_file(root: "str | os.PathLike[str]") -> Path:
    return Path(root) / ".claude" / FILE_NAME


def _strings(value: Any, where: str) -> Tuple[str, ...]:
    if not isinstance(value, list) or not value or not all(isinstance(v, str) and v.strip() for v in value):
        raise RoutingError(f"{where}: expected a non-empty list of texts")
    return tuple(v.strip() for v in value)


def _mapping(value: Any, where: str) -> Dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise RoutingError(f"{where}: expected a mapping")
    return value


def _known(entry: Dict[str, Any], allowed: Tuple[str, ...], where: str) -> None:
    unknown = sorted(set(entry) - set(allowed))
    if unknown:
        raise RoutingError(f"{where}: unknown key {unknown[0]!r}; known: {', '.join(allowed)}")


def _section(raw: Dict[str, Any], where: str) -> Tuple[Dict[str, Kind], Dict[str, Limit]]:
    kinds, limits = {}, {}
    for name, body in _mapping(raw.get("kinds"), f"{where}: kinds").items():
        at = f"{where}: kinds.{name}"
        entry = _mapping(body, at)
        _known(entry, ("use", "for", "duties"), at)
        purpose = entry.get("for")
        if purpose is not None and not isinstance(purpose, str):
            raise RoutingError(f"{at}.for: expected a text")
        kinds[name] = Kind(use=_strings(entry["use"], f"{at}.use") if "use" in entry else None, purpose=purpose,
                           duties=_strings(entry["duties"], f"{at}.duties") if "duties" in entry else ())
    for name, body in _mapping(raw.get("limits"), f"{where}: limits").items():
        at = f"{where}: limits.{name}"
        entry = _mapping(body, at)
        _known(entry, ("only", "reason"), at)
        reason = entry.get("reason")
        if reason is not None and (not isinstance(reason, str) or not reason.strip()):
            raise RoutingError(f"{at}.reason: expected a text")
        limits[name] = Limit(only=_strings(entry.get("only"), f"{at}.only"), reason=reason)
    return kinds, limits


class _Strict(yaml.SafeLoader):
    """SafeLoader that refuses a key written twice: YAML keeps the last one, and the first block - a limit, say - would
    be gone without a word."""


def _no_twins(loader: _Strict, node: yaml.MappingNode, deep: bool = False) -> Dict[Any, Any]:
    seen = set()
    for key, _ in node.value:
        if key.value in seen:
            raise yaml.constructor.ConstructorError(None, None, f"{key.value!r} is written twice", key.start_mark)
        seen.add(key.value)
    return yaml.SafeLoader.construct_mapping(loader, node, deep)


_Strict.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _no_twins)


def read_file(path: Path) -> Optional[Dict[str, Any]]:
    """The file's content; None when there is no file. Anything else that is wrong raises."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as exc:
        raise RoutingError(f"{path}: cannot be read ({type(exc).__name__})") from exc
    try:
        return _mapping(yaml.load(text, Loader=_Strict), str(path))
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        what = getattr(exc, "problem", None) or "not valid YAML"
        raise RoutingError(f"{path}: not valid YAML ({what})" + (f" at line {mark.line + 1}" if mark else "")) from exc


def _older_bulk(get: Callable[..., Any] = local_config.get) -> Optional[Layer]:
    provider, model = get("bulk_model.provider", default=None), get("bulk_model.model", default=None)
    if provider is None and model is None:
        return None
    provider = str(provider or "agy").strip().lower()
    use = (f"{provider}/{model}" if model else f"{provider}/",)
    return Layer(OLDER, f"bulk_model.* in {local_config.machine_file()}", {k: Kind(use=use) for k in ("read", "bulk")})


def _older_project(project: str, providers: Any) -> Optional[Layer]:
    override = providers.projects.get(project) if providers is not None else None
    provider = (override.provider or (providers.default_provider if override.model else None)) if override else None
    if not provider:
        return None
    return Layer(OLDER, f"projects.{project} in {providers.source}",
                 {"coordinate": Kind(use=(f"{provider}/{override.model or ''}",))})


def layers(project: Optional[str] = None, root: "str | os.PathLike[str] | None" = None,
           providers: Any = None, get: Callable[..., Any] = local_config.get) -> List[Layer]:
    """Every layer that exists, strongest first; the baseline is always the last one."""
    out: List[Layer] = []
    machine_path = machine_file()
    machine = read_file(machine_path)
    if machine is not None:
        _known(machine, ("kinds", "limits", "projects"), str(machine_path))
        for name, body in _mapping(machine.get("projects"), f"{machine_path}: projects").items():
            at = f"{machine_path}: projects.{name}"
            entry = _mapping(body, at)
            _known(entry, ("kinds", "limits"), at)
            section = _section(entry, at)
            if name == project:
                out.append(Layer(MACHINE_PROJECT, at, *section))
    if project:
        older = _older_project(project, providers)
        if older:
            out.append(older)
    if root is not None:
        path = project_file(root)
        raw = read_file(path)
        if raw is not None:
            _known(raw, ("kinds", "limits"), str(path))
            out.append(Layer(PROJECT, str(path), *_section(raw, str(path))))
    if machine is not None:
        out.append(Layer(MACHINE, str(machine_path), *_section(machine, str(machine_path))))
    older_bulk = _older_bulk(get)
    if older_bulk:
        out.append(older_bulk)
    out.append(Layer(SHIPPED, str(BASELINE), *_section(read_file(BASELINE) or {}, str(BASELINE))))
    known = out[-1].kinds
    for layer in out[:-1]:
        for kind in layer.kinds:
            if kind not in known:
                raise RoutingError(f"{layer.source}: unknown kind {kind!r}; known: {', '.join(known)}")
        for name in layer.limits:
            if name not in known and name not in out[-1].limits:
                raise RoutingError(f"{layer.source}: a limit for unknown {name!r}")
    logger.debug("routing: layers for project=%s: %s", project, [layer.name for layer in out])
    return out


def legacy_notes(providers: Any = None) -> List[Tuple[str, str]]:
    """Older settings that still decide a route, each with the commands that replace it."""
    notes: List[Tuple[str, str]] = []
    bulk = _older_bulk()
    if bulk:
        use = bulk.kinds["read"].use[0]
        notes.append((bulk.source, f"set-route set read {use}; set-route set bulk {use}; then remove bulk_model.*"))
    for name in sorted(providers.projects) if providers is not None else []:
        layer = _older_project(name, providers)
        if layer:
            use = layer.kinds["coordinate"].use[0]
            notes.append((layer.source, f"set-route set coordinate {use} --project {name}, or drop the entry to "
                                        "follow the machine's route"))
    return notes


_PLAIN = re.compile(r"[A-Za-z0-9_][\w./@*-]*\Z")


def _scalar(text: str) -> str:
    return text if _PLAIN.match(text) else yaml.safe_dump(text, default_style='"', width=10_000).strip()


def write_use(path: Path, kind: str, use: List[str], project: Optional[str] = None) -> None:
    """Set one kind's candidates and leave every other line, comments included, as it was."""
    read_file(path)  # refuse to edit a file that cannot be read back
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    keys = (["projects", project] if project else []) + ["kinds", kind, "use"]
    value = "[" + ", ".join(_scalar(u) for u in use) + "]"
    new = _put(text, keys, value)
    parsed = yaml.safe_load(new)
    for key in keys:
        parsed = parsed[key]
    if parsed != list(use):
        raise RoutingError(f"{path}: the edit did not read back; the file is unchanged")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(new, encoding="utf-8")
    os.replace(tmp, path)
    logger.info("routing: %s of %s set to %s in %s", kind, project or "every project", list(use), path)


def _put(text: str, keys: List[str], value: str) -> str:
    """`text` with the value at `keys` replaced, or added under the deepest key that is there already."""
    node: Any = yaml.compose(text, Loader=yaml.SafeLoader)
    depth, indent, at = 0, 0, len(text)
    while isinstance(node, yaml.MappingNode) and depth < len(keys):
        if node.flow_style and node.value:
            raise RoutingError(f"{'.'.join(keys[:depth]) or 'the file'} is written in {{…}} form; edit it by hand")
        indent = node.start_mark.column if node.value else indent
        found = next(((k, v) for k, v in node.value if k.value == keys[depth]), None)
        if found is None:
            at = _line_end(text, _content_end(node))
            break
        key, node = found
        depth += 1
        colon = text.index(":", key.end_mark.index) + 1
        if depth == len(keys):
            return text[:colon] + " " + value + text[_content_end(node):]
        if not isinstance(node, yaml.MappingNode) or not node.value:  # `kinds:`, `kinds: ~`, `kinds: {}`
            if isinstance(node, yaml.SequenceNode) or getattr(node, "value", None) not in ("", "~", "null", []):
                raise RoutingError(f"{'.'.join(keys[:depth])} is not a mapping")
            text = text[:colon] + text[max(colon, _content_end(node)):]
            indent, at = key.start_mark.column + 2, _line_end(text, colon)
            break
    head, rest = text[:at].rstrip(), text[at:]
    added = "".join(f"\n{' ' * (indent + 2 * i)}{key}:" for i, key in enumerate(keys[depth:]))
    return head + (added if head else added.lstrip("\n")) + " " + value + (rest if rest.startswith("\n") else "\n" + rest)


def _content_end(node: Any) -> int:
    """Where a value's own text ends. A block's end mark lies past the comments that follow it, so it is not used."""
    if isinstance(node, yaml.MappingNode) and node.value and not node.flow_style:
        return _content_end(node.value[-1][1])
    if isinstance(node, yaml.SequenceNode) and node.value and not node.flow_style:
        return _content_end(node.value[-1])
    return node.end_mark.index


def _line_end(text: str, at: int) -> int:
    """The end of the line `at` is on, when only blanks or a comment follow it there."""
    end = text.find("\n", at)
    end = len(text) if end < 0 else end
    rest = text[at:end].strip()
    return end if not rest or rest.startswith("#") else at
