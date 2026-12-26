"""One entry of the audit log: who changed what a workspace shares, and when."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

# Actors that are no principal. A key's name cannot hold a ":" (nor can one in ENIGRAM_API_KEYS)
# and a person's is an email address, so nobody can be named like one of these.
CLI = "system:cli"
SERVER = "system:server"
ANONYMOUS = "system:anonymous"  # access control is off


@dataclass(frozen=True)
class AuditEvent:
    id: int
    workspace: str | None  # None: the whole server (an owner made, a key revoked from the CLI)
    actor: str  # a principal's name, or one of the above
    action: str  # "<thing>.<verb>", e.g. "member.role"
    target: str
    details: dict[str, Any]  # never a key, a token, or the text of a note
    at: datetime
