"""Domain errors.

Business-rule failures raise these, never ``HTTPException``. One handler in
``zds.main`` maps them to HTTP status codes, so routers stay free of transport
concerns and the same rules hold for callers that are not HTTP.
"""

from __future__ import annotations


class DomainError(Exception):
    """Base class for every business-rule failure."""

    status_code: int = 400


class IllegalTransition(DomainError):
    """The fault's state machine forbids this move.

    Invariant 1 surfaces here: a fault that the client has not accepted cannot
    reach ``triaged``, so it cannot be dispatched.
    """

    status_code = 409


class NotPermitted(DomainError):
    """The actor's role may not make this transition."""

    status_code = 403


class NotFound(DomainError):
    """The row does not exist, or is out of the caller's scope.

    Scope misses raise this deliberately: a client asking for another client's
    fault id must not be able to tell the two apart.
    """

    status_code = 404


class InvalidRequest(DomainError):
    """The request is well-formed but cannot be satisfied."""

    status_code = 422


class NotAuthenticated(DomainError):
    """Nobody is signed in, or the session has expired."""

    status_code = 401
