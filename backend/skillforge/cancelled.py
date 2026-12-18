"""The one signal that a person asked for work to stop (slice BT, docs/stop-a-check.md; slice CK, docs/stop-a-job.md).

It lives in its own small module so that the model service (`ai/`) and the sandbox can both raise it without either importing the other.
`skillforge.sandbox.Cancelled` is this very class.
"""

from __future__ import annotations


class Cancelled(BaseException):
    """A person asked for this work to stop. What was running was ended (a sandbox container is killed by name; a model request already sent is allowed to return and its answer is thrown away).

    It derives from `BaseException`, like `KeyboardInterrupt`, ON PURPOSE: code between the point that raises it and the person's button has `except Exception` handlers that turn a surprise into
    "could not run" or "failed" (the package installer has one, and every builder has a catch-all). A stop that such a handler swallowed would be a lie: the page would say "stopping" while the work
    went on, or report a made-up reason. The jobs that own the work catch it BY NAME and record `stopped`: a check (`builder/task_checks.py`), a build, a suggestion run and a scan
    (`builder/service.py`, `builder/suggestions.py`, `builder/scans.py`). A guard test (`tests/test_every_job_catches_a_stop.py`) fails when a job that can receive a stop does not."""
