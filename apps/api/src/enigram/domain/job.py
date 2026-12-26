"""Jobs the API queues for the index worker."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

ACTIVE = ("queued", "running")  # then done | failed
# How often a job is started in all, and the seconds before its second and third start. A start
# that ended with the worker (a crash, a restart) counts too: a job that kills it must stop.
MAX_ATTEMPTS = 3
RETRY_DELAYS = (60, 300)


@dataclass(frozen=True)
class Job:
    id: int
    kind: str  # "index"
    payload: dict[str, Any]  # {"book": ..., "file": ...}
    status: str
    result: dict[str, Any] | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    workspace: str  # the workspace whose adapters run it
    # A running repository job's stage: {"stage": "clone", "detail": {...}, "at": iso time}.
    progress: dict[str, Any] | None = None
    attempts: int = 0  # how often it was started
    # Waiting for its next try: not before this, and `error` says what went wrong.
    run_after: datetime | None = None
    fix: str | None = None  # failed: one sentence on what to do (domain.errors.fix_for)
