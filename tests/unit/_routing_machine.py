"""A machine on which every shipped route can run, for tests that are not about routing itself."""

from pathlib import Path

from set_orch.providers.config import Provider, ProvidersConfig
from set_orch.routing import resolver, store


def routable_machine(monkeypatch, **projects):
    """Declared providers, nothing missing, and no routing file of the machine or the repository under test."""
    def declared(name, models, harness="claude"):
        return Provider(name, models, False, None, models[0], {}, (), harness=harness)
    config = ProvidersConfig(
        {"anthropic": declared("anthropic", ("sonnet", "opus", "haiku")), "glm": declared("glm", ("glm-5.3-flash",)),
         "agy": declared("agy", ("gemini-4-neon-high", "gemini-4-neon-low"), "agy")},
        "anthropic", "sonnet", projects, Path("/nowhere/providers.json"))
    monkeypatch.setattr(resolver, "provider_settings", lambda: config)
    monkeypatch.setattr(resolver, "_missing", lambda *a: None)
    monkeypatch.setattr(store, "machine_file", lambda: Path("/nowhere/routing.yaml"))
    monkeypatch.setattr(store, "project_file", lambda root: Path("/nowhere/project-routing.yaml"))
