"""From a kind of work to one model at one effort, with the reason for every step."""
from __future__ import annotations

import logging
import os
import shutil
from dataclasses import asdict, dataclass, field
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from .. import local_config
from ..providers import config as providers_config
from ..providers.defaults import ANTHROPIC_MODEL_NAMES
from ..providers.resolver import resolve as providers_resolve
from . import store
from .errors import RoutingError

logger = logging.getLogger(__name__)

EFFORTS = ("low", "medium", "high", "xhigh", "max")
CUSTOMER_DATA = "customer-data"

#: Providers set-core knows how to declare. A committed project file may name one a colleague's machine lacks:
#: that is a skipped candidate there, while a name nobody knows is a typing mistake.
KNOWN_PROVIDERS = ("anthropic", "agy", "glm", "gemini", "astra")


@dataclass(frozen=True)
class Candidate:
    provider: str
    model: str
    effort: Optional[str]
    harness: str = providers_config.HARNESS_CLAUDE

    @property
    def text(self) -> str:
        """As a person writes it; `agy` keeps the effort in the model's own name, which is not repeated."""
        model = self.model.removesuffix(f"-{self.effort}") if self.harness == providers_config.HARNESS_AGY else self.model
        return f"{self.provider}/{model}" + (f"@{self.effort}" if self.effort else "")


@dataclass(frozen=True)
class Skipped:
    candidate: str
    reason: str


@dataclass(frozen=True)
class Route:
    kind: str
    purpose: str
    chosen: Candidate
    layer: str
    source: str
    skipped: Tuple[Skipped, ...] = ()
    duties: Tuple[str, ...] = ()
    limits: Tuple[Dict[str, Any], ...] = field(default=())
    #: What a caller goes on to when a call on the chosen one fails for quota.
    later: Tuple[Candidate, ...] = ()

    def as_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "for": self.purpose, **asdict(self.chosen), "route": self.chosen.text,
                "layer": self.layer, "source": self.source, "skipped": [asdict(s) for s in self.skipped],
                "duties": list(self.duties), "later": [c.text for c in self.later], "limits": [dict(x) for x in self.limits]}


def provider_settings() -> providers_config.ProvidersConfig:
    """The machine's providers; Anthropic with the CLI's own login when nothing was ever configured."""
    if not providers_config.config_path().exists() and not providers_config.legacy_path().exists():
        anthropic = providers_config.Provider(
            name="anthropic", models=tuple(ANTHROPIC_MODEL_NAMES), requires_credential=False, credential=None,
            default_model="sonnet", env={}, args=())
        return providers_config.ProvidersConfig({"anthropic": anthropic}, "anthropic", "sonnet", {},
                                                providers_config.config_path())
    return providers_config.load_or_legacy()[0]


def _read(text: str, providers: providers_config.ProvidersConfig, where: str,
          strict: bool) -> Tuple[Optional[Candidate], str]:
    """One written candidate as a launchable one, or None with the reason it cannot run here."""
    body, _, effort = text.partition("@")
    name, slash, model = body.partition("/")
    if not slash or not name or "/" in model:
        raise RoutingError(f"{where}: {text!r} is not provider/model@effort")
    if effort and effort not in EFFORTS:
        raise RoutingError(f"{where}: {text!r} names an unknown effort; known: {', '.join(EFFORTS)}")
    declared = providers.providers.get(name)
    if declared is None:
        if name not in KNOWN_PROVIDERS:
            raise RoutingError(f"{where}: {text!r} names an unknown provider; known: {', '.join(KNOWN_PROVIDERS)}")
        return None, f"{name} is not set up on this machine"
    model = model or declared.default_model or ""
    if declared.harness == providers_config.HARNESS_AGY:
        # agy's catalogue has no effort argument: the effort is the end of the model's name.
        if effort and not model.endswith(f"-{effort}"):
            model = f"{model}-{effort}"
        elif not effort:
            effort = next((e for e in EFFORTS if model.endswith(f"-{e}")), "")
    if model not in declared.models:
        if strict:
            raise RoutingError(f"{where}: {name} has no model {model!r} (from {text!r}); see set-providers list")
        return None, f"{name} does not list {model} on this machine"
    return Candidate(name, model, effort or None, declared.harness), ""


def _installed(program: str) -> bool:
    """On PATH, or where both CLIs install themselves: a service's or a timer's PATH often lacks that folder."""
    return bool(shutil.which(program)) or os.access(Path.home() / ".local" / "bin" / program, os.X_OK)


def _missing(candidate: Candidate, providers: providers_config.ProvidersConfig,
             project: Optional[str] = None) -> Optional[str]:
    """Why this machine cannot start it. Quota is not asked: only a call can tell."""
    own = providers.projects.get(project) if project else None
    has_own = own is not None and own.credential is not None and own.provider in (None, candidate.provider)
    if not providers.providers[candidate.provider].is_usable() and not has_own:
        return f"{candidate.provider} has no credential on this machine"
    program = "agy" if candidate.harness == providers_config.HARNESS_AGY else "claude"
    if not _installed(program):
        return f"{program} is not installed"
    if program == "agy" and not (Path.home() / ".gemini" / "antigravity-cli" / "antigravity-oauth-token").exists():
        return "agy is not signed in"
    return None


def _limits(name: str, layers: List[store.Layer]) -> List[Dict[str, Any]]:
    """Every condition a candidate must meet for `name`; a widened baseline is replaced and carries its reason."""
    base = layers[-1].limits.get(name)
    shipped = [{"limit": name, "only": list(base.only), "source": layers[-1].name, "reason": None}] if base else []
    added: List[Dict[str, Any]] = []
    for layer in reversed(layers[:-1]):
        limit = layer.limits.get(name)
        if limit is None:
            continue
        entry = {"limit": name, "only": list(limit.only), "source": layer.source, "reason": limit.reason}
        if base is None or all(any(fnmatchcase(p, b) for b in base.only) for p in limit.only):
            added.append(entry)
        elif layer.name == store.PROJECT:
            raise RoutingError(f"{layer.source}: limits.{name} is wider than the shipped {list(base.only)}. A project "
                               "cannot widen a limit; a machine can, in its own file, with a reason")
        elif not limit.reason:
            raise RoutingError(f"{layer.source}: limits.{name} is wider than the shipped {list(base.only)} and has no "
                               "`reason`")
        else:
            shipped = [entry]
    return shipped + added


def _refused(candidate: Candidate, limits: List[Dict[str, Any]]) -> Optional[str]:
    name = f"{candidate.provider}/{candidate.model}"
    for limit in limits:
        if not any(fnmatchcase(name, pattern) for pattern in limit["only"]):
            return f"the {limit['limit']} limit allows only {', '.join(limit['only'])} ({limit['source']})"
    return None


def _one(kind: str, layers: List[store.Layer], providers: providers_config.ProvidersConfig,
         customer_data: bool, project: Optional[str] = None) -> Route:
    base = layers[-1].kinds.get(kind)
    if base is None:
        raise RoutingError(f"unknown kind {kind!r}; known: {', '.join(layers[-1].kinds)}")
    layer = next(x for x in layers if x.kinds.get(kind) and x.kinds[kind].use)
    limits = _limits(kind, layers) + (_limits(CUSTOMER_DATA, layers) if customer_data else [])
    skipped: List[Skipped] = []
    usable: List[Candidate] = []
    for text in layer.kinds[kind].use or ():
        candidate, why = _read(text, providers, f"{layer.source}: kinds.{kind}", strict=layer.name != store.SHIPPED)
        reason = why or _refused(candidate, limits) or _missing(candidate, providers, project)
        if reason:
            skipped.append(Skipped(text, reason))
        else:
            usable.append(candidate)
    if not usable:
        raise RoutingError(f"nothing on this machine can do {kind!r} ({layer.source}): "
                           + "; ".join(f"{s.candidate}: {s.reason}" for s in skipped))
    if skipped:
        logger.info("routing: %s -> %s, skipped %s", kind, usable[0].text, [s.candidate for s in skipped])
    purpose = next(x.kinds[kind].purpose for x in layers if kind in x.kinds and x.kinds[kind].purpose)
    duties = tuple(d for x in reversed(layers) if kind in x.kinds for d in x.kinds[kind].duties)
    return Route(kind, purpose, usable[0], layer.name, layer.source, tuple(skipped), duties, tuple(limits),
                 tuple(usable[1:]))


def routes(project: Optional[str] = None, root: "str | os.PathLike[str] | None" = None, *,
           customer_data: bool = False) -> Dict[str, "Route | RoutingError"]:
    """Every kind's route; a kind that cannot be resolved carries its error, a broken file raises."""
    providers = provider_settings()
    layers = store.layers(project, root, providers)
    out: Dict[str, "Route | RoutingError"] = {}
    for kind in layers[-1].kinds:
        try:
            out[kind] = _one(kind, layers, providers, customer_data, project)
        except RoutingError as exc:
            out[kind] = exc
    return out


def resolve(kind: str, project: Optional[str] = None, root: "str | os.PathLike[str] | None" = None, *,
            customer_data: bool = False, get: Callable[..., Any] = local_config.get) -> Route:
    """The one route of `kind`, or RoutingError saying why there is none."""
    providers = provider_settings()
    return _one(kind, store.layers(project, root, providers, get), providers, customer_data, project)


def check_named(kind: str, provider: Optional[str], model: Optional[str], project: Optional[str],
                root: "str | os.PathLike[str] | None") -> None:
    """Refuse a provider or model named by hand for a kind whose limit does not allow it. Naming one replaces the
    route's preference; it does not widen a limit."""
    providers = provider_settings()
    layers = store.layers(project, root, providers)
    if kind not in layers[-1].kinds:
        raise RoutingError(f"unknown kind {kind!r}; known: {', '.join(layers[-1].kinds)}")
    plan = providers_resolve(project=project, provider=provider, model=model, config=providers)
    why = _refused(Candidate(plan.provider, plan.model, None, plan.harness), _limits(kind, layers))
    if why:
        raise RoutingError(f"{plan.provider}/{plan.model} cannot do {kind!r}: {why}")
