"""Routing's one failure type: always names the file and the entry."""


class RoutingError(Exception):
    """A route cannot be read or resolved. Never answered with a weaker layer or an unlisted model."""
