"""Which kind of work runs on which model: one configuration, in layers (change work-routing).

`providers` knows how to launch a model; this package decides which one a piece of work gets.
"""
from .resolver import Candidate, Route, RoutingError, Skipped, resolve, routes
from .store import Layer, layers, legacy_notes, machine_file, project_file

__all__ = ["Candidate", "Layer", "Route", "RoutingError", "Skipped", "layers", "legacy_notes", "machine_file",
           "project_file", "resolve", "routes"]
