"""One entry of the audit log: who changed what a workspace shares, and when."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any


@dataclass(frozen=True)
class AuditEvent:
    id: int
    workspace: str | None  # None: the whole server (an owner made, a key revoked from the CLI)
    actor: str  # a principal's name, "cli", "server", or "anonymous" without access control
    action: str  # "<thing>.<verb>", e.g. "member.role"
    target: str
    details: dict[str, Any]  # never a key, a token, or the text of a note
    at: datetime
