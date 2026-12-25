"""Which kind of work runs on which model: one configuration, in layers (change work-routing).

`providers` knows how to launch a model; this package decides which one a piece of work gets.
"""
from .errors import RoutingError
from .resolver import Candidate, Route, Skipped, resolve, routes
from .store import Layer, layers, legacy_notes, machine_file, project_file
from .use import COORDINATE, ENV_KIND, StartChoice, brief, choose_start, place

__all__ = ["COORDINATE", "Candidate", "ENV_KIND", "Layer", "Route", "RoutingError", "Skipped", "StartChoice", "brief",
           "choose_start", "layers", "legacy_notes", "machine_file", "place", "project_file", "resolve", "routes"]
