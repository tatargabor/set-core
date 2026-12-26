"""How the framework starts an agent that outlives the dashboard, per platform.

The name is systemd's — a transient *scope* is the Linux mechanism, and the
package kept the word because it is written into records and logs that predate
the split. What the package actually provides is narrower and platform-neutral:
a way to name an agent, start it so that restarting the dashboard cannot take it
down, verify that property rather than promise it, and later find, enumerate and
stop it by that name.

Two backends implement it. `_systemd` is the original module, moved here
unedited; `_darwin` is its macOS counterpart. Selection is by `sys.platform` at
import, and callers above this package do not branch on platform — see the
`agent-isolation-backend` capability.

The shared vocabulary lives in `_types` rather than here, so a backend can
import it without importing the dispatcher that imports the backend.
"""
from __future__ import annotations

import sys
import types

from ._types import (
    SCOPE_PREFIX,
    UNIT_SUFFIX,
    Scope,
    ScopeError,
    as_unit_name,
    sanitize,
    unit_name,
)

if sys.platform == "darwin":
    from . import _darwin as _backend
else:
    from . import _systemd as _backend

#: The backend in use. Exposed so a diagnostic can report which one answered
#: rather than leaving a reader to infer it from the platform.
BACKEND = _backend.__name__.rsplit(".", 1)[-1].lstrip("_")


class _ScopesModule(types.ModuleType):
    """Delegate attribute access AND mutation to `_backend` (B-365).

    With plain PEP 562 `__getattr__`, `monkeypatch.setattr(scopes, "get", fake)`
    reads `_backend.get` via `__getattr__` and on teardown writes `"get"` into
    `scopes.__dict__`, permanently shadowing `__getattr__` for every later caller
    that patches `_backend.get` directly (which caused `test_fleet_owner.py` to
    hit the real `systemctl` and hang when run after `test_fleet_owner_provider.py`).
    Forwarding `__setattr__`/`__delattr__` to `_backend` for non-own backend names
    keeps one implementation visible from both sides and leaves `__dict__` clean.
    """

    def __getattr__(self, name: str):
        backend = self.__dict__["_backend"]
        try:
            return getattr(backend, name)
        except AttributeError:
            backend_name = self.__dict__.get("BACKEND", "?")
            raise AttributeError(
                f"the {backend_name} backend has no {name!r}. If this is an operation the "
                "fleet needs on every platform, it belongs in the backend contract "
                "rather than on one implementation."
            ) from None

    def __setattr__(self, name: str, value) -> None:
        if name not in self.__dict__ and not name.startswith("__"):
            backend = self.__dict__.get("_backend")
            deleted = self.__dict__.get("_deleted", set())
            if backend is not None and (hasattr(backend, name) or (backend, name) in deleted):
                setattr(backend, name, value)
                deleted.discard((backend, name))
                return
        super().__setattr__(name, value)

    def __delattr__(self, name: str) -> None:
        if name not in self.__dict__ and not name.startswith("__"):
            backend = self.__dict__.get("_backend")
            if backend is not None and hasattr(backend, name):
                delattr(backend, name)
                self.__dict__.setdefault("_deleted", set()).add((backend, name))
                return
        super().__delattr__(name)

    def __dir__(self):
        return sorted(set(self.__dict__) | set(dir(self.__dict__["_backend"])))


sys.modules[__name__].__class__ = _ScopesModule


__all__ = [
    "BACKEND",
    "SCOPE_PREFIX",
    "UNIT_SUFFIX",
    "Scope",
    "ScopeError",
    "as_unit_name",
    "adopt",
    "assert_survivable",
    "child_exec",
    "prepare_start",
    "await_unit",
    "get",
    "is_gone",
    "list_scopes",
    "sanitize",
    "scope_is_gone",
    "scope_of",
    "forget",
    "stop",
    "unit_name",
]
