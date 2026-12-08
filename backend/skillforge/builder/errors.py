"""What the builder tells a person when it cannot do what was asked. Each is something they can act on."""

from __future__ import annotations


class BuilderError(Exception):
    """Something the person can act on."""


class SessionNotFound(BuilderError):
    pass


class WrongState(BuilderError):
    """The session is not at the step this action belongs to (or someone else just moved it)."""


class BadRequest(BuilderError):
    pass


class ApprovalBlocked(WrongState):
    """A plan cannot be approved yet. `missing` lists what stops it, in the plan's own order, so a page can point at each one."""

    def __init__(self, message: str, missing: list[str]) -> None:
        super().__init__(message)
        self.missing = list(missing)


class UpstreamError(BuilderError):
    """A service the request depends on (GitHub) could not be reached or refused. The request was fine: trying again later can help."""


class RecordNotSaved(BuilderError):
    """The work was done, but this server's own database refused to record how it ended (slice BA, task 5). The words say what is true and what to do and never carry the database's own error (it can
    hold a path). It is not the person's mistake, so the API answers it as a server error, not as a bad request."""
